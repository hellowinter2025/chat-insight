"""QCE 直连同步引擎：仅读取本机 QQ 已缓存消息入库，不拉取云端漫游。

实现要点（账号安全优先）：
- 不走 QCE `/api/messages/fetch`（其内部 `getMsgsBySeqRange` 与群聊序列缺口修复
  `repair_group_message_sequence` 会向腾讯服务器拉取漫游/缺失消息）。
- 改走 QCE NapCat 本地桥接 `MsgService.queryMsgsWithFilterEx`（QQ 内核本地 SQLite
  过滤查询），本机没有的历史消息直接跳过，绝不向云端补拉。
- 不下载图片、语音、视频、文件等媒体资源；仅在用户表中保存头像 URL 字符串供前端按需显示。
"""
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from parsers.qce_client import QCEBridgeClient, QCEClient, QCEError, find_bridge_endpoint
from parsers.qq_parser import QQMessageStore, normalize_qq_raw_message


class QCESyncEngine:
    def __init__(self, client: Optional[QCEClient] = None, db_path: Optional[str] = None):
        self.client = client or QCEClient()
        self.db_path = db_path

    def list_sessions(self) -> List[Dict[str, Any]]:
        """获取好友+群聊会话列表并标注本地已同步情况。"""
        info = self.client.system_info()
        nap = info.get('napcat') or {}
        self_info = nap.get('selfInfo') or {}
        friends = self.client.friends()
        groups = self.client.groups()

        sessions: List[Dict[str, Any]] = []
        for g in groups:
            code = str(g.get('groupCode') or '').strip()
            if not code:
                continue
            name = g.get('groupName') or code
            sessions.append({
                'key': f"g_{code}", 'chat_type': 2, 'peer_uid': code,
                'name': name, 'kind': 'group', 'member_count': g.get('memberCount'),
                'avatar_url': g.get('avatarUrl') or '', 'identifier': code,
            })
        for f in friends:
            uid = str(f.get('uid') or '').strip()
            uin = str(f.get('uin') or '').strip()
            if not uid and not uin:
                continue
            name = f.get('remark') or f.get('nick') or uin or uid
            sessions.append({
                'key': f"f_{uid or uin}", 'chat_type': 1, 'peer_uid': uid or uin,
                'name': name, 'kind': 'friend', 'uin': uin, 'uid': uid,
                'avatar_url': f.get('avatarUrl') or '', 'identifier': uin or uid,
            })

        # 关联本地 QQ 消息统计（先聚合再映射，避免 50 万行 JOIN）
        local_by_id: Dict[str, Dict[str, Any]] = {}
        try:
            import sqlite3
            conn = sqlite3.connect(self.db_path) if self.db_path else __import__(
                'core.database', fromlist=['db_manager']
            ).db_manager.get_connection()
            rows = conn.execute(
                "SELECT user_id, COUNT(*), MAX(timestamp) FROM chat_messages "
                "WHERE platform = 'qq' GROUP BY user_id"
            ).fetchall()
            ident_map = dict(conn.execute("SELECT id, identifier FROM users WHERE platform = 'qq'").fetchall())
            conn.close()
            for uid, cnt, last in rows:
                if ident_map.get(uid):
                    local_by_id[str(ident_map[uid])] = {'messages': cnt, 'last': last}
        except Exception:
            pass

        for s in sessions:
            info_local = local_by_id.get(str(s['identifier'])) or {}
            s['local_messages'] = info_local.get('messages', 0)
            s['local_last'] = info_local.get('last')
        return sessions, self_info

    def sync(self, session_keys: Optional[List[str]] = None, chat_types: Optional[List[int]] = None,
             incremental: bool = False, overlap_days: int = 3, workers: int = 2,
             progress_callback: Optional[Callable] = None) -> Dict[str, Any]:
        started = time.time()
        sessions, self_info = self.list_sessions()
        if chat_types:
            sessions = [s for s in sessions if s['chat_type'] in chat_types]
        if session_keys:
            wanted = set(session_keys)
            # 兼容传入 peer_uid 或 key
            sessions = [s for s in sessions if s['key'] in wanted or s['peer_uid'] in wanted]

        self_uid = str(self_info.get('uid') or '').strip() or None
        self_uin = str(self_info.get('uin') or '').strip() or None
        if session_keys and not sessions:
            raise QCEError('没有找到与所选条件匹配的会话')

        # 必须在启动同步前确认本地桥接可用；不可用直接报错，绝不回退到云端/漫游接口
        bridge_endpoint = find_bridge_endpoint()
        if not bridge_endpoint:
            raise QCEError(
                '未连接到 QCE 本地桥接（127.0.0.1:40654），无法执行纯本机缓存查询。'
                '请先在页面启动 QCE 并确认 NapCat 在线后重试（已禁用云端漫游拉取，不会自动回退）。'
            )

        total_sessions = len(sessions)
        stats = {
            'sessions_total': total_sessions, 'sessions_done': 0,
            'messages_read': 0, 'messages_imported': 0, 'errors': 0, 'error_details': [],
        }
        if total_sessions == 0:
            return stats

        store = QQMessageStore(self.db_path)
        write_lock = threading.Lock()
        stats_lock = threading.Lock()
        overlap_ms = max(0, int(overlap_days)) * 86400 * 1000
        max_workers = min(8, max(1, int(workers)))

        def _to_ms(ts_val) -> int:
            try:
                v = float(ts_val)
            except (TypeError, ValueError):
                return 0
            return int(v * 1000) if v < 100_000_000_000 else int(v)

        def report_progress():
            if not progress_callback:
                return
            with stats_lock:
                done = stats['sessions_done']
                imported = stats['messages_imported']
                last_err = stats['error_details'][-1] if stats['error_details'] else None
            pct = int(done / total_sessions * 100)
            extra = f"，最近错误: {last_err}" if last_err else ''
            progress_callback(
                f"QCE 本地同步中 ({done}/{total_sessions} 会话完成) · "
                f"已写入 {imported:,} 条（仅本机缓存，不拉云端）{extra}",
                pct, total_sessions,
            )

        def sync_one(session: Dict[str, Any]) -> None:
            bridge = QCEBridgeClient(endpoint=bridge_endpoint)
            try:
                local_last_ms = 0
                if session.get('local_last'):
                    try:
                        local_last_ms = _to_ms(
                            datetime.fromisoformat(
                                str(session['local_last']).replace('/', '-').replace('T', ' ')
                            ).timestamp()
                        )
                    except ValueError:
                        local_last_ms = 0
                start_ms = max(0, local_last_ms - overlap_ms) if (incremental and local_last_ms) else 0
                end_ms = int(time.time() * 1000) + 60_000

                session_imported = 0
                last_report = time.time()
                for raw_list in bridge.iter_local_message_pages(
                    session['chat_type'], session['peer_uid'],
                    start_ms=start_ms, end_ms=end_ms, page_size=500,
                ):
                    items = []
                    for raw in raw_list:
                        try:
                            norm = normalize_qq_raw_message(raw, self_uin, self_uid)
                            if norm['content'] or norm['message_type'] != 'text':
                                items.append(norm)
                        except Exception:
                            continue

                    if items:
                        with write_lock:
                            _, inserted = store.insert_normalized(
                                str(session['identifier']), session['name'],
                                is_group=(session['chat_type'] == 2),
                                items=items, avatar=session.get('avatar_url') or '',
                            )
                        session_imported += inserted
                        with stats_lock:
                            stats['messages_read'] += len(items)
                            stats['messages_imported'] += inserted

                    if progress_callback and time.time() - last_report >= 2.0:
                        last_report = time.time()
                        report_progress()

                with write_lock:
                    store.record_history(
                        f"QCE本地同步_{session['name']}", session_imported, 'success',
                        f"qce-local://{session['chat_type']}/{session['peer_uid']}",
                    )
            except Exception as exc:
                with stats_lock:
                    stats['errors'] += 1
                    if len(stats['error_details']) < 10:
                        stats['error_details'].append(f"{session['name']}: {exc}")
            finally:
                bridge.close()
                with stats_lock:
                    stats['sessions_done'] += 1
                report_progress()

        try:
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                futures = [pool.submit(sync_one, s) for s in sessions]
                for future in as_completed(futures):
                    future.result()
        finally:
            store.close()

        stats['duration_seconds'] = round(time.time() - started, 2)
        store_hist = QQMessageStore(self.db_path)
        store_hist.record_history(
            f"QCE本地批量同步({stats['sessions_done']}个会话)", stats['messages_imported'],
            'success' if not stats['errors'] else 'partial', 'qce-local://sync',
        )
        store_hist.close()
        return stats
