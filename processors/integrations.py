"""第三方导出工具集成：元数据、自动定位、状态汇总与连通性测试。

Chat Insight 本身不包含任何聊天记录读取/解密/导出实现，需要配合两个独立的第三方开源工具：
- 微信：Moect（https://github.com/mofan6/Moect）——调用其 MoectMCP.exe 本地 stdio 接口或导入导出目录
- QQ：QQ Chat Exporter / QCE（https://github.com/shuakami/qq-chat-exporter）——调用其本机 HTTP API / 桥接或导入导出目录

本模块只通过本地进程接口/文件互操作，不打包、不修改、不复制这两个项目的代码或二进制。
"""
from typing import Any, Dict, List, Optional

from core.config import config
from parsers.moect_mcp import moect_detection, probe_status as probe_moect_status
from parsers.qce_client import (
    DEFAULT_BRIDGE_PORT,
    is_qce_install_dir,
    probe_qce_status,
    qce_detection,
    security_file_path,
)

PROJECT_REPO = 'https://github.com/hellowinter2025/chat-insight'

THIRD_PARTY = {
    'moect': {
        'id': 'moect',
        'name': 'Moect',
        'platform': 'wechat',
        'platform_label': '微信 4.x',
        'author': 'mofan6',
        'repo': 'https://github.com/mofan6/Moect',
        'site': 'https://mofan6.github.io/moect/',
        'releases': 'https://github.com/mofan6/Moect/releases',
        'usage': 'https://github.com/mofan6/Moect/blob/main/docs/usage.md',
        'license': 'GPL-3.0（主程序开源；部分进阶插件由作者单独提供）',
        'tested_with': 'Moect 2.x（Windows 微信 4.x；本机验证 2.1.x / 2.2.x）',
        'role': '第三方微信聊天记录导出 / 备份 / 离线归档工具，不是本项目的一部分，也不随本项目分发。',
        'integration': '① 直连：调用其安装目录中 MoectMCP.exe 的本地 stdio MCP 工具读取微信快照（history_status / list_conversations / read_messages）；② 备用：解析其在 Moect 中批量导出的 JSON 目录。',
        'hint': '安装 Moect 后请先在 Moect 里「连接微信」生成一次快照，再回到本页点击刷新状态。',
        'docs': f'{PROJECT_REPO}/blob/main/MOECT_INTEGRATION.md',
        'steps': [
            '从 GitHub Releases 下载并安装 Moect（Windows 微信 4.x）。',
            '登录电脑微信，打开 Moect 点击「连接微信」，等待快照生成。',
            '回到本页点击「自动检测」；检测到 MoectMCP.exe 后点「同步全部」即可。',
        ],
    },
    'qce': {
        'id': 'qce',
        'name': 'QQ Chat Exporter（QCE）',
        'platform': 'qq',
        'platform_label': 'QQ（QQ NT）',
        'author': 'shuakami',
        'repo': 'https://github.com/shuakami/qq-chat-exporter',
        'site': 'https://qce.sdjz.wiki/',
        'releases': 'https://github.com/shuakami/qq-chat-exporter/releases',
        'usage': 'https://github.com/shuakami/qq-chat-exporter/wiki/使用手册',
        'license': 'GPL-3.0（基于 NapCatQQ / QQ NT）',
        'tested_with': 'QCE v6.4.x（Windows Framework 模式；本机验证 v6.4.4）',
        'role': '第三方 QQ 聊天记录导出工具（基于 NapCatQQ），不是本项目的一部分，也不随本项目分发。',
        'integration': '① 直连：调用其本机 HTTP API（默认 127.0.0.1:40653）与插件内置本地桥接（默认 40654）读取本机已缓存消息；② 备用：导入其导出的 JSON 目录（含分块 manifest + chunks）。',
        'hint': '使用 Framework 模式时 QCE 会接管桌面 QQ 启动（自动加载插件），首次请完成一次登录/扫码。',
        'docs': f'{PROJECT_REPO}/blob/main/QCE_INTEGRATION.md',
        'steps': [
            '从 GitHub Releases 下载 NapCat-Framework-QCE 压缩包并解压到固定目录。',
            '点击本页「启动 QCE（接管 QQ）」或运行目录里的启动脚本，完成一次 QQ 登录。',
            '回到本页点击「自动检测」；状态显示服务运行中且 NapCat 在线后即可同步。',
        ],
    },
}


