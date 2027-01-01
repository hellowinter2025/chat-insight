#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
群聊和私聊区分统计逻辑增强
"""

import sqlite3
from typing import Dict, List, Any
from datetime import datetime
from utils.config import config

class ChatTypeAnalyzer:
    """聊天类型分析器"""
    
    def __init__(self):
        self.db_path = config.get('database.path')
    
    def separate_chat_types(self, messages: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        区分群聊和私聊数据
        
        Args:
            messages: 原始消息列表
            
        Returns:
            包含群聊和私聊分别统计的结果
        """
        private_chats = []
        group_chats = []
        
        for msg in messages:
            if msg.get('chat_type') == 'private':
                private_chats.append(msg)
            elif msg.get('chat_type') == 'group':
                group_chats.append(msg)
        
        return {
            'private': private_chats,
            'group': group_chats,
            'private_count': len(private_chats),
            'group_count': len(group_chats)
        }
    
    def get_chat_type_statistics(self, user_id: int, start_date: str, end_date: str) -> Dict[str, Any]:
        """
        获取详细的聊天类型统计
        
        Args:
            user_id: 用户ID
            start_date: 开始日期
            end_date: 结束日期
            
        Returns:
            详细的统计信息
        """
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            # 私聊统计
            private_stats = self._get_private_chat_stats(cursor, user_id, start_date, end_date)
            
            # 群聊统计
            group_stats = self._get_group_chat_stats(cursor, user_id, start_date, end_date)
            
            # 平台分布统计
            platform_stats = self._get_platform_distribution(cursor, user_id, start_date, end_date)
            
            conn.close()
            
            return {
                'private': private_stats,
                'group': group_stats,
                'platform_distribution': platform_stats,
                'combined': self._combine_statistics(private_stats, group_stats)
            }
            
        except Exception as e:
            print(f"获取聊天类型统计失败: {e}")
            return {}
    
    def _get_private_chat_stats(self, cursor, user_id: int, start_date: str, end_date: str) -> Dict[str, Any]:
        """获取私聊统计"""
        # 发送的消息统计
        cursor.execute('''
            SELECT 
                COUNT(*) as sent_count,
                SUM(LENGTH(message)) as sent_words,
                COUNT(DISTINCT chat_name) as unique_contacts
            FROM chat_messages 
            WHERE user_id = ? 
            AND sender_id = user_id
            AND chat_type = 'private'
            AND timestamp BETWEEN ? AND ?
        ''', [
            user_id,
            f"{start_date} 00:00:00",
            f"{end_date} 23:59:59"
        ])
        
        sent_row = cursor.fetchone()
        sent_count, sent_words, unique_contacts = sent_row or (0, 0, 0)
        
        # 接收的消息统计
        cursor.execute('''
            SELECT 
                COUNT(*) as received_count,
                SUM(LENGTH(message)) as received_words
            FROM chat_messages 
            WHERE user_id = ? 
            AND sender_id != user_id
            AND chat_type = 'private'
            AND timestamp BETWEEN ? AND ?
        ''', [
            user_id,
            f"{start_date} 00:00:00",
            f"{end_date} 23:59:59"
        ])
        
        received_row = cursor.fetchone()
        received_count, received_words = received_row or (0, 0)
        
        # 好友互动统计
        cursor.execute('''
            SELECT 
                sender_id,
                u.real_name,
                u.nickname,
                COUNT(*) as message_count,
                SUM(LENGTH(message)) as total_words
            FROM chat_messages cm
            JOIN users u ON cm.sender_id = u.id
            WHERE cm.user_id = ? 
            AND cm.chat_type = 'private'
            AND cm.timestamp BETWEEN ? AND ?
            GROUP BY sender_id, u.real_name, u.nickname
            ORDER BY message_count DESC
            LIMIT 20
        ''', [
            user_id,
            f"{start_date} 00:00:00",
            f"{end_date} 23:59:59"
        ])
        
        top_friends = []
        for row in cursor.fetchall():
            sender_id, real_name, nickname, msg_count, total_words = row
            top_friends.append({
                'friend_id': sender_id,
                'friend_name': real_name or nickname or '未知用户',
                'message_count': msg_count,
                'total_words': total_words,
                'avg_length': round(total_words / msg_count, 2) if msg_count > 0 else 0
            })
        
        return {
            'sent': {
                'count': sent_count,
                'words': sent_words,
                'avg_length': round(sent_words / sent_count, 2) if sent_count > 0 else 0
            },
            'received': {
                'count': received_count,
                'words': received_words,
                'avg_length': round(received_words / received_count, 2) if received_count > 0 else 0
            },
            'total': {
                'messages': sent_count + received_count,
                'words': sent_words + received_words,
                'unique_contacts': unique_contacts
            },
            'top_friends': top_friends
        }
    
    def _get_group_chat_stats(self, cursor, user_id: int, start_date: str, end_date: str) -> Dict[str, Any]:
        """获取群聊统计"""
        # 用户在群聊中的发言统计（只统计自己发送的消息）
        cursor.execute('''
            SELECT 
                COUNT(*) as message_count,
                SUM(LENGTH(message)) as total_words,
                COUNT(DISTINCT chat_name) as active_groups
            FROM chat_messages 
            WHERE user_id = ? 
            AND sender_id = user_id
            AND chat_type = 'group'
            AND timestamp BETWEEN ? AND ?
        ''', [
            user_id,
            f"{start_date} 00:00:00",
            f"{end_date} 23:59:59"
        ])
        
        row = cursor.fetchone()
        message_count, total_words, active_groups = row or (0, 0, 0)
        
        # 群组活跃度统计
        cursor.execute('''
            SELECT 
                chat_name,
                COUNT(*) as message_count,
                SUM(LENGTH(message)) as total_words
            FROM chat_messages 
            WHERE user_id = ? 
            AND sender_id = user_id
            AND chat_type = 'group'
            AND timestamp BETWEEN ? AND ?
            GROUP BY chat_name
            ORDER BY message_count DESC
            LIMIT 10
        ''', [
            user_id,
            f"{start_date} 00:00:00",
            f"{end_date} 23:59:59"
        ])
        
        active_groups_detail = []
        for row in cursor.fetchall():
            chat_name, msg_count, total_words = row
            active_groups_detail.append({
                'group_name': chat_name,
                'message_count': msg_count,
                'total_words': total_words,
                'avg_length': round(total_words / msg_count, 2) if msg_count > 0 else 0
            })
        
        return {
            'user_activity': {
                'message_count': message_count,
                'total_words': total_words,
                'avg_length': round(total_words / message_count, 2) if message_count > 0 else 0,
                'active_groups': active_groups
            },
            'groups_detail': active_groups_detail
        }
    
    def _get_platform_distribution(self, cursor, user_id: int, start_date: str, end_date: str) -> Dict[str, Any]:
        """获取平台分布统计"""
        # 按平台统计私聊和群聊
        cursor.execute('''
            SELECT 
                platform,
                chat_type,
                COUNT(*) as message_count,
                SUM(LENGTH(message)) as total_words
            FROM chat_messages 
            WHERE user_id = ? 
            AND timestamp BETWEEN ? AND ?
            GROUP BY platform, chat_type
            ORDER BY platform, chat_type
        ''', [
            user_id,
            f"{start_date} 00:00:00",
            f"{end_date} 23:59:59"
        ])
        
        platform_data = {}
        for row in cursor.fetchall():
            platform, chat_type, msg_count, total_words = row
            
            if platform not in platform_data:
                platform_data[platform] = {
                    'private': {'count': 0, 'words': 0},
                    'group': {'count': 0, 'words': 0}
                }
            
            platform_data[platform][chat_type] = {
                'count': msg_count,
                'words': total_words
            }
        
        return platform_data
    
    def _combine_statistics(self, private_stats: Dict, group_stats: Dict) -> Dict[str, Any]:
        """合并统计信息"""
        combined = {
            'total_messages': (
                private_stats.get('total', {}).get('messages', 0) +
                group_stats.get('user_activity', {}).get('message_count', 0)
            ),
            'total_words': (
                private_stats.get('total', {}).get('words', 0) +
                group_stats.get('user_activity', {}).get('total_words', 0)
            ),
            'private_ratio': 0,
            'group_ratio': 0
        }
        
        if combined['total_messages'] > 0:
            combined['private_ratio'] = round(
                private_stats.get('total', {}).get('messages', 0) / combined['total_messages'] * 100, 2
            )
            combined['group_ratio'] = round(
                group_stats.get('user_activity', {}).get('message_count', 0) / combined['total_messages'] * 100, 2
            )
        
        return combined

# 全局实例
_global_chat_type_analyzer = None

def get_global_chat_type_analyzer():
    """获取全局聊天类型分析器实例"""
    global _global_chat_type_analyzer
    if _global_chat_type_analyzer is None:
        _global_chat_type_analyzer = ChatTypeAnalyzer()
    return _global_chat_type_analyzer