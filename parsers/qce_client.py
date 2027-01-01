"""QCE (QQ Chat Exporter v6.x) 本地 HTTP API 客户端与启动辅助。

- 默认端口 40653，鉴权使用 %USERPROFILE%\\.qq-chat-exporter\\security.json 中的 accessToken。
- 支持 Framework 模式（与桌面 QQ 共存，通过 napimain.exe 注入启动）。
"""
import glob
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

import requests

from core.config import config

DEFAULT_PORT = 40653
DEFAULT_BRIDGE_PORT = 40654
DEFAULT_QCE_DIR = ""
QCE_LAUNCHER_NAMES = ('napimain.exe', 'launcher-user.bat', 'napiLoader.bat')
_QCE_AUTO_CACHE: Dict[str, Any] = {'ts': 0.0, 'dirs': []}


class QCEError(RuntimeError):
    pass


def is_qce_install_dir(path: Any) -> bool:
    """目录是否包含 QCE 可识别文件（napimain.exe / launcher-user.bat / napiLoader.bat）。"""
    try:
        root = Path(str(path))
        return root.is_dir() and any((root / name).is_file() for name in QCE_LAUNCHER_NAMES)
    except OSError:
        return False


def _qce_registry_dirs() -> List[Path]:
    """从 Windows 卸载信息查找 QQ Chat Exporter 安装目录（支持安装版）。"""
    if os.name != 'nt':
        return []
    try:
        import winreg
    except ImportError:
        return []
    found: List[Path] = []
    keys = (
        (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall'),
        (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall'),
        (winreg.HKEY_CURRENT_USER, r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall'),
    )
    for hive, base in keys:
        try:
            with winreg.OpenKey(hive, base) as root:
                count = winreg.QueryInfoKey(root)[0]
                for idx in range(count):
                    try:
                        sub_name = winreg.EnumKey(root, idx)
                        with winreg.OpenKey(root, sub_name) as sub:
                            def _q(name: str) -> str:
                                try:
                                    return str(winreg.QueryValueEx(sub, name)[0])
                                except OSError:
                                    return ''
                            label = f"{_q('DisplayName')} {_q('Publisher')}".lower()
                            if not re.search(r'chat\s*exporter|qqchat|qq-chat|napcat|\bqce\b', label):
                                continue
                            if 'moect' in label:
                                continue
                            for field in ('InstallLocation', 'DisplayIcon', 'UninstallString'):
                                raw = _q(field).strip()
                                if not raw:
                                    continue
                                if field == 'DisplayIcon':
                                    raw = raw.split(',')[0].strip()
                                raw = raw.strip('"')
                                path = Path(raw)
                                if path.suffix.lower() == '.exe' or path.is_file():
                                    path = path.parent
                                if path.is_dir():
                                    found.append(path)
                    except OSError:
                        continue
        except OSError:
            continue
    return found


def _scan_qce_auto_dirs(force: bool = False) -> List[Path]:
    """常见位置自动扫描 QCE 安装目录（结果缓存 60 秒）。"""
    now = time.time()
    if not force and now - float(_QCE_AUTO_CACHE.get('ts') or 0) < 60:
        return list(_QCE_AUTO_CACHE.get('dirs') or [])

    dirs: List[Path] = []

    def add(value: Any, require_marker: bool = True) -> None:
        try:
            path = Path(str(value).strip().strip('"'))
            if path.suffix.lower() == '.exe' or path.is_file():
                path = path.parent
            if not path.is_dir():
                return
            if require_marker and not is_qce_install_dir(path):
                return
            key = str(path.resolve()).lower()
            if all(str(d.resolve()).lower() != key for d in dirs):
                dirs.append(path)
        except OSError:
            pass

    for var in ('QCE_HOME', 'QCE_DIR'):
        if os.environ.get(var):
            add(os.environ[var])
    for folder in _qce_registry_dirs():
        add(folder, require_marker=False)

    home = Path.home()
    roots: List[Path] = []
    for value in (
        os.environ.get('ProgramFiles'), os.environ.get('ProgramFiles(x86)'),
        os.environ.get('LOCALAPPDATA'),
    ):
        if value:
            roots.append(Path(value))
            roots.append(Path(value) / 'Programs')
    roots.extend([home, home / 'Documents', home / 'Desktop', home / 'Downloads'])

    keywords = ('qce', 'chat-exporter', 'chatexporter', 'qq-chat', 'napcat')
    for base in roots:
        try:
            if not base.is_dir():
                continue
            children = list(base.iterdir())
        except OSError:
            continue
        for child in children[:400]:
            try:
                if not child.is_dir():
                    continue
            except OSError:
                continue
            name = child.name.lower()
            if any(k in name for k in keywords):
                add(child)
                if not any(str(d).lower().startswith(str(child).lower()) for d in dirs):
                    try:
                        for sub in list(child.iterdir())[:80]:
                            if sub.is_dir():
                                add(sub)
                    except OSError:
                        pass
            elif is_qce_install_dir(child):
                add(child)

    # 应用目录的上层目录（用户常把 QCE 解压到项目旁边）
    ancestor_roots = []
    try:
        candidates_here = [Path.cwd().resolve(), Path(__file__).resolve().parent.parent]
    except OSError:
        candidates_here = []
    for start in candidates_here:
        cur = start
        for _ in range(3):
            parent = cur.parent
            if parent == cur:
                break
            if parent not in ancestor_roots:
                ancestor_roots.append(parent)
            cur = parent
    for base in ancestor_roots:
        try:
            if not base.is_dir():
                continue
            children = list(base.iterdir())
        except OSError:
            continue
        for child in children[:300]:
            try:
                if not child.is_dir():
                    continue
            except OSError:
                continue
            if any(k in child.name.lower() for k in keywords) or is_qce_install_dir(child):
                add(child)
                try:
                    for sub in list(child.iterdir())[:80]:
                        if sub.is_dir():
                            add(sub)
                except OSError:
                    pass

    for drive in 'CDEFGH':
        root = Path(f'{drive}:/')
        try:
            if not root.is_dir():
                continue
            for child in list(root.iterdir())[:80]:
                if is_qce_install_dir(child):
                    add(child)
                elif child.is_dir() and any(k in child.name.lower() for k in keywords):
                    try:
                        for sub in list(child.iterdir())[:80]:
                            if sub.is_dir():
                                add(sub)
                    except OSError:
                        pass
        except OSError:
            continue

    _QCE_AUTO_CACHE['ts'] = now
    _QCE_AUTO_CACHE['dirs'] = dirs
    return list(dirs)


def resolve_qce_dir_info(configured: Optional[str] = None) -> Dict[str, Any]:
    """定位 QCE 安装目录并返回来源（configured / config / env / registry / detected / missing）。"""
    cfg_dir = (config.get('paths.qce_dir', '') or '').strip()
    explicit: List[tuple] = []
    if configured:
        explicit.append((configured, 'configured'))
    if cfg_dir:
        explicit.append((cfg_dir, 'config'))
    for var in ('QCE_HOME', 'QCE_DIR'):
        value = (os.environ.get(var) or '').strip()
        if value:
            explicit.append((value, 'env'))
    for folder in _qce_registry_dirs():
        explicit.append((str(folder), 'registry'))

    for value, source in explicit:
        try:
            path = Path(value)
        except (TypeError, ValueError):
            continue
        if path.is_dir():
            if source in ('env', 'registry') and not is_qce_install_dir(path):
                continue
            return {'dir': str(path), 'source': source}

    # 在配置目录的上级目录搜索 QCE-* 安装目录
    for base_dir in (configured, cfg_dir):
        if not base_dir:
            continue
        try:
            parent = Path(base_dir).resolve().parent
        except OSError:
            continue
        if parent.is_dir():
            try:
                for folder in sorted(parent.glob('QCE*'), reverse=True):
                    if is_qce_install_dir(folder):
                        return {'dir': str(folder), 'source': 'detected'}
            except OSError:
                pass

    for folder in _scan_qce_auto_dirs():
        return {'dir': str(folder), 'source': 'detected'}

    return {'dir': str(configured or cfg_dir or DEFAULT_QCE_DIR), 'source': 'missing'}


def resolve_qce_dir(configured: Optional[str] = None) -> str:
    return resolve_qce_dir_info(configured)['dir']


def qce_detection(configured: Optional[str] = None) -> Dict[str, Any]:
    """返回 QCE 定位结果与诊断信息（不发起网络请求）。"""
    info = resolve_qce_dir_info(configured)
    auto_dirs = _scan_qce_auto_dirs()
    return {
        'configured': (configured if configured is not None else config.get('paths.qce_dir', '')) or '',
        'dir': info['dir'],
        'source': info['source'],
        'auto_dir': str(auto_dirs[0]) if auto_dirs else '',
        'candidates': [str(d) for d in auto_dirs][:8],
        'launcher_exists': is_qce_install_dir(info['dir']),
        'security_file': str(security_file_path()),
        'token_found': bool(read_access_token()),
        'port': qce_port(),
        'bridge_port': DEFAULT_BRIDGE_PORT,
    }


def security_file_path() -> Path:
    override = (os.environ.get('QCE_CONFIG_DIR') or '').strip()
    base = Path(override) if override else Path(os.path.expanduser('~')) / '.qq-chat-exporter'
    return base / 'security.json'


def read_access_token(configured_token: Optional[str] = None) -> str:
    token = (configured_token or config.get('paths.qce_token', '') or '').strip()
    if token:
        return token
    path = security_file_path()
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            return str(data.get('accessToken') or '').strip()
        except Exception:
            pass
    return ''


def qce_port() -> int:
    try:
        return int(os.environ.get('QCE_SERVER_PORT') or config.get('paths.qce_port', 0) or DEFAULT_PORT)
    except (ValueError, TypeError):
        return DEFAULT_PORT


def find_qq_exe(qce_dir: Optional[str] = None) -> str:
    qce_dir = resolve_qce_dir(qce_dir)
    qq_cfg = Path(qce_dir) / 'config' / 'qq_path.txt'
    candidates: List[str] = []
    if qq_cfg.is_file():
        try:
            saved = qq_cfg.read_text(encoding='utf-8', errors='ignore').splitlines()[0].strip().strip('"')
            candidates.append(saved)
        except Exception:
            pass

    if os.name == 'nt':
        import winreg
        for hive, subkey in (
            (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\QQ'),
            (winreg.HKEY_CURRENT_USER, r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\QQ'),
            (winreg.HKEY_CLASSES_ROOT, r'QQ\shell\open\command'),
        ):
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    val, _ = winreg.QueryValueEx(key, None if 'command' in subkey else 'UninstallString')
                    m = re.search(r'([A-Za-z]:\\[^"]+QQ\.exe)', str(val))
                    if m:
                        candidates.append(m.group(1))
                    else:
                        candidates.append(str(Path(str(val)).parent / 'QQ.exe'))
            except OSError:
                continue

    local_app = os.environ.get('LOCALAPPDATA', '')
    pf = os.environ.get('ProgramFiles', r'C:\Program Files')
    pf86 = os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)')
    for base in filter(None, [pf, pf86, local_app]):
        candidates.append(str(Path(base) / 'Tencent' / 'QQNT' / 'QQ.exe'))
    candidates.extend([
        r'D:\Program Files\Tencent\QQNT\QQ.exe',
        r'E:\Program Files\Tencent\QQNT\QQ.exe',
        r'F:\Program Files\Tencent\QQNT\QQ.exe',
        r'D:\QQNT\QQ.exe',
    ])
    for path in candidates:
        if path and Path(path).is_file() and Path(path).name.lower() == 'qq.exe':
            return path
    return ''


def is_qq_running() -> bool:
    if os.name != 'nt':
        return False
    try:
        out = subprocess.run(
            ['tasklist', '/FI', 'IMAGENAME eq QQ.exe', '/FO', 'CSV', '/NH'],
            capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        ).stdout
        return 'QQ.EXE' in out.upper()
    except Exception:
        return False


class QCEClient:
    """线程安全（每线程独立 requests.Session，绕过系统代理直连 127.0.0.1）的 QCE 客户端。"""

    def __init__(self, port: Optional[int] = None, base_url: Optional[str] = None,
                 token: Optional[str] = None, timeout: int = 90):
        self.port = int(port or qce_port())
        self.base_url = (base_url or f"http://127.0.0.1:{self.port}").rstrip('/')
        self._explicit_token = token
        self.timeout = timeout
        self._local = threading.local()

    @property
    def token(self) -> str:
        tok = read_access_token(self._explicit_token)
        return tok

    def _session(self) -> requests.Session:
        sess = getattr(self._local, 'session', None)
        if sess is None:
            sess = requests.Session()
            sess.trust_env = False  # 避免系统 HTTP_PROXY 干扰本地回环请求
            self._local.session = sess
        return sess

    def _headers(self, auth: bool = True) -> Dict[str, str]:
        headers = {'Content-Type': 'application/json'}
        if auth:
            tok = self.token
            if tok:
                headers['Authorization'] = f'Bearer {tok}'
                headers['X-Access-Token'] = tok
        return headers

    def _request(self, method: str, path: str, auth: bool = True, **kwargs) -> Any:
        url = f"{self.base_url}{path}"
        kwargs.setdefault('timeout', self.timeout)
        try:
            resp = self._session().request(
                method, url, headers=self._headers(auth), **kwargs
            )
        except requests.RequestException as exc:
            raise QCEError(f"无法连接 QCE 服务 ({url})：{exc}") from exc

        if resp.status_code in (401, 403):
            raise QCEError(f"QCE 鉴权失败（HTTP {resp.status_code}）：请确认 QCE 已启动且 security.json 令牌有效")
        try:
            payload = resp.json()
        except ValueError as exc:
            raise QCEError(f"QCE 返回非 JSON 内容（HTTP {resp.status_code}）：{resp.text[:200]}") from exc

        if isinstance(payload, dict) and payload.get('success') is False:
            err = payload.get('error') or {}
            msg = err.get('message') if isinstance(err, dict) else str(err)
            raise QCEError(f"QCE 接口错误：{msg or payload}")
        if not resp.ok:
            raise QCEError(f"QCE HTTP 错误 {resp.status_code}: {str(payload)[:200]}")
        if isinstance(payload, dict) and 'data' in payload and 'success' in payload:
            return payload['data']
        return payload

    def health(self) -> Dict[str, Any]:
        return self._request('GET', '/health', auth=False)

    def system_info(self) -> Dict[str, Any]:
        return self._request('GET', '/api/system/info')

    def groups(self, force_refresh: bool = False) -> List[Dict[str, Any]]:
        result: List[Dict[str, Any]] = []
        page = 1
        while True:
            data = self._request('GET', '/api/groups', params={
                'page': page, 'limit': 1000, 'forceRefresh': 'true' if force_refresh else 'false',
            })
            items = data.get('groups') or []
            result.extend(items)
            if not data.get('hasNext') or not items:
                break
            page += 1
        return result

    def friends(self, force_refresh: bool = False) -> List[Dict[str, Any]]:
        result: List[Dict[str, Any]] = []
        page = 1
        while True:
            data = self._request('GET', '/api/friends', params={
                'page': page, 'limit': 1000, 'forceRefresh': 'true' if force_refresh else 'false',
            })
            items = data.get('friends') or []
            result.extend(items)
            if not data.get('hasNext') or not items:
                break
            page += 1
        return result

    def fetch_messages(self, chat_type: int, peer_uid: str, start_ms: int = 0,
                       end_ms: Optional[int] = None, page: int = 1, limit: int = 2000,
                       force_refresh: bool = False) -> Dict[str, Any]:
        """[已不用于同步] 调用 QCE /api/messages/fetch。

        注意：该接口内部使用 getMsgsBySeqRange 与群聊序列缺口修复，可能触发云端漫游拉取。
        本项目的在线同步已统一改用 QCEBridgeClient.iter_local_message_pages 纯本地查询。
        """
        body: Dict[str, Any] = {
            'peer': {'chatType': int(chat_type), 'peerUid': str(peer_uid)},
            'filter': {'startTime': int(start_ms)},
            'batchSize': 5000,
            'page': int(page),
            'limit': int(limit),
        }
        if end_ms is not None:
            body['filter']['endTime'] = int(end_ms)
        if force_refresh:
            body['forceRefresh'] = True
        return self._request('POST', '/api/messages/fetch', json=body, timeout=max(self.timeout, 120))


def _msg_time_ms(value: Any) -> int:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return 0
    return int(v * 1000) if v < 100_000_000_000 else int(v)


def find_bridge_endpoint(qce_dir: Optional[str] = None, port: Optional[int] = None,
                         timeout: float = 0.8) -> Optional[str]:
    """定位 QCE 插件内置的 NapCat 本地桥接地址（默认 127.0.0.1:40654）。

    依次尝试：显式端口 -> 环境变量 QCE_BRIDGE_PORT -> 默认 40654 -> 运行日志中记录的端口。
    仅用于本机只读内核查询（MsgService.queryMsgsWithFilterEx / getMsgs）。
    """
    candidates: List[int] = []
    for p in (
        port,
        int(os.environ.get('QCE_BRIDGE_PORT') or 0) or None,
        DEFAULT_BRIDGE_PORT,
    ):
        if p and p not in candidates:
            candidates.append(p)
    try:
        log_file = Path(resolve_qce_dir(qce_dir)) / 'logs' / 'qce-runtime.log'
        if log_file.is_file():
            text = log_file.read_text(encoding='utf-8', errors='ignore')
            for m in reversed(re.findall(r'bridge ready on port (\d+)', text)[-5:]):
                p = int(m)
                if p not in candidates:
                    candidates.append(p)
    except Exception:
        pass

    sess = requests.Session()
    sess.trust_env = False
    try:
        for p in candidates:
            base = f'http://127.0.0.1:{p}'
            try:
                resp = sess.get(f'{base}/healthz', timeout=timeout)
                if resp.status_code == 200 and (resp.json() or {}).get('ok') is True:
                    return base
            except Exception:
                continue
    finally:
        sess.close()
    return None


class QCEBridgeClient:
    """直连 QCE NapCat 本地桥接的只读客户端（线程安全，绕过系统代理）。

    只调用 QQ 内核的本地 SQLite 过滤查询接口（MsgService.queryMsgsWithFilterEx，
    方法不可用时回退同为本地查询的 MsgService.getMsgs），绝不调用漫游接口、
    getMsgsBySeqRange 或 QCE 的 /api/messages/fetch，从而避免触发云端漫游拉取。
    """

    def __init__(self, endpoint: Optional[str] = None, timeout: int = 60):
        self.endpoint = (endpoint or find_bridge_endpoint() or '').rstrip('/')
        if not self.endpoint:
            raise QCEError('未检测到 QCE 本地桥接（端口 40654）。请先启动 QCE 并确认 QQ 在线。')
        self.timeout = timeout
        self._local = threading.local()

    def _session(self) -> requests.Session:
        sess = getattr(self._local, 'session', None)
        if sess is None:
            sess = requests.Session()
            sess.trust_env = False
            self._local.session = sess
        return sess

    def rpc(self, method: str, params: list, timeout: Optional[int] = None) -> Any:
        """调用本地桥接 RPC；对网络抖动/响应截断做最多 3 次退避重试。"""
        last_err: Optional[QCEError] = None
        for attempt in range(3):
            try:
                resp = self._session().post(
                    f'{self.endpoint}/rpc',
                    json={'id': 1, 'method': method, 'params': params},
                    timeout=timeout or self.timeout,
                )
            except requests.RequestException as exc:
                last_err = QCEError(f'QQ 本地桥接请求失败 ({method})：{exc}')
                if attempt < 2:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise last_err from exc
            try:
                payload = resp.json()
            except ValueError as exc:
                last_err = QCEError(f'QQ 本地桥接返回异常（HTTP {resp.status_code}）')
                if attempt < 2:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise last_err from exc
            if not payload.get('ok'):
                raise QCEError(f"本地内核查询失败 ({method})：{payload.get('error') or '未知错误'}")
            return payload.get('result')
        raise last_err or QCEError(f'QQ 本地桥接请求失败 ({method})')

    def iter_local_message_pages(self, chat_type: int, peer_uid: str,
                                start_ms: int = 0, end_ms: Optional[int] = None,
                                page_size: int = 300) -> Iterator[List[dict]]:
        """按时间倒序分页读取本机已缓存消息（严格过滤在 [start_ms, end_ms] 内）。

        注意：QQ 内核 queryMsgsWithFilterEx 的 `isReverseOrder` 语义与字面相反——
        `False` 才是「最新消息在前（倒序）」，`True` 返回的是最早一页（正序）。
        这里统一用 False 从最新一页开始，再用 anchor_seq=本页最小 seq 向更早翻页。

        不访问服务器漫游；本机没有的历史消息直接视为不存在，遇到起点或本机底部即停。
        """
        start_ms = max(0, int(start_ms or 0))
        end_ms = int(end_ms) if end_ms else (int(time.time() * 1000) + 60_000)
        from_sec = str(start_ms // 1000) if start_ms > 0 else '0'
        to_sec = str(max(int(from_sec), end_ms // 1000))
        peer = {'chatType': int(chat_type), 'peerUid': str(peer_uid), 'guildId': ''}
        page_size = min(500, max(50, int(page_size)))

        anchor_seq = '0'
        prev_min_seq: Optional[int] = None
        include_current = True
        anchor_msg_id = '0'
        prev_anchor_msg_id: Optional[str] = None
        use_get_msgs = False
        seen_ids = set()
        pages = 0

        while pages < 20000:
            pages += 1
            if not use_get_msgs:
                qparam = {
                    'chatInfo': {**peer, 'privilegeFlag': 336068800},
                    'filterMsgType': [],
                    'filterSendersUid': [],
                    'filterMsgFromTime': from_sec,
                    'filterMsgToTime': to_sec,
                    'pageLimit': page_size,
                    # False = 最新在前（倒序），从当前时间向更早翻页
                    'isReverseOrder': False,
                    'isIncludeCurrent': include_current,
                }
                try:
                    res = self.rpc('MsgService.queryMsgsWithFilterEx', ['0', '0', anchor_seq, qparam])
                except QCEError as exc:
                    msg = str(exc).lower()
                    if pages == 1 and ('not found' in msg or 'not a function' in msg or 'method' in msg):
                        use_get_msgs = True
                        continue
                    raise
            else:
                # 本地兜底接口：getMsgs(peer, msgId, count, queryOrder=true 向更早查)
                res = self.rpc('MsgService.getMsgs', [
                    {**peer, 'privilegeFlag': 336068800}, anchor_msg_id, page_size, True,
                ])

            raw_list = []
            if isinstance(res, dict):
                raw_list = res.get('msgList') or []
                if not raw_list and isinstance(res.get('result'), dict):
                    raw_list = res['result'].get('msgList') or []
            if not raw_list:
                break

            batch: List[dict] = []
            times: List[int] = []
            seqs: List[int] = []
            for raw in raw_list:
                if not isinstance(raw, dict):
                    continue
                t_ms = _msg_time_ms(raw.get('msgTime'))
                if t_ms:
                    times.append(t_ms)
                seq_str = str(raw.get('msgSeq') or '')
                if seq_str.isdigit() and int(seq_str) > 0:
                    seqs.append(int(seq_str))
                if t_ms and (t_ms < start_ms or t_ms > end_ms):
                    continue
                mid = str(raw.get('msgId') or '')
                if mid and mid in seen_ids:
                    continue
                if mid:
                    seen_ids.add(mid)
                batch.append(raw)

            if batch:
                yield batch

            # 已触及请求起点（或更早），无需继续向更早翻页
            if start_ms and times and min(times) <= start_ms:
                break

            if use_get_msgs:
                next_anchor = str(raw_list[-1].get('msgId') or '')
                if not next_anchor or next_anchor == prev_anchor_msg_id or next_anchor == anchor_msg_id:
                    break
                prev_anchor_msg_id = anchor_msg_id
                anchor_msg_id = next_anchor
            else:
                min_seq = min(seqs) if seqs else None
                if min_seq is None or (prev_min_seq is not None and min_seq >= prev_min_seq):
                    break
                prev_min_seq = min_seq
                anchor_seq = str(min_seq)
                include_current = False

            time.sleep(0.02)  # 给 QQ Worker 留出喘息间隙

    def close(self):
        sess = getattr(self._local, 'session', None)
        if sess is not None:
            sess.close()
            self._local.session = None


def probe_qce_status() -> Dict[str, Any]:
    """汇总 QCE 运行状态（供前端展示连接状态与一键入口）。"""
    port = qce_port()
    detected = qce_detection()
    qce_dir = detected['dir']
    client = QCEClient(port=port)
    token = client.token
    bridge_ep = find_bridge_endpoint(qce_dir=qce_dir, timeout=0.5)
    info: Dict[str, Any] = {
        'running': False,
        'online': False,
        'bridge_ok': bool(bridge_ep),
        'bridge_endpoint': bridge_ep or f'http://127.0.0.1:{DEFAULT_BRIDGE_PORT}',
        'port': port,
        'base_url': client.base_url,
        'qce_dir': qce_dir,
        'configured_dir': detected.get('configured') or '',
        'detected_dir': detected.get('auto_dir') or '',
        'dir_source': detected.get('source'),
        'candidates': detected.get('candidates') or [],
        'launcher_exists': bool(detected.get('launcher_exists')),
        'token_found': bool(token),
        'web_url': f"http://127.0.0.1:{port}/qce/auth?token={token}" if token else f"http://127.0.0.1:{port}/qce",
        'web_url_plain': f"http://127.0.0.1:{port}/qce",
        'qq_running': is_qq_running(),
        'qq_path': find_qq_exe(qce_dir),
    }
    try:
        health = client.health()
        info['running'] = True
        info['online'] = bool(health.get('online'))
        info['mode'] = health.get('mode')
        if info['online']:
            try:
                sysinfo = client.system_info()
                nap = sysinfo.get('napcat') or {}
                info['online'] = bool(nap.get('online', info['online']))
                info['version'] = sysinfo.get('version')
                info['self_info'] = nap.get('selfInfo') or {}
            except Exception as exc:
                info['auth_error'] = str(exc)
    except Exception as exc:
        info['error'] = str(exc)
    return info


def launch_qce(qce_dir: Optional[str] = None, kill_qq: bool = False) -> Dict[str, Any]:
    """启动本机 QCE（Framework 模式优先 napimain.exe 无交互直启）。"""
    qce_dir = resolve_qce_dir(qce_dir)
    root = Path(qce_dir)
    if not root.is_dir():
        raise QCEError(
            "未找到 QCE 安装目录。请先安装 QQ Chat Exporter（https://github.com/shuakami/qq-chat-exporter/releases），"
            "然后在「数据同步与导入 → 第三方导出工具集成」中点击自动检测，或在配置页手动填写 QCE 安装目录。"
        )
    if not is_qce_install_dir(root):
        raise QCEError(
            f"目录 {qce_dir} 中未找到 QCE 启动器（napimain.exe / launcher-user.bat / napiLoader.bat）。"
            "请确认填写的是 QCE 解压后的根目录，或点击自动检测重新定位。"
        )

    qq_path = find_qq_exe(qce_dir)
    napimain = root / 'napimain.exe'

    if napimain.is_file():
        if not qq_path:
            raise QCEError('未找到 QQ.exe 安装路径，请先在默认位置安装 QQ NT 或在 QCE 目录运行一次 napiLoader.bat 指定路径。')
        if is_qq_running():
            if not kill_qq:
                raise QCEError('检测到桌面 QQ 正在运行。Framework 模式需先完全退出 QQ 才能注入启动（可勾选“自动关闭并重启 QQ”后重试）。')
            subprocess.run(['taskkill', '/IM', 'QQ.exe', '/F', '/T'], capture_output=True, timeout=15)
            for _ in range(20):
                if not is_qq_running():
                    break
                time.sleep(0.5)

        config_dir = root / 'config'
        config_dir.mkdir(parents=True, exist_ok=True)
        (config_dir / 'qq_path.txt').write_text(qq_path + '\n', encoding='utf-8')
        log_dir = root / 'logs'
        log_dir.mkdir(parents=True, exist_ok=True)
        log_fh = open(log_dir / 'qce-launcher.log', 'ab')

        env = os.environ.copy()
        env['NAPCAT_INJECT_PATH'] = str(root / 'napiloader.dll')
        env['NAPCAT_LAUNCHER_PATH'] = str(napimain)
        env['NAPCAT_MAIN_PATH'] = str(root / 'nativeLoader.cjs').replace('\\', '/')
        env['QCE_LOG_DIR'] = str(log_dir)

        flags = 0
        if os.name == 'nt':
            flags = getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0) | getattr(subprocess, 'DETACHED_PROCESS', 0)
        proc = subprocess.Popen(
            [str(napimain), qq_path, env['NAPCAT_INJECT_PATH'], env['NAPCAT_MAIN_PATH']],
            cwd=str(root), env=env, stdin=subprocess.DEVNULL,
            stdout=log_fh, stderr=log_fh, close_fds=True, creationflags=flags,
        )
        return {'started': True, 'pid': proc.pid, 'qq_path': qq_path, 'mode': 'framework'}

    # 回退：调用官方 bat 脚本
    for script in ('launcher-user.bat', 'napiLoader.bat'):
        script_path = root / script
        if script_path.is_file():
            flags = 0
            if os.name == 'nt':
                flags = getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0) | getattr(subprocess, 'DETACHED_PROCESS', 0)
            proc = subprocess.Popen(
                ['cmd', '/c', str(script_path)], cwd=str(root), stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags,
            )
            return {'started': True, 'pid': proc.pid, 'mode': 'bat', 'script': script}

    raise QCEError(f"在 {qce_dir} 中未找到可用的 QCE 启动器（napimain.exe 或 launcher-user.bat）。")
