"""统一头像解析、联网下载与本地磁盘缓存服务。

优先级与策略：
- 所有头像通过 `/api/users/<id>/avatar` 暴露统一小 URL，报告 JSON 不再内嵌巨大 base64。
- 服务端解析来源并把图片字节缓存到 `data/avatar_cache/u_<id>.<ext>`：
  - QQ：官方头像接口（好友 `q1.qlogo.cn/g?b=qq&nk=...`，群聊 `p.qlogo.cn/gh/...`）
    以及库内已有 base64/URL 来源。
  - 微信：优先读取 Moect 本地快照 `head_image.db` 中的头像 Blob（离线秒出），
    其次 `contact.db` 的 small/big_head_url、库内已有 URL/本地路径/base64，支持联网下载。
- 全部失败时返回动态 SVG 首字母占位图（200），前端永远不显示裂图。
"""
import base64
import hashlib
from weakref import WeakValueDictionary
import json
import os
import re
import sqlite3
from core.sqlite_options import configure_cache
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

from core.config import config
from core.cache import QueryCache
from parsers.moect_mcp import moect_data_dir

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = Path(config.get('database.path')).resolve().parent / 'data' / 'avatar_cache'
if Path(config.get('database.path')).name != 'chat_analyzer.db':
    CACHE_DIR /= hashlib.sha256(str(Path(config.get('database.path')).resolve()).encode()).hexdigest()[:16]
CACHE_DIR.mkdir(parents=True, exist_ok=True)

CACHE_TTL_SECONDS = 7 * 86400  # 本地缓存 7 天
FAIL_TTL_SECONDS = 10 * 60     # 在线下载失败负缓存 10 分钟，避免刷爆 CDN
MAX_IMAGE_BYTES = 8 * 1024 * 1024

_MIME_BY_MAGIC = [
    (b'\xff\xd8\xff', 'image/jpeg', '.jpg'),
    (b'\x89PNG', 'image/png', '.png'),
    (b'GIF8', 'image/gif', '.gif'),
    (b'BM', 'image/bmp', '.bmp'),
]

_locks_guard = threading.Lock()
_user_locks = WeakValueDictionary()
_fail_cache: Dict[int, float] = {}  # user_id -> fail timestamp
_paths_cache: Dict[str, Any] = {'ts': 0.0, 'paths': None}


def _lock_for(user_id: int) -> threading.Lock:
    with _locks_guard:
        lk = _user_locks.get(user_id)
        if lk is None:
            lk = threading.Lock()
            _user_locks[user_id] = lk
        return lk


def _db_path() -> str:
    raw = config.get('database.path') or 'chat_analyzer.db'
    p = Path(raw)
    if p.is_absolute():
        return str(p)
    cwd_path = Path.cwd() / p
    if cwd_path.is_file():
        return str(cwd_path)
    return str(PROJECT_ROOT / p)


def _detect_image(data: bytes, content_type: str = '') -> Optional[Tuple[str, str]]:
    """校验图片魔数并返回 (mime, ext)；非图片返回 None。"""
    if not data or len(data) < 64 or len(data) > MAX_IMAGE_BYTES:
        return None
    for magic, mime, ext in _MIME_BY_MAGIC:
        if data.startswith(magic):
            return mime, ext
    if len(data) > 12 and data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'image/webp', '.webp'
    # 极少数无标准魔数但 Content-Type 明确为图片的情况
    if content_type.lower().startswith('image/'):
        return content_type.split(';')[0].strip(), '.img'
    return None


def _cached_file(user_id: int) -> Optional[Path]:
    for ext in ('.jpg', '.png', '.gif', '.webp', '.bmp', '.img'):
        p = CACHE_DIR / f'u_{user_id}{ext}'
        try:
            if p.is_file() and p.stat().st_size >= 64:
                return p
        except OSError:
            continue
    return None


def save_user_avatar_bytes(user_id: int, data: bytes, ext: str) -> Path:
    target = CACHE_DIR / f'u_{user_id}{ext}'
    tmp = CACHE_DIR / f'.u_{user_id}_{os.getpid()}_{threading.get_ident()}.tmp'
    tmp.write_bytes(data)
    os.replace(tmp, target)
    # 清理旧的其它扩展名缓存
    for old_ext in ('.jpg', '.png', '.gif', '.webp', '.bmp', '.img'):
        p = CACHE_DIR / f'u_{user_id}{old_ext}'
        if p != target and p.exists():
            try:
                p.unlink()
            except OSError:
                pass
    _fail_cache.pop(user_id, None)
    return target


