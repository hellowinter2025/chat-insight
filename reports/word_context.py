#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""词云词原句查询：根据报告的时间范围与类型，从聊天记录中找出包含指定词的消息句子。"""

import logging
import sqlite3
from core.sqlite_options import configure_cache
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from reports.generator import UnifiedReportGenerator
from reports.storage import get_global_report_storage
from analyzers.duo_report_generator import _self_sender_ids as _duo_self_sender_ids

logger = logging.getLogger(__name__)

_GENERATOR: Optional[UnifiedReportGenerator] = None


def _generator() -> UnifiedReportGenerator:
    global _GENERATOR
    if _GENERATOR is None:
        _GENERATOR = UnifiedReportGenerator()
    return _GENERATOR


def _escape_like(text: str) -> str:
    return text.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')


def _time_bounds(report: Dict[str, Any]) -> Tuple[str, str]:
    """报告时间范围转成 [start, end) 边界字符串（end 含当天全部消息）。"""
    start = str(report.get('start_date') or '').strip()[:10]
    end = str(report.get('end_date') or '').strip()[:10]
    try:
        start_bound = datetime.strptime(start, '%Y-%m-%d').strftime('%Y-%m-%d 00:00:00')
    except ValueError:
        start_bound = '2000-01-01 00:00:00'
    try:
        end_bound = (datetime.strptime(end, '%Y-%m-%d') + timedelta(days=1)).strftime('%Y-%m-%d 00:00:00')
    except ValueError:
        end_bound = '2999-12-31 00:00:00'
    return start_bound, end_bound


