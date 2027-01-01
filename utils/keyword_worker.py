#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""关键词分词的轻量 worker 模块（仅依赖标准库 + jieba）。

独立于 `analyzers` 包，避免多进程子进程导入 `analyzers/__init__.py` 时
连带初始化数据库/加载全部分析器，显著缩短子进程启动时间并避免数据库锁竞争。
"""
from collections import Counter
import re
from typing import Any, Dict, Iterable, List

# 常见虚词、口头语、无区分度高频词
STOP_WORDS = {
    '的', '了', '在', '是', '我', '有', '和', '就', '不', '人', '都', '一', '一个', '上', '也', '很', '到', '说',
    '要', '去', '你', '会', '着', '没有', '看', '好', '自己', '这', '我们', '你们', '他们', '大家', '什么', '怎么',
    '怎样', '这个', '那个', '可以', '还是', '就是', '然后', '现在', '因为', '所以', '如果', '知道', '时候', '觉得',
    '真的', '一下', '不是', '还有', '也是', '这么', '那么', '只是', '自己', '其他', '别的', '一样', '可能', '应该',
    '不用', '没有', '不要', '不能', '不会', '但是', '而且', '还是', '比较', '有点', '东西', '事情', '情况', '方面',
    '进行', '相关', '目前', '今天', '明天', '昨天', '今年', '去年', '早上', '晚上', '中午', '时间', '地方', '朋友',
    # 媒体占位或结构性词汇（非真实语义高频词）
    '图片', '视频', '语音', '文件', '表情', '消息', '回复', '引用', '聊天记录', '链接', '分享', '未知', '系统',
}

# 纯英文噪声：协议、域名后缀、文件扩展名、XML 标签属性、通用英文虚词
ASCII_NOISE = {
    'http', 'https', 'www', 'com', 'cn', 'net', 'org', 'gov', 'edu', 'cc', 'top', 'xyz',
    'jpg', 'jpeg', 'png', 'gif', 'webp', 'bmp', 'svg', 'mp', 'mp3', 'mp4', 'avi', 'mov', 'wav',
    'pdf', 'doc', 'docx', 'xls', 'xlsx', 'zip', 'rar', 'exe', 'apk',
    'xml', 'json', 'html', 'htm', 'appmsg', 'sdkver', 'showtype', 'soundtype', 'action', 'type',
    'title', 'des', 'msg', 'url', 'content', 'null', 'none', 'true', 'false', 'version', 'reply',
    'share', 'the', 'and', 'for', 'you', 'are', 'was', 'not', 'but', 'all', 'can', 'has', 'had',
    'this', 'that', 'with', 'from', 'have', 'will', 'your', 'they', 'them', 'then', 'than',
    'there', 'here', 'what', 'when', 'where', 'which', 'who', 'why', 'how', 'into', 'just',
}

_CJK_TOKEN_RE = re.compile(r'^[一-龥]{2,8}$')
_ASCII_TOKEN_RE = re.compile(r'^[A-Za-z]{2,10}$')


def is_valid_keyword(word: Any) -> bool:
    """判断一个词是否是适合展示的真实词语（排除纯数字、长随机 ID、扩展名和停用词）。"""
    if word is None:
        return False
    w = str(word).strip()
    length = len(w)
    # 中文词最长 8 字、英文词最长 10 字母，先做长度剪枝
    if length < 2 or length > 10:
        return False
    if w in STOP_WORDS:
        return False
    if w.isascii():
        if w.isdigit():
            return False
        low = w.lower()
        if low in ASCII_NOISE:
            return False
        if not _ASCII_TOKEN_RE.match(w):
            return False
        # 纯英文单词（2~10 字母，不含数字，拒绝随机大小写混合串）
        if w.islower():
            return True
        # 允许短常见缩写/混合写法的英文（如 QQ、WiFi、GitHub 之类 <=6 字符且含大写或全大写）
        if len(w) <= 4 and w.isupper():
            return True
        if len(w) <= 6 and sum(1 for ch in w if ch.isupper()) <= 2:
            # 避免类名/驼峰 ID
            if not re.search(r'[A-Z]{2,}[a-z]+[A-Z]', w):
                return True
        return False
    # 中文词（允许 2~8 字纯中文）
    return bool(_CJK_TOKEN_RE.match(w))


def tokenize_inline(items: Iterable[Any]):
    """单进程分词统计：items 为 [(cleaned_text, tags)]，返回 (counters, totals)。"""
    import jieba

    counters: Dict[str, Counter] = {}
    totals: Dict[str, int] = {}
    cut = jieba.cut
    valid = is_valid_keyword
    for text, tags in items:
        if not tags:
            continue
        local: Counter = Counter()
        for tok in cut(text, cut_all=False, HMM=False):
            w = tok.strip()
            if valid(w):
                local[w] += 1
        if not local:
            continue
        n_tokens = sum(local.values())
        for tag in tags:
            c = counters.get(tag)
            if c is None:
                c = counters[tag] = Counter()
            c.update(local)
            totals[tag] = totals.get(tag, 0) + n_tokens
    return counters, totals


# ---------------------------------------------------------------------- 进程池 worker
def kw_worker_init():
    import os
    import threading
    import multiprocessing
    import jieba
    jieba.setLogLevel(60)  # 关闭词典加载日志，避免 8 个 worker 刷屏
    jieba.initialize()

    # 主进程被强制结束时（任务管理器/崩溃），Windows 不会自动回收进程池子进程；
    # worker 自己监视父进程，父进程消失后退出，避免残留大量常驻分词进程。
    parent = multiprocessing.parent_process()
    if parent is not None:
        def watch_parent():
            while parent.is_alive():
                threading.Event().wait(2)
            os._exit(0)
        threading.Thread(target=watch_parent, name='kw-parent-watch', daemon=True).start()


def kw_worker_tokenize(items):
    counters, totals = tokenize_inline(items)
    return {tag: dict(c) for tag, c in counters.items()}, totals


def kw_worker_clean_tokenize(args):
    """在子进程内完成“清洗 → 抽样 → 分词统计”，把文本清洗也并行化。

    args = (items, max_chars)，items 为 [(raw_text, tags)]；
    返回 ({tag: {word: freq}}, {tag: total_tokens})。
    """
    from utils.text_clean import clean_message_for_keywords, sample_items, MAX_TEXT_CHARS
    items, max_chars = args
    cleaned = []
    for text, tags in items:
        if not tags:
            continue
        c = clean_message_for_keywords(text)
        if c and c.strip():
            cleaned.append((c[:MAX_TEXT_CHARS], tags))
    if not cleaned:
        return {}, {}
    sampled = list(sample_items(cleaned, max_chars)) if max_chars else cleaned
    counters, totals = tokenize_inline(sampled)
    return {tag: dict(c) for tag, c in counters.items()}, totals


def kw_worker_warmup(index):
    import jieba
    jieba.setLogLevel(60)
    jieba.lcut('预热分词器')
    return index
