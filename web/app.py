
from flask import Flask, render_template, request, jsonify, send_file, send_from_directory, redirect, Response
from uuid import uuid4
from core.cache import QueryCache
from reports.images import images_root as _export_images_root, safe_part as _safe_export_part, write_images as _write_export_images
import os
import sqlite3
from contextlib import closing
from core.sqlite_options import configure_cache
import time
import threading
import bz2
from datetime import datetime
from pathlib import Path

import requests

from parsers.qq_parser import QQParser
from parsers.wechat_parser import WeChatParser
from parsers.moect_mcp import MoectMCPClient, MoectMCPError, probe_status
from processors.moect_sync import MoectSyncEngine, list_export_candidates
from parsers.qce_client import QCEClient, QCEError, probe_qce_status, launch_qce
from processors.qce_sync import QCESyncEngine
from processors.integrations import integration_status, detect_and_apply, test_integration
from parsers.qq_remark_parser import QQRemarkParser
from analyzers.statistics_analyzer import ChatStatisticsAnalyzer
from analyzers.ai_analyzer import NVIDIAAnalyzer, AIConfigManager
from analyzers.duo_report_generator import DuoReportGenerator
from analyzers.group_report_generator import GroupReportGenerator
from reports.generator import get_global_report_generator
from reports.storage import get_global_report_storage
from utils.progress_tracker import get_global_progress_tracker
from utils.person_identity import load_person_identity
from processors.chat_exporter import ChatJsonExporter
from processors.database_admin import DatabaseAdmin
from analyzers.keyword_utils import clean_report_wordclouds
from processors.avatar_service import (
    get_user_avatar,
    normalize_avatar_ref,
    normalize_report_avatars,
    backfill_user_avatar_urls,
    prewarm_avatar_cache,
    get_group_member_avatar,
)
from core.config import config
from core.database import init_db
from core.logger import import_logger

project_root = Path(__file__).parent.parent
template_dir = project_root / 'templates'
static_dir = project_root / 'static'
logs_dir = Path('logs').resolve()

app = Flask(__name__, template_folder=str(template_dir), static_folder=str(static_dir))
app.config['TEMPLATES_AUTO_RELOAD'] = True
app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 0
global_progress = {}
global_progress_lock = threading.Lock()

_response_cache = QueryCache()


def bump_cache_epoch():
    _response_cache.clear()


def cached_value(key, ttl, producer):
    return _response_cache.get(key, ttl, producer, config.get('database.path'))


def _warm_avatar_cache_in_background():
    """启动后后台低优先级清洗头像 URL 并预热磁盘缓存（不阻塞服务启动）。"""
    try:
        time.sleep(5)
        backfill_user_avatar_urls()
        prewarm_avatar_cache(workers=8)
    except Exception as exc:
        import_logger.log_system_event('头像缓存预热异常', str(exc))


def _warm_runtime_caches():
    """启动后预热本人 QQ 号缓存、消息扫描进程池与关键词分词进程池（延迟后台执行，避免和首屏请求抢 CPU）。"""
    try:
        time.sleep(3)
        from analyzers.duo_report_generator import warmup_self_sender_ids
        warmup_self_sender_ids()
        from utils.message_scan import warmup_scan_pool
        warmup_scan_pool()
        from analyzers.keyword_utils import warmup_keyword_pool
        warmup_keyword_pool()
    except Exception as exc:
        import_logger.log_system_event('进程池预热异常', str(exc))


def init_app():
    # 初始化应用：建表/校验索引（幂等）后，把耗时预热放到后台线程。
    t0 = time.time()
    init_db()
    threading.Thread(target=_warm_avatar_cache_in_background, daemon=True).start()
    threading.Thread(target=_warm_runtime_caches, daemon=True).start()
    print(f"数据库已就绪，后台预热线程已启动（初始化耗时 {time.time() - t0:.2f}s）")


def app_config_payload():
    return {
        'paths': {
            'wechat_data': config.get('paths.wechat_data', ''),
            'qq_data': config.get('paths.qq_data', ''),
            'moect_mcp': config.get('paths.moect_mcp', ''),
            'moect_export': config.get('paths.moect_export', ''),
            'qce_dir': config.get('paths.qce_dir', ''),
            'qce_port': config.get('paths.qce_port', 40653),
            'has_qce_token': bool(config.get('paths.qce_token'))
        },
        'memory': config.get('memory', {}),
        'parsing': config.get('parsing', {})
    }


def db_connect():
    conn = sqlite3.connect(config.get('database.path'), timeout=30)
    conn.execute('PRAGMA busy_timeout=30000')
    conn.execute('PRAGMA synchronous=NORMAL')
    conn.execute('PRAGMA temp_store=MEMORY')
    configure_cache(conn)
    conn.execute('PRAGMA mmap_size=1073741824')
    return conn


@app.route('/favicon.ico')
def favicon():
    return send_file(static_dir / 'images' / 'favicon.ico', mimetype='image/x-icon', max_age=86400)


@app.route('/cdn.js')
def serve_cdn_js():
    return send_from_directory(project_root, 'cdn.js')


@app.route('/EXPORT_JSON_USAGE.md')
def export_usage_doc():
    return send_from_directory(project_root, 'EXPORT_JSON_USAGE.md', mimetype='text/plain; charset=utf-8')


@app.route('/')
def index():
    return render_template('index.html', active_page='dashboard', app_config=app_config_payload())


@app.route('/import')
def import_page():
    return render_template('import.html', active_page='import', app_config=app_config_payload())


@app.route('/analytics')
def analytics_page():
    return render_template('analytics.html', active_page='analytics', app_config=app_config_payload())


@app.route('/annual')
def annual_page():
    with closing(db_connect()) as conn:
        bounds = conn.execute("SELECT substr(MIN(timestamp),1,4), substr(MAX(timestamp),1,4) FROM chat_messages").fetchone()
    current_year = datetime.now().year
    if all(year and year.isdigit() for year in bounds):
        first, latest = map(int, bounds)
    else:
        first, latest = current_year - 5, current_year
    years = list(range(max(latest, current_year), min(first, current_year - 5) - 1, -1))
    return render_template('annual.html', active_page='annual', app_config=app_config_payload(),
                           current_year=latest, years=years)


@app.route('/config')
def config_page():
    return render_template('config.html', active_page='config', app_config=app_config_payload())


@app.route('/export')
def export_page():
    return render_template('export.html', active_page='export', app_config=app_config_payload())


@app.route('/database')
def database_page():
    return render_template('database.html', active_page='database', app_config=app_config_payload())


@app.route('/report-center')
def report_center():
    return render_template('report_center.html', active_page='report-center', app_config=app_config_payload())


@app.route('/report-view/<report_id>')
def report_view(report_id):
    return render_template('report_view.html', active_page='report-center', app_config={}, report_id=report_id, embedded=request.args.get('embedded') == '1')


@app.route('/logs')
def logs_page():
    return render_template('logs.html', active_page='logs', app_config=app_config_payload())


@app.route('/api/test')
def api_test():
    return jsonify({'status': 'success', 'message': 'API工作正常', 'timestamp': datetime.now().isoformat()})


@app.route('/api/refresh')
def api_refresh():
    bump_cache_epoch()
    return jsonify({'status': 'success', 'message': '数据已刷新', 'timestamp': datetime.now().isoformat()})


@app.route('/api/config/paths', methods=['POST'])
def api_save_paths():
    data = request.get_json() or {}
    fields = ('wechat_data', 'qq_data', 'moect_mcp', 'moect_export', 'qce_dir', 'qce_token')
    changes = {key: data[key] or '' for key in fields if key in data}
    if 'qce_port' in data:
        try:
            port = int(str(data['qce_port']))
            if not 1 <= port <= 65535:
                raise ValueError
        except (TypeError, ValueError):
            return jsonify(status='error', message='QCE 端口范围为 1–65535'), 400
        changes['qce_port'] = port
    if changes:
        try:
            config.save_config({'paths': changes})
        except OSError as exc:
            return jsonify(status='error', message=f'无法保存配置文件，请检查写入权限。{exc}'), 500
        bump_cache_epoch()
    return jsonify({'status': 'success', 'message': '路径配置已保存', 'paths': app_config_payload()['paths']})


