#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""年度/大跨度消息的并行读取与整理（主键 id 区间分片，多进程）。

单进程从 SQLite 取 142 万行（10 列）并逐行做“本人判定 + 字数 + 群聊统计”约需 4.7s，
瓶颈是 sqlite3 逐行构造 Python 对象及解释器循环（受 GIL 限制，线程无法并行）。
这里把主键 id 空间切成多个区间交给常驻进程池并行，每个子进程只返回聚合结果与
计入统计的紧凑元组，父进程按分片顺序合并，结果与单进程逐条处理完全一致。

两阶段：
1. `scan_group_speakers`：只读群聊的 user_id / sender_id，得到每个群的发言去重人数，
   用于全局判定“大群”（>threshold 人，其他人发言不计入主统计）；
2. `scan_range`：读回区间内全部字段，在子进程内完成“是否本人 / 字数 / 群聊水合统计”，
   只为计入主统计的消息返回紧凑元组（大群他人消息只计数、不返回）。

本模块只依赖标准库与 sqlite3，子进程启动快，不依赖 Flask / 分析器包；
worker 内带父进程存活看门狗，主进程退出后自动结束，避免残留进程。
"""
import atexit
import os
import re
import sqlite3
import threading
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from typing import Any, Dict, List, Optional, Tuple

from utils.report_accumulators import BasicAccumulator, TimeAccumulator

# 微信 raw_data 中“是否本人发送”的 SQL 判定，与 _is_self_message 的 Python 规则逐条等价
# （优先级：is_sender 布尔 > direction outgoing/incoming > isSend 布尔/数字/字符串）。
WECHAT_SELF_SQL = """CASE WHEN cm.platform = 'wechat' AND cm.raw_data IS NOT NULL AND cm.raw_data <> '' THEN
  CASE
    WHEN instr(cm.raw_data, '"is_sender": true') > 0 OR instr(cm.raw_data, '"is_sender":true') > 0 THEN 1
    WHEN instr(cm.raw_data, '"is_sender": false') > 0 OR instr(cm.raw_data, '"is_sender":false') > 0 THEN 0
    WHEN instr(cm.raw_data, '"direction": "outgoing"') > 0 OR instr(cm.raw_data, '"direction":"outgoing"') > 0 THEN 1
    WHEN instr(cm.raw_data, '"direction": "incoming"') > 0 OR instr(cm.raw_data, '"direction":"incoming"') > 0 THEN 0
    WHEN instr(cm.raw_data, '"isSend": true') > 0 OR instr(cm.raw_data, '"isSend":true') > 0 THEN 1
    WHEN instr(cm.raw_data, '"isSend": false') > 0 OR instr(cm.raw_data, '"isSend":false') > 0 THEN 0
    WHEN instr(cm.raw_data, '"isSend": 1') > 0 OR instr(cm.raw_data, '"isSend":1') > 0 THEN 1
    WHEN instr(cm.raw_data, '"isSend": 0') > 0 OR instr(cm.raw_data, '"isSend":0') > 0 THEN 0
    WHEN instr(cm.raw_data, '"isSend": "1"') > 0 OR instr(cm.raw_data, '"isSend":"1"') > 0 THEN 1
    ELSE NULL END
  ELSE NULL END"""

WORD_TYPES = ('text', 'reply', 'forward')
P_SUB_RE = re.compile(r'p\[.*?\]')

# 进程数：与词云进程池同样按逻辑核数放开（实测 16 核机器 8 进程 2.1s / 12 进程 1.75s）
SCAN_WORKERS = min(12, max(2, os.cpu_count() or 4))
SCAN_CHUNKS_PER_WORKER = 3
# 小于该行数时单进程读取更划算（省去分片调度与进程间传输）
PARALLEL_MIN_ROWS = 150_000
_ROW_CHUNK = 65536

_SCAN_POOL: Optional[ProcessPoolExecutor] = None
_SCAN_POOL_PID: Optional[int] = None
_SCAN_POOL_LOCK = threading.Lock()


def word_count(message, message_type: str) -> int:
    """文本字数统计：只统计 text/reply/forward，reply 去掉 p[...] 片段。"""
    if message is None or message_type not in WORD_TYPES:
        return 0
    s = message if isinstance(message, str) else str(message)
    if 'p[' in s:
        s = P_SUB_RE.sub('', s)
    return len(s.strip())


# ---------------------------------------------------------------------- 进程池管理
def _scan_worker_init():
    import multiprocessing
    import time
    parent = multiprocessing.parent_process()
    if parent is not None:
        def _watch_parent():
            while parent.is_alive():
                time.sleep(2)
            os._exit(0)
        threading.Thread(target=_watch_parent, name='scan-parent-watch', daemon=True).start()


def _get_scan_pool() -> ProcessPoolExecutor:
    global _SCAN_POOL, _SCAN_POOL_PID
    pid = os.getpid()
    with _SCAN_POOL_LOCK:
        if _SCAN_POOL is None or _SCAN_POOL_PID != pid:
            import multiprocessing
            _SCAN_POOL = ProcessPoolExecutor(
                max_workers=SCAN_WORKERS,
                mp_context=multiprocessing.get_context('spawn'),
                initializer=_scan_worker_init,
            )
            _SCAN_POOL_PID = pid
        return _SCAN_POOL


def shutdown_scan_pool():
    global _SCAN_POOL, _SCAN_POOL_PID
    with _SCAN_POOL_LOCK:
        pool, _SCAN_POOL, _SCAN_POOL_PID = _SCAN_POOL, None, None
    if pool is not None:
        try:
            pool.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass


atexit.register(shutdown_scan_pool)


def _scan_worker_ping(index):
    return index


def warmup_scan_pool() -> bool:
    """后台预热扫描进程池，让首次报告生成不必等待子进程启动。"""
    try:
        pool = _get_scan_pool()
        list(pool.map(_scan_worker_ping, range(SCAN_WORKERS)))
        return True
    except Exception:
        shutdown_scan_pool()
        return False


def _worker_connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=30)
    conn.execute('PRAGMA busy_timeout=30000')
    try:
        conn.execute('PRAGMA cache_size=-65536')
        conn.execute('PRAGMA temp_store=MEMORY')
        # 只读扫描用 mmap：文件页在多进程间共享，不会各自复制一份到页缓存
        conn.execute('PRAGMA mmap_size=2147483648')
    except sqlite3.Error:
        pass
    return conn


# ---------------------------------------------------------------------- 子进程任务
_RETRY_MSG = ('readonly', 'read-only', 'locked', 'busy')


def _with_retry(fn, *args):
    """WAL 模式下并发建立连接偶发 readonly/locked（-wal/-shm 重建竞态），短暂退避后重试。"""
    last_exc = None
    for attempt in range(4):
        try:
            return fn(*args)
        except sqlite3.OperationalError as exc:
            msg = str(exc).lower()
            if any(tok in msg for tok in _RETRY_MSG):
                last_exc = exc
                time.sleep(0.05 * (attempt + 1))
                continue
            raise
    raise last_exc


def scan_group_speakers(args: Tuple) -> Dict[Any, List[str]]:
    return _with_retry(_scan_group_speakers_once, args)


def _scan_group_speakers_once(args: Tuple) -> Dict[Any, List[str]]:
    """第一阶段：读取区间内群聊消息的 (user_id, sender_id)，得到每个群去重后的发言人。

    实测（36 分片 × 12 进程）直接取两列在子进程里建集合 0.3s，比 SQL 内 GROUP BY 去重（0.8s）快，
    因为去重排序放进 SQL 后反而变成串行瓶颈。
    """
    db_path, id_lo, id_hi, start_dt, end_dt = args
    conn = _worker_connect(db_path)
    try:
        cur = conn.execute(
            "SELECT cm.user_id, cm.sender_id FROM chat_messages cm "
            "WHERE cm.id >= ? AND cm.id <= ? AND cm.chat_type = 'group' "
            "AND cm.timestamp >= ? AND cm.timestamp < date(?, '+1 day')",
            (id_lo, id_hi, start_dt, end_dt),
        )
        out: Dict[Any, set] = {}
        while True:
            chunk = cur.fetchmany(_ROW_CHUNK)
            if not chunk:
                break
            for uid, sender in chunk:
                # 无有效发言人的群也要登记（空集合），保证“大群判定”覆盖到所有出现过的群
                st = out.get(uid)
                if st is None:
                    st = out[uid] = set()
                s = (sender or '').strip()
                if s:
                    st.add(s)
        return {uid: list(st) for uid, st in out.items()}
    finally:
        conn.close()


def scan_range(args: Tuple) -> Dict[str, Any]:
    return _with_retry(_scan_range_once, args)


def _scan_range_once(args: Tuple) -> Dict[str, Any]:
    """第二阶段：读取区间内全部消息，完成本人判定/字数/群聊聚合，并返回计入主统计的消息元组。"""
    (db_path, id_lo, id_hi, start_dt, end_dt,
     users_map, member_map, own_ids, large_ids) = args
    conn = _worker_connect(db_path)
    try:
        query = (
            'SELECT cm.id, cm.user_id, cm.chat_type, cm.chat_name, cm.sender_id, cm.message, '
            f'cm.timestamp, cm.message_type, cm.platform, {WECHAT_SELF_SQL} '
            'FROM chat_messages cm '
            "WHERE cm.id >= ? AND cm.id <= ? AND cm.timestamp >= ? AND cm.timestamp < date(?, '+1 day')"
        )
        cur = conn.execute(query, (id_lo, id_hi, start_dt, end_dt))
        users_get = users_map.get
        member_get = member_map.get
        word_types = WORD_TYPES
        p_sub = P_SUB_RE.sub
        rows_out: List[Tuple] = []
        append = rows_out.append
        platform_count: Dict[str, int] = {}
        chat_type_count: Dict[str, int] = {}
        groups: Dict[Any, Dict[str, Any]] = {}
        # 读取时顺手完成基础统计与时间分布（原分析阶段受 GIL 限制只能串行，这里分摊到各进程）
        basic = BasicAccumulator()
        basic_add = basic.add
        time_acc = TimeAccumulator()
        time_add = time_acc.add
        excluded_other = 0
        my_private_self = 0
        raw_count = 0
        while True:
            chunk = cur.fetchmany(_ROW_CHUNK)
            if not chunk:
                break
            raw_count += len(chunk)
            for (mid, uid, chat_type, chat_name, sender_id, message,
                 ts, mtype, platform, wx_self) in chunk:
                info = users_get(uid)
                if info is None:
                    continue  # 孤儿消息：旧实现 INNER JOIN users 时被剔除
                platform = platform or 'unknown'
                mtype = mtype or 'text'
                if wx_self is not None:
                    is_self = wx_self == 1
                else:
                    sid = (sender_id or '').strip().lower()
                    is_self = sid in ('self', 'me', '我') or (not sid and platform != 'wechat')
                if not is_self and platform == 'qq' and str(sender_id) in own_ids:
                    is_self = True
                if mtype in word_types and message is not None:
                    wc = word_count(message, mtype)
                else:
                    wc = 0
                platform_count[platform] = platform_count.get(platform, 0) + 1
                chat_type_count[chat_type] = chat_type_count.get(chat_type, 0) + 1
                if chat_type == 'group':
                    g = groups.get(uid)
                    if g is None:
                        friend_name = info[0] or info[1] or '未知用户'
                        raw_name = str(chat_name or friend_name or '未知群聊').strip() or '未知群聊'
                        ident = info[2].strip()
                        g = {
                            'user_id': uid, 'group_name': raw_name, 'identifier': ident,
                            'platform': platform,
                            'db_member_count': int(member_get(ident) or 0),
                            'total_messages': 0, 'total_words': 0,
                            'my_messages': 0, 'my_words': 0,
                            'my_dates': set(), 'daily_my': {}, 'hourly_my': {},
                        }
                        groups[uid] = g
                    g['total_messages'] += 1
                    g['total_words'] += wc
                    if is_self:
                        ts_s = ts or ''
                        date_s = ts_s[:10]
                        g['my_messages'] += 1
                        g['my_words'] += wc
                        if date_s:
                            g['my_dates'].add(date_s)
                            dm = g['daily_my']
                            dm[date_s] = dm.get(date_s, 0) + 1
                        if len(ts_s) >= 13 and ts_s[11:13].isdigit():
                            hh = int(ts_s[11:13])
                            hm = g['hourly_my']
                            hm[hh] = hm.get(hh, 0) + 1
                if chat_type == 'private' and is_self:
                    my_private_self += 1
                if chat_type == 'group' and not is_self and uid in large_ids:
                    excluded_other += 1
                    continue
                friend_name = info[0] or info[1] or '未知用户'
                basic_add(wc, ts, is_self, chat_type, friend_name, uid, mtype, platform)
                time_add(ts, is_self, platform, wc)
                append((
                    mid, uid, chat_type, chat_name, sender_id, message, ts, mtype, platform,
                    wc, 1 if is_self else 0,
                    friend_name, info[2],
                ))
        return {
            'rows': rows_out,
            'raw_count': raw_count,
            'platform_count': platform_count,
            'chat_type_count': chat_type_count,
            'groups': groups,
            'excluded_other': excluded_other,
            'my_private_self': my_private_self,
            'basic_state': basic.to_state(),
            'time_state': time_acc.to_state(),
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------- 父进程编排
def _chunk_ranges(db_path: str, n_chunks: int) -> List[Tuple[int, int]]:
    conn = sqlite3.connect(db_path, timeout=30)
    try:
        lo, hi = conn.execute('SELECT MIN(id), MAX(id) FROM chat_messages').fetchone()
    finally:
        conn.close()
    if lo is None or hi is None:
        return []
    span = int(hi) - int(lo) + 1
    out = []
    for i in range(n_chunks):
        a = int(lo) + span * i // n_chunks
        b = int(lo) + span * (i + 1) // n_chunks - 1
        if i == n_chunks - 1:
            b = int(hi)
        if a <= b:
            out.append((a, b))
    return out


def load_messages_parallel(db_path: str, start_dt: str, end_dt: str,
                           users_map: Dict[Any, tuple], member_map: Dict[str, int],
                           own_ids: set, threshold: int = 80, total_count: int = 0,
                           progress=None) -> Optional[Dict[str, Any]]:
    """两阶段并行加载。progress(percent, message) 的百分比落在 4–57 区间。

    返回 {'rows', 'groups', 'platform_count', 'chat_type_count',
          'excluded_other', 'my_private_self'}；rows 为按分片顺序（即 id 升序）拼接的
    紧凑元组列表，groups 已含各群计数与 speakers（set）。
    """
    _p = progress or (lambda percent, message: None)
    db_path = os.path.abspath(db_path)
    pool = _get_scan_pool()
    ranges = _chunk_ranges(db_path, max(SCAN_WORKERS * SCAN_CHUNKS_PER_WORKER, 2))
    if not ranges:
        return None
    n_ranges = len(ranges)

    # ---- 第一阶段：群发言人集合（判定大群） ----
    sp_futs = [pool.submit(scan_group_speakers, (db_path, a, b, start_dt, end_dt))
               for a, b in ranges]
    speakers: Dict[Any, set] = {}
    done = 0
    last_pct = 4
    for fut in as_completed(sp_futs):
        part = fut.result()
        for uid, lst in part.items():
            st = speakers.get(uid)
            if st is None:
                st = speakers[uid] = set()
            st.update(lst)
        done += 1
        pct = 4 + int(4 * done / n_ranges)
        if pct != last_pct:
            last_pct = pct
            _p(pct, f'正在统计群聊人数与大群判定（{done}/{n_ranges} 个分片）...')

    large_ids = set()
    for uid, spk in speakers.items():
        info = users_map.get(uid)
        if info is None:
            continue
        db_cnt = int(member_map.get(info[2].strip()) or 0)
        if max(db_cnt, len(spk)) > threshold:
            large_ids.add(uid)

    # ---- 第二阶段：全字段扫描 + 子进程内完成统计 ----
    _p(8, f'正在并行读取消息数据 0 / {total_count:,} 条')
    futs = {}
    for idx, (a, b) in enumerate(ranges):
        fut = pool.submit(scan_range, (
            db_path, a, b, start_dt, end_dt, users_map, member_map, own_ids, large_ids))
        futs[fut] = idx
    results: List[Optional[Dict[str, Any]]] = [None] * n_ranges
    done_rows = 0
    done = 0
    last_pct = 8
    for fut in as_completed(futs):
        res = fut.result()
        results[futs[fut]] = res
        done_rows += res['raw_count']
        done += 1
        shown = min(done_rows, total_count) if total_count else done_rows
        pct = 8 + int(49 * (shown / total_count)) if total_count else 8
        if total_count and pct > 57:
            pct = 57
        if pct != last_pct or done == n_ranges:
            last_pct = pct
            _p(pct, f'正在并行读取消息数据 {shown:,} / {total_count:,} 条（已完成 {done}/{n_ranges} 个分片）')

    # ---- 合并（按分片 id 升序，保证与串行扫描顺序一致） ----
    rows_all: List[Tuple] = []
    groups: Dict[Any, Dict[str, Any]] = {}
    platform_count: Dict[str, int] = {}
    chat_type_count: Dict[str, int] = {}
    basic = BasicAccumulator()
    time_acc = TimeAccumulator()
    excluded_other = 0
    my_private_self = 0
    for res in results:
        if res is None:
            continue
        rows_all.extend(res['rows'])
        excluded_other += res['excluded_other']
        my_private_self += res['my_private_self']
        basic.merge_state(res['basic_state'])
        time_acc.merge_state(res['time_state'])
        for k, v in res['platform_count'].items():
            platform_count[k] = platform_count.get(k, 0) + v
        for k, v in res['chat_type_count'].items():
            chat_type_count[k] = chat_type_count.get(k, 0) + v
        for uid, g in res['groups'].items():
            tgt = groups.get(uid)
            if tgt is None:
                g['daily_my'] = Counter(g['daily_my'])
                g['hourly_my'] = Counter(g['hourly_my'])
                groups[uid] = g
            else:
                tgt['total_messages'] += g['total_messages']
                tgt['total_words'] += g['total_words']
                tgt['my_messages'] += g['my_messages']
                tgt['my_words'] += g['my_words']
                tgt['my_dates'] |= g['my_dates']
                tgt['daily_my'].update(g['daily_my'])
                tgt['hourly_my'].update(g['hourly_my'])
    for uid, g in groups.items():
        g['speakers'] = speakers.get(uid) or set()

    return {
        'rows': rows_all,
        'groups': groups,
        'platform_count': platform_count,
        'chat_type_count': chat_type_count,
        'excluded_other': excluded_other,
        'my_private_self': my_private_self,
        'basic_state': basic.to_state(),
        'time_state': time_acc.to_state(),
    }
