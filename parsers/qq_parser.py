import hashlib
import json
import os
import re
import sqlite3
from core.sqlite_options import configure_cache
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple

from core.config import config
from core.database import db_manager
from core.utils import (
    safe_json_load, is_group_chat, extract_message_content,
    normalize_uin, timestamp_to_datetime, get_memory_usage, MESSAGE_TYPES,
)


_QCE_TYPE_MAP = {
    'audio': 'voice', 'forward': 'chatrecord', 'json': 'link',
    'text': 'text', 'image': 'image', 'video': 'video', 'file': 'file',
    'system': 'system', 'reply': 'reply', 'voice': 'voice',
    'emoji': 'emoji', 'chatrecord': 'chatrecord', 'link': 'link',
}


def qq_message_type(raw_type) -> str:
    """将 QCE CleanMessage.type / type_N / 数字映射到统一类型。"""
    s = str(raw_type or '').strip().lower()
    if s in _QCE_TYPE_MAP:
        return _QCE_TYPE_MAP[s]
    if s in MESSAGE_TYPES:
        return MESSAGE_TYPES[s]
    return s if s else 'unknown'


def _strip_xml_tags(xml_text: str) -> str:
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', xml_text or '')).strip()


def _gray_tip_text(gtip: Dict[str, Any]) -> str:
    revoke = gtip.get('revokeElement') or {}
    if revoke.get('operatorName') or revoke.get('operatorNick'):
        who = revoke.get('operatorName') or revoke.get('operatorNick')
        suffix = (revoke.get('wording') or '').strip()
        orig = revoke.get('origMsgSenderName') or revoke.get('origMsgSenderNick') or ''
        if who and orig and who != orig:
            return f"{who} 撤回了 {orig} 的一条消息" + (f"（{suffix}）" if suffix else '')
        return f"{who} 撤回了一条消息" + (f"（{suffix}）" if suffix else '')
    xml_obj = gtip.get('xmlElement') or {}
    for key in ('content', 'xmlStr'):
        if xml_obj.get(key):
            text = _strip_xml_tags(str(xml_obj[key]))
            if text:
                return text
    json_obj = gtip.get('jsonGrayTipElement') or {}
    raw_json = json_obj.get('jsonStr')
    if raw_json:
        try:
            data = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
            parts = []
            for item in data.get('items', []):
                parts.append(str(item.get('txt') or item.get('nm') or ''))
            text = ''.join(parts).strip()
            if text:
                return text
        except Exception:
            pass
        if isinstance(raw_json, str):
            return _strip_xml_tags(raw_json)
    return '[系统提示]'