def _moect_snapshot_dirs() -> Tuple[Optional[Path], Optional[Path]]:
    """返回 (contact.db 路径, head_image.db 路径)，带 60 秒缓存。"""
    now = time.time()
    if _paths_cache['paths'] is not None and now - _paths_cache['ts'] < 60:
        return _paths_cache['paths']
    c_path = h_path = None
    data_dir = moect_data_dir()
    candidates: List[Path] = []
    if data_dir:
        cfg_file = data_dir / 'config.json'
        try:
            cfg = json.loads(cfg_file.read_text(encoding='utf-8-sig'))
            root = ((cfg.get('library') or {}).get('root') or '').strip()
            if root:
                candidates.append(Path(root))
        except Exception:
            pass
        archives = data_dir / 'archives'
        if archives.is_dir():
            snaps = sorted(archives.glob('*/snapshot_*'), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
            candidates.extend(snaps[:3])
    for snap in candidates:
        c = snap / 'contact' / 'contact.db'
        h = snap / 'head_image' / 'head_image.db'
        if c_path is None and c.is_file():
            c_path = c
        if h_path is None and h.is_file():
            h_path = h
        if c_path and h_path:
            break
    _paths_cache['paths'] = (c_path, h_path)
    _paths_cache['ts'] = now
    return _paths_cache['paths']


def wechat_local_head_blob(identifier: str) -> Optional[bytes]:
    """从 Moect 快照 head_image.db 只读提取微信头像 BLOB。"""
    if not identifier:
        return None
    _, h_path = _moect_snapshot_dirs()
    if not h_path:
        return None
    try:
        conn = sqlite3.connect(f'file:{h_path.as_posix()}?mode=ro', uri=True, timeout=3)
        try:
            row = conn.execute('SELECT image_buffer FROM head_image WHERE username = ?', (identifier,)).fetchone()
            return row[0] if row and row[0] else None
        finally:
            conn.close()
    except Exception:
        return None


def wechat_contact_head_urls(identifier: str) -> List[str]:
    """从 Moect 快照 contact.db 读取 small_head_url / big_head_url。"""
    if not identifier:
        return []
    c_path, _ = _moect_snapshot_dirs()
    if not c_path:
        return []
    try:
        conn = sqlite3.connect(f'file:{c_path.as_posix()}?mode=ro', uri=True, timeout=3)
        try:
            row = conn.execute('SELECT small_head_url, big_head_url FROM contact WHERE username = ?', (identifier,)).fetchone()
            if row:
                return [u for u in (row[0], row[1]) if u and str(u).startswith('http')]
            return []
        finally:
            conn.close()
    except Exception:
        return []


_uin_cache: Dict[str, Any] = {'self_uin': None, 'self_ts': 0.0, 'by_user': {}, 'ts': 0.0}


def _self_qq_uin(conn: sqlite3.Connection) -> str:
    """识别本人在 QQ 消息中的数字 UIN（取私聊出现频次最高的数字 sender_id）。"""
    now = time.time()
    if _uin_cache['self_uin'] and now - _uin_cache['self_ts'] < 300:
        return _uin_cache['self_uin']
    row = conn.execute(
        "SELECT sender_id, COUNT(*) c FROM chat_messages "
        "WHERE chat_type = 'private' AND sender_id GLOB '[0-9][0-9][0-9][0-9][0-9]*' "
        "GROUP BY sender_id ORDER BY c DESC LIMIT 1"
    ).fetchone()
    self_uin = str(row[0]) if row else ''
    _uin_cache['self_uin'] = self_uin
    _uin_cache['self_ts'] = now
    return self_uin


def resolve_qq_numeric_uin(conn: sqlite3.Connection, user_id: int, identifier: str) -> str:
    """把 QQ NT uid（u_xxx）或异常会话标识尽量还原为数字 QQ 号，用于官方头像接口。

    原理：私聊会话里对方发来的消息 sender_id 即对方真实 QQ 号；排除本人 UIN 后取最常见的数字账号。
    不修改 users.identifier（避免破坏去重键），仅返回用于头像接口的数字串。
    """
    ident = str(identifier or '').strip()
    if ident.isdigit():
        return ident
    cached = _uin_cache['by_user'].get(user_id)
    now = time.time()
    if cached and now - cached[1] < 600:
        return cached[0]
    self_uin = _self_qq_uin(conn)
    uin = ''
    try:
        cands = conn.execute(
            "SELECT sender_id, COUNT(*) c FROM chat_messages "
            "WHERE user_id = ? AND sender_id GLOB '[0-9][0-9][0-9][0-9][0-9]*' "
            "GROUP BY sender_id ORDER BY c DESC LIMIT 10",
            (user_id,),
        ).fetchall()
        for sender_id, _cnt in cands:
            s = str(sender_id or '').strip()
            if s.isdigit() and s != self_uin:
                uin = s
                break
    except Exception:
        uin = ''
    _uin_cache['by_user'][user_id] = (uin, now)
    return uin


def _is_qq_group(conn: sqlite3.Connection, user_id: int) -> bool:
    row = conn.execute(
        "SELECT 1 FROM chat_messages WHERE user_id = ? AND chat_type = 'group' LIMIT 1",
        (user_id,),
    ).fetchone()
    return bool(row)


def qq_official_avatar_url(identifier: str, is_group: bool = False) -> Optional[str]:
    identifier = str(identifier or '').strip()
    if not identifier or not identifier.isdigit():
        return None
    if is_group:
        return f'https://p.qlogo.cn/gh/{identifier}/{identifier}/100/'
    return f'https://q1.qlogo.cn/g?b=qq&nk={identifier}&s=100'


def canonical_avatar_url(user_id: int) -> str:
    return f'/api/users/{user_id}/avatar'


def normalize_avatar_ref(user_id: int) -> str:
    """报告/用户列表中统一使用的头像 URL（永远是指向本服务的小路径）。"""
    return canonical_avatar_url(int(user_id))


def _download_image(url: str, timeout: float = 7.0) -> Optional[Tuple[bytes, str, str]]:
    """服务端联网下载头像：直连优先，失败回退系统代理；避免携带 Referer 防盗链。"""
    if os.environ.get("CHAT_INSIGHT_OFFLINE") == "1":
        return None
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36',
        'Referer': '',
        'Accept': 'image/avif,image/webp,image/apng,image/*,*/*;q=0.8',
    }
    for trust_env in (False, True):
        try:
            sess = requests.Session()
            sess.trust_env = trust_env
            try:
                resp = sess.get(url, headers=headers, timeout=timeout, stream=True, allow_redirects=True)
                if resp.status_code != 200:
                    continue
                ctype = (resp.headers.get('Content-Type') or '').lower()
                if ctype.startswith('text/') or 'json' in ctype or 'html' in ctype:
                    continue
                chunks = []
                total = 0
                for chunk in resp.iter_content(chunk_size=16384):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > MAX_IMAGE_BYTES:
                        chunks = []
                        break
                    chunks.append(chunk)
                data = b''.join(chunks)
                det = _detect_image(data, ctype)
                if det:
                    return data, det[0], det[1]
            finally:
                sess.close()
        except Exception:
            continue
    return None


