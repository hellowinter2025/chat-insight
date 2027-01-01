"""第三方导出工具集成：元数据、自动定位、状态汇总与连通性测试。

Chat Insight 本身不包含任何聊天记录读取/解密/导出实现，需要配合两个独立的第三方开源工具：
- 微信：Moect（https://github.com/mofan6/Moect）——调用其 MoectMCP.exe 本地 stdio 接口或导入导出目录
- QQ：QQ Chat Exporter / QCE（https://github.com/shuakami/qq-chat-exporter）——调用其本机 HTTP API / 桥接或导入导出目录

本模块只通过本地进程接口/文件互操作，不打包、不修改、不复制这两个项目的代码或二进制。
"""
import os
from pathlib import Path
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


PROJECT_DIR = Path(__file__).resolve().parent.parent


def agent_prompt(platform: str, status: Optional[Dict[str, Any]] = None) -> str:
    """生成可一键复制的提示词：粘贴给能执行本机命令的 AI Agent，让它代为安装 / 定位 / 写配置 / 验证。"""
    meta = THIRD_PARTY.get(platform)
    if not meta:
        return ''
    status = status or {}
    config_path = os.path.abspath(getattr(config, 'config_file', 'config.json') or 'config.json')
    installed = bool(status.get('installed'))
    lines = [
        f'- 项目目录：{PROJECT_DIR}',
        f'- 配置文件：{config_path}（只改其中列出的 paths 字段，其它字段保持不变；写入前先把原文件备份为 config.json.bak）',
        f'- 项目仓库：{PROJECT_REPO}',
        f'- 本工具集成说明：{meta["docs"]}',
        '- 当前状态：' + ('已检测到安装' if installed else '尚未检测到安装'),
    ]
    if status.get('active_path'):
        lines.append(f'- 当前使用路径：{status["active_path"]}（来源：{status.get("source") or "未知"}）')
    if status.get('detected') and status.get('detected') != status.get('active_path'):
        lines.append(f'- 自动检测到的路径：{status["detected"]}')
    for issue in status.get('issues') or []:
        lines.append(f'- 待处理问题：{issue}')
    env = '\n'.join(lines)

    if platform == 'moect':
        return f"""请在本机把 Chat Insight（本地聊天记录分析工具）与微信导出工具 Moect 接通，并验证能同步到数据。

【环境】
{env}
- 适配版本：{meta["tested_with"]}

【背景】
- Chat Insight 不含微信聊天记录的读取 / 解密 / 导出实现，只通过本机 MoectMCP.exe 的 stdio MCP 接口读取微信快照，或解析 Moect 批量导出的 JSON 目录。
- Moect 是独立第三方开源项目（作者 {meta["author"]}，{meta["license"]}）：
  - 仓库：{meta["repo"]}
  - Releases 下载页：{meta["releases"]}
  - 使用说明：{meta["usage"]}

【请按顺序完成】
1. 检查是否已安装 Moect：依次查看环境变量 MOECT_HOME / MOECT_DIR、注册表卸载项（HKLM/HKCU 下 ...\\Uninstall，DisplayName 含 Moect）、常见目录（D:\\Program Files\\Moect、C:\\Program Files\\Moect、%LOCALAPPDATA%\\Programs\\Moect 等），找出 MoectMCP.exe、快照数据目录（通常含 moect.db 或 snapshots）和导出目录（文档\\Moect\\exports 或数据目录下的 exports）。
2. 如果没找到安装：告诉我应该从 Releases 页面（{meta["releases"]}）下载哪个文件、安装到哪个目录、装完怎么在 Moect 里点「连接微信」生成一次快照，然后停下来等我装好再继续。
3. 如果已安装：把 MoectMCP.exe 的绝对路径写入配置的 paths.moect_mcp，把导出目录写入 paths.moect_export（先备份 config.json，再用 Python 的 json 模块读取、只改这两个键并写回，保证中文和其它字段不被破坏）。
4. 确认快照数据目录存在且不是空的；如果是空的或没有登录记录，提醒我打开 Moect 登录微信并点一次「连接微信」/ 刷新快照。
5. 验证连通：在项目目录运行 `python cli.py sync moect`（若用虚拟环境则是 `.venv\\Scripts\\python cli.py sync moect`；等价于 POST /api/integrations/test 的 {{"platform":"moect"}} 后再调 /api/moect/sync），把输出贴给我。失败时先分析原因（路径无效、未生成快照、微信未登录、程序被占用等），给出修复后重试一次。
6. 最后用三条总结：改了哪些配置、验证结果（同步到多少条消息）、以后日常同步怎么做。
【约束】只操作本机；不要上传或粘贴任何聊天记录原文；不要删除或清空 chat_analyzer.db；不要改动 config.json 里除上述字段以外的内容；需要我手动操作时（安装、登录微信）请明确告诉我点哪里。"""

    if platform == 'qce':
        return f"""请在本机把 Chat Insight（本地聊天记录分析工具）与 QQ 导出工具 QQ Chat Exporter（QCE）接通，并验证能同步到数据。

【环境】
{env}
- 适配版本：{meta["tested_with"]}
- QCE 端口：HTTP API 默认 {status.get("port") or 40653}，本地桥接默认 {status.get("bridge_port") or 40654}；API Token 位于 %USERPROFILE%\\.qq-chat-exporter\\security.json

【背景】
- Chat Insight 不含 QQ 聊天记录的读取 / 解密 / 导出实现，通过 QCE 本机 HTTP API 与其插件内置本地桥接读取 QQ 已缓存消息，或导入 QCE 导出的 JSON 目录。
- QCE 是独立第三方开源项目（作者 {meta["author"]}，{meta["license"]}）：
  - 仓库：{meta["repo"]}
  - Releases 下载页：{meta["releases"]}
  - 使用手册：{meta["usage"]}

【请按顺序完成】
1. 检查 QCE 是否已安装：找包含 napimain.exe、launcher-user.bat 或 napiLoader.bat 的目录。依次查看环境变量 QCE_HOME / QCE_DIR、注册表卸载项、C:\\Program Files、%LOCALAPPDATA%\\Programs、用户主目录、桌面、下载、项目目录的相邻目录以及各盘符根目录（目录名常见 QCE-v6.4.x、NapCat-Framework-QCE、qq-chat-exporter）。
2. 如果没找到：告诉我从 Releases 页面（{meta["releases"]}）下载哪个压缩包（Framework 模式 / NapCat-Framework-QCE）、解压到哪个固定目录、首次启动要注意什么（启动 QCE 会接管并重启 QQ，需要先关闭 QQ，首次要完成扫码或手机确认登录），然后停下来等我装好再继续。
3. 如果已安装：把 QCE 安装目录写入配置的 paths.qce_dir（先备份 config.json，再用 Python 的 json 模块读取、只改这一个键并写回）；paths.qce_port 和 paths.qce_token 如果已有值就不要覆盖。
4. 检查服务：访问 http://127.0.0.1:{status.get("port") or 40653} 是否有响应，检查 %USERPROFILE%\\.qq-chat-exporter\\security.json 是否存在且包含 token。若服务未启动，告诉我运行目录里的 launcher-user.bat（或在本应用「导入与同步」中点「启动 QCE」），并在 QQ 窗口完成登录。
5. 验证连通：服务运行、NapCat 在线且能读到 token 后，在项目目录运行 `python cli.py sync qce`（若用虚拟环境则是 `.venv\\Scripts\\python cli.py sync qce`；等价于 POST /api/integrations/test 的 {{"platform":"qce"}} 后再调 /api/qce/sync），把输出贴给我。失败时说明原因（QQ 未关闭导致接管失败、未登录、端口被占用、Token 缺失等）并给出修复办法。
6. 最后用三条总结：改了哪些配置、验证结果（同步到多少条消息）、以后日常同步怎么做。
【约束】只操作本机；不要上传或粘贴任何聊天记录原文；不要删除或清空 chat_analyzer.db；不要改动 config.json 里除 paths.qce_dir 以外的内容；需要我手动操作时（安装、扫码登录）请明确告诉我点哪里。"""

    return ''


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
    info['prompt'] = agent_prompt('moect', info)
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
    info['prompt'] = agent_prompt('qce', info)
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
            paths = config.get('paths', {})
            current = (paths.get('moect_mcp') or '').strip()
            current_valid = bool(current) and moect_detection(current).get('source') == 'configured'
            if exe and (overwrite or not current_valid):
                applied['moect_mcp'] = exe
            if export_dir and (overwrite or not (paths.get('moect_export') or '').strip()):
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
            paths = config.get('paths', {})
            if overwrite or not (paths.get('qce_dir') or '').strip() or not is_qce_install_dir(paths.get('qce_dir')):
                applied['qce_dir'] = auto_dir

    if applied:
        config.save_config({'paths': applied})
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


__all__ = ['THIRD_PARTY', 'integration_status', 'detect_and_apply', 'test_integration', 'agent_prompt', 'PROJECT_REPO']
