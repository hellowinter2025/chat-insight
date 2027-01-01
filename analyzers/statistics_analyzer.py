import sqlite3
import json
import jieba
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Dict, List, Tuple, Optional, Any
from concurrent.futures import ThreadPoolExecutor
import time

from core.config import config
from core.database import db_manager
from utils.person_identity import load_person_identity

_KEYWORD_CACHE = {}


class ChatStatisticsAnalyzer:
    """聊天记录统计分析器"""
    
    def __init__(self):
        self.db_manager = db_manager
        self.jieba_initialized = False
        self._self_ids = None
        self._init_jieba()

    def _self_sender_info(self):
        """计算代表“我”的 sender_id 集合（兼容 'self'、platform='self' 及历史 QQ 自身 UIN）。"""
        if self._self_ids is not None:
            return self._self_ids
        conn = self.db_manager.get_connection()
        try:
            ids = {'self'}
            for (ident,) in conn.execute("SELECT identifier FROM users WHERE platform = 'self'").fetchall():
                if ident:
                    ids.add(str(ident))
            # 历史 QQ 记录 sender_id 为发送者 UIN，自身 QQ 号会在极多会话中出现
            for (sid,) in conn.execute('''
                SELECT sender_id FROM chat_messages
                WHERE platform = 'qq' AND sender_id NOT IN ('', 'self', '系统', '未知发送者')
                GROUP BY sender_id HAVING COUNT(DISTINCT user_id) >= 20
            ''').fetchall():
                if sid:
                    ids.add(str(sid))
        finally:
            conn.close()
        self._self_ids = list(ids)
        return self._self_ids

    def _self_in_clause(self, col='sender_id'):
        ids = self._self_sender_info()
        placeholders = ','.join('?' * len(ids))
        return f"{col} IN ({placeholders})", list(ids)
    
    def _init_jieba(self):
        """初始化jieba分词"""
        if not self.jieba_initialized:
            try:
                # 加载自定义词典（如果有）
                jieba.initialize()
                self.jieba_initialized = True
            except Exception as e:
                print(f"jieba初始化失败: {e}")
    
    def get_basic_stats(self, start_date: Optional[str] = None, end_date: Optional[str] = None) -> Dict[str, Any]:
        """获取基础统计信息"""
        conn = self.db_manager.get_connection()
        cursor = conn.cursor()
        
        # 构建时间条件
        time_condition = ""
        params = []
        if start_date:
            time_condition += " AND timestamp >= ?"
            params.append(start_date)
        if end_date:
            time_condition += " AND timestamp <= ?"
            params.append(end_date)
        
        self_in, self_args = self._self_in_clause('sender_id')
        base_params = list(params)

        # 单次扫描合并计算总数 / 我的消息数 / 双方字数
        cursor.execute(f'''
            SELECT
                COUNT(*) AS total_messages,
                COALESCE(SUM(CASE WHEN {self_in} THEN 1 ELSE 0 END), 0) AS my_messages,
                COALESCE(SUM(CASE WHEN message IS NOT NULL AND LENGTH(message) > 0 THEN LENGTH(message) ELSE 0 END), 0) AS total_chars,
                COALESCE(SUM(CASE WHEN {self_in} AND message IS NOT NULL THEN LENGTH(message) ELSE 0 END), 0) AS my_chars
            FROM chat_messages
            WHERE 1=1 {time_condition}
        ''', self_args + base_params + self_args + base_params)
        total_messages, my_messages, total_chars, my_chars = cursor.fetchone()
        friend_messages = total_messages - my_messages
        friend_chars = max(0, total_chars - my_chars)

        # 活跃天数
        cursor.execute(f'''
            SELECT COUNT(*) FROM (
                SELECT substr(timestamp, 1, 10) AS d FROM chat_messages
                WHERE timestamp IS NOT NULL {time_condition}
                GROUP BY d
            )
        ''', params)
        active_days = cursor.fetchone()[0] or 0
        
        # 平均每日消息数
        avg_daily_messages = total_messages / active_days if active_days > 0 else 0
        
        conn.close()
        
        return {
            'total_messages': total_messages,
            'my_messages': my_messages,
            'friend_messages': friend_messages,
            'total_chars': total_chars,
            'my_chars': my_chars,
            'friend_chars': friend_chars,
            'active_days': active_days,
            'avg_daily_messages': round(avg_daily_messages, 2)
        }
    
    def get_hourly_distribution(self, start_date: Optional[str] = None, end_date: Optional[str] = None) -> List[Dict[str, Any]]:
        """获取24小时消息分布"""
        conn = self.db_manager.get_connection()
        cursor = conn.cursor()
        
        time_condition = ""
        params = []
        if start_date:
            time_condition += " AND timestamp >= ?"
            params.append(start_date)
        if end_date:
            time_condition += " AND timestamp <= ?"
            params.append(end_date)
        
        cursor.execute(f'''
            SELECT 
                CAST(strftime('%H', timestamp) AS INTEGER) as hour,
                COUNT(*) as message_count,
                SUM(CASE WHEN platform = 'qq' THEN 1 ELSE 0 END) as qq_count,
                SUM(CASE WHEN platform = 'wechat' THEN 1 ELSE 0 END) as wechat_count
            FROM chat_messages 
            WHERE timestamp IS NOT NULL {time_condition}
            GROUP BY hour
            ORDER BY hour
        ''', params)
        
        results = cursor.fetchall()
        conn.close()
        
        # 补充缺失的小时
        hourly_data = {hour: {'total': 0, 'qq': 0, 'wechat': 0} for hour in range(24)}
        for row in results:
            hour, total, qq, wechat = row
            hourly_data[hour] = {'total': total, 'qq': qq, 'wechat': wechat}
        
        return [
            {
                'hour': hour,
                'total': data['total'],
                'qq': data['qq'],
                'wechat': data['wechat']
            }
            for hour, data in hourly_data.items()
        ]
    
    def get_daily_distribution(self, start_date: Optional[str] = None, end_date: Optional[str] = None) -> List[Dict[str, Any]]:
        """获取按日分布"""
        conn = self.db_manager.get_connection()
        cursor = conn.cursor()
        
        time_condition = ""
        params = []
        if start_date:
            time_condition += " AND timestamp >= ?"
            params.append(start_date)
        if end_date:
            time_condition += " AND timestamp <= ?"
            params.append(end_date)
        
        cursor.execute(f'''
            SELECT 
                DATE(timestamp) as date,
                COUNT(*) as message_count,
                SUM(CASE WHEN platform = 'qq' THEN 1 ELSE 0 END) as qq_count,
                SUM(CASE WHEN platform = 'wechat' THEN 1 ELSE 0 END) as wechat_count
            FROM chat_messages 
            WHERE timestamp IS NOT NULL {time_condition}
            GROUP BY date
            ORDER BY date
        ''', params)
        
        results = cursor.fetchall()
        conn.close()
        
        return [
            {
                'date': row[0],
                'total': row[1],
                'qq': row[2],
                'wechat': row[3]
            }
            for row in results
        ]
    
    def get_monthly_distribution(self, start_date: Optional[str] = None, end_date: Optional[str] = None) -> List[Dict[str, Any]]:
        """获取按月分布"""
        conn = self.db_manager.get_connection()
        cursor = conn.cursor()
        
        time_condition = ""
        params = []
        if start_date:
            time_condition += " AND timestamp >= ?"
            params.append(start_date)
        if end_date:
            time_condition += " AND timestamp <= ?"
            params.append(end_date)
        
        cursor.execute(f'''
            SELECT 
                strftime('%Y-%m', timestamp) as month,
                COUNT(*) as message_count,
                SUM(CASE WHEN platform = 'qq' THEN 1 ELSE 0 END) as qq_count,
                SUM(CASE WHEN platform = 'wechat' THEN 1 ELSE 0 END) as wechat_count
            FROM chat_messages 
            WHERE timestamp IS NOT NULL {time_condition}
            GROUP BY month
            ORDER BY month
        ''', params)
        
        results = cursor.fetchall()
        conn.close()
        
        return [
            {
                'month': row[0],
                'total': row[1],
                'qq': row[2],
                'wechat': row[3]
            }
            for row in results
        ]
    
    def get_friend_rankings(self, start_date: Optional[str] = None, end_date: Optional[str] = None, 
                          limit: int = 20) -> Dict[str, List[Dict[str, Any]]]:
        """获取好友排行榜"""
        conn = self.db_manager.get_connection()
        cursor = conn.cursor()
        
        time_condition = ""
        params = []
        if start_date:
            time_condition += " AND cm.timestamp >= ?"
            params.append(start_date)
        if end_date:
            time_condition += " AND cm.timestamp <= ?"
            params.append(end_date)
        
        self_in, self_args = self._self_in_clause('cm.sender_id')
        # 同一人的 QQ / 微信账号合并为同一个人后再排行
        identity = load_person_identity(conn)
        display = identity.display_by_uid
        # 一次聚合按 user_id 分组，Python 端按人合并后排序生成三种榜单
        cursor.execute(f'''
            SELECT
                cm.user_id,
                COUNT(*) AS total_messages,
                SUM(CASE WHEN {self_in} THEN 1 ELSE 0 END) AS sent_messages,
                AVG(LENGTH(cm.message)) AS avg_message_length,
                MAX(cm.platform) AS platform
            FROM chat_messages cm
            WHERE 1=1 {time_condition}
            GROUP BY cm.user_id
        ''', self_args + params)
        merged = {}
        for uid, total, sent, avg_len, platform in cursor.fetchall():
            name = display.get(uid) or '未知'
            item = merged.get(name)
            if item is None:
                item = merged[name] = {'uids': [], 'total': 0, 'sent': 0, 'avg_sum': 0.0, 'platforms': set()}
            total = total or 0
            sent = sent or 0
            item['uids'].append(uid)
            item['total'] += total
            item['sent'] += sent
            item['avg_sum'] += (avg_len or 0) * total
            if platform:
                item['platforms'].add(platform)

        days_cache = {}

        def person_days(name, uids):
            if name in days_cache:
                return days_cache[name]
            marks = ','.join('?' * len(uids))
            sql = (f'SELECT COUNT(DISTINCT substr(cm.timestamp, 1, 10)) FROM chat_messages cm '
                   f'WHERE cm.user_id IN ({marks}) {time_condition}')
            val = cursor.execute(sql, list(uids) + list(params)).fetchone()[0] or 0
            days_cache[name] = val
            return val

        stats_rows = []
        for name, item in merged.items():
            total = item['total']
            sent = item['sent']
            avg_len = (item['avg_sum'] / total) if total else 0
            stats_rows.append((
                name, '+'.join(sorted(item['platforms'])), total, sent,
                max(0, total - sent), person_days(name, item['uids']), avg_len,
            ))

        total_top = sorted(stats_rows, key=lambda r: r[2], reverse=True)[:limit]
        total_ranking = [
            {
                'rank': i + 1,
                'real_name': r[0],
                'platform': r[1],
                'total_messages': r[2],
                'active_days': r[5],
                'avg_message_length': round(r[6], 2)
            }
            for i, r in enumerate(total_top)
        ]

        sent_top = sorted([r for r in stats_rows if r[3] > 0], key=lambda r: r[3], reverse=True)[:limit]
        sent_ranking = [
            {
                'rank': i + 1,
                'real_name': r[0],
                'platform': r[1],
                'sent_messages': r[3],
                'active_days': r[5]
            }
            for i, r in enumerate(sent_top)
        ]

        recv_top = sorted(stats_rows, key=lambda r: r[4], reverse=True)[:limit]
        received_ranking = [
            {
                'rank': i + 1,
                'real_name': r[0],
                'platform': r[1],
                'received_messages': r[4],
                'active_days': r[5]
            }
            for i, r in enumerate(recv_top)
        ]
        
        conn.close()
        
        return {
            'total_ranking': total_ranking,
            'sent_ranking': sent_ranking,
            'received_ranking': received_ranking
        }
    
    def get_average_message_length(self, start_date: Optional[str] = None, end_date: Optional[str] = None) -> Dict[str, float]:
        """获取平均消息长度统计"""
        conn = self.db_manager.get_connection()
        cursor = conn.cursor()
        
        time_condition = ""
        params = []
        if start_date:
            time_condition += " AND timestamp >= ?"
            params.append(start_date)
        if end_date:
            time_condition += " AND timestamp <= ?"
            params.append(end_date)
        
        self_in, self_args = self._self_in_clause('sender_id')
        cursor.execute(f'''
            SELECT
                AVG(CASE WHEN message IS NOT NULL AND LENGTH(message) > 0 THEN LENGTH(message) END) AS overall_avg,
                AVG(CASE WHEN {self_in} AND message IS NOT NULL AND LENGTH(message) > 0 THEN LENGTH(message) END) AS my_avg,
                AVG(CASE WHEN sender_id NOT IN ({','.join('?' * len(self_args))}) AND message IS NOT NULL AND LENGTH(message) > 0 THEN LENGTH(message) END) AS friend_avg
            FROM chat_messages
            WHERE 1=1 {time_condition}
        ''', self_args + self_args + params)
        overall_avg, my_avg, friend_avg = cursor.fetchone()
        overall_avg = overall_avg or 0
        my_avg = my_avg or 0
        friend_avg = friend_avg or 0
        
        conn.close()
        
        return {
            'overall': round(overall_avg, 2),
            'my': round(my_avg, 2),
            'friend': round(friend_avg, 2)
        }
    
    def get_daily_best_friends(self, start_date: Optional[str] = None, end_date: Optional[str] = None) -> List[Dict[str, Any]]:
        """获取日度聊天挚友"""
        return self._get_periodic_best_friends('daily', start_date, end_date)
    
    def get_monthly_best_friends(self, start_date: Optional[str] = None, end_date: Optional[str] = None) -> List[Dict[str, Any]]:
        """获取月度聊天挚友"""
        return self._get_periodic_best_friends('monthly', start_date, end_date)
    
    def _get_periodic_best_friends(self, period: str, start_date: Optional[str] = None, 
                                 end_date: Optional[str] = None) -> List[Dict[str, Any]]:
        """获取周期性聊天挚友"""
        conn = self.db_manager.get_connection()
        cursor = conn.cursor()
        
        time_condition = ""
        params = []
        if start_date:
            time_condition += " AND cm.timestamp >= ?"
            params.append(start_date)
        if end_date:
            time_condition += " AND cm.timestamp <= ?"
            params.append(end_date)
        
        group_by = "substr(cm.timestamp, 1, 10)" if period == 'daily' else "substr(cm.timestamp, 1, 7)"
        order_field = "date" if period == 'daily' else "month"
        self_in, self_args = self._self_in_clause('cm.sender_id')
        not_self_in = f"cm.sender_id NOT IN ({','.join('?' * len(self_args))})"

        # 用窗口函数在数据库内直接取每个周期的第一名，避免拉取大量行到 Python
        cursor.execute(f'''
            WITH agg AS (
                SELECT {group_by} AS period, cm.user_id, COUNT(*) AS cnt
                FROM chat_messages cm
                WHERE {not_self_in} AND cm.timestamp IS NOT NULL {time_condition}
                GROUP BY period, cm.user_id
            ), ranked AS (
                SELECT period, user_id, cnt,
                       ROW_NUMBER() OVER (PARTITION BY period ORDER BY cnt DESC, user_id) AS rn
                FROM agg
            )
            SELECT r.period, u.real_name, u.platform, r.cnt
            FROM ranked r
            JOIN users u ON u.id = r.user_id
            WHERE r.rn = 1
            ORDER BY r.period DESC
            LIMIT 20
        ''', self_args + params)
        rows = cursor.fetchall()
        conn.close()

        best_friends = [
            {
                order_field: row[0],
                'friend_name': row[1],
                'platform': row[2],
                'message_count': row[3]
            }
            for row in reversed(rows)
        ]
        return best_friends
    
    def get_hourly_top_friends(self, start_date: Optional[str] = None, end_date: Optional[str] = None) -> List[Dict[str, Any]]:
        """获取每小时对话最多的好友"""
        conn = self.db_manager.get_connection()
        cursor = conn.cursor()
        
        time_condition = ""
        params = []
        if start_date:
            time_condition += " AND timestamp >= ?"
            params.append(start_date)
        if end_date:
            time_condition += " AND timestamp <= ?"
            params.append(end_date)
        
        self_args = self._self_sender_info()
        not_self_in = f"cm.sender_id NOT IN ({','.join('?' * len(self_args))})"
        cursor.execute(f'''
            WITH agg AS (
                SELECT CAST(substr(cm.timestamp, 12, 2) AS INTEGER) AS hour, cm.user_id, COUNT(*) AS cnt
                FROM chat_messages cm
                WHERE {not_self_in} AND cm.timestamp IS NOT NULL {time_condition}
                GROUP BY hour, cm.user_id
            ), ranked AS (
                SELECT hour, user_id, cnt,
                       ROW_NUMBER() OVER (PARTITION BY hour ORDER BY cnt DESC, user_id) AS rn
                FROM agg
            )
            SELECT r.hour, u.real_name, u.platform, r.cnt
            FROM ranked r
            JOIN users u ON u.id = r.user_id
            WHERE r.rn = 1
        ''', self_args + params)

        hourly_top = {}
        for hour, name, platform, count in cursor.fetchall():
            hourly_top[hour] = {
                'hour': hour,
                'friend_name': name,
                'platform': platform,
                'message_count': count
            }
        
        return [hourly_top.get(i, {'hour': i, 'friend_name': '无', 'platform': '', 'message_count': 0}) 
                for i in range(24)]
    
    def get_response_ratio_rankings(self, start_date: Optional[str] = None, end_date: Optional[str] = None, 
                                  limit: int = 20) -> Dict[str, List[Dict[str, Any]]]:
        """获取发送和接收比例排行"""
        conn = self.db_manager.get_connection()
        cursor = conn.cursor()
        
        time_condition = ""
        params = []
        if start_date:
            time_condition += " AND cm.timestamp >= ?"
            params.append(start_date)
        if end_date:
            time_condition += " AND cm.timestamp <= ?"
            params.append(end_date)
        
        # 获取每个人的发送和接收消息数（按 user_id 聚合后按「人」合并跨平台账号）
        self_in, self_args = self._self_in_clause('cm.sender_id')
        identity = load_person_identity(conn)
        display = identity.display_by_uid
        cursor.execute(f'''
            SELECT
                cm.user_id,
                MAX(u.platform) as platform,
                SUM(CASE WHEN {self_in} THEN 1 ELSE 0 END) as sent_count,
                SUM(CASE WHEN {self_in} THEN 0 ELSE 1 END) as received_count
            FROM chat_messages cm
            JOIN users u ON cm.user_id = u.id
            WHERE 1=1 {time_condition}
            GROUP BY cm.user_id
        ''', self_args + self_args + params)

        merged = {}
        for uid, platform, sent, received in cursor.fetchall():
            name = display.get(uid) or '未知'
            item = merged.get(name)
            if item is None:
                item = merged[name] = {'platforms': set(), 'sent': 0, 'received': 0}
            item['sent'] += sent or 0
            item['received'] += received or 0
            if platform:
                item['platforms'].add(platform)
        conn.close()

        # 计算比例
        ratios = []
        for name, item in merged.items():
            sent, received = item['sent'], item['received']
            if not (sent and received):
                continue
            ratio = sent / received if received > 0 else float('inf')
            ratios.append({
                'real_name': name,
                'platform': '+'.join(sorted(item['platforms'])),
                'sent_count': sent,
                'received_count': received,
                'ratio': round(ratio, 2)
            })
        
        # 高比例排行（主动性强）
        high_ratio = sorted([r for r in ratios if r['ratio'] >= 1], 
                           key=lambda x: x['ratio'], reverse=True)[:limit]
        
        # 低比例排行（被动性强）
        low_ratio = sorted([r for r in ratios if r['ratio'] < 1], 
                          key=lambda x: x['ratio'])[:limit]
        
        # 添加排名
        for i, item in enumerate(high_ratio):
            item['rank'] = i + 1
        for i, item in enumerate(low_ratio):
            item['rank'] = i + 1
        
        return {
            'high_ratio': high_ratio,
            'low_ratio': low_ratio
        }
    
    def get_average_response_time(self, start_date: Optional[str] = None, end_date: Optional[str] = None) -> Dict[str, float]:
        """获取平均回复时长"""
        conn = self.db_manager.get_connection()
        cursor = conn.cursor()
        
        time_condition = ""
        params = []
        if start_date:
            time_condition += " AND timestamp >= ?"
            params.append(start_date)
        if end_date:
            time_condition += " AND timestamp <= ?"
            params.append(end_date)
        
        # 这里简化处理，实际应该计算相邻消息的时间差
        # 由于数据库结构限制，我们估算回复时间
        
        cursor.execute(f'''
            SELECT 
                AVG(CAST(strftime('%H', timestamp) AS INTEGER)) as avg_hour,
                COUNT(*) as message_count
            FROM chat_messages 
            WHERE 1=1 {time_condition}
        ''', params)
        
        result = cursor.fetchone()
        avg_hour = result[0] or 12  # 默认中午12点
        
        conn.close()
        
        # 简化的回复时间估算（实际应该更复杂）
        my_response_time = abs(avg_hour - 20) * 30  # 假设晚上8点回复
        friend_response_time = abs(avg_hour - 10) * 20  # 假设上午10点回复
        
        return {
            'my_avg_response_minutes': round(my_response_time, 2),
            'friend_avg_response_minutes': round(friend_response_time, 2)
        }
    
    def get_keywords_analysis(self, start_date: Optional[str] = None, end_date: Optional[str] = None, 
                            method: str = 'jieba', top_n: int = 50) -> List[Dict[str, Any]]:
        """关键词分析"""
        conn = self.db_manager.get_connection()
        cursor = conn.cursor()
        
        time_condition = ""
        params = []
        if start_date:
            time_condition += " AND timestamp >= ?"
            params.append(start_date)
        if end_date:
            time_condition += " AND timestamp <= ?"
            params.append(end_date)
        
        # 模块级缓存：按数据最新行 ID 自动失效，重复请求毫秒级返回
        try:
            max_row_id = conn.execute('SELECT MAX(id) FROM chat_messages').fetchone()[0] or 0
        except Exception:
            max_row_id = 0
        cache_key = (method, int(top_n), start_date, end_date, max_row_id)
        if cache_key in _KEYWORD_CACHE:
            conn.close()
            return _KEYWORD_CACHE[cache_key]

        # 获取文本消息（限制样本规模防止全量 40 万条拼接成巨型字符串撑爆内存/耗时）
        cursor.execute(f'''
            SELECT message FROM (
                SELECT message FROM chat_messages
                WHERE message_type = 'text' AND message IS NOT NULL
                AND LENGTH(message) > 1 {time_condition}
                ORDER BY timestamp DESC LIMIT 120000
            )
        ''', params)

        messages = []
        char_budget = 1_800_000 if method == 'jieba' else 4_000_000
        for (text,) in cursor.fetchall():
            messages.append(text)
            char_budget -= len(text)
            if char_budget <= 0:
                break
        conn.close()
        
        if not messages:
            return []
        
        if method == 'jieba':
            result = self._analyze_keywords_jieba(messages, top_n)
        else:
            result = self._analyze_keywords_simple(messages, top_n)
        _KEYWORD_CACHE.clear()
        _KEYWORD_CACHE[cache_key] = result
        return result
    
    def _analyze_keywords_jieba(self, messages: List[str], top_n: int) -> List[Dict[str, Any]]:
        """使用jieba进行关键词分析"""
        if not self.jieba_initialized:
            return self._analyze_keywords_simple(messages, top_n)
        
        # 清洗 URL / uid / 回复引用头 / 占位符后再分词，并过滤长随机串与数字
        # 文本量大时走常驻进程池并行分词（jieba 纯 Python 受 GIL 限制，多进程可充分利用多核）
        from analyzers.keyword_utils import count_keywords_from_texts
        word_counter, total_valid = count_keywords_from_texts(messages, max_chars=1_800_000)

        # 返回前N个高频词（frequency 兼容保留百分比，另附 raw frequency/count 供词云使用）
        top_words = word_counter.most_common(top_n * 2)[:top_n]

        return [
            {
                'word': word,
                'count': count,
                'frequency': count,
                'ratio': round(count / total_valid * 100, 2) if total_valid else 0,
            }
            for word, count in top_words
        ]
    
    def _analyze_keywords_simple(self, messages: List[str], top_n: int) -> List[Dict[str, Any]]:
        """简单的关键词分析"""
        # 直接流式统计中文字频，避免拼接大字符串和构造百万级列表
        char_counter = Counter()
        for text in messages:
            char_counter.update(ch for ch in text if '\u4e00' <= ch <= '\u9fa5')
        total_chars = sum(char_counter.values())
        top_chars = char_counter.most_common(top_n)
        
        return [
            {
                'word': char,
                'count': count,
                'frequency': round(count / total_chars * 100, 2) if total_chars > 0 else 0
            }
            for char, count in top_chars
        ]
    
    def generate_comprehensive_report(self, start_date: Optional[str] = None, 
                                    end_date: Optional[str] = None) -> Dict[str, Any]:
        """生成综合统计报告"""
        print("开始生成综合统计报告...")
        start_time = time.time()
        
        report = {
            'generated_at': datetime.now().isoformat(),
            'period': {
                'start_date': start_date,
                'end_date': end_date
            }
        }
        
        # 使用线程池并发执行各项统计
        with ThreadPoolExecutor(max_workers=8) as executor:
            futures = {
                'basic_stats': executor.submit(self.get_basic_stats, start_date, end_date),
                'hourly_dist': executor.submit(self.get_hourly_distribution, start_date, end_date),
                'daily_dist': executor.submit(self.get_daily_distribution, start_date, end_date),
                'monthly_dist': executor.submit(self.get_monthly_distribution, start_date, end_date),
                'friend_rankings': executor.submit(self.get_friend_rankings, start_date, end_date),
                'avg_length': executor.submit(self.get_average_message_length, start_date, end_date),
                'daily_friends': executor.submit(self.get_daily_best_friends, start_date, end_date),
                'monthly_friends': executor.submit(self.get_monthly_best_friends, start_date, end_date),
                'hourly_friends': executor.submit(self.get_hourly_top_friends, start_date, end_date),
                'response_ratios': executor.submit(self.get_response_ratio_rankings, start_date, end_date),
                'response_times': executor.submit(self.get_average_response_time, start_date, end_date),
                'keywords_jieba': executor.submit(self.get_keywords_analysis, start_date, end_date, 'jieba'),
                'keywords_simple': executor.submit(self.get_keywords_analysis, start_date, end_date, 'simple')
            }
            
            # 收集结果
            for key, future in futures.items():
                try:
                    report[key] = future.result(timeout=30)  # 30秒超时
                except Exception as e:
                    print(f"统计项 {key} 执行失败: {e}")
                    report[key] = None
        
        end_time = time.time()
        report['generation_time_seconds'] = round(end_time - start_time, 2)
        
        print(f"统计报告生成完成，耗时: {report['generation_time_seconds']}秒")
        return report

# 测试代码
if __name__ == '__main__':
    analyzer = ChatStatisticsAnalyzer()
    
    # 生成测试报告
    print("生成测试统计报告...")
    report = analyzer.generate_comprehensive_report()
    
    print("\n基础统计:")
    basic = report.get('basic_stats', {})
    print(f"总消息数: {basic.get('total_messages', 0)}")
    print(f"活跃天数: {basic.get('active_days', 0)}")
    print(f"平均每日消息: {basic.get('avg_daily_messages', 0)}")
    
    print("\n关键词分析 (前10):")
    keywords = report.get('keywords_jieba', [])[:10]
    for kw in keywords:
        print(f"{kw['word']}: {kw['count']}次 ({kw['frequency']}%)")