def _bytes_from_source(val: str) -> Optional[Tuple[bytes, str, str]]:
    if val.startswith('data:image/') and ',' in val:
        try:
            payload = val.split(',', 1)[1]
            data = base64.b64decode(payload)
            det = _detect_image(data)
            return (data, det[0], det[1]) if det else None
        except Exception:
            return None
    # 本地磁盘文件路径（例如 Moect JSON 导入写入的 avatars/*.jpg）
    if not val.startswith(('http://', 'https://', '/')) and (':' in val[:4] or val.startswith('\\\\') or '/' in val):
        try:
            p = Path(val)
            if p.is_file():
                data = p.read_bytes()
                det = _detect_image(data)
                if det:
                    return data, det[0], det[1]
        except (OSError, ValueError):
            return None
    return None


def _resolve_sources(conn: sqlite3.Connection, user_row: tuple) -> List[tuple]:
    """返回有序候选源列表：('bytes', data) 或 ('url', url)。"""
    user_id, platform, identifier, nickname, real_name, avatar_url = user_row
    val = (avatar_url or '').strip()
    sources: List[tuple] = []

    if val.startswith('data:image/'):
        sources.append(('raw', val))
    elif val and not val.startswith(('http://', 'https://')):
        sources.append(('raw', val))

    if platform == 'wechat':
        sources.append(('wechat_blob', identifier))
        if val.startswith(('http://', 'https://')):
            sources.append(('url', val))
        for u in wechat_contact_head_urls(identifier):
            sources.append(('url', u))
    else:
        # QQ：优先库内已有 http 头像（QCE 拉到的 qlogo URL），无则用 QQ 官方头像开放接口
        is_group = _is_qq_group(conn, user_id) if identifier else False
        uin = str(identifier or '').strip()
        if uin.isdigit() and not is_group:
            official = qq_official_avatar_url(uin, False)
        elif uin.isdigit() and is_group:
            official = qq_official_avatar_url(uin, True)
        else:
            recovered = resolve_qq_numeric_uin(conn, user_id, uin)
            official = qq_official_avatar_url(recovered, False) if recovered else None
        if val.startswith(('http://', 'https://')):
            sources.append(('url', val))
        if official and official != val:
            sources.append(('url', official))
    return sources


def _placeholder_svg(name: str, platform: str = '') -> bytes:
    ch = (name or '?').strip()[:1] or '?'
    # 转义 XML 特殊字符
    ch_esc = ch.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')
    palette = ['#6366f1', '#0ea5e9', '#10b981', '#f59e0b', '#ec4899', '#8b5cf6']
    digest = hashlib.md5((name or '?').encode('utf-8')).digest()
    color = palette[digest[0] % len(palette)]
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128" viewBox="0 0 128 128">'
        f'<circle cx="64" cy="64" r="64" fill="{color}"/>'
        f'<text x="64" y="66" dominant-baseline="central" text-anchor="middle" '
        f'font-family="PingFang SC, Microsoft YaHei, sans-serif" font-size="54" font-weight="700" fill="#ffffff">{ch_esc}</text>'
        f'</svg>'
    )
    return svg.encode('utf-8')