def _moect_status() -> Dict[str, Any]:
    configured = (config.get('paths.moect_mcp', '') or '').strip()
    configured_export = (config.get('paths.moect_export', '') or '').strip()
    det = moect_detection(configured or None)
    installed = bool(det.get('exe'))
    issues: List[str] = []
    if not installed:
        issues.append('未找到 MoectMCP.exe。请先安装 Moect，或点击「自动检测」，也可在配置页手动填写 MoectMCP.exe 路径。')
    elif configured and det.get('source') == 'detected':
        issues.append('配置中的 MoectMCP.exe 路径无效，已自动定位到可用位置；点击「自动检测并填入」即可修正配置。')
    export_dir = configured_export or det.get('export_dir') or ''
    if installed and not export_dir:
        issues.append('未找到 Moect 导出目录（不影响 MCP 直连同步，仅影响备用导入）。')
    info = dict(THIRD_PARTY['moect'])
    info.update({
        'installed': installed,
        'active_path': det.get('exe') or '',
        'configured': configured,
        'detected': det.get('auto_exe') or '',
        'source': det.get('source') or 'missing',
        'data_dir': det.get('data_dir') or '',
        'export_dir': export_dir,
        'detected_export_dir': det.get('export_dir') or '',
        'issues': issues,
        'paths': {
            'moect_mcp': configured,
            'moect_export': configured_export,
            'wechat_data': (config.get('paths.wechat_data', '') or '').strip(),
        },
    })
    return info


def _qce_status() -> Dict[str, Any]:
    det = qce_detection()
    configured = (config.get('paths.qce_dir', '') or '').strip()
    auto_candidates = [c for c in (det.get('candidates') or []) if is_qce_install_dir(c)]
    auto_dir = det.get('auto_dir') or (auto_candidates[0] if auto_candidates else '')
    installed = bool(det.get('launcher_exists'))
    issues: List[str] = []
    if not installed:
        if auto_dir:
            issues.append('配置中的 QCE 目录无效或未填写，已自动检测到其他可用目录；点击「自动检测并填入」即可修正配置。')
        else:
            issues.append('未找到 QCE 安装目录（应包含 napimain.exe / launcher-user.bat）。请先安装 QQ Chat Exporter，或点击「自动检测」/ 在配置页手动填写目录。')
    if not det.get('token_found'):
        issues.append('未读取到 QCE 接口 Token：启动 QCE 后会在 %USERPROFILE%\\.qq-chat-exporter\\security.json 生成，也可在配置页手动填写。')
    info = dict(THIRD_PARTY['qce'])
    info.update({
        'installed': installed,
        'active_path': det.get('dir') or '',
        'configured': configured,
        'detected': auto_dir or (det.get('auto_dir') or ''),
        'source': det.get('source') or 'missing',
        'launcher_exists': installed,
        'token_found': bool(det.get('token_found')),
        'security_file': det.get('security_file') or str(security_file_path()),
        'port': det.get('port') or 40653,
        'bridge_port': det.get('bridge_port') or DEFAULT_BRIDGE_PORT,
        'candidates': det.get('candidates') or [],
        'issues': issues,
        'paths': {
            'qce_dir': configured,
            'qce_port': config.get('paths.qce_port', 40653),
        },
    })
    return info


def integration_status() -> Dict[str, Any]:
    """汇总两个第三方导出工具的安装/配置状态（不启动子进程、不发网络请求）。"""
    return {
        'platforms': {
            'moect': _moect_status(),
            'qce': _qce_status(),
        },
        'project_repo': PROJECT_REPO,
        'paths': {
            'moect_mcp': config.get('paths.moect_mcp', '') or '',
            'moect_export': config.get('paths.moect_export', '') or '',
            'qce_dir': config.get('paths.qce_dir', '') or '',
            'qce_port': config.get('paths.qce_port', 40653),
        },
    }


