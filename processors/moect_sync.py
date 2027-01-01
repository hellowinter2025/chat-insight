#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Moect 快照直连同步引擎

通过 MoectMCP.exe 只读访问当前微信快照，把会话消息增量写入 chat_messages。
与 Moect JSON 导出共用同一套去重键（source_id = server_id / message_id），
因此两种来源可以混合使用而不会重复。
"""

import json
import logging
import os
import re
import sqlite3
from core.sqlite_options import configure_cache
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

from core.database import db_manager
from parsers.moect_mcp import MoectMCPClient, MoectMCPError, find_mcp_exe
from parsers.moect_parser import KIND_TYPE_MAP
from parsers.moect_dedup import absorb_legacy_wechat_rows, is_official_or_system_session

logger = logging.getLogger(__name__)

PAGE_SIZE = 50
BATCH_SIZE = 500
ROW_BUFFER = 2000      # 单会话内先攒批再写库，减少锁竞争
COMMIT_BATCH = 5000    # 累计写入多少行提交一次事务
MAX_WORKERS = 16       # 本机 16 线程；MCP 进程主要等待 IPC，可多开
WINDOW_THRESHOLD_PAGES = 12   # 单会话顺序翻页超过该页数后，剩余旧消息改走时间窗并行
WINDOW_WORKERS = 16           # 时间窗并行度（每个窗口一个独立 MCP 进程）

_DATE_PREFIX_RE = re.compile(r'^(\d{4})-(\d{2})-(\d{2})')


def _beijing_date(value: Any) -> Optional[date]:
    """取消息时间在 Moect 侧（北京时间）的日期。"""
    if not value:
        return None
    text = str(value).strip()
    match = _DATE_PREFIX_RE.match(text)
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            pass
    parsed = _parse_time(value)
    return parsed.date() if parsed else None


def _parse_time(value: Any) -> Optional[datetime]:
    if not value:
        return None
    text = str(value).strip()
    if text.endswith('Z'):
        text = text[:-1] + '+00:00'
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        try:
            return datetime.fromtimestamp(int(value))
        except (TypeError, ValueError, OSError, OverflowError):
            return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone().replace(tzinfo=None)
    return parsed


class MoectSyncEngine:
    """把 Moect 快照中的会话同步到本地 SQLite。"""

    def __init__(self, exe_path: Optional[str] = None, db_path: Optional[str] = None):
        self.exe_path = exe_path
        self.db_path = db_path or db_manager.db_path
        self._user_cache: Dict[str, int] = {}
        self._write_lock = threading.Lock()
        self._stats_lock = threading.Lock()
        self._clients = threading.local()
        self._all_clients: List[MoectMCPClient] = []
        self._write_conn: Optional[sqlite3.Connection] = None
        self._uncommitted_rows = 0
        self._window_slots = threading.Semaphore(WINDOW_WORKERS)

    # ------------------------------------------------------------------ 入口
    def sync(self, session_ids: Optional[Iterable[str]] = None,
             incremental: bool = True,
             workers: int = 4,
             progress_callback: Optional[Callable[[str, int, int], None]] = None) -> Dict[str, Any]:
        """同步指定会话（为空则全部）。返回统计信息。"""
        exe = self.exe_path or find_mcp_exe()
        if not exe:
            raise MoectMCPError('未找到 MoectMCP.exe，请确认已安装 Moect')

        stats = {
            'sessions_total': 0,
            'sessions_done': 0,
            'messages_seen': 0,
            'messages_imported': 0,
            'messages_duplicated': 0,
            'errors': [],
        }

        with MoectMCPClient(str(exe)) as client:
            status = client.history_status()
            if not status.get('complete', True):
                raise MoectMCPError('Moect 当前只打开了部分聊天记录，请在 Moect 中恢复完整快照后再同步')
            revision = status.get('revision')
            conversations = [
            c for c in client.all_conversations()
            if not is_official_or_system_session(c.get('session_id'), c.get('category'))
        ]
        if session_ids:
            wanted = set(session_ids)
            conversations = [c for c in conversations if c['session_id'] in wanted]

        total = len(conversations)
        stats['sessions_total'] = total
        if progress_callback:
            progress_callback(f'准备同步 {total} 个会话...', 0, total)

        local_last = self._local_last_map() if incremental else {}
        pending = []
        for conversation in conversations:
            sid = conversation['session_id']
            remote_last = _parse_time(conversation.get('last_message_at'))
            local = local_last.get(sid)
            # 快照最后一条消息时间不晚于本地 → 该会话已是最新，直接跳过
            if incremental and remote_last and local and remote_last <= local:
                stats['sessions_done'] += 1
                continue
            pending.append(conversation)

        if pending:
            workers = max(1, min(int(workers or 1), MAX_WORKERS))
            try:
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    futures = {
                        pool.submit(self._run_session, str(exe), conversation, revision, incremental): conversation
                        for conversation in pending
                    }
                    for future in as_completed(futures):
                        conversation = futures[future]
                        sid = conversation['session_id']
                        name = conversation.get('name') or sid
                        try:
                            result = future.result()
                            with self._stats_lock:
                                stats['messages_seen'] += result['seen']
                                stats['messages_imported'] += result['imported']
                                stats['messages_duplicated'] += result['duplicated']
                                stats['sessions_done'] += 1
                        except Exception as exc:  # noqa: BLE001 - 单会话失败继续同步其余会话
                            logger.error('同步会话失败 %s: %s', name, exc)
                            with self._stats_lock:
                                stats['errors'].append({'session_id': sid, 'name': name, 'error': str(exc)})
                                stats['sessions_done'] += 1
                        if progress_callback:
                            with self._stats_lock:
                                done = stats['sessions_done']
                                imported = stats['messages_imported']
                            percentage = int(done / max(total, 1) * 100)
                            progress_callback(
                                f'同步中 ({done}/{total}) {name} · 已写入 {imported} 条',
                                percentage, total,
                            )
            finally:
                self._close_thread_clients()
                self._commit_writes(force=True)
                self._close_write_conn()

        self._close_thread_clients()
        self._record_history(stats)
        return stats

    # ------------------------------------------------------------------ 线程与客户端
    def _thread_client(self, exe: str) -> MoectMCPClient:
        client = getattr(self._clients, 'client', None)
        if client is None:
            client = MoectMCPClient(exe)
            client.start()
            self._clients.client = client
            with self._stats_lock:
                self._all_clients.append(client)
        return client

    def _close_thread_clients(self):
        with self._stats_lock:
            clients, self._all_clients = self._all_clients, []
        for client in clients:
            try:
                client.close()
            except Exception:  # noqa: BLE001
                pass
        self._clients.client = None

    def _run_session(self, exe: str, conversation: Dict[str, Any], revision: Optional[str],
                     incremental: bool) -> Dict[str, int]:
        client = self._thread_client(exe)
        return self._sync_session(client, conversation, revision, incremental, exe=exe)

    # ------------------------------------------------------------------ 单会话
    def _sync_session(self, client: MoectMCPClient, conversation: Dict[str, Any],
                      revision: Optional[str], incremental: bool,
                      on_page: Optional[Callable[[int], None]] = None,
                      exe: Optional[str] = None) -> Dict[str, int]:
        sid = conversation['session_id']
        name = conversation.get('name') or sid
        category = conversation.get('category') or ''
        is_group = category == 'group' or sid.endswith('@chatroom')
        chat_type = 'group' if is_group else 'private'

        user_id = self._ensure_user(sid, name, is_group)

        known = self._known_ids(user_id) if incremental else set()
        seen = imported = duplicated = 0
        cursor = None
        pages = 0
        pending_rows: List[tuple] = []

        def flush_rows():
            nonlocal imported, duplicated
            if not pending_rows:
                return
            inserted = self._insert_rows(pending_rows)
            imported += inserted
            duplicated += len(pending_rows) - inserted
            pending_rows.clear()
            if on_page:
                on_page(imported)

        while True:
            page = client.read_messages(sid, cursor=cursor, limit=PAGE_SIZE, revision=revision)
            messages = page.get('messages') or []
            if not messages:
                break
            pages += 1

            hit_known = False
            for message in messages:
                message_id = str(message.get('message_id') or '')
                if not message_id:
                    continue
                seen += 1
                if message_id in known:
                    hit_known = True
                    duplicated += 1
                    continue
                row = self._row(user_id, sid, name, chat_type, is_group, message)
                if row:
                    pending_rows.append(row)
                    if len(pending_rows) >= ROW_BUFFER:
                        flush_rows()

            cursor = page.get('next_cursor')
            if not cursor:
                break
            # 按时间倒序翻页，遇到已存在的消息说明更早的记录已同步过
            if incremental and hit_known:
                break
            if pages > 20000:  # 安全上限，避免异常数据导致死循环
                break
            if pages >= WINDOW_THRESHOLD_PAGES:
                # 超大单会话单线程翻页极慢（每页 50 条约 0.5-1s），
                # 剩余更早的消息按时间窗拆分后并行读取，充分利用多核。
                cut_date = _beijing_date(messages[-1].get('time'))
                if cut_date is not None:
                    flush_rows()
                    # 该会话线程之后只等待时间窗结果，先释放本线程的 MCP 进程给窗口任务使用
                    try:
                        client.close()
                    except Exception:  # noqa: BLE001
                        pass
                    self._clients.client = None
                    extra = self._sync_session_windows(
                        sid, name, chat_type, is_group, revision, user_id, known,
                        cut_date, exe=exe, stop_on_known=incremental,
                    )
                    seen += extra['seen']
                    imported += extra['imported']
                    duplicated += extra['duplicated']
                    if on_page:
                        on_page(imported)
                    break

        flush_rows()
        return {'seen': seen, 'imported': imported, 'duplicated': duplicated}

    def _find_oldest_date(self, client: MoectMCPClient, session_id: str,
                          revision: Optional[str], newest_date: date) -> date:
        """二分探测会话最早一条消息的日期（Moect 侧按北京时间）。"""
        lo = date(2000, 1, 1)
        hi = newest_date
        if hi <= lo:
            return hi
        while lo < hi:
            mid = lo + (hi - lo) // 2
            page = client.read_messages(
                session_id, limit=PAGE_SIZE, start='2000-01-01',
                end=mid.isoformat(), revision=revision,
            )
            if page.get('messages'):
                hi = mid
            else:
                lo = mid + timedelta(days=1)
        return lo

    def _sync_session_windows(self, session_id: str, name: str, chat_type: str,
                              is_group: bool, revision: Optional[str], user_id: int,
                              known: set, cut_date: date,
                              exe: Optional[str] = None,
                              stop_on_known: bool = False) -> Dict[str, int]:
        """把 cut_date 及更早的消息按时间窗拆分，多进程并行拉取。"""
        exe = exe or self.exe_path or find_mcp_exe()
        if not exe:
            raise MoectMCPError('未找到 MoectMCP.exe，请确认已安装 Moect')
        exe = str(exe)

        probe = MoectMCPClient(exe)
        probe.start()
        try:
            oldest = self._find_oldest_date(probe, session_id, revision, cut_date)
        finally:
            probe.close()

        total_days = (cut_date - oldest).days + 1
        window_count = min(WINDOW_WORKERS, max(1, total_days))
        windows: List[tuple] = []
        for index in range(window_count):
            start = oldest + timedelta(days=(total_days * index) // window_count)
            end = oldest + timedelta(days=(total_days * (index + 1)) // window_count - 1)
            if start <= end:
                windows.append((start.isoformat(), end.isoformat()))

        totals = {'seen': 0, 'imported': 0, 'duplicated': 0}
        if not windows:
            return totals

        def run_window(window: tuple) -> Dict[str, int]:
            start_date, end_date = window
            with self._window_slots:
                return self._sync_window(
                    exe, session_id, name, chat_type, is_group, revision, user_id,
                    known, start_date, end_date, stop_on_known,
                )

        with ThreadPoolExecutor(max_workers=min(WINDOW_WORKERS, len(windows)),
                                thread_name_prefix='MoectWindow') as pool:
            futures = [pool.submit(run_window, window) for window in windows]
            for future in as_completed(futures):
                result = future.result()
                totals['seen'] += result['seen']
                totals['imported'] += result['imported']
                totals['duplicated'] += result['duplicated']
        return totals

    def _sync_window(self, exe: str, session_id: str, name: str, chat_type: str,
                     is_group: bool, revision: Optional[str], user_id: int,
                     known: set, start_date: str, end_date: str,
                     stop_on_known: bool = False) -> Dict[str, int]:
        """读取一个时间窗内的全部消息（时间窗内独立翻页，与其他窗口互不影响）。"""
        client = MoectMCPClient(exe)
        client.start()
        seen = imported = duplicated = 0
        pending_rows: List[tuple] = []
        cursor = None

        def flush_rows():
            nonlocal imported, duplicated
            if not pending_rows:
                return
            inserted = self._insert_rows(pending_rows)
            imported += inserted
            duplicated += len(pending_rows) - inserted
            pending_rows.clear()

        try:
            pages = 0
            while True:
                page = client.read_messages(
                    session_id, cursor=cursor, limit=PAGE_SIZE,
                    start=start_date, end=end_date, revision=revision,
                )
                messages = page.get('messages') or []
                if not messages:
                    break
                pages += 1
                hit_known = False
                for message in messages:
                    message_id = str(message.get('message_id') or '')
                    if not message_id:
                        continue
                    seen += 1
                    if message_id in known:
                        hit_known = True
                        duplicated += 1
                        continue
                    row = self._row(user_id, session_id, name, chat_type, is_group, message)
                    if row:
                        pending_rows.append(row)
                        if len(pending_rows) >= ROW_BUFFER:
                            flush_rows()
                cursor = page.get('next_cursor')
                if not cursor or pages > 20000:
                    break
                if stop_on_known and hit_known:
                    break
            flush_rows()
        finally:
            try:
                client.close()
            except Exception:  # noqa: BLE001
                pass
        return {'seen': seen, 'imported': imported, 'duplicated': duplicated}

    def _row(self, user_id: int, session_id: str, chat_name: str, chat_type: str,
             is_group: bool, message: Dict[str, Any]) -> Optional[tuple]:
        dt = _parse_time(message.get('time'))
        if dt is None:
            return None
        message_id = str(message.get('message_id'))
        kind = str(message.get('kind') or '').lower()
        msg_type = KIND_TYPE_MAP.get(kind, 'other')
        direction = str(message.get('direction') or '')
        is_sender = direction == 'outgoing'
        sender_name = str(message.get('sender') or '')
        text = message.get('text')
        content = '' if text is None else str(text)

        if is_sender or direction == 'system':
            sender_id = 'self' if is_sender else (sender_name or session_id)
        elif is_group:
            sender_id = sender_name or session_id
        else:
            sender_id = session_id

        raw = {
            'source': 'moect_mcp',
            'message_id': message_id,
            'kind': kind,
            'direction': direction,
            'sender': sender_name,
            'isSend': 1 if is_sender else 0,
            'text_truncated': bool(message.get('text_truncated')),
        }
        return (user_id, chat_type, chat_name, sender_id, content,
                dt.strftime('%Y-%m-%d %H:%M:%S'), msg_type,
                'wechat', json.dumps(raw, ensure_ascii=False, separators=(',', ':')), message_id)

    # ------------------------------------------------------------------ 数据库
    def _local_last_map(self) -> Dict[str, datetime]:
        """本地各微信会话已同步的 Moect 消息最后时间（identifier -> datetime）。

        注意：只统计带 source_id 的 Moect 记录。仅有旧版无 source_id 数据的会话
        必须视为未同步，不能因为旧数据末尾时间与快照 last_message_at 相同就整会话跳过。
        """
        conn = sqlite3.connect(self.db_path)
        try:
            rows = conn.execute('''
                SELECT u.identifier, MAX(cm.timestamp)
                FROM chat_messages cm JOIN users u ON u.id = cm.user_id
                WHERE cm.platform = 'wechat' AND cm.source_id IS NOT NULL AND cm.source_id <> ''
                GROUP BY u.identifier
            ''').fetchall()
        finally:
            conn.close()
        result = {}
        for identifier, last in rows:
            parsed = _parse_time(last)
            if identifier and parsed:
                result[identifier] = parsed
        return result

    def _known_ids(self, user_id: int) -> set:
        conn = sqlite3.connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT source_id FROM chat_messages WHERE platform = 'wechat' "
                "AND user_id = ? AND source_id IS NOT NULL",
                (user_id,),
            ).fetchall()
            return {r[0] for r in rows}
        finally:
            conn.close()

    # ------------------------------------------------------------------ 持久写连接
    def _get_write_conn_locked(self) -> sqlite3.Connection:
        conn = self._write_conn
        if conn is None:
            conn = sqlite3.connect(self.db_path, timeout=60, check_same_thread=False)
            conn.execute('PRAGMA busy_timeout=60000')
            conn.execute('PRAGMA journal_mode=WAL')
            conn.execute('PRAGMA synchronous=NORMAL')
            conn.execute('PRAGMA temp_store=MEMORY')
            configure_cache(conn)
            conn.execute('PRAGMA mmap_size=1073741824')
            conn.execute('PRAGMA wal_autocheckpoint=20000')
            self._write_conn = conn
            self._uncommitted_rows = 0
        return conn

    def _commit_writes(self, force: bool = False):
        with self._write_lock:
            conn = self._write_conn
            if conn is None:
                return
            if not force and self._uncommitted_rows < COMMIT_BATCH:
                return
            try:
                conn.commit()
                self._uncommitted_rows = 0
            except sqlite3.Error as exc:
                logger.error('提交 Moect 同步事务失败: %s', exc)
                try:
                    conn.rollback()
                    self._uncommitted_rows = 0
                except sqlite3.Error:
                    pass

    def _close_write_conn(self):
        with self._write_lock:
            conn, self._write_conn = self._write_conn, None
            self._uncommitted_rows = 0
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass

    def _insert_rows(self, rows: List[Optional[tuple]]) -> int:
        rows = [r for r in rows if r]
        if not rows:
            return 0
        with self._write_lock:
            conn = self._get_write_conn_locked()
            try:
                absorb_legacy_wechat_rows(conn, rows)
                before = conn.total_changes
                for start in range(0, len(rows), BATCH_SIZE):
                    conn.executemany('''
                        INSERT OR IGNORE INTO chat_messages
                        (user_id, chat_type, chat_name, sender_id, message, timestamp,
                         message_type, platform, raw_data, source_id)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ''', rows[start:start + BATCH_SIZE])
                self._uncommitted_rows += len(rows)
                inserted = conn.total_changes - before
                if self._uncommitted_rows >= COMMIT_BATCH:
                    conn.commit()
                    self._uncommitted_rows = 0
                return inserted
            except sqlite3.Error as exc:
                logger.error('写入 Moect 消息失败: %s', exc)
                try:
                    conn.rollback()
                except sqlite3.Error:
                    pass
                self._uncommitted_rows = 0
                raise

    def _ensure_user(self, session_id: str, name: str, is_group: bool) -> int:
        with self._write_lock:
            cached = self._user_cache.get(session_id)
            if cached is not None:
                return cached
            conn = self._get_write_conn_locked()
            row = conn.execute(
                "SELECT id FROM users WHERE platform = 'wechat' AND identifier = ?",
                (session_id,),
            ).fetchone()
            if row:
                user_id = row[0]
            else:
                real_name = f'群聊{name}' if is_group else (name or '未知用户')
                conn.execute(
                    "INSERT INTO users (platform, identifier, real_name, nickname, avatar_url) "
                    "VALUES ('wechat', ?, ?, ?, NULL) "
                    "ON CONFLICT(platform, identifier) DO UPDATE SET "
                    "real_name = excluded.real_name, "
                    "nickname = COALESCE(excluded.nickname, users.nickname)",
                    (session_id, real_name, name),
                )
                user_id = conn.execute(
                    "SELECT id FROM users WHERE platform = 'wechat' AND identifier = ?",
                    (session_id,),
                ).fetchone()[0]
            self._user_cache[session_id] = user_id
            return user_id

    def _record_history(self, stats: Dict[str, Any]):
        try:
            conn = sqlite3.connect(self.db_path, timeout=30)
            conn.execute(
                'INSERT INTO import_history (platform, file_path, file_name, message_count, status) VALUES (?, ?, ?, ?, ?)',
                ('wechat', 'moect://snapshot', f'Moect 快照同步（{stats["sessions_done"]} 个会话）',
                 stats['messages_imported'], 'success' if not stats['errors'] else 'partial'),
            )
            conn.commit()
            conn.close()
        except sqlite3.Error as exc:
            logger.debug('记录同步历史失败: %s', exc)


# ---------------------------------------------------------------------- 导出目录
def list_export_candidates(root: Optional[str]) -> List[Dict[str, Any]]:
    """列出 Moect 导出根目录下可导入的导出批次（含会话数量与导出时间）。"""
    if not root:
        return []
    root_path = Path(root)
    if not root_path.is_dir():
        return []

    candidates: List[Dict[str, Any]] = []
    roots = [root_path] + [p for p in root_path.iterdir() if p.is_dir()]
    for path in roots:
        if not path.is_dir():
            continue
        index = path / 'index.html'
        session_dirs = [p for p in path.iterdir() if p.is_dir() and any(p.glob('*.json'))]
        if not index.is_file() and not session_dirs:
            continue
        exported_at = None
        names = []
        for session_dir in session_dirs[:3]:
            for json_file in session_dir.glob('*.json'):
                try:
                    with json_file.open('r', encoding='utf-8-sig') as f:
                        head = f.read(2048)
                    marker = '"exported_at"'
                    if marker in head:
                        start = head.index(marker) + len(marker)
                        rest = head[start:].lstrip(' :"')
                        exported_at = rest.split('"')[0] or None
                except OSError:
                    pass
            names.append(session_dir.name)
        candidates.append({
            'path': str(path),
            'name': path.name,
            'session_count': len(session_dirs),
            'sessions': names,
            'exported_at': exported_at,
            'is_root': path == root_path,
        })
    candidates.sort(key=lambda c: (c.get('exported_at') or '', c['path']), reverse=True)
    return candidates


__all__ = ['MoectSyncEngine', 'list_export_candidates']
