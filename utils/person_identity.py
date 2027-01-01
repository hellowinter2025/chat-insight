#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨平台联系人身份归并（同一人的 QQ / 微信账号合并）。

背景：实名配置的约定是「相同实名 = 同一个人」，但实际数据里同一人的两个平台账号
经常只有一边填了真实姓名、另一边仍是昵称（例如微信实名「顾浚籍」昵称「轨迹」，
QQ 实名与昵称都是「轨迹」）。只按实名合并会把这类人拆成「QQ 一个、微信一个」两条。

规则：
- 每个联系人的实名与昵称（去首尾空白、合并连续空白、忽略大小写）都视为身份标识，
  共享任一标识的账号用并查集归并为同一个人；
- 群聊会话账号（real_name 以「群聊」开头）不是“人”，不参与归并，展示名保持原样；
- 展示名优先取「不与组内任何昵称相同」的实名（出现次数最多者），否则取出现最多的
  实名，再退到昵称、标识符。这样 顾浚籍/轨迹 → 顾浚籍、宋世峰/Drew → 宋世峰、
  仲周文硕/浔 → 仲周文硕。

报告的社交、深度统计都只以展示名作好友键，所以同一人的多平台账号会自动合并计算。
"""
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Tuple

GROUP_NAME_PREFIX = '群聊'


def normalize_name(value: Any) -> str:
    """用于身份比对的规范化：去首尾空白、合并连续空白、忽略大小写。"""
    return ' '.join(str(value or '').split()).strip().casefold()


def _is_code_token(token: str) -> bool:
    """纯数字长串（QQ 号 / 手机号）不作为身份标识，避免撞号误合并。"""
    return token.isdigit() and len(token) >= 5


class PersonIdentity:
    """归并结果：每个 user_id 对应的统一展示名，以及每个展示名包含的账号。"""

    __slots__ = ('display_by_uid', 'uids_by_name', 'group_uids')

    def __init__(self, display_by_uid: Dict[Any, str], uids_by_name: Dict[str, List[Any]],
                 group_uids: set = None):
        self.display_by_uid = display_by_uid
        self.uids_by_name = uids_by_name
        self.group_uids = set(group_uids or ())

    def display_of(self, uid: Any, fallback: str = '未知用户') -> str:
        return self.display_by_uid.get(uid) or fallback


def build_person_identity(users: Iterable[Tuple[Any, str, str, str, str]]) -> PersonIdentity:
    """users: (user_id, platform, identifier, real_name, nickname) 的可迭代对象。"""
    rows: List[Tuple[Any, str, str, str, str]] = []
    for item in users:
        uid, platform, identifier, real_name, nickname = item
        rows.append((
            uid,
            str(platform or ''),
            str(identifier or '').strip(),
            str(real_name or '').strip(),
            str(nickname or '').strip(),
        ))

    parent: Dict[Any, Any] = {}

    def find(x: Any) -> Any:
        parent.setdefault(x, x)
        root = x
        while parent[root] != root:
            root = parent[root]
        while parent[x] != root:
            parent[x], x = root, parent[x]
        return root

    def union(a: Any, b: Any) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    group_uids = set()
    real_tokens = set()
    for uid, platform, identifier, real_name, nickname in rows:
        if real_name.startswith(GROUP_NAME_PREFIX):
            group_uids.add(uid)
            continue
        find(uid)
        ident_norm = normalize_name(identifier)
        real_norm = normalize_name(real_name)
        if real_norm and real_norm != ident_norm and not _is_code_token(real_norm):
            real_tokens.add(real_norm)

    token_owner: Dict[str, Any] = {}
    for uid, platform, identifier, real_name, nickname in rows:
        if uid in group_uids:
            continue
        ident_norm = normalize_name(identifier)
        real_norm = normalize_name(real_name)
        nick_norm = normalize_name(nickname)
        tokens = []
        if real_norm and real_norm != ident_norm and not _is_code_token(real_norm):
            tokens.append(real_norm)
        # 昵称识别力弱一些：至少 2 个字符才参与；单个字符的昵称只有在本组有人把同一字符串
        # 当实名时才参与（例如微信昵称「浔」与 QQ 实名「浔」），避免单字昵称误合并。
        if nick_norm and nick_norm != ident_norm and not _is_code_token(nick_norm) and nick_norm != real_norm:
            if len(nick_norm) >= 2 or nick_norm in real_tokens:
                tokens.append(nick_norm)
        for token in tokens:
            owner = token_owner.get(token)
            if owner is None:
                token_owner[token] = uid
            else:
                union(owner, uid)

    components: Dict[Any, List[Tuple[Any, str, str, str, str]]] = defaultdict(list)
    for row in rows:
        if row[0] in group_uids:
            continue
        components[find(row[0])].append(row)

    display_by_uid: Dict[Any, str] = {}
    used_names = set()
    # 群聊会话保持原展示名，不参与归并
    for uid, platform, identifier, real_name, nickname in rows:
        if uid in group_uids:
            name = real_name or nickname or identifier or f'群聊{uid}'
            display_by_uid[uid] = name
            used_names.add(name)

    def choose_display(members):
        nick_names = {normalize_name(m[4]) for m in members if m[4]}
        reals = Counter(m[3] for m in members if m[3])
        if reals:
            preferred = [(name, count) for name, count in reals.items()
                         if normalize_name(name) not in nick_names and name not in used_names]
            pool = preferred or [(name, count) for name, count in reals.items() if name not in used_names]
            if pool:
                pool.sort(key=lambda pair: (-pair[1], -len(pair[0]), pair[0]))
                return pool[0][0]
        nicks = Counter(m[4] for m in members if m[4])
        if nicks:
            pool = [(name, count) for name, count in nicks.items() if name not in used_names]
            if pool:
                pool.sort(key=lambda pair: (-pair[1], -len(pair[0]), pair[0]))
                return pool[0][0]
        for m in members:
            candidate = m[2] or f'用户{m[0]}'
            if candidate not in used_names:
                return candidate
        return f'用户{sorted(str(m[0]) for m in members)[0]}'

    for root in sorted(components.keys(), key=str):
        members = components[root]
        display = choose_display(members)
        used_names.add(display)
        for m in members:
            display_by_uid[m[0]] = display

    uids_by_name: Dict[str, List[Any]] = defaultdict(list)
    for row in rows:
        display = display_by_uid.get(row[0])
        if display is not None:
            uids_by_name[display].append(row[0])

    return PersonIdentity(display_by_uid, dict(uids_by_name), group_uids)


def load_person_identity(conn) -> PersonIdentity:
    """从 users 表构建身份映射（每次报告/统计时现查，实名修改立即生效）。"""
    rows = conn.execute(
        "SELECT id, platform, identifier, COALESCE(real_name, ''), COALESCE(nickname, '') FROM users"
    ).fetchall()
    return build_person_identity(rows)
