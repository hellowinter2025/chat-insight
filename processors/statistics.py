import jieba
import jieba.analyse
from collections import Counter, defaultdict
from datetime import datetime, timedelta
import re
from database import db_manager
import pandas as pd
import numpy as np

class StatisticsProcessor:
    """统计分析处理器"""
    
    def __init__(self):
        # 初始化jieba
        jieba.initialize()
        # 添加自定义词典（可以根据需要添加聊天常用词）
        jieba.add_word("哈哈哈")
        jieba.add_word("笑死")
        
    def get_message_ranking(self, limit=20):
        """
        获取消息数量排名
        按真实姓名合并统计
        """
        conn = db_manager.get_connection()
        cursor = conn.cursor()
        
        # 查询每个真实姓名的消息总数
        cursor.execute('''
            SELECT u.real_name, 
                   COUNT(cm.id) as message_count,
                   COUNT(DISTINCT DATE(cm.timestamp)) as active_days,
                   u.platform,
                   u.id as user_id
            FROM users u
            LEFT JOIN chat_messages cm ON u.id = cm.user_id
            WHERE cm.message_type = 'text' AND cm.message IS NOT NULL
            GROUP BY u.real_name
            HAVING message_count > 0
            ORDER BY message_count DESC
            LIMIT ?
        ''', (limit,))
        
        results = cursor.fetchall()
        conn.close()
        
        ranking = []
        for i, (real_name, msg_count, active_days, platform, user_id) in enumerate(results, 1):
            ranking.append({
                'rank': i,
                'real_name': real_name,
                'message_count': msg_count,
                'active_days': active_days,
                'avg_messages_per_day': round(msg_count / max(active_days, 1), 2),
                'primary_platform': platform,
                'user_id': user_id
            })
        
        return ranking
    
    def get_annual_statistics(self, year=None):
        """
        获取年度统计信息
        """
        if year is None:
            year = datetime.now().year
        
        conn = db_manager.get_connection()
        cursor = conn.cursor()
        
        # 年度总统计
        cursor.execute('''
            SELECT COUNT(*) as total_messages,
                   COUNT(DISTINCT DATE(timestamp)) as active_days,
                   COUNT(DISTINCT user_id) as unique_contacts,
                   COUNT(CASE WHEN message_type = 'text' THEN 1 END) as text_messages,
                   COUNT(CASE WHEN message_type = 'image' THEN 1 END) as image_messages,
                   COUNT(CASE WHEN message_type = 'voice' THEN 1 END) as voice_messages
            FROM chat_messages 
            WHERE strftime('%Y', timestamp) = ?
        ''', (str(year),))
        
        year_stats = cursor.fetchone()
        
        # 月度统计
        cursor.execute('''
            SELECT strftime('%m', timestamp) as month,
                   COUNT(*) as message_count,
                   COUNT(DISTINCT DATE(timestamp)) as active_days
            FROM chat_messages 
            WHERE strftime('%Y', timestamp) = ?
            GROUP BY strftime('%m', timestamp)
            ORDER BY month
        ''', (str(year),))
        
        monthly_data = cursor.fetchall()
        
        # 平台分布
        cursor.execute('''
            SELECT platform, COUNT(*) as message_count
            FROM chat_messages 
            WHERE strftime('%Y', timestamp) = ?
            GROUP BY platform
        ''', (str(year),))
        
        platform_stats = cursor.fetchall()
        
        conn.close()
        
        return {
            'year': year,
            'summary': {
                'total_messages': year_stats[0] if year_stats[0] else 0,
                'active_days': year_stats[1] if year_stats[1] else 0,
                'unique_contacts': year_stats[2] if year_stats[2] else 0,
                'text_messages': year_stats[3] if year_stats[3] else 0,
                'image_messages': year_stats[4] if year_stats[4] else 0,
                'voice_messages': year_stats[5] if year_stats[5] else 0
            },
            'monthly_data': [
                {
                    'month': int(row[0]),
                    'message_count': row[1],
                    'active_days': row[2]
                } for row in monthly_data
            ],
            'platform_distribution': [
                {
                    'platform': row[0],
                    'message_count': row[1]
                } for row in platform_stats
            ]
        }
    
    def get_hourly_activity_pattern(self):
        """
        获取小时活跃度模式
        """
        conn = db_manager.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT CAST(strftime('%H', timestamp) AS INTEGER) as hour,
                   COUNT(*) as message_count
            FROM chat_messages 
            WHERE timestamp IS NOT NULL
            GROUP BY strftime('%H', timestamp)
            ORDER BY hour
        ''')
        
        hourly_data = cursor.fetchall()
        conn.close()
        
        # 补全24小时数据
        hourly_pattern = {h: 0 for h in range(24)}
        for hour, count in hourly_data:
            hourly_pattern[hour] = count
        
        return [
            {'hour': h, 'message_count': count} 
            for h, count in hourly_pattern.items()
        ]
    
    def get_weekly_activity_pattern(self):
        """
        获取星期活跃度模式
        """
        conn = db_manager.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT CAST(strftime('%w', timestamp) AS INTEGER) as weekday,
                   COUNT(*) as message_count
            FROM chat_messages 
            WHERE timestamp IS NOT NULL
            GROUP BY strftime('%w', timestamp)
            ORDER BY weekday
        ''')
        
        weekly_data = cursor.fetchall()
        conn.close()
        
        # 星期日为0，需要调整为星期一为0
        weekday_names = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']
        adjusted_data = {}
        
        for weekday, count in weekly_data:
            # 调整：0(周日)->6, 1(周一)->0, ..., 6(周六)->5
            adjusted_weekday = (weekday - 1) % 7
            adjusted_data[adjusted_weekday] = count
        
        return [
            {
                'weekday': i,
                'weekday_name': weekday_names[(i + 1) % 7],
                'message_count': adjusted_data.get(i, 0)
            } for i in range(7)
        ]
    
    def extract_keywords(self, user_id=None, limit=50, top_k=20):
        """
        提取消息关键词
        """
        conn = db_manager.get_connection()
        cursor = conn.cursor()
        
        # 构建查询条件
        where_clause = "WHERE message_type = 'text' AND message IS NOT NULL"
        params = []
        
        if user_id:
            where_clause += " AND user_id = ?"
            params.append(user_id)
        
        # 获取文本消息
        cursor.execute(f'''
            SELECT message FROM chat_messages {where_clause}
        ''', params)
        
        messages = [row[0] for row in cursor.fetchall()]
        conn.close()
        
        if not messages:
            return []
        
        # 合并所有文本
        all_text = ' '.join(str(msg) for msg in messages if msg)
        
        # 使用jieba提取关键词
        keywords = jieba.analyse.extract_tags(
            all_text, 
            topK=top_k, 
            withWeight=True,
            allowPOS=('n', 'nr', 'ns', 'nt', 'nz', 'v', 'a', 'ad', 'an')  # 名词、动词、形容词等
        )
        
        return [
            {'word': word, 'weight': round(weight, 4)}
            for word, weight in keywords
        ]
    
    def get_message_type_distribution(self, user_id=None):
        """
        获取消息类型分布统计
        """
        conn = db_manager.get_connection()
        cursor = conn.cursor()
        
        where_clause = ""
        params = []
        
        if user_id:
            where_clause = "WHERE user_id = ?"
            params.append(user_id)
        
        cursor.execute(f'''
            SELECT message_type, COUNT(*) as count
            FROM chat_messages 
            {where_clause}
            GROUP BY message_type
            ORDER BY count DESC
        ''', params)
        
        type_data = cursor.fetchall()
        conn.close()
        
        return [
            {'type': row[0], 'count': row[1]}
            for row in type_data
        ]
    
    def get_user_growth_trend(self, days=30):
        """
        获取用户增长趋势
        """
        conn = db_manager.get_connection()
        cursor = conn.cursor()
        
        # 获取每日新增消息数
        cursor.execute('''
            SELECT DATE(timestamp) as date,
                   COUNT(*) as daily_messages,
                   COUNT(DISTINCT user_id) as daily_active_users
            FROM chat_messages 
            WHERE timestamp >= date('now', '-{} days')
            GROUP BY DATE(timestamp)
            ORDER BY date
        '''.format(days))
        
        trend_data = cursor.fetchall()
        conn.close()
        
        return [
            {
                'date': row[0],
                'daily_messages': row[1],
                'daily_active_users': row[2]
            } for row in trend_data
        ]
    
    def get_conversation_heatmap(self, user_id=None):
        """
        获取对话热度图数据（小时×星期）
        """
        conn = db_manager.get_connection()
        cursor = conn.cursor()
        
        where_clause = ""
        params = []
        
        if user_id:
            where_clause = "WHERE user_id = ?"
            params.append(user_id)
        
        cursor.execute(f'''
            SELECT CAST(strftime('%w', timestamp) AS INTEGER) as weekday,
                   CAST(strftime('%H', timestamp) AS INTEGER) as hour,
                   COUNT(*) as message_count
            FROM chat_messages 
            {where_clause}
            GROUP BY strftime('%w', timestamp), strftime('%H', timestamp)
        ''', params)
        
        heatmap_data = cursor.fetchall()
        conn.close()
        
        # 转换为矩阵形式
        heatmap_matrix = [[0 for _ in range(24)] for _ in range(7)]
        
        for weekday, hour, count in heatmap_data:
            # 调整星期格式（周一为0）
            adjusted_weekday = (weekday - 1) % 7
            if 0 <= adjusted_weekday < 7 and 0 <= hour < 24:
                heatmap_matrix[adjusted_weekday][hour] = count
        
        return heatmap_matrix
    
    def generate_user_report(self, user_id, days=30):
        """
        生成特定用户的详细报告
        """
        conn = db_manager.get_connection()
        cursor = conn.cursor()
        
        # 获取用户基本信息
        cursor.execute('''
            SELECT real_name, platform, identifier 
            FROM users WHERE id = ?
        ''', (user_id,))
        
        user_info = cursor.fetchone()
        if not user_info:
            conn.close()
            return None
        
        real_name, platform, identifier = user_info
        
        # 获取近期统计
        cursor.execute('''
            SELECT COUNT(*) as total_messages,
                   COUNT(DISTINCT DATE(timestamp)) as active_days,
                   MIN(timestamp) as first_message,
                   MAX(timestamp) as last_message
            FROM chat_messages 
            WHERE user_id = ? AND timestamp >= date('now', '-{} days')
        '''.format(days), (user_id,))
        
        recent_stats = cursor.fetchone()
        
        # 获取消息类型分布
        cursor.execute('''
            SELECT message_type, COUNT(*) as count
            FROM chat_messages 
            WHERE user_id = ?
            GROUP BY message_type
            ORDER BY count DESC
        ''', (user_id,))
        
        type_distribution = cursor.fetchall()
        
        conn.close()
        
        return {
            'user_info': {
                'real_name': real_name,
                'platform': platform,
                'identifier': identifier
            },
            'recent_stats': {
                'total_messages': recent_stats[0] if recent_stats[0] else 0,
                'active_days': recent_stats[1] if recent_stats[1] else 0,
                'first_message': recent_stats[2],
                'last_message': recent_stats[3],
                'avg_messages_per_day': round((recent_stats[0] or 0) / max(recent_stats[1] or 1, 1), 2)
            },
            'type_distribution': [
                {'type': row[0], 'count': row[1]} for row in type_distribution
            ],
            'keywords': self.extract_keywords(user_id, top_k=15)
        }

# 测试代码
if __name__ == '__main__':
    processor = StatisticsProcessor()
    
    # 测试基本统计功能
    print("消息排名测试:")
    ranking = processor.get_message_ranking(limit=5)
    for item in ranking:
        print(f"{item['rank']}. {item['real_name']}: {item['message_count']}条消息")
    
    print("\n年度统计测试:")
    annual_stats = processor.get_annual_statistics()
    print(f"年度总消息数: {annual_stats['summary']['total_messages']}")