#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
双重排行榜实现
支持按消息条数和字数两种排序方式
"""

import sqlite3
from typing import Dict, List, Any
from utils.config import config

class DualRankingAnalyzer:
    """双重排行榜分析器"""
    
    def __init__(self):
        self.db_path = config.get('database.path')
    
    def get_dual_rankings(self, user_id: int, start_date: str, end_date: str, 
                         limit: int = 20) -> Dict[str, Any]:
        """
        获取双重排行榜数据
        
        Args:
            user_id: 用户ID
            start_date: 开始日期
            end_date: 结束日期
            limit: 排行榜限制数量
            
        Returns:
            Dict包含按条数和按字数的排行榜数据
        """
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            # 构建基础查询
            base_query = '''
                SELECT 
                    cm.sender_id,
                    u.real_name,
                    u.nickname,
                    COUNT(cm.id) as message_count,
                    SUM(LENGTH(cm.message)) as total_words
                FROM chat_messages cm
                JOIN users u ON cm.sender_id = u.id
                WHERE cm.user_id = ? 
                AND cm.timestamp BETWEEN ? AND ?
                AND cm.chat_type = 'private'  -- 只统计私聊
                GROUP BY cm.sender_id, u.real_name, u.nickname
                HAVING message_count > 0
            '''
            
            query_params = [
                user_id,
                f"{start_date} 00:00:00",
                f"{end_date} 23:59:59"
            ]
            
            # 按消息条数排序
            count_query = base_query + " ORDER BY message_count DESC LIMIT ?"
            cursor.execute(count_query, query_params + [limit])
            count_rankings = cursor.fetchall()
            
            # 按字数排序
            word_query = base_query + " ORDER BY total_words DESC LIMIT ?"
            cursor.execute(word_query, query_params + [limit])
            word_rankings = cursor.fetchall()
            
            conn.close()
            
            # 格式化结果
            return {
                'by_count': self._format_rankings(count_rankings, 'count'),
                'by_words': self._format_rankings(word_rankings, 'words'),
                'statistics': self._calculate_statistics(user_id, start_date, end_date)
            }
            
        except Exception as e:
            print(f"获取双重排行榜失败: {e}")
            return {
                'by_count': [],
                'by_words': [],
                'statistics': {}
            }
    
    def _format_rankings(self, raw_data: List[tuple], sort_type: str) -> List[Dict[str, Any]]:
        """格式化排行榜数据"""
        formatted = []
        for rank, row in enumerate(raw_data, 1):
            sender_id, real_name, nickname, message_count, total_words = row
            
            # 计算平均消息长度
            avg_length = total_words / message_count if message_count > 0 else 0
            
            formatted.append({
                'rank': rank,
                'friend_id': sender_id,
                'friend_name': real_name or nickname or '未知用户',
                'message_count': message_count,
                'total_words': total_words,
                'avg_length': round(avg_length, 2),
                'sort_value': message_count if sort_type == 'count' else total_words
            })
        
        return formatted
    
    def _calculate_statistics(self, user_id: int, start_date: str, end_date: str) -> Dict[str, Any]:
        """计算统计信息"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            # 总体统计
            cursor.execute('''
                SELECT 
                    COUNT(DISTINCT sender_id) as unique_friends,
                    COUNT(id) as total_messages,
                    SUM(LENGTH(message)) as total_words
                FROM chat_messages 
                WHERE user_id = ? 
                AND timestamp BETWEEN ? AND ?
                AND chat_type = 'private'
            ''', [
                user_id,
                f"{start_date} 00:00:00",
                f"{end_date} 23:59:59"
            ])
            
            stats_row = cursor.fetchone()
            unique_friends, total_messages, total_words = stats_row or (0, 0, 0)
            
            # 平均值计算
            avg_messages_per_friend = total_messages / unique_friends if unique_friends > 0 else 0
            avg_words_per_message = total_words / total_messages if total_messages > 0 else 0
            
            conn.close()
            
            return {
                'unique_friends': unique_friends,
                'total_messages': total_messages,
                'total_words': total_words,
                'avg_messages_per_friend': round(avg_messages_per_friend, 2),
                'avg_words_per_message': round(avg_words_per_message, 2)
            }
            
        except Exception as e:
            print(f"计算统计数据失败: {e}")
            return {}

    def get_platform_separated_rankings(self, user_id: int, start_date: str, end_date: str,
                                      limit: int = 20) -> Dict[str, Any]:
        """
        获取按平台分离的双重排行榜
        
        Args:
            user_id: 用户ID
            start_date: 开始日期
            end_date: 结束日期
            limit: 排行榜限制数量
            
        Returns:
            按平台分类的排行榜数据
        """
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            platforms = ['QQ', 'WeChat']
            platform_rankings = {}
            
            for platform in platforms:
                # 按条数排序
                cursor.execute('''
                    SELECT 
                        cm.sender_id,
                        u.real_name,
                        u.nickname,
                        COUNT(cm.id) as message_count,
                        SUM(LENGTH(cm.message)) as total_words
                    FROM chat_messages cm
                    JOIN users u ON cm.sender_id = u.id
                    WHERE cm.user_id = ? 
                    AND cm.timestamp BETWEEN ? AND ?
                    AND cm.chat_type = 'private'
                    AND cm.platform = ?
                    GROUP BY cm.sender_id, u.real_name, u.nickname
                    HAVING message_count > 0
                    ORDER BY message_count DESC 
                    LIMIT ?
                ''', [
                    user_id,
                    f"{start_date} 00:00:00",
                    f"{end_date} 23:59:59",
                    platform,
                    limit
                ])
                
                count_data = cursor.fetchall()
                
                # 按字数排序
                cursor.execute('''
                    SELECT 
                        cm.sender_id,
                        u.real_name,
                        u.nickname,
                        COUNT(cm.id) as message_count,
                        SUM(LENGTH(cm.message)) as total_words
                    FROM chat_messages cm
                    JOIN users u ON cm.sender_id = u.id
                    WHERE cm.user_id = ? 
                    AND cm.timestamp BETWEEN ? AND ?
                    AND cm.chat_type = 'private'
                    AND cm.platform = ?
                    GROUP BY cm.sender_id, u.real_name, u.nickname
                    HAVING message_count > 0
                    ORDER BY total_words DESC 
                    LIMIT ?
                ''', [
                    user_id,
                    f"{start_date} 00:00:00",
                    f"{end_date} 23:59:59",
                    platform,
                    limit
                ])
                
                word_data = cursor.fetchall()
                
                platform_rankings[platform.lower()] = {
                    'by_count': self._format_rankings(count_data, 'count'),
                    'by_words': self._format_rankings(word_data, 'words')
                }
            
            conn.close()
            
            return {
                'platform_rankings': platform_rankings,
                'overall': self.get_dual_rankings(user_id, start_date, end_date, limit)
            }
            
        except Exception as e:
            print(f"获取平台分离排行榜失败: {e}")
            return {
                'platform_rankings': {},
                'overall': {
                    'by_count': [],
                    'by_words': []
                }
            }

# 全局实例
_global_dual_ranking_analyzer = None

def get_global_dual_ranking_analyzer():
    """获取全局双重排行榜分析器实例"""
    global _global_dual_ranking_analyzer
    if _global_dual_ranking_analyzer is None:
        _global_dual_ranking_analyzer = DualRankingAnalyzer()
    return _global_dual_ranking_analyzer