# ------------------------------------------------------------------ 第三方导出工具集成（Moect / QCE）
@app.route('/api/integrations/status')
def api_integrations_status():
    """返回 Moect 与 QCE 的第三方元数据、安装/配置状态与问题提示。"""
    return jsonify(integration_status())


@app.route('/api/integrations/detect', methods=['POST'])
def api_integrations_detect():
    """重新扫描 Moect / QCE 安装位置；默认把检测结果填入当前为空的配置项或修正失效路径。"""
    data = request.get_json(silent=True) or {}
    platforms = data.get('platforms')
    if not platforms:
        single = data.get('platform')
        platforms = [single] if single else None
    apply = bool(data.get('apply', True))
    overwrite = bool(data.get('overwrite', False))
    try:
        result = detect_and_apply(platforms=platforms, apply=apply, overwrite=overwrite)
    except OSError as exc:
        return jsonify(status='error', message=f'检测或保存配置失败。{exc}'), 500
    if result.get('changed'):
        bump_cache_epoch()
    result['paths'] = app_config_payload()['paths']
    return jsonify(result)


@app.route('/api/integrations/test', methods=['POST'])
def api_integrations_test():
    """测试与 Moect MCP / QCE 本机服务的连通性。"""
    data = request.get_json(silent=True) or {}
    result = test_integration(data.get('platform') or '')
    return jsonify(result)


@app.route('/api/ai/config', methods=['GET'])
def api_get_ai_config():
    cfg = AIConfigManager.load_config()
    masked = dict(cfg)
    key = cfg.get('api_key') or ''
    masked['api_key_masked'] = (key[:6] + '****' + key[-4:]) if len(key) > 12 else ('已配置' if key else '')
    masked['has_api_key'] = bool(key)
    masked.pop('api_key', None)
    return jsonify({'status': 'success', 'config': masked})


@app.route('/api/ai/config', methods=['POST'])
def api_save_ai_config():
    data = request.get_json() or {}
    current = AIConfigManager.load_config()
    api_key = (data.get('api_key') or '').strip() or current.get('api_key', '')
    ok = AIConfigManager.save_config(
        api_key=api_key,
        model=(data.get('model') or current.get('model') or 'qwen/qwen3.5-397b-a17b').strip(),
        base_url=(data.get('base_url') or current.get('base_url') or 'https://integrate.api.nvidia.com').strip()
    )
    return jsonify({'status': 'success' if ok else 'error', 'message': 'AI 配置已保存' if ok else '保存失败'})


def _start_task(task_id, run):
    with global_progress_lock:
        global_progress[task_id] = {'status': 'running', 'message': '正在准备', 'percentage': 0}
        finished = [k for k, v in global_progress.items() if v['status'] in ('completed', 'error')]
        for key in finished[:-100]:
            del global_progress[key]
    threading.Thread(target=run, daemon=True).start()


def start_import_task(platform, folder_path):
    task_id = f"{platform}_import_{uuid4().hex}"

    def progress_callback(message, percentage, total_files):
        with global_progress_lock:
            global_progress[task_id] = {'status': 'running', 'message': message, 'percentage': percentage or 0, 'total_files': total_files}
        import_logger.log_import_progress(task_id, message, percentage)

    def run():
        try:
            parser = QQParser() if platform == 'qq' else WeChatParser()
            import_logger.log_import_start(task_id, platform.upper(), folder_path)
            start_time = time.time()
            results = parser.parse_qq_folder(folder_path, progress_callback) if platform == 'qq' else parser.parse_wechat_folder(folder_path, progress_callback)
            if not results:
                raise ValueError('目录中没有找到可导入的聊天记录 JSON 文件')
            duration = time.time() - start_time
            successful = [r for r in results if r.get('status') == 'success']
            failed = [r for r in results if r.get('status') == 'error']
            if not successful:
                raise ValueError(f"没有成功导入的文件，请检查格式。{results[0].get('error') or ''}")
            total_messages = sum(r.get('messages_imported', 0) for r in successful)
            for error in failed:
                import_logger.log_import_error(task_id, f"{error.get('filename')}: {error.get('error')}")
            stats = {'duration': duration, 'imported_files': len(successful), 'failed_files': len(failed), 'total_messages': total_messages, 'average_speed': total_messages / duration if duration > 0 else 0}
            bump_cache_epoch()
            with global_progress_lock:
                global_progress[task_id] = {'status': 'completed', 'message': f'{platform}数据导入完成', **stats}
            import_logger.log_import_completion(task_id, stats)
        except Exception as exc:
            with global_progress_lock:
                global_progress[task_id] = {'status': 'error', 'message': str(exc)}
            import_logger.log_import_error(task_id, str(exc))
        finally:
            import_logger.close_task(task_id)

    _start_task(task_id, run)
    return task_id


@app.route('/api/import/qq', methods=['POST'])
def api_import_qq():
    data = request.get_json() or {}
    folder_path = data.get('folder_path', '')
    if not folder_path or not os.path.isdir(folder_path):
        return jsonify({'status': 'error', 'message': '文件夹路径不存在'}), 400
    return jsonify({'status': 'started', 'task_id': start_import_task('qq', folder_path)})


@app.route('/api/import/wechat', methods=['POST'])
def api_import_wechat():
    data = request.get_json() or {}
    folder_path = data.get('folder_path', '')
    if not folder_path or not os.path.isdir(folder_path):
        return jsonify({'status': 'error', 'message': '文件夹路径不存在'}), 400
    return jsonify({'status': 'started', 'task_id': start_import_task('wechat', folder_path)})


@app.route('/api/moect/status')
def api_moect_status():
    """Moect 集成状态：MCP 可用性、快照信息、导出目录候选、本地微信数据量。"""
    configured = config.get('paths.moect_mcp', '') or None
    info = probe_status(configured)
    export_root = config.get('paths.moect_export', '') or info.get('export_dir') or ''
    info['export_root'] = export_root
    try:
        info['exports'] = list_export_candidates(export_root)
    except Exception as exc:  # noqa: BLE001
        info['exports'] = []
        info['exports_error'] = str(exc)
    try:
        def _local_wx():
            with closing(db_connect()) as conn:
                return {
                    'wechat_messages': conn.execute("SELECT COUNT(*) FROM chat_messages WHERE platform='wechat'").fetchone()[0],
                    'wechat_sessions': conn.execute("SELECT COUNT(*) FROM users WHERE platform='wechat'").fetchone()[0],
                }
        info['local'] = cached_value('moect_local_wx', 30, _local_wx)
    except Exception as exc:  # noqa: BLE001
        info['local'] = {'wechat_messages': 0, 'wechat_sessions': 0, 'error': str(exc)}
    return jsonify(info)


@app.route('/api/moect/conversations')
def api_moect_conversations():
    """列出 Moect 快照中的会话，并附带本地已导入消息数。"""
    configured = config.get('paths.moect_mcp', '') or None
    query = request.args.get('query', '')
    include_official = bool(request.args.get('include_official'))

    def _load_snapshot():
        with MoectMCPClient(configured, timeout=60) as client:
            snapshot_status = client.history_status()
            snapshot_convs = list(client.all_conversations(query=query))
        if not include_official:
            from parsers.moect_dedup import is_official_or_system_session
            snapshot_convs = [
                c for c in snapshot_convs
                if not is_official_or_system_session(c.get('session_id'), c.get('category'))
            ]
        return snapshot_status, snapshot_convs

    try:
        # MCP 分页列出 185 个会话约需 1.5s，短缓存避免每次刷新都重新拉起 MCP 进程
        status, conversations = cached_value(
            f'moect_convs_{query}_{int(include_official)}', 15, _load_snapshot
        )
    except Exception as exc:  # noqa: BLE001
        return jsonify({'status': 'error', 'message': str(exc)}), 500

    try:
        def _local_wechat_map():
            with closing(db_connect()) as conn:
                # 分开聚合再映射，避免 users × chat_messages 大表关联
                aggregates = conn.execute('''
                    SELECT user_id, COUNT(*), MAX(timestamp)
                    FROM chat_messages WHERE platform = 'wechat'
                    GROUP BY user_id
                ''').fetchall()
                identifiers = dict(conn.execute(
                    "SELECT id, identifier FROM users WHERE platform = 'wechat'"
                ).fetchall())
            local_map = {}
            for user_id, count, last in aggregates:
                identifier = identifiers.get(user_id)
                if identifier:
                    local_map[identifier] = {'messages': count, 'last': last}
            return local_map
        local = cached_value('moect_local_wechat_map', 20, _local_wechat_map)
    except Exception:  # noqa: BLE001
        local = {}

    conversations = [dict(item) for item in conversations]
    for item in conversations:
        info = local.get(item['session_id']) or {}
        item['local_messages'] = info.get('messages', 0)
        item['local_last'] = info.get('last')
    return jsonify({'status': 'success', 'snapshot': status, 'conversations': conversations})