def parse_nt_elements(elements: Any) -> Tuple[str, str]:
    """从 NapCat RawMessage.elements 提取 (可读文本, 统一消息类型)。"""
    if not isinstance(elements, list) or not elements:
        return '', 'system'
    texts = []
    types = set()
    has_reply = False
    for el in elements:
        if not isinstance(el, dict):
            continue
        if el.get('grayTipElement'):
            t = _gray_tip_text(el['grayTipElement'])
            if t:
                texts.append(t)
            types.add('system')
        elif el.get('textElement') is not None:
            te = el.get('textElement') or {}
            c = te.get('content')
            if c:
                texts.append(str(c))
            types.add('text')
        elif el.get('replyElement') is not None:
            has_reply = True
            types.add('reply')
            re_obj = el.get('replyElement') or {}
            rt = re_obj.get('sourceMsgText')
            if rt:
                texts.append(f"[回复 {str(rt)[:60]}]")
        elif el.get('picElement') is not None:
            texts.append('[图片]')
            types.add('image')
        elif el.get('marketFaceElement') is not None:
            mf = el.get('marketFaceElement') or {}
            texts.append(str(mf.get('faceName') or '[表情]'))
            types.add('emoji')
        elif el.get('faceElement') is not None:
            fe = el.get('faceElement') or {}
            texts.append(str(fe.get('faceText') or f"[表情#{fe.get('faceIndex', '')}]"))
            types.add('emoji')
        elif el.get('pttElement') is not None:
            dur = (el.get('pttElement') or {}).get('duration')
            texts.append(f"[语音 {dur}s]" if dur else '[语音]')
            types.add('voice')
        elif el.get('videoElement') is not None:
            texts.append('[视频]')
            types.add('video')
        elif el.get('fileElement') is not None:
            fname = (el.get('fileElement') or {}).get('fileName')
            texts.append(f"[文件] {fname}" if fname else '[文件]')
            types.add('file')
        elif el.get('arkElement') is not None or el.get('arkMsgElement') is not None:
            texts.append('[卡片消息]')
            types.add('link')
        elif el.get('multiForwardMsgElement') is not None:
            texts.append('[聊天记录]')
            types.add('chatrecord')
        elif el.get('walletElement') is not None:
            wt = (el.get('walletElement') or {}).get('title') or '红包'
            texts.append(f'[红包] {wt}')
            types.add('hongbao')
        elif el.get('avRecordElement') is not None or el.get('videoCallElement') is not None:
            texts.append('[通话记录]')
            types.add('system')

    if types == {'text'}:
        msg_type = 'text'
    elif 'system' in types and len(types) == 1:
        msg_type = 'system'
    elif has_reply:
        msg_type = 'reply'
    elif len(types) == 1 and types <= {'image', 'emoji', 'voice', 'video', 'file', 'link', 'chatrecord', 'hongbao'}:
        msg_type = next(iter(types))
    elif types & {'image', 'emoji', 'video', 'voice', 'file'} and not types - {'text', 'image', 'emoji', 'video', 'voice', 'file', 'reply'}:
        msg_type = 'image' if 'image' in types else next(iter(types & {'emoji', 'video', 'voice', 'file'}))
    else:
        msg_type = 'other' if not texts else 'text'
    return ' '.join(texts).strip(), msg_type


def is_self_qq_message(msg, sender_uin, self_uin, sender_uid=None, self_uid=None):
    return bool(msg.get('isSend') is True or msg.get('is_sender') is True
                or msg.get('direction') == 'outgoing' or str(msg.get('sendType')) in ('1', '2')
                or (self_uid and sender_uid and str(sender_uid) == str(self_uid))
                or (self_uin and sender_uin and str(sender_uin) == str(self_uin))
                or str(sender_uin) == 'self')


