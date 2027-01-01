"""一次性/可重复执行的 QQ 群数据归属修复与全量补导工具。

修复目标：
1. 解析磁盘上所有 QCE 群导出 JSON（修正群号提取：group_<名>_<群号>_<日期>），按真实群号合并并按 msgId 去重。
2. 将 DB 中残留的 QQ 群消息（含错挂在私聊好友 user_id 下、孤儿 user_id 下、QCE 在线同步新增的增量消息）
   按 source_id(msgId) / (毫秒时间戳+发送者) / 群名唯一匹配 / 原群号 精确归并到正确群会话。
3. 建立 qq_member_names(group_code, uin, group_card, nick) 表，严格区分群名片、QQ 原昵称与好友备注（不存备注作主名）。
4. 把导出 JSON 自带的成员 base64 头像写入本地 data/qq_member_avatars/<uin>.jpg，供离线头像服务优先使用。
5. 先在线备份数据库再单事务原子替换全部 QQ 群消息；不改动私聊消息（仅修复被错误标成 group 或与群消息同 source_id 的行）。
"""
import base64
import hashlib
import json
import os
import re
import sqlite3
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.utils import safe_json_load
from parsers.qq_parser import normalize_qq_raw_message
from processors.avatar_service import _db_path

DEFAULT_SCAN_ROOTS = [
    str(Path(__file__).resolve().parent.parent),
    str(Path.home() / 'Desktop'),
    str(Path.home() / 'Documents'),
]
SKIP_DIRS = {'node_modules', '.git', '$RECYCLE.BIN', 'System Volume Information', 'xwechat_files', 'WeChat Files', 'Wechat Files', '微信聊天', '__pycache__'}


def find_qq_group_files(roots: Optional[List[str]] = None) -> List[Path]:
    roots = roots or DEFAULT_SCAN_ROOTS
    found: Dict[str, Path] = {}
    for root in roots:
        rp = Path(root)
        if not rp.is_dir():
            continue
        for dp, dns, fns in os.walk(rp):
            dns[:] = [d for d in dns if d not in SKIP_DIRS and '@chatroom' not in d]
            for fn in fns:
                low = fn.lower()
                if not low.endswith('.json') or not low.startswith('group_'):
                    continue
                if '@chatroom' in low or 'group_chat_complete' in low or 'manifest' in low:
                    continue
                p = Path(dp) / fn
                found[str(p.resolve())] = p
    return sorted(found.values(), key=lambda p: p.stat().st_size)


def _extract_group_code(chat_info: Dict[str, Any], filename: str) -> Optional[str]:
    for k in ('groupCode', 'groupUin', 'peerUid', 'id'):
        v = chat_info.get(k)
        if v is not None and str(v).isdigit() and str(v) not in ('0', '1'):
            return str(v)
    for pat in (
        r'^group_.+_(\d{5,12})_\d{8}_\d{6}\.json$',
        r'^group_(\d{5,12})_\d{8}',
        r'_(\d{5,12})_\d{8}_\d{6}\.json$',
        r'^group_(\d{5,12})(?:_|$)',
    ):
        m = re.search(pat, filename, re.I)
        if m:
            return m.group(1)
    return None


def _file_stamp(path: Path) -> str:
    m = re.search(r'_(\d{8})_(\d{6})\.json$', path.name)
    if m:
        return m.group(1) + m.group(2)
    return datetime.fromtimestamp(path.stat().st_mtime).strftime('%Y%m%d%H%M%S')


