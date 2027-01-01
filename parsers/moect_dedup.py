#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Moect 数据入库时的旧格式（无 source_id）孪生行吸收清理。

历史遗留的旧版微信导出数据没有 server_id（source_id 为 NULL），
无法靠唯一索引与 Moect 新数据去重。当 Moect（MCP 同步或 JSON 导入）
写入同一会话的消息时，对同秒、同发送方向、正文/内容类别一致的新旧配对，
删除旧版残行、保留带完整 source_id 与元数据的新行。

严格一对一消费配对，绝不因同秒多条相似内容而多删旧行。
"""

import json
import re
from typing import Any, Dict, List, Tuple

_QUOTE_RE = re.compile(r'\[引用[^\]]*\]')
_IMG_TEXTS = {'[图片]', '[照片]'}
_EMO_TEXTS = {'[表情包]', '[动画表情]', '[表情]'}


def is_official_or_system_session(session_id: Any, category: Any = None) -> bool:
    """是否公众号 / 微信系统号 / 客服盒子（默认不纳入同步与导入）。"""
    sid = str(session_id or '').strip()
    cat = str(category or '').strip().lower()
    if cat == 'official':
        return True
    if not sid:
        return True
    if sid.startswith('gh_') or sid.endswith('@hardcode') or sid.endswith('@kefu.openim'):
        return True
    return sid in ('weixin', 'newsapp')


def _is_send_from_raw(sender_id: str, raw_json: Any) -> int:
    try:
        d = json.loads(raw_json) if raw_json else {}
        if isinstance(d, dict):
            if d.get('isSend') is not None:
                return int(d['isSend'] or 0)
            if d.get('is_sender') is not None:
                return 1 if d['is_sender'] else 0
            if d.get('direction') in ('outgoing', 'incoming'):
                return 1 if d['direction'] == 'outgoing' else 0
    except (ValueError, TypeError):
        pass
    return 1 if sender_id == 'self' else 0


def _sig(content: Any, msg_type: Any) -> Tuple[str, str]:
    """返回 (类别标签, 规范化文本)。纯占位空文本不返回 TXT，避免误配不同图片。"""
    m = ('' if content is None else str(content)).strip()
    mt = ('' if msg_type is None else str(msg_type)).lower()
    if m in _IMG_TEXTS or m.startswith('../images/') or m.startswith('images/') or mt == 'image':
        return ('IMG', '')
    if m in _EMO_TEXTS or m.startswith('[表情包') or mt == 'emoji':
        return ('EMO', '')
    if mt in ('voice', 'audio') or m == '[语音]':
        return ('VOI', '')
    if mt == 'video' or m == '[视频]':
        return ('VID', '')
    if mt == 'file' or m.startswith('[文件]'):
        return ('FIL', '')
    # 加好友系统招呼语：旧版去 XML 写中文说明，Moect 保留 <_wc_custom_link_> 原始标签，按“添加了谁”归一
    if m.startswith('你已添加了') and '以上是打招呼的消息' in m:
        who = m.split('，')[0]
        return ('ADDF', who)
    # 撤回提示：旧版尾部多拼了数字或时间戳（你撤回了一条消息0 / ...1760715719）
    m_recall = re.sub(r'(撤回了一条消息)\d+$', r'\1', m)
    if '撤回了一条消息' in m_recall and len(m_recall) < 40:
        return ('RECAL', m_recall)
    # 红包 / 转账文案归一（系统/账务提示方向标记新旧口径不同，允许同桶内不看方向一对一配对）
    if m == '微信红包' or m.startswith('[微信红包]') or mt == 'hongbao':
        return ('HB', '')
    if m.startswith('[转账]') or m.startswith('[转账收款]') or m.startswith('[微信转账]'):
        num_m = re.search(r'(\d+(?:\.\d+)?)', m.split(']', 1)[-1] or m)
        amt = num_m.group(1) if num_m else ''
        is_recv = ('[转账收款]' in m) or ('已收款' in m)
        return ('TRANS', f"{amt}|{'1' if is_recv else '0'}")
    if '恭喜发财，大吉大利' in m and (m == '恭喜发财，大吉大利' or '领取红包' in m):
        return ('HB2', '')
    # 音视频通话提示
    if mt == 'voip' or m.startswith('[语音通话]') or m.startswith('[视频通话]') or m == '[音视频通话]':
        return ('VOIP', '')
    # 转发/合并聊天记录：旧版把多条预览拼进正文，Moect 只保留标题
    if m.startswith('[转发的聊天记录]') or m.startswith('[聊天记录]') or mt == 'chatrecord':
        first_line = m.split('\n', 1)[0]
        title = first_line.replace('[转发的聊天记录]', '').replace('[聊天记录]', '').strip()
        return ('CHATREC', title)
    # 链接卡片：旧版“[链接] 标题\nURL”，Moect“[链接] 标题 · 来源”
    if m.startswith('[链接]') or mt == 'link':
        title = m[len('[链接]'):].split('\n', 1)[0].split(' · ', 1)[0].strip()
        return ('LINK', title)

    clean = m
    if '[引用 ' in clean and clean.endswith(']'):
        clean = clean.rsplit('[引用 ', 1)[0]
    clean = re.sub(r'\s+', ' ', clean).strip()
    if clean and clean != 'None' and not clean.startswith('<msg>'):
        return ('TXT', clean)
    return ('EMPTY', m)


def _has_legacy_rows(conn, user_ids: List[int]) -> bool:
    """判断这些用户是否还存在旧格式（无 source_id）微信行；利用部分索引，通常瞬间返回。"""
    uid_list = sorted(user_ids)
    for start in range(0, len(uid_list), 200):
        chunk = uid_list[start:start + 200]
        placeholders = ','.join('?' * len(chunk))
        row = conn.execute(
            f"SELECT 1 FROM chat_messages WHERE platform='wechat' "
            f"AND (source_id IS NULL OR source_id='') AND user_id IN ({placeholders}) LIMIT 1",
            chunk,
        ).fetchone()
        if row:
            return True
    return False


def absorb_legacy_wechat_rows(conn, rows: List[tuple]) -> int:
    """在给定连接（同一事务内）删除与即将写入的 Moect 行重复的旧版残行。返回删除条数。

    rows 元素格式与 INSERT 一致：
    (user_id, chat_type, chat_name, sender_id, content, dt, msg_type, platform, raw_json, source_id)
    """
    # 先收集目标用户并快速判断是否存在旧格式行；绝大多数情况下没有旧行，
    # 可直接返回，省去为每条新消息计算归一化签名（5 万条约 0.8s）。
    user_ids = set()
    for r in rows:
        if len(r) >= 10 and r[7] == 'wechat' and r[9]:
            user_ids.add(r[0])
    if not user_ids or not _has_legacy_rows(conn, user_ids):
        return 0

    new_buckets: Dict[Tuple[Any, str], List[Tuple[int, str, str, str]]] = {}
    for r in rows:
        if len(r) < 10 or r[7] != 'wechat' or not r[9]:
            continue
        uid, sender_id, content, dt, msg_type = r[0], r[3], r[4], r[5], r[6]
        ts_str = dt.strftime('%Y-%m-%d %H:%M:%S') if hasattr(dt, 'strftime') else str(dt)[:19]
        tag, norm_txt = _sig(content, msg_type)
        new_buckets.setdefault((uid, ts_str), []).append((
            1 if sender_id == 'self' else 0, tag, norm_txt, '' if content is None else str(content)
        ))

    legacy_buckets: Dict[Tuple[Any, str], List[Tuple[int, int, str, str, str]]] = {}
    uid_list = sorted(user_ids)
    for start in range(0, len(uid_list), 200):
        chunk = uid_list[start:start + 200]
        placeholders = ','.join('?' * len(chunk))
        cursor = conn.execute(
            f"SELECT id, user_id, sender_id, message, message_type, timestamp, raw_data "
            f"FROM chat_messages WHERE platform='wechat' "
            f"AND (source_id IS NULL OR source_id='') AND user_id IN ({placeholders})",
            chunk,
        )
        for lid, uid, lsender, lmsg, lmt, lts, lraw in cursor:
            ts_key = str(lts)[:19]
            tag, norm_txt = _sig(lmsg, lmt)
            direction = _is_send_from_raw(lsender or '', lraw)
            legacy_buckets.setdefault((uid, ts_key), []).append(
                (lid, direction, tag, norm_txt, '' if lmsg is None else str(lmsg))
            )

    to_delete: List[int] = []
    for key, incoming_list in new_buckets.items():
        candidates = legacy_buckets.get(key)
        if not candidates:
            continue
        used = [False] * len(candidates)
        # 第一轮：方向 + 精确原文优先配对，避免“引用后缀被裁掉”的歧义
        for inc_dir, _, _, raw_txt in incoming_list:
            for i, (lid, leg_dir, _, _, leg_raw) in enumerate(candidates):
                if not used[i] and leg_dir == inc_dir and leg_raw == raw_txt and raw_txt not in ('', 'None'):
                    used[i] = True
                    to_delete.append(lid)
                    break
        # 第二轮：规范化类别配对。系统提示/账务类不看方向（新旧 isSend 口径不同），其余看方向。
        matched_old = {x for x in to_delete}
        ignore_dir_tags = ('ADDF', 'RECAL', 'HB', 'HB2', 'TRANS', 'VOIP')
        dir_tags = ('TXT', 'CHATREC', 'LINK', 'IMG', 'EMO', 'VOI', 'VID', 'FIL')
        for inc_dir, tag, norm_txt, _ in incoming_list:
            found_idx = -1
            for i, (lid, leg_dir, ltag, lnorm_txt, _) in enumerate(candidates):
                if used[i]:
                    continue
                if lid in matched_old:
                    continue
                if tag in ignore_dir_tags and ltag == tag:
                    if tag in ('ADDF', 'RECAL', 'TRANS') and norm_txt != lnorm_txt:
                        continue
                    found_idx = i
                    break
                if tag in dir_tags and ltag == tag and leg_dir == inc_dir:
                    if tag in ('TXT', 'CHATREC', 'LINK') and norm_txt != lnorm_txt:
                        continue
                    found_idx = i
                    break
            if found_idx >= 0:
                used[found_idx] = True
                lid = candidates[found_idx][0]
                matched_old.add(lid)
                to_delete.append(lid)

    if to_delete:
        conn.executemany('DELETE FROM chat_messages WHERE id = ?', [(lid,) for lid in sorted(set(to_delete))])
        return len(set(to_delete))
    return 0