def normalize_qq_raw_message(msg: Dict[str, Any], self_uin: Optional[str] = None,
                             self_uid: Optional[str] = None) -> Dict[str, Any]:
    """兼容三种格式：CleanMessage(导出JSON) / RawMessage(/api/messages/fetch) / 旧版 type_1。"""
    sender_info = msg.get('sender') if isinstance(msg.get('sender'), dict) else {}

    sender_uid = (
        normalize_uin(sender_info.get('uid'))
        or normalize_uin(msg.get('senderUid'))
        or normalize_uin(msg.get('uid'))
    )
    sender_uin = (
        normalize_uin(sender_info.get('uin'))
        or normalize_uin(msg.get('senderUin'))
        or normalize_uin(msg.get('sender_uin'))
        or normalize_uin(msg.get('userId'))
        or normalize_uin(msg.get('uin'))
    )
    if sender_uin == '0':
        sender_uin = None

    self_uin_norm = normalize_uin(self_uin)
    self_uid_norm = normalize_uin(self_uid)

    # 判断系统消息
    raw_msg_type = msg.get('msgType')
    msg_type_raw = msg.get('type') if msg.get('type') is not None else msg.get('messageType')
    is_system = bool(msg.get('system')) or str(raw_msg_type) == '5' or msg_type_raw == 'system'
    content = ''
    msg_type = None
    reply_source = None

    if 'content' in msg and isinstance(msg.get('content'), dict):
        # CleanMessage 导出格式
        cobj = msg['content']
        content = str(cobj.get('text') or '').strip()
        if not content:
            content = extract_message_content(cobj.get('elements'))
        msg_type = qq_message_type(msg_type_raw)
    elif 'elements' in msg:
        content, msg_type = parse_nt_elements(msg.get('elements'))
    else:
        content = extract_message_content(msg.get('content')) or str(msg.get('text') or '')

    if is_system:
        msg_type = 'system'
    if not content:
        content = f"[{msg_type}]" if msg_type != 'text' else ''
    if msg.get('recalled') and content:
        pass  # content 已包含撤回提示或原文

    # 昵称字段严格分离：群名片(group_card) / QQ昵称(nick) / 好友备注(remark)
    group_card = str(
        msg.get('sendMemberName') or sender_info.get('groupCard')
        or sender_info.get('group_card') or sender_info.get('memberName') or ''
    ).strip()
    nick = str(
        msg.get('sendNickName') or sender_info.get('nickname')
        or sender_info.get('nick') or msg.get('senderNick') or ''
    ).strip()
    remark = str(msg.get('sendRemarkName') or sender_info.get('remark') or '').strip()
    name_field = str(sender_info.get('name') or msg.get('senderName') or '').strip()
    # QCE 导出中 sender.name 在无群名片时可能回退成 remark 或 UIN，这两种都不算昵称
    valid_name_field = name_field if (
        name_field and name_field != remark and name_field != group_card and name_field != '0'
        and name_field != str(sender_uin or '')
    ) else ''
    # 群内展示主名：群名片 > QQ原昵称 > 非备注的name；绝不把好友备注当主名
    sender_name = group_card or nick or valid_name_field or (remark if not is_system else '')
    is_self = not is_system and is_self_qq_message(msg, sender_uin, self_uin_norm, sender_uid, self_uid_norm)

    ts_raw = msg.get('msgTime') or msg.get('timestamp') or msg.get('time') or msg.get('createTime')
    # CleanMessage 的 time 字段形如 YYYY-MM-DD HH:MM:SS，优先数字时间戳
    dt = timestamp_to_datetime(ts_raw)
    ts_str = dt.strftime('%Y-%m-%d %H:%M:%S')

    msg_id = (
        msg.get('msgId') or msg.get('id') or msg.get('messageId')
        or msg.get('message_id') or msg.get('server_id') or msg.get('msg_id')
    )
    if msg_id is not None and str(msg_id) != '' and str(msg_id) != '0':
        source_id = f"qqid:{msg_id}"
    else:
        digest = hashlib.sha1(
            f"{ts_str}|{sender_uin or sender_uid or ''}|{content[:200]}".encode('utf-8', 'ignore')
        ).hexdigest()[:32]
        source_id = f"qqh:{digest}"

    raw_compact = {
        'type': msg_type,
        'timestamp': ts_raw if isinstance(ts_raw, (int, float)) else ts_str,
        'sender_uin': sender_uin or '',
        'sender_uid': sender_uid or '',
        'sender_name': sender_name,
        'isSend': bool(is_self),
        'is_sender': bool(is_self),
        'is_system': bool(is_system),
    }
    if group_card:
        raw_compact['group_card'] = group_card
    if nick:
        raw_compact['nick'] = nick
    if remark:
        raw_compact['sender_remark'] = remark
    if msg_id is not None:
        raw_compact['msgId'] = str(msg_id)

    # sender_id：系统消息归一为 '系统'；自己为 self，否则优先 QQ 号（与历史 QQ 数据一致），回退 uid
    if is_system:
        sender_id = '系统'
        sender_name = ''
    else:
        sender_id = 'self' if is_self else (sender_uin or sender_uid or ('系统' if is_system else '未知'))

    return {
        'ts_str': ts_str,
        'dt': dt,
        'sender_id': str(sender_id),
        'is_self': is_self,
        'is_system': is_system,
        'sender_uin': sender_uin,
        'content': content,
        'message_type': msg_type or 'text',
        'source_id': source_id,
        'raw_compact': raw_compact,
    }