def _parse_one_file(path: Path) -> Dict[str, Any]:
    data = safe_json_load(str(path))
    if not isinstance(data, dict) or not isinstance(data.get('messages'), list):
        return {'path': str(path), 'ok': False}
    ci = data.get('chatInfo') if isinstance(data.get('chatInfo'), dict) else {}
    raw_type = str(ci.get('type', '')).lower()
    is_group = raw_type in ('2', 'group', '群聊') or not raw_type
    if not is_group:
        return {'path': str(path), 'ok': False}
    code = _extract_group_code(ci, path.name)
    if not code:
        return {'path': str(path), 'ok': False}
    name = str(ci.get('name') or ci.get('groupName') or '').strip() or code
    self_uin = str(ci.get('selfUin') or '').strip()
    self_uid = str(ci.get('selfUid') or '').strip()
    self_name = str(ci.get('selfName') or '').strip()

    compact = []
    # card/nick 的元数据按 (uin或uid) 暂存列表，主进程统一按时间戳合并
    meta_pairs: List[Tuple[str, str, str, str, int]] = []  # (key_id, uin, group_card, nick, ts_ms)
    stamps_hist_names: set = {name}

    for msg in data['messages']:
        if not isinstance(msg, dict):
            continue
        try:
            it = normalize_qq_raw_message(msg, self_uin, self_uid)
        except Exception:
            continue
        content = it['content']
        mtype = it['message_type']
        is_sys = bool(it['is_system']) or mtype == 'system'
        if not content and mtype == 'text':
            continue
        rc = it['raw_compact']
        ts_raw = msg.get('timestamp') or msg.get('msgTime')
        try:
            ts_ms = int(float(ts_raw)) if ts_raw is not None else int(it['dt'].timestamp() * 1000)
            if ts_ms < 10_000_000_000:
                ts_ms *= 1000
        except (TypeError, ValueError):
            ts_ms = int(it['dt'].timestamp() * 1000)
        ts_str = it['ts_str']
        sender_uin = str(rc.get('sender_uin') or '').strip()
        sender_uid = str(rc.get('sender_uid') or '').strip()
        gc = str(rc.get('group_card') or '').strip()
        nk = str(rc.get('nick') or '').strip()
        is_self = bool(it['is_self'])
        sender_id = '系统' if is_sys else ('self' if is_self else (sender_uin or sender_uid or '未知'))

        key = it['source_id']
        if not key.startswith('qqid:'):
            key = 'qqh:' + hashlib.sha1(
                f"{code}|{ts_str}|{sender_uin or sender_uid}|{content[:200]}".encode('utf-8', 'ignore')
            ).hexdigest()[:32]

        compact.append((key, code, ts_str, sender_uin, sender_uid, sender_id, content, mtype,
                        1 if is_self else 0, gc, nk, 1 if is_sys else 0, ts_ms, it['raw_compact'].get('msgId') or ''))

        if not is_sys:
            key_id = sender_uin or sender_uid
            if key_id:
                meta_pairs.append((key_id, sender_uin, gc, nk, ts_ms))

    avatars = data.get('avatars') if isinstance(data.get('avatars'), dict) else {}
    return {
        'path': str(path), 'ok': True, 'code': code, 'name': name, 'stamp': _file_stamp(path),
        'self_uin': self_uin, 'self_uid': self_uid, 'self_name': self_name,
        'compact': compact, 'meta': meta_pairs, 'avatars': avatars, 'names': stamps_hist_names,
    }