@app.route('/api/moect/sync', methods=['POST'])
def api_moect_sync():
    """通过 Moect MCP 直接同步快照中的会话（无需导出）。"""
    data = request.get_json() or {}
    session_ids = data.get('session_ids') or None
    incremental = bool(data.get('incremental', True))
    task_id = f"moect_sync_{uuid4().hex}"

    def progress_callback(message, percentage, total_files):
        with global_progress_lock:
            global_progress[task_id] = {'status': 'running', 'message': message, 'percentage': percentage or 0, 'total_files': total_files}

    def run():
        try:
            engine = MoectSyncEngine(config.get('paths.moect_mcp', '') or None)
            stats = engine.sync(session_ids=session_ids, incremental=incremental,
                                workers=int(data.get('workers', 12)), progress_callback=progress_callback)
            with global_progress_lock:
                global_progress[task_id] = {
                    'status': 'completed',
                    'message': f'同步完成：{stats["sessions_done"]}/{stats["sessions_total"]} 个会话，写入 {stats["messages_imported"]} 条',
                    'percentage': 100,
                    'total_messages': stats['messages_imported'],
                    'duplicated': stats['messages_duplicated'],
                    'errors': stats['errors'],
                }
            import_logger.log_system_event('Moect 同步', f'会话 {stats["sessions_done"]} 个，写入 {stats["messages_imported"]} 条')
            bump_cache_epoch()
        except Exception as exc:  # noqa: BLE001
            with global_progress_lock:
                global_progress[task_id] = {'status': 'error', 'message': str(exc)}

    _start_task(task_id, run)
    return jsonify({'status': 'started', 'task_id': task_id})


@app.route('/api/moect/refresh', methods=['POST'])
def api_moect_refresh():
    """请求 Moect 刷新快照（桌面连接需在 Moect 窗口中确认）。"""
    data = request.get_json() or {}
    configured = config.get('paths.moect_mcp', '') or None
    try:
        with MoectMCPClient(configured, timeout=60) as client:
            status = client.history_status()
            result = client.refresh_history(status.get('revision'), timeout=int(data.get('timeout', 45)))
        return jsonify({'status': 'success', 'result': result})
    except Exception as exc:  # noqa: BLE001
        return jsonify({'status': 'error', 'message': str(exc)}), 500


@app.route('/api/moect/export-folders')
def api_moect_export_folders():
    """扫描 Moect 导出目录，返回可导入的导出批次。"""
    root = request.args.get('root') or config.get('paths.moect_export', '') or ''
    return jsonify({'status': 'success', 'root': root, 'folders': list_export_candidates(root)})


@app.route('/api/import/progress/<task_id>')
def api_import_progress(task_id):
    with global_progress_lock:
        return jsonify(global_progress.get(task_id, {}))


@app.route('/api/import/history')
def api_import_history():
    try:
        def _build():
            with closing(db_connect()) as conn:
                rows = conn.execute('''
                    SELECT import_time, platform, file_name, message_count, status
                    FROM import_history
                    ORDER BY import_time DESC
                    LIMIT 200
                ''').fetchall()
                user_rows = conn.execute(
                    "SELECT platform, identifier, real_name FROM users WHERE platform IN ('qq', 'wechat')"
                ).fetchall()
            # 在 Python 中匹配最近 200 条历史，避免 200 × 全表 LIKE 大表连接
            result = []
            for r in rows:
                fname = r[2] or ''
                matched = None
                for plat, ident, rname in user_rows:
                    if plat == r[1] and ident and str(ident) in fname:
                        matched = rname
                        break
                is_direct = fname.startswith('QCE直连_') or fname.startswith('Moect')
                is_group = ('group' in fname.lower()) or is_direct and '群' in fname
                result.append({
                    'import_time': r[0], 'platform': r[1], 'file_name': r[2], 'message_count': r[3], 'status': r[4],
                    'recognized_nickname': matched or '未知', 'duration_seconds': None, 'average_speed': None,
                    'is_group_chat': is_group, 'group_name': fname if is_group else None
                })
            return result
        return jsonify(cached_value('import_history', 30, _build))
    except Exception as exc:
        return jsonify({'error': str(exc)}), 500


@app.route('/api/stats/basic')
def api_basic_stats():
    try:
        def _build():
            with closing(db_connect()) as conn:
                total_messages, text_messages = conn.execute(
                    "SELECT COUNT(*), SUM(CASE WHEN message_type = 'text' OR message_type IS NULL THEN 1 ELSE 0 END) "
                    "FROM chat_messages INDEXED BY idx_messages_type_only"
                ).fetchone()
                total_users = conn.execute(
                    'SELECT COUNT(*) FROM (SELECT 1 FROM chat_messages GROUP BY user_id)'
                ).fetchone()[0]
                active_days = conn.execute(
                    'SELECT COUNT(DISTINCT substr(timestamp, 1, 10)) FROM chat_messages'
                ).fetchone()[0]
                first_date, last_date = conn.execute(
                    "SELECT (SELECT substr(MIN(timestamp),1,10) FROM chat_messages), "
                    "(SELECT substr(MAX(timestamp),1,10) FROM chat_messages)"
                ).fetchone()
            return {
                'total_messages': total_messages or 0, 'total_users': total_users or 0,
                'active_days': active_days or 0, 'text_messages': int(text_messages or 0),
                'first_date': first_date, 'last_date': last_date,
            }
        return jsonify(cached_value('stats_basic', 300, _build))
    except Exception as exc:
        return jsonify({'error': str(exc)}), 500


@app.route('/api/stats/ranking')
def api_stats_ranking():
    try:
        limit = max(1, min(int(request.args.get('limit', 20)), 500))

        def _build():
            with closing(db_connect()) as conn:
                # 同一人跨平台账号（QQ+微信）先归并，再按「人」累计消息量与活跃天数
                identity = load_person_identity(conn)
                display = identity.display_by_uid
                rows = conn.execute('''
                    SELECT user_id, platform, COUNT(*) AS cnt,
                           COUNT(DISTINCT substr(timestamp, 1, 10)) AS days
                    FROM chat_messages
                    GROUP BY user_id
                ''').fetchall()
                people = {}
                for uid, platform, cnt, days in rows:
                    known = uid in display
                    name = display.get(uid) or '未知用户'
                    # 群聊是会话不是“人”：同名群不跨平台合并；联系人按归并后的展示名合并
                    if uid in identity.group_uids:
                        key = ('g', uid)
                    elif known:
                        key = ('p', name)
                    else:
                        key = ('u', uid)
                    person = people.get(key)
                    if person is None:
                        person = people[key] = {'name': name, 'uids': [], 'count': 0, 'platforms': {}, 'days_by_uid': {}}
                    person['count'] += cnt or 0
                    plat = platform or 'unknown'
                    person['platforms'][plat] = person['platforms'].get(plat, 0) + (cnt or 0)
                    person['uids'].append(uid)
                    person['days_by_uid'][uid] = days or 0
                ranked = sorted(people.items(), key=lambda kv: (-kv[1]['count'], str(kv[1]['name'])))[:limit]
                result = []
                for idx, (_key, person) in enumerate(ranked, 1):
                    name = person['name']
                    uids = person['uids']
                    if len(uids) > 1:
                        marks = ','.join('?' * len(uids))
                        days = conn.execute(
                            f'SELECT COUNT(DISTINCT substr(timestamp, 1, 10)) FROM chat_messages '
                            f'WHERE user_id IN ({marks})', uids
                        ).fetchone()[0] or 0
                    else:
                        days = person['days_by_uid'].get(uids[0], 0) or 0
                    primary = max(person['platforms'].items(), key=lambda kv: (kv[1], kv[0]))[0]
                    result.append({
                        'rank': idx,
                        'real_name': name,
                        'message_count': person['count'],
                        'active_days': days,
                        'avg_messages_per_day': round(person['count'] / (days or 1), 2),
                        'primary_platform': primary or 'unknown',
                        'platforms': '+'.join(sorted(person['platforms'].keys())),
                    })
                return result
        return jsonify(cached_value(f'stats_ranking_{limit}_v2', 120, _build))
    except Exception as exc:
        return jsonify({'error': str(exc)}), 500