def detect_and_apply(platforms: Optional[List[str]] = None, apply: bool = False,
                     overwrite: bool = False) -> Dict[str, Any]:
    """重新扫描两个工具的安装位置；apply=True 时把检测结果写回配置（默认只填空值）。"""
    wanted = [p for p in (platforms or ['moect', 'qce']) if p in ('moect', 'qce')]
    applied: Dict[str, str] = {}
    detected: Dict[str, Any] = {}

    if 'moect' in wanted:
        det = moect_detection(None)
        exe = det.get('exe') or ''
        export_dir = det.get('export_dir') or ''
        detected['moect'] = {'exe': exe, 'export_dir': export_dir, 'source': det.get('source')}
        if apply:
            paths = config.config.setdefault('paths', {})
            current = (paths.get('moect_mcp') or '').strip()
            current_valid = bool(current) and moect_detection(current).get('source') == 'configured'
            if exe and (overwrite or not current_valid):
                paths['moect_mcp'] = exe
                applied['moect_mcp'] = exe
            if export_dir and (overwrite or not (paths.get('moect_export') or '').strip()):
                paths['moect_export'] = export_dir
                applied['moect_export'] = export_dir

    if 'qce' in wanted:
        det = qce_detection()
        auto_dir = ''
        for candidate in det.get('candidates') or []:
            if is_qce_install_dir(candidate):
                auto_dir = candidate
                break
        if not auto_dir and is_qce_install_dir(det.get('auto_dir')):
            auto_dir = det.get('auto_dir') or ''
        detected['qce'] = {'dir': auto_dir, 'token_found': det.get('token_found')}
        if apply and auto_dir:
            paths = config.config.setdefault('paths', {})
            if overwrite or not (paths.get('qce_dir') or '').strip() or not is_qce_install_dir(paths.get('qce_dir')):
                paths['qce_dir'] = auto_dir
                applied['qce_dir'] = auto_dir

    if applied:
        config.save_config()
    return {
        'status': 'success',
        'detected': detected,
        'applied': applied,
        'changed': bool(applied),
        'integrations': integration_status(),
    }


def test_integration(platform: str) -> Dict[str, Any]:
    """测试第三方工具连通性（Moect 启动一次 MCP 查询；QCE 访问本机 HTTP 服务）。"""
    platform = (platform or '').strip().lower()
    if platform == 'moect':
        info = probe_moect_status(config.get('paths.moect_mcp') or None)
        if info.get('available'):
            snap = info.get('snapshot') or {}
            source = snap.get('source') or '微信快照'
            return {
                'status': 'success', 'ok': True,
                'message': f'Moect MCP 连接成功（快照来源：{source}）',
                'detail': {'exe': info.get('exe'), 'snapshot': snap},
            }
        return {
            'status': 'error', 'ok': False,
            'message': info.get('error') or '无法连接 Moect MCP',
            'hint': '请确认已安装 Moect 并至少连接过一次微信生成快照；如安装位置特殊，可在配置页手动指定 MoectMCP.exe 路径。',
            'detail': {'exe': info.get('exe'), 'detected_exe': info.get('detected_exe')},
        }
    if platform == 'qce':
        info = probe_qce_status()
        if not info.get('launcher_exists') and not info.get('running'):
            return {
                'status': 'error', 'ok': False,
                'message': '未找到 QCE 安装目录，且本机未检测到 QCE 服务。',
                'hint': '请先安装 QQ Chat Exporter 并点击「自动检测」，安装后本页会自动出现启动按钮。',
                'detail': {'detected_dir': info.get('detected_dir')},
            }
        if not info.get('running'):
            return {
                'status': 'error', 'ok': False,
                'message': 'QCE 服务未启动（端口 %s 无响应）。' % info.get('port'),
                'hint': '点击本页「启动 QCE（接管 QQ）」，等待 QQ 自动登录后刷新状态。',
                'detail': {'qce_dir': info.get('qce_dir'), 'qq_running': info.get('qq_running')},
            }
        if not info.get('online'):
            return {
                'status': 'error', 'ok': False,
                'message': 'QCE 服务已运行，但 NapCat / QQ 尚未在线。',
                'hint': '请在 QQ 窗口完成扫码/确认登录，稍候再点「测试连接」。',
                'detail': {'version': info.get('version'), 'token_found': info.get('token_found')},
            }
        if not info.get('token_found'):
            return {
                'status': 'error', 'ok': False,
                'message': 'QCE 已在线，但未读取到 API Token。',
                'hint': '确认 %USERPROFILE%\\.qq-chat-exporter\\security.json 存在，或稍候几秒再试。',
                'detail': {'version': info.get('version')},
            }
        self_info = info.get('self_info') or {}
        nick = self_info.get('nick') or self_info.get('uin') or self_info.get('uid') or 'QQ 用户'
        return {
            'status': 'success', 'ok': True,
            'message': f'QCE 连接成功，已登录：{nick}',
            'detail': {
                'version': info.get('version'),
                'bridge_ok': info.get('bridge_ok'),
                'port': info.get('port'),
            },
        }
    return {'status': 'error', 'ok': False, 'message': '未知平台参数，应为 moect 或 qce'}


__all__ = ['THIRD_PARTY', 'integration_status', 'detect_and_apply', 'test_integration', 'PROJECT_REPO']