def run_repair(progress_cb=print, reuse_backup_path: Optional[str] = None) -> Dict[str, Any]:
    started = time.time()
    db_path = Path(_db_path())
    backup_dir = db_path.parent / 'backups'
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts_tag = datetime.now().strftime('%Y%m%d_%H%M%S')
    backup_path = Path(reuse_backup_path) if reuse_backup_path else (backup_dir / f'chat_analyzer_before_qq_fix_{ts_tag}.db')

    src_conn = sqlite3.connect(str(db_path), timeout=60)
    if backup_path.exists() and reuse_backup_path:
        progress_cb(f'[1/6] 复用已完成的备份 {backup_path}（{backup_path.stat().st_size:,} 字节）')
    else:
        progress_cb(f'[1/6] 在线备份数据库 -> {backup_path}')
        dst_conn = sqlite3.connect(str(backup_path))
        with dst_conn:
            src_conn.backup(dst_conn)
        dst_conn.close()

    src_conn.row_factory = sqlite3.Row
    c = src_conn.cursor()
    before_stats = c.execute(
        "SELECT COUNT(*), MIN(timestamp), MAX(timestamp) FROM chat_messages WHERE platform='qq' AND chat_type='group'"
    ).fetchone()
    progress_cb(f'  修复前 QQ group 行数: {before_stats[0]:,}，范围 {before_stats[1]} ~ {before_stats[2]}')

    # ---- 2. 解析磁盘所有群导出文件 ----
    files = find_qq_group_files()
    progress_cb(f'[2/6] 扫描到 {len(files)} 个候选 QQ 群导出 JSON，开始并发解析…')
    global_by_key: Dict[str, tuple] = {}
    group_name_best: Dict[str, Tuple[str, str]] = {}  # code -> (stamp, name)
    group_names_all: Dict[str, set] = defaultdict(set)
    member_card: Dict[Tuple[str, str], Tuple[int, str]] = {}  # (group_code or '', key_id) -> (ts_ms, card)
    member_nick: Dict[Tuple[str, str], Tuple[int, str]] = {}
    avatars_map: Dict[str, str] = {}
    self_uins: set = set()
    self_names: Counter = Counter()
    parsed_files = 0

    def merge_meta_pairs(pairs, card_dst, nick_dst, group_code=''):
        best_card = {}
        best_nick = {}
        for key_id, _su, gc, nk, tms in pairs:
            if gc:
                prev = best_card.get(key_id)
                if not prev or tms >= prev[0]:
                    best_card[key_id] = (tms, gc)
            if nk:
                prev = best_nick.get(key_id)
                if not prev or tms >= prev[0]:
                    best_nick[key_id] = (tms, nk)
        for dst, local in ((card_dst, best_card), (nick_dst, best_nick)):
            for kid, val in local.items():
                k = (group_code, kid)
                if k not in dst or val[0] >= dst[k][0]:
                    dst[k] = val

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(_parse_one_file, p): p for p in files}
        for done, fut in enumerate(as_completed(futures), start=1):
            try:
                r = fut.result()
            except Exception as exc:
                progress_cb(f'  解析失败 {futures[fut].name}: {exc}')
                continue
            if not r.get('ok'):
                continue
            parsed_files += 1
            code = r['code']
            stamp = r['stamp']
            prev_best = group_name_best.get(code)
            if not prev_best or stamp >= prev_best[0]:
                group_name_best[code] = (stamp, r['name'])
            for nm in r['names']:
                if nm and nm != code:
                    group_names_all[nm].add(code)
            group_names_all[group_name_best[code][1]].add(code)
            if r['self_uin']:
                self_uins.add(r['self_uin'])
            if r['self_name']:
                self_names[r['self_name']] += 1

            for row in r['compact']:
                k = row[0]
                existing = global_by_key.get(k)
                if existing is None:
                    global_by_key[k] = list(row)
                else:
                    # 合并互补的群名片 / QQ昵称（同一 msgId 在不同导出批次里字段完整度不同）
                    if not existing[9] and row[9]:
                        existing[9] = row[9]
                    if not existing[10] and row[10]:
                        existing[10] = row[10]
            merge_meta_pairs(r['meta'], member_card, member_nick, group_code=code)
            # 同时维护全群通用 QQ 原昵称（group_code=''）
            global_nick_pairs = [(kid, su, '', nk, tms) for (kid, su, _gc, nk, tms) in r['meta'] if nk]
            merge_meta_pairs(global_nick_pairs, {}, member_nick, group_code='')

            for uin, av in r['avatars'].items():
                if isinstance(av, str) and av.startswith('data:image') and uin not in avatars_map:
                    avatars_map[str(uin)] = av

            if done % 20 == 0 or done == len(files):
                progress_cb(f'  已解析 {done}/{len(files)} 文件，累计去重消息 {len(global_by_key):,}，覆盖群 {len(group_name_best)} 个')

    # 本人昵称存入 member_nick 全局表（便于群报告本人显示群昵称）
    if self_names and self_uins:
        main_self_name = self_names.most_common(1)[0][0]
        for su in self_uins:
            k = ('', su)
            if k not in member_nick:
                member_nick[k] = (0, main_self_name)

    progress_cb(f'[3/6] 读取 DB 现有 QQ 消息并识别未包含在磁盘导出中的增量行…')
    users_map = {r['id']: dict(r) for r in c.execute("SELECT id, identifier, real_name, nickname, avatar_url FROM users WHERE platform='qq'")}
    group_code_known = set(group_name_best.keys())
    name_to_unique_code = {nm: next(iter(codes)) for nm, codes in group_names_all.items() if len(codes) == 1}

    # 磁盘 (ts秒, sender_uin/uid/self) -> group_code 索引（DB timestamp 仅精确到秒，按秒匹配；冲突标 ''）
    ts_sender_code: Dict[Tuple[int, str], str] = {}
    disk_legacy_sigs: set = set()
    for row in global_by_key.values():
        if row[11]:  # system
            continue
        _, code, ts_s, su, suid, _, content, _, is_self_f, _, _, _, tms, _ = row
        sec = int(tms // 1000) if tms else 0
        sig_sids = {x for x in (su, suid) if x}
        if is_self_f or su in self_uins:
            sig_sids.add('self')
            if su in self_uins:
                sig_sids.discard(su)
        for sid in sig_sids:
            kk = (sec, sid)
            prev = ts_sender_code.get(kk)
            if prev is None:
                ts_sender_code[kk] = code
            elif prev != code:
                ts_sender_code[kk] = ''
        for sid in (sig_sids or {str(row[5])}):
            disk_legacy_sigs.add((sec, sid, (content or '')[:120]))

    db_rows = c.execute(
        "SELECT id, user_id, chat_name, sender_id, message, timestamp, message_type, raw_data, source_id "
        "FROM chat_messages WHERE platform = 'qq' AND chat_type = 'group'"
    ).fetchall()

    extra_rows: List[Tuple[str, list, str]] = []  # (group_code, normalized_tuple_like, chat_name)
    user_extra_codes: Dict[int, Counter] = defaultdict(Counter)
    unmatched_name_groups: Dict[str, str] = {}

    for r in db_rows:
        uid = r['user_id']
        raw = {}
        if r['raw_data']:
            try:
                raw = json.loads(r['raw_data'])
            except Exception:
                raw = {}
        if not isinstance(raw, dict):
            raw = {}
        sid_key = r['source_id'] or (f"qqid:{raw['msgId']}" if raw.get('msgId') else '')
        if sid_key and sid_key in global_by_key:
            # 磁盘已有完整版本；顺带吸收 DB 里可能存在的 card/nick 字段
            continue
        content = r['message'] or ''
        mtype = r['message_type'] or 'text'
        ts_str = r['timestamp'] or ''
        try:
            dt = datetime.strptime(ts_str[:19], '%Y-%m-%d %H:%M:%S')
            tms = int(dt.timestamp() * 1000)
        except ValueError:
            tms = 0
        su = str(raw.get('sender_uin') or '').strip()
        suid = str(raw.get('sender_uid') or '').strip()
        old_sender_id = str(r['sender_id'] or '').strip()
        if not su and old_sender_id.isdigit() and old_sender_id not in self_uins:
            su = old_sender_id
        is_self = bool(raw.get('isSend') or raw.get('is_sender') or old_sender_id in ('self', 'me') or (old_sender_id.isdigit() and old_sender_id in self_uins) or (su and su in self_uins))
        if is_self and not su and old_sender_id.isdigit():
            su = old_sender_id
        key = sid_key or ''
        is_sys = bool(raw.get('is_system')) or mtype == 'system' or old_sender_id == '系统'
        # 注意：旧解析器的 raw.sender_name 可能是备注，DB-only 行只信明确的新字段 group_card / nick
        gc = str(raw.get('group_card') or '').strip()
        nk = str(raw.get('nick') or '').strip()
        if is_sys:
            sender_id = '系统'
        else:
            sender_id = 'self' if is_self else (su or suid or old_sender_id or '未知')
        # 旧 source_id 为 NULL 的行若与磁盘导出同秒同发送者同正文，视为磁盘消息的旧库副本，跳过防重复
        sec_t = tms // 1000 if tms else 0
        sig_ids = {x for x in (su, suid) if x}
        if is_self:
            sig_ids.add('self')
            if su in self_uins:
                sig_ids.discard(su)
        if not sig_ids and old_sender_id:
            sig_ids.add(old_sender_id)
        if any((sec_t, sid, content[:120]) in disk_legacy_sigs for sid in sig_ids):
            continue

        # 判定真实群号（先于非 msgId 的 hash key 生成，保证与磁盘 hash 规则一致）
        chat_name = str(r['chat_name'] or '').strip()
        u_ident = str((users_map.get(uid) or {}).get('identifier') or '').strip()
        code = ''
        for sid in list(sig_ids):
            if sid and (sec_t, sid) in ts_sender_code and ts_sender_code[(sec_t, sid)]:
                code = ts_sender_code[(sec_t, sid)]
                break
        if not key.startswith('qqid:'):
            code_for_hash = code or chat_name or u_ident or 'unknown'
            key = 'qqh:' + hashlib.sha1(
                f"{code_for_hash}|{ts_str}|{su or suid or ''}|{content[:200]}".encode('utf-8', 'ignore')
            ).hexdigest()[:32]
        if not code and chat_name in name_to_unique_code:
            code = name_to_unique_code[chat_name]
        if not code and u_ident in group_code_known:
            # 当前 user_id 的 identifier 本身就是已知群号；除非 chat_name 明确指向另一个已知群
            if not (chat_name in name_to_unique_code and name_to_unique_code[chat_name] != u_ident):
                code = u_ident
        if not code and chat_name in unmatched_name_groups:
            code = unmatched_name_groups[chat_name]
        extra_rows.append((code, (key, code, ts_str, su, suid, sender_id, content, mtype,
                                  int(is_self), gc, nk, int(is_sys), tms, str(raw.get('msgId') or '')),
                           chat_name, uid, u_ident))
        user_extra_codes[uid][code] += 1

    # 为还没定下群号的 extra 行用同 user_id 下其它行的多数群号兜底
    user_majority_code = {}
    for uid, ctr in user_extra_codes.items():
        codes_non_empty = [(c_, n) for c_, n in ctr.items() if c_]
        if codes_non_empty:
            user_majority_code[uid] = max(codes_non_empty, key=lambda x: x[1])[0]

    final_unmatched_groups: Dict[str, Tuple[str, str]] = {}  # synthetic_key -> (code, display_name)
    clean_list: List[list] = list(global_by_key.values())
    extra_inserted = 0
    for code, tup_raw, chat_name, uid, u_ident in extra_rows:
        tup = list(tup_raw)
        key = tup[0]
        if key in global_by_key:
            continue
        if not code:
            code = user_majority_code.get(uid, '')
        if not code:
            u_row = users_map.get(uid) or {}
            u_real = str(u_row.get('real_name') or '')
            u_nick = str(u_row.get('nickname') or '')
            if u_ident and u_ident.isdigit() and (u_real.startswith('群聊') or chat_name == u_nick):
                # 原本就是群会话 user_id，仅群号未出现在磁盘导出里，直接沿用其数字群号
                code = u_ident
                disp_name = chat_name or u_nick or code
                group_name_best.setdefault(code, ('99999999999999', disp_name))
            else:
                # 无法确认数字群号：按群名聚合成同一个 synthetic 会话，避免按错误 user_id 拆散
                base_label = chat_name or (u_ident if not u_ident.isdigit() else '') or f'群聊会话{uid}'
                sk = 'sessname:' + hashlib.md5(base_label.encode('utf-8')).hexdigest()[:14]
                code = sk
                disp_name = base_label
                group_name_best.setdefault(code, ('99999999999999', disp_name))
            final_unmatched_groups[code] = (code, disp_name)
        tup[1] = code
        if not tup[2] or len(tup[2]) < 19:
            continue
        # 用本群已学到的 card/nick 回填 extra 行的空值，避免备注
        su_or_uid = tup[3] or tup[4]
        if not tup[9] and su_or_uid:
            tup[9] = (member_card.get((code, su_or_uid)) or (0, ''))[1]
        if not tup[10] and su_or_uid:
            tup[10] = (member_nick.get((code, su_or_uid)) or member_nick.get(('', su_or_uid)) or (0, ''))[1]
        global_by_key[key] = tup
        clean_list.append(tup)
        extra_inserted += 1

    progress_cb(f'  磁盘去重消息 {len(clean_list) - extra_inserted:,}，DB 独有增量补入 {extra_inserted:,}，合并后总计 {len(clean_list):,} 条')

    # ---- 4. 本地 QQ 成员头像落盘 ----
    qq_av_dir = Path(__file__).resolve().parent.parent / 'data' / 'qq_member_avatars'
    qq_av_dir.mkdir(parents=True, exist_ok=True)
    saved_av = 0
    for uin, data_uri in avatars_map.items():
        if not uin.isdigit():
            continue
        target = qq_av_dir / f'{uin}.jpg'
        if target.exists() and target.stat().st_size > 200:
            continue
        try:
            raw_b = base64.b64decode(data_uri.split(',', 1)[1])
            if 200 < len(raw_b) < 500_000:
                target.write_bytes(raw_b)
                saved_av += 1
        except Exception:
            pass
    progress_cb(f'[4/6] 本地 QQ 成员头像已保存 {saved_av} 张（目录共 {len(list(qq_av_dir.glob("*.jpg")))} 张）')

    # ---- 5. 构建规范群 users 与 qq_member_names ----
    group_code_to_name: Dict[str, str] = {}
    for code in list(group_name_best.keys()):
        group_code_to_name[code] = group_name_best[code][1]
    # 对 extra 行有原始名称的会话更新展示群名
    for tup in clean_list:
        code = tup[1]
        if code not in group_code_to_name:
            group_code_to_name[code] = code

    progress_cb('[5/6] 事务写入：重建规范群会话、qq_member_names 并原子替换 QQ 群消息…')
    c.execute("DROP TABLE IF EXISTS qq_member_names")
    c.execute("""
        CREATE TABLE qq_member_names (
            group_code TEXT NOT NULL DEFAULT '',
            uin TEXT NOT NULL,
            group_card TEXT NOT NULL DEFAULT '',
            nick TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (group_code, uin)
        )
    """)
    c.execute("CREATE INDEX IF NOT EXISTS idx_qq_member_names_group ON qq_member_names(group_code)")

    # 汇总每个 (group_code, key_id) 的 card 与全局 nick
    key_ids = set(k[1] for k in member_card.keys() if k[0]) | set(k[1] for k in member_nick.keys() if k[0])
    card_map = {}
    for (gc_code, kid), (_t, val) in member_card.items():
        if gc_code and val:
            card_map[(gc_code, kid)] = val
    nick_map = {}
    for (gc_code, kid), (_t, val) in member_nick.items():
        if val and (gc_code == '' or (gc_code, kid) not in member_nick or member_nick[(gc_code, kid)][0] == _t):
            nick_map[(gc_code, kid)] = val
    # 确保每个 group_card 对应的成员也有本群或全局 nick 行
    name_rows = []
    all_kids_by_gc: Dict[str, set] = defaultdict(set)
    for (gc_code, kid) in list(card_map.keys()) + list(nick_map.keys()):
        all_kids_by_gc[gc_code].add(kid)
    for gc_code, kids in all_kids_by_gc.items():
        for kid in kids:
            nk_val = (member_nick.get((gc_code, kid)) or member_nick.get(('', kid)) or (0, ''))[1]
            gc_val = card_map.get((gc_code, kid), '') if gc_code else ''
            name_rows.append((gc_code, kid, gc_val, nk_val or ''))
    c.executemany("INSERT OR REPLACE INTO qq_member_names (group_code, uin, group_card, nick) VALUES (?, ?, ?, ?)", name_rows)

    # 关闭只读连接，释放读快照，避免写事务升级锁冲突
    try:
        src_conn.commit()
    except Exception:
        pass
    src_conn.close()

    # 记录孤儿群 users 候选 id（清理时仅限无剩余消息且非好友昵称的行，绝不误删私聊联系人）
    orphan_group_uids = [
        uid for uid, u in users_map.items()
        if str(u.get('real_name') or '').startswith('群聊') or uid in (694, 695, 691)
    ]

    # 写入前检查 group_code 是否撞上现存私聊用户的 identifier
    conn_w = sqlite3.connect(str(db_path), timeout=120, isolation_level=None)
    w = conn_w.cursor()
    w.execute('PRAGMA busy_timeout = 120000')
    w.execute('BEGIN IMMEDIATE')
    try:
        # 删除现有全部 QQ 群会话消息（私聊行保留；与群消息 source_id 冲突的私聊错标行由 upsert 自动搬正）
        w.execute("DELETE FROM chat_messages WHERE platform='qq' AND chat_type='group'")

        # 预建全部 group_code -> users.id
        group_user_ids: Dict[str, int] = {}
        for code, gname in group_code_to_name.items():
            row = w.execute("SELECT id FROM users WHERE platform='qq' AND identifier=?", (code,)).fetchone()
            gh_avatar = f'https://p.qlogo.cn/gh/{code}/{code}/100/' if code.isdigit() else ''
            real_label = f'群聊{gname}' if (code.isdigit() or code.startswith('sessname:')) else gname
            if row:
                uid = row[0]
                w.execute(
                    "UPDATE users SET real_name=?, nickname=?, avatar_url=COALESCE(NULLIF(avatar_url,''), ?) WHERE id=?",
                    (real_label, gname, gh_avatar, uid),
                )
            else:
                w.execute(
                    "INSERT INTO users (platform, identifier, real_name, nickname, avatar_url) VALUES ('qq', ?, ?, ?, ?)",
                    (code, real_label, gname, gh_avatar or None),
                )
                uid = w.execute("SELECT id FROM users WHERE platform='qq' AND identifier=?", (code,)).fetchone()[0]
            group_user_ids[code] = uid

        insert_sql = """
            INSERT INTO chat_messages
            (user_id, chat_type, chat_name, sender_id, message, timestamp, message_type, platform, raw_data, source_id)
            VALUES (?, 'group', ?, ?, ?, ?, ?, 'qq', ?, ?)
            ON CONFLICT(platform, source_id) WHERE source_id IS NOT NULL DO UPDATE SET
                user_id=excluded.user_id, chat_type='group', chat_name=excluded.chat_name,
                sender_id=excluded.sender_id, message=excluded.message, timestamp=excluded.timestamp,
                message_type=excluded.message_type, raw_data=excluded.raw_data
        """
        batch = []
        inserted_count = 0
        for row in clean_list:
            (key, code, ts_str, su, suid, sender_id, content, mtype, is_self, gc, nk, is_sys, _tms, msg_id) = row
            if not ts_str or len(ts_str) < 19:
                continue
            uid = group_user_ids.get(code)
            if not uid:
                continue
            gname = group_code_to_name.get(code, code)
            rc = {
                'type': mtype, 'timestamp': ts_str, 'sender_uin': su or '', 'sender_uid': suid or '',
                'sender_name': (gc or nk or ''), 'isSend': bool(is_self), 'is_sender': bool(is_self),
                'is_system': bool(is_sys), 'msgId': msg_id or key,
            }
            if gc:
                rc['group_card'] = gc
            if nk:
                rc['nick'] = nk
            batch.append((uid, gname, sender_id, content, ts_str[:19], mtype, json.dumps(rc, ensure_ascii=False, separators=(',', ':')), key))
            if len(batch) >= 4000:
                w.executemany(insert_sql, batch)
                inserted_count += len(batch)
                batch = []
        if batch:
            w.executemany(insert_sql, batch)
            inserted_count += len(batch)

        # 仅清理没有任何剩余消息的旧孤儿群 users 行（绝不删除有私聊消息的 QQ 好友行）
        for ouid in orphan_group_uids:
            w.execute(
                "DELETE FROM users WHERE id=? AND platform='qq' "
                "AND NOT EXISTS (SELECT 1 FROM chat_messages WHERE user_id=? LIMIT 1)",
                (ouid, ouid),
            )
        w.execute("COMMIT")
    except Exception:
        w.execute("ROLLBACK")
        raise
    finally:
        conn_w.close()

    # 同步一次 ANALYZE 让 SQLite 新统计信息生效
    vc = sqlite3.connect(str(db_path), timeout=60)
    vc.execute("ANALYZE")
    vc.commit()

    # 汇报验证
    conn_check = sqlite3.connect(str(db_path), timeout=30)
    after_cnt, mn, mx = conn_check.execute(
        "SELECT COUNT(*), MIN(timestamp), MAX(timestamp) FROM chat_messages WHERE platform='qq' AND chat_type='group'"
    ).fetchone()
    distinct_groups = conn_check.execute(
        "SELECT COUNT(DISTINCT user_id) FROM chat_messages WHERE platform='qq' AND chat_type='group'"
    ).fetchone()[0]
    still_orphan = conn_check.execute("""
        SELECT COUNT(*) FROM chat_messages cm LEFT JOIN users u ON u.id=cm.user_id
        WHERE cm.platform='qq' AND cm.chat_type='group' AND u.id IS NULL
    """).fetchone()[0]
    top_groups = conn_check.execute("""
        SELECT cm.user_id, u.identifier, u.nickname, COUNT(*), MIN(cm.timestamp), MAX(cm.timestamp), COUNT(DISTINCT cm.sender_id)
        FROM chat_messages cm JOIN users u ON u.id=cm.user_id
        WHERE cm.platform='qq' AND cm.chat_type='group'
        GROUP BY cm.user_id ORDER BY 4 DESC LIMIT 20
    """).fetchall()
    conn_check.close()

    res = {
        'backup': str(backup_path), 'before_count': before_stats[0], 'after_count': after_cnt,
        'distinct_groups': distinct_groups, 'still_orphan': still_orphan,
        'min_ts': mn, 'max_ts': mx, 'duration_sec': round(time.time() - started, 1),
        'parsed_files': parsed_files, 'name_rows': len(name_rows), 'top_groups': top_groups,
    }
    progress_cb(f'[6/6] 完成！耗时 {res["duration_sec"]}s。修复后 QQ group：{after_cnt:,} 条 / {distinct_groups} 个会话 / 孤儿 {still_orphan} / 时间 {mn} ~ {mx}')
    for r in top_groups:
        progress_cb(f'  TOP 群: id={r[0]} 群号={r[1]} 名={r[2]} 条数={r[3]:,} 时间={r[4]}~{r[5]} 发言者={r[6]}')
    return res


if __name__ == '__main__':
    run_repair()