@app.route('/api/stats/type-distribution')
def api_type_distribution():
    try:
        def _build():
            with closing(db_connect()) as conn:
                rows = conn.execute(
                    "SELECT COALESCE(message_type, 'text') AS t, COUNT(*) FROM chat_messages GROUP BY t ORDER BY COUNT(*) DESC"
                ).fetchall()
            return [{'type': r[0], 'count': r[1]} for r in rows]
        return jsonify(cached_value('type_dist', 300, _build))
    except Exception as exc:
        return jsonify({'error': str(exc)}), 500


@app.route('/api/stats/platform-distribution')
def api_platform_distribution():
    try:
        def _build():
            with closing(db_connect()) as conn:
                rows = conn.execute(
                    'SELECT platform, COUNT(*) FROM chat_messages GROUP BY platform ORDER BY COUNT(*) DESC'
                ).fetchall()
            return [{'platform': r[0], 'count': r[1]} for r in rows]
        return jsonify(cached_value('plat_dist', 300, _build))
    except Exception as exc:
        return jsonify({'error': str(exc)}), 500


@app.route('/api/stats/hourly-pattern')
def api_hourly_pattern():
    try:
        def _build():
            with closing(db_connect()) as conn:
                rows = conn.execute(
                    'SELECT CAST(substr(timestamp, 12, 2) AS INTEGER) AS hour, COUNT(*) '
                    'FROM chat_messages INDEXED BY idx_messages_hour_expr '
                    'GROUP BY hour ORDER BY hour'
                ).fetchall()
            data = {hour: 0 for hour in range(24)}
            for hour, count in rows:
                if hour is not None and 0 <= int(hour) < 24:
                    data[int(hour)] = count
            return [{'hour': h, 'message_count': c} for h, c in data.items()]
        return jsonify(cached_value('hourly_pattern', 300, _build))
    except Exception as exc:
        return jsonify({'error': str(exc)}), 500


@app.route('/api/stats/weekly-pattern')
def api_weekly_pattern():
    try:
        def _build():
            with closing(db_connect()) as conn:
                rows = conn.execute(
                    "SELECT CAST(strftime('%w', timestamp) AS INTEGER) AS weekday, COUNT(*) "
                    "FROM chat_messages INDEXED BY idx_messages_weekday_cov GROUP BY weekday"
                ).fetchall()
            names = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']
            data = {i: 0 for i in range(7)}
            for weekday, count in rows:
                if weekday is not None and 0 <= int(weekday) < 7:
                    data[int(weekday)] = count
            return [{'weekday_name': names[i], 'message_count': data[i]} for i in range(7)]
        return jsonify(cached_value('weekly_pattern', 300, _build))
    except Exception as exc:
        return jsonify({'error': str(exc)}), 500


@app.route('/api/stats/keywords')
def api_keywords():
    try:
        method = request.args.get('method', 'jieba')
        limit = int(request.args.get('limit', 50))

        def _build():
            analyzer = ChatStatisticsAnalyzer()
            return analyzer.get_keywords_analysis(method=method, top_n=limit)
        return jsonify(cached_value(f'kw_{method}_{limit}', 600, _build))
    except Exception as exc:
        return jsonify({'error': str(exc)}), 500


@app.route('/api/stats/annual')
def api_annual_stats():
    try:
        year_int = int(request.args.get('year', datetime.now().year))
        year = str(year_int)

        def _build():
            start = f'{year}-01-01'
            end = f'{year_int + 1}-01-01'
            with closing(db_connect()) as conn:
                # 单次范围扫描（走 idx_messages_ts_user 覆盖索引）同时算出 4 个指标和月度分布
                rows = conn.execute(
                    "SELECT substr(timestamp, 6, 2) AS mon, COUNT(*), COUNT(DISTINCT user_id) "
                    "FROM chat_messages WHERE timestamp >= ? AND timestamp < ? "
                    "GROUP BY mon ORDER BY mon",
                    (start, end)
                ).fetchall()
                active_days = conn.execute(
                    'SELECT COUNT(DISTINCT substr(timestamp, 1, 10)) FROM chat_messages '
                    'WHERE timestamp >= ? AND timestamp < ?',
                    (start, end)
                ).fetchone()[0]
            total_messages = sum(r[1] for r in rows)
            # 跨月去重活跃用户另算一次（仅当年索引范围，毫秒级）
            with closing(db_connect()) as conn:
                active_users = conn.execute(
                    'SELECT COUNT(DISTINCT user_id) FROM chat_messages WHERE timestamp >= ? AND timestamp < ?',
                    (start, end)
                ).fetchone()[0]
            monthly = [{'month': r[0], 'message_count': r[1]} for r in rows if r[0]]
            return {
                'year': year, 'total_messages': total_messages, 'active_users': active_users or 0,
                'active_days': active_days or 0, 'monthly_distribution': monthly,
            }
        return jsonify(cached_value(f'annual_{year}', 600, _build))
    except Exception as exc:
        return jsonify({'error': str(exc)}), 500


@app.route('/api/stats/generate', methods=['POST'])
def api_generate_statistics():
    try:
        data = request.get_json() or {}
        start_date = data.get('start_date')
        end_date = data.get('end_date')
        use_ai = data.get('use_ai', False)
        task_id = f"stats_report_{uuid4().hex}"

        def run():
            try:
                analyzer = ChatStatisticsAnalyzer()
                report = analyzer.generate_comprehensive_report(start_date, end_date)
                if use_ai:
                    ai_config = AIConfigManager.load_config()
                    if ai_config.get('api_key'):
                        report['ai_status'] = 'AI配置可用，可在报告中心启用深度分析'
                with global_progress_lock:
                    global_progress[task_id] = {'status': 'completed', 'message': '统计报告生成完成', 'report': report}
            except Exception as exc:
                with global_progress_lock:
                    global_progress[task_id] = {'status': 'error', 'message': str(exc)}

        _start_task(task_id, run)
        return jsonify({'status': 'started', 'task_id': task_id})
    except Exception as exc:
        return jsonify({'status': 'error', 'message': str(exc)}), 500


@app.route('/api/parse/qq-remark', methods=['POST'])
def api_parse_qq_remark():
    try:
        remark = (request.get_json() or {}).get('remark', '')
        if not remark:
            return jsonify({'status': 'error', 'message': '备注名不能为空'}), 400
        return jsonify({'status': 'success', 'result': QQRemarkParser().parse_qq_remark(remark)})
    except Exception as exc:
        return jsonify({'status': 'error', 'message': str(exc)}), 500


@app.route('/api/duo/candidates')
def api_get_duo_candidates():
    try:
        cands = cached_value('duo_contacts_v2', 120, lambda: DuoReportGenerator().get_duo_candidates())
        return jsonify({'status': 'success', 'candidates': cands})
    except Exception as exc:
        return jsonify({'status': 'error', 'message': str(exc)}), 500


@app.before_request
def _validate_report_dates():
    if request.method != 'POST' or request.endpoint not in {
        'api_generate_report', 'api_generate_duo_report', 'api_generate_group_report'
    }:
        return
    data = request.get_json(silent=True)
    if isinstance(data, dict):
        start, end = data.get('start_date'), data.get('end_date')
        if not start and not end and request.endpoint == 'api_generate_duo_report':
            return
        try:
            if (datetime.strptime(start, '%Y-%m-%d') <= datetime.strptime(end, '%Y-%m-%d')
                    and len(start) == len(end) == 10 and end < '9999-12-31'):
                return
        except (ValueError, TypeError):
            pass
    msg = '请填写有效日期，开始日期不能晚于结束日期'
    return jsonify(status='error', message=msg, error=msg), 400


