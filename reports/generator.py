#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
统一报告生成器 - 负责协调各个分析器生成完整的聊天记录报告
"""

import json
import heapq
import logging
import sys
import os
import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional
from array import array
import sqlite3
from core.sqlite_options import configure_cache

from analyzers.enhanced_personal_analyzer import get_global_personal_analyzer
from analyzers.enhanced_duo_analyzer import get_global_enhanced_duo_analyzer
from core.config import config
from utils.memory_manager import get_global_memory_manager
from utils.progress_tracker import get_global_progress_tracker
from utils.thread_pool import get_global_thread_pool

# 全局实例
_global_report_generator = None

# 微信 raw_data 中“是否本人发送”的 SQL 判定，与 _is_self_message 的 Python 规则逐条等价
# （优先级：is_sender 布尔 > direction outgoing/incoming > isSend 布尔/数字/字符串）。
# 放在 SQL 里判定，可避免把 389 万字节级的 raw_data 取回 Python 再逐行 json.loads。
_WECHAT_SELF_SQL = """CASE WHEN cm.platform = 'wechat' AND cm.raw_data IS NOT NULL AND cm.raw_data <> '' THEN
  CASE
    WHEN instr(cm.raw_data, '"is_sender": true') > 0 OR instr(cm.raw_data, '"is_sender":true') > 0 THEN 1
    WHEN instr(cm.raw_data, '"is_sender": false') > 0 OR instr(cm.raw_data, '"is_sender":false') > 0 THEN 0
    WHEN instr(cm.raw_data, '"direction": "outgoing"') > 0 OR instr(cm.raw_data, '"direction":"outgoing"') > 0 THEN 1
    WHEN instr(cm.raw_data, '"direction": "incoming"') > 0 OR instr(cm.raw_data, '"direction":"incoming"') > 0 THEN 0
    WHEN instr(cm.raw_data, '"isSend": true') > 0 OR instr(cm.raw_data, '"isSend":true') > 0 THEN 1
    WHEN instr(cm.raw_data, '"isSend": false') > 0 OR instr(cm.raw_data, '"isSend":false') > 0 THEN 0
    WHEN instr(cm.raw_data, '"isSend": 1') > 0 OR instr(cm.raw_data, '"isSend":1') > 0 THEN 1
    WHEN instr(cm.raw_data, '"isSend": 0') > 0 OR instr(cm.raw_data, '"isSend":0') > 0 THEN 0
    WHEN instr(cm.raw_data, '"isSend": "1"') > 0 OR instr(cm.raw_data, '"isSend":"1"') > 0 THEN 1
    ELSE NULL END
  ELSE NULL END"""

_WORD_TYPES = ('text', 'reply', 'forward')
_P_SUB_RE = re.compile(r'p\[.*?\]')
_ROW_CHUNK = 65536


def _report_sqlite_tuning():
    """按本机物理内存选择报告读取用的 SQLite 页缓存与 mmap 窗口（内存充裕才放开用）。"""
    try:
        import psutil
        total_gb = psutil.virtual_memory().total / (1024 ** 3)
    except Exception:
        total_gb = 8.0
    if total_gb >= 24:
        return 1048576, 2147483648  # 1GB cache / 2GB mmap
    if total_gb >= 12:
        return 524288, 1073741824
    return 131072, 536870912


def _count_words(message, message_type: str) -> int:
    """文本字数统计：只统计 text/reply/forward，reply 去掉 p[...] 片段（与 _message_word_count 一致）。"""
    if message is None or message_type not in _WORD_TYPES:
        return 0
    s = str(message)
    if 'p[' in s:
        s = _P_SUB_RE.sub('', s)
    return len(s.strip())


def get_global_report_generator():
    """获取全局报告生成器实例"""
    global _global_report_generator
    if _global_report_generator is None:
        _global_report_generator = UnifiedReportGenerator()
    return _global_report_generator

# 配置控制台日志输出（仅当根 logger 尚未配置时执行，避免重复添加 handler / 重复日志）
def _setup_logging():
    if logging.getLogger().handlers:
        return
    handlers = [logging.StreamHandler(sys.stdout)]
    try:
        os.makedirs('logs', exist_ok=True)
        handlers.append(logging.FileHandler('logs/report_generation.log', encoding='utf-8'))
    except Exception:
        pass
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s',
        handlers=handlers
    )


_setup_logging()

logger = logging.getLogger(__name__)

def console_log(message, level='INFO'):
    """在控制台输出日志"""
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    level_color = {
        'INFO': '\033[92m',    # 绿色
        'WARNING': '\033[93m', # 黄色
        'ERROR': '\033[91m',   # 红色
        'DEBUG': '\033[94m'    # 蓝色
    }.get(level.upper(), '\033[0m')
    
    reset_color = '\033[0m'
    try:
        print(f"{level_color}[{timestamp}] [{level.upper()}] {message}{reset_color}")
    except UnicodeEncodeError:
        safe_message = str(message).encode('gbk', errors='ignore').decode('gbk', errors='ignore')
        print(f"[{timestamp}] [{level.upper()}] {safe_message}")

def write_detailed_log(task_id: str, report_type: str, params: Dict[str, Any], 
                      messages_count: int, platform_stats: Dict[str, int],
                      chat_type_stats: Dict[str, int], analysis_results: Dict[str, Any],
                      final_report: Dict[str, Any]):
    """写入详细的txt日志记录 - 每次生成独立文件"""
    try:
        # 创建日志目录
        log_dir = 'logs'
        if not os.path.exists(log_dir):
            os.makedirs(log_dir)
        
        # 生成日志文件名（使用任务ID作为主标识）
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        log_file = os.path.join(log_dir, f'report_{task_id}.log')
        
        with open(log_file, 'w', encoding='utf-8') as f:
            f.write("=" * 80 + "\n")
            f.write("📊 报告生成详细日志\n")
            f.write("=" * 80 + "\n")
            f.write(f"📅 生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"🆔 任务ID: {task_id}\n")
            f.write(f"🆔 报告ID: {final_report.get('report_id', 'N/A')}\n")
            f.write(f"📋 报告类型: {report_type}\n")
            f.write(f"⏱️  时间范围: {params.get('start_date')} 至 {params.get('end_date')}\n")
            f.write(f"⏳ 时间跨度: {calculate_date_span(params.get('start_date'), params.get('end_date'))} 天\n")
            f.write("\n")
            
            # 数据读取详情
            f.write("🔍 数据读取详情\n")
            f.write("-" * 40 + "\n")
            f.write(f"✅ 总消息数量: {messages_count:,} 条\n")
            f.write(f"✅ 数据库查询耗时: N/A (需在_load_messages中添加计时)\n")
            
            # 平台分布
            f.write(f"\n📱 平台分布:\n")
            f.write("-" * 20 + "\n")
            if platform_stats:
                for platform, count in platform_stats.items():
                    percentage = (count / messages_count) * 100 if messages_count > 0 else 0
                    f.write(f"   {platform:8}: {count:>8,} 条 ({percentage:5.1f}%)\n")
            else:
                f.write("   无平台分布数据\n")
            
            # 聊天类型分布
            f.write(f"\n💬 聊天类型分布:\n")
            f.write("-" * 20 + "\n")
            if chat_type_stats:
                for chat_type, count in chat_type_stats.items():
                    percentage = (count / messages_count) * 100 if messages_count > 0 else 0
                    f.write(f"   {chat_type:8}: {count:>8,} 条 ({percentage:5.1f}%)\n")
            else:
                f.write("   无聊天类型数据\n")
            
            # 基础统计
            f.write(f"\n📊 基础统计结果\n")
            f.write("-" * 40 + "\n")
            basic_stats = final_report.get('basic_stats', {})
            f.write(f"🎯 总消息数: {basic_stats.get('total_messages', 0):,} 条\n")
            f.write(f"🔤 总字数: {basic_stats.get('total_words', 0):,} 字\n")
            f.write(f"📅 活跃天数: {basic_stats.get('active_days', 0)} 天\n")
            f.write(f"👥 好友数量: {basic_stats.get('friends_count', 0)} 人\n")
            f.write(f"📈 平均每条消息字数: {basic_stats.get('total_words', 0)/basic_stats.get('total_messages', 1):.1f} 字/条\n")
            
            # 时间分布摘要
            f.write(f"\n⏰ 时间分布摘要\n")
            f.write("-" * 40 + "\n")
            time_analysis = final_report.get('time_analysis', {})
            hourly_dist = time_analysis.get('hourly_distribution', [])
            if hourly_dist:
                max_hour = max(hourly_dist, key=lambda x: x['count']) if hourly_dist else None
                min_hour = min(hourly_dist, key=lambda x: x['count']) if hourly_dist else None
                f.write(f"⏰ 最活跃时段: {max_hour['hour']:02d}:00-{max_hour['hour']+1:02d}:00 ({max_hour['count']:,} 条)\n")
                f.write(f"🌙 最冷清时段: {min_hour['hour']:02d}:00-{min_hour['hour']+1:02d}:00 ({min_hour['count']:,} 条)\n")
            
            # 社交关系摘要
            f.write(f"\n👥 社交关系摘要\n")
            f.write("-" * 40 + "\n")
            social_analysis = final_report.get('social_analysis', {})
            rankings = social_analysis.get('rankings', [])
            if rankings:
                top_friend = rankings[0] if rankings else None
                f.write(f"🏆 排名第1的好友: {top_friend.get('friend_name', 'N/A')} ({top_friend.get('message_count', 0):,} 条消息)\n")
                f.write(f"📈 前10名好友总消息数: {sum(r.get('message_count', 0) for r in rankings[:10]):,} 条\n")
            
            # AI分析摘要（如果启用）
            f.write(f"\n🤖 AI分析摘要\n")
            f.write("-" * 40 + "\n")
            ai_analysis = final_report.get('ai_analysis', {})
            if ai_analysis:
                f.write(f"💡 AI个人风格: {ai_analysis.get('personal_style', '未分析')}\n")
                f.write(f"💬 AI交流模式: {ai_analysis.get('communication_patterns', '未分析')}\n")
            else:
                f.write("💡 AI分析: 未启用\n")
            
            # 处理性能
            f.write(f"\n⚡ 处理性能\n")
            f.write("-" * 40 + "\n")
            f.write(f"⏱️  数据加载: N/A\n")
            f.write(f"⚙️  分析处理: N/A\n")
            f.write(f"💾  报告保存: N/A\n")
            f.write(f"📈 总处理时间: N/A\n")
            
            f.write("\n" + "=" * 80 + "\n")
            f.write("✅ 报告生成完成！\n")
            f.write("=" * 80 + "\n")
        
        logger.info(f"详细日志已保存到: {log_file}")
        
    except Exception as e:
        logger.error(f"写入详细日志失败: {e}")

def calculate_date_span(start_date: str, end_date: str) -> int:
    """计算日期跨度天数"""
    try:
        start = datetime.strptime(start_date, '%Y-%m-%d')
        end = datetime.strptime(end_date, '%Y-%m-%d')
        return (end - start).days + 1
    except:
        return 0

class UnifiedReportGenerator:
    """统一报告生成器"""
    
    def __init__(self):
        self.memory_manager = get_global_memory_manager()
        self.progress_tracker = get_global_progress_tracker()
        self.thread_pool = get_global_thread_pool()
        self.db_path = config.get('database.path', 'chat_analyzer.db')
        
        logger.info("统一报告生成器初始化完成")
    
    def generate_report(self, report_type: str, params: Dict[str, Any]) -> str:
        """
        生成报告主入口
        
        Args:
            report_type: 报告类型 ('personal' 或 'duo')
            params: 报告参数
            
        Returns:
            str: 任务ID
        """
        # 验证参数
        if not self._validate_params(report_type, params):
            raise ValueError("参数验证失败")
        
        # 创建任务
        task_id = self.progress_tracker.create_task(report_type, params)
        
        try:
            # 异步执行分析流水线
            self.thread_pool.submit_task(
                self._execute_analysis_pipeline,
                task_id, report_type, params
            )
            
            logger.info(f"报告生成任务 {task_id} 已启动")
            return task_id
            
        except Exception as e:
            logger.error(f"启动报告生成任务失败: {e}")
            self.progress_tracker.fail(task_id, str(e))
            raise
    
    def _validate_params(self, report_type: str, params: Dict[str, Any]) -> bool:
        """
        验证报告参数
        
        Args:
            report_type: 报告类型
            params: 参数字典
            
        Returns:
            bool: 参数是否有效
        """
        required_fields = ['start_date', 'end_date']
        
        # 检查必需字段
        for field in required_fields:
            if field not in params or not params[field]:
                logger.error(f"缺少必需参数: {field}")
                return False
        
        # 检查日期格式
        try:
            datetime.strptime(params['start_date'], '%Y-%m-%d')
            datetime.strptime(params['end_date'], '%Y-%m-%d')
        except ValueError as e:
            logger.error(f"日期格式错误: {e}")
            return False
        
        # 检查时间范围合理性
        if params['start_date'] > params['end_date']:
            logger.error("开始日期不能晚于结束日期")
            return False
        
        # 检查报告类型
        if report_type not in ['personal', 'duo']:
            logger.error(f"不支持的报告类型: {report_type}")
            return False
        
        # 检查排行榜数量
        ranking_limit = params.get('ranking_limit', 20)
        if not isinstance(ranking_limit, int) or ranking_limit <= 0 or ranking_limit > 100:
            logger.error("排行榜数量必须是1-100之间的整数")
            return False
        
        return True
    
    def _report_progress(self, task_id: Optional[str], percent: int, message: str):
        """上报阶段进度（没有 task_id 时直接忽略）。"""
        if not task_id:
            return
        self.progress_tracker.update(task_id, percent, message)

    def _execute_analysis_pipeline(self, task_id: str, report_type: str, params: Dict[str, Any]):
        """
        执行分析流水线
        
        Args:
            task_id: 任务ID
            report_type: 报告类型
            params: 参数字典
        """
        def report(percent: int, message: str):
            self._report_progress(task_id, percent, message)

        try:
            console_log(f"🚀 开始执行分析流水线，任务ID: {task_id}", 'INFO')
            logger.info(f"开始执行分析流水线，任务ID: {task_id}")

            # 1. 准备数据（0 → 66%，内部按读取/口径/整理分阶段上报真实进度）
            report(1, "正在准备数据...")
            console_log("📊 正在加载消息数据...", 'INFO')
            is_duo = params.get('type') == 'duo'
            if is_duo:
                messages, platform_count, chat_type_count = self._load_messages(params)
                if not messages:
                    raise ValueError("未找到符合条件的消息数据")
                scoped_messages = messages
                group_analysis = None
                console_log(f"✅ 成功加载 {len(messages)} 条消息数据", 'INFO')
            else:
                # 群聊计入口径：我发的群消息全算；超过 80 人的大群，他人发送的消息不计入总览与曲线
                scoped_messages, group_analysis, platform_count, chat_type_count = self._load_personal_messages(
                    params, threshold=80, progress=report)
                total_loaded = len(scoped_messages) + int(group_analysis.get('excluded_other_messages') or 0)
                if total_loaded == 0:
                    raise ValueError("未找到符合条件的消息数据")
                console_log(f"✅ 成功加载 {total_loaded} 条消息数据", 'INFO')
                console_log(
                    f"✅ 群聊口径过滤：计入 {len(scoped_messages)} 条，"
                    f"排除大群他人消息 {group_analysis['excluded_other_messages']} 条", 'INFO'
                )

            # 2. 并发执行各项分析（66 → 92%，按任务工作量加权并含深度分析子进度）
            console_log("🔍 开始并发执行数据分析...", 'INFO')
            analysis_results = self._perform_concurrent_analysis(
                scoped_messages, params, report_type, task_id, progress=report)
            if group_analysis is not None:
                analysis_results['group_analysis'] = group_analysis
                if isinstance(analysis_results.get('basic_stats'), dict):
                    # 群会话数按报告期实际出现过的全部群数统计，与水群模块（大群+小群）保持一致
                    analysis_results['basic_stats']['group_sessions_count'] = group_analysis['total_groups']
            console_log("✅ 数据分析完成", 'INFO')

            # 3. 数据聚合和格式化
            report(93, "聚合分析结果...")
            console_log("🔄 正在聚合分析结果...", 'INFO')
            final_report = self._aggregate_results(analysis_results, report_type, params)
            console_log("✅ 结果聚合完成", 'INFO')

            # 4. AI增强分析（如果启用）
            if params.get('enable_ai', False):
                report(95, "正在执行 AI 分析...")
                console_log("🤖 启用AI分析，正在执行...", 'INFO')
                ai_results = self._perform_ai_analysis(final_report.get('basic_stats', {}))
                final_report['ai_analysis'] = ai_results
                console_log("✅ AI分析完成", 'INFO')

            # 5. 保存报告
            report(97, "正在保存报告数据...")
            console_log("💾 正在保存报告数据...", 'INFO')
            report_id = self._save_report(final_report, params)
            console_log(f"✅ 报告已保存，ID: {report_id}", 'INFO')

            # 6. 写入详细日志后再标记完成，确保 100% 时全部工作已落盘
            report(98, "正在写入详细日志...")
            try:
                write_detailed_log(
                    task_id, report_type, params,
                    len(scoped_messages), platform_count, chat_type_count,
                    analysis_results, final_report
                )
            except Exception as e:
                logger.error(f"写入详细日志失败: {e}")

            self.progress_tracker.complete(task_id, report_id)
            console_log(f"🎉 报告生成完成！报告ID: {report_id}", 'INFO')
            logger.info(f"报告生成完成，报告ID: {report_id}")

        except Exception as e:
            error_msg = f"❌ 分析流水线执行失败: {e}"
            console_log(error_msg, 'ERROR')
            logger.error(f"分析流水线执行失败: {e}", exc_info=True)
            self.progress_tracker.fail(task_id, str(e))
            raise

    def _load_personal_messages(self, params: Dict[str, Any], threshold: int = 80,
                                progress=None):
        """一次性完成消息读取、群聊口径统计与计入消息的字典构建。

        与旧的 `_load_messages` + `_apply_group_scope` 结果完全一致，但做了三点提速：
        1. 不 JOIN users（在 Python 侧按 users 映射剔除孤儿消息，等价于 INNER JOIN）；
        2. 微信「是否本人发送」直接在 SQL 里用 instr 判定，不取回也不解析 raw_data；
        3. 单次遍历累计所有群聊的水群统计，只为计入主统计的消息构建字典。

        Args:
            params: 报告参数（start_date / end_date）
            threshold: 大群人数阈值（默认 80）
            progress: 可选回调 progress(percent, message)，用于按真实阶段上报进度

        Returns:
            (scoped_messages, group_summary, platform_count, chat_type_count)
        """
        _p = progress or (lambda percent, message: None)
        start_time = datetime.now()
        console_log(f"📂 连接数据库: {self.db_path}", 'DEBUG')
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.execute('PRAGMA busy_timeout=30000')
        # 内存充裕时给年度全量读取更大的页缓存与 mmap 窗口，减少重复读盘/页拷贝
        cache_kib, mmap_bytes = _report_sqlite_tuning()
        configure_cache(conn, cache_kib)
        conn.execute('PRAGMA temp_store=MEMORY')
        conn.execute(f'PRAGMA mmap_size={mmap_bytes}')
        cursor = conn.cursor()

        # 用户映射（672 行）替代 JOIN，同时拿到真实姓名/昵称/标识符
        users_map: Dict[Any, tuple] = {}
        for uid, real_name, nickname, identifier in conn.execute(
                'SELECT id, real_name, nickname, identifier FROM users'):
            users_map[uid] = (real_name or '', nickname or '', identifier or '')

        start_datetime = f"{params['start_date']} 00:00:00"
        end_datetime = params['end_date']
        total_count = cursor.execute(
            'SELECT COUNT(*) FROM chat_messages cm JOIN users u ON cm.user_id = u.id '
            "WHERE cm.timestamp >= ? AND cm.timestamp < date(?, '+1 day')",
            (start_datetime, end_datetime),
        ).fetchone()[0] or 0

        _p(4, '正在识别本人账号与群成员信息...')
        from analyzers.duo_report_generator import _self_sender_ids
        own_ids = set(_self_sender_ids(conn))
        member_map = self._load_wechat_group_member_counts()

        _p(5, f"正在读取消息数据 0 / {total_count:,} 条")
        # 大时间跨度时按时间索引回表属于随机访问，全表顺序扫描反而更快；
        # 用 sqlite_stat1 估算表行数（缺失时退回索引扫描），超过一半行才启用全表扫描。
        scan_hint = ''
        if total_count:
            try:
                stat_row = conn.execute(
                    "SELECT stat FROM sqlite_stat1 WHERE tbl='chat_messages' AND idx IS NOT NULL LIMIT 1"
                ).fetchone()
                est_rows = int(str(stat_row[0]).split()[0]) if stat_row and stat_row[0] else 0
                if est_rows and total_count > est_rows * 0.55:
                    scan_hint = ' NOT INDEXED'
            except Exception:
                scan_hint = ''
        query = f'''
            SELECT cm.id, cm.user_id, cm.chat_type, cm.chat_name, cm.sender_id, cm.message,
                   cm.timestamp, cm.message_type, cm.platform, {_WECHAT_SELF_SQL}
            FROM chat_messages cm{scan_hint}
            WHERE cm.timestamp >= ? AND cm.timestamp < date(?, '+1 day')
        '''
        cursor.execute(query, (start_datetime, end_datetime))
        rows = []
        fetched = 0
        last_pct = -1
        while True:
            chunk = cursor.fetchmany(_ROW_CHUNK)
            if not chunk:
                break
            rows.extend(chunk)
            fetched += len(chunk)
            if total_count:
                pct = 5 + int(41 * min(fetched, total_count) / total_count)
                if pct != last_pct:
                    last_pct = pct
                    _p(pct, f"正在读取消息数据 {fetched:,} / {total_count:,} 条")
        conn.close()

        load_time = (datetime.now() - start_time).total_seconds()
        console_log(f"📊 查询完成，获得 {len(rows)} 条原始记录 (耗时: {load_time:.2f}秒)", 'DEBUG')

        # ---- 第一遍：判定本人、统计字数、累计群聊水群统计（不建字典） ----
        n = len(rows)
        is_self_flags = bytearray(n)
        word_counts = array('I', [0]) * n
        platform_count: Dict[str, int] = {}
        chat_type_count: Dict[str, int] = {}
        groups: Dict[Any, Dict[str, Any]] = {}
        _p(47, "正在统计群聊口径（大小群判定、我的发言占比）...")
        last_pct = 47
        users_get = users_map.get
        word_types = _WORD_TYPES
        p_sub = _P_SUB_RE.sub
        for i in range(n):
            row = rows[i]
            uid = row[1]
            info = users_get(uid)
            if info is None:
                continue  # 孤儿消息：旧实现 INNER JOIN users 时被剔除
            chat_type = row[2]
            platform = row[8] or 'unknown'
            message_type = row[7] or 'text'
            wx_self = row[9]
            if wx_self is not None:
                is_self = wx_self == 1
            else:
                sid = (row[4] or '').strip().lower()
                is_self = sid in ('self', 'me', '我') or (not sid and platform != 'wechat')
            if not is_self and platform == 'qq' and str(row[4]) in own_ids:
                is_self = True
            text = row[5]
            if message_type in word_types and text is not None:
                if not isinstance(text, str):
                    text = str(text)
                if 'p[' in text:
                    text = p_sub('', text)
                wc = len(text.strip())
            else:
                wc = 0
            if is_self:
                is_self_flags[i] = 1
            word_counts[i] = wc
            platform_count[platform] = platform_count.get(platform, 0) + 1
            chat_type_count[chat_type] = chat_type_count.get(chat_type, 0) + 1
            if chat_type == 'group':
                g = groups.get(uid)
                if g is None:
                    friend_name = info[0] or info[1] or '未知用户'
                    raw_name = str(row[3] or friend_name or '未知群聊').strip() or '未知群聊'
                    ident = info[2].strip()
                    g = {
                        'user_id': uid, 'group_name': raw_name, 'identifier': ident,
                        'platform': platform,
                        'db_member_count': int(member_map.get(ident) or 0),
                        'speakers': set(), 'total_messages': 0, 'total_words': 0,
                        'my_messages': 0, 'my_words': 0,
                        'my_dates': set(), 'daily_my': Counter(), 'hourly_my': Counter()
                    }
                    groups[uid] = g
                sender = (row[4] or '').strip()
                if sender:
                    g['speakers'].add(sender)
                g['total_messages'] += 1
                g['total_words'] += wc
                if is_self:
                    # 仅本人消息需要日期/小时维度统计，群聊全量消息无需再切片日期
                    ts = row[6] or ''
                    date = ts[:10]
                    g['my_messages'] += 1
                    g['my_words'] += wc
                    if date:
                        g['my_dates'].add(date)
                        g['daily_my'][date] += 1
                    if len(ts) >= 13 and ts[11:13].isdigit():
                        g['hourly_my'][int(ts[11:13])] += 1
            if (i & 0xFFFF) == 0xFFFF and n:
                pct = 47 + int(8 * (i + 1) / n)
                if pct != last_pct:
                    last_pct = pct
                    _p(pct, "正在统计群聊口径（大小群判定、我的发言占比）...")

        self._compute_group_sizes(groups, member_map, threshold)
        large_ids = {uid for uid, g in groups.items() if g['is_large']}
        console_log(f"📈 平台分布: {platform_count}", 'INFO')
        console_log(f"💬 聊天类型分布: {chat_type_count}", 'INFO')

        # ---- 第二遍：只为计入主统计的消息构建字典 ----
        _p(56, "正在整理计入统计的消息...")
        scoped: List[Dict[str, Any]] = []
        excluded_other = 0
        my_private_self = 0
        last_pct = 56
        for i in range(n):
            row = rows[i]
            uid = row[1]
            info = users_map.get(uid)
            if info is None:
                continue
            chat_type = row[2]
            is_self = is_self_flags[i] == 1
            if chat_type == 'group' and not is_self and uid in large_ids:
                excluded_other += 1
                continue
            scoped.append({
                'id': row[0],
                'user_id': uid,
                'chat_type': chat_type,
                'chat_name': row[3],
                'sender_id': row[4],
                'message': row[5],
                'timestamp': row[6],
                'message_type': row[7] or 'text',
                'platform': row[8] or 'unknown',
                'friend_name': info[0] or info[1] or '未知用户',
                'identifier': info[2],
                'avatar_url': f'/api/users/{uid}/avatar',
                'word_count': word_counts[i],
                '_is_self': is_self,
            })
            if chat_type == 'private' and is_self:
                my_private_self += 1
            if (i & 0xFFFF) == 0xFFFF and n:
                pct = 56 + int(10 * (i + 1) / n)
                if pct != last_pct:
                    last_pct = pct
                    _p(pct, f"正在整理计入统计的消息 {len(scoped):,} 条...")

        # 全表扫描按 rowid 顺序返回，与按 timestamp 索引扫描顺序不同；
        # 统一按时间排序，保证词云抽样位置与并列项（挚友/最长消息等）的选取结果稳定可复现。
        if scoped:
            scoped.sort(key=lambda m: m['timestamp'] or '')

        group_summary = self._summarize_group_scope(
            groups, threshold, my_private_self, excluded_other, large_ids, len(scoped))
        logger.info(f"加载了 {len(scoped) + excluded_other} 条消息数据 (耗时: {load_time:.2f}秒)")
        _p(66, f"消息整理完成，共计入 {len(scoped):,} 条，开始数据分析...")
        return scoped, group_summary, platform_count, chat_type_count

    def _load_messages(self, params: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        加载符合条件的消息数据
        
        Args:
            params: 查询参数
            
        Returns:
            List[Dict[str, Any]]: 消息数据列表
        """
        start_time = datetime.now()
        try:
            console_log(f"📂 连接数据库: {self.db_path}", 'DEBUG')
            conn = sqlite3.connect(self.db_path, timeout=30)
            conn.execute('PRAGMA busy_timeout=30000')
            configure_cache(conn, 262144)  # 年度全量加载，256MB 页缓存（重写前默认值）
            conn.execute('PRAGMA temp_store=MEMORY')
            conn.execute('PRAGMA mmap_size=1073741824')
            cursor = conn.cursor()
            
            # 构建查询SQL
            query = '''
                SELECT 
                    cm.id,
                    cm.user_id,
                    cm.chat_type,
                    cm.chat_name,
                    cm.sender_id,
                    cm.message,
                    cm.timestamp,
                    cm.message_type,
                    cm.platform,
                    u.real_name,
                    u.nickname,
                    u.identifier,
                    '' AS avatar_url,
                    CASE WHEN cm.platform = 'wechat' THEN cm.raw_data ELSE NULL END AS raw_data
                FROM chat_messages cm
                JOIN users u ON cm.user_id = u.id
                WHERE cm.timestamp >= ? AND cm.timestamp < date(?, '+1 day')
            '''
            
            # 添加日期范围参数
            start_datetime = f"{params['start_date']} 00:00:00"
            end_datetime = params['end_date']
            query_params = [start_datetime, end_datetime]
            
            console_log(f"📅 查询时间范围: {params['start_date']} 到 {params['end_date']}", 'DEBUG')
            console_log("🔍 执行数据库查询...", 'DEBUG')
            
            # 执行查询
            cursor.execute(query, query_params)
            rows = cursor.fetchall()
            from analyzers.duo_report_generator import _self_sender_ids
            own_ids = set(_self_sender_ids(conn))
            conn.close()
            
            load_time = (datetime.now() - start_time).total_seconds()
            console_log(f"📊 查询完成，获得 {len(rows)} 条原始记录 (耗时: {load_time:.2f}秒)", 'DEBUG')
            
            # 转换为字典格式（一次性预计算 _is_self 与 word_count，避免后续各分析器重复解析 raw_data）
            messages = []
            platform_count = {}
            chat_type_count = {}
            message_word_count = self._message_word_count
            is_self_message = self._is_self_message
            
            for row in rows:
                message_type = row[7] or 'text'
                message = {
                    'id': row[0],
                    'user_id': row[1],
                    'chat_type': row[2],
                    'chat_name': row[3],
                    'sender_id': row[4],
                    'message': row[5],
                    'timestamp': row[6],
                    'message_type': message_type,
                    'platform': row[8] or 'unknown',
                    'friend_name': row[9] or row[10] or '未知用户',
                    'identifier': row[11] or '',
                    'avatar_url': f'/api/users/{row[1]}/avatar',
                    'word_count': message_word_count(row[5], message_type)
                }
                message['_is_self'] = is_self_message(message, row[13] or '') or (
                    message['platform'] == 'qq' and str(row[4]) in own_ids)
                messages.append(message)
                
                # 统计平台分布
                platform = message['platform']
                platform_count[platform] = platform_count.get(platform, 0) + 1
                
                # 统计聊天类型分布
                chat_type = message['chat_type']
                chat_type_count[chat_type] = chat_type_count.get(chat_type, 0) + 1
            
            # 输出统计信息
            console_log(f"📈 平台分布: {platform_count}", 'INFO')
            console_log(f"💬 聊天类型分布: {chat_type_count}", 'INFO')
            
            logger.info(f"加载了 {len(messages)} 条消息数据 (耗时: {load_time:.2f}秒)")
            return messages, platform_count, chat_type_count
            
        except Exception as e:
            error_msg = f"❌ 加载消息数据失败: {e}"
            console_log(error_msg, 'ERROR')
            logger.error(f"加载消息数据失败: {e}")
            raise
    
    def _perform_concurrent_analysis(self, messages: List[Dict[str, Any]],
                                   params: Dict[str, Any],
                                   report_type: str,
                                   task_id: Optional[str] = None,
                                   progress=None) -> Dict[str, Any]:
        """并发执行各项分析，并按任务工作量加权上报真实进度（含深度分析子进度）。

        使用本次任务私有的线程池，而不是向全局报告线程池嵌套提交子任务，
        避免多个报告任务同时执行时互相占满 4 个线程导致排队/饥饿。
        """
        console_log("🔄 启动并发分析任务...", 'INFO')
        base_pct, span_pct, total_weight = 66, 26, 50.0
        # 权重按各任务典型耗时（基础 0.5s / 时间 0.7s / 社交 0.2s / 深度 3.6s）估算，
        # 使完成时的百分比与已消耗的真实工作量对应。
        deep_weight = 36.0
        done_weight = 0.0

        deep_progress = None
        if progress is not None:
            def deep_progress(frac, message=None):
                frac = min(max(float(frac), 0.0), 1.0)
                # 只把“已完成任务权重 + 深度分析自身进度（0.98 封顶，留给完成事件）”计入，
                # 避免其他任务尚未结束时百分比提前跳到深度分析的后期区间。
                pct = base_pct + int(round(span_pct * (done_weight + deep_weight * frac) / total_weight))
                progress(pct, message or "正在提取词云与高频词...")

        analysis_tasks = [
            ('basic_stats', "基础统计分析", self._analyze_basic_stats, (messages, params), 5.0),
            ('time_distribution', "时间分布分析", self._analyze_time_distribution, (messages, params), 7.0),
            ('social_relations', "社交关系分析", self._analyze_social_relations, (messages, params, report_type), 2.0),
            ('deep_statistics', "深度统计分析", self._analyze_deep_statistics,
             (messages, params, deep_progress), deep_weight),
        ]
        total_tasks = len(analysis_tasks)
        combined_results: Dict[str, Any] = {}
        completed_tasks = 0

        with ThreadPoolExecutor(max_workers=total_tasks, thread_name_prefix='ReportAnalyze') as executor:
            future_map = {}
            for key, task_name, func, args, weight in analysis_tasks:
                console_log(f"📋 提交分析任务: {task_name}", 'DEBUG')
                future_map[executor.submit(func, *args)] = (key, task_name, weight)

            for future in as_completed(future_map):
                key, task_name, weight = future_map[future]
                completed_tasks += 1
                try:
                    result = future.result(timeout=300)  # 5分钟超时
                    if result:
                        combined_results[key] = result
                    console_log(f"✅ 任务完成 [{completed_tasks}/{total_tasks}]: {task_name}", 'INFO')
                    logger.debug(f"分析任务 {task_name} 完成")
                except Exception as e:
                    error_msg = f"❌ 任务失败 [{completed_tasks}/{total_tasks}]: {task_name} - {e}"
                    console_log(error_msg, 'ERROR')
                    logger.error(f"分析任务 {task_name} 失败: {e}")
                    raise
                done_weight += weight
                if progress is not None:
                    pct = base_pct + int(round(span_pct * min(done_weight, total_weight) / total_weight))
                    progress(pct, f"数据分析中：{task_name} 已完成（{completed_tasks}/{total_tasks}）")

        console_log(f"🎯 并发分析完成: {completed_tasks}/{total_tasks} 个任务已返回", 'INFO')
        return combined_results
    
    def _load_wechat_group_member_counts(self) -> Dict[str, int]:
        """只读读取 Moect 本地快照 contact.db 的群成员列表数量（wxid -> 精确成员数）。"""
        try:
            local_app = os.environ.get('LOCALAPPDATA') or str(Path.home() / 'AppData' / 'Local')
            base = Path(local_app) / 'Moect' / 'archives'
            if not base.exists():
                return {}
            dbs = [p for p in base.glob('*/snapshot_*/contact/contact.db') if p.exists()]
            if not dbs:
                return {}
            latest = max(dbs, key=lambda p: p.stat().st_mtime)
            uri = 'file:' + str(latest).replace('\\', '/') + '?mode=ro'
            conn = sqlite3.connect(uri, uri=True, timeout=5)
            rows = conn.execute(
                "SELECT c.username, COUNT(m.member_id) FROM contact c "
                "JOIN chatroom_member m ON m.room_id = c.id "
                "WHERE c.username LIKE '%@chatroom' GROUP BY c.username"
            ).fetchall()
            conn.close()
            return {str(r[0]): int(r[1]) for r in rows if r[0] and r[1]}
        except Exception as exc:
            logger.warning(f"读取微信群成员数失败，回退发言人数估算: {exc}")
            return {}

    def _apply_group_scope(self, messages: List[Dict[str, Any]], threshold: int = 80):
        """应用群聊计入规则并产出“水群统计”（基于全部群消息独立统计，不受过滤影响）。

        计入主统计：私聊全部 + 我在群里发的全部 + ≤threshold 人的小群中他人发言。
        排除主统计：>threshold 人的大群中他人发送的消息。
        """
        member_map = self._load_wechat_group_member_counts()
        groups: Dict[Any, Dict[str, Any]] = {}
        for msg in messages:
            if msg.get('chat_type') != 'group':
                continue
            uid = msg.get('user_id')
            wc = int(msg.get('word_count') or 0)
            g = groups.get(uid)
            if g is None:
                raw_name = str(msg.get('chat_name') or msg.get('friend_name') or '未知群聊').strip() or '未知群聊'
                ident = str(msg.get('identifier') or '').strip()
                g = {
                    'user_id': uid, 'group_name': raw_name, 'identifier': ident,
                    'platform': msg.get('platform') or 'wechat',
                    'db_member_count': int(member_map.get(ident) or 0),
                    'speakers': set(), 'total_messages': 0, 'total_words': 0,
                    'my_messages': 0, 'my_words': 0,
                    'my_dates': set(), 'daily_my': Counter(), 'hourly_my': Counter()
                }
                groups[uid] = g
            sender = str(msg.get('sender_id') or '').strip()
            if sender:
                g['speakers'].add(sender)
            g['total_messages'] += 1
            g['total_words'] += wc
            is_self = bool(msg.get('_is_self'))
            if is_self:
                ts = str(msg.get('timestamp') or '')
                date = ts[:10]
                g['my_messages'] += 1
                g['my_words'] += wc
                if date:
                    g['my_dates'].add(date)
                    g['daily_my'][date] += 1
                if len(ts) >= 13 and ts[11:13].isdigit():
                    g['hourly_my'][int(ts[11:13])] += 1

        self._compute_group_sizes(groups, member_map, threshold)
        large_ids = {uid for uid, g in groups.items() if g['is_large']}

        scoped = []
        excluded_other = 0
        for msg in messages:
            if (msg.get('chat_type') == 'group' and not msg.get('_is_self')
                    and msg.get('user_id') in large_ids):
                excluded_other += 1
                continue
            scoped.append(msg)

        my_private_self = sum(1 for m in scoped if m.get('chat_type') == 'private' and m.get('_is_self'))
        summary = self._summarize_group_scope(
            groups, threshold, my_private_self, excluded_other, large_ids, len(scoped))
        return scoped, summary

    def _compute_group_sizes(self, groups, member_map, threshold: int = 80):
        """按快照成员数与期内发言人数确定群规模（大/小群），并计算我在群内的发言占比。"""
        for g in groups.values():
            sp_cnt = len(g['speakers'])
            db_cnt = g['db_member_count']
            size = max(db_cnt, sp_cnt)
            g['member_count'] = size
            g['size_estimated'] = db_cnt < sp_cnt
            g['size_label'] = f"{'约' if g['size_estimated'] else ''}{size}人"
            g['is_large'] = size > threshold
            g['my_share_pct'] = round(g['my_messages'] / max(1, g['total_messages']) * 100, 2)
            g['my_active_days'] = len(g['my_dates'])

    def _summarize_group_scope(self, groups, threshold: int, my_private_self: int,
                               excluded_other: int, large_ids, counted_total: int):
        """由群聊聚合结果生成“水群统计”汇总（不修改 groups，也不过滤消息）。"""
        global_daily_my = Counter()
        global_hourly_my = Counter()
        all_my_dates = set()
        for g in groups.values():
            global_daily_my.update(g['daily_my'])
            global_hourly_my.update(g['hourly_my'])
            all_my_dates |= g['my_dates']

        def row_of(g):
            return {
                'user_id': g['user_id'],
                'group_name': g['group_name'],
                'avatar': f"/api/users/{g['user_id']}/avatar",
                'member_count': g['member_count'],
                'size_label': g['size_label'],
                'size_estimated': g['size_estimated'],
                'is_large': g['is_large'],
                'total_messages': g['total_messages'],
                'my_messages': g['my_messages'],
                'my_words': g['my_words'],
                'my_share_pct': g['my_share_pct'],
                'my_active_days': g['my_active_days'],
            }

        g_list = list(groups.values())
        my_top = sorted([g for g in g_list if g['my_messages'] > 0], key=lambda x: (-x['my_messages'], -x['my_share_pct']))[:60]
        # 潜水榜：仅看大群（>80人）且群内有相当活跃度（≥100条消息）的群，按我的发言占比从低到高排
        lurk_candidates = [g for g in g_list if g['is_large'] and g['total_messages'] >= 100]
        lurk_top = sorted(lurk_candidates, key=lambda x: (x['my_share_pct'], -x['total_messages']))[:60]
        all_heat_groups = sorted(g_list, key=lambda x: -x['total_messages'])[:100]

        my_top_rows = [row_of(g) for g in my_top][:60]
        lurk_top_rows = [row_of(g) for g in lurk_top][:60]

        my_group_all = sum(g['my_messages'] for g in g_list)
        my_group_words_all = sum(g['my_words'] for g in g_list)
        my_group_in_large = sum(g['my_messages'] for g in g_list if g['is_large'])
        my_group_in_small = my_group_all - my_group_in_large
        my_total_all = my_private_self + my_group_all
        water_ratio = round(my_group_all / max(1, my_total_all) * 100, 1)
        peak_day_item = global_daily_my.most_common(1)[0] if global_daily_my else (None, 0)
        peak_hour = max(range(24), key=lambda h: global_hourly_my.get(h, 0)) if my_group_all else 0

        summary = {
            'threshold': threshold,
            'rule_text': f'私聊全算；群里我发的全算；超过 {threshold} 人的大群只算我发的，不算群友发言',
            'size_source_note': '微信群人数取自本机微信快照群成员列表（缺失时以发言去重人数估算，标「约」）；QQ 群按发言去重人数估算',
            'total_groups': len(g_list),
            'large_group_count': len(large_ids),
            'small_group_count': len(g_list) - len(large_ids),
            'excluded_other_messages': excluded_other,
            'counted_total_messages': counted_total,
            'all_group_messages': sum(g['total_messages'] for g in g_list),
            'my_group_messages': my_group_all,
            'my_group_words': my_group_words_all,
            'my_private_self_messages': my_private_self,
            'my_total_including_groups': my_total_all,
            'water_ratio_pct': water_ratio,
            'my_group_share_in_large_pct': round(my_group_in_large / max(1, my_group_all) * 100, 1),
            'my_group_in_large': my_group_in_large,
            'my_group_in_small': my_group_in_small,
            'water_active_days': len(all_my_dates),
            'peak_water_day': {'date': peak_day_item[0], 'count': peak_day_item[1]},
            'peak_water_hour': {'hour': peak_hour, 'count': global_hourly_my.get(peak_hour, 0)},
            'hourly_my_distribution': [{'hour': h, 'count': int(global_hourly_my.get(h, 0))} for h in range(24)],
            'lurk_group_count': sum(1 for g in lurk_candidates if g['my_share_pct'] < 1.0),
            'silent_large_groups': sum(1 for g in g_list if g['is_large'] and g['my_messages'] == 0),
            'my_top_groups': my_top_rows,
            'lurk_top_groups': lurk_top_rows,
            'all_group_rankings': [
                {
                    'rank': i + 1, 'group_name': g['group_name'], 'message_count': g['total_messages'],
                    'word_count': g['total_words'], 'my_messages': g['my_messages'], 'user_id': g['user_id'],
                    'avatar': f"/api/users/{g['user_id']}/avatar",
                    'size_label': g['size_label']
                }
                for i, g in enumerate(all_heat_groups)
            ]
        }
        return summary

    def _analyze_basic_stats(self, messages: List[Dict[str, Any]], params: Dict[str, Any]) -> Dict[str, Any]:
        """分析基础统计信息（输入已按群聊规则过滤后的消息）"""
        try:
            total_messages = len(messages)
            total_words = 0
            dates = set()
            private_friends = set()
            group_sessions = set()
            private_count = 0
            group_count = 0
            sent_count = 0
            sent_words = 0
            received_count = 0
            received_words = 0
            private_sent_count = 0
            private_received_count = 0
            group_sent_count = 0
            group_received_count = 0
            text_count = 0
            first_time = None
            last_time = None
            platform_stats = {}
            platform_detail = {}
            type_stats = {}
            is_self_message = self._is_self_message

            for msg in messages:
                wc = msg.get('word_count', 0)
                total_words += wc
                ts = msg.get('timestamp')
                if ts:
                    dates.add(ts[:10])
                    if first_time is None or ts < first_time:
                        first_time = ts
                    if last_time is None or ts > last_time:
                        last_time = ts
                is_self = is_self_message(msg)
                chat_type = msg.get('chat_type')
                if chat_type == 'private':
                    private_friends.add(msg['friend_name'])
                    private_count += 1
                    if is_self:
                        private_sent_count += 1
                    else:
                        private_received_count += 1
                elif chat_type == 'group':
                    group_sessions.add(msg.get('user_id'))
                    group_count += 1
                    if is_self:
                        group_sent_count += 1
                    else:
                        group_received_count += 1
                if is_self:
                    sent_count += 1
                    sent_words += wc
                else:
                    received_count += 1
                    received_words += wc
                msg_type = msg.get('message_type')
                if msg_type in ('text', 'reply'):
                    text_count += 1
                platform = msg['platform']
                platform_stats[platform] = platform_stats.get(platform, 0) + 1
                detail = platform_detail.get(platform)
                if detail is None:
                    detail = platform_detail[platform] = {'total': 0, 'sent': 0, 'received': 0, 'words': 0, 'sent_words': 0, 'received_words': 0}
                detail['total'] += 1
                detail['words'] += wc
                if is_self:
                    detail['sent'] += 1
                    detail['sent_words'] += wc
                else:
                    detail['received'] += 1
                    detail['received_words'] += wc
                type_stats[msg_type] = type_stats.get(msg_type, 0) + 1

            active_days = len(dates)
            return {
                'total_messages': total_messages,
                'total_words': total_words,
                'active_days': active_days,
                'friends_count': len(private_friends),
                'private_friends_count': len(private_friends),
                'group_sessions_count': len(group_sessions),
                'platform_distribution': platform_stats,
                'platform_detail': platform_detail,
                'type_distribution': type_stats,
                'sent_messages': sent_count,
                'sent_words': sent_words,
                'received_messages': received_count,
                'received_words': received_words,
                'private_sent_messages': private_sent_count,
                'private_received_messages': private_received_count,
                'group_sent_messages': group_sent_count,
                'group_received_messages': group_received_count,
                'private_messages': private_count,
                'group_messages': group_count,
                'text_messages': text_count,
                'avg_words_per_message': round(total_words / total_messages, 2) if total_messages else 0,
                'avg_messages_per_active_day': round(total_messages / active_days, 2) if active_days else 0,
                'first_message_at': first_time,
                'last_message_at': last_time
            }
            
        except Exception as e:
            logger.error(f"基础统计分析失败: {e}")
            return {}
    
    def _analyze_time_distribution(self, messages: List[Dict[str, Any]], params: Dict[str, Any]) -> Dict[str, Any]:
        """分析时间分布"""
        try:
            # 24小时分布
            hourly_dist = [0] * 24
            hourly_platform = {hour: defaultdict(int) for hour in range(24)}
            hourly_direction = {hour: {'sent': 0, 'received': 0} for hour in range(24)}
            daily_messages = {}
            daily_words = defaultdict(int)
            daily_platform = defaultdict(lambda: defaultdict(int))
            weekly_messages = defaultdict(int)
            monthly_messages = {}
            monthly_platform = defaultdict(lambda: defaultdict(int))
            weekday_names = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
            weekday_messages = {name: 0 for name in weekday_names}
            # 按日期字符串缓存 (weekday_index, iso_week_key)：一年最多 366 个日期，
            # 避免对 25 万条消息重复 fromisoformat / isocalendar（原实现每条两次 isocalendar）。
            date_info_cache = {}
            is_self_message = self._is_self_message

            for msg in messages:
                timestamp = msg.get('timestamp') or ''
                try:
                    date = timestamp[:10]
                    info = date_info_cache.get(date)
                    if info is None:
                        d = datetime.strptime(date, '%Y-%m-%d')
                        iso = d.isocalendar()
                        info = (d.weekday(), f'{iso[0]}-W{iso[1]:02d}')
                        date_info_cache[date] = info
                    hour = int(timestamp[11:13])
                    platform = msg.get('platform', 'unknown')
                    if 0 <= hour <= 23:
                        hourly_dist[hour] += 1
                        hourly_platform[hour][platform] += 1
                        if is_self_message(msg):
                            hourly_direction[hour]['sent'] += 1
                        else:
                            hourly_direction[hour]['received'] += 1
                    daily_messages[date] = daily_messages.get(date, 0) + 1
                    daily_words[date] += msg.get('word_count', 0)
                    daily_platform[date][platform] += 1
                    month = timestamp[:7]
                    monthly_messages[month] = monthly_messages.get(month, 0) + 1
                    monthly_platform[month][platform] += 1
                    weekday_idx, weekly_key = info
                    weekly_messages[weekly_key] += 1
                    weekday_messages[weekday_names[weekday_idx]] += 1
                except (ValueError, IndexError, TypeError):
                    continue
            
            busiest_hour = max(enumerate(hourly_dist), key=lambda x: x[1]) if hourly_dist else (0, 0)
            quietest_hour = min(enumerate(hourly_dist), key=lambda x: x[1]) if hourly_dist else (0, 0)
            busiest_day = max(daily_messages.items(), key=lambda x: x[1]) if daily_messages else (None, 0)
            busiest_month = max(monthly_messages.items(), key=lambda x: x[1]) if monthly_messages else (None, 0)
            
            return {
                'hourly_distribution': [{'hour': i, 'count': count} for i, count in enumerate(hourly_dist)],
                'hourly_platform_distribution': [{'hour': hour, **dict(values)} for hour, values in hourly_platform.items()],
                'hourly_direction_distribution': [{'hour': hour, **values} for hour, values in hourly_direction.items()],
                'daily_distribution': [{'date': date, 'count': count, 'words': daily_words.get(date, 0), **dict(daily_platform.get(date, {}))} for date, count in sorted(daily_messages.items())],
                'weekly_distribution': [{'week': week, 'count': count} for week, count in sorted(weekly_messages.items())],
                'weekday_distribution': [{'weekday': day, 'count': count} for day, count in weekday_messages.items()],
                'monthly_distribution': [{'month': month, 'count': count, **dict(monthly_platform.get(month, {}))} for month, count in sorted(monthly_messages.items())],
                'summary': {
                    'busiest_hour': {'hour': busiest_hour[0], 'count': busiest_hour[1]},
                    'quietest_hour': {'hour': quietest_hour[0], 'count': quietest_hour[1]},
                    'busiest_day': {'date': busiest_day[0], 'count': busiest_day[1]},
                    'busiest_month': {'month': busiest_month[0], 'count': busiest_month[1]}
                }
            }
            
        except Exception as e:
            logger.error(f"时间分布分析失败: {e}")
            return {}
    
    def _analyze_social_relations(self, messages: List[Dict[str, Any]], params: Dict[str, Any], report_type: str) -> Dict[str, Any]:
        """分析社交关系"""
        try:
            friend_stats = {}
            private_message_count = 0
            group_stats = defaultdict(lambda: {'message_count': 0, 'word_count': 0, 'user_id': None, 'avatar': ''})
            is_self_message = self._is_self_message

            # 统计每个好友的消息数和字数
            for msg in messages:
                if msg.get('chat_type') == 'group':
                    group_name = msg.get('chat_name') or msg.get('friend_name') or '未知群聊'
                    if not group_stats[group_name].get('user_id'):
                        group_stats[group_name]['user_id'] = msg.get('user_id')
                        group_stats[group_name]['avatar'] = msg.get('avatar_url', '')
                    group_stats[group_name]['message_count'] += 1
                    group_stats[group_name]['word_count'] += msg.get('word_count', 0)
                    continue
                private_message_count += 1
                friend_name = msg['friend_name']
                if friend_name not in friend_stats:
                    friend_stats[friend_name] = {
                        'message_count': 0,
                        'word_count': 0,
                        'sent_count': 0,
                        'received_count': 0,
                        'sent_words': 0,
                        'received_words': 0,
                        'platforms': set(),
                        'user_id': msg.get('user_id'),
                        'avatar': msg.get('avatar_url', ''),
                        'first_message': msg['timestamp'],
                        'last_message': msg['timestamp']
                    }
                
                stats = friend_stats[friend_name]
                if not stats.get('avatar') and msg.get('avatar_url'):
                    stats['avatar'] = msg.get('avatar_url')
                stats['message_count'] += 1
                stats['word_count'] += msg.get('word_count', 0)
                stats['platforms'].add(msg.get('platform', 'unknown'))
                if is_self_message(msg):
                    stats['sent_count'] += 1
                    stats['sent_words'] += msg.get('word_count', 0)
                else:
                    stats['received_count'] += 1
                    stats['received_words'] += msg.get('word_count', 0)
                
                if msg['timestamp'] < stats['first_message']:
                    stats['first_message'] = msg['timestamp']
                if msg['timestamp'] > stats['last_message']:
                    stats['last_message'] = msg['timestamp']
            
            for stats in friend_stats.values():
                stats['avg_length'] = stats['word_count'] / stats['message_count'] if stats['message_count'] else 0
                stats['sent_ratio'] = round(stats['sent_count'] / stats['message_count'] * 100, 2) if stats['message_count'] else 0
                stats['platforms'] = '+'.join(sorted(stats['platforms']))
            
            ranking_limit = params.get('ranking_limit', 20)
            sorted_friends = sorted(friend_stats.items(), key=lambda x: x[1]['message_count'], reverse=True)
            top_friends = sorted_friends[:ranking_limit]
            
            rankings = []
            for rank, (friend_name, stats) in enumerate(top_friends, 1):
                rankings.append({
                    'rank': rank,
                    'friend_name': friend_name,
                    'message_count': stats['message_count'],
                    'word_count': stats['word_count'],
                    'sent_count': stats['sent_count'],
                    'received_count': stats['received_count'],
                    'sent_ratio': stats['sent_ratio'],
                    'user_id': stats.get('user_id'),
                    'avatar': stats.get('avatar', ''),
                    'platforms': stats['platforms'],
                    'avg_length': round(stats['avg_length'], 2),
                    'first_message': stats['first_message'],
                    'last_message': stats['last_message']
                })
            
            def rank_by(field, reverse=True):
                return [
                    {
                        'rank': i + 1, 'friend_name': name, 'value': stats[field],
                        'message_count': stats['message_count'],
                        'user_id': stats.get('user_id'), 'avatar': stats.get('avatar', ''),
                        'platforms': stats.get('platforms', ''),
                    }
                    for i, (name, stats) in enumerate(sorted(friend_stats.items(), key=lambda x: x[1][field], reverse=reverse)[:ranking_limit])
                ]
            
            return {
                'rankings': rankings,
                'total_friends': len(friend_stats),
                'by_sent': rank_by('sent_count'),
                'by_received': rank_by('received_count'),
                'by_words': rank_by('word_count'),
                'high_send_ratio': [
                    {'friend_name': name, 'sent_ratio': stats['sent_ratio'], 'sent_count': stats['sent_count'], 'received_count': stats['received_count'], 'user_id': stats.get('user_id'), 'avatar': stats.get('avatar', '')}
                    for name, stats in sorted(friend_stats.items(), key=lambda x: x[1]['sent_ratio'], reverse=True)[:ranking_limit]
                ],
                'low_send_ratio': [
                    {'friend_name': name, 'sent_ratio': stats['sent_ratio'], 'sent_count': stats['sent_count'], 'received_count': stats['received_count'], 'user_id': stats.get('user_id'), 'avatar': stats.get('avatar', '')}
                    for name, stats in sorted(friend_stats.items(), key=lambda x: x[1]['sent_ratio'])[:ranking_limit]
                ],
                'group_rankings': [
                    {'rank': i + 1, 'group_name': name, **stats}
                    for i, (name, stats) in enumerate(sorted(group_stats.items(), key=lambda x: x[1]['message_count'], reverse=True)[:ranking_limit])
                ],
                'private_message_count': private_message_count
            }
            
        except Exception as e:
            logger.error(f"社交关系分析失败: {e}")
            return {}
    
    def _message_word_count(self, message: Any, message_type: str = 'text') -> int:
        """文本字数统计：统计 text/reply/forward，reply 去除引用片段。"""
        return _count_words(message, message_type)

    def _is_self_message(self, msg: Dict[str, Any], raw_data: Any = None) -> bool:
        """判断是否本人发送：微信优先使用 raw_data.isSend，其他平台再按 sender_id 约定判断。

        优先读取 _load_messages 预计算的 _is_self 缓存，避免各分析器重复 json.loads(raw_data)。
        """
        cached = msg.get('_is_self')
        if cached is not None:
            return cached
        platform = str(msg.get('platform') or '').strip().lower()
        if raw_data is None:
            raw_data = msg.get('raw_data')
        if platform == 'wechat' and raw_data:
            try:
                raw = json.loads(raw_data) if isinstance(raw_data, str) else raw_data
                # Moect 导出 / MCP 同步格式
                if isinstance(raw.get('is_sender'), bool):
                    return raw['is_sender']
                if raw.get('direction') in ('outgoing', 'incoming'):
                    return raw['direction'] == 'outgoing'
                is_send = raw.get('isSend')
                if isinstance(is_send, bool):
                    return is_send
                if isinstance(is_send, (int, float)):
                    return int(is_send) == 1
                if isinstance(is_send, str) and is_send.strip() != '':
                    return is_send.strip().lower() in {'1', 'true', 'yes', 'y'}
            except Exception:
                pass

        sender_id = str(msg.get('sender_id') or '').strip().lower()
        if sender_id in {'self', 'me', '我'}:
            return True
        if sender_id == '':
            return platform != 'wechat'
        # users.identifier is the other party (or the group), never the local account.
        return False

    def _safe_datetime(self, value: Any) -> Optional[datetime]:
        if not value:
            return None
        s = str(value).strip()
        try:
            if len(s) in (10, 19):
                return datetime.fromisoformat(s)
        except Exception:
            pass
        try:
            return datetime.fromisoformat(s.replace('Z', '+00:00').replace(' ', 'T'))
        except Exception:
            return None

    def _format_duration(self, seconds: float) -> str:
        if not seconds:
            return '0秒'
        seconds = int(seconds)
        if seconds < 60:
            return f'{seconds}秒'
        if seconds < 3600:
            return f'{seconds // 60}分{seconds % 60}秒'
        if seconds < 86400:
            return f'{seconds // 3600}小时{(seconds % 3600) // 60}分'
        return f'{seconds // 86400}天{(seconds % 86400) // 3600}小时'

    def _length_stats(self, lengths: List[int]) -> Dict[str, Any]:
        values = sorted([v for v in lengths if v is not None])
        if not values:
            return {'count': 0, 'total': 0, 'avg': 0, 'median': 0, 'min': 0, 'max': 0}
        mid = len(values) // 2
        median = values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2
        return {'count': len(values), 'total': sum(values), 'avg': round(sum(values) / len(values), 2), 'median': round(median, 2), 'min': values[0], 'max': values[-1]}

    def _extract_keywords(self, texts: List[str], limit: int = 50) -> List[Dict[str, Any]]:
        try:
            from analyzers.keyword_utils import extract_keywords_from_texts
            return extract_keywords_from_texts(texts, limit=limit)
        except Exception as exc:
            logger.warning(f"关键词清洗抽取降级: {exc}")
            from analyzers.keyword_utils import is_valid_keyword
            counter = Counter()
            for text in texts or []:
                for word in re.findall(r'[一-龥]{2,8}', str(text)):
                    if is_valid_keyword(word):
                        counter[word] += 1
            return [{'word': word, 'weight': count, 'frequency': count, 'count': count} for word, count in counter.most_common(limit)]

    def _analyze_deep_statistics(self, messages: List[Dict[str, Any]], params: Dict[str, Any],
                                 progress_cb=None) -> Dict[str, Any]:
        """参考旧版报告并补充更全面的高级统计（单遍扫描 + 一次分词多组词云）。

        progress_cb: 可选回调 progress_cb(fraction(0~1), message)，用于上报词云/统计子进度。
        """
        def _sub(frac, message=None):
            if progress_cb is not None:
                progress_cb(frac, message)
        try:
            friend_timelines = defaultdict(list)
            daily_best = defaultdict(Counter)
            monthly_best = defaultdict(Counter)
            hourly_best = {hour: Counter() for hour in range(24)}
            active_dates = set()
            keyword_items = []
            length_all = []
            length_sent = []
            length_received = []
            is_self_message = self._is_self_message
            safe_datetime = self._safe_datetime
            tags_sent = ('all', 'sent')
            tags_received = ('all', 'received')
            longest_heap = []  # (word_count, -序号, msg)，保留字数最多的 10 条，避免对 30 万条消息整体排序
            seq = 0

            for msg in messages:
                is_self = msg.get('_is_self')
                if is_self is None:
                    is_self = is_self_message(msg)
                chat_type = msg.get('chat_type')
                msg_type = msg.get('message_type')
                if msg_type in ('text', 'reply'):
                    wc = msg.get('word_count', 0)
                    length_all.append(wc)
                    if is_self:
                        length_sent.append(wc)
                        keyword_items.append((msg.get('message') or '', tags_sent))
                    else:
                        # messages 已按群聊规则预过滤：包含私聊对方与 ≤80 人小群的他人消息
                        length_received.append(wc)
                        keyword_items.append((msg.get('message') or '', tags_received))
                    if len(longest_heap) < 10:
                        heapq.heappush(longest_heap, (wc, -seq, msg))
                    elif wc > longest_heap[0][0]:
                        heapq.heapreplace(longest_heap, (wc, -seq, msg))
                    seq += 1
                if chat_type != 'private':
                    continue
                friend = msg.get('friend_name') or '未知用户'
                timestamp = msg.get('timestamp') or ''
                dt = safe_datetime(timestamp)
                friend_timelines[friend].append((timestamp, dt, is_self))
                try:
                    date = timestamp[:10]
                    month = timestamp[:7]
                    hour = int(timestamp[11:13])
                    daily_best[date][friend] += 1
                    monthly_best[month][friend] += 1
                    if 0 <= hour <= 23:
                        hourly_best[hour][friend] += 1
                    active_dates.add(date)
                except Exception:
                    continue

            # 每个好友的时间线只排序一次，供回复间隔/连聊统计共用
            for rows in friend_timelines.values():
                rows.sort(key=lambda item: item[0] or '')

            _sub(0.06, "正在清洗文本并抽取高频词...")
            # 一次清洗 + 一次分词同时得到 全部 / 我发送 / 我接收 三组词云
            def kw_progress(frac, message=None):
                _sub(0.10 + 0.86 * min(max(float(frac), 0.0), 1.0), message or "正在分词提取词云...")
            try:
                from analyzers.keyword_utils import extract_keywords_for_groups
                keyword_groups = extract_keywords_for_groups(keyword_items, limit=50, on_progress=kw_progress)
            except Exception as exc:
                logger.warning(f"多组关键词抽取降级: {exc}")
                keyword_groups = {}
                for tag in ('all', 'sent', 'received'):
                    sub_texts = [str(text or '') for text, tags in keyword_items if tag in tags]
                    keyword_groups[tag] = self._extract_keywords(sub_texts, 50)
            _sub(0.98, "正在整理词云结果...")
            longest_rows = sorted(longest_heap, key=lambda item: (-item[0], -item[1]))

            return {
                'message_length': {
                    'overall': self._length_stats(length_all),
                    'sent': self._length_stats(length_sent),
                    'received': self._length_stats(length_received),
                    'longest_messages': [
                        {'friend_name': msg.get('friend_name'), 'timestamp': msg.get('timestamp'), 'word_count': msg.get('word_count', 0), 'message': str(msg.get('message') or '')[:160]}
                        for _wc, _neg, msg in longest_rows
                    ]
                },
                'best_friends': {
                    'daily': self._best_counter_rows(daily_best, 'date', 60),
                    'monthly': self._best_counter_rows(monthly_best, 'month', 36),
                    'hourly': [
                        {'hour': hour, 'friend_name': counter.most_common(1)[0][0], 'count': counter.most_common(1)[0][1]} if counter else {'hour': hour, 'friend_name': '无', 'count': 0}
                        for hour, counter in hourly_best.items()
                    ]
                },
                'reply_time': self._calculate_reply_stats(friend_timelines),
                'conversation': self._calculate_conversation_stats(friend_timelines),
                'vocabulary': {
                    'all_keywords': keyword_groups.get('all', []),
                    'sent_keywords': keyword_groups.get('sent', []),
                    'received_keywords': keyword_groups.get('received', [])
                },
                'activity': {'longest_active_streak_days': self._longest_streak(active_dates), 'active_date_count': len(active_dates)}
            }
        except Exception as e:
            logger.error(f"深度统计分析失败: {e}")
            return {}

    def _best_counter_rows(self, counters: Dict[str, Counter], key_name: str, limit: int) -> List[Dict[str, Any]]:
        rows = []
        for key in sorted(counters.keys(), reverse=True)[:limit]:
            counter = counters[key]
            if counter:
                name, count = counter.most_common(1)[0]
                rows.append({key_name: key, 'friend_name': name, 'count': count})
        return rows

    def _calculate_reply_stats(self, friend_timelines: Dict[str, List[tuple]]) -> Dict[str, Any]:
        """根据已排序的时间线 (timestamp, datetime, is_self) 计算回复间隔。"""
        self_reply = defaultdict(list)
        friend_reply = defaultdict(list)
        for friend, rows in friend_timelines.items():
            prev_self = None
            prev_dt = None
            for _ts, dt, is_self in rows:
                if prev_self is not None and prev_self != is_self and prev_dt is not None and dt is not None:
                    diff = (dt - prev_dt).total_seconds()
                    if 0 < diff < 86400:
                        (self_reply if is_self else friend_reply)[friend].append(diff)
                prev_self = is_self
                prev_dt = dt

        def stats(times: List[float]) -> Dict[str, Any]:
            values = sorted(times)
            if not values:
                return {'avg_seconds': 0, 'median_seconds': 0, 'count': 0, 'avg_text': '0秒', 'median_text': '0秒'}
            mid = len(values) // 2
            median = values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2
            avg = sum(values) / len(values)
            return {'avg_seconds': round(avg, 1), 'median_seconds': round(median, 1), 'count': len(values), 'avg_text': self._format_duration(avg), 'median_text': self._format_duration(median)}

        def build(times_map):
            ranking = []
            all_times = []
            for friend, times in times_map.items():
                if times:
                    all_times.extend(times)
                    ranking.append({'friend_name': friend, **stats(times)})
            ranking.sort(key=lambda item: item['avg_seconds'])
            return {'overall': stats(all_times), 'ranking': ranking[:20]}
        return {'my_reply': build(self_reply), 'friend_reply': build(friend_reply)}

    def _calculate_conversation_stats(self, friend_timelines: Dict[str, List[tuple]]) -> Dict[str, Any]:
        """根据已排序的时间线计算最大连续发言数（30 分钟内连发视为同一段）。"""
        rows = []
        for friend, timeline in friend_timelines.items():
            gaps = []
            current_len = 0
            max_burst = 0
            last_time = None
            for _ts, curr_time, _is_self in timeline:
                if not curr_time:
                    continue
                if last_time is None or (curr_time - last_time).total_seconds() <= 1800:
                    current_len += 1
                else:
                    max_burst = max(max_burst, current_len)
                    gaps.append((curr_time - last_time).total_seconds())
                    current_len = 1
                last_time = curr_time
            max_burst = max(max_burst, current_len)
            rows.append({'friend_name': friend, 'message_count': len(timeline), 'max_continuous_messages': max_burst, 'avg_gap_text': self._format_duration(sum(gaps) / len(gaps)) if gaps else '0秒'})
        rows.sort(key=lambda item: item['max_continuous_messages'], reverse=True)
        return {'burst_rankings': rows[:20]}

    def _longest_streak(self, date_strings: set) -> int:
        dates = []
        for date in date_strings:
            dt = self._safe_datetime(date)
            if dt:
                dates.append(dt.date())
        if not dates:
            return 0
        dates.sort()
        best = current = 1
        for prev, curr in zip(dates, dates[1:]):
            if (curr - prev).days == 1:
                current += 1
            elif curr != prev:
                best = max(best, current)
                current = 1
        return max(best, current)

    def _aggregate_results(self, analysis_results: Dict[str, Any], report_type: str, params: Dict[str, Any]) -> Dict[str, Any]:
        """聚合分析结果"""
        try:
            aggregated = {
                'report_type': report_type,
                'generated_at': datetime.now().isoformat(),
                'period': {
                    'start_date': params['start_date'],
                    'end_date': params['end_date']
                },
                'parameters': {
                    'ranking_limit': params.get('ranking_limit', 20),
                    'enable_ai': params.get('enable_ai', False)
                }
            }
            
            # 合并各项分析结果并重命名字段以匹配前端期望
            if 'basic_stats' in analysis_results:
                aggregated['basic_stats'] = analysis_results['basic_stats']
            if 'time_distribution' in analysis_results:
                aggregated['time_analysis'] = analysis_results['time_distribution']
            if 'social_relations' in analysis_results:
                aggregated['social_analysis'] = analysis_results['social_relations']
            if 'deep_statistics' in analysis_results:
                aggregated['deep_statistics'] = analysis_results['deep_statistics']
            if 'group_analysis' in analysis_results and analysis_results['group_analysis']:
                ga = analysis_results['group_analysis']
                aggregated['group_analysis'] = ga
                # 群聊热度榜展示群内全部消息热度（不受大群他人消息过滤影响），避免大群热度失真
                if isinstance(aggregated.get('social_analysis'), dict):
                    aggregated['social_analysis']['group_rankings'] = ga.get('all_group_rankings', [])[:int(params.get('ranking_limit', 20) or 20)]
                    aggregated['social_analysis']['group_rankings_source'] = 'all_group_messages'

            try:
                from processors.avatar_service import normalize_report_avatars
                aggregated = normalize_report_avatars(aggregated)
            except Exception as avatar_err:
                logger.warning(f"报告头像归一化跳过: {avatar_err}")
            return aggregated
            
        except Exception as e:
            logger.error(f"结果聚合失败: {e}")
            return {}
    
    @staticmethod
    def _perform_ai_analysis(stats: Dict[str, Any]) -> Dict[str, Any]:
        from analyzers.ai_analyzer import AIConfigManager, NVIDIAAnalyzer
        settings = AIConfigManager.load_config()
        if not settings.get('api_key'):
            return {'error': '请先在设置中填写 AI 密钥。'}
        return NVIDIAAnalyzer.configured(settings).summarize_counts(stats)

    def _save_report(self, report_data: Dict[str, Any], params: Dict[str, Any]) -> str:
        """保存报告数据（统一走 ReportStorage，复用同一套建表与写入逻辑）。"""
        try:
            from reports.storage import get_global_report_storage
            report_id = get_global_report_storage().save_report(report_data, params)
            logger.info(f"报告已保存，ID: {report_id}")
            return report_id
        except Exception as e:
            logger.error(f"保存报告失败: {e}")
            raise

    def get_duo_candidate_users(self, current_user: str = None) -> List[Dict[str, Any]]:
        """
        获取双人报告候选用户
        
        Args:
            current_user: 当前用户名称（可选）
            
        Returns:
            List[Dict[str, Any]]: 候选用户列表
        """
        try:
            duo_analyzer = get_global_enhanced_duo_analyzer()
            candidates = duo_analyzer.get_candidate_users(current_user)
            return candidates
        except Exception as e:
            logger.error(f"获取候选用户失败: {e}")
            return []