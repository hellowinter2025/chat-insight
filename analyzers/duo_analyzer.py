#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
双人报告分析器 - 专门处理两人对话的深度分析
"""

from collections import defaultdict, Counter
from datetime import datetime, timedelta
from typing import Dict, Any, List, Tuple, Optional
import logging
import re

from utils.memory_manager import get_global_memory_manager
from analyzers.personal_analyzer import PersonalReportAnalyzer

logger = logging.getLogger(__name__)

class DuoReportAnalyzer:
    """双人报告分析器"""
    
    def __init__(self):
        self.memory_manager = get_global_memory_manager()
        self.personal_analyzer = PersonalReportAnalyzer()
        
    def analyze_duo_report(self, messages: List[Dict[str, Any]], 
                          user1_name: str, user2_name: str,
                          params: Dict[str, Any]) -> Dict[str, Any]:
        """
        生成双人对话报告
        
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
            
            # 分别分析两位用户的个人数据
            user1_stats = self.personal_analyzer.analyze_comprehensive_personal_report(
                user1_messages, params
            )
            user2_stats = self.personal_analyzer.analyze_comprehensive_personal_report(
                user2_messages, params
            )
            
            # 分析互动模式
            interaction_analysis = self._analyze_interaction_patterns(
                messages, user1_name, user2_name
            )
            
            # 分析共同特征
            shared_analysis = self._analyze_shared_characteristics(
                user1_messages, user2_messages, user1_name, user2_name
            )
            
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
                'shared_analysis': shared_analysis
            }
            
            logger.info("双人报告生成完成")
            return duo_report
            
        except Exception as e:
            logger.error(f"生成双人报告失败: {e}")
            raise
    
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
    
    def _analyze_interaction_patterns(self, messages: List[Dict[str, Any]], 
                                    user1_name: str, user2_name: str) -> Dict[str, Any]:
        """分析互动模式"""
        try:
            # 按时间排序消息
            sorted_messages = sorted(messages, key=lambda x: x.get('timestamp', ''))
            
            # 回复时长分析
            reply_times = self._analyze_reply_times(sorted_messages, user1_name, user2_name)
            
            # 对话轮次分析
            conversation_turns = self._analyze_conversation_turns(sorted_messages, user1_name, user2_name)
            
            # 活跃时段分析
            time_patterns = self._analyze_time_patterns(sorted_messages, user1_name, user2_name)
            
            # 话题延续性分析
            topic_continuity = self._analyze_topic_continuity(sorted_messages)
            
            return {
                'reply_analysis': reply_times,
                'conversation_dynamics': conversation_turns,
                'time_interaction': time_patterns,
                'topic_analysis': topic_continuity,
                'interaction_summary': self._summarize_interactions(reply_times, conversation_turns)
            }
            
        except Exception as e:
            logger.error(f"互动模式分析失败: {e}")
            return {}
    
    def _analyze_reply_times(self, messages: List[Dict[str, Any]], 
                           user1_name: str, user2_name: str) -> Dict[str, Any]:
        """分析回复时间"""
        reply_data = []
        
        for i in range(1, len(messages)):
            current_msg = messages[i]
            previous_msg = messages[i-1]
            
            current_sender = current_msg.get('friend_name', '')
            previous_sender = previous_msg.get('friend_name', '')
            
            # 只分析不同用户间的回复
            if current_sender != previous_sender:
                try:
                    current_time = datetime.fromisoformat(current_msg.get('timestamp', '').replace('Z', '+00:00'))
                    previous_time = datetime.fromisoformat(previous_msg.get('timestamp', '').replace('Z', '+00:00'))
                    
                    reply_time = (current_time - previous_time).total_seconds()
                    
                    if reply_time > 0:  # 确保回复时间为正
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
            },
            'detailed_replies': reply_data[:50]  # 限制详细数据数量
        }
    
    def _analyze_conversation_turns(self, messages: List[Dict[str, Any]], 
                                  user1_name: str, user2_name: str) -> Dict[str, Any]:
        """分析对话轮次"""
        turns = []
        current_turn = {'speaker': None, 'message_count': 0, 'start_time': None, 'end_time': None}
        
        for msg in messages:
            sender = msg.get('friend_name', '')
            
            if sender != current_turn['speaker']:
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
            else:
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
            'turn_balance': round(len(user1_turns) / max(len(turns), 1) * 100, 2),
            'sample_turns': turns[:20]  # 限制样本数量
        }
    
    def _analyze_time_patterns(self, messages: List[Dict[str, Any]], 
                             user1_name: str, user2_name: str) -> Dict[str, Any]:
        """分析时间互动模式"""
        # 24小时分布
        hourly_interaction = [[0, 0] for _ in range(24)]  # [user1_count, user2_count]
        
        for msg in messages:
            try:
                hour = int(msg.get('timestamp', '')[11:13])
                sender = msg.get('friend_name', '')
                
                if 0 <= hour <= 23:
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
            ],
            'peak_interaction_hours': self._find_peak_interaction_hours(hourly_interaction)
        }
    
    def _analyze_topic_continuity(self, messages: List[Dict[str, Any]]) -> Dict[str, Any]:
        """分析话题延续性"""
        # 简化的话题分析，基于消息内容相似度
        topics = []
        current_topic = {'keywords': [], 'message_count': 0, 'duration': 0}
        
        # 提取关键词（简化版）
        for msg in messages[:100]:  # 限制分析数量
            content = str(msg.get('message', ''))
            # 简单的关键词提取
            words = re.findall(r'[\u4e00-\u9fa5]{2,4}', content)  # 2-4字中文词
            if words:
                current_topic['keywords'].extend(words[:3])  # 取前3个词
                current_topic['message_count'] += 1
        
        return {
            'topic_segments': [current_topic] if current_topic['message_count'] > 0 else [],
            'average_topic_length': current_topic['message_count'] if current_topic['message_count'] > 0 else 0
        }
    
    def _analyze_shared_characteristics(self, user1_messages: List[Dict], 
                                      user2_messages: List[Dict],
                                      user1_name: str, user2_name: str) -> Dict[str, Any]:
        """分析共同特征"""
        try:
            # 共同活跃时间
            user1_dates = set(msg.get('timestamp', '')[:10] for msg in user1_messages)
            user2_dates = set(msg.get('timestamp', '')[:10] for msg in user2_messages)
            common_dates = user1_dates.intersection(user2_dates)
            
            # 共同话题词（简化版）
            user1_words = self._extract_significant_words(user1_messages)
            user2_words = self._extract_significant_words(user2_messages)
            common_words = list(user1_words.intersection(user2_words))
            
            # 消息模式相似度
            similarity = self._calculate_message_similarity(user1_messages, user2_messages)
            
            return {
                'common_active_days': len(common_dates),
                'total_interaction_days': len(user1_dates.union(user2_dates)),
                'common_words': common_words[:20],  # 取前20个
                'similarity_score': round(similarity, 4),
                'interaction_frequency': {
                    'user1_avg_per_day': round(len(user1_messages) / max(len(user1_dates), 1), 2),
                    'user2_avg_per_day': round(len(user2_messages) / max(len(user2_dates), 1), 2)
                }
            }
            
        except Exception as e:
            logger.error(f"共同特征分析失败: {e}")
            return {}
    
    def _extract_significant_words(self, messages: List[Dict]) -> set:
        """提取重要词汇"""
        all_words = []
        for msg in messages[:200]:  # 限制处理数量
            content = str(msg.get('message', ''))
            words = re.findall(r'[\u4e00-\u9fa5]{2,6}', content)  # 2-6字中文词
            all_words.extend(words)
        
        # 统计词频，返回高频词
        word_freq = Counter(all_words)
        return set(word for word, freq in word_freq.most_common(50))
    
    def _calculate_message_similarity(self, messages1: List[Dict], messages2: List[Dict]) -> float:
        """计算消息相似度"""
        # 简化的相似度计算
        # 基于消息长度、类型分布等简单特征
        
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
        
        return max(0, length_sim)  # 确保非负
    
    def _find_peak_interaction_hours(self, hourly_data: List[List[int]]) -> List[Dict[str, Any]]:
        """找出互动高峰期"""
        total_interactions = [sum(hour_data) for hour_data in hourly_data]
        avg_interaction = sum(total_interactions) / len(total_interactions)
        
        peaks = []
        for hour, total in enumerate(total_interactions):
            if total > avg_interaction * 1.5:  # 高于平均1.5倍
                peaks.append({
                    'hour': hour,
                    'total_interactions': total,
                    'user1_interactions': hourly_data[hour][0],
                    'user2_interactions': hourly_data[hour][1]
                })
        
        return sorted(peaks, key=lambda x: x['total_interactions'], reverse=True)[:5]
    
    def _summarize_interactions(self, reply_analysis: Dict[str, Any], 
                              conversation_dynamics: Dict[str, Any]) -> List[str]:
        """总结互动特点"""
        insights = []
        
        # 基于回复时间的洞察
        user1_avg_reply = reply_analysis.get('user1_to_user2', {}).get('average_reply_time', 0)
        user2_avg_reply = reply_analysis.get('user2_to_user1', {}).get('average_reply_time', 0)
        
        if user1_avg_reply > 0 and user2_avg_reply > 0:
            if user1_avg_reply < user2_avg_reply * 0.7:
                insights.append("用户1回复更积极主动")
            elif user2_avg_reply < user1_avg_reply * 0.7:
                insights.append("用户2回复更积极主动")
        
        # 基于对话轮次的洞察
        turn_balance = conversation_dynamics.get('turn_balance', 50)
        if turn_balance > 60:
            insights.append("用户1在对话中更主导")
        elif turn_balance < 40:
            insights.append("用户2在对话中更主导")
        else:
            insights.append("双方对话参与度较为均衡")
        
        return insights

# 全局双人报告分析器实例
duo_analyzer = DuoReportAnalyzer()

def get_global_duo_analyzer() -> DuoReportAnalyzer:
    """获取全局双人报告分析器实例"""
    return duo_analyzer