def _run_report_job_in_background(task_type, params, job, task_label):
    """把耗时的群聊/双人报告生成放到后台线程，返回 task_id。

    job(progress) 成功时返回 report_id，业务失败时抛异常；
    进度通过 ProgressTracker 暴露给前端轮询 /api/reports/progress/<task_id>。
    """
    tracker = get_global_progress_tracker()
    task_id = tracker.create_task(task_type, params)
    tracker.update(task_id, 1, f'正在准备{task_label}生成任务...')

    def _progress(percent, message):
        tracker.update(task_id, percent, message)

    def _runner():
        try:
            report_id = job(_progress)
            tracker.update(task_id, 99, f'{task_label}已保存，正在完成收尾...')
            tracker.complete(task_id, report_id)
        except ValueError as exc:
            tracker.fail(task_id, str(exc))
        except Exception as exc:
            app.logger.error(f'{task_label}生成失败: {exc}', exc_info=True)
            tracker.fail(task_id, str(exc))

    threading.Thread(target=_runner, daemon=True, name=f'{task_type}-report').start()
    return task_id


@app.route('/api/duo/report', methods=['POST'])
def api_generate_duo_report():
    try:
        data = request.get_json() or {}
        contact_id = data.get('contact_id') or data.get('user2_id') or data.get('user1_id')
        if not contact_id:
            return jsonify({'status': 'error', 'message': '请选择要对比的联系人'}), 400
        try:
            contact_id = int(contact_id)
        except (TypeError, ValueError):
            return jsonify({'status': 'error', 'message': '联系人参数无效'}), 400
        use_ai = bool(data.get('use_ai') or data.get('enable_ai'))
        if data.get('async'):
            def _job(progress):
                report = DuoReportGenerator().generate_duo_report(
                    contact_id=contact_id,
                    start_date=data.get('start_date'),
                    end_date=data.get('end_date'),
                    use_ai=use_ai,
                    progress_callback=progress,
                )
                if 'error' in report:
                    raise ValueError(report['error'])
                report = clean_report_wordclouds(normalize_report_avatars(report))
                report['report_type'] = 'duo'
                return get_global_report_storage().save_report(report, {
                    'type': 'duo',
                    'start_date': data.get('start_date') or '2000-01-01',
                    'end_date': data.get('end_date') or datetime.now().strftime('%Y-%m-%d'),
                    'enable_ai': use_ai,
                })
            task_id = _run_report_job_in_background('duo', {
                'contact_id': contact_id,
                'start_date': data.get('start_date'),
                'end_date': data.get('end_date'),
                'use_ai': use_ai,
            }, _job, '双人报告')
            return jsonify({'status': 'started', 'task_id': task_id})
        report = DuoReportGenerator().generate_duo_report(
            contact_id=contact_id,
            start_date=data.get('start_date'),
            end_date=data.get('end_date'),
            use_ai=use_ai,
        )
        if 'error' in report:
            return jsonify({'status': 'error', 'message': report['error']}), 400
        report = clean_report_wordclouds(normalize_report_avatars(report))
        report['report_type'] = 'duo'
        # 持久化存储并用短 ID 打开：避免巨型 URL（414 Request-URI Too Large），同时让双人报告进入历史列表
        report_id = get_global_report_storage().save_report(report, {
            'type': 'duo',
            'start_date': data.get('start_date') or '2000-01-01',
            'end_date': data.get('end_date') or datetime.now().strftime('%Y-%m-%d'),
            'enable_ai': use_ai,
        })
        return jsonify({'status': 'success', 'report_id': report_id, 'report': report})
    except Exception as exc:
        return jsonify({'status': 'error', 'message': str(exc)}), 500


@app.route('/api/group/candidates')
def api_get_group_candidates():
    try:
        s = (request.args.get('start_date') or '').strip()
        e = (request.args.get('end_date') or '').strip()
        key = f'group_cands_v2_{s}_{e}'
        cands = cached_value(key, 60, lambda: GroupReportGenerator().get_group_candidates(s or None, e or None))
        return jsonify({'status': 'success', 'candidates': cands})
    except Exception as exc:
        return jsonify({'status': 'error', 'message': str(exc)}), 500


@app.route('/api/group/report', methods=['POST'])
def api_generate_group_report():
    try:
        data = request.get_json() or {}
        # 支持单群（group_user_id）与多群合并（group_user_ids 数组：当作一个虚拟群统计）
        raw_ids = data.get('group_user_ids')
        if raw_ids is None and data.get('group_user_id') is not None:
            raw_ids = [data.get('group_user_id')]
        elif raw_ids is None and data.get('user_id') is not None:
            raw_ids = [data.get('user_id')]
        if not isinstance(raw_ids, (list, tuple)):
            raw_ids = [raw_ids] if raw_ids not in (None, '') else []
        group_user_ids = []
        for x in raw_ids:
            try:
                v = int(x)
            except (TypeError, ValueError):
                continue
            if v not in group_user_ids:
                group_user_ids.append(v)
        if not group_user_ids:
            return jsonify({'status': 'error', 'message': '请选择要生成报告的群聊'}), 400
        if len(group_user_ids) > 20:
            return jsonify({'status': 'error', 'message': '一次最多合并 20 个群聊，请减少所选群数量'}), 400
        try:
            ranking_limit = max(5, min(int(data.get('ranking_limit') or 20), 50))
        except (TypeError, ValueError):
            ranking_limit = 20
        start_date = (data.get('start_date') or '').strip()
        end_date = (data.get('end_date') or '').strip()
        if not start_date or not end_date:
            return jsonify({'status': 'error', 'message': '请指定开始与结束日期'}), 400
        if data.get('async'):
            def _job(progress):
                report = GroupReportGenerator().generate_group_report(
                    group_user_id=group_user_ids[0],
                    group_user_ids=group_user_ids,
                    start_date=start_date,
                    end_date=end_date,
                    ranking_limit=ranking_limit,
                    progress_callback=progress,
                )
                if 'error' in report:
                    raise ValueError(report['error'])
                report = normalize_report_avatars(report)
                report['report_type'] = 'group'
                return get_global_report_storage().save_report(report, {
                    'type': 'group',
                    'start_date': report.get('start_date') or start_date,
                    'end_date': report.get('end_date') or end_date,
                    'enable_ai': False,
                })
            task_id = _run_report_job_in_background('group', {
                'group_user_ids': group_user_ids,
                'start_date': start_date,
                'end_date': end_date,
                'ranking_limit': ranking_limit,
            }, _job, '群聊年度报告')
            return jsonify({'status': 'started', 'task_id': task_id})
        report = GroupReportGenerator().generate_group_report(
            group_user_id=group_user_ids[0],
            group_user_ids=group_user_ids,
            start_date=start_date,
            end_date=end_date,
            ranking_limit=ranking_limit,
        )
        if 'error' in report:
            return jsonify({'status': 'error', 'message': report['error']}), 400
        report = normalize_report_avatars(report)
        report['report_type'] = 'group'
        report_id = get_global_report_storage().save_report(report, {
            'type': 'group',
            'start_date': report.get('start_date') or start_date,
            'end_date': report.get('end_date') or end_date,
            'enable_ai': False,
        })
        return jsonify({'status': 'success', 'report_id': report_id, 'report': report})
    except Exception as exc:
        logger_err = str(exc)
        app.logger.error(f'群聊年度报告生成失败: {logger_err}', exc_info=True)
        return jsonify({'status': 'error', 'message': logger_err}), 500


@app.route('/api/group/report/export-images', methods=['POST'])
def api_group_report_export_images():
    """把前端绘制好的群年报长图（base64）由 Python 直接写入本地导出目录，方便直接发群。"""
    try:
        data = request.get_json(silent=True) or {}
        files = data.get('files') or []
        if not isinstance(files, list) or not files:
            return jsonify({'status': 'error', 'message': '没有可保存的图片数据'}), 400

        group_name = _safe_export_part(data.get('group_name') or '群聊', '群聊')
        start_date = _safe_export_part(data.get('start_date') or '', '')
        end_date = _safe_export_part(data.get('end_date') or '', '')
        folder_name = f'{group_name}_{start_date}_{end_date}' if start_date and end_date else f'{group_name}_{datetime.now().strftime("%Y%m%d_%H%M%S")}'
        out_dir, saved = _write_export_images('群聊年报', folder_name, files, clean=True)
        if not saved:
            return jsonify({'status': 'error', 'message': '图片数据无效，未写入任何文件'}), 400
        return jsonify({'status': 'success', 'dir': str(out_dir), 'files': saved, 'count': len(saved)})
    except ValueError as exc:
        return jsonify({'status': 'error', 'message': str(exc), 'error': str(exc)}), 400
    except Exception as exc:
        return jsonify({'status': 'error', 'message': str(exc)}), 500


@app.route('/api/personal/report/export-images', methods=['POST'])
def api_personal_report_export_images():
    """个人/双人报告图片直接写入本地 导出图片/个人年报/<昵称>_<起>_<止>/（支持分批写入）。"""
    try:
        data = request.get_json(silent=True) or {}
        files = data.get('files') or []
        if not isinstance(files, list) or not files:
            return jsonify({'status': 'error', 'message': '没有可保存的图片数据'}), 400

        folder_name = str(data.get('folder_name') or '').strip()
        if not folder_name:
            owner_label = _safe_export_part(data.get('owner_label') or '我的聊天年报', '我的聊天年报')
            start_date = _safe_export_part(data.get('start_date') or '', '')
            end_date = _safe_export_part(data.get('end_date') or '', '')
            folder_name = f'{owner_label}_{start_date}_{end_date}' if start_date and end_date else f'{owner_label}_{datetime.now().strftime("%Y%m%d_%H%M%S")}'
        clean = data.get('clean', True) is not False
        out_dir, saved = _write_export_images('个人年报', folder_name, files, clean=clean)
        if not saved:
            return jsonify({'status': 'error', 'message': '图片数据无效，未写入任何文件'}), 400
        return jsonify({
            'status': 'success',
            'dir': str(out_dir),
            'folder_name': out_dir.name,
            'files': saved,
            'count': len(saved),
        })
    except ValueError as exc:
        return jsonify({'status': 'error', 'message': str(exc), 'error': str(exc)}), 400
    except Exception as exc:
        return jsonify({'status': 'error', 'message': str(exc)}), 500


@app.route('/api/group/report/open-export-folder', methods=['POST'])
def api_group_report_open_export_folder():
    """在资源管理器中打开年报导出目录（仅允许打开 导出图片/群聊年报 或 导出图片/个人年报 下的目录）。"""
    try:
        data = request.get_json(silent=True) or {}
        allowed_roots = [
            _export_images_root('群聊年报').resolve(),
            _export_images_root('个人年报').resolve(),
        ]
        p = Path(str(data.get('dir') or '')).resolve()
        if not any(p == root or root in p.parents for root in allowed_roots):
            return jsonify({'status': 'error', 'message': '目录不允许打开'}), 400
        if not p.is_dir():
            return jsonify({'status': 'error', 'message': '目录不存在'}), 404
        if os.name == 'nt':
            os.startfile(str(p))  # noqa: S606
        return jsonify({'status': 'success', 'dir': str(p)})
    except Exception as exc:
        return jsonify({'status': 'error', 'message': str(exc)}), 500


@app.route('/api/group-member-avatar/<token>')
def api_group_member_avatar(token):
    try:
        data, mime, is_real = get_group_member_avatar(token)
        resp = Response(data, mimetype=mime)
        resp.headers['Cache-Control'] = 'private, max-age=86400' if is_real else 'private, max-age=300'
        return resp
    except Exception:
        return '', 204


@app.route('/api/users')
def api_get_users():
    try:
        def _build():
            with closing(db_connect()) as conn:
                agg_rows = conn.execute(
                    "SELECT user_id, COUNT(*), MAX(CASE WHEN chat_type = 'group' THEN 1 ELSE 0 END) "
                    "FROM chat_messages GROUP BY user_id"
                ).fetchall()
                agg_map = {r[0]: (r[1], r[2]) for r in agg_rows}
                users = conn.execute(
                    'SELECT id, platform, identifier, real_name, nickname, avatar_url FROM users'
                ).fetchall()
            result = []
            for uid, platform, identifier, real_name, nickname, avatar in users:
                msg_count, has_group = agg_map.get(uid, (0, 0))
                names = f"{nickname or ''} {real_name or ''}".lower()
                is_group = bool(has_group) or ('群' in names) or ('group' in names)
                # 统一走本地头像服务：服务端下载/提取并缓存，避免防盗链、base64 膨胀与本地路径失效
                result.append({
                    'id': uid, 'platform': platform, 'identifier': identifier,
                    'real_name': real_name, 'nickname': nickname,
                    'avatar_url': normalize_avatar_ref(uid), 'avatar_kind': 'proxy',
                    'message_count': msg_count or 0, 'is_group_chat': is_group,
                })
            result.sort(key=lambda x: (-x['message_count'], x['platform'] or '', x['identifier'] or ''))
            return result
        return jsonify(cached_value('users_list', 60, _build))
    except Exception as exc:
        return jsonify({'error': str(exc)}), 500


@app.route('/api/users/<int:user_id>/avatar')
def api_user_avatar(user_id):
    try:
        data, mime, is_real = get_user_avatar(user_id)
        resp = Response(data, mimetype=mime)
        resp.headers['Cache-Control'] = 'private, max-age=86400' if is_real else 'private, max-age=300'
        return resp
    except Exception:
        return '', 204


@app.route('/api/users/<int:user_id>', methods=['PUT'])
def api_update_user(user_id):
    try:
        real_name = (request.get_json() or {}).get('real_name')
        if not real_name:
            return jsonify({'status': 'error', 'message': '缺少实名参数'}), 400
        with closing(db_connect()) as conn:
            if not conn.execute('UPDATE users SET real_name = ? WHERE id = ?', (real_name, user_id)).rowcount:
                return jsonify(status='error', message='联系人不存在'), 404
            conn.commit()
        bump_cache_epoch()
        return jsonify({'status': 'success', 'message': '用户信息更新成功'})
    except Exception as exc:
        return jsonify({'status': 'error', 'message': str(exc)}), 500


@app.route('/api/export/candidates')
def api_export_candidates():
    try:
        platform = request.args.get('platform') or None
        min_messages = int(request.args.get('min_messages', ChatJsonExporter.DEFAULT_MIN_MESSAGES))
        candidates = cached_value(
            f'export_cand_{platform}_{min_messages}', 120,
            lambda: ChatJsonExporter().get_export_candidates(platform=platform, min_messages=min_messages)
        )
        return jsonify({'status': 'success', 'count': len(candidates), 'candidates': candidates})
    except Exception as exc:
        return jsonify({'status': 'error', 'message': str(exc)}), 500


@app.route('/api/export/group-candidates')
def api_export_group_candidates():
    try:
        platform = request.args.get('platform') or None
        min_messages = int(request.args.get('min_messages', 1))
        groups = cached_value(
            f'export_groups_{platform}_{min_messages}', 120,
            lambda: ChatJsonExporter().get_group_candidates(platform=platform, min_messages=min_messages)
        )
        return jsonify({'status': 'success', 'count': len(groups), 'groups': groups})
    except Exception as exc:
        return jsonify({'status': 'error', 'message': str(exc)}), 500


def upload_export_files_to_remote(result, data):
    remote = data.get('remote_ai') or {}
    if not remote.get('enabled'):
        return None
    upload_url = (remote.get('url') or '').strip()
    upload_token = (remote.get('token') or '').strip()
    if not upload_url:
        raise ValueError('远程 AI 上传接口不能为空')
    if not upload_token:
        raise ValueError('远程 AI 上传令牌不能为空')

    uploads = []
    files = result.get('files') or ([result] if result.get('file_path') else [])
    for item in files:
        file_path = Path(item.get('file_path') or '')
        if not file_path.is_file():
            uploads.append({'file_name': item.get('file_name'), 'status': 'error', 'message': '导出文件不存在'})
            continue
        raw = file_path.read_bytes()
        compressed = bz2.compress(raw, compresslevel=9)
        chat_type = item.get('type') or ('group' if str(item.get('file_name') or '').startswith('群聊_') else 'private')
        analysis_types = 'group_summaries' if chat_type == 'group' else 'personality_distill,memory_extract'
        safe_upload_name = f'export_{file_path.stat().st_size}_{abs(hash(str(file_path)))}.json.bz2'
        
        # 彻底解决 requests multipart latin-1 编码问题：
        # requests 在处理 files 字典时，如果 value 是 tuple，它会尝试猜测并编码。
        # 如果我们把 original_filename 放在 files 里，即使 encode('utf-8')，requests 内部的 urllib3
        # 在构建 header 时可能还是会因为某些原因（比如 filename 参数）触发 latin-1 错误。
        # 最稳妥的做法是：将所有非 ASCII 文本（如 original_filename）进行 URL 编码（或 Base64），
        # 然后放在普通的 data 字典中发送，服务端接收后再解码。
        
        import urllib.parse
        safe_original_filename = urllib.parse.quote(file_path.name)
        
        # 确保 header 中的 token 也是纯 ASCII，避免 token 中包含特殊字符导致 latin-1 报错
        # 如果用户使用了中文 token，直接 encode ascii 会丢失信息导致验证失败。
        # 因此我们将 token 也进行 URL 编码，并在服务端解码。
        safe_upload_token = urllib.parse.quote(upload_token)
        
        response = requests.post(
            upload_url,
            headers={'X-Upload-Token': safe_upload_token},
            data={
                'chat_type': chat_type,
                'analysis_types': analysis_types,
                'original_filename_b64': safe_original_filename, # 使用 URL 编码传递
            },
            files={
                'file': (safe_upload_name, compressed, 'application/x-bzip2')
            },
            timeout=(30, 180), allow_redirects=False
        )
        try:
            payload = response.json()
        except ValueError:
            payload = {'status': 'error', 'message': response.text[:1000]}
        if not 200 <= response.status_code < 300:
            uploads.append({'file_name': file_path.name, 'status': 'error', 'message': payload.get('message') or response.text[:1000]})
        else:
            uploads.append({'file_name': file_path.name, 'status': 'success', **payload})
    return {
        'upload_url': upload_url,
        'file_count': len(files),
        'uploaded_count': len([item for item in uploads if item.get('status') == 'success']),
        'uploads': uploads,
    }


def start_export_task(data):
    task_id = f"export_json_{uuid4().hex}"
    platform = data.get('platform') or None
    min_messages = int(data.get('min_messages', ChatJsonExporter.DEFAULT_MIN_MESSAGES))
    output_dir = data.get('output_dir') or None
    person_key = data.get('person_key') or None
    export_mode = data.get('export_mode') or 'private'
    group_keys = data.get('group_keys') or []

    def update_progress(done, total, message):
        percentage = int((done / total) * 100) if total else 0
        with global_progress_lock:
            global_progress[task_id] = {'status': 'running', 'message': message, 'percentage': percentage, 'done': done, 'total': total}

    def run():
        try:
            exporter = ChatJsonExporter(export_dir=output_dir)
            update_progress(0, 1, '正在准备导出')
            if export_mode == 'group':
                result = exporter.export_groups(group_keys=group_keys, platform=platform, output_dir=output_dir, progress_callback=update_progress)
            elif person_key:
                result = exporter.export_person(person_key, platform=platform, output_dir=output_dir, min_messages=min_messages)
            else:
                result = exporter.export_all(platform=platform, min_messages=min_messages, output_dir=output_dir, progress_callback=update_progress)
            if (data.get('remote_ai') or {}).get('enabled'):
                update_progress(1, 1, '正在使用 bzip2 压缩并上传到远程 AI 分析服务器')
                result['remote_ai'] = upload_export_files_to_remote(result, data)
            with global_progress_lock:
                global_progress[task_id] = {'status': 'completed', 'message': 'JSON 导出完成', 'percentage': 100, 'result': result}
        except Exception as exc:
            with global_progress_lock:
                global_progress[task_id] = {'status': 'error', 'message': str(exc), 'percentage': 0}

    _start_task(task_id, run)
    return task_id


@app.route('/api/export/json', methods=['POST'])
def api_export_json():
    try:
        task_id = start_export_task(request.get_json() or {})
        return jsonify({'status': 'started', 'task_id': task_id})
    except Exception as exc:
        return jsonify({'status': 'error', 'message': str(exc)}), 500


@app.route('/api/export/progress/<task_id>')
def api_export_progress(task_id):
    with global_progress_lock:
        return jsonify(global_progress.get(task_id, {'status': 'unknown', 'message': '任务不存在', 'percentage': 0}))


@app.route('/api/database/tables')
def api_database_tables():
    try:
        tables = cached_value('db_tables', 60, lambda: DatabaseAdmin().list_tables())
        return jsonify({'status': 'success', 'tables': tables})
    except Exception as exc:
        return jsonify({'status': 'error', 'message': str(exc)}), 500


@app.route('/api/database/<table>/rows/<int:row_id>', methods=['GET'])
def api_database_row_detail(table, row_id):
    try:
        return jsonify({'status': 'success', 'row': DatabaseAdmin().get_row(table, row_id)})
    except Exception as exc:
        return jsonify({'status': 'error', 'message': str(exc)}), 500


@app.route('/api/database/<table>/rows')
def api_database_rows(table):
    try:
        admin = DatabaseAdmin()
        data = admin.query_rows(
            table=table,
            page=int(request.args.get('page', 1)),
            limit=int(request.args.get('limit', 50)),
            search=request.args.get('search', ''),
            order_by=request.args.get('order_by', 'id'),
            order_dir=request.args.get('order_dir', 'DESC')
        )
        return jsonify({'status': 'success', **data})
    except Exception as exc:
        return jsonify({'status': 'error', 'message': str(exc)}), 500


@app.route('/api/database/<table>/rows/<int:row_id>', methods=['PUT'])
def api_database_update_row(table, row_id):
    try:
        changes = (request.get_json() or {}).get('changes', {})
        return jsonify(DatabaseAdmin().update_row(table, row_id, changes))
    except Exception as exc:
        return jsonify({'status': 'error', 'message': str(exc)}), 500


@app.route('/api/database/<table>/rows/<int:row_id>', methods=['DELETE'])
def api_database_delete_row(table, row_id):
    try:
        return jsonify(DatabaseAdmin().delete_row(table, row_id))
    except sqlite3.IntegrityError:
        return jsonify(status='error', message='此用户仍有关联消息，不能删除'), 409
    except Exception as exc:
        return jsonify({'status': 'error', 'message': str(exc)}), 500


@app.route('/api/reports/generate', methods=['POST'])
def api_generate_report():
    try:
        data = request.get_json() or {}
        if not data.get('start_date') or not data.get('end_date'):
            return jsonify({'error': '请指定时间范围'}), 400
        task_id = get_global_report_generator().generate_report(data.get('type', 'personal'), {'start_date': data.get('start_date'), 'end_date': data.get('end_date'), 'ranking_limit': data.get('ranking_limit', 20), 'enable_ai': data.get('enable_ai', False), 'type': data.get('type', 'personal')})
        return jsonify({'task_id': task_id})
    except ValueError as exc:
        return jsonify({'status': 'error', 'message': str(exc), 'error': str(exc)}), 400
    except Exception as exc:
        return jsonify({'error': str(exc)}), 500


@app.route('/api/reports/progress/<task_id>')
def api_get_report_progress(task_id):
    try:
        return jsonify(get_global_progress_tracker().get_progress(task_id))
    except Exception as exc:
        return jsonify({'error': str(exc)}), 500


@app.route('/api/reports/<report_id>')
def api_get_report(report_id):
    try:
        report_data = get_global_report_storage().get_report(report_id)
        if report_data:
            report_data = clean_report_wordclouds(normalize_report_avatars(report_data))
            return jsonify(report_data)
        return jsonify({'error': '报告不存在'}), 404
    except Exception as exc:
        return jsonify({'error': str(exc)}), 500


@app.route('/api/reports/<report_id>/word-sentences')
def api_report_word_sentences(report_id):
    """查询词云中某个词在报告范围内出现的所有原句（支持分页）。"""
    try:
        report_data = get_global_report_storage().get_report(report_id)
        if not report_data:
            return jsonify({'error': '报告不存在'}), 404
        word = (request.args.get('word') or '').strip()
        if not word:
            return jsonify({'error': '缺少词语参数'}), 400
        group = (request.args.get('group') or 'all').strip().lower()
        try:
            limit = max(1, min(int(request.args.get('limit', 100)), 500))
            offset = max(0, int(request.args.get('offset', 0)))
        except (TypeError, ValueError):
            limit, offset = 100, 0
        from reports.word_context import find_word_sentences
        cache_key = ('word_sentences', report_id, word, group, limit, offset)
        result = cached_value(cache_key, 120, lambda: find_word_sentences(report_data, word, group, limit, offset))
        if result.get('error'):
            return jsonify({'error': result['error']}), 400
        return jsonify(result)
    except Exception as exc:
        return jsonify({'error': str(exc)}), 500


@app.route('/api/reports/list')
def api_list_reports():
    try:
        return jsonify(get_global_report_storage().get_reports_list(
            request.args.get('type') or None, max(1, min(500, int(request.args.get('limit', 50)))),
            max(0, int(request.args.get('offset', 0)))))
    except ValueError:
        return jsonify(error='分页参数应为整数'), 400
    except Exception as exc:
        return jsonify({'error': str(exc)}), 500


@app.route('/api/cleanup', methods=['POST'])
def api_cleanup():
    try:
        with closing(db_connect()) as conn:
            for table in ['chat_messages', 'users', 'import_history']:
                conn.execute(f'DELETE FROM {table}')
            conn.commit()
        bump_cache_epoch()
        import_logger.log_system_event('数据库清空', '已清空聊天记录、用户及导入历史，保留报告快照')
        return jsonify({'status': 'success', 'message': '数据库已清空'})
    except Exception as exc:
        return jsonify({'status': 'error', 'message': str(exc)}), 500


@app.route('/api/logs/list')
def api_list_logs():
    try:
        if not logs_dir.exists():
            return jsonify([])
        files = []
        for log_file in logs_dir.glob('*.log'):
            stat = log_file.stat()
            files.append({'name': log_file.name, 'size': stat.st_size, 'created_time': datetime.fromtimestamp(stat.st_ctime).isoformat(), 'modified_time': datetime.fromtimestamp(stat.st_mtime).isoformat()})
        files.sort(key=lambda x: x['modified_time'], reverse=True)
        return jsonify(files)
    except Exception as exc:
        return jsonify({'error': str(exc)}), 500


@app.route('/api/logs/content/<filename>')
def api_get_log_content(filename):
    try:
        log_file = logs_dir / filename
        if not log_file.exists() or not log_file.name.endswith('.log'):
            return '日志文件不存在', 404
        if log_file.stat().st_size > 10 * 1024 * 1024:
            return '日志文件过大，请下载查看', 400
        return log_file.read_text(encoding='utf-8', errors='replace'), 200, {'Content-Type': 'text/plain; charset=utf-8'}
    except Exception as exc:
        return f'读取日志文件失败: {exc}', 500


# ------------------------------------------------------------------ QCE 集成（QQ 免手动导出）
@app.route('/api/qce/status')
def api_qce_status():
    """QCE 运行状态、在线账号、本地 QQ 数据量及一键控制台入口。"""
    info = dict(cached_value('qce_probe_raw', 4, probe_qce_status))
    try:
        def _local_qq():
            with closing(db_connect()) as conn:
                return {
                    'qq_messages': conn.execute("SELECT COUNT(*) FROM chat_messages WHERE platform='qq'").fetchone()[0],
                    'qq_users': conn.execute("SELECT COUNT(*) FROM users WHERE platform='qq'").fetchone()[0],
                }
        info['local'] = cached_value('qce_local_qq', 30, _local_qq)
    except Exception as exc:
        info['local'] = {'qq_messages': 0, 'qq_users': 0, 'error': str(exc)}
    return jsonify(info)


@app.route('/api/qce/launch', methods=['POST'])
def api_qce_launch():
    """启动本机 QCE（Framework 模式）。如 QQ 正在运行且未授权关闭，返回提示由前端确认。"""
    data = request.get_json(silent=True) or {}
    kill_qq = bool(data.get('kill_qq', False))
    try:
        result = launch_qce(kill_qq=kill_qq)
        return jsonify({
            'status': 'success', 'result': result,
            'message': 'QCE 启动命令已发出，QQ 将带 NapCat/QCE 加载并自动登录，请稍候约 10–30 秒后刷新状态。',
        })
    except QCEError as exc:
        return jsonify({'status': 'error', 'message': str(exc), 'need_kill_qq': '正在运行' in str(exc)}), 400
    except Exception as exc:  # noqa: BLE001
        return jsonify({'status': 'error', 'message': str(exc)}), 500


@app.route('/api/qce/sessions')
def api_qce_sessions():
    """列出 QCE 在线账号的好友与群聊，并标注本地已同步的消息数和最后时间。"""
    force = request.args.get('force', '0') == '1'

    def _build():
        engine = QCESyncEngine(db_path=config.get('database.path'))
        sessions, self_info = engine.list_sessions()
        return {'status': 'success', 'self_info': self_info, 'count': len(sessions), 'sessions': sessions}

    try:
        key = 'qce_sessions_online'
        if force:
            return jsonify(_build())
        return jsonify(cached_value(key, 30, _build))
    except QCEError as exc:
        return jsonify({'status': 'error', 'message': str(exc)}), 400
    except Exception as exc:  # noqa: BLE001
        return jsonify({'status': 'error', 'message': str(exc)}), 500


@app.route('/api/qce/sync', methods=['POST'])
def api_qce_sync():
    """后台从 QCE 本地桥接拉取本机缓存 QQ 消息入库（不拉云端漫游，默认非增量）。"""
    data = request.get_json(silent=True) or {}
    session_keys = data.get('session_keys') or None
    scope = data.get('scope') or 'all'  # all | friends | groups | selected
    incremental = bool(data.get('incremental', False))
    overlap_days = int(data.get('overlap_days', 3))
    workers = int(data.get('workers', 4))
    chat_types = [1] if scope == 'friends' else ([2] if scope == 'groups' else None)
    if scope == 'selected' and not session_keys:
        return jsonify({'status': 'error', 'message': '请先勾选要同步的会话'}), 400

    task_id = f"qce_sync_{uuid4().hex}"

    def progress_callback(message, percentage, total_files):
        with global_progress_lock:
            global_progress[task_id] = {
                'status': 'running', 'message': message,
                'percentage': percentage or 0, 'total_files': total_files,
            }

    def run():
        try:
            engine = QCESyncEngine(db_path=config.get('database.path'))
            stats = engine.sync(
                session_keys=session_keys if scope == 'selected' else None,
                chat_types=chat_types, incremental=incremental,
                overlap_days=overlap_days, workers=workers,
                progress_callback=progress_callback,
            )
            bump_cache_epoch()
            with global_progress_lock:
                global_progress[task_id] = {
                    'status': 'completed',
                    'message': f"QCE 同步完成：{stats['sessions_done']}/{stats['sessions_total']} 个会话，新增写入 {stats['messages_imported']:,} 条",
                    'percentage': 100,
                    'total_messages': stats['messages_imported'],
                    'errors': stats['errors'],
                    'error_details': stats.get('error_details', []),
                    'duration_seconds': stats.get('duration_seconds'),
                }
            import_logger.log_system_event(
                'QCE 同步',
                f"会话 {stats['sessions_done']}/{stats['sessions_total']}，写入 {stats['messages_imported']} 条，错误 {stats['errors']}"
            )
        except Exception as exc:  # noqa: BLE001
            with global_progress_lock:
                global_progress[task_id] = {'status': 'error', 'message': str(exc), 'percentage': 0}

    _start_task(task_id, run)
    return jsonify({'status': 'started', 'task_id': task_id})


@app.route('/api/logs/download/<filename>')
def api_download_log(filename):
    try:
        log_file = logs_dir / filename
        if not log_file.exists() or not log_file.name.endswith('.log'):
            return '日志文件不存在', 404
        return send_file(str(log_file), as_attachment=True, download_name=filename)
    except Exception as exc:
        return f'下载日志文件失败: {exc}', 500


if __name__ == '__main__':
    init_app()
    host = config.get('api.host', '0.0.0.0')
    port = config.get('api.port', 5000)
    debug = config.get('api.debug', False)
    print(f"服务启动: http://{host}:{port}")
    app.run(host=host, port=port, debug=debug, threaded=True)