class QQMessageStore:
    """单连接批量写入 + 内存缓存去重的 QQ 消息入库器（解析文件与 QCE 直连共用）。"""

    INSERT_SQL = '''
        INSERT OR IGNORE INTO chat_messages
        (user_id, chat_type, chat_name, sender_id, message, timestamp,
         message_type, platform, raw_data, source_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    '''

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or db_manager.db_path
        self.conn = sqlite3.connect(self.db_path, timeout=60, check_same_thread=False)
        self.conn.execute('PRAGMA journal_mode=WAL')
        self.conn.execute('PRAGMA synchronous=NORMAL')
        self.conn.execute('PRAGMA busy_timeout=60000')
        configure_cache(self.conn)
        self.conn.execute('PRAGMA temp_store=MEMORY')
        self.conn.execute('PRAGMA mmap_size=1073741824')
        self.conn.execute('PRAGMA wal_autocheckpoint=20000')
        self._lock = threading.RLock()
        self._user_cache: Dict[str, Tuple[int, str]] = {}
        self._legacy_keys: Dict[int, set] = {}
        self.total_inserted = 0

    def close(self):
        try:
            self.conn.commit()
        except Exception:
            pass
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

    @staticmethod
    def parse_real_name_from_contact(contact_name: str, opponent_name: Optional[str] = None, is_group: bool = False) -> str:
        if is_group:
            return f"群聊{contact_name}" if contact_name else "群聊未知群组"
        if opponent_name and opponent_name.strip():
            chinese_match = re.search(r'[\u4e00-\u9fa5]{2,4}', opponent_name.strip())
            if chinese_match:
                return chinese_match.group()
        if contact_name:
            clean_name = re.sub(r'[0-9\-_]+$', '', contact_name.strip())
            chinese_match = re.search(r'[\u4e00-\u9fa5]{2,4}', clean_name)
            if chinese_match:
                return chinese_match.group()
        return contact_name or '未知用户'

    def get_or_create_user(self, identifier: str, contact_name: str = '',
                          opponent_name: Optional[str] = None, avatar: str = '',
                          is_group: bool = False) -> int:
        identifier = str(identifier or contact_name or '').strip()
        with self._lock:
            cached = self._user_cache.get(identifier)
            if cached is not None:
                return cached[0]

            row = self.conn.execute(
                "SELECT id, real_name FROM users WHERE platform = 'qq' AND identifier = ?",
                (identifier,),
            ).fetchone()
            if row:
                user_id = row[0]
                # 修复历史被私聊/个人名占用的群行：群会话 real_name 统一带“群聊”前缀，nickname 存纯群名
                if is_group and contact_name:
                    cur_real = row[1] or ''
                    expected_real = f'群聊{contact_name}'
                    if not cur_real.startswith('群聊') or cur_real != expected_real:
                        self.conn.execute(
                            "UPDATE users SET real_name = ?, nickname = ? WHERE id = ?",
                            (expected_real, contact_name, user_id),
                        )
                if avatar and not avatar.startswith('data:image') and len(avatar) < 5000:
                    self.conn.execute(
                        "UPDATE users SET avatar_url = ? WHERE id = ? AND (avatar_url IS NULL OR avatar_url = '')",
                        (avatar, user_id),
                    )
            else:
                real_name = self.parse_real_name_from_contact(contact_name, opponent_name, is_group)
                self.conn.execute(
                    "INSERT INTO users (platform, identifier, real_name, nickname, avatar_url) VALUES ('qq', ?, ?, ?, ?) "
                    "ON CONFLICT(platform, identifier) DO NOTHING",
                    (identifier, real_name, contact_name or real_name, avatar or None),
                )
                user_id = self.conn.execute(
                    "SELECT id FROM users WHERE platform = 'qq' AND identifier = ?",
                    (identifier,),
                ).fetchone()[0]
            self.conn.commit()
            self._user_cache[identifier] = (user_id, identifier)
            return user_id

    def _get_legacy_keys(self, user_id: int) -> set:
        """加载该用户历史未带 source_id 的旧记录指纹，防止与历史导入重复。"""
        keys = self._legacy_keys.get(user_id)
        if keys is None:
            keys = {
                (r[0], r[1], r[2])
                for r in self.conn.execute(
                    "SELECT timestamp, COALESCE(sender_id, ''), substr(COALESCE(message, ''), 1, 200) FROM chat_messages "
                    "WHERE platform = 'qq' AND user_id = ? AND (source_id IS NULL OR source_id = '')",
                    (user_id,),
                ).fetchall()
            }
            self._legacy_keys[user_id] = keys
        return keys

    def insert_normalized(self, identifier: str, contact_name: str, is_group: bool,
                          items: List[Dict[str, Any]], avatar: str = '',
                          opponent_name: Optional[str] = None) -> Tuple[int, int]:
        """批量插入已标准化消息，返回 (处理数, 实际写入数)。"""
        if not identifier:
            return len(items), 0
        with self._lock:
            user_id = self.get_or_create_user(
                identifier, contact_name=contact_name,
                opponent_name=opponent_name, avatar=avatar, is_group=is_group,
            )
            # 仅与数据库里“无 source_id 的旧记录”按(时间+发送者+内容)去重；
            # 新记录一律按 source_id(msgId) 去重，避免同秒两人发「1」「[图片]」被误杀
            db_legacy_keys = set(self._get_legacy_keys(user_id))
            chat_type = 'group' if is_group else 'private'
            seen = set()
            rows = []
            name_rows = []
            for item in items:
                content = item['content']
                key = item['source_id']
                if not str(key).startswith('qqid:'):
                    key = 'qqh:' + hashlib.sha1(f"{identifier}|{key}".encode('utf-8', 'ignore')).hexdigest()[:32]
                legacy_key = (item['ts_str'], str(item['sender_id']), content[:200])
                if key in seen:
                    continue
                is_real_msgid = str(key).startswith('qqid:')
                if (not is_real_msgid) and legacy_key in db_legacy_keys:
                    continue
                seen.add(key)
                rows.append((
                    user_id, chat_type, contact_name or identifier,
                    str(item['sender_id']), content, item['ts_str'],
                    item['message_type'], 'qq',
                    json.dumps(item['raw_compact'], ensure_ascii=False, separators=(',', ':')),
                    key,
                ))
                if is_group and item.get('message_type') != 'system':
                    rc0 = item.get('raw_compact') or {}
                    uin0 = str(rc0.get('sender_uin') or item.get('sender_uin') or (item['sender_id'] if str(item['sender_id']).isdigit() else '')).strip()
                    gc0 = str(rc0.get('group_card') or '').strip()
                    nk0 = str(rc0.get('nick') or '').strip()
                    if uin0 and (gc0 or nk0):
                        name_rows.append((identifier, uin0, gc0, nk0))

            before = self.conn.total_changes
            for start in range(0, len(rows), 2000):
                self.conn.executemany(self.INSERT_SQL, rows[start:start + 2000])
            # 只统计 chat_messages 真正新增的行（后续 qq_member_names upsert 也会计入 total_changes，不能混用）
            inserted = self.conn.total_changes - before
            if name_rows:
                try:
                    self.conn.executemany(
                        "INSERT INTO qq_member_names (group_code, uin, group_card, nick) VALUES (?, ?, ?, ?) "
                        "ON CONFLICT(group_code, uin) DO UPDATE SET "
                        "group_card = CASE WHEN excluded.group_card != '' THEN excluded.group_card ELSE group_card END, "
                        "nick = CASE WHEN excluded.nick != '' THEN excluded.nick ELSE nick END",
                        name_rows,
                    )
                except sqlite3.Error:
                    pass
            self.conn.commit()
            self.total_inserted += inserted
            return len(items), inserted

    def record_history(self, file_name: str, message_count: int, status: str = 'success', file_path: str = ''):
        try:
            with self._lock:
                self.conn.execute(
                    "INSERT INTO import_history (platform, file_path, file_name, message_count, status) VALUES ('qq', ?, ?, ?, ?)",
                    (file_path or file_name, file_name, message_count, status),
                )
                self.conn.commit()
        except Exception:
            pass


