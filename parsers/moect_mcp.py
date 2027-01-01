#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Moect 本地 MCP 客户端（只读）

Moect 安装目录自带 MoectMCP.exe，通过本地 stdio 暴露当前微信快照：
    history_status / list_conversations / read_messages /
    search_history / analyze_history / refresh_history / sync_index

本模块用标准库实现最小 MCP 客户端，不依赖第三方 mcp 包，
供 processors.moect_sync 直接拉取聊天记录（无需反复导出 JSON）。
"""

import json
import os
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

PROTOCOL_VERSION = '2025-06-18'
DEFAULT_TIMEOUT = 90


def _registry_moect_dirs() -> List[Path]:
    """从 Windows 卸载信息里查找 Moect 安装目录（Inno Setup 会写入 DisplayName/InstallLocation）。"""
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
                            if 'moect' not in label:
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


def moect_data_dir() -> Optional[Path]:
    """Moect 本地数据目录（存放 config.json / archives）。"""
    base = os.environ.get('LOCALAPPDATA')
    if not base:
        return None
    for name in ('Moect', 'WeChatExporter'):
        candidate = Path(base) / name
        if (candidate / 'config.json').is_file():
            return candidate
    return None


def moect_export_dir() -> Optional[Path]:
    """读取 Moect 设置中配置的导出目录；未设置时回退到默认的「文档\\Moect\\exports」。"""
    data_dir = moect_data_dir()
    if data_dir:
        try:
            saved = json.loads((data_dir / 'config.json').read_text(encoding='utf-8-sig'))
            export_dir = saved.get('export_dir')
            if isinstance(export_dir, str) and export_dir:
                return Path(export_dir)
        except (OSError, ValueError):
            pass
    for fallback in (Path.home() / 'Documents' / 'Moect' / 'exports',):
        try:
            if fallback.is_dir():
                return fallback
        except OSError:
            continue
    return None


def moect_install_dirs() -> List[Path]:
    """收集可能的 Moect 安装目录：环境变量 → 注册表 → 常见安装位置 → 数据目录。"""
    dirs: List[Path] = []

    def add(value: Any) -> None:
        try:
            path = Path(str(value).strip().strip('"'))
            if path.suffix.lower() == '.exe':
                path = path.parent
            if path.is_dir():
                resolved = str(path.resolve()).lower()
                if all(str(d.resolve()).lower() != resolved for d in dirs):
                    dirs.append(path)
        except OSError:
            pass

    for var in ('MOECT_HOME', 'MOECT_DIR'):
        if os.environ.get(var):
            add(os.environ[var])
    for folder in _registry_moect_dirs():
        add(folder)

    roots: List[Path] = []
    for var in ('ProgramFiles', 'ProgramFiles(x86)', 'LOCALAPPDATA'):
        value = os.environ.get(var)
        if value:
            roots.append(Path(value))
            roots.append(Path(value) / 'Programs')
    for drive in 'CDEFGH':
        roots.append(Path(f'{drive}:/Program Files'))
        roots.append(Path(f'{drive}:/Apps'))
        roots.append(Path(f'{drive}:/Program'))

    for root in roots:
        add(root / 'Moect')

    data_dir = moect_data_dir()
    if data_dir:
        add(data_dir)
    return dirs


def find_mcp_exe(configured: Optional[str] = None) -> Optional[Path]:
    """定位 MoectMCP.exe：显式配置优先，其次环境变量、PATH、注册表与常见安装位置。"""
    candidates: List[Path] = []
    if configured:
        raw = Path(configured)
        candidates.extend([raw, raw / 'MoectMCP.exe', raw / 'Moect' / 'MoectMCP.exe'])
    env = os.environ.get('MOECT_MCP_EXE')
    if env:
        candidates.append(Path(env))
    on_path = shutil.which('MoectMCP.exe')
    if on_path:
        candidates.append(Path(on_path))
    for folder in moect_install_dirs():
        candidates.append(folder / 'MoectMCP.exe')

    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def moect_detection(configured: Optional[str] = None) -> Dict[str, Any]:
    """返回 Moect 定位结果与诊断信息（不启动 MCP 进程）。"""
    exe = find_mcp_exe(configured)
    auto_exe = find_mcp_exe(None)
    source = 'missing'
    if exe:
        if configured:
            raw = Path(configured)
            conf_paths = [raw.resolve(), (raw / 'MoectMCP.exe').resolve()]
            try:
                if exe.resolve() in conf_paths:
                    source = 'configured'
            except OSError:
                source = 'configured'
        if source == 'missing':
            source = 'detected'
    data_dir = moect_data_dir()
    export_dir = moect_export_dir()
    return {
        'configured': configured or '',
        'exe': str(exe) if exe else None,
        'auto_exe': str(auto_exe) if auto_exe else None,
        'source': source,
        'data_dir': str(data_dir) if data_dir else None,
        'export_dir': str(export_dir) if export_dir else None,
        'install_dirs': [str(d) for d in moect_install_dirs()][:8],
    }


class MoectMCPError(RuntimeError):
    """MCP 调用失败。"""


class MoectMCPClient:
    """MoectMCP.exe 的 stdio JSON-RPC 客户端（上下文管理器）。"""

    def __init__(self, exe_path: Optional[str] = None, timeout: int = DEFAULT_TIMEOUT):
        self.exe_path = str(exe_path) if exe_path else None
        self.timeout = timeout
        self._proc: Optional[subprocess.Popen] = None
        self._responses: 'queue.Queue[Optional[dict]]' = queue.Queue()
        self._next_id = 0
        self._lock = threading.Lock()
        self.server_info: Dict[str, Any] = {}

    # ------------------------------------------------------------------ 生命周期
    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    def start(self):
        exe = self.exe_path or find_mcp_exe()
        if not exe:
            raise MoectMCPError('未找到 MoectMCP.exe，请确认已安装 Moect 或在配置中指定路径')
        if not Path(exe).is_file():
            raise MoectMCPError(f'MoectMCP.exe 不存在: {exe}')

        creationflags = 0
        if os.name == 'nt':
            creationflags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        self._proc = subprocess.Popen(
            [exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, creationflags=creationflags,
        )
        threading.Thread(target=self._reader, daemon=True).start()

        result = self._rpc('initialize', {
            'protocolVersion': PROTOCOL_VERSION,
            'capabilities': {},
            'clientInfo': {'name': 'chat-analyzer', 'version': '2.1'},
        })
        self.server_info = result.get('serverInfo') or {}
        self._notify('notifications/initialized')

    def close(self):
        proc, self._proc = self._proc, None
        if not proc:
            return
        try:
            proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=3)
        except Exception:
            proc.kill()

    def _reader(self):
        proc = self._proc
        if not proc or not proc.stdout:
            return
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                self._responses.put(json.loads(line))
            except ValueError:
                continue
        self._responses.put(None)

    # ------------------------------------------------------------------ JSON-RPC
    def _send(self, payload: dict):
        if not self._proc or not self._proc.stdin:
            raise MoectMCPError('Moect MCP 未启动')
        data = json.dumps(payload, ensure_ascii=False) + '\n'
        self._proc.stdin.write(data.encode('utf-8'))
        self._proc.stdin.flush()

    def _notify(self, method: str, params: Optional[dict] = None):
        message = {'jsonrpc': '2.0', 'method': method}
        if params is not None:
            message['params'] = params
        self._send(message)

    def _rpc(self, method: str, params: Optional[dict] = None, timeout: Optional[int] = None) -> dict:
        with self._lock:
            self._next_id += 1
            request_id = self._next_id
            self._send({'jsonrpc': '2.0', 'id': request_id, 'method': method, 'params': params or {}})
            deadline = time.time() + (timeout or self.timeout)
            while True:
                remaining = deadline - time.time()
                if remaining <= 0:
                    raise MoectMCPError('Moect MCP 响应超时')
                try:
                    message = self._responses.get(timeout=remaining)
                except queue.Empty:
                    raise MoectMCPError('Moect MCP 响应超时')
                if message is None:
                    raise MoectMCPError('Moect MCP 进程已退出')
                if message.get('id') != request_id:
                    continue
                if 'error' in message:
                    error = message['error']
                    raise MoectMCPError(error.get('message') or str(error))
                return message.get('result') or {}

    # ------------------------------------------------------------------ 工具调用
    def call_tool(self, name: str, arguments: Optional[dict] = None, timeout: Optional[int] = None) -> Any:
        result = self._rpc('tools/call', {'name': name, 'arguments': arguments or {}}, timeout=timeout)
        if result.get('isError'):
            content = result.get('content') or []
            message = content[0].get('text') if content else 'Moect MCP 调用失败'
            raise MoectMCPError(message)
        if 'structuredContent' in result:
            return result['structuredContent']
        content = result.get('content') or []
        if content and content[0].get('type') == 'text':
            try:
                return json.loads(content[0].get('text'))
            except ValueError:
                return content[0].get('text')
        return result

    # 常用接口 -----------------------------------------------------------
    def history_status(self) -> Dict[str, Any]:
        return self.call_tool('history_status')

    def list_conversations(self, query: str = '', offset: int = 0, limit: int = 50,
                           revision: Optional[str] = None) -> Dict[str, Any]:
        args: Dict[str, Any] = {'query': query, 'offset': offset, 'limit': limit}
        if revision:
            args['revision'] = revision
        return self.call_tool('list_conversations', args)

    def all_conversations(self, query: str = '', page_size: int = 50) -> Iterator[Dict[str, Any]]:
        offset = 0
        revision = None
        while True:
            page = self.list_conversations(query=query, offset=offset, limit=page_size, revision=revision)
            revision = page.get('revision') or revision
            for item in page.get('conversations') or []:
                yield item
            offset = page.get('next_offset')
            if offset is None:
                break

    def read_messages(self, session_id: str, cursor: Optional[str] = None, limit: int = 50,
                      query: str = '', start: Optional[str] = None, end: Optional[str] = None,
                      revision: Optional[str] = None) -> Dict[str, Any]:
        args: Dict[str, Any] = {'session_id': session_id, 'limit': min(limit, 50)}
        if cursor:
            args['cursor'] = cursor
        if query:
            args['query'] = query
        if start:
            args['start'] = start
        if end:
            args['end'] = end
        if revision:
            args['revision'] = revision
        return self.call_tool('read_messages', args)

    def refresh_history(self, revision: Optional[str] = None, timeout: int = 45) -> Dict[str, Any]:
        args: Dict[str, Any] = {'timeout': timeout}
        if revision:
            args['revision'] = revision
        return self.call_tool('refresh_history', args, timeout=timeout + 30)


def probe_status(configured_exe: Optional[str] = None) -> Dict[str, Any]:
    """探测 Moect 集成可用性（不抛异常）。"""
    detected = moect_detection(configured_exe)
    info: Dict[str, Any] = {
        'available': False,
        'exe': None,
        'data_dir': detected.get('data_dir'),
        'export_dir': detected.get('export_dir'),
        'configured': detected.get('configured') or '',
        'detected_exe': detected.get('auto_exe'),
        'path_source': detected.get('source'),
        'snapshot': None,
        'error': None,
    }
    exe = detected.get('exe')
    if not exe:
        info['error'] = '未找到 MoectMCP.exe：请安装 Moect（https://github.com/mofan6/Moect/releases），或在配置管理里指定 MoectMCP.exe 路径'
        return info
    info['exe'] = exe
    try:
        with MoectMCPClient(str(exe), timeout=30) as client:
            info['snapshot'] = client.history_status()
            info['server'] = client.server_info
            info['available'] = True
    except Exception as exc:  # noqa: BLE001 - 探测接口返回状态而非抛出
        info['error'] = str(exc)
    return info


__all__ = [
    'MoectMCPClient', 'MoectMCPError', 'find_mcp_exe', 'probe_status',
    'moect_data_dir', 'moect_export_dir', 'moect_install_dirs', 'moect_detection',
]
