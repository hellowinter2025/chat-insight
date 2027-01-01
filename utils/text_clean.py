#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""聊天文本清洗与抽样工具（只依赖标准库）。

独立成轻量模块，供 `analyzers.keyword_utils` 与 `utils.keyword_worker` 的分词子进程共同使用，
子进程无需导入 analyzers 包即可完成“清洗 + 抽样 + 分词”全流程。
"""
import re
from typing import Any, Iterable, List

# 文本预清洗正则
_RE_URL = re.compile(r'\b[a-zA-Z][a-zA-Z0-9+.-]*://\S+|(?:https?://|www\.)\S+|(?<!\w)[\w.-]+\.(?:com|cn|net|org|cc|io|me)(?:/\S*)?', re.IGNORECASE)
_RE_SQUARE_EMOJI = re.compile(r'\[[^\[\]\n]{1,10}\]')
_RE_EMAIL = re.compile(r'\b[\w.+-]+@[\w-]+\.[\w.-]+\b')
# 去掉回复引用头 `[回复 u_xxx:` / `[回复 张三：`（保留后面的中文引用内容参与分析）
_RE_REPLY_HEAD = re.compile(r'\[回复\s+[^\s:：\]]{0,80}[:：]\s*')
_RE_UID_WXID = re.compile(r'\b(?:u_|wxid_|gh_)[A-Za-z0-9_-]{4,}\b')
_RE_BRACKET_TAG = re.compile(r'\[(?:表情\d*|图片|视频|语音|文件|位置|链接|名片|红包|转账|撤回|UNKNOWN[^\]]*|动画表情)\]', re.I)
_RE_XML_TAG = re.compile(r'<[^>]{1,300}>')
_RE_HTML_ENTITY = re.compile(r'&(?:#\d+|#x[0-9a-fA-F]+|[a-zA-Z]{2,8});?')
_RE_AT_MENTION = re.compile(r'@[^\s@]{1,30}')
# 合并为一次正则扫描：所有规则都是替换为空格，顺序与原逐条替换保持一致
_RE_CLEAN_ALL = re.compile('|'.join([
    _RE_REPLY_HEAD.pattern,
    _RE_URL.pattern,
    _RE_EMAIL.pattern,
    _RE_UID_WXID.pattern,
    _RE_BRACKET_TAG.pattern,
    _RE_SQUARE_EMOJI.pattern,
    _RE_XML_TAG.pattern,
    _RE_HTML_ENTITY.pattern,
    _RE_AT_MENTION.pattern,
    r'\b[A-Za-z0-9_-]{18,}\b',
]), re.IGNORECASE)

# 单次关键词抽取送入分词器的字符预算：均匀抽样到此预算内，保证速度同时保留代表性
DEFAULT_KEYWORD_CHAR_BUDGET = 1_000_000
# 单条消息参与分词的截断上限，避免超长转发文本拖慢分词
MAX_TEXT_CHARS = 4000


def clean_message_for_keywords(text: Any) -> str:
    """清洗单条聊天文本：去除链接、uid/wxid、回复引用头、占位符、XML 标签和 HTML 实体。"""
    if not text:
        return ''
    s = str(text)
    if '<msg' in s and ('<appmsg' in s or '<?xml' in s) and len(s) > 300:
        # 卡片/转发 XML 结构体信息噪声极大：只提取 title/des 文本意义不大，整体跳过卡片原始 XML
        # 若其中有可读中文标题，提取 title/des 标签内文本
        titles = re.findall(r'<(?:title|des)>(.*?)</(?:title|des)>', s, re.S)
        s = ' '.join(titles) if titles else ''
    return _RE_CLEAN_ALL.sub(' ', s)


def sample_items(items: List[Any], max_chars: int) -> Iterable[Any]:
    """对 (cleaned_text, payload) 列表做确定性均匀抽样，使保留文本总字符数约等于 max_chars。"""
    if max_chars <= 0:
        yield from items
        return
    total_chars = sum(len(item[0]) for item in items)
    if total_chars <= max_chars or not items:
        yield from items
        return
    avg_len = total_chars / float(len(items))
    # 平均每隔 step 个字符保留一条消息，使保留字符总量约为 max_chars
    step = max(avg_len, 1.0) * total_chars / float(max_chars)
    next_at = 0.0
    pos = 0.0
    for item in items:
        pos += len(item[0])
        if pos >= next_at:
            yield item
            next_at = pos + step
