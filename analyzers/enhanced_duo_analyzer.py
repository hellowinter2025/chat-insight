#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
增强版双人报告分析器 - 支持用户选择和完整的双人分析功能
"""

from collections import defaultdict, Counter
from datetime import datetime, timedelta
from typing import Dict, Any, List, Tuple, Optional
import logging
import re
import sqlite3

from utils.memory_manager import get_global_memory_manager
from analyzers.enhanced_personal_analyzer import PersonalReportAnalyzer
from core.config import config

logger = logging.getLogger(__name__)

class EnhancedDuoReportAnalyzer:
    """增强版双人报告分析器"""
    
    def __init__(self):
        self.memory_manager = get_global_memory_manager()
        self.personal_analyzer = PersonalReportAnalyzer()
        self.db_path = config.get('database.path', 'chat_analyzer.db')
        
    def get_candidate_users(self, current_user: str = None) -> List[Dict[str, Any]]:
        """
        获取双人报告候选用户列表
        
        Args:
            current_user: 当前用户（可选）
            
        Returns:
            List[Dict[str, Any]]: 候选用户列表
        """
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            # 获取所有用户及其互动统计
            query = '''
                SELECT 
                    u.id,
                    u.platform,
                    u.identifier,
                    u.real_name,
                    u.nickname,
                    COUNT(cm.id) as message_count,
                    COUNT(DISTINCT DATE(cm.timestamp)) as active_days,
                    MIN(cm.timestamp) as first_interaction,
                    MAX(cm.timestamp) as last_interaction
                FROM users u
                LEFT JOIN chat_messages cm ON u.id = cm.user_id
                WHERE u.real_name IS NOT NULL 
                AND u.real_name != '' 
                AND u.real_name != u.identifier
                GROUP BY u.id
                HAVING message_count > 0
                ORDER BY message_count DESC, active_days DESC
            '''
            
            cursor.execute(query)
            rows = cursor.fetchall()
            conn.close()
            
            candidates = []
            for row in rows:
                # 计算互动频率得分
                interaction_score = self._calculate_interaction_score(
                    row[5],  # message_count
                    row[6],  # active_days
                    row[8]   # last_interaction
                )
                
                candidates.append({
                    'id': row[0],
                    'platform': row[1],
                    'identifier': row[2],
                    'real_name': row[3],
                    'nickname': row[4],
                    'message_count': row[5],
                    'active_days': row[6],
                    'first_interaction': row[7],
                    'last_interaction': row[8],
                    'interaction_score': round(interaction_score, 2),
                    'display_name': f"{row[3]} ({row[1]})"
                })
            
            # 如果指定了当前用户，排除该用户
            if current_user:
                candidates = [c for c in candidates if c['real_name'] != current_user]
            
            logger.info(f"找到 {len(candidates)} 个候选用户")
            return candidates
            
        except Exception as e:
            logger.error(f"获取候选用户失败: {e}")
            return []
    
    def analyze_duo_report(self, messages: List[Dict[str, Any]], 
                          user1_name: str, user2_name: str,
                          params: Dict[str, Any]) -> Dict[str, Any]:
        """
        生成双人对话报告（符合用户要求）
        
        Args:
            messages: 消息数据列表
            user1_name: 用户1名称
            user2_name: 用户2名称
            params: 分析参数
            
        Returns:
            Dict[str, Any]: 双人报告数据
        """
        try:
            logger.info(f"开始生成双人报告: {user1_name} vs {user2_name}")
            
            # 分离两位用户的消息
            user1_messages, user2_messages = self._separate_user_messages(
                messages, user1_name, user2_name
            )
            
            if not user1_messages or not user2_messages:
                raise ValueError("两位用户都需要有消息数据")
            
            # 生成各自的基础统计（不包含排行榜）
            user1_stats = self.personal_analyzer._analyze_requirement_1(
                user1_messages, [], params
            )
            user2_stats = self.personal_analyzer._analyze_requirement_1(
                user2_messages, [], params
            )
            
            # 分析互动模式
            interaction_analysis = self._analyze_duo_interaction(
                messages, user1_name, user2_name
            )
            
            # 分析共同特征
            shared_analysis = self._analyze_duo_shared_characteristics(
                user1_messages, user2_messages, user1_name, user2_name
            )
            
            # 分析双人词汇（仅双人）
            duo_vocabulary = self._analyze_duo_vocabulary(
                user1_messages, user2_messages
            )
            
            # AI分析（仅分析对方消息）
            ai_analysis = self._analyze_duo_ai(user2_messages, params)
            
            # 合并结果
            duo_report = {
                'user1': {
                    'name': user1_name,
                    'stats': user1_stats
                },
                'user2': {
                    'name': user2_name,
                    'stats': user2_stats
                },
                'interaction_analysis': interaction_analysis,
                'shared_analysis': shared_analysis,
                'duo_vocabulary': duo_vocabulary,
                'ai_analysis': ai_analysis
            }
            
            logger.info("双人报告生成完成")
            return duo_report
            
        except Exception as e:
            logger.error(f"生成双人报告失败: {e}")
            raise
    
    def _calculate_interaction_score(self, message_count: int, active_days: int, 
                                   last_interaction: str) -> float:
        """计算用户互动频率得分"""
        try:
            # 基础得分：消息数和活跃天数
            base_score = (message_count * 0.7) + (active_days * 3)
            
            # 时间衰减因子（最近互动加分）
            if last_interaction:
                last_date = datetime.fromisoformat(last_interaction.replace('Z', '+00:00'))
                days_since_last = (datetime.now() - last_date).days
                time_factor = max(0.5, 1 - (days_since_last / 365))
                return base_score * time_factor
            
            return base_score
            
        except Exception:
            return float(message_count)
    
    def _separate_user_messages(self, messages: List[Dict[str, Any]], 
                              user1_name: str, user2_name: str) -> Tuple[List[Dict], List[Dict]]:
        """分离两位用户的消息"""
        user1_messages = []
        user2_messages = []
        
        for msg in messages:
            friend_name = msg.get('friend_name', '')
            if friend_name == user1_name:
                user1_messages.append(msg)
            elif friend_name == user2_name:
                user2_messages.append(msg)
        
        logger.info(f"用户1消息数: {len(user1_messages)}, 用户2消息数: {len(user2_messages)}")
        return user1_messages, user2_messages
    
    def _analyze_duo_interaction(self, messages: List[Dict[str, Any]], 
                               user1_name: str, user2_name: str) -> Dict[str, Any]:
        """分析双人互动模式"""
        try:
            # 按时间排序消息
            sorted_messages = sorted(messages, key=lambda x: x.get('timestamp', ''))
            
            # 回复时长分析
            reply_times = self._analyze_duo_reply_times(sorted_messages, user1_name, user2_name)
            
            # 对话轮次分析
            conversation_turns = self._analyze_duo_conversation_turns(sorted_messages, user1_name, user2_name)
            
            # 时间互动模式
            time_patterns = self._analyze_duo_time_patterns(sorted_messages, user1_name, user2_name)
            
            return {
                'reply_analysis': reply_times,
                'conversation_dynamics': conversation_turns,
                'time_interaction': time_patterns
            }
            
        except Exception as e:
            logger.error(f"双人互动分析失败: {e}")
            return {}
    
    def _analyze_duo_reply_times(self, messages: List[Dict[str, Any]], 
                               user1_name: str, user2_name: str) -> Dict[str, Any]:
        """分析双人回复时间"""
        reply_data = []
        
        for i in range(1, len(messages)):
            current_msg = messages[i]
            previous_msg = messages[i-1]
            
            current_sender = current_msg.get('friend_name', '')
            previous_sender = previous_msg.get('friend_name', '')
            
            # 只分析不同用户间的回复
            if current_sender != previous_sender and \
               current_sender in [user1_name, user2_name] and \
               previous_sender in [user1_name, user2_name]:
                try:
                    current_time = datetime.fromisoformat(current_msg.get('timestamp', '').replace('Z', '+00:00'))
                    previous_time = datetime.fromisoformat(previous_msg.get('timestamp', '').replace('Z', '+00:00'))
                    
                    reply_time = (current_time - previous_time).total_seconds()
                    
                    if reply_time > 0 and reply_time < 86400:  # 排除超过一天的回复
                        reply_data.append({
                            'from_user': previous_sender,
                            'to_user': current_sender,
                            'reply_time_seconds': reply_time,
                            'timestamp': current_msg.get('timestamp', '')
                        })
                except (ValueError, TypeError) as e:
                    logger.debug(f"时间解析失败: {e}")
                    continue
        
        if not reply_data:
            return {'error': '没有足够的回复数据'}
        
        # 统计分析
        user1_to_user2_times = [d['reply_time_seconds'] for d in reply_data 
                              if d['from_user'] == user1_name and d['to_user'] == user2_name]
        user2_to_user1_times = [d['reply_time_seconds'] for d in reply_data 
                              if d['from_user'] == user2_name and d['to_user'] == user1_name]
        
        return {
            'user1_to_user2': {
                'count': len(user1_to_user2_times),
                'average_reply_time': round(sum(user1_to_user2_times) / len(user1_to_user2_times), 2) if user1_to_user2_times else 0,
                'median_reply_time': sorted(user1_to_user2_times)[len(user1_to_user2_times)//2] if user1_to_user2_times else 0,
                'fastest_reply': min(user1_to_user2_times) if user1_to_user2_times else 0,
                'slowest_reply': max(user1_to_user2_times) if user1_to_user2_times else 0
            },
            'user2_to_user1': {
                'count': len(user2_to_user1_times),
                'average_reply_time': round(sum(user2_to_user1_times) / len(user2_to_user1_times), 2) if user2_to_user1_times else 0,
                'median_reply_time': sorted(user2_to_user1_times)[len(user2_to_user1_times)//2] if user2_to_user1_times else 0,
                'fastest_reply': min(user2_to_user1_times) if user2_to_user1_times else 0,
                'slowest_reply': max(user2_to_user1_times) if user2_to_user1_times else 0
            }
        }
    
    def _analyze_duo_conversation_turns(self, messages: List[Dict[str, Any]], 
                                      user1_name: str, user2_name: str) -> Dict[str, Any]:
        """分析对话轮次"""
        turns = []
        current_turn = {'speaker': None, 'message_count': 0, 'start_time': None, 'end_time': None}
        
        for msg in messages:
            sender = msg.get('friend_name', '')
            
            if sender in [user1_name, user2_name] and sender != current_turn['speaker']:
                # 保存上一轮次
                if current_turn['speaker']:
                    turns.append(current_turn.copy())
                # 开始新轮次
                current_turn = {
                    'speaker': sender,
                    'message_count': 1,
                    'start_time': msg.get('timestamp', ''),
                    'end_time': msg.get('timestamp', '')
                }
            elif sender == current_turn['speaker']:
                # 继续当前轮次
                current_turn['message_count'] += 1
                current_turn['end_time'] = msg.get('timestamp', '')
        
        # 添加最后一轮次
        if current_turn['speaker']:
            turns.append(current_turn)
        
        # 统计分析
        user1_turns = [t for t in turns if t['speaker'] == user1_name]
        user2_turns = [t for t in turns if t['speaker'] == user2_name]
        
        return {
            'total_turns': len(turns),
            'user1_turns': {
                'count': len(user1_turns),
                'average_messages_per_turn': round(sum(t['message_count'] for t in user1_turns) / len(user1_turns), 2) if user1_turns else 0,
                'total_messages': sum(t['message_count'] for t in user1_turns)
            },
            'user2_turns': {
                'count': len(user2_turns),
                'average_messages_per_turn': round(sum(t['message_count'] for t in user2_turns) / len(user2_turns), 2) if user2_turns else 0,
                'total_messages': sum(t['message_count'] for t in user2_turns)
            },
            'turn_balance': round(len(user1_turns) / max(len(turns), 1) * 100, 2)
        }
    
    def _analyze_duo_time_patterns(self, messages: List[Dict[str, Any]], 
                                 user1_name: str, user2_name: str) -> Dict[str, Any]:
        """分析双人时间互动模式"""
        # 24小时分布
        hourly_interaction = [[0, 0] for _ in range(24)]  # [user1_count, user2_count]
        
        for msg in messages:
            try:
                hour = int(msg.get('timestamp', '')[11:13])
                sender = msg.get('friend_name', '')
                
                if 0 <= hour <= 23 and sender in [user1_name, user2_name]:
                    if sender == user1_name:
                        hourly_interaction[hour][0] += 1
                    elif sender == user2_name:
                        hourly_interaction[hour][1] += 1
            except (ValueError, IndexError):
                continue
        
        return {
            'hourly_interaction': [
                {
                    'hour': i,
                    'user1_count': hourly_interaction[i][0],
                    'user2_count': hourly_interaction[i][1],
                    'total': hourly_interaction[i][0] + hourly_interaction[i][1]
                }
                for i in range(24)
            ]
        }
    
    def _analyze_duo_shared_characteristics(self, user1_messages: List[Dict], 
                                          user2_messages: List[Dict],
                                          user1_name: str, user2_name: str) -> Dict[str, Any]:
        """分析双人共同特征"""
        try:
            # 共同活跃时间
            user1_dates = set(msg.get('timestamp', '')[:10] for msg in user1_messages)
            user2_dates = set(msg.get('timestamp', '')[:10] for msg in user2_messages)
            common_dates = user1_dates.intersection(user2_dates)
            
            # 消息模式相似度
            similarity = self._calculate_message_similarity(user1_messages, user2_messages)
            
            return {
                'common_active_days': len(common_dates),
                'total_interaction_days': len(user1_dates.union(user2_dates)),
                'similarity_score': round(similarity, 4),
                'interaction_frequency': {
                    'user1_avg_per_day': round(len(user1_messages) / max(len(user1_dates), 1), 2),
                    'user2_avg_per_day': round(len(user2_messages) / max(len(user2_dates), 1), 2)
                }
            }
            
        except Exception as e:
            logger.error(f"双人共同特征分析失败: {e}")
            return {}
    
    def _analyze_duo_vocabulary(self, user1_messages: List[Dict], 
                              user2_messages: List[Dict]) -> Dict[str, Any]:
        """分析双人词汇（仅双人）"""
        # 合并两人的消息
        all_messages = user1_messages + user2_messages
        all_text = ' '.join(str(msg.get('message', '')) for msg in all_messages)
        
        # 使用jieba分词
        import jieba
        words = list(jieba.cut(all_text))
        filtered_words = [word.strip() for word in words 
                         if len(word.strip()) > 1 and not self.personal_analyzer._is_stop_word(word)]
        word_freq = Counter(filtered_words)
        
        return {
            'common_words': [{'word': word, 'frequency': freq} 
                           for word, freq in word_freq.most_common(50)]
        }
    
    def _analyze_duo_ai(self, user2_messages: List[Dict], params: Dict[str, Any]) -> Dict[str, Any]:
        """AI分析对方消息"""
        if not params.get('enable_ai', False):
            return {'status': 'disabled', 'message': 'AI分析未启用'}
        
        # 提取对方消息用于AI分析
        opponent_text = ' '.join(str(msg.get('message', '')) for msg in user2_messages)
        
        # 模拟AI分析结果
        analysis_result = {
            'opponent_communication_style': '分析中...',
            'opponent_personality_traits': '分析中...',
            'relationship_dynamics': '分析中...',
            'interaction_patterns': '分析中...'
        }
        
        return analysis_result
    
    def _calculate_message_similarity(self, messages1: List[Dict], messages2: List[Dict]) -> float:
        """计算消息相似度"""
        def get_message_features(messages):
            lengths = [len(str(msg.get('message', ''))) for msg in messages]
            types = [msg.get('message_type', 'text') for msg in messages]
            return {
                'avg_length': sum(lengths) / len(lengths) if lengths else 0,
                'type_distribution': dict(Counter(types))
            }
        
        features1 = get_message_features(messages1)
        features2 = get_message_features(messages2)
        
        # 简单的相似度计算
        length_sim = 1 - abs(features1['avg_length'] - features2['avg_length']) / max(features1['avg_length'], features2['avg_length'], 1)
        
        return max(0, length_sim)

# 全局增强版双人报告分析器实例
enhanced_duo_analyzer = EnhancedDuoReportAnalyzer()

def get_global_enhanced_duo_analyzer() -> EnhancedDuoReportAnalyzer:
    """获取全局增强版双人报告分析器实例"""
    return enhanced_duo_analyzer