def get_user_avatar(user_id: int) -> Tuple[bytes, str, bool]:
    """返回 (bytes, mimetype, is_real_avatar)。永不返回 None（最差返回 SVG 占位图）。"""
    db_path = _db_path()
    conn = sqlite3.connect(f'file:{Path(db_path).as_posix()}?mode=ro', uri=True, timeout=5)
    try:
        row = conn.execute(
            'SELECT id, platform, identifier, nickname, real_name, avatar_url FROM users WHERE id = ?',
            (user_id,),
        ).fetchone()
        if not row:
            return _placeholder_svg('?', ''), 'image/svg+xml', False
        cached = _cached_file(user_id)
        if cached:
            try:
                age = time.time() - cached.stat().st_mtime
                if age < CACHE_TTL_SECONDS:
                    data = cached.read_bytes()
                    det = _detect_image(data)
                    if det:
                        return data, det[0], True
            except OSError:
                cached = None

        lock = _lock_for(user_id)
        with lock:
            # double check 缓存
            cached = _cached_file(user_id)
            if cached:
                try:
                    if time.time() - cached.stat().st_mtime < CACHE_TTL_SECONDS:
                        data = cached.read_bytes()
                        det = _detect_image(data)
                        if det:
                            return data, det[0], True
                except OSError:
                    pass

            last_fail = _fail_cache.get(user_id, 0)
            if time.time() - last_fail < FAIL_TTL_SECONDS:
                if cached:
                    data = cached.read_bytes()
                    det = _detect_image(data)
                    if det:
                        return data, det[0], True
                return _placeholder_svg(row[4] or row[3] or row[2], row[1]), 'image/svg+xml', False

            for kind, payload in _resolve_sources(conn, row):
                result: Optional[Tuple[bytes, str, str]] = None
                if kind == 'raw':
                    result = _bytes_from_source(payload)
                elif kind == 'wechat_blob':
                    blob = wechat_local_head_blob(payload)
                    if blob:
                        det = _detect_image(blob)
                        if det:
                            result = (blob, det[0], det[1])
                elif kind == 'url':
                    result = _download_image(payload)
                if result:
                    data, _mime, ext = result
                    try:
                        save_user_avatar_bytes(user_id, data, ext)
                    except OSError:
                        pass
                    return data, _mime, True

            _fail_cache[user_id] = time.time()
            if cached:  # 网络全失败但有旧缓存，兜底用旧缓存
                try:
                    data = cached.read_bytes()
                    det = _detect_image(data)
                    if det:
                        return data, det[0], True
                except OSError:
                    pass
            return _placeholder_svg(row[4] or row[3] or row[2], row[1]), 'image/svg+xml', False
    finally:
        conn.close()


def backfill_user_avatar_urls(db_path: Optional[str] = None) -> Dict[str, int]:
    """一次性清洗库内 avatar_url：
    - QQ：提取 base64 到缓存文件，avatar_url 统一回填官方头像 URL（私聊 q1.qlogo / 群 p.qlogo）。
    - 微信：avatar_url 为空或本地失效路径时，保留本地 blob 动态解析（avatar_url 尽量补 contact.db URL）。
    """
    path = db_path or _db_path()
    conn = sqlite3.connect(path, timeout=30)
    stats = {'qq_official_set': 0, 'qq_base64_cached': 0, 'wechat_url_set': 0}
    try:
        rows = conn.execute("SELECT id, platform, identifier, avatar_url FROM users").fetchall()
        for user_id, platform, identifier, avatar_url in rows:
            val = (avatar_url or '').strip()
            if platform == 'qq':
                if val.startswith('data:image/'):
                    parsed = _bytes_from_source(val)
                    if parsed:
                        data, _m, ext = parsed
                        save_user_avatar_bytes(user_id, data, ext)
                        stats['qq_base64_cached'] += 1
                is_group = _is_qq_group(conn, user_id) if identifier else False
                ident = str(identifier or '').strip()
                official = None
                if ident.isdigit():
                    official = qq_official_avatar_url(ident, is_group)
                else:
                    recovered = resolve_qq_numeric_uin(conn, user_id, ident)
                    if recovered:
                        official = qq_official_avatar_url(recovered, False)
                if official and val != official:
                    # 若本次刚提取了 base64 头像并写入缓存文件，也更新 avatar_url 为干净的官方 URL（报告内不再内嵌 base64）
                    conn.execute('UPDATE users SET avatar_url = ? WHERE id = ?', (official, user_id))
                    stats['qq_official_set'] += 1
            elif platform == 'wechat':
                # 本地路径若已不存在，清理掉无效路径，让接口走本地 Blob/在线 URL
                if val and not val.startswith(('data:', 'http://', 'https://')):
                    if not Path(val).is_file():
                        conn.execute('UPDATE users SET avatar_url = NULL WHERE id = ?', (user_id,))
                        val = ''
                if not val:
                    urls = wechat_contact_head_urls(identifier)
                    if urls:
                        conn.execute('UPDATE users SET avatar_url = ? WHERE id = ?', (urls[0], user_id))
                        stats['wechat_url_set'] += 1
        conn.commit()
    finally:
        conn.close()
    return stats


def prewarm_avatar_cache(workers: int = 8) -> Dict[str, int]:
    """并发预热所有用户头像到本地缓存（供后台或脚本调用）。"""
    from concurrent.futures import ThreadPoolExecutor
    path = _db_path()
    conn = sqlite3.connect(f'file:{Path(path).as_posix()}?mode=ro', uri=True, timeout=10)
    try:
        ids = [r[0] for r in conn.execute('SELECT id FROM users').fetchall()]
    finally:
        conn.close()
    ok = fail = 0
    lock = threading.Lock()

    def _one(uid: int):
        nonlocal ok, fail
        _c, m, real = get_user_avatar(uid)
        with lock:
            if real:
                ok += 1
            else:
                fail += 1

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        list(pool.map(_one, ids))
    return {'real_cached': ok, 'placeholder': fail, 'total': len(ids)}


# ---------------- 报告头像归一化（兼容新报告与历史旧报告） ----------------

_dir_cache = QueryCache(capacity=1)
_DIR_TTL = 600.0


def _avatar_users_signature(path: str) -> Optional[str]:
    """用户表轻量签名：用户增删改（改名/新联系人）时让头像目录失效，无需按时间反复重建。"""
    try:
        conn = sqlite3.connect(f'file:{Path(path).as_posix()}?mode=ro', uri=True, timeout=3)
        try:
            rows = conn.execute('SELECT id, real_name, nickname FROM users ORDER BY id').fetchall()
        finally:
            conn.close()
        return hashlib.sha1(repr(rows).encode('utf-8')).hexdigest()
    except Exception:
        return None


def _load_avatar_directory() -> Dict[str, Any]:
    """构建 user_id / 昵称 / 群聊名 -> 用户头像目录索引（按用户表签名缓存，最长 10 分钟）。"""
    path = _db_path()
    # 按 users 签名缓存：报告等表的写入不会失效；用户表变化或超过 TTL 才重建。
    sig = _avatar_users_signature(path)
    key = f'avatars:{sig}' if sig else 'avatars'
    return _dir_cache.get(key, _DIR_TTL, lambda: _build_avatar_directory(path))


def _build_avatar_directory(path):
    conn = sqlite3.connect(f'file:{Path(path).as_posix()}?mode=ro', uri=True, timeout=10)
    try:
        conn.execute('PRAGMA mmap_size=2147483648')
        configure_cache(conn, 262144)
    except sqlite3.Error:
        pass
    by_id: Dict[int, Dict[str, Any]] = {}
    by_name: Dict[str, int] = {}
    by_group_name: Dict[str, int] = {}
    try:
        # 统计每个用户消息量，重名时优先匹配消息更多/更常用的账号
        counts = dict(conn.execute('SELECT user_id, COUNT(*) FROM chat_messages GROUP BY user_id').fetchall())
        for uid, platform, identifier, nickname, real_name in conn.execute(
            'SELECT id, platform, identifier, nickname, real_name FROM users'
        ).fetchall():
            by_id[uid] = {
                'platform': platform,
                'identifier': str(identifier or ''),
                'avatar': canonical_avatar_url(uid),
            }
            for name in (real_name, nickname):
                key = (name or '').strip()
                if not key:
                    continue
                prev = by_name.get(key)
                if prev is None or counts.get(uid, 0) > counts.get(prev, 0):
                    by_name[key] = uid
        # 群聊名（chat_messages.chat_name）映射到群会话 user_id。
        # 原实现一次性 GROUP BY 全表要扫描 16 万群消息（约 0.6s）；
        # 改为先取群会话 user_id（走 chat_type,user_id 覆盖索引），再逐个用户走索引取 chat_name。
        group_user_ids = [r[0] for r in conn.execute(
            "SELECT DISTINCT user_id FROM chat_messages WHERE chat_type = 'group'"
        ).fetchall()]
        for uid in group_user_ids:
            for (chat_name,) in conn.execute(
                "SELECT DISTINCT chat_name FROM chat_messages "
                "WHERE chat_type = 'group' AND user_id = ? "
                "AND chat_name IS NOT NULL AND chat_name != ''",
                (uid,),
            ).fetchall():
                key = str(chat_name).strip()
                if key and (key not in by_group_name or counts.get(uid, 0) > counts.get(by_group_name[key], 0)):
                    by_group_name[key] = uid
    finally:
        conn.close()

    data = {'by_id': by_id, 'by_name': by_name, 'by_group_name': by_group_name}
    return data


def _is_valid_user_id(uid: Any, by_id: Dict[int, Dict[str, Any]]) -> Optional[int]:
    try:
        uid_int = int(uid)
    except (TypeError, ValueError):
        return None
    return uid_int if uid_int in by_id else None


