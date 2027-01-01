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
from concurrent.futures import ProcessPoolExecutor, as_completed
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
    kw_worker_clean_tokenize as _kw_worker_clean_tokenize,
    kw_worker_warmup as _kw_worker_warmup,
)
from utils.text_clean import (
    clean_message_for_keywords,
    sample_items as _sample_items,
    DEFAULT_KEYWORD_CHAR_BUDGET,
    MAX_TEXT_CHARS,
)

# 以下为历史兼容导出：清洗正则已迁至 utils.text_clean（分词子进程也能复用）
__all__ = [
    'clean_message_for_keywords', 'is_valid_keyword',
    'extract_keywords_from_texts', 'count_keywords_from_texts',
    'extract_keywords_for_groups', 'clean_keyword_list', 'clean_report_wordclouds',
    'warmup_keyword_pool', 'DEFAULT_KEYWORD_CHAR_BUDGET', 'MAX_TEXT_CHARS', 'STOP_WORDS', 'ASCII_NOISE',
]


# ---------------------------------------------------------------------- 多进程分词
# jieba 是纯 Python 实现，受 GIL 限制线程无法加速；本机多核时用常驻进程池并行分词。
# worker 函数放在轻量模块 utils.keyword_worker，子进程不会导入 analyzers 包/数据库。
# 本机 16 逻辑核时用 12 个分词进程（留 4 个逻辑核给主进程/分析线程/系统）；
# 实测 8→12 进程词云抽取 3.6s→2.3s，再往上收益很小且内存占用更高。
_KW_WORKERS = min(12, max(2, os.cpu_count() or 4))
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


def _split_chunks(items: List[Any], workers: int) -> List[List[Any]]:
    """按文本字符数把 [(text, tags)] 均匀切成至多 workers 份，保证各分片清洗/分词耗时接近。"""
    total_chars = 0
    for text, _tags in items:
        total_chars += len(text)
    target = max(1.0, total_chars / float(max(workers, 1)))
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
    return chunks


def _clean_tokenize_parallel(items: List[Any], max_chars: int, on_progress=None):
    """把“清洗 → 抽样 → 分词”整体放进常驻进程池并行执行。

    每个分片按 总预算/分片数 抽样，合计字符量与单进程全局抽样基本一致。
    on_progress(frac, message) 在每完成一个分片时回调。
    """
    workers = min(_KW_WORKERS, max(1, len(items) // 200))
    # 分片数取进程数的 3 倍：各分片抽样后的字符量差异可达 2 倍（见 sample_items 的步长估算），
    # 细粒度分片由进程池动态调度，明显缩短慢分片造成的长尾（12 片 1.9s → 36 片 1.5s）。
    n_chunks = min(workers * 3, max(1, len(items) // 100))
    chunks = _split_chunks(items, n_chunks)
    per_budget = max(1, int(max_chars / max(1, len(chunks)))) if max_chars else 0
    pool = _get_kw_pool()
    futures = [pool.submit(_kw_worker_clean_tokenize, (chunk, per_budget)) for chunk in chunks]
    counters: Dict[str, Counter] = {}
    totals: Dict[str, int] = {}
    done = 0
    for future in as_completed(futures):
        c_map, t_map = future.result()
        for tag, words in c_map.items():
            c = counters.get(tag)
            if c is None:
                c = counters[tag] = Counter()
            c.update(words)
        for tag, n in t_map.items():
            totals[tag] = totals.get(tag, 0) + n
        done += 1
        if on_progress is not None:
            on_progress(done / float(len(futures)),
                        f"正在清洗并分词 {done}/{len(futures)} 个分片...")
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
                                max_chars: int = DEFAULT_KEYWORD_CHAR_BUDGET,
                                on_progress=None) -> List[Dict[str, Any]]:
    """从文本中抽取关键词，返回统一结构 [{'word', 'weight', 'frequency', 'count'}]。

    性能：单次清洗 + 单次分词（HMM=False）+ 手工 TF-IDF；全量文本按字符预算均匀抽样。
    文本量较大时清洗与分词都在常驻进程池并行执行；on_progress(frac, message) 上报进度。
    """
    raw_items = []
    total_chars = 0
    for t in texts or []:
        s = t if isinstance(t, str) else ('' if t is None else str(t))
        if s:
            raw_items.append((s, ('all',)))
            total_chars += len(s)
    if not raw_items:
        return []
    counters = totals = None
    if _KW_WORKERS > 1 and len(raw_items) > 500 and total_chars >= _PARALLEL_MIN_CHARS:
        try:
            counters, totals = _clean_tokenize_parallel(raw_items, max_chars, on_progress=on_progress)
        except Exception:
            _reset_kw_pool()
            counters = None
    if counters is None:
        cleaned = []
        for text, _tags in raw_items:
            c = clean_message_for_keywords(text)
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
                                max_chars: int = DEFAULT_KEYWORD_CHAR_BUDGET,
                                on_progress=None) -> Dict[str, List[Dict[str, Any]]]:
    """一次清洗 + 一次分词同时抽取多组关键词（如 全部/我发送/我接收）。

    Args:
        items: 可迭代对象，元素为 (text, tags)，tags 为分组名列表/元组
        limit: 每组返回词数
        max_chars: 送入分词器的总字符预算
        on_progress: 可选回调 on_progress(frac, message)
    Returns:
        {group_name: keyword_rows}
    """
    raw_items = []
    total_chars = 0
    for text, tags in items or []:
        if not tags:
            continue
        s = text if isinstance(text, str) else ('' if text is None else str(text))
        raw_items.append((s, tags))
        total_chars += len(s)
    if not raw_items:
        return {}
    counters = totals = None
    if _KW_WORKERS > 1 and len(raw_items) > 500 and total_chars >= _PARALLEL_MIN_CHARS:
        try:
            counters, totals = _clean_tokenize_parallel(raw_items, max_chars, on_progress=on_progress)
        except Exception:
            _reset_kw_pool()
            counters = None
    if counters is None:
        cleaned = []
        for text, tags in raw_items:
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
