#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群聊年度报告生成器。

口径说明：
- 以「选定的单个群会话（chat_type='group' 且 user_id=group_user_id）」为统计范围，
  计入该群在时间段内的全部正常聊天消息（含群主/群员所有人、包含 >80 人群，不含系统提示消息；
  系统提示条数单独统计并在页面/卡片小字中注明）。
- 成员昵称优先级：
  微信：当前群名片（chat_room.ext_buffer 群昵称） > 微信原昵称（contact.nick_name，
        未备注时即本人微信昵称，绝不用备注） > 快照缺失时的群内显示名兜底。
  QQ：本群群名片/群昵称（qq_member_names.group_card / raw.group_card） > QQ 原昵称
      （qq_member_names.nick / raw.nick） > 群友尾号。绝不把好友备注（remark）当群成员展示名。
  本人（我）在所有群成员榜单与昵称位置均显示本人在群内的真实昵称（如群昵称/群名片），
  不强行替换为“我”（“我”只作为角标小徽章）。
- 微信 moect_mcp 同步的消息 sender_id 是显示名，这里通过 Moect 快照 message_*.db 的
  server_id -> real_sender_id -> Name2Id 精确还原发言者 wxid，再匹配群名片与头像。
"""

import hashlib
import json
import logging
import os
import sqlite3
import threading
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.config import config
from processors.avatar_service import (
    _db_path,
    _moect_snapshot_dirs,
    group_member_avatar_token,
    group_member_avatar_url,
    register_group_member_avatars,
    flush_pending_group_member_avatars,
    prewarm_group_member_avatars,
)
from reports.generator import UnifiedReportGenerator
from analyzers.duo_report_generator import _self_sender_ids
from analyzers.keyword_utils import extract_keywords_from_texts

logger = logging.getLogger(__name__)

_WORD_TYPES = {'text', 'reply', 'forward', 'quote'}
_TEXT_TYPES = {'text', 'reply', 'quote'}
_SYSTEM_SENDERS = {'', '系统', '未知发送者', 'None', 'null'}

# 消息类型归并：quote 与 reply 同为引用/回复消息，face/record/audio 等历史别名合并，
# QQ/微信未命名数字类型 type_xx 统一归入 other，避免网页与导出图标签不一致。
_GROUP_TYPE_ALIASES = {
    'quote': 'reply', 'reply': 'reply',
    'face': 'emoji', 'emoji': 'emoji',
    'record': 'voice', 'audio': 'voice', 'voice': 'voice',
    'forward': 'chatrecord', 'chatrecord': 'chatrecord',
    'unknown': 'other', 'other': 'other',
}


def _canonical_group_mtype(mtype: Any) -> str:
    m = str(mtype or 'text').strip().lower()
    if m.startswith('type_') or m in ('', 'null', 'none'):
        return 'other'
    return _GROUP_TYPE_ALIASES.get(m, m)

# 后台头像预热并发上限：报告生成不等待头像下载，最多同时 2 个预热任务，避免同时打开过多线程
_AVATAR_PREWARM_SEM = threading.Semaphore(2)


def _prewarm_avatars_async(tokens: List[str]) -> None:
    """在后台线程预热群成员头像缓存：不阻塞报告返回，前端按需加载也能命中缓存。"""
    if not tokens or not _AVATAR_PREWARM_SEM.acquire(blocking=False):
        return

    def _run() -> None:
        try:
            prewarm_group_member_avatars(tokens, workers=12, max_seconds=20.0)
        except Exception as exc:
            logger.debug(f'后台预热群成员头像失败（不影响报告）: {exc}')
        finally:
            _AVATAR_PREWARM_SEM.release()

    threading.Thread(target=_run, daemon=True, name='group-avatar-prewarm').start()


def raw_self_fallback_name(parsed: List[Tuple[Any, Optional[dict], bool]]) -> str:
    """当本人未被归入任何 member 时，从本人消息 raw 中提取群内显示名/昵称兜底。"""
    cnt: Counter = Counter()
    for row, raw, is_self in parsed:
        if not is_self or not isinstance(raw, dict):
            continue
        for cand in (raw.get('group_card'), raw.get('senderDisplayName'), raw.get('nick'), raw.get('sender_name')):
            s = str(cand or '').strip()
            if s and len(s) <= 60 and s not in _SYSTEM_SENDERS:
                cnt[s] += 1
    return cnt.most_common(1)[0][0] if cnt else ''


def _clean_qq_label(s: Any) -> str:
    """清洗 QQ 昵称/群名片中的协议转义符（如 <$...>）、BOM/零宽字符与 ASCII 控制字符。"""
    import re as _re
    txt = str(s or '')
    txt = _re.sub(r'<\$[^>]{0,16}>', '', txt)
    txt = _re.sub(r'[\ufeff\u200b-\u200f\u2060\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', txt)
    return txt.strip()


def _read_varint(buf: bytes, pos: int) -> Tuple[int, int]:
    shift = 0
    val = 0
    while True:
        b = buf[pos]
        pos += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val, pos
        shift += 7
        if shift > 63:
            raise ValueError('varint too long')


def parse_room_member_cards(buf: Optional[bytes]) -> Dict[str, str]:
    """解析 chat_room.ext_buffer：外层 field1 成员记录，子字段 1=wxid，2=群名片（可为空串）。"""
    out: Dict[str, str] = {}
    if not buf:
        return out
    try:
        i = 0
        n = len(buf)
        while i < n:
            key, i = _read_varint(buf, i)
            fn, wt = key >> 3, key & 7
            if wt == 2:
                ln, i = _read_varint(buf, i)
                sub = buf[i:i + ln]
                i += ln
                if fn == 1:
                    j = 0
                    wx, card = '', ''
                    while j < len(sub):
                        k2, j = _read_varint(sub, j)
                        f2, w2 = k2 >> 3, k2 & 7
                        if w2 == 2:
                            l2, j = _read_varint(sub, j)
                            s = sub[j:j + l2].decode('utf-8', 'replace')
                            j += l2
                            if f2 == 1:
                                wx = s
                            elif f2 == 2:
                                card = s
                        elif w2 == 0:
                            _, j = _read_varint(sub, j)
                        elif w2 == 5:
                            j += 4
                        elif w2 == 1:
                            j += 8
                        else:
                            break
                    if wx:
                        out[wx] = (card or '').strip()
            elif wt == 0:
                _, i = _read_varint(buf, i)
            elif wt == 5:
                i += 4
            elif wt == 1:
                i += 8
            else:
                break
    except Exception as exc:
        logger.debug(f'解析群成员 ext_buffer 中断（已返回部分结果）: {exc}')
    return out


def _clean_group_name(nickname: Any, real_name: Any, identifier: Any) -> str:
    nick = str(nickname or '').strip()
    real = str(real_name or '').strip()
    if nick and not nick.startswith('群聊'):
        return nick
    for cand in (nick, real):
        if cand.startswith('群聊') and len(cand) > 2:
            return cand[2:].strip()
    return nick or real or str(identifier or '群聊')


class GroupReportGenerator:
    def __init__(self):
        self._gen = UnifiedReportGenerator()

    # ------------------------------------------------------------------ 群候选列表
    def get_group_candidates(self, start_date: Optional[str] = None,
                             end_date: Optional[str] = None) -> List[Dict[str, Any]]:
        db_path = _db_path()
        conn = sqlite3.connect(f'file:{Path(db_path).as_posix()}?mode=ro', uri=True, timeout=30)
        try:
            params: List[Any] = []
            time_sql = ''
            if start_date:
                time_sql += " AND cm.timestamp >= ?"
                params.append(f'{start_date[:10]} 00:00:00')
            if end_date:
                end_ex = (datetime.strptime(end_date[:10], '%Y-%m-%d') + timedelta(days=1)).strftime('%Y-%m-%d')
                time_sql += " AND cm.timestamp < ?"
                params.append(end_ex)
            rows = conn.execute(f'''
                SELECT u.id, u.platform, u.identifier, u.nickname, u.real_name,
                       COUNT(*) AS msg_cnt,
                       COUNT(DISTINCT cm.sender_id) AS sender_cnt
                FROM chat_messages cm
                JOIN users u ON u.id = cm.user_id
                WHERE cm.chat_type = 'group'{time_sql}
                GROUP BY u.id
                ORDER BY msg_cnt DESC
            ''', params).fetchall()
        finally:
            conn.close()

        # 微信真实群成员数（快照 chatroom_member）
        wx_member_counts: Dict[str, int] = {}
        try:
            snap_info = self._load_wechat_group_meta_batch([r[2] for r in rows if r[1] == 'wechat'])
            wx_member_counts = {k: v.get('member_count', 0) for k, v in snap_info.items()}
        except Exception as exc:
            logger.debug(f'读取群成员快照数失败: {exc}')

        result = []
        for uid, platform, identifier, nickname, real_name, cnt, scnt in rows:
            name = _clean_group_name(nickname, real_name, identifier)
            member_count = wx_member_counts.get(identifier) or 0
            if member_count > 0:
                estimated = False
            else:
                member_count = max(int(scnt or 0), 1)
                estimated = True
            result.append({
                'user_id': uid,
                'platform': platform or 'wechat',
                'identifier': str(identifier or ''),
                'name': name,
                'avatar_url': f'/api/users/{uid}/avatar',
                'message_count': int(cnt or 0),
                'speaker_count': int(scnt or 0),
                'member_count': member_count,
                'size_estimated': estimated,
            })
        result.sort(key=lambda x: (-x['message_count'], x['name']))
        return result

    # ------------------------------------------------------------------ 微信快照解析
    @staticmethod
    def _snapshot_paths() -> Tuple[Optional[Path], Optional[Path]]:
        c_path, _h = _moect_snapshot_dirs()
        if not c_path:
            return None, None
        return c_path, c_path.parent.parent

    def _load_wechat_group_meta_batch(self, room_usernames: List[str]) -> Dict[str, Dict[str, Any]]:
        """批量读取 chatroom_member 数量 / chat_room.ext_buffer 群名片 / 群公告 / 群主。"""
        c_path, _snap = self._snapshot_paths()
        result: Dict[str, Dict[str, Any]] = {u: {} for u in room_usernames}
        if not c_path or not room_usernames:
            return result
        conn = sqlite3.connect(f'file:{c_path.as_posix()}?mode=ro', uri=True, timeout=10)
        try:
            for ru in room_usernames:
                if not ru:
                    continue
                info: Dict[str, Any] = {
                    'member_count': 0, 'cards': {}, 'announcement': '', 'owner': '',
                    'snapshot_members': {}, 'ext_members': set(),
                }
                try:
                    row = conn.execute('SELECT id, owner, ext_buffer FROM chat_room WHERE username=?', (ru,)).fetchone()
                    if row:
                        room_id, owner, ext_buf = row
                        info['owner'] = owner or ''
                        info['cards'] = parse_room_member_cards(ext_buf)
                        info['ext_members'] = set(info['cards'].keys())
                    if room_id is not None:
                        pairs = conn.execute(
                            'SELECT c.username, c.nick_name FROM chatroom_member cm '
                            'JOIN contact c ON c.id = cm.member_id WHERE cm.room_id=?',
                            (room_id,),
                        ).fetchall()
                        snap_members = {}
                        for w, nick in pairs:
                            if w:
                                snap_members[w] = (nick or '').strip()
                        info['snapshot_members'] = snap_members
                        info['member_count'] = len(snap_members)
                    ann = conn.execute(
                        'SELECT announcement_ FROM chat_room_info_detail WHERE username_=?', (ru,)
                    ).fetchone()
                    if ann and ann[0]:
                        info['announcement'] = str(ann[0]).strip()
                except Exception as exc:
                    logger.debug(f'读取群 {ru} 快照信息失败: {exc}')
                result[ru] = info
            return result
        finally:
            conn.close()

    def _load_contact_nicknames(self, wxids: Optional[List[str]] = None) -> Dict[str, str]:
        c_path, _snap = self._snapshot_paths()
        out: Dict[str, str] = {}
        if not c_path:
            return out
        try:
            conn = sqlite3.connect(f'file:{c_path.as_posix()}?mode=ro', uri=True, timeout=10)
            try:
                if wxids is None:
                    for w, n in conn.execute('SELECT username, nick_name FROM contact'):
                        if w and n:
                            out[w] = str(n).strip()
                else:
                    uniq = list(dict.fromkeys(w for w in wxids if w))
                    for i in range(0, len(uniq), 800):
                        chunk = uniq[i:i + 800]
                        q = f"SELECT username, nick_name FROM contact WHERE username IN ({','.join('?' * len(chunk))})"
                        for w, n in conn.execute(q, chunk):
                            if w and n:
                                out[w] = str(n).strip()
            finally:
                conn.close()
        except Exception as exc:
            logger.debug(f'读取微信昵称失败: {exc}')
        return out

    def _resolve_moect_sender_wxids(self, room_username: str, message_ids: List[str]) -> Dict[str, str]:
        """Moect MCP 消息 raw_data.message_id(=server_id) -> 发言者 wxid。"""
        _c_path, snap = self._snapshot_paths()
        out: Dict[str, str] = {}
        if not snap or not room_username or not message_ids:
            return out
        table = 'Msg_' + hashlib.md5(room_username.encode('utf-8')).hexdigest()
        uniq = list(dict.fromkeys(str(s) for s in message_ids if s))
        msg_dir = snap / 'message'
        if not msg_dir.is_dir():
            return out
        db_files = sorted(msg_dir.glob('message_*.db'))
        for dbf in db_files:
            if len(out) >= len(uniq):
                break
            try:
                conn = sqlite3.connect(f'file:{dbf.as_posix()}?mode=ro', uri=True, timeout=15)
                try:
                    has_t = conn.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
                    ).fetchone()
                    if not has_t:
                        continue
                    n2i = {r[0]: r[1] for r in conn.execute('SELECT rowid, user_name FROM Name2Id')}
                    remaining = [s for s in uniq if s not in out]
                    for i in range(0, len(remaining), 800):
                        chunk = remaining[i:i + 800]
                        q = f'SELECT server_id, real_sender_id FROM "{table}" WHERE server_id IN ({",".join("?" * len(chunk))})'
                        for srv, rsid in conn.execute(q, chunk):
                            wx = n2i.get(rsid, '')
                            if wx and str(srv) not in out:
                                out[str(srv)] = str(wx)
                finally:
                    conn.close()
            except Exception as exc:
                logger.debug(f'从 {dbf.name} 解析发言者 wxid 失败: {exc}')
        return out

    # ------------------------------------------------------------------ 生成主流程
    def generate_group_report(self, group_user_id: Optional[int] = None, start_date: Optional[str] = None,
                              end_date: Optional[str] = None, ranking_limit: int = 20,
                              group_user_ids: Optional[List[int]] = None,
                              progress_callback=None) -> Dict[str, Any]:
        t_start = datetime.now()

        def _p(pct, msg):
            if progress_callback is not None:
                try:
                    progress_callback(pct, msg)
                except Exception:
                    pass

        _p(1, '正在读取群聊基础信息...')
        ranking_limit = max(5, min(int(ranking_limit or 20), 50))
        # 解析要统计的群 ID：单群 = 1 个；多群 = 合并当作一个虚拟群统计
        raw_ids: List[Any] = []
        if isinstance(group_user_ids, (list, tuple)):
            raw_ids = list(group_user_ids)
        elif group_user_ids not in (None, ''):
            raw_ids = [group_user_ids]
        elif group_user_id not in (None, ''):
            raw_ids = [group_user_id]
        ids: List[int] = []
        for x in raw_ids:
            try:
                v = int(x)
            except (TypeError, ValueError):
                continue
            if v not in ids:
                ids.append(v)
        if not ids:
            return {'error': '请选择要生成报告的群聊'}
        if len(ids) > 20:
            return {'error': '一次最多合并 20 个群聊，请减少所选群数量'}
        is_merged = len(ids) > 1
        ph = ','.join('?' * len(ids))

        db_path = _db_path()
        conn = sqlite3.connect(f'file:{Path(db_path).as_posix()}?mode=ro', uri=True, timeout=60)
        try:
            conn.execute('PRAGMA busy_timeout=60000')
            urows = conn.execute(
                f'SELECT id, platform, identifier, nickname, real_name FROM users WHERE id IN ({ph})',
                ids,
            ).fetchall()
            groups_meta: Dict[int, Dict[str, str]] = {}
            for uid, plat, ident, nick, real in urows:
                ident_s = str(ident or '')
                groups_meta[int(uid)] = {
                    'platform': (plat or 'wechat').lower(),
                    'identifier': ident_s,
                    'name': _clean_group_name(nick, real, ident_s),
                }
            missing = [i for i in ids if i not in groups_meta]
            if missing:
                return {'error': f'部分群会话不存在（ID: {",".join(map(str, missing))}）'}
            platforms = {m['platform'] for m in groups_meta.values()}
            if len(platforms) > 1:
                return {'error': '暂不支持微信与 QQ 群聊跨平台合并，请只选择同一平台的群聊'}
            platform = next(iter(platforms))

            # 若无日期，取所选群内最早/最晚消息日期
            bounds = conn.execute(
                f"SELECT MIN(timestamp), MAX(timestamp) FROM chat_messages WHERE user_id IN ({ph}) AND chat_type='group'",
                ids,
            ).fetchone()
            sd = (start_date or str(bounds[0] or '')[:10] or '2000-01-01')[:10]
            ed = (end_date or str(bounds[1] or '')[:10] or datetime.now().strftime('%Y-%m-%d'))[:10]
            start_bound = f'{sd} 00:00:00'
            end_bound = (datetime.strptime(ed, '%Y-%m-%d') + timedelta(days=1)).strftime('%Y-%m-%d 00:00:00')

            _p(4, '正在读取所选时间范围内的群消息...')
            raw_rows = conn.execute(f'''
                SELECT user_id, sender_id, message, timestamp, message_type, platform, raw_data
                FROM chat_messages
                WHERE user_id IN ({ph}) AND chat_type='group' AND timestamp >= ? AND timestamp < ?
                ORDER BY timestamp ASC
            ''', ids + [start_bound, end_bound]).fetchall()
            self_sender_ids = {str(x) for x in _self_sender_ids(conn)}
            # 按期内消息量降序排序（仅用于来源展示顺序与跨群昵称/头像回退顺序，不区分主副群）
            grp_msg_cnt: Counter = Counter()
            for r in raw_rows:
                grp_msg_cnt[int(r[0])] += 1
            ordered_ids = sorted(ids, key=lambda i: (-grp_msg_cnt.get(i, 0), groups_meta[i]['name']))
            primary_uid = ordered_ids[0]
            primary_meta = groups_meta[primary_uid]
            room_identifier = primary_meta['identifier']
            if is_merged:
                # 合并展示名完整并列列出所有群聊名（不加「等」、不分主副）；完整清单见 group_info.merged_groups
                if len(ordered_ids) == 2:
                    group_name = f'{groups_meta[ordered_ids[0]]["name"]} + {groups_meta[ordered_ids[1]]["name"]}'
                else:
                    group_name = '、'.join(groups_meta[i]['name'] for i in ordered_ids)
            else:
                group_name = primary_meta['name']

            # QQ 群成员昵称表：只取群名片(group_card)与 QQ 原昵称(nick)，绝不从 users.nickname 取备注
            qq_group_cards: Dict[str, str] = {}
            qq_group_nicks: Dict[str, str] = {}
            if platform == 'qq':
                try:
                    sel_codes = [groups_meta[i]['identifier'] for i in ordered_ids if groups_meta[i]['identifier']]
                    code_cards: Dict[str, Dict[str, str]] = {}
                    if sel_codes:
                        cph = ','.join('?' * len(sel_codes))
                        rows_q = conn.execute(
                            f"SELECT group_code, uin, group_card, nick FROM qq_member_names "
                            f"WHERE group_code IN ({cph}) OR group_code = ''",
                            sel_codes,
                        ).fetchall()
                    else:
                        rows_q = conn.execute(
                            "SELECT group_code, uin, group_card, nick FROM qq_member_names WHERE group_code = ''"
                        ).fetchall()
                    for gcode, uin, gc, nk in rows_q:
                        u = str(uin or '').strip()
                        if not u:
                            continue
                        if gcode and gcode in sel_codes:
                            if gc:
                                code_cards.setdefault(gcode, {})[u] = str(gc).strip()
                            if nk:
                                qq_group_nicks[u] = str(nk).strip()
                        else:
                            if nk and u not in qq_group_nicks:
                                qq_group_nicks[u] = str(nk).strip()
                    # 群名片：按展示顺序依次兜底（不区分主副）
                    for gcode in sel_codes:
                        for u, gc in (code_cards.get(gcode) or {}).items():
                            if gc and u not in qq_group_cards:
                                qq_group_cards[u] = gc
                except sqlite3.Error:
                    pass
        finally:
            conn.close()

        if not raw_rows:
            if is_merged:
                return {'error': f'所选 {len(ids)} 个群聊在 {sd} 至 {ed} 内没有聊天记录'}
            return {'error': f'该群在 {sd} 至 {ed} 内没有聊天记录'}
        _p(22, f'已读取 {len(raw_rows):,} 条群消息，正在解析发送者与群名片...')

        # ---- 预解析原始 JSON & 本人 wxid / Moect server_id 映射 ----
        parsed: List[Tuple[Any, Optional[dict], bool]] = []
        moect_sids_by_uid: Dict[int, List[str]] = defaultdict(list)
        self_wxid_counter: Counter = Counter()
        for row in raw_rows:
            raw = None
            if row[6]:
                try:
                    raw = json.loads(row[6]) if isinstance(row[6], str) else row[6]
                except Exception:
                    raw = None
            if not isinstance(raw, dict):
                raw = {}
            msg_probe = {
                'platform': row[5] or platform,
                'sender_id': row[1] or '',
                'identifier': '',
            }
            is_self = self._gen._is_self_message(msg_probe, raw) or str(row[1] or '').strip() in self_sender_ids
            parsed.append((row, raw, is_self))
            if platform == 'wechat' and raw.get('source') == 'moect_mcp' and raw.get('message_id'):
                moect_sids_by_uid[int(row[0])].append(str(raw['message_id']))

        wxid_by_sid_by_uid: Dict[int, Dict[str, str]] = {}
        room_meta_by_uid: Dict[int, Dict[str, Any]] = {}
        if platform == 'wechat':
            room_ident_by_uid = {i: groups_meta[i]['identifier'] for i in ordered_ids}
            all_room_ids = [r for r in room_ident_by_uid.values() if r]
            room_metas_all = self._load_wechat_group_meta_batch(all_room_ids) or {}
            for uid in ordered_ids:
                rid = room_ident_by_uid.get(uid, '')
                room_meta_by_uid[uid] = room_metas_all.get(rid) or {}
                sids = moect_sids_by_uid.get(uid) or []
                wxid_by_sid_by_uid[uid] = self._resolve_moect_sender_wxids(rid, sids) if (rid and sids) else {}
        room_meta: Dict[str, Any] = room_meta_by_uid.get(primary_uid) or {}
        # 合并群名片（按展示顺序依次补充，不区分主副）
        group_cards: Dict[str, str] = {}
        if platform == 'wechat':
            for uid in ordered_ids:
                for w, card in ((room_meta_by_uid.get(uid) or {}).get('cards') or {}).items():
                    if card and w not in group_cards:
                        group_cards[w] = str(card).strip()

        # 第一遍确定我的 wxid（群名片/显示用）
        for row, raw, is_self in parsed:
            if not is_self:
                continue
            room_map = wxid_by_sid_by_uid.get(int(row[0])) or {}
            wx = str(raw.get('sender_wxid') or '').strip()
            if not wx and raw.get('source') == 'moect_mcp':
                wx = room_map.get(str(raw.get('message_id') or ''), '')
            if not wx and row[1] and str(row[1]) not in ('self', 'me', '我'):
                sid_str = str(row[1])
                if sid_str.startswith('wxid_') or raw.get('sender_wxid'):
                    wx = sid_str
            if wx:
                self_wxid_counter[wx] += 1
        self_wxid = self_wxid_counter.most_common(1)[0][0] if self_wxid_counter else ''
        self_qq_uin_counter: Counter = Counter()
        if platform == 'qq':
            for row, raw, is_self in parsed:
                if not is_self:
                    continue
                su = str(raw.get('sender_uin') or '').strip()
                if su.isdigit():
                    self_qq_uin_counter[su] += 1
            if self_qq_uin_counter and self_qq_uin_counter.most_common(1)[0][0] not in qq_group_nicks:
                # 本人昵称补充自消息内显式 nick 字段
                for row, raw, is_self in parsed:
                    if is_self and raw.get('nick'):
                        qq_group_nicks[self_qq_uin_counter.most_common(1)[0][0]] = str(raw['nick']).strip()
                        break

        # 合并后的群成员快照（去重并集，按展示顺序取昵称，不区分主副）
        snap_members: Dict[str, str] = {}
        wechat_all_members: set = set()
        ext_members_all: set = set()
        if platform == 'wechat':
            for uid in ordered_ids:
                info_m = room_meta_by_uid.get(uid) or {}
                for w, nick in (info_m.get('snapshot_members') or {}).items():
                    if w and w not in snap_members:
                        snap_members[w] = nick
                wechat_all_members |= set((info_m.get('snapshot_members') or {}).keys())
                ext_members_all |= set(info_m.get('ext_members') or set())
            wechat_all_members |= ext_members_all

        # 收集需要查询昵称的 wxid
        needed_wxids = ({self_wxid} if self_wxid else set()) | set(group_cards.keys()) | set(snap_members.keys())
        if platform == 'wechat':
            for row, raw, is_self in parsed:
                wx = str(raw.get('sender_wxid') or '').strip()
                if not wx and raw.get('source') == 'moect_mcp':
                    wx = (wxid_by_sid_by_uid.get(int(row[0])) or {}).get(str(raw.get('message_id') or ''), '')
                elif not wx and raw.get('source') != 'moect_mcp' and row[1]:
                    wx = str(row[1]).strip()
                if wx and ('@chatroom' not in wx) and wx not in ('系统',):
                    needed_wxids.add(wx)
        contact_nicks = self._load_contact_nicknames(list(needed_wxids)) if platform == 'wechat' else {}

        _p(40, '正在汇总成员发言榜、时间分布与连发统计...')
        # ---- 成员聚合器 ----
        members: Dict[str, Dict[str, Any]] = {}
        hourly = [0] * 24
        weekday = [0] * 7
        monthly: Dict[str, Dict[str, Any]] = {}
        daily: Counter = Counter()
        type_dist: Counter = Counter()
        total_words = 0
        my_words = 0
        my_msgs = 0
        my_active_dates = set()
        my_emoji = 0
        my_image = 0
        my_monthly: Counter = Counter()
        system_count = 0
        valid_count = 0
        all_texts: List[str] = []
        my_texts: List[str] = []
        longest_text = {'length': 0, 'name': '', 'date': '', 'snippet': ''}
        prev_ts: Optional[datetime] = None
        peak_burst_day: Dict[str, int] = defaultdict(int)

        avatar_entries: Dict[str, Dict[str, Any]] = {}

        # 各来源群的期内构成统计（合并报告用于展示各群贡献）
        group_stats: Dict[int, Dict[str, Any]] = {
            i: {'messages': 0, 'system': 0, 'words': 0, 'speakers': set(), 'dates': set()}
            for i in ordered_ids
        }

        def member_entry(key: str) -> Dict[str, Any]:
            m = members.get(key)
            if m is None:
                m = {
                    'key': key, 'count': 0, 'words': 0, 'dates': set(), 'night': 0, 'morning': 0,
                    'image': 0, 'emoji': 0, 'max_burst': 0, '_cur_burst': 0, '_last_dt': None,
                    'monthly': Counter(), 'raw_names': Counter(), 'cards': Counter(), 'nicks': Counter(),
                    'uin': '', 'av_rel': '', 'is_self': False, 'aliases': set(),
                }
                members[key] = m
            return m

        for row, raw, is_self in parsed:
            row_uid, sender_id, message, ts_str, mtype, plat, _rd = row
            row_uid = int(row_uid)
            mtype = str(mtype or 'text')
            dt = self._gen._safe_datetime(ts_str)
            if dt is None:
                continue
            ts = dt.strftime('%Y-%m-%d %H:%M:%S')
            date_key = ts[:10]
            hour = dt.hour
            mon_key = ts[:7]
            raw_disp = str(raw.get('senderDisplayName') or '').strip()
            src = str(raw.get('source') or '')
            sender_disp = str(raw.get('sender') or '').strip()

            # 系统消息：不计入群成员发言榜与活跃口径，单独统计
            if mtype == 'system' or (str(sender_id or '').strip() in _SYSTEM_SENDERS and not is_self):
                system_count += 1
                if row_uid in group_stats:
                    group_stats[row_uid]['system'] += 1
                continue

            # member_key 解析（优先稳定 wxid / QQ UIN）
            wx = str(raw.get('sender_wxid') or '').strip()
            if not wx and platform == 'wechat':
                if src == 'moect_mcp':
                    wx = (wxid_by_sid_by_uid.get(row_uid) or {}).get(str(raw.get('message_id') or ''), '')
                else:
                    sid_s = str(sender_id or '').strip()
                    if sid_s and '@chatroom' not in sid_s and sid_s not in ('self', 'me', '我'):
                        wx = sid_s
            if is_self and self_wxid:
                wx = wx or self_wxid
            if platform == 'wechat':
                key = wx or f"name:{raw_disp or sender_disp or sender_id or '未知'}"
            else:
                # QQ：本人所有形态（sender_id='self'、数字 UIN、u_uid）统一合并为 'qq_self'，避免拆成两个人
                if is_self:
                    key = 'qq_self'
                else:
                    sid_clean = str(raw.get('sender_uin') or sender_id or '').strip()
                    if not sid_clean or sid_clean in ('self', 'me', '我', '系统') or '@chatroom' in sid_clean:
                        sid_clean = str(raw.get('sender_uid') or sender_id or '').strip() or 'unknown'
                    key = sid_clean

            m = member_entry(key)
            m['is_self'] = m['is_self'] or is_self
            if sender_id:
                m['aliases'].add(str(sender_id).strip())
            valid_count += 1
            m['count'] += 1
            m['dates'].add(date_key)
            m['monthly'][mon_key] += 1
            type_dist[_canonical_group_mtype(mtype)] += 1
            hourly[hour] += 1
            weekday[dt.weekday()] += 1
            daily[date_key] += 1
            if hour >= 23 or hour < 6:
                m['night'] += 1
            elif 6 <= hour < 9:
                m['morning'] += 1
            if mtype == 'image':
                m['image'] += 1
            elif mtype in ('emoji', 'face'):
                m['emoji'] += 1

            # 字数（text/reply/quote/forward）
            wc = 0
            if mtype in _WORD_TYPES and message:
                s = str(message)
                if 'p[' in s:
                    import re as _re
                    s = _re.sub(r'p\[.*?\]', '', s)
                wc = len(s.strip())
            m['words'] += wc
            total_words += wc
            gs = group_stats.get(row_uid)
            if gs is not None:
                gs['messages'] += 1
                gs['words'] += wc
                gs['speakers'].add(key)
                gs['dates'].add(date_key)

            # 连发（同一人相邻两条间隔 <= 10 分钟）
            last_dt = m['_last_dt']
            if last_dt is not None and 0 <= (dt - last_dt).total_seconds() <= 600:
                m['_cur_burst'] += 1
            else:
                m['_cur_burst'] = 1
            if m['_cur_burst'] > m['max_burst']:
                m['max_burst'] = m['_cur_burst']
            m['_last_dt'] = dt

            # 头像相对路径与群内昵称（严格区分群名片 group_card、昵称 nick 与备注）
            av_rel = str(raw.get('avatar') or '').strip()
            if av_rel and '/avatars/' in av_rel.replace('\\', '/'):
                m['av_rel'] = av_rel
            if platform == 'wechat':
                disp_cand = raw_disp or (sender_disp if src == 'moect_mcp' else '')
                if disp_cand and disp_cand not in _SYSTEM_SENDERS and len(disp_cand) <= 60:
                    m['raw_names'][disp_cand] += 1
            else:
                su_num = str(raw.get('sender_uin') or '').strip()
                if su_num.isdigit() and not m['uin']:
                    m['uin'] = su_num
                gc_cand = str(raw.get('group_card') or '').strip()
                nk_cand = str(raw.get('nick') or '').strip()
                if gc_cand and len(gc_cand) <= 60:
                    m['cards'][gc_cand] += 1
                if nk_cand and len(nk_cand) <= 60:
                    m['nicks'][nk_cand] += 1

            # 全局月度
            if mon_key not in monthly:
                monthly[mon_key] = {'month': mon_key, 'messages': 0, 'words': 0, '_speakers': set()}
            monthly[mon_key]['messages'] += 1
            monthly[mon_key]['words'] += wc
            monthly[mon_key]['_speakers'].add(key)

            # 我
            if is_self:
                my_msgs += 1
                my_words += wc
                my_active_dates.add(date_key)
                my_monthly[mon_key] += 1
                if mtype in ('emoji', 'face'):
                    my_emoji += 1
                if mtype == 'image':
                    my_image += 1

            # 关键词文本 & 最长文本
            if mtype in _TEXT_TYPES and message:
                txt = str(message).strip()
                if txt:
                    all_texts.append(txt)
                    if is_self:
                        my_texts.append(txt)
                    if len(txt) > longest_text['length'] and len(txt) <= 5000 and '<msg' not in txt[:10]:
                        # 先记 member_key，稍后回填名字
                        longest_text = {'length': len(txt), 'name': '', 'date': date_key, 'snippet': txt[:80], '_key': key}

        speaker_count = len(members)
        if valid_count == 0:
            return {'error': '所选群聊在所选时间段内仅有系统提示消息，暂无可统计聊天内容'}
        _p(68, '正在解析入榜成员的群昵称与头像...')

        # ---- 名字与头像解析（群昵称优先） ----
        member_info_cache: Dict[str, Dict[str, Any]] = {}

        def resolve_member_info(key: str) -> Dict[str, Any]:
            if key in member_info_cache:
                return member_info_cache[key]
            m = members[key]
            is_self = bool(m['is_self'])
            raw_name = m['raw_names'].most_common(1)[0][0] if m['raw_names'] else ''
            lookup_id = ''
            sub_nick = ''  # 副行展示的原昵称（仅当主名为群昵称时给出）

            if platform == 'wechat':
                lookup_id = '' if key.startswith('name:') else key
                group_card = (group_cards.get(key) or '').strip()
                wx_nick = contact_nicks.get(key) or (snap_members.get(key) if not key.startswith('name:') else '') or ''
                if group_card:
                    name = group_card
                    name_source = '群昵称'
                    sub_nick = wx_nick if wx_nick != group_card else ''
                elif is_self and raw_name:
                    # 本人在群里的显示名（群昵称，如「小明」）优先于全局备注/昵称
                    name = raw_name
                    name_source = '群内昵称'
                    sub_nick = wx_nick if wx_nick and wx_nick != name else ''
                elif wx_nick:
                    # 未设群名片：直接用微信原昵称（未备注即原昵称），不拿 senderDisplayName/备注改动它
                    name = wx_nick
                    name_source = '微信昵称'
                elif key.startswith('name:'):
                    name = key[5:] or raw_name or '群友'
                    name_source = '群内显示名'
                elif raw_name:
                    name = raw_name
                    name_source = '群内显示名'
                else:
                    name = f'群友{str(key)[-4:]}'
                    name_source = '代称'
            else:
                # QQ 群：group_card（群名片） > nick（QQ原昵称） > 消息内 group_card/nick 众数 > 尾号兜底
                lookup_id = m.get('uin') or (key if not key.startswith('name:') else '')
                group_card = _clean_qq_label(qq_group_cards.get(lookup_id, '')) or (
                    _clean_qq_label(m['cards'].most_common(1)[0][0]) if m['cards'] else ''
                )
                qq_nick = _clean_qq_label(qq_group_nicks.get(lookup_id, '')) or (
                    _clean_qq_label(m['nicks'].most_common(1)[0][0]) if m['nicks'] else ''
                )
                if group_card:
                    name = group_card
                    name_source = '群昵称'
                    sub_nick = qq_nick if qq_nick != group_card else ''
                elif qq_nick:
                    name = qq_nick
                    name_source = 'QQ昵称'
                elif key.startswith('name:'):
                    name = key[5:]
                    name_source = '群内显示名'
                else:
                    tail = str(lookup_id or key)[-4:]
                    name = f'群友{tail}'
                    name_source = 'QQ尾号'

            av_url = group_member_avatar_url(platform, lookup_id, name, m['av_rel'])
            token = group_member_avatar_token(platform, lookup_id, m['av_rel'])
            avatar_entries[token] = {
                'p': platform, 'id': lookup_id,
                'n': name, 'av': m['av_rel'],
            }
            info = {
                'key_hash': hashlib.md5(key.encode('utf-8')).hexdigest()[:12],
                'name': name,
                'group_card': group_card if platform == 'qq' else (group_cards.get(key, '') or ''),
                'wechat_name': sub_nick,  # 兼容字段：副行原昵称（微信昵称或QQ原昵称）
                'name_source': name_source,
                'avatar': av_url,
                'is_self': is_self,
                'lookup_id': lookup_id,
            }
            member_info_cache[key] = info
            return info

        def rank_item(key: str, value: int, extra_label: str = '', extra_val: Any = None) -> Dict[str, Any]:
            info = resolve_member_info(key)
            m = members[key]
            item = {
                'name': info['name'], 'group_card': info['group_card'],
                'wechat_name': info['wechat_name'], 'name_source': info['name_source'],
                'avatar': info['avatar'], 'is_self': info['is_self'],
                'value': int(value), 'count': m['count'], 'words': m['words'],
                'active_days': len(m['dates']), 'extra_label': extra_label,
            }
            if extra_val is not None:
                item['extra_val'] = extra_val
            return item

        def make_rank(pairs: List[Tuple[str, int]], label: str, limit: Optional[int] = None,
                      min_val: int = 1) -> List[Dict[str, Any]]:
            filt = [(k, v) for k, v in pairs if v >= min_val]
            # 先用原始显示名做轻量排序，只对入榜者解析完整昵称/头像，避免把全部发言者都注册进头像索引
            def _raw_name(k: str) -> str:
                rn = members[k]['raw_names']
                return rn.most_common(1)[0][0] if rn else ''
            filt.sort(key=lambda kv: (-kv[1], -members[kv[0]]['count'], _raw_name(kv[0])))
            lim = limit or ranking_limit
            items = [rank_item(k, v, label) for k, v in filt[:lim]]
            items.sort(key=lambda it: (-it['value'], -it['count'], it['name']))
            return items

        member_rankings = {
            'by_messages': make_rank([(k, m['count']) for k, m in members.items()], '条发言'),
            'by_words': make_rank([(k, m['words']) for k, m in members.items()], '字'),
            'by_active_days': make_rank([(k, len(m['dates'])) for k, m in members.items()], '天活跃'),
            'by_night': make_rank([(k, m['night']) for k, m in members.items()], '条深夜发言'),
            'by_morning': make_rank([(k, m['morning']) for k, m in members.items()], '条早安发言'),
            'by_burst': make_rank([(k, m['max_burst']) for k, m in members.items()], '条连续发言'),
            'sticker_top': make_rank([(k, m['image'] + m['emoji']) for k, m in members.items()], '张图/表情'),
        }

        # 每月话事人（直接用成员月度计数汇总）
        monthly_mvp: List[Dict[str, Any]] = []
        monthly_sorted = sorted(monthly.keys())
        mon_winner: Dict[str, Tuple[str, int]] = {}
        for mon in monthly_sorted:
            best_k, best_c = None, 0
            for k, m in members.items():
                c = m['monthly'].get(mon, 0)
                if c > best_c:
                    best_k, best_c = k, c
            mon_winner[mon] = (best_k, best_c)
            if best_k:
                info = resolve_member_info(best_k)
                mon_label = f'{int(mon[5:7])}月'
                total_m = monthly[mon]['messages']
                monthly_mvp.append({
                    'month': mon, 'label': mon_label,
                    'name': info['name'], 'avatar': info['avatar'],
                    'count': best_c, 'is_self': info['is_self'],
                    'share_pct': round(best_c / max(1, total_m) * 100, 1),
                })

        # ---- 我的群内报告 ----
        sorted_by_cnt = sorted(members.items(), key=lambda kv: (-kv[1]['count'], -kv[1]['words']))
        sorted_by_words = sorted(members.items(), key=lambda kv: (-kv[1]['words'], -kv[1]['count']))
        self_keys = [k for k, m in members.items() if m['is_self']]
        my_key = max(self_keys, key=lambda k: members[k]['count']) if self_keys else None
        my_rank_msgs = next((i + 1 for i, (k, _m) in enumerate(sorted_by_cnt) if k == my_key), speaker_count)
        my_rank_words = next((i + 1 for i, (k, _m) in enumerate(sorted_by_words) if k == my_key), speaker_count)
        my_info = resolve_member_info(my_key) if my_key else {
            'name': (group_cards.get(self_wxid) or raw_self_fallback_name(parsed)) or (contact_nicks.get(self_wxid) if platform == 'wechat' else '') or '我',
            'group_card': group_cards.get(self_wxid, ''), 'wechat_name': contact_nicks.get(self_wxid, '') if platform == 'wechat' else '',
            'name_source': '群昵称', 'avatar': group_member_avatar_url(platform, self_wxid if platform == 'wechat' else self_qq_uin_counter.most_common(1)[0][0] if self_qq_uin_counter else '', '我'), 'is_self': True,
        }
        # 我的 24 小时分布（只扫一遍本人消息）
        my_hourly = [0] * 24
        for row, raw, is_self in parsed:
            if is_self and row[4] != 'system':
                dt = self._gen._safe_datetime(row[3])
                if dt:
                    my_hourly[dt.hour] += 1
        my_top_hour = max(range(24), key=lambda h: my_hourly[h]) if any(my_hourly) else 20
        top_pct = max(1, min(99, round((1 - (my_rank_msgs - 1) / max(1, speaker_count)) * 100)))
        my_stats = {
            'name': my_info['name'], 'avatar': my_info['avatar'],
            'message_count': my_msgs, 'word_count': my_words,
            'share_pct': round(my_msgs / max(1, valid_count) * 100, 2),
            'word_share_pct': round(my_words / max(1, total_words) * 100, 2),
            'rank_by_messages': my_rank_msgs, 'rank_by_words': my_rank_words,
            'active_days': len(my_active_dates), 'active_day_ratio': round(len(my_active_dates) / max(1, len(set(daily.keys()))) * 100, 1),
            'total_speakers': speaker_count,
            'beat_pct': top_pct,
            'most_active_hour': my_top_hour,
            'hourly': my_hourly,
            'monthly_counts': [my_monthly.get(mon, 0) for mon in monthly_sorted],
            'emoji_count': my_emoji, 'image_count': my_image,
        }

        # ---- 基础统计 / 时间分布 ----
        range_days = (datetime.strptime(ed, '%Y-%m-%d') - datetime.strptime(sd, '%Y-%m-%d')).days + 1
        active_days = len(daily)
        night_total = sum(hourly[23:]) + sum(hourly[0:6])
        sticker_total = type_dist.get('image', 0) + type_dist.get('emoji', 0) + type_dist.get('face', 0)
        sorted_mc = sorted([(k, v) for k, v in members.items()], key=lambda kv: -kv[1]['count'])
        top1_share = sorted_mc[0][1]['count'] / valid_count * 100 if sorted_mc else 0
        top5_share = sum(m['count'] for _k, m in sorted_mc[:5]) / valid_count * 100
        top10_share = sum(m['count'] for _k, m in sorted_mc[:10]) / valid_count * 100

        longest_streak = 0
        cur_streak = 0
        streak_start = ''
        best_streak_start = ''
        prev_d = None
        for ds in sorted(daily.keys()):
            d = datetime.strptime(ds, '%Y-%m-%d').date()
            if prev_d is not None and (d - prev_d).days == 1:
                cur_streak += 1
            else:
                cur_streak = 1
                streak_start = ds
            if cur_streak > longest_streak:
                longest_streak = cur_streak
                best_streak_start = streak_start
            prev_d = d

        busiest_day = daily.most_common(1)[0] if daily else ('', 0)
        busiest_hour = max(range(24), key=lambda h: hourly[h])
        months_list = []
        for mon in monthly_sorted:
            item = monthly[mon]
            months_list.append({
                'month': mon, 'label': f'{int(mon[:4])}年{int(mon[5:7])}月' if len(monthly_sorted) > 12 else f'{int(mon[5:7])}月',
                'messages': item['messages'], 'words': item['words'], 'speakers': len(item['_speakers']),
            })

        wechat_snapshot_total = len(wechat_all_members) if platform == 'wechat' else 0
        basic_stats = {
            'total_messages': valid_count,
            'raw_total_messages': len(raw_rows),
            'system_count': system_count,
            'total_words': total_words,
            'my_words': my_words,
            'others_words': total_words - my_words,
            'active_days': active_days,
            'range_days': range_days,
            'active_day_ratio': round(active_days / max(1, range_days) * 100, 1),
            'avg_per_day': round(valid_count / max(1, active_days)),
            'avg_per_calendar_day': round(valid_count / max(1, range_days)),
            'text_msg_count': sum(v for k, v in type_dist.items() if k in _TEXT_TYPES),
            'night_count': night_total,
            'night_ratio_pct': round(night_total / max(1, valid_count) * 100, 2),
            'image_count': type_dist.get('image', 0),
            'emoji_count': type_dist.get('emoji', 0) + type_dist.get('face', 0),
            'sticker_count': sticker_total,
            'sticker_ratio_pct': round(sticker_total / max(1, valid_count) * 100, 2),
            'type_distribution': dict(sorted(type_dist.items(), key=lambda kv: (-kv[1], kv[0]))),
            'top1_share': round(top1_share, 1),
            'top5_share': round(top5_share, 1),
            'top10_share': round(top10_share, 1),
            'speaker_count': speaker_count,
            'member_count': max(wechat_snapshot_total, speaker_count) if platform == 'wechat' else max(speaker_count, 0),
            'member_count_estimated': platform != 'wechat' or wechat_snapshot_total < speaker_count,
            'avg_msg_len': round(total_words / max(1, sum(v for k, v in type_dist.items() if k in _WORD_TYPES)), 1),
        }
        time_analysis = {
            'hourly_distribution': hourly,
            'weekday_distribution': weekday,
            'monthly_distribution': months_list,
            'daily_distribution': dict(sorted(daily.items())),
            'summary': {
                'busiest_day': busiest_day[0],
                'busiest_day_count': busiest_day[1],
                'busiest_hour': busiest_hour,
                'busiest_hour_count': hourly[busiest_hour],
                'busiest_month': max(monthly_sorted, key=lambda m: monthly[m]['messages']) if monthly_sorted else '',
                'longest_streak_days': longest_streak,
                'longest_streak_start': best_streak_start,
            },
        }

        # 高光时刻
        peak_days = []
        for d, c in daily.most_common(5):
            # 当日发言最多群友：用月度近似不够准，这里只提供当日条数与占全天比例，避免误导
            peak_days.append({'date': d, 'count': c, 'share_pct': round(c / max(1, valid_count) * 100, 2)})
        peak_hours = sorted(range(24), key=lambda h: -hourly[h])[:5]
        highlight_info = {
            'peak_days': peak_days,
            'peak_hours': [{'hour': h, 'label': f'{h:02d}:00', 'count': hourly[h], 'share_pct': round(hourly[h] / max(1, valid_count) * 100, 1)} for h in peak_hours],
            'longest_streak': {
                'days': longest_streak, 'start': best_streak_start,
                'end': (datetime.strptime(best_streak_start, '%Y-%m-%d') + timedelta(days=longest_streak - 1)).strftime('%Y-%m-%d') if best_streak_start and longest_streak > 0 else '',
            },
            'longest_text': {
                'length': longest_text['length'], 'date': longest_text['date'],
                'snippet': longest_text['snippet'],
                'name': resolve_member_info(longest_text['_key'])['name'] if longest_text.get('_key') else '',
                'avatar': resolve_member_info(longest_text['_key'])['avatar'] if longest_text.get('_key') else '',
            },
        }

        # 潜水围观团（当前快照成员中在统计期内未发言者，排除本人）
        silent_preview: List[Dict[str, Any]] = []
        silent_count = 0
        if platform == 'wechat' and wechat_all_members:
            all_member_wxids = wechat_all_members
            speaker_wxids = set(k for k in members.keys() if not k.startswith('name:'))
            silent_wxids = sorted(w for w in (all_member_wxids - speaker_wxids) if w and w != self_wxid)
            silent_count = len(silent_wxids)
            # 固定伪随机抽样，让头像墙有代表性且每次生成一致
            import random as _random
            seed_key = '|'.join(sorted(groups_meta[i]['identifier'] for i in ordered_ids)) if is_merged else room_identifier
            r = _random.Random(hashlib.md5(seed_key.encode()).hexdigest())
            sample_wxids = silent_wxids[:]
            r.shuffle(sample_wxids)
            sample_wxids = sample_wxids[:30]
            missing_nicks = [w for w in sample_wxids if w not in contact_nicks and w not in snap_members]
            if missing_nicks:
                contact_nicks.update(self._load_contact_nicknames(missing_nicks))
            for w in sample_wxids:
                card = (group_cards.get(w) or '').strip()
                nick = contact_nicks.get(w) or snap_members.get(w) or ''
                disp = card or nick or f'群友{w[-4:]}'
                url = group_member_avatar_url('wechat', w, disp, '')
                silent_preview.append({'name': disp, 'avatar': url, 'has_card': bool(card)})

        # 回填最长文本发言人的 token 注册（确保进索引）
        flush_pending_group_member_avatars()
        if avatar_entries:
            register_group_member_avatars(avatar_entries)

        _p(84, '正在整理排行榜、月度话事人与潜水榜...')
        # 预热头像：已解析进 member_info_cache 的成员（含全部入榜者）+ 潜水墙头像
        token_set = []
        for info in member_info_cache.values():
            av = info['avatar']
            if av.startswith('/api/group-member-avatar/'):
                token_set.append(av.rsplit('/', 1)[-1])
        for sp in silent_preview:
            av = sp['avatar']
            if av.startswith('/api/group-member-avatar/'):
                token_set.append(av.rsplit('/', 1)[-1])
        if my_stats['avatar'].startswith('/api/group-member-avatar/'):
            token_set.append(my_stats['avatar'].rsplit('/', 1)[-1])
        # 头像预热放后台执行：不阻塞报告返回（此前阻塞等待网络下载耗时 20s+，是群报告最大的慢点）
        _prewarm_avatars_async(token_set)

        # 词云（群聊报告不展示「我的」专属词云，仅保留全群词云）
        _p(86, '正在清洗文本并提取群聊高频词...')
        vocabulary = {'keywords': [], 'my_keywords': []}
        try:
            vocabulary['keywords'] = extract_keywords_from_texts(
                all_texts, limit=60,
                on_progress=lambda frac, _msg=None: _p(86 + int(10 * min(max(float(frac), 0.0), 1.0)),
                                                       '正在清洗文本并提取群聊高频词...'))
        except Exception as exc:
            logger.warning(f'群关键词提取失败: {exc}')
        _p(97, '正在汇总群年度报告内容...')

        # 合并群聊构成（各来源群贡献）
        merged_groups_info: List[Dict[str, Any]] = []
        if is_merged:
            for uid in ordered_ids:
                gs = group_stats[uid]
                gm = groups_meta[uid]
                if platform == 'wechat':
                    rmeta = room_meta_by_uid.get(uid) or {}
                    g_members = max(int(rmeta.get('member_count') or 0), len(rmeta.get('ext_members') or []), len(gs['speakers']))
                    g_est = int(rmeta.get('member_count') or 0) < len(gs['speakers'])
                else:
                    g_members = len(gs['speakers'])
                    g_est = True
                merged_groups_info.append({
                    'user_id': int(uid), 'name': gm['name'], 'identifier': gm['identifier'],
                    'platform': platform, 'avatar_url': f'/api/users/{int(uid)}/avatar',
                    'message_count': gs['messages'], 'system_count': gs['system'], 'words': gs['words'],
                    'speaker_count': len(gs['speakers']), 'active_days': len(gs['dates']),
                    'share_pct': round(gs['messages'] / max(1, valid_count) * 100, 1),
                    'member_count': g_members, 'member_count_estimated': g_est,
                })

        group_info = {
            'user_id': int(primary_uid),
            'user_ids': [int(i) for i in ordered_ids],
            'is_merged': bool(is_merged),
            'merged_count': len(ordered_ids),
            'identifier': room_identifier if not is_merged else f'merged:{len(ordered_ids)}',
            'platform': platform,
            'name': group_name,
            'avatar_url': f'/api/users/{int(primary_uid)}/avatar',
            'member_count': basic_stats['member_count'],
            'member_count_estimated': basic_stats['member_count_estimated'],
            'active_speakers': speaker_count,
            'silent_count': silent_count,
            'silent_estimated': bool(wechat_snapshot_total and not snap_members),
            'has_snapshot': platform == 'wechat' and wechat_snapshot_total > 0,
            'card_holder_count': sum(1 for v in group_cards.values() if v) if platform == 'wechat' else 0,
            'owner': room_meta.get('owner', '') if platform == 'wechat' else '',
            'announcement': (room_meta.get('announcement', '') or '')[:180] if platform == 'wechat' and not is_merged else '',
            'my_name': my_info['name'],
            'ranking_limit': ranking_limit,
            'merged_groups': merged_groups_info,
        }

        if is_merged:
            scope_note = (
                f'由 {len(ordered_ids)} 个群聊合并统计（当作一个虚拟群）：' +
                '、'.join(f'「{groups_meta[i]["name"]}」' for i in ordered_ids) +
                f'；统计 {sd} 至 {ed} 内这些群的全部成员消息（含大群，未套用个人年报 ≤80 人小群过滤规则）；不含系统提示消息 {system_count} 条。'
            )
            merge_note = '合并规则：同一微信 wxid / QQ 号跨群视为同一人合并统计（发言榜、字数、活跃天数、月度话事人均按人去重累加）；连发判定、24 小时分布、热力日历与词云按合并后的时间线统一计算。'
            silent_note = '潜水围观名单来自所选各群当前成员快照的并集与期内发言 wxid 差集（同一人跨群只算一次），期间退群/入群成员会有少量出入，仅供娱乐。'
        else:
            scope_note = f'仅统计「{group_name}」单个群在 {sd} 至 {ed} 的全部成员消息（含大群，未套用个人年报 ≤80 人小群过滤规则）；不含系统提示消息 {system_count} 条。'
            merge_note = ''
            silent_note = '潜水围观名单来自当前群成员快照与期间发言 wxid 差集，期间退群/入群成员会有少量出入，仅供娱乐。'

        report = {
            'report_type': 'group',
            'start_date': sd,
            'end_date': ed,
            'generated_at': datetime.now().isoformat(),
            'period': {'start_date': sd, 'end_date': ed, 'total_days': range_days},
            'parameters': {
                'type': 'group', 'group_user_id': int(primary_uid),
                'group_user_ids': [int(i) for i in ordered_ids],
                'merged': bool(is_merged),
                'start_date': sd, 'end_date': ed, 'ranking_limit': ranking_limit,
            },
            'group_info': group_info,
            'basic_stats': basic_stats,
            'my_stats': my_stats,
            'time_analysis': time_analysis,
            'member_rankings': member_rankings,
            'monthly_mvp': monthly_mvp,
            'silent_members_preview': silent_preview,
            'silent_count': silent_count,
            'vocabulary': vocabulary,
            'highlights': highlight_info,
            'group_card_map': {k: v for k, v in group_cards.items() if v} if platform == 'wechat' else {
                info['lookup_id']: info['name']
                for info in member_info_cache.values() if info.get('lookup_id')
            },
            'member_display_map': {
                alias: info['name']
                for k_, info in member_info_cache.items()
                for alias in ({info['lookup_id']} | members[k_].get('aliases', set()))
                if alias
            },
            'caliber_notes': {
                'scope': scope_note,
                'merge': merge_note,
                'names': (
                    '昵称优先级为当前群名片、微信原昵称、群内显示名；全程不使用好友备注，本人同样显示群内昵称。'
                    if platform == 'wechat' else
                    '昵称优先级为 QQ 群名片、QQ 原昵称、群内显示名；全程不使用好友备注，本人同样显示群内昵称。'
                ),
                'words': '字数仅统计文本/引用回复/转发类消息字符（含标点与字母数字），图片/表情/语音/系统消息字数计 0。',
                'night': '深夜发言为 23:00–06:00 时段；早起发言为 06:00–09:00 时段；连发王为同一群友相邻发言间隔 ≤10 分钟的最大连续条数。',
                'silent': silent_note,
            },
        }
        _p(99, '群年度报告内容已生成...')
        logger.info(
            f'群年度报告生成完成：{group_name}（{"合并 " + str(len(ordered_ids)) + " 个群" if is_merged else "单群"}），'
            f'{valid_count} 条，{speaker_count} 人发言，耗时 {(datetime.now() - t_start).total_seconds():.1f}s'
        )
        return report