def normalize_report_avatars(report: Any) -> Any:
    """原地清洗并补全报告 JSON 中的头像字段。

    - 移除所有内嵌的 data:image/... 巨型 base64（避免报告 JSON / URL payload 膨胀）；
    - 所有可定位到 users.id 的条目统一指向 `/api/users/<id>/avatar`；
    - 对旧报告缺少 user_id 的条目，按 friend_name / group_name 映射到真实用户；
    - 顶层写入 `friend_avatars`（名字 -> {user_id, avatar}），供深度洞察列表和旧报告前端查表。
    """
    if not isinstance(report, dict):
        return report
    data = report.get('report_data') if isinstance(report.get('report_data'), dict) else report
    if not isinstance(data, dict):
        return report

    try:
        directory = _load_avatar_directory()
    except Exception:
        return report
    by_id = directory['by_id']
    by_name = directory['by_name']
    by_group_name = directory['by_group_name']

    def resolve_friend(item: Dict[str, Any], name_key: str = 'friend_name') -> Optional[int]:
        uid = _is_valid_user_id(item.get('user_id'), by_id)
        if uid is not None:
            return uid
        name = str(item.get(name_key) or '').strip()
        return by_name.get(name)

    def clean_inline_avatar(item: Dict[str, Any], key: str = 'avatar') -> None:
        val = item.get(key)
        if isinstance(val, str) and (val.startswith('data:') or len(val) > 2048):
            item[key] = ''

    def patch_friend_list(rows: Any, name_key: str = 'friend_name') -> None:
        if not isinstance(rows, list):
            return
        for item in rows:
            if not isinstance(item, dict):
                continue
            clean_inline_avatar(item)
            uid = resolve_friend(item, name_key)
            if uid is not None:
                item['user_id'] = uid
                item['avatar'] = canonical_avatar_url(uid)

    # 双人报告参与者
    participants = data.get('participants')
    if isinstance(participants, dict):
        for p in participants.values():
            if isinstance(p, dict):
                uid = _is_valid_user_id(p.get('id') or p.get('user_id'), by_id)
                if uid is not None:
                    p['id'] = uid
                    p['avatar_url'] = canonical_avatar_url(uid)
                else:
                    clean_inline_avatar(p, 'avatar_url')

    social = data.get('social_analysis')
    if isinstance(social, dict):
        for key in ('rankings', 'by_sent', 'by_received', 'by_words', 'high_send_ratio', 'high_receive_ratio', 'low_send_ratio'):
            patch_friend_list(social.get(key))
        g_list = social.get('group_rankings')
        if isinstance(g_list, list):
            for item in g_list:
                if not isinstance(item, dict):
                    continue
                clean_inline_avatar(item)
                uid = _is_valid_user_id(item.get('user_id'), by_id)
                if uid is None:
                    gname = str(item.get('group_name') or '').strip()
                    uid = by_group_name.get(gname) or by_name.get(gname)
                if uid is not None:
                    item['user_id'] = uid
                    item['avatar'] = canonical_avatar_url(uid)

    # 深度洞察列表也直接补齐 user_id 与 avatar
    deep = data.get('deep_statistics')
    if isinstance(deep, dict):
        best = deep.get('best_friends') or {}
        if isinstance(best, dict):
            for k in ('daily', 'monthly', 'hourly'):
                patch_friend_list(best.get(k))
        reply = deep.get('reply_time') or {}
        if isinstance(reply, dict):
            for side in ('my_reply', 'friend_reply'):
                sub = reply.get(side)
                if isinstance(sub, dict):
                    patch_friend_list(sub.get('ranking'))
        conv = deep.get('conversation') or {}
        if isinstance(conv, dict):
            patch_friend_list(conv.get('burst_rankings'))

    # 汇总名字 -> 头像映射（兼容旧报告前端按名字查表）
    friend_avatars: Dict[str, Dict[str, Any]] = {}
    if isinstance(social, dict):
        for row in social.get('rankings') or []:
            if isinstance(row, dict) and row.get('friend_name') and row.get('user_id'):
                friend_avatars[row['friend_name']] = {'user_id': row['user_id'], 'avatar': canonical_avatar_url(row['user_id'])}
    for name in set(by_name.keys()):
        if name and name not in friend_avatars:
            uid = by_name[name]
            friend_avatars[name] = {'user_id': uid, 'avatar': canonical_avatar_url(uid)}
    data['friend_avatars'] = friend_avatars
    return report


# ---------------- 群聊成员头像（短 token URL + 磁盘缓存 + 本地导出/快照解析） ----------------

_GM_INDEX_FILE = CACHE_DIR / 'gm_index.json'
_gm_lock = threading.Lock()
_gm_index_cache: Dict[str, Any] = {'ts': 0.0, 'data': None}
_gm_pending: Dict[str, Dict[str, Any]] = {}
_local_avatars_cache: Dict[str, Any] = {'ts': 0.0, 'by_name': {}}
# 群成员头像：在线下载失败负缓存（token -> 失败时间戳）与按 token 的在途去重锁
_gm_fail_cache: Dict[str, float] = {}
_gm_inflight_guard = threading.Lock()
_gm_inflight = WeakValueDictionary()


def _gm_token_lock(token: str) -> threading.Lock:
    with _gm_inflight_guard:
        lock = _gm_inflight.get(token)
        if lock is None:
            lock = _gm_inflight[token] = threading.Lock()
        return lock


def _download_image_bounded(url: str, timeout: float = 3.0, hard_timeout: float = 3.2) -> Optional[Tuple[bytes, str, str]]:
    """带硬超时的联网下载：把 requests 放进 daemon 线程，避免 DNS 卡死拖住整个报告/页面。

    超时后直接返回 None（后台线程会自行结束），配合负缓存避免对同一失败 URL 反复重试。
    """
    box: Dict[str, Any] = {}

    def _run() -> None:
        try:
            box['res'] = _download_image(url, timeout=timeout)
        except Exception:
            box['res'] = None

    th = threading.Thread(target=_run, daemon=True, name='gm-avatar-dl')
    th.start()
    th.join(hard_timeout)
    if th.is_alive():
        return None
    return box.get('res')


def group_member_avatar_token(platform: str, member_id: str, av_rel: str = '') -> str:
    raw = f'{platform or ""}|{member_id or ""}|{av_rel or ""}'
    return hashlib.md5(raw.encode('utf-8')).hexdigest()[:24]


