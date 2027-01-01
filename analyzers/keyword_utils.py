"""词云/关键词清洗与抽取工具。

解决词云中出现“乱码”的根因：
- 回复引用前缀 `[回复 u_xxx: ...]` 把 QQ NT uid 喂给分词器，下划线切分后剩下长随机串；
- URL、XML/HTML 标签、HTML 实体（`&#...;`）、媒体占位符（`[图片]`、`[表情182]`、`UNKNOWN_...`）未清理；
- `jieba.analyse` TF-IDF 给长英文数字随机串高权重，且原实现未对 TF-IDF 结果做数字/长度/字符过滤。

提供统一入口：
- `clean_message_for_keywords`：清洗单条消息文本；
- `is_valid_keyword`：校验候选词是否适合上词云；
- `extract_keywords_from_texts`：统一的关键词提取（返回 word / weight / frequency / count）；
- `clean_report_wordclouds`：清洗历史报告 JSON 中已经存好的词云列表。
"""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from typing import Any, Dict, Iterable, List
import atexit
import os
import re
import threading

from utils.keyword_worker import (
    STOP_WORDS,
    ASCII_NOISE,
    is_valid_keyword,
    tokenize_inline as _tokenize_inline,
    kw_worker_init as _kw_worker_init,
    kw_worker_tokenize as _kw_worker_tokenize,
    kw_worker_warmup as _kw_worker_warmup,
)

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


# 单次关键词抽取送入分词器的字符预算：均匀抽样到此预算内，保证速度同时保留代表性
DEFAULT_KEYWORD_CHAR_BUDGET = 1_000_000
# 单条消息参与分词的截断上限，避免超长转发文本拖慢分词
MAX_TEXT_CHARS = 4000


def _sample_items(items: List[Any], max_chars: int) -> Iterable[Any]:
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


