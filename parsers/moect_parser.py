#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Moect 导出格式微信聊天记录解析器

适配 Moect 2.x（https://github.com/mofan6/Moect）批量导出的目录结构：

    批量导出_YYYY-MM-DD_HH-MM-SS/
      index.html
      0001 会话名/
        会话名_<hash>.json          # {"metadata": {...}, "messages": [...], "count": N}
        会话名_<hash>_assets/       # 头像、媒体资源

消息字段：local_id / server_id / type / raw_type / type_name / create_time /
sender_wxid / is_sender / session / text / extra / kind / time_str / sender /
avatar_url / avatar / resources
"""

import json
import logging
import os
import sqlite3
from core.sqlite_options import configure_cache
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.database import db_manager
from core.utils import safe_json_load
from parsers.moect_dedup import absorb_legacy_wechat_rows, is_official_or_system_session

logger = logging.getLogger(__name__)


@lru_cache(maxsize=8192)
def _fromtimestamp_cached(ts: int) -> Optional[datetime]:
    try:
        return datetime.fromtimestamp(ts)
    except (OverflowError, OSError, ValueError):
        return None

# Moect 的 kind -> 系统内部 message_type
KIND_TYPE_MAP = {
    'text': 'text',
    'image': 'image',
    'emoji': 'emoji',
    'voice': 'voice',
    'video': 'video',
    'file': 'file',
    'quote': 'quote',
    'link': 'link',
    'appmsg': 'appmsg',
    'miniprogram': 'miniprogram',
    'chatrecord': 'chatrecord',
    'card': 'card',
    'location': 'location',
    'hongbao': 'hongbao',
    'voip': 'voip',
    'live': 'live',
    'system': 'system',
    'other': 'other',
}

# kind 缺失时按微信原始 type 兜底
RAW_TYPE_FALLBACK = {
    1: 'text', 3: 'image', 34: 'voice', 43: 'video', 47: 'emoji', 49: 'appmsg',
    10000: 'system', 10002: 'system',
}

BATCH_SIZE = 1000


class MoectExportParser:
    """解析 Moect 批量导出目录（一个目录包含多个会话子目录）。"""

    def __init__(self):
        self.stats = {
            'files_processed': 0,
            'messages_parsed': 0,
            'messages_imported': 0,
            'messages_duplicated': 0,
            'errors': 0,
        }
        self._user_cache: Dict[str, int] = {}
        self._conn: Optional[sqlite3.Connection] = None

    # ------------------------------------------------------------------ 连接
    def _open_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(db_manager.db_path, timeout=60)
        conn.execute('PRAGMA busy_timeout=60000')
        conn.execute('PRAGMA synchronous=NORMAL')
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('PRAGMA temp_store=MEMORY')
        configure_cache(conn)
        conn.execute('PRAGMA mmap_size=1073741824')
        conn.execute('PRAGMA wal_autocheckpoint=20000')
        return conn

    # ------------------------------------------------------------------ 入口
    def parse_folder(self, folder_path: str, progress_callback=None) -> List[Dict[str, Any]]:
        folder = Path(folder_path)
        if not folder.exists():
            raise FileNotFoundError(f"文件夹不存在: {folder_path}")

        json_files = self._discover_session_files(folder)
        if not json_files:
            raise ValueError(
                "未找到 Moect 导出的会话 JSON。请选择 Moect 批量导出目录"
                "（内含 0001 xxx/xxx_hash.json 这类子目录）。"
            )

        total = len(json_files)
        if progress_callback:
            progress_callback("开始解析 Moect 导出数据...", 0, total)

        results: List[Dict[str, Any]] = []
        # 整批导入复用同一个写连接（大页缓存 + mmap + WAL），按文件提交保持单文件原子性
        owns_conn = self._conn is None
        if owns_conn:
            self._conn = self._open_connection()
        try:
            for index, file_path in enumerate(json_files, 1):
                try:
                    result = self.parse_file(str(file_path))
                    self._conn.commit()
                except Exception as exc:  # 单个会话失败不影响其他会话
                    self._conn.rollback()
                    logger.error("解析 Moect 文件失败 %s: %s", file_path, exc)
                    self.stats['errors'] += 1
                    result = {
                        'status': 'error',
                        'error': str(exc),
                        'filename': os.path.basename(str(file_path)),
                    }
                results.append(result)
                if progress_callback:
                    percentage = int(index / total * 100)
                    progress_callback(
                        f"处理中... ({index}/{total}) {result.get('contact_name') or result.get('filename', '')}",
                        percentage, total,
                    )
        finally:
            if owns_conn and self._conn is not None:
                try:
                    self._conn.commit()
                except sqlite3.Error:
                    pass
                self._conn.close()
                self._conn = None
        return results

    @staticmethod
    def _discover_session_files(folder: Path) -> List[Path]:
        """找出导出目录下所有 Moect 会话 JSON（跳过资源目录内的文件）。"""
        candidates: List[Path] = []
        for path in sorted(folder.rglob('*.json')):
            if '_assets' in path.parts:
                continue
            # 只看会话目录内的 JSON 或根目录 JSON
            candidates.append(path)

        files: List[Path] = []
        for path in candidates:
            if MoectExportParser._is_moect_export(path):
                files.append(path)
        return files

    @staticmethod
    def _is_moect_export(path: Path) -> bool:
        """快速判断 JSON 是否为 Moect 会话导出（读头部即可）。"""
        try:
            with path.open('r', encoding='utf-8-sig') as f:
                head = f.read(4096)
        except OSError:
            return False
        if '"metadata"' not in head or '"messages"' not in head:
            # 头部 4KB 可能只有 metadata；再兜底读一小段
            try:
                with path.open('r', encoding='utf-8-sig') as f:
                    head = f.read(65536)
            except OSError:
                return False
        return '"application"' in head and 'Moect' in head

    # ------------------------------------------------------------------ 单会话
    def parse_file(self, file_path: str) -> Dict[str, Any]:
        owns_conn = self._conn is None
        if owns_conn:
            self._conn = self._open_connection()
        try:
            data = safe_json_load(file_path)
            metadata = data.get('metadata') or {}
            messages = data.get('messages') or []

            if metadata.get('application') != 'Moect':
                raise ValueError("不是 Moect 导出格式（metadata.application != Moect）")

            session_id = str(metadata.get('session') or '').strip()
            contact_name = str(metadata.get('name') or '').strip() or Path(file_path).stem
            if not session_id:
                # 兜底：从第一条消息取 session
                session_id = str(messages[0].get('session') or contact_name) if messages else contact_name

            if is_official_or_system_session(session_id, metadata.get('category')):
                return {
                    'status': 'skipped',
                    'reason': '公众号或系统号已跳过',
                    'contact_name': contact_name,
                    'opponent_wxid': session_id,
                    'filename': os.path.basename(file_path),
                }

            is_group = session_id.endswith('@chatroom')
            chat_type = 'group' if is_group else 'private'

            user_id = self._ensure_user(session_id, contact_name, is_group, messages, file_path)

            inserted, duplicated = self._insert_messages(messages, user_id, session_id, chat_type, contact_name, is_group)

            self.stats['files_processed'] += 1
            self.stats['messages_parsed'] += len(messages)
            self.stats['messages_imported'] += inserted
            self.stats['messages_duplicated'] += duplicated

            self._record_import_history(file_path, inserted, 'success')

            return {
                'status': 'success',
                'contact_name': contact_name,
                'opponent_wxid': session_id,
                'is_group': is_group,
                'messages_processed': len(messages),
                'messages_imported': inserted,
                'messages_duplicated': duplicated,
                'filename': os.path.basename(file_path),
            }
        except Exception:
            if owns_conn and self._conn is not None:
                try:
                    self._conn.rollback()
                except sqlite3.Error:
                    pass
            raise
        finally:
            if owns_conn and self._conn is not None:
                try:
                    self._conn.commit()
                except sqlite3.Error:
                    pass
                self._conn.close()
                self._conn = None

    # ------------------------------------------------------------------ 用户
    def _ensure_user(self, session_id: str, contact_name: str, is_group: bool,
                     messages: List[Dict[str, Any]], file_path: str) -> int:
        cached = self._user_cache.get(session_id)
        if cached is not None:
            return cached

        avatar = ''
        for msg in messages:
            if msg.get('avatar'):
                avatar = str(msg['avatar'])
                break
        # 头像相对路径 → 绝对路径（相对于 JSON 所在目录的上一级导出根）
        if avatar and not os.path.isabs(avatar):
            avatar = os.path.normpath(os.path.join(os.path.dirname(file_path), avatar))

        conn = self._conn
        row = conn.execute(
            "SELECT id FROM users WHERE platform = 'wechat' AND identifier = ?",
            (session_id,),
        ).fetchone()
        if row:
            user_id = row[0]
            if avatar:
                self._update_user_avatar(user_id, avatar)
            # 群名/备注可能变化，保留用户手动改过的实名，只更新昵称
            try:
                conn.execute(
                    "UPDATE users SET nickname = ? WHERE id = ? AND (nickname IS NULL OR nickname = '')",
                    (contact_name, user_id),
                )
            except sqlite3.Error:
                pass
        else:
            real_name = f"群聊{contact_name}" if is_group else (contact_name or '未知用户')
            conn.execute(
                "INSERT INTO users (platform, identifier, real_name, nickname, avatar_url) "
                "VALUES ('wechat', ?, ?, ?, ?) "
                "ON CONFLICT(platform, identifier) DO UPDATE SET "
                "real_name = excluded.real_name, "
                "nickname = COALESCE(excluded.nickname, users.nickname), "
                "avatar_url = COALESCE(excluded.avatar_url, users.avatar_url)",
                (session_id, real_name, contact_name, avatar or None),
            )
            user_id = conn.execute(
                "SELECT id FROM users WHERE platform = 'wechat' AND identifier = ?",
                (session_id,),
            ).fetchone()[0]

        self._user_cache[session_id] = user_id
        return user_id

    def _update_user_avatar(self, user_id: int, avatar: str):
        try:
            self._conn.execute('UPDATE users SET avatar_url = ? WHERE id = ?', (avatar, user_id))
        except sqlite3.Error as exc:
            logger.debug("更新头像失败: %s", exc)

    # ------------------------------------------------------------------ 消息
    @staticmethod
    def message_type_of(msg: Dict[str, Any]) -> str:
        kind = str(msg.get('kind') or '').strip().lower()
        if kind in KIND_TYPE_MAP:
            return KIND_TYPE_MAP[kind]
        raw_type = msg.get('type')
        try:
            raw_type = int(raw_type)
        except (TypeError, ValueError):
            raw_type = 0
        return RAW_TYPE_FALLBACK.get(raw_type, 'other')

    @staticmethod
    def normalize_timestamp(value: Any) -> Optional[datetime]:
        try:
            ts = int(value)
        except (TypeError, ValueError):
            return None
        if ts <= 0:
            return None
        if ts > 10 ** 11:  # 毫秒
            ts //= 1000
        return _fromtimestamp_cached(ts)

    def _insert_messages(self, messages: List[Dict[str, Any]], user_id: int, session_id: str,
                         chat_type: str, chat_name: str, is_group: bool):
        rows = []
        skipped = 0
        for msg in messages:
            dt = self.normalize_timestamp(msg.get('create_time') or msg.get('createTime'))
            if dt is None:
                skipped += 1
                continue
            source_id = msg.get('server_id') or msg.get('local_id')
            if source_id is None:
                skipped += 1
                continue
            source_id = str(source_id)

            is_sender = bool(msg.get('is_sender'))
            sender_wxid = str(msg.get('sender_wxid') or '')
            sender_id = 'self' if is_sender else (sender_wxid or session_id)

            msg_type = self.message_type_of(msg)
            content = msg.get('text')
            if content is None:
                content = msg.get('content') or ''
            content = str(content)

            raw = dict(msg)
            raw['isSend'] = 1 if is_sender else 0
            raw['senderDisplayName'] = msg.get('sender') or ''
            raw.pop('avatar_url', None)  # 体积大且无用
            try:
                raw_json = json.dumps(raw, ensure_ascii=False, separators=(',', ':'))
            except (TypeError, ValueError):
                raw_json = json.dumps({'server_id': source_id}, ensure_ascii=False, separators=(',', ':'))

            rows.append((user_id, chat_type, chat_name, sender_id, content,
                         dt.strftime('%Y-%m-%d %H:%M:%S'),
                         msg_type, 'wechat', raw_json, source_id))

        inserted = 0
        if rows:
            conn = self._conn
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
                inserted = conn.total_changes - before
            except sqlite3.Error as exc:
                logger.error("批量写入 Moect 消息失败: %s", exc)
                raise

        duplicated = len(rows) - inserted
        return inserted, duplicated + skipped

    # ------------------------------------------------------------------ 历史
    def _record_import_history(self, file_path: str, message_count: int, status: str):
        try:
            self._conn.execute(
                'INSERT INTO import_history (platform, file_path, file_name, message_count, status) VALUES (?, ?, ?, ?, ?)',
                ('wechat', file_path, os.path.basename(file_path), message_count, status),
            )
        except sqlite3.Error as exc:
            logger.debug("记录导入历史失败: %s", exc)

    def get_statistics(self) -> Dict[str, Any]:
        return dict(self.stats)


# 兼容旧类名
MoectParser = MoectExportParser

__all__ = ['MoectExportParser', 'MoectParser', 'KIND_TYPE_MAP']