class QQParser:
    """QQ 数据解析器（支持 QCE 导出 JSON 全量解析，不截断消息条数与内容长度）。"""

    def __init__(self):
        self.max_workers = min(8, max(1, int(config.get('parsing.max_workers', 8))))
        self.batch_size = int(config.get('memory.batch_size', 5000))
        self.user_cache = {}
        self.stats = {
            'files_processed': 0,
            'messages_parsed': 0,
            'messages_imported': 0,
            'errors': 0,
        }

    def parse_qq_folder(self, folder_path: str, progress_callback=None) -> List[Dict[str, Any]]:
        folder = Path(folder_path)
        if not folder.exists():
            raise FileNotFoundError(f"文件夹不存在: {folder_path}")

        # 跳过索引/元数据文件，优先尝试解析 QCE 会话导出文件
        # Keep the manifest's session metadata and never import a chunk separately.
        paths = list(folder.rglob('*.json'))
        chunks = set()
        for path in paths:
            if path.name.lower() != 'manifest.json':
                continue
            try:
                manifest = safe_json_load(str(path))
                for part in manifest.get('chunks') or []:
                    chunks.add(self._chunk_path(path, part))
            except (ValueError, AttributeError, OSError):
                pass  # The parser will report the offending manifest.
        candidates = [
            p for p in paths if p.resolve() not in chunks
            if p.name.lower() not in ('index.json', 'package.json', 'config.json')
        ]
        candidates.sort(key=lambda x: x.stat().st_size)
        total_files = len(candidates)
        if total_files == 0:
            return []

        if progress_callback:
            progress_callback(f"发现 {total_files} 个 JSON 文件，开始解析…", 0, total_files)

        results: List[Dict[str, Any]] = []
        # 小文件直接解析；大文件并发读盘解析，统一用单个 QQMessageStore 串行事务写入
        with QQMessageStore() as store, ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            futures = {pool.submit(self._parse_file, path): path for path in candidates}
            for done_count, future in enumerate(as_completed(futures), start=1):
                path = futures[future]
                try:
                    parsed = future.result(timeout=300)
                except Exception as exc:
                    parsed = {'filename': path.name, 'status': 'error', 'error': str(exc)}

                if parsed and 'error' not in parsed:
                    try:
                        processed, imported = store.insert_normalized(
                            parsed['identifier'],
                            parsed['contact_name'],
                            parsed['is_group'],
                            parsed['items'],
                            avatar=parsed.get('opponent_avatar', ''),
                            opponent_name=parsed.get('opponent_name'),
                        )
                        self.stats['messages_parsed'] += processed
                        self.stats['messages_imported'] += imported
                        self.stats['files_processed'] += 1
                        store.record_history(parsed['filename'], imported, 'success', str(path))
                        results.append({
                            'filename': parsed['filename'],
                            'status': 'success',
                            'contact_name': parsed['contact_name'],
                            'opponent_uin': parsed['identifier'],
                            'is_group': parsed['is_group'],
                            'messages_processed': processed,
                            'messages_imported': imported,
                        })
                    except Exception as exc:
                        results.append({'filename': path.name, 'status': 'error', 'error': str(exc)})
                        self.stats['errors'] += 1
                else:
                    err = (parsed or {}).get('error', '非聊天导出文件')
                    if err != '非聊天导出文件':
                        results.append({'filename': path.name, 'status': 'error', 'error': err})
                        self.stats['errors'] += 1

                if progress_callback:
                    pct = int(done_count / total_files * 100)
                    progress_callback(f"已处理 ({done_count}/{total_files})", pct, total_files)

        self._flush_cache()
        if progress_callback:
            progress_callback("QQ数据解析完成", 100, total_files)
        return results

    @staticmethod
    def _chunk_path(manifest, chunk):
        relative = chunk.get('relativePath') or chunk.get('fileName')
        if not relative:
            raise ValueError('分块路径为空')
        path = (manifest.parent / relative).resolve()
        if manifest.parent.resolve() not in path.parents or path == manifest.resolve():
            raise ValueError('分块路径超出导出目录')
        return path

    def _parse_file(self, file_path: Path) -> Optional[Dict[str, Any]]:
        try:
            data = safe_json_load(str(file_path))
            if not isinstance(data, dict):
                return {'filename': file_path.name, 'error': '非聊天导出文件'}
            if not isinstance(data.get('messages'), list) and isinstance(data.get('chunks'), list):
                merged = []
                for chunk in data.get('chunks') or []:
                    cpath = self._chunk_path(file_path, chunk)
                    cdata = safe_json_load(str(cpath))
                    rows = cdata.get('messages') if isinstance(cdata, dict) else cdata
                    if not isinstance(rows, list):
                        raise ValueError(f'分块不可用: {cpath.name}')
                    merged.extend(rows)
                data['messages'] = merged
            if not isinstance(data.get('messages'), list):
                return {'filename': file_path.name, 'error': '非聊天导出文件'}
            return self._build_parsed(data, file_path.name)
        except Exception as exc:
            return {'filename': file_path.name, 'error': str(exc)}

    def _build_parsed(self, data: Dict[str, Any], file_basename: str) -> Dict[str, Any]:
        chat_info = data.get('chatInfo') or {}
        if not isinstance(chat_info, dict):
            chat_info = {}
        messages = data.get('messages') or []
        contact_name = (
            chat_info.get('name') or chat_info.get('groupName')
            or chat_info.get('peerName') or ''
        )
        raw_ctype = str(chat_info.get('type', '')).lower()
        if raw_ctype in ('2', 'group', '群聊'):
            is_group = True
        elif raw_ctype in ('1', 'private', 'friend', '好友'):
            is_group = False
        else:
            is_group = is_group_chat(chat_info, file_basename)

        self_uin = normalize_uin(chat_info.get('selfUin')) or normalize_uin(data.get('selfUin'))
        opponent_uin = None
        opponent_name = None
        uid_fallback = None
        uid_fallback_name = None

        if is_group:
            group_code = (
                chat_info.get('groupCode') or chat_info.get('groupUin')
                or chat_info.get('peerUid') or chat_info.get('id')
            )
            if group_code and str(group_code) not in ('0', '1') and str(group_code).isdigit():
                opponent_uin = str(group_code)
            # QCE v5 的 chatInfo 不含 groupCode：从文件名 group_<名>_<群号>_<日期>_<时间>.json 精确取群号
            # 注意不能用群名里的数字（如“2028届”）或前30条消息发送者的 UIN 充当群号！
            if not opponent_uin:
                fn_m = re.search(r'^group_.+_(\d{5,12})_\d{8}_\d{6}\.json$', file_basename, re.I)
                if not fn_m:
                    fn_m = re.search(r'^group_(\d{5,12})_\d{8}', file_basename, re.I)
                if not fn_m:
                    fn_m = re.search(r'_(\d{5,12})_\d{8}_\d{6}\.json$', file_basename, re.I)
                if fn_m:
                    opponent_uin = fn_m.group(1)
            if not opponent_uin:
                opponent_uin = self._extract_uin_from_filename(file_basename)
        else:
            peer_uin_ci = normalize_uin(chat_info.get('peerUin'))
            if peer_uin_ci and peer_uin_ci != self_uin:
                opponent_uin = peer_uin_ci
            if chat_info.get('peerUid') and not str(chat_info.get('peerUid')).isdigit():
                uid_fallback = str(chat_info.get('peerUid'))
            for msg in messages[:30]:
                sender = msg.get('sender') or {}
                if not isinstance(sender, dict):
                    sender = {}
                uin = normalize_uin(sender.get('uin')) or normalize_uin(msg.get('senderUin'))
                uid = normalize_uin(sender.get('uid')) or normalize_uin(msg.get('uid'))
                name = sender.get('name') or ''
                is_out = is_self_qq_message(msg, uin, self_uin, uid, chat_info.get('selfUid'))
                if not is_out and uin and uin != self_uin:
                    opponent_uin = uin
                    opponent_name = name or opponent_name
                    break
                if not uid_fallback and uid and uid != normalize_uin(chat_info.get('selfUid')):
                    uid_fallback = uid
                    uid_fallback_name = name

        if not opponent_uin and uid_fallback and not is_group:
            opponent_uin = uid_fallback
            opponent_name = opponent_name or uid_fallback_name
        if not opponent_uin and not is_group:
            opponent_uin = self._extract_uin_from_filename(file_basename)
        if not contact_name:
            contact_name = opponent_name or ''

        opponent_info = self._extract_opponent_info_static(
            {'uin': opponent_uin, 'file_name': file_basename}, chat_info, file_basename
        )
        avatars = data.get('avatars') if isinstance(data.get('avatars'), dict) else {}
        opponent_avatar = avatars.get(opponent_uin, '') if opponent_uin else ''
        identifier = str(opponent_uin or contact_name or file_basename)

        items: List[Dict[str, Any]] = []
        self_uid = normalize_uin(chat_info.get('selfUid')) or normalize_uin(data.get('selfUid'))
        for msg in messages:
            if not isinstance(msg, dict):
                continue
            try:
                item = normalize_qq_raw_message(msg, self_uin, self_uid)
                if item['content'] or item['message_type'] != 'text':
                    items.append(item)
            except Exception:
                continue

        return {
            'filename': file_basename,
            'contact_name': contact_name or identifier,
            'opponent_name': opponent_name or contact_name,
            'opponent_uin': opponent_uin,
            'identifier': identifier,
            'opponent_avatar': opponent_avatar if isinstance(opponent_avatar, str) else '',
            'opponent_info': opponent_info,
            'is_group': is_group,
            'display_name': contact_name if is_group else opponent_info.get('display_name', '未知联系人'),
            'items': items,
            'total_in_file': len(messages),
        }

    # 兼容旧静态接口
    @staticmethod
    def _extract_uin_from_filename(filename: str) -> Optional[str]:
        for pattern in (r'u_([a-zA-Z0-9\-_]+)', r'(\d{5,15})'):
            match = re.search(pattern, filename)
            if match:
                return match.group(1)
        return None

    def _extract_opponent_info(self, parsed_info: Dict[str, Any], chat_info: Dict[str, Any], file_name: str) -> Dict[str, Any]:
        return QQParser._extract_opponent_info_static(parsed_info, chat_info, file_name)

    @staticmethod
    def _extract_opponent_info_static(parsed_info: Dict[str, Any], chat_info: Dict[str, Any], file_name: str) -> Dict[str, Any]:
        opponent_info = {
            'uin': parsed_info.get('uin'),
            'nickname': chat_info.get('name', ''),
            'display_name': chat_info.get('name') or '未知联系人',
        }
        if file_name:
            name_match = re.search(r'^([^_]+)_\d+', file_name)
            if name_match:
                opponent_info['nickname'] = name_match.group(1)
                opponent_info['display_name'] = opponent_info['nickname']
        return opponent_info

    def _parse_real_name_from_contact(self, contact_name: str, opponent_name: Optional[str] = None, is_group: bool = False) -> str:
        return QQMessageStore.parse_real_name_from_contact(contact_name, opponent_name, is_group)

    def _flush_cache(self):
        self.user_cache.clear()

    def get_statistics(self) -> Dict[str, Any]:
        return {
            'files_processed': self.stats['files_processed'],
            'messages_parsed': self.stats['messages_parsed'],
            'messages_imported': self.stats['messages_imported'],
            'errors': self.stats['errors'],
            'memory_usage': get_memory_usage(),
        }