# ---------------------------------------------------------------------- 多进程分词
# jieba 是纯 Python 实现，受 GIL 限制线程无法加速；本机多核时用常驻进程池并行分词。
# worker 函数放在轻量模块 utils.keyword_worker，子进程不会导入 analyzers 包/数据库。
_KW_WORKERS = min(8, max(2, (os.cpu_count() or 4) // 2))
_PARALLEL_MIN_CHARS = 150_000
_KW_POOL = None
_KW_POOL_PID = None
_KW_POOL_LOCK = threading.Lock()


def _get_kw_pool():
    global _KW_POOL, _KW_POOL_PID
    with _KW_POOL_LOCK:
        pid = os.getpid()
        if _KW_POOL is None or _KW_POOL_PID != pid:
            _KW_POOL = ProcessPoolExecutor(max_workers=_KW_WORKERS, initializer=_kw_worker_init)
            _KW_POOL_PID = pid
        return _KW_POOL


def _reset_kw_pool():
    global _KW_POOL, _KW_POOL_PID
    with _KW_POOL_LOCK:
        pool, _KW_POOL = _KW_POOL, None
        _KW_POOL_PID = None
    if pool is not None:
        try:
            pool.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass


def _shutdown_kw_pool():
    _reset_kw_pool()


atexit.register(_shutdown_kw_pool)


def warmup_keyword_pool() -> bool:
    """预热关键词进程池（提前加载 jieba 词典），让首份报告也无需等待进程初始化。"""
    try:
        pool = _get_kw_pool()
        list(pool.map(_kw_worker_warmup, range(_KW_WORKERS)))
        return True
    except Exception:
        _reset_kw_pool()
        return False


def _tokenize_parallel(items: List[Any], total_chars: int):
    workers = min(_KW_WORKERS, len(items))
    target = total_chars / float(max(workers, 1))
    chunks: List[List[Any]] = []
    current: List[Any] = []
    current_chars = 0
    for item in items:
        current.append(item)
        current_chars += len(item[0])
        if current_chars >= target and len(chunks) < workers - 1:
            chunks.append(current)
            current = []
            current_chars = 0
    if current:
        chunks.append(current)
    pool = _get_kw_pool()
    results = list(pool.map(_kw_worker_tokenize, chunks))
    counters: Dict[str, Counter] = {}
    totals: Dict[str, int] = {}
    for c_map, t_map in results:
        for tag, words in c_map.items():
            c = counters.get(tag)
            if c is None:
                c = counters[tag] = Counter()
            c.update(words)
        for tag, n in t_map.items():
            totals[tag] = totals.get(tag, 0) + n
    return counters, totals


def _tokenize_counter(items: Iterable[Any], allow_parallel: bool = True):
    """一次清洗 + 一次分词统计词频；支持按 tags 同时累计多组词频。

    文本量较大时自动切分到常驻进程池并行分词（充分利用多核），失败自动降级单进程。
    """
    item_list = list(items)
    if not item_list:
        return {}, {}
    if allow_parallel and _KW_WORKERS > 1 and len(item_list) > 500:
        total_chars = sum(len(item[0]) for item in item_list)
        if total_chars >= _PARALLEL_MIN_CHARS:
            try:
                return _tokenize_parallel(item_list, total_chars)
            except Exception:
                _reset_kw_pool()
    return _tokenize_inline(item_list)


def _rank_keywords(counter: Counter, total_tokens: int, limit: int) -> List[Dict[str, Any]]:
    """用 jieba 内置 IDF 词典手工计算 TF-IDF 并排序（避免 extract_tags 再分词一遍）。"""
    if not counter:
        return []
    idf_freq = {}
    median_idf = 1.0
    try:
        import jieba.analyse
        tfidf = jieba.analyse.default_tfidf
        idf_freq = tfidf.idf_freq
        median_idf = tfidf.median_idf
    except Exception:
        pass

    denom = float(max(total_tokens, 1))
    scored = []
    for word, freq in counter.items():
        idf = idf_freq.get(word, median_idf)
        scored.append((freq * idf, freq, word))
    scored.sort(key=lambda row: (-row[0], -row[1], row[2]))
    rows: List[Dict[str, Any]] = []
    for score, freq, word in scored[:limit]:
        rows.append({
            'word': word,
            'weight': round(score / denom * 100, 4),
            'frequency': freq,
            'count': freq,
        })
    return rows


def extract_keywords_from_texts(texts: Iterable[str], limit: int = 50,
                                max_chars: int = DEFAULT_KEYWORD_CHAR_BUDGET) -> List[Dict[str, Any]]:
    """从文本中抽取关键词，返回统一结构 [{'word', 'weight', 'frequency', 'count'}]。

    性能：单次清洗 + 单次分词（HMM=False）+ 手工 TF-IDF；全量文本按字符预算均匀抽样。
    """
    cleaned = []
    for t in texts or []:
        c = clean_message_for_keywords(t)
        if c and c.strip():
            cleaned.append((c[:MAX_TEXT_CHARS], ('all',)))
    if not cleaned:
        return []
    sampled = _sample_items(cleaned, max_chars)
    counters, totals = _tokenize_counter(sampled)
    counter = counters.get('all', Counter())
    if not counter:
        return []
    return _rank_keywords(counter, totals.get('all', 0), limit)


def count_keywords_from_texts(texts: Iterable[str], max_chars: int = DEFAULT_KEYWORD_CHAR_BUDGET):
    """统计词频（不做 TF-IDF 排序），返回 (Counter, 有效词总数)；文本量大时多进程并行分词。"""
    cleaned = []
    for t in texts or []:
        c = clean_message_for_keywords(t)
        if c and c.strip():
            cleaned.append((c[:MAX_TEXT_CHARS], ('all',)))
    if not cleaned:
        return Counter(), 0
    sampled = _sample_items(cleaned, max_chars)
    counters, totals = _tokenize_counter(sampled)
    return counters.get('all', Counter()), totals.get('all', 0)


def extract_keywords_for_groups(items: Iterable[Any], limit: int = 50,
                                max_chars: int = DEFAULT_KEYWORD_CHAR_BUDGET) -> Dict[str, List[Dict[str, Any]]]:
    """一次清洗 + 一次分词同时抽取多组关键词（如 全部/我发送/我接收）。

    Args:
        items: 可迭代对象，元素为 (text, tags)，tags 为分组名列表/元组
        limit: 每组返回词数
        max_chars: 送入分词器的总字符预算
    Returns:
        {group_name: keyword_rows}
    """
    cleaned = []
    for text, tags in items or []:
        if not tags:
            continue
        c = clean_message_for_keywords(text)
        if c and c.strip():
            cleaned.append((c[:MAX_TEXT_CHARS], tuple(tags)))
    if not cleaned:
        return {}
    sampled = _sample_items(cleaned, max_chars)
    counters, totals = _tokenize_counter(sampled)
    return {
        tag: _rank_keywords(counter, totals.get(tag, 0), limit)
        for tag, counter in counters.items()
    }


def clean_keyword_list(rows: Any, limit: int = 50) -> List[Dict[str, Any]]:
    """过滤已存报告 JSON 中旧的关键词列表（用于兼容历史报告）。"""
    if not isinstance(rows, list):
        return []
    out = []
    seen = set()
    for item in rows:
        if isinstance(item, str):
            w, entry = item.strip(), {'word': item.strip()}
        elif isinstance(item, dict):
            w = str(item.get('word') or item.get('name') or '').strip()
            entry = dict(item)
        else:
            continue
        if not is_valid_keyword(w) or w in seen:
            continue
        seen.add(w)
        entry['word'] = w
        out.append(entry)
        if len(out) >= limit:
            break
    return out


def clean_report_wordclouds(report: Any) -> Any:
    """清洗报告 JSON 中已有的词云数据（兼容个人与双人报告，含历史报告）。"""
    if not isinstance(report, dict):
        return report
    data = report.get('report_data') if isinstance(report.get('report_data'), dict) else report
    if not isinstance(data, dict):
        return report
    deep = data.get('deep_statistics')
    if isinstance(deep, dict):
        vocab = deep.get('vocabulary')
        if isinstance(vocab, dict):
            for key in ('all_keywords', 'sent_keywords', 'received_keywords'):
                if key in vocab:
                    vocab[key] = clean_keyword_list(vocab[key], limit=50)
    kw = data.get('keywords_analysis')
    if isinstance(kw, dict) and 'shared_keywords' in kw:
        kw['shared_keywords'] = clean_keyword_list(kw['shared_keywords'], limit=50)
    return report