def group_member_avatar_url(platform: str, member_id: str, name: str = '', av_rel: str = '') -> str:
    token = group_member_avatar_token(platform, member_id, av_rel)
    with _gm_lock:
        _gm_pending[token] = {'p': platform or '', 'id': str(member_id or ''), 'n': str(name or '')[:60], 'av': av_rel or ''}
    if len(_gm_pending) >= 150:
        flush_pending_group_member_avatars()
    return f'/api/group-member-avatar/{token}'


def _load_gm_index_from_disk() -> Dict[str, Any]:
    try:
        if _GM_INDEX_FILE.is_file():
            data = json.loads(_GM_INDEX_FILE.read_text(encoding='utf-8'))
            return data if isinstance(data, dict) else {}
    except Exception:
        pass
    return {}


def register_group_member_avatars(entries: Dict[str, Dict[str, Any]]) -> None:
    """批量注册 token -> 成员头像解析信息，避免把长参数塞进 URL。增量合并写盘。"""
    if not entries:
        return
    with _gm_lock:
        try:
            disk = _load_gm_index_from_disk()
            changed = False
            for k, v in entries.items():
                if k and isinstance(v, dict) and disk.get(k) != v:
                    disk[k] = v
                    changed = True
            # 防止索引无限膨胀（保留最近 12000 个）
            if len(disk) > 12000:
                keys = list(disk.keys())
                for old_k in keys[:-12000]:
                    disk.pop(old_k, None)
            if changed or not _GM_INDEX_FILE.is_file():
                tmp = _GM_INDEX_FILE.with_suffix('.tmp')
                tmp.write_text(json.dumps(disk, ensure_ascii=False), encoding='utf-8')
                os.replace(tmp, _GM_INDEX_FILE)
            _gm_index_cache['ts'] = time.time()
            _gm_index_cache['data'] = disk
        except Exception:
            _gm_index_cache['ts'] = time.time()
            _gm_index_cache['data'] = dict(_gm_index_cache.get('data') or {})


def flush_pending_group_member_avatars() -> None:
    with _gm_lock:
        pending = dict(_gm_pending)
        _gm_pending.clear()
    if pending:
        register_group_member_avatars(pending)


def _get_gm_entry(token: str) -> Optional[Dict[str, Any]]:
    with _gm_lock:
        if token in _gm_pending:
            return _gm_pending[token]
        if _gm_index_cache['data'] is not None and time.time() - _gm_index_cache['ts'] < 60:
            entry = (_gm_index_cache['data'] or {}).get(token)
            if entry:
                return entry
        disk = _load_gm_index_from_disk()
        _gm_index_cache['ts'] = time.time()
        _gm_index_cache['data'] = disk
        return disk.get(token)


def _local_export_avatar(rel_or_name: str) -> Optional[Path]:
    """在配置的本机导出目录中定位头像 JPG（带 10 分钟索引缓存）。"""
    if not rel_or_name:
        return None
    now = time.time()
    if now - _local_avatars_cache['ts'] > 600:
        by_name: Dict[str, str] = {}
        roots = []
        for key in ('wechat_data', 'moect_export'):
            val = (config.get(f'paths.{key}') or '').strip()
            if val:
                p = Path(val)
                if p.is_dir() and p not in roots:
                    roots.append(p)
        for root in roots:
            # 只遍历 *_assets/avatars 目录，避免扫描聊天图片/视频等大目录
            try:
                for dirpath, dirnames, filenames in os.walk(root):
                    base_dir = os.path.basename(dirpath)
                    if base_dir.endswith('_assets'):
                        dirnames[:] = [d for d in dirnames if d == 'avatars']
                    elif base_dir == 'avatars' or '_assets' in dirpath:
                        pass
                    else:
                        # 普通层级（如 批量导出_xxx / 0004 群名）继续深入
                        pass
                    for fn in filenames:
                        if fn.lower().endswith('.jpg') and os.path.basename(os.path.dirname(os.path.join(dirpath, fn))) == 'avatars':
                            by_name.setdefault(fn.lower(), os.path.join(dirpath, fn))
                    if base_dir == 'avatars':
                        dirnames[:] = []
            except OSError:
                pass
        _local_avatars_cache['by_name'] = by_name
        _local_avatars_cache['ts'] = now
    base = Path(rel_or_name.replace('\\', '/')).name.lower()
    hit = _local_avatars_cache['by_name'].get(base)
    if hit and Path(hit).is_file():
        return Path(hit)
    return None


def _gm_cached_file(token: str) -> Optional[Path]:
    for ext in ('.jpg', '.png', '.gif', '.webp', '.bmp', '.img'):
        p = CACHE_DIR / f'gm_{token}{ext}'
        try:
            if p.is_file() and p.stat().st_size >= 64:
                return p
        except OSError:
            continue
    return None


def _read_and_cache_gm(token: str, data: bytes, mime: str, ext: str) -> Tuple[bytes, str, bool]:
    target = CACHE_DIR / f'gm_{token}{ext}'
    try:
        tmp = CACHE_DIR / f'.gm_{token}_{os.getpid()}_{threading.get_ident()}.tmp'
        tmp.write_bytes(data)
        os.replace(tmp, target)
        for old_ext in ('.jpg', '.png', '.gif', '.webp', '.bmp', '.img'):
            p = CACHE_DIR / f'gm_{token}{old_ext}'
            if p != target and p.exists():
                try:
                    p.unlink()
                except OSError:
                    pass
    except OSError:
        pass
    return data, mime, True


