#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
个人报告分析器 - 专门处理个人聊天记录的深度分析
"""

import re
import jieba
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Dict, Any, List, Tuple
import logging

from utils.memory_manager import get_global_memory_manager
from reports.models import BasicStats, TimeDistribution, SocialRelations, FriendRanking

logger = logging.getLogger(__name__)

class PersonalReportAnalyzer:
    """个人报告分析器"""
    
    def __init__(self):
        self.memory_manager = get_global_memory_manager()
        jieba.initialize()  # 初始化jieba分词
        
    def analyze_comprehensive_personal_report(self, messages: List[Dict[str, Any]], 
                                           params: Dict[str, Any]) -> Dict[str, Any]:
        """
        生成综合个人报告
        
        Args:
            messages: 消息数据列表
            params: 分析参数
            
        Returns:
            Dict[str, Any]: 完整的个人报告数据
        """
        try:
            logger.info("开始生成个人综合报告")
            
            # 执行各项分析
            basic_stats = self._analyze_personal_basic_stats(messages, params)
            time_analysis = self._analyze_personal_time_patterns(messages, params)
            social_analysis = self._analyze_personal_social_relations(messages, params)
            behavioral_analysis = self._analyze_behavioral_patterns(messages, params)
            vocabulary_analysis = self._analyze_vocabulary_patterns(messages, params)
            
            # 合并所有分析结果
            comprehensive_report = {
                'basic_stats': basic_stats,
                'time_analysis': time_analysis,
                'social_analysis': social_analysis,
                'behavioral_analysis': behavioral_analysis,
                'vocabulary_analysis': vocabulary_analysis
            }
            
            logger.info("个人综合报告生成完成")
            return comprehensive_report
            
        except Exception as e:
            logger.error(f"生成个人综合报告失败: {e}")
            raise
    
    def _analyze_personal_basic_stats(self, messages: List[Dict[str, Any]], 
                                    params: Dict[str, Any]) -> Dict[str, Any]:
        """分析个人基础统计"""
        try:
            total_messages = len(messages)
            total_words = sum(len(str(msg.get('message', ''))) for msg in messages)
            active_days = len(set(msg['timestamp'][:10] for msg in messages if msg.get('timestamp')))
            
            # 平台分布
            platform_counter = Counter(msg.get('platform', 'unknown') for msg in messages)
            
            # 消息类型分布
            type_counter = Counter(msg.get('message_type', 'text') for msg in messages)
            
            # 发送vs接收统计（基于sender_id判断）
            sent_count = sum(1 for msg in messages if self._is_message_sent_by_user(msg))
            received_count = total_messages - sent_count
            
            # 好友统计
            friend_counter = Counter(msg.get('friend_name', '未知') for msg in messages)
            unique_friends = len(friend_counter)
            
            # 群聊vs私聊统计
            chat_type_counter = Counter(msg.get('chat_type', 'unknown') for msg in messages)
            
            return {
                'total_messages': total_messages,
                'total_words': total_words,
                'total_characters': sum(len(str(msg.get('message', ''))) for msg in messages),
                'active_days': active_days,
                'unique_friends': unique_friends,
                'messages_per_day': round(total_messages / max(active_days, 1), 2),
                'words_per_message': round(total_words / max(total_messages, 1), 2),
                'platform_distribution': dict(platform_counter),
                'message_type_distribution': dict(type_counter),
                'sent_vs_received': {
                    'sent': sent_count,
                    'received': received_count,
                    'sent_ratio': round(sent_count / max(total_messages, 1) * 100, 2)
                },
                'chat_type_distribution': dict(chat_type_counter),
                'top_friends': dict(friend_counter.most_common(10))
            }
            
        except Exception as e:
            logger.error(f"个人基础统计分析失败: {e}")
            return {}
    
    def _analyze_personal_time_patterns(self, messages: List[Dict[str, Any]], 
                                      params: Dict[str, Any]) -> Dict[str, Any]:
        """分析个人时间模式"""
        try:
            # 24小时分布（区分发送和接收）
            hourly_sent = [0] * 24
            hourly_received = [0] * 24
            
            # 星期分布
            weekday_sent = [0] * 7
            weekday_received = [0] * 7
            
            # 月份活跃度
            monthly_activity = defaultdict(int)
            
            for msg in messages:
                try:
                    timestamp = msg.get('timestamp', '')
                    if len(timestamp) < 19:  # 确保时间戳格式正确
                        continue
                        
                    # 解析时间
                    hour = int(timestamp[11:13])
                    weekday = datetime.strptime(timestamp[:10], '%Y-%m-%d').weekday()  # 0=周一
                    month = timestamp[:7]  # YYYY-MM
                    
                    # 判断是发送还是接收
                    is_sent = self._is_message_sent_by_user(msg)
                    
                    # 更新统计
                    if 0 <= hour <= 23:
                        if is_sent:
                            hourly_sent[hour] += 1
                        else:
                            hourly_received[hour] += 1
                    
                    if 0 <= weekday <= 6:
                        if is_sent:
                            weekday_sent[weekday] += 1
                        else:
                            weekday_received[weekday] += 1
                    
                    monthly_activity[month] += 1
                    
                except (ValueError, IndexError) as e:
                    logger.debug(f"时间解析失败: {e}")
                    continue
            
            # 最活跃时段分析
            peak_hours_sent = self._find_peak_periods(hourly_sent)
            peak_hours_received = self._find_peak_periods(hourly_received)
            
            # 活跃星期分析
            weekday_names = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
            peak_weekdays_sent = self._find_peak_periods(weekday_sent, weekday_names)
            peak_weekdays_received = self._find_peak_periods(weekday_received, weekday_names)
            
            return {
                'hourly_patterns': {
                    'sent_distribution': [{'hour': i, 'count': count} for i, count in enumerate(hourly_sent)],
                    'received_distribution': [{'hour': i, 'count': count} for i, count in enumerate(hourly_received)],
                    'peak_hours_sent': peak_hours_sent,
                    'peak_hours_received': peak_hours_received
                },
                'weekday_patterns': {
                    'sent_distribution': [{'weekday': weekday_names[i], 'count': count} 
                                        for i, count in enumerate(weekday_sent)],
                    'received_distribution': [{'weekday': weekday_names[i], 'count': count} 
                                           for i, count in enumerate(weekday_received)],
                    'peak_weekdays_sent': peak_weekdays_sent,
                    'peak_weekdays_received': peak_weekdays_received
                },
                'monthly_activity': [{'month': month, 'count': count} 
                                   for month, count in sorted(monthly_activity.items())],
                'activity_summary': self._summarize_activity_patterns(hourly_sent, hourly_received, 
                                                                    weekday_sent, weekday_received)
            }
            
        except Exception as e:
            logger.error(f"个人时间模式分析失败: {e}")
            return {}
    
    def _analyze_personal_social_relations(self, messages: List[Dict[str, Any]], 
                                         params: Dict[str, Any]) -> Dict[str, Any]:
        """分析个人社交关系"""
        try:
            friend_stats = defaultdict(lambda: {
                'total_messages': 0,
                'sent_messages': 0,
                'received_messages': 0,
                'total_words': 0,
                'sent_words': 0,
                'received_words': 0,
                'first_interaction': None,
                'last_interaction': None,
                'platforms': set(),
                'message_types': set()
            })
            
            # 统计每个好友的详细信息
            for msg in messages:
                friend_name = msg.get('friend_name', '未知')
                timestamp = msg.get('timestamp', '')
                message_content = str(msg.get('message', ''))
                platform = msg.get('platform', '')
                msg_type = msg.get('message_type', 'text')
                
                stats = friend_stats[friend_name]
                is_sent = self._is_message_sent_by_user(msg)
                
                # 更新计数
                stats['total_messages'] += 1
                stats['total_words'] += len(message_content)
                
                if is_sent:
                    stats['sent_messages'] += 1
                    stats['sent_words'] += len(message_content)
                else:
                    stats['received_messages'] += 1
                    stats['received_words'] += len(message_content)
                
                # 更新时间和平台信息
                if stats['first_interaction'] is None or timestamp < stats['first_interaction']:
                    stats['first_interaction'] = timestamp
                if stats['last_interaction'] is None or timestamp > stats['last_interaction']:
                    stats['last_interaction'] = timestamp
                
                stats['platforms'].add(platform)
                stats['message_types'].add(msg_type)
            
            # 计算衍生统计
            for stats in friend_stats.values():
                stats['avg_message_length'] = round(stats['total_words'] / max(stats['total_messages'], 1), 2)
                stats['sent_ratio'] = round(stats['sent_messages'] / max(stats['total_messages'], 1) * 100, 2)
                stats['response_rate'] = self._calculate_response_rate(stats)
                stats['platforms'] = list(stats['platforms'])
                stats['message_types'] = list(stats['message_types'])
            
            # 生成排行榜
            ranking_limit = params.get('ranking_limit', 20)
            
            # 按不同维度排序
            by_total_messages = sorted(friend_stats.items(), 
                                     key=lambda x: x[1]['total_messages'], reverse=True)[:ranking_limit]
            by_sent_messages = sorted(friend_stats.items(), 
                                    key=lambda x: x[1]['sent_messages'], reverse=True)[:ranking_limit]
            by_received_messages = sorted(friend_stats.items(), 
                                        key=lambda x: x[1]['received_messages'], reverse=True)[:ranking_limit]
            by_response_rate = sorted(friend_stats.items(), 
                                    key=lambda x: x[1]['response_rate'], reverse=True)[:ranking_limit]
            
            # 格式化排行榜
            rankings = {
                'total_messages': self._format_friend_rankings(by_total_messages, 'total_messages'),
                'sent_messages': self._format_friend_rankings(by_sent_messages, 'sent_messages'),
                'received_messages': self._format_friend_rankings(by_received_messages, 'received_messages'),
                'response_rate': self._format_friend_rankings(by_response_rate, 'response_rate')
            }
            
            return {
                'friend_statistics': {name: dict(stats) for name, stats in friend_stats.items()},
                'rankings': rankings,
                'relationship_summary': self._summarize_relationships(friend_stats)
            }
            
        except Exception as e:
            logger.error(f"个人社交关系分析失败: {e}")
            return {}
    
    def _analyze_behavioral_patterns(self, messages: List[Dict[str, Any]], 
                                   params: Dict[str, Any]) -> Dict[str, Any]:
        """分析行为模式"""
        try:
            # 消息长度分布
            message_lengths = [len(str(msg.get('message', ''))) for msg in messages]
            length_distribution = self._categorize_message_lengths(message_lengths)
            
            # 回复时长分析
            reply_times = self._analyze_reply_patterns(messages)
            
            # 活跃时段连续性分析
            activity_continuity = self._analyze_activity_continuity(messages)
            
            # 消息密度分析
            message_density = self._analyze_message_density(messages)
            
            return {
                'message_length_analysis': {
                    'distribution': length_distribution,
                    'average_length': round(sum(message_lengths) / len(message_lengths), 2) if message_lengths else 0,
                    'median_length': sorted(message_lengths)[len(message_lengths)//2] if message_lengths else 0,
                    'length_variance': self._calculate_variance(message_lengths) if len(message_lengths) > 1 else 0
                },
                'reply_pattern_analysis': reply_times,
                'activity_continuity': activity_continuity,
                'message_density': message_density,
                'behavioral_insights': self._generate_behavioral_insights(length_distribution, 
                                                                       reply_times, activity_continuity)
            }
            
        except Exception as e:
            logger.error(f"行为模式分析失败: {e}")
            return {}
    
    def _analyze_vocabulary_patterns(self, messages: List[Dict[str, Any]], 
                                   params: Dict[str, Any]) -> Dict[str, Any]:
        """分析词汇模式"""
        try:
            # 收集所有文本消息
            text_messages = [str(msg.get('message', '')) for msg in messages 
                           if msg.get('message_type') == 'text' and msg.get('message')]
            
            if not text_messages:
                return {'error': '没有文本消息可供分析'}
            
            # 合并所有文本
            all_text = ' '.join(text_messages)
            
            # jieba分词分析
            words = list(jieba.cut(all_text))
            
            # 过滤停用词和短词
            filtered_words = [word.strip() for word in words 
                            if len(word.strip()) > 1 and not self._is_stop_word(word)]
            
            # 词频统计
            word_freq = Counter(filtered_words)
            top_words = word_freq.most_common(100)
            
            # 词性分析（简化版）
            word_categories = self._categorize_words(top_words)
            
            # 词汇多样性指标
            vocabulary_diversity = {
                'unique_words': len(word_freq),
                'total_words': len(filtered_words),
                'lexical_diversity': round(len(word_freq) / max(len(filtered_words), 1), 4),
                'average_word_frequency': round(sum(freq for _, freq in top_words) / len(top_words), 2)
            }
            
            # 常用短语分析
            phrases = self._extract_common_phrases(text_messages)
            
            return {
                'word_frequency': [{'word': word, 'frequency': freq} for word, freq in top_words[:50]],
                'word_categories': word_categories,
                'vocabulary_diversity': vocabulary_diversity,
                'common_phrases': phrases[:20],
                'vocabulary_insights': self._generate_vocabulary_insights(vocabulary_diversity, top_words)
            }
            
        except Exception as e:
            logger.error(f"词汇模式分析失败: {e}")
            return {}
    
    def _is_message_sent_by_user(self, message: Dict[str, Any]) -> bool:
        """判断消息是否由用户发送"""
        # 这里需要根据实际数据结构调整判断逻辑
        # 可能需要检查sender_id是否等于用户的标识
        sender_id = message.get('sender_id', '')
        # 假设用户发送的消息sender_id为空或特定值
        return sender_id == '' or sender_id == 'self' or '我' in str(message.get('friend_name', ''))
    
    def _find_peak_periods(self, data: List[int], labels: List[str] = None) -> List[Dict[str, Any]]:
        """找出高峰期"""
        if not data:
            return []
        
        # 计算平均值
        avg = sum(data) / len(data)
        # 找出高于平均值1.5倍的时间段
        peaks = []
        for i, value in enumerate(data):
            if value > avg * 1.5:
                label = labels[i] if labels else f"{i}时"
                peaks.append({
                    'period': label,
                    'value': value,
                    'deviation': round((value - avg) / avg * 100, 2)
                })
        
        return sorted(peaks, key=lambda x: x['value'], reverse=True)[:5]
    
    def _calculate_response_rate(self, stats: Dict[str, Any]) -> float:
        """计算回复率"""
        total = stats['total_messages']
        sent = stats['sent_messages']
        if total == 0:
            return 0.0
        # 简化的回复率计算
        return round((sent / total) * 100, 2)
    
    def _format_friend_rankings(self, sorted_data: List[Tuple[str, Dict]], sort_key: str) -> List[Dict[str, Any]]:
        """格式化好友排行榜"""
        rankings = []
        for rank, (friend_name, stats) in enumerate(sorted_data, 1):
            rankings.append({
                'rank': rank,
                'friend_name': friend_name,
                'value': stats[sort_key],
                'total_messages': stats['total_messages'],
                'sent_messages': stats['sent_messages'],
                'received_messages': stats['received_messages'],
                'avg_length': stats['avg_message_length']
            })
        return rankings
    
    def _is_stop_word(self, word: str) -> bool:
        """判断是否为停用词"""
        stop_words = {
            '的', '了', '在', '是', '我', '有', '和', '就', '不', '人', '都', '一', '一个',
            '上', '也', '很', '到', '说', '要', '去', '你', '会', '着', '没有', '看', '好',
            '自己', '这', '那', '里', '就是', '可以', '时候', '现在', '什么', '因为', '所以'
        }
        return word.strip() in stop_words
    
    def _categorize_words(self, word_freq_list: List[Tuple[str, int]]) -> Dict[str, int]:
        """词性分类（简化版）"""
        categories = defaultdict(int)
        
        for word, freq in word_freq_list:
            if re.match(r'^[\u4e00-\u9fa5]+$', word):  # 中文
                if len(word) == 1:
                    categories['单字词'] += freq
                elif len(word) == 2:
                    categories['双字词'] += freq
                else:
                    categories['多字词'] += freq
            elif re.match(r'^[a-zA-Z]+$', word):  # 英文
                categories['英文单词'] += freq
            elif re.match(r'^\d+$', word):  # 数字
                categories['数字'] += freq
            else:
                categories['其他'] += freq
        
        return dict(categories)
    
    def _extract_common_phrases(self, messages: List[str]) -> List[Dict[str, Any]]:
        """提取常用短语"""
        # 简化的短语提取
        phrases = []
        for message in messages[:1000]:  # 限制处理数量
            # 提取常见的2-4字短语
            for i in range(len(message) - 1):
                for length in [2, 3, 4]:
                    if i + length <= len(message):
                        phrase = message[i:i+length]
                        if len(phrase.strip()) >= 2:
                            phrases.append(phrase)
        
        phrase_freq = Counter(phrases)
        return [{'phrase': phrase, 'frequency': freq} 
                for phrase, freq in phrase_freq.most_common(20)]
    
    def _summarize_activity_patterns(self, hourly_sent: List[int], hourly_received: List[int],
                                   weekday_sent: List[int], weekday_received: List[int]) -> Dict[str, Any]:
        """总结活动模式"""
        return {
            'most_active_hour_sent': hourly_sent.index(max(hourly_sent)) if hourly_sent else 0,
            'most_active_hour_received': hourly_received.index(max(hourly_received)) if hourly_received else 0,
            'most_active_weekday_sent': weekday_sent.index(max(weekday_sent)) if weekday_sent else 0,
            'most_active_weekday_received': weekday_received.index(max(weekday_received)) if weekday_received else 0,
            'night_owl_score': sum(hourly_sent[22:] + hourly_sent[:6]),  # 深夜活跃度
            'early_bird_score': sum(hourly_sent[5:9])  # 早起活跃度
        }
    
    def _summarize_relationships(self, friend_stats: Dict[str, Dict]) -> Dict[str, Any]:
        """总结关系特征"""
        if not friend_stats:
            return {}
        
        total_friends = len(friend_stats)
        avg_messages = sum(stats['total_messages'] for stats in friend_stats.values()) / total_friends
        most_active_friend = max(friend_stats.items(), key=lambda x: x[1]['total_messages'])
        
        return {
            'total_friends': total_friends,
            'average_messages_per_friend': round(avg_messages, 2),
            'most_active_friend': most_active_friend[0],
            'most_active_friend_count': most_active_friend[1]['total_messages'],
            'communication_balance': self._assess_communication_balance(friend_stats)
        }
    
    def _assess_communication_balance(self, friend_stats: Dict[str, Dict]) -> str:
        """评估沟通平衡性"""
        sent_ratios = [stats['sent_ratio'] for stats in friend_stats.values()]
        if not sent_ratios:
            return "数据不足"
        
        avg_sent_ratio = sum(sent_ratios) / len(sent_ratios)
        if avg_sent_ratio > 70:
            return "主动型沟通者"
        elif avg_sent_ratio < 30:
            return "被动型沟通者"
        else:
            return "平衡型沟通者"
    
    def _categorize_message_lengths(self, lengths: List[int]) -> Dict[str, int]:
        """分类消息长度"""
        categories = {
            '极短(1-10字)': 0,
            '短(11-50字)': 0,
            '中等(51-100字)': 0,
            '长(101-200字)': 0,
            '很长(200字以上)': 0
        }
        
        for length in lengths:
            if length <= 10:
                categories['极短(1-10字)'] += 1
            elif length <= 50:
                categories['短(11-50字)'] += 1
            elif length <= 100:
                categories['中等(51-100字)'] += 1
            elif length <= 200:
                categories['长(101-200字)'] += 1
            else:
                categories['很长(200字以上)'] += 1
        
        return categories
    
    def _analyze_reply_patterns(self, messages: List[Dict[str, Any]]) -> Dict[str, Any]:
        """分析回复模式"""
        # 简化实现，实际需要更复杂的时序分析
        return {
            'average_reply_time': '待实现',
            'fastest_reply_time': '待实现',
            'slowest_reply_time': '待实现'
        }
    
    def _analyze_activity_continuity(self, messages: List[Dict[str, Any]]) -> Dict[str, Any]:
        """分析活动连续性"""
        return {
            'longest_active_streak': '待实现',
            'average_session_duration': '待实现',
            'activity_gaps': '待实现'
        }
    
    def _analyze_message_density(self, messages: List[Dict[str, Any]]) -> Dict[str, Any]:
        """分析消息密度"""
        return {
            'messages_per_hour': '待实现',
            'peak_density_periods': '待实现',
            'density_variation': '待实现'
        }
    
    def _calculate_variance(self, data: List[float]) -> float:
        """计算方差"""
        if len(data) <= 1:
            return 0.0
        mean = sum(data) / len(data)
        return sum((x - mean) ** 2 for x in data) / (len(data) - 1)
    
    def _generate_behavioral_insights(self, length_dist: Dict[str, int], 
                                    reply_patterns: Dict[str, Any],
                                    continuity: Dict[str, Any]) -> List[str]:
        """生成行为洞察"""
        insights = []
        
        # 基于长度分布的洞察
        long_msg_ratio = (length_dist.get('长(101-200字)', 0) + 
                         length_dist.get('很长(200字以上)', 0))
        total_msgs = sum(length_dist.values())
        
        if total_msgs > 0:
            long_ratio = long_msg_ratio / total_msgs
            if long_ratio > 0.3:
                insights.append("倾向于发送较长的消息")
            elif long_ratio < 0.1:
                insights.append("倾向于发送简短的消息")
        
        return insights
    
    def _generate_vocabulary_insights(self, diversity: Dict[str, Any], 
                                    top_words: List[Tuple[str, int]]) -> List[str]:
        """生成词汇洞察"""
        insights = []
        
        if diversity['lexical_diversity'] > 0.5:
            insights.append("词汇使用丰富多样")
        elif diversity['lexical_diversity'] < 0.2:
            insights.append("词汇使用相对集中")
        
        # 基于高频词的洞察
        if top_words:
            most_common_word = top_words[0][0]
            insights.append(f"最常用的词是 '{most_common_word}'")
        
        return insights

# 全局个人报告分析器实例
personal_analyzer = PersonalReportAnalyzer()

def get_global_personal_analyzer() -> PersonalReportAnalyzer:
    """获取全局个人报告分析器实例"""
    return personal_analyzer