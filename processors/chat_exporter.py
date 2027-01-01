import json
import os
from tempfile import NamedTemporaryFile
import sqlite3
from contextlib import closing
from core.sqlite_options import configure_cache
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from core.config import config
from core.utils import sanitize_filename


class ChatJsonExporter:
    """按同一真实姓名聚合并导出跨平台私聊聊天记录，也支持按群聊导出群消息。"""

    DEFAULT_MIN_MESSAGES = 200

    def __init__(self, db_path: Optional[str] = None, export_dir: Optional[str] = None):
        self.db_path = db_path or config.get('database.path', 'chat_analyzer.db')
        self.export_dir = Path(export_dir or config.get('export.path', 'exports'))

    def get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA busy_timeout=30000')
        conn.execute('PRAGMA synchronous=NORMAL')
        conn.execute('PRAGMA temp_store=MEMORY')
        configure_cache(conn)
        conn.execute('PRAGMA mmap_size=1073741824')
        return conn

    def get_group_candidates(self, platform: Optional[str] = None, min_messages: int = 1) -> List[Dict[str, Any]]:
        """获取可导出的群聊列表，按平台与群名聚合。"""
        platform_filter, params = self._platform_filter(platform, table_alias='cm')
        params.append(int(min_messages))

        with closing(self.get_connection()) as conn:
            rows = conn.execute(f'''
                SELECT
                    cm.platform,
                    COALESCE(NULLIF(TRIM(cm.chat_name), ''), '未命名群聊') AS chat_name,
                    COUNT(cm.id) AS message_count,
                    COUNT(DISTINCT cm.sender_id) AS sender_count,
                    MIN(cm.timestamp) AS first_message_at,
                    MAX(cm.timestamp) AS last_message_at
                FROM chat_messages cm
                WHERE cm.chat_type = 'group'
                  {platform_filter}
                GROUP BY cm.platform, COALESCE(NULLIF(TRIM(cm.chat_name), ''), '未命名群聊')
                HAVING message_count >= ?
                ORDER BY message_count DESC, cm.platform, chat_name
            ''', params).fetchall()

        return [
            {
                'group_key': self._group_key(row['platform'], row['chat_name']),
                'platform': row['platform'],
                'chat_name': row['chat_name'],
                'display_name': row['chat_name'],
                'message_count': row['message_count'],
                'sender_count': row['sender_count'],
                'first_message_at': row['first_message_at'],
                'last_message_at': row['last_message_at']
            }
            for row in rows
        ]

    def export_groups(self, group_keys: List[str], platform: Optional[str] = None, output_dir: Optional[str] = None, progress_callback: Optional[Callable[[int, int, str], None]] = None) -> Dict[str, Any]:
        """按勾选的群聊导出群消息，每个群聊一个 JSON 文件。"""
        target_dir = Path(output_dir) if output_dir else self.export_dir
        target_dir.mkdir(parents=True, exist_ok=True)

        requested_keys = {str(key) for key in group_keys if str(key).strip()}
        candidates = [item for item in self.get_group_candidates(platform=platform, min_messages=1) if item['group_key'] in requested_keys]
        missing_keys = sorted(requested_keys - {item['group_key'] for item in candidates})
        generated_files: List[Dict[str, Any]] = []
        used_names: Dict[str, int] = defaultdict(int)
        total = len(candidates)
        if progress_callback:
            progress_callback(0, total, '开始导出群聊 JSON 文件')

        for index, candidate in enumerate(candidates, start=1):
            group_name = candidate.get('display_name') or candidate['chat_name']
            if progress_callback:
                progress_callback(index - 1, total, f"正在导出群聊 {group_name}")
            payload = self.build_group_payload(candidate['platform'], candidate['chat_name'])
            if not payload['messages']:
                continue

            preferred_name = f"群聊_{payload['conversation']['group']['display_name']}"
            filename = self._unique_filename(preferred_name, used_names)
            output_path = target_dir / filename
            self._write_json(output_path, payload)
            generated_files.append({
                'group_key': candidate['group_key'],
                'display_name': payload['conversation']['group']['display_name'],
                'file_name': filename,
                'file_path': str(output_path),
                'message_count': payload['conversation']['message_count'],
                'platforms': [candidate['platform']],
                'type': 'group'
            })
            if progress_callback:
                progress_callback(index, total, f"已导出群聊 {group_name}")

        index_payload = {
            'exported_at': datetime.now().isoformat(timespec='seconds'),
            'platform': platform or 'all',
            'chat_type': 'group',
            'requested_group_count': len(requested_keys),
            'missing_group_keys': missing_keys,
            'export_dir': str(target_dir),
            'file_count': len(generated_files),
            'files': generated_files
        }
        self._write_json(target_dir / 'group_index.json', index_payload)

        return {
            'status': 'success',
            'export_dir': str(target_dir),
            'file_count': len(generated_files),
            'files': generated_files,
            'index_file': str(target_dir / 'group_index.json'),
            'missing_group_keys': missing_keys
        }

    def get_export_candidates(self, platform: Optional[str] = None, min_messages: int = DEFAULT_MIN_MESSAGES) -> List[Dict[str, Any]]:
        """获取默认可导出的私聊用户：所有平台合计或任一平台私聊消息数超过阈值。"""
        platform_filter, params = self._platform_filter(platform, table_alias='cm')

        with closing(self.get_connection()) as conn:
            rows = conn.execute(f'''
                WITH msg_agg AS (
                    SELECT
                        cm.user_id,
                        COUNT(*) AS message_count,
                        MIN(cm.timestamp) AS first_message_at,
                        MAX(cm.timestamp) AS last_message_at
                    FROM chat_messages cm
                    WHERE cm.chat_type = 'private'
                      {platform_filter}
                    GROUP BY cm.user_id
                ),
                private_user_stats AS (
                    SELECT
                        u.id AS user_id,
                        u.platform,
                        u.identifier,
                        u.real_name,
                        u.nickname,
                        a.message_count,
                        a.first_message_at,
                        a.last_message_at
                    FROM msg_agg a
                    JOIN users u ON u.id = a.user_id
                ), person_stats AS (
                    SELECT
                        COALESCE(NULLIF(TRIM(real_name), ''), NULLIF(TRIM(nickname), ''), identifier) AS person_key,
                        SUM(message_count) AS total_messages,
                        MAX(message_count) AS max_platform_messages,
                        COUNT(DISTINCT platform) AS platform_count,
                        MIN(first_message_at) AS first_message_at,
                        MAX(last_message_at) AS last_message_at
                    FROM private_user_stats
                    GROUP BY person_key
                    HAVING total_messages > ? OR max_platform_messages > ?
                )
                SELECT
                    pus.*,
                    ps.person_key,
                    ps.total_messages,
                    ps.max_platform_messages,
                    ps.platform_count,
                    ps.first_message_at AS person_first_message_at,
                    ps.last_message_at AS person_last_message_at
                FROM private_user_stats pus
                JOIN person_stats ps
                  ON ps.person_key = COALESCE(NULLIF(TRIM(pus.real_name), ''), NULLIF(TRIM(pus.nickname), ''), pus.identifier)
                ORDER BY ps.total_messages DESC, ps.person_key, pus.platform
            ''', (*params, int(min_messages), int(min_messages))).fetchall()

        grouped: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            person_key = row['person_key']
            if person_key not in grouped:
                grouped[person_key] = {
                    'person_key': person_key,
                    'display_name': self._choose_display_name(row['real_name'], row['nickname'], row['identifier']),
                    'total_messages': row['total_messages'],
                    'max_platform_messages': row['max_platform_messages'],
                    'platform_count': row['platform_count'],
                    'first_message_at': row['person_first_message_at'],
                    'last_message_at': row['person_last_message_at'],
                    'platforms': []
                }
            grouped[person_key]['platforms'].append({
                'user_id': row['user_id'],
                'platform': row['platform'],
                'identifier': row['identifier'],
                'real_name': row['real_name'],
                'nickname': row['nickname'],
                'message_count': row['message_count'],
                'first_message_at': row['first_message_at'],
                'last_message_at': row['last_message_at']
            })

        return list(grouped.values())

    def export_all(self, platform: Optional[str] = None, min_messages: int = DEFAULT_MIN_MESSAGES, output_dir: Optional[str] = None, progress_callback: Optional[Callable[[int, int, str], None]] = None) -> Dict[str, Any]:
        """批量导出所有候选私聊用户，每个人一个 JSON 文件。"""
        target_dir = Path(output_dir) if output_dir else self.export_dir
        target_dir.mkdir(parents=True, exist_ok=True)

        candidates = self.get_export_candidates(platform=platform, min_messages=min_messages)
        generated_files: List[Dict[str, Any]] = []
        used_names: Dict[str, int] = defaultdict(int)
        total = len(candidates)
        if progress_callback:
            progress_callback(0, total, '开始导出 JSON 文件')

        for index, candidate in enumerate(candidates, start=1):
            if progress_callback:
                progress_callback(index - 1, total, f"正在导出 {candidate.get('display_name') or candidate['person_key']}")
            payload = self.build_person_payload(candidate['person_key'], platform=platform, min_messages=min_messages)
            if not payload['messages']:
                continue

            preferred_name = self._preferred_file_name(payload)
            filename = self._unique_filename(preferred_name, used_names)
            output_path = target_dir / filename
            self._write_json(output_path, payload)
            contact_name = payload['conversation']['with']['display_name']
            generated_files.append({
                'person_key': candidate['person_key'],
                'display_name': contact_name,
                'file_name': filename,
                'file_path': str(output_path),
                'message_count': payload['conversation']['message_count'],
                'platforms': list(payload['conversation']['platforms'].keys())
            })
            if progress_callback:
                progress_callback(index, total, f"已导出 {contact_name}")

        index_payload = {
            'exported_at': datetime.now().isoformat(timespec='seconds'),
            'platform': platform or 'all',
            'min_messages': int(min_messages),
            'export_dir': str(target_dir),
            'file_count': len(generated_files),
            'files': generated_files
        }
        self._write_json(target_dir / 'index.json', index_payload)

        return {
            'status': 'success',
            'export_dir': str(target_dir),
            'file_count': len(generated_files),
            'files': generated_files,
            'index_file': str(target_dir / 'index.json')
        }

    def export_person(self, person_key: str, platform: Optional[str] = None, output_dir: Optional[str] = None, min_messages: int = DEFAULT_MIN_MESSAGES) -> Dict[str, Any]:
        """导出单个人的跨平台私聊记录。"""
        target_dir = Path(output_dir) if output_dir else self.export_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        payload = self.build_person_payload(person_key, platform=platform, min_messages=min_messages)
        if not payload['messages']:
            raise ValueError(f'没有找到可导出的私聊记录: {person_key}')

        file_name = self._unique_filename(self._preferred_file_name(payload), defaultdict(int))
        output_path = target_dir / file_name
        self._write_json(output_path, payload)
        return {
            'status': 'success',
            'file_path': str(output_path),
            'file_name': file_name,
            'message_count': payload['conversation']['message_count'],
            'platforms': list(payload['conversation']['platforms'].keys())
        }

    def build_person_payload(self, person_key: str, platform: Optional[str] = None, min_messages: int = DEFAULT_MIN_MESSAGES) -> Dict[str, Any]:
        """构建单个人完整导出内容，包含同一真实姓名在所有平台的私聊消息。"""
        platform_filter, params = self._platform_filter(platform, table_alias='cm')
        params.insert(0, person_key)

        with closing(self.get_connection()) as conn:
            user_rows = conn.execute(f'''
                SELECT
                    u.id,
                    u.platform,
                    u.identifier,
                    u.real_name,
                    u.nickname,
                    u.avatar_url,
                    COUNT(cm.id) AS message_count,
                    MIN(cm.timestamp) AS first_message_at,
                    MAX(cm.timestamp) AS last_message_at
                FROM users u
                JOIN chat_messages cm ON cm.user_id = u.id
                WHERE cm.chat_type = 'private'
                  AND COALESCE(NULLIF(TRIM(u.real_name), ''), NULLIF(TRIM(u.nickname), ''), u.identifier) = ?
                  {platform_filter}
                GROUP BY u.id, u.platform, u.identifier, u.real_name, u.nickname, u.avatar_url
                ORDER BY u.platform, u.identifier
            ''', params).fetchall()

            user_ids = [row['id'] for row in user_rows]
            message_rows = []
            if user_ids:
                placeholders = ','.join('?' for _ in user_ids)
                message_rows = conn.execute(f'''
                    SELECT
                        cm.id,
                        cm.user_id,
                        cm.platform,
                        cm.chat_type,
                        cm.chat_name,
                        cm.sender_id,
                        cm.message,
                        cm.timestamp,
                        cm.message_type,
                        cm.raw_data,
                        u.identifier,
                        u.real_name,
                        u.nickname
                    FROM chat_messages cm
                    JOIN users u ON u.id = cm.user_id
                    WHERE cm.chat_type = 'private'
                      AND cm.user_id IN ({placeholders})
                    ORDER BY cm.timestamp ASC, CASE cm.platform WHEN 'wechat' THEN 0 WHEN 'qq' THEN 1 ELSE 2 END, cm.id ASC
                ''', user_ids).fetchall()

        contacts = [self._contact_from_row(row) for row in user_rows]
        messages = [self._message_from_row(row) for row in message_rows]
        platform_counts = self._platform_counts(messages)
        display_name = self._choose_best_display_name(contacts, person_key)
        first_message_at = min((message['time'] for message in messages if message.get('time')), default=None)
        last_message_at = max((message['time'] for message in messages if message.get('time')), default=None)

        return {
            'schema_version': '2.0',
            'metadata': {
                'exported_at': datetime.now().isoformat(timespec='seconds'),
                'source': 'ChatHistory Analyze',
                'options': {
                    'platform': platform or 'all',
                    'min_messages': int(min_messages),
                    'chat_type': 'private',
                    'aggregation_key': 'real_name_or_nickname_or_identifier'
                }
            },
            'conversation': {
                'type': 'private',
                'with': {
                    'key': person_key,
                    'display_name': display_name,
                    'file_name_basis': 'real_name' if any(c.get('real_name') for c in contacts) else 'nickname',
                    'identities': contacts
                },
                'message_count': len(messages),
                'platforms': platform_counts,
                'time_range': {
                    'start': first_message_at,
                    'end': last_message_at
                },
                'sender_counts': self._sender_counts(messages)
            },
            'participants': {
                'me': {
                    'role': 'me',
                    'display_name': '我'
                },
                'contact': {
                    'role': 'contact',
                    'display_name': display_name,
                    'identities': contacts
                }
            },
            'messages': messages
        }

    def build_group_payload(self, platform: str, chat_name: str) -> Dict[str, Any]:
        """构建单个群聊完整导出内容。"""
        with closing(self.get_connection()) as conn:
            message_rows = conn.execute('''
                SELECT
                    cm.id,
                    cm.user_id,
                    cm.platform,
                    cm.chat_type,
                    cm.chat_name,
                    cm.sender_id,
                    cm.message,
                    cm.timestamp,
                    cm.message_type,
                    cm.raw_data,
                    u.identifier,
                    u.real_name,
                    u.nickname
                FROM chat_messages cm
                LEFT JOIN users u ON u.id = cm.user_id
                WHERE cm.chat_type = 'group'
                  AND cm.platform = ?
                  AND COALESCE(NULLIF(TRIM(cm.chat_name), ''), '未命名群聊') = ?
                ORDER BY cm.timestamp ASC, cm.id ASC
            ''', (platform, chat_name)).fetchall()

        messages = [self._message_from_row(row) for row in message_rows]
        platform_counts = self._platform_counts(messages)
        sender_counts = self._sender_counts(messages)
        first_message_at = min((message['time'] for message in messages if message.get('time')), default=None)
        last_message_at = max((message['time'] for message in messages if message.get('time')), default=None)
        participants = self._group_participants(message_rows)

        return {
            'schema_version': '2.0',
            'metadata': {
                'exported_at': datetime.now().isoformat(timespec='seconds'),
                'source': 'ChatHistory Analyze',
                'options': {
                    'platform': platform,
                    'chat_type': 'group',
                    'aggregation_key': 'platform_and_chat_name'
                }
            },
            'conversation': {
                'type': 'group',
                'group': {
                    'key': self._group_key(platform, chat_name),
                    'display_name': chat_name,
                    'platform': platform
                },
                'message_count': len(messages),
                'platforms': platform_counts,
                'time_range': {
                    'start': first_message_at,
                    'end': last_message_at
                },
                'sender_counts': sender_counts
            },
            'participants': participants,
            'messages': messages
        }

    def _platform_filter(self, platform: Optional[str], table_alias: str = 'cm') -> Tuple[str, List[Any]]:
        if platform and platform != 'all':
            return f"AND {table_alias}.platform = ?", [platform]
        return '', []

    def _contact_from_row(self, row: sqlite3.Row) -> Dict[str, Any]:
        contact = {
            'platform': row['platform'],
            'identifier': row['identifier'],
            'name': self._choose_display_name(row['real_name'], row['nickname'], row['identifier']),
            'message_count': row['message_count'],
            'time_range': {
                'start': row['first_message_at'],
                'end': row['last_message_at']
            }
        }
        if row['real_name']:
            contact['real_name'] = row['real_name']
        if row['nickname']:
            contact['nickname'] = row['nickname']
        if row['avatar_url']:
            contact['avatar_url'] = row['avatar_url']
        return contact

    def _message_from_row(self, row: sqlite3.Row) -> Dict[str, Any]:
        raw_data = self._parse_raw_data(row['raw_data'])
        sender = self._sender_role(row, raw_data)
        message = {
            'time': row['timestamp'],
            'platform': row['platform'],
            'sender': sender,
            'sender_name': self._sender_name(row, raw_data, sender),
            'type': row['message_type'] or 'unknown',
            'text': row['message'] or ''
        }
        source_id = self._source_message_id(raw_data)
        if source_id:
            message['source_id'] = source_id
        return message

    def _parse_raw_data(self, raw_data: Optional[str]) -> Any:
        if not raw_data:
            return None
        try:
            return json.loads(raw_data)
        except (TypeError, json.JSONDecodeError):
            return raw_data

    def _platform_counts(self, messages: Iterable[Dict[str, Any]]) -> Dict[str, int]:
        counts: Dict[str, int] = defaultdict(int)
        for message in messages:
            counts[message['platform']] += 1
        return dict(sorted(counts.items()))

    def _sender_counts(self, messages: Iterable[Dict[str, Any]]) -> Dict[str, int]:
        counts: Dict[str, int] = defaultdict(int)
        for message in messages:
            counts[message.get('sender') or 'unknown'] += 1
        return dict(sorted(counts.items()))

    def _sender_role(self, row: sqlite3.Row, raw_data: Any) -> str:
        if self._is_self_message(row, raw_data):
            return 'me'
        return 'contact'

    def _is_self_message(self, row: sqlite3.Row, raw_data: Any) -> bool:
        platform = str(row['platform'] or '').strip().lower()
        if isinstance(raw_data, dict):
            # Moect 导出 / MCP 同步格式
            if isinstance(raw_data.get('is_sender'), bool):
                return raw_data['is_sender']
            if raw_data.get('direction') in ('outgoing', 'incoming'):
                return raw_data['direction'] == 'outgoing'
            is_send = raw_data.get('isSend')
            if isinstance(is_send, bool):
                return is_send
            if isinstance(is_send, (int, float)):
                return int(is_send) == 1
            if isinstance(is_send, str) and is_send.strip():
                return is_send.strip().lower() in {'1', 'true', 'yes', 'y'}

        sender_id = str(row['sender_id'] or '').strip().lower()
        if sender_id in {'self', 'me', '我'}:
            return True
        if platform == 'wechat' and sender_id == '':
            return False
        identifier = str(row['identifier'] or '').strip().lower()
        return row['chat_type'] == 'private' and bool(identifier and sender_id != '' and sender_id != identifier)

    def _sender_name(self, row: sqlite3.Row, raw_data: Any, sender: str) -> str:
        if sender == 'me':
            if str(row['platform'] or '').strip().lower() == 'wechat' and isinstance(raw_data, dict):
                name = str(raw_data.get('senderDisplayName') or '').strip()
                if name:
                    return name
            return '我'
        if isinstance(raw_data, dict):
            name = str(raw_data.get('senderDisplayName') or raw_data.get('senderNickname') or raw_data.get('group_card') or raw_data.get('nick') or raw_data.get('sender_name') or raw_data.get('sender') or '').strip()
            if name:
                return name
        if row['chat_type'] == 'group':
            return row['sender_id'] or '未知成员'
        return self._choose_display_name(row['real_name'], row['nickname'], row['sender_id'] or row['identifier'])

    def _group_participants(self, rows: Iterable[sqlite3.Row]) -> Dict[str, Dict[str, Any]]:
        participants: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            raw_data = self._parse_raw_data(row['raw_data'])
            sender_id = str(row['sender_id'] or '').strip() or 'unknown'
            sender = self._sender_role(row, raw_data)
            key = 'me' if sender == 'me' else sender_id
            if key not in participants:
                participants[key] = {
                    'role': sender,
                    'sender_id': sender_id,
                    'display_name': self._sender_name(row, raw_data, sender),
                    'message_count': 0
                }
            participants[key]['message_count'] += 1
        return dict(sorted(participants.items(), key=lambda item: item[1]['message_count'], reverse=True))

    def _group_key(self, platform: str, chat_name: str) -> str:
        return f"{platform}::{chat_name}"

    def _source_message_id(self, raw_data: Any) -> Optional[str]:
        if not isinstance(raw_data, dict):
            return None
        for field in ('platformMessageId', 'msgId', 'msgid', 'messageId', 'id', 'localId'):
            value = raw_data.get(field)
            if value is not None and str(value).strip() != '':
                return str(value)
        return None

    def _choose_best_display_name(self, contacts: List[Dict[str, Any]], fallback: str) -> str:
        for field in ('real_name', 'nickname', 'name', 'identifier'):
            for contact in contacts:
                value = (contact.get(field) or '').strip()
                if value:
                    return value
        return fallback

    def _choose_display_name(self, real_name: Optional[str], nickname: Optional[str], identifier: Optional[str]) -> str:
        return (real_name or '').strip() or (nickname or '').strip() or (identifier or '').strip() or 'unknown'

    def _preferred_file_name(self, payload: Dict[str, Any]) -> str:
        contact_info = payload.get('conversation', {}).get('with', {})
        contacts = contact_info.get('identities', [])
        for field in ('real_name', 'nickname', 'name'):
            for contact in contacts:
                value = (contact.get(field) or '').strip()
                if value:
                    return value
        return contact_info.get('display_name') or contact_info.get('key') or 'unknown'

    def _unique_filename(self, name: str, used_names: Dict[str, int]) -> str:
        base = sanitize_filename(name) or 'unknown'
        # Preserve both the index files and identities differing only in case on Windows.
        candidate = base
        number = 1
        while candidate.casefold() in {'index', 'group_index'} or candidate.casefold() in used_names:
            number += 1
            candidate = f"{base}_{number}"
        used_names[candidate.casefold()] = 1
        return f"{candidate}.json"

    def _write_json(self, path: Path, data: Dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = NamedTemporaryFile(mode='w', dir=path.parent, encoding='utf8', delete=False)
        try:
            with tmp:
                json.dump(data, tmp, ensure_ascii=False, indent=2, default=str)
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