def find_word_sentences(report: Dict[str, Any], word: str, group: str = 'all',
                        limit: int = 100, offset: int = 0) -> Dict[str, Any]:
    """查询包含 word 的所有消息句子。

    group:
      - all / shared: 全部文本消息（双人报告限定在该私聊会话内）
      - sent: 我发送的消息
      - received: 我接收的私聊消息（与个人报告“我接收”词云口径一致）
    """
    word = (word or '').strip()
    if not word:
        return {'error': '缺少词语参数'}
    if len(word) > 32:
        return {'error': '词语过长'}
    group = (group or 'all').strip().lower()
    if group not in ('all', 'sent', 'received', 'shared'):
        group = 'all'

    report_type = str(report.get('report_type') or '').lower()
    is_duo = report_type == 'duo' or (report_type == '' and bool(report.get('participants')))
    is_group = report_type == 'group' or (report_type == '' and isinstance(report.get('group_info'), dict))
    group_uid = None
    group_uids: List[int] = []
    group_merged = False
    merged_group_names: Dict[int, str] = {}
    group_name = ''
    group_card_map: Dict[str, str] = {}
    member_display_map: Dict[str, str] = {}
    group_self_name = ''
    if is_group:
        gi = report.get('group_info') or {}
        group_uid = gi.get('user_id')
        raw_uids = gi.get('user_ids') or []
        if not raw_uids and group_uid is not None:
            raw_uids = [group_uid]
        for x in raw_uids:
            try:
                v = int(x)
            except (TypeError, ValueError):
                continue
            if v not in group_uids:
                group_uids.append(v)
        group_merged = bool(gi.get('is_merged')) or len(group_uids) > 1
        for g in (gi.get('merged_groups') or []):
            if isinstance(g, dict) and g.get('user_id') is not None:
                try:
                    merged_group_names[int(g.get('user_id'))] = str(g.get('name') or '')
                except (TypeError, ValueError):
                    pass
        group_name = str(gi.get('name') or '')
        group_card_map = report.get('group_card_map') or {}
        member_display_map = report.get('member_display_map') or group_card_map
        group_self_name = str((report.get('my_stats') or {}).get('name') or gi.get('my_name') or '').strip()
    start_bound, end_bound = _time_bounds(report)

    sql = '''
        SELECT cm.id, cm.user_id, cm.chat_type, cm.chat_name, cm.sender_id,
               cm.message, cm.timestamp, cm.message_type, cm.platform,
               u.real_name, u.nickname, u.identifier,
               CASE WHEN cm.platform = 'wechat' OR ? = 1 THEN cm.raw_data ELSE NULL END AS raw_data,
               su.real_name, su.nickname
        FROM chat_messages cm
        JOIN users u ON u.id = cm.user_id
        LEFT JOIN users su ON su.platform = cm.platform AND su.identifier = cm.sender_id
        WHERE cm.message IS NOT NULL AND cm.message != ''
          AND cm.message_type IN ('text', 'reply')
          AND cm.timestamp >= ? AND cm.timestamp < ?
          AND cm.message LIKE ? ESCAPE '\\'
    '''
    params: List[Any] = [1 if is_group else 0, start_bound, end_bound, f'%{_escape_like(word)}%']
    if is_duo:
        participants = report.get('participants') or {}
        contact_ids = []
        for key in ('user1', 'user2'):
            participant = participants.get(key)
            if isinstance(participant, dict) and participant.get('id') is not None:
                contact_ids.append(participant.get('id'))
        if contact_ids:
            placeholders = ','.join('?' * len(contact_ids))
            sql += f" AND cm.chat_type = 'private' AND cm.user_id IN ({placeholders})"
            params.extend(contact_ids)
    if is_group and group_uids:
        placeholders = ','.join('?' * len(group_uids))
        sql += f" AND cm.chat_type = 'group' AND cm.user_id IN ({placeholders})"
        params.extend(group_uids)
    elif is_group and group_uid is not None:
        sql += " AND cm.chat_type = 'group' AND cm.user_id = ?"
        params.append(int(group_uid))
    sql += ' ORDER BY cm.timestamp DESC, cm.id DESC'

    conn = sqlite3.connect(get_global_report_storage().db_path, timeout=30)
    try:
        conn.execute('PRAGMA busy_timeout=30000')
        configure_cache(conn)
        conn.execute('PRAGMA temp_store=MEMORY')
        conn.execute('PRAGMA mmap_size=1073741824')
        self_sender_ids = {str(x) for x in _duo_self_sender_ids(conn)}
        rows = conn.execute(sql, params)
        is_self_fn = _generator()._is_self_message
        total = 0
        offset = max(0, int(offset))
        limit = max(0, int(limit))
        sentences: List[Dict[str, Any]] = []
        for row in rows:
            msg = {
                'id': row[0],
                'user_id': row[1],
                'chat_type': row[2],
                'chat_name': row[3],
                'sender_id': row[4],
                'message': row[5],
                'timestamp': row[6],
                'message_type': row[7],
                'platform': row[8] or 'unknown',
                'friend_name': row[9] or row[10] or '未知用户',
                'identifier': row[11] or '',
            }
            raw_dict = None
            if is_group and row[12]:
                try:
                    import json as _json
                    raw_dict = _json.loads(row[12]) if isinstance(row[12], str) else row[12]
                except Exception:
                    raw_dict = None
            is_self = is_self_fn(msg, raw_dict if isinstance(raw_dict, dict) else (row[12] or '')) or (str(msg['sender_id'] or '').strip() in self_sender_ids)
            if group == 'sent' and not is_self:
                continue
            if group == 'received' and (is_self or (not is_group and msg['chat_type'] != 'private')):
                continue
            total += 1
            if total <= offset or total > offset + limit:
                continue
            sender_id = str(msg['sender_id'] or '').strip()
            # 显示层：QQ 自身 UIN / 微信 self 统一识别为本人
            display_self = is_self or sender_id in self_sender_ids
            if is_group:
                # 群报告：本人与他人一律展示群内昵称（如「小明」），不替换为“我”，QQ 不使用好友备注
                raw_uin = str(raw_dict.get('sender_uin') or '').strip() if isinstance(raw_dict, dict) else ''
                if display_self:
                    sender_name = (
                        group_self_name
                        or member_display_map.get(raw_uin)
                        or member_display_map.get('self')
                        or '群友'
                    )
                else:
                    g_raw_name = ''
                    qq_fallback = ''
                    if isinstance(raw_dict, dict):
                        if msg['platform'] == 'wechat':
                            g_raw_name = str(raw_dict.get('senderDisplayName') or raw_dict.get('sender') or '').strip()
                        else:
                            gc_v = str(raw_dict.get('group_card') or '').strip()
                            nk_v = str(raw_dict.get('nick') or '').strip()
                            qq_fallback = gc_v or nk_v
                    lk = raw_uin or sender_id
                    sender_name = (
                        member_display_map.get(lk)
                        or group_card_map.get(lk)
                        or member_display_map.get(sender_id)
                        or qq_fallback
                        or g_raw_name
                        or (f'群友{lk[-4:]}' if lk.isdigit() else '群友')
                    )
                if group_merged:
                    try:
                        chat_label = merged_group_names.get(int(msg['user_id'])) or msg['chat_name'] or group_name or '群聊'
                    except (TypeError, ValueError):
                        chat_label = msg['chat_name'] or group_name or '群聊'
                else:
                    chat_label = group_name or msg['chat_name'] or '群聊'
            else:
                sender_name = '我' if display_self else ((row[13] or row[14] or sender_id or '').strip() or '未知')
                chat_label = msg['friend_name']
            sentences.append({
                'message': msg['message'] or '',
                'timestamp': msg['timestamp'] or '',
                'sender_name': sender_name,
                'is_self': bool(display_self),
                'chat_name': chat_label,
                'chat_type': msg['chat_type'] or '',
                'platform': msg['platform'],
            })

    finally:
        conn.close()

    loaded = min(offset + len(sentences), total)
    return {
        'word': word,
        'group': group,
        'total': total,
        'offset': offset,
        'limit': limit,
        'loaded': loaded,
        'has_more': loaded < total,
        'sentences': sentences,
    }