def get_group_member_avatar(token: str) -> Tuple[bytes, str, bool]:
    """按短 token 返回群成员头像 (bytes, mimetype, is_real)，带磁盘缓存与离线优先策略。"""
    if not token or not re.fullmatch(r'[0-9a-f]{16,32}', token):
        return _placeholder_svg('?'), 'image/svg+xml', False
    cached = _gm_cached_file(token)
    if cached:
        try:
            if time.time() - cached.stat().st_mtime < CACHE_TTL_SECONDS:
                data = cached.read_bytes()
                det = _detect_image(data)
                if det:
                    return data, det[0], True
        except OSError:
            pass

    entry = _get_gm_entry(token) or {}
    platform = str(entry.get('p') or '').lower()
    member_id = str(entry.get('id') or '').strip()
    name = str(entry.get('n') or '').strip() or member_id
    av_rel = str(entry.get('av') or '').strip()
    if time.time() - _gm_fail_cache.get(token, 0.0) < FAIL_TTL_SECONDS:
        return _placeholder_svg(name, platform), 'image/svg+xml', False

    # 同一 token 并发请求（预热线程 + 浏览器按需加载）只真正下载一次
    lock = _gm_token_lock(token)
    with lock:
        cached = _gm_cached_file(token)
        if cached:
            try:
                data = cached.read_bytes()
                det = _detect_image(data)
                if det:
                    return data, det[0], True
            except OSError:
                pass
        if time.time() - _gm_fail_cache.get(token, 0.0) < FAIL_TTL_SECONDS:
            return _placeholder_svg(name, platform), 'image/svg+xml', False

        sources: List[tuple] = []
        # 1. 本地导出图片（头像哈希文件名，命中即秒回）
        if av_rel:
            sources.append(('local_av', av_rel))
        # 2. 微信本地 head_image.db Blob
        if platform == 'wechat' and member_id and not member_id.startswith('name:'):
            sources.append(('wechat_blob', member_id))
            for u in wechat_contact_head_urls(member_id):
                sources.append(('url', u))
        # 3. QQ：优先 QCE 导出自带的本地成员头像，其次官方头像接口
        if platform == 'qq' and member_id.isdigit():
            qq_local = CACHE_DIR.parent / 'qq_member_avatars' / f'{member_id}.jpg'
            if qq_local.is_file():
                sources.append(('qq_local_file', str(qq_local)))
            sources.append(('url', qq_official_avatar_url(member_id, False)))

        had_network = False
        for kind, payload in sources:
            result = None
            if kind in ('local_av', 'qq_local_file'):
                p = Path(payload) if kind == 'qq_local_file' else _local_export_avatar(payload)
                if p:
                    try:
                        data = p.read_bytes()
                        det = _detect_image(data)
                        if det:
                            result = (data, det[0], det[1])
                    except OSError:
                        result = None
            elif kind == 'wechat_blob':
                blob = wechat_local_head_blob(payload)
                if blob:
                    det = _detect_image(blob)
                    if det:
                        result = (blob, det[0], det[1])
            elif kind == 'url' and payload:
                had_network = True
                result = _download_image_bounded(payload, timeout=3.0, hard_timeout=3.2)
            if result:
                data, mime, ext = result
                _gm_fail_cache.pop(token, None)
                return _read_and_cache_gm(token, data, mime, ext)

        if had_network:
            # 记住失败，短时间内直接返回占位图，避免浏览器按需请求逐个卡住
            if len(_gm_fail_cache) > 5000:
                _gm_fail_cache.clear()
            _gm_fail_cache[token] = time.time()
        return _placeholder_svg(name, platform), 'image/svg+xml', False


def prewarm_group_member_avatars(tokens: List[str], workers: int = 12, max_seconds: float = 18.0) -> Dict[str, int]:
    """并发生成群成员头像磁盘缓存（有总时间预算，超时后剩余项交给按需请求）。"""
    from concurrent.futures import ThreadPoolExecutor
    unique = [t for t in dict.fromkeys(tokens or []) if t]
    todo = [t for t in unique if not _gm_cached_file(t)]
    if not todo:
        return {'cached': len(unique), 'total': len(unique)}
    deadline = time.time() + max_seconds

    def _one(t: str) -> bool:
        if time.time() > deadline:
            return False
        try:
            _d, _m, real = get_group_member_avatar(t)
            return bool(real)
        except Exception:
            return False

    ok = 0
    pool = ThreadPoolExecutor(max_workers=max(1, workers))
    futures = [pool.submit(_one, t) for t in todo]
    try:
        for f in futures:
            remain = deadline - time.time()
            if remain <= 0:
                break
            try:
                if f.result(timeout=remain):
                    ok += 1
            except Exception:
                continue
    finally:
        # 不等待仍在超时下载中的线程，避免超出时间预算（原先 with 退出 wait=True 会多等数秒）
        pool.shutdown(wait=False, cancel_futures=True)
    return {'cached': ok, 'total': len(unique)}
