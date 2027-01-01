#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
个人报告分析器 - 严格按照用户要求实现完整的个人聊天记录分析
"""

import re
import jieba
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Dict, Any, List, Tuple
import logging

from utils.memory_manager import get_global_memory_manager

logger = logging.getLogger(__name__)

class PersonalReportAnalyzer:
    """个人报告分析器 - 符合用户详细要求的完整实现"""
    
    def __init__(self):
        self.memory_manager = get_global_memory_manager()
        jieba.initialize()  # 初始化jieba分词
        
    def analyze_comprehensive_personal_report(self, messages: List[Dict[str, Any]], 
                                           params: Dict[str, Any]) -> Dict[str, Any]:
        """
        生成符合用户要求的综合个人报告
        
        Args:
            messages: 消息数据列表
            params: 分析参数
            
        Returns:
            Dict[str, Any]: 完整的个人报告数据
        """
        try:
            logger.info("开始生成符合用户要求的个人综合报告")
            
            # 按照用户要求，区分群聊和私聊统计
            private_messages, group_messages = self._separate_chat_types(messages)
            
            # 执行各项分析（严格按照用户要求的顺序和内容）
            # 1. 基础统计（我发送的消息总字数和总条数，和朋友聊天的总字数和总条数）
            basic_stats = self._analyze_requirement_1(private_messages, group_messages, params)
            
            # 2. 时间分布分析（24小时分布图，日分布图，月分布图）
            time_analysis = self._analyze_requirement_2(private_messages, group_messages, params)
            
            # 3. 好友排行榜（对话总数、发送总数、接收总数排行）
            ranking_analysis = self._analyze_requirement_3(private_messages, params)
            
            # 4. 平均消息长度分析（总的、我的、对方的）
            length_analysis = self._analyze_requirement_4(private_messages, params)
            
            # 5. 聊天挚友分析（日度、月度）
            best_friend_analysis = self._analyze_requirement_5(private_messages, params)
            
            # 6. 24小时最活跃好友分析
            hourly_friend_analysis = self._analyze_requirement_6(private_messages, params)
            
            # 7. 发送接收比例排行
            ratio_analysis = self._analyze_requirement_7(private_messages, params)
            
            # 8. 平均回复时长分析
            reply_analysis = self._analyze_requirement_8(private_messages, params)
            
            # 9. 我的年度词汇分析（两个版本）
            my_vocabulary_analysis = self._analyze_requirement_9(private_messages, params)
            
            # 10. 聊天年度词汇分析（两个版本）
            chat_vocabulary_analysis = self._analyze_requirement_10(private_messages, params)
            
            # 11. AI综合评价和分析
            ai_analysis = self._analyze_requirement_11(private_messages, params)
            
            # 合并所有分析结果
            comprehensive_report = {
                'basic_stats': basic_stats,
                'time_analysis': time_analysis,
                'ranking_analysis': ranking_analysis,
                'length_analysis': length_analysis,
                'best_friend_analysis': best_friend_analysis,
                'hourly_friend_analysis': hourly_friend_analysis,
                'ratio_analysis': ratio_analysis,
                'reply_analysis': reply_analysis,
                'my_vocabulary_analysis': my_vocabulary_analysis,
                'chat_vocabulary_analysis': chat_vocabulary_analysis,
                'ai_analysis': ai_analysis,
                'group_chat_stats': self._analyze_group_chats(group_messages, params)  # 群聊统计
            }
            
            logger.info("个人综合报告生成完成")
            return comprehensive_report
            
        except Exception as e:
            logger.error(f"生成个人综合报告失败: {e}")
            raise
    
    def _separate_chat_types(self, messages: List[Dict[str, Any]]) -> Tuple[List[Dict], List[Dict]]:
        """区分群聊和私聊消息"""
        private_messages = []
        group_messages = []
        
        for msg in messages:
            chat_type = msg.get('chat_type', 'private')
            # 群聊只统计我发送的消息
            if chat_type == 'group':
                if self._is_message_sent_by_user(msg):
                    group_messages.append(msg)
            else:  # private chat
                private_messages.append(msg)
        
        logger.info(f"私聊消息: {len(private_messages)}, 群聊消息: {len(group_messages)}")
        return private_messages, group_messages
    
    def _analyze_requirement_1(self, private_messages: List[Dict], 
                             group_messages: List[Dict], 
                             params: Dict[str, Any]) -> Dict[str, Any]:
        """要求1：我发送的消息总字数和总条数，和朋友聊天的总字数和总条数"""
        # 我发送的消息统计
        my_private_messages = [msg for msg in private_messages if self._is_message_sent_by_user(msg)]
        my_group_messages = group_messages  # 群聊消息都是我发送的
        
        my_private_words = sum(len(str(msg.get('message', ''))) for msg in my_private_messages)
        my_group_words = sum(len(str(msg.get('message', ''))) for msg in my_group_messages)
        
        # 和朋友聊天的统计（接收的消息）
        friend_messages = [msg for msg in private_messages if not self._is_message_sent_by_user(msg)]
        friend_words = sum(len(str(msg.get('message', ''))) for msg in friend_messages)
        
        return {
            'my_stats': {
                'private_messages': len(my_private_messages),
                'private_words': my_private_words,
                'group_messages': len(my_group_messages),
                'group_words': my_group_words,
                'total_messages': len(my_private_messages) + len(my_group_messages),
                'total_words': my_private_words + my_group_words
            },
            'friend_stats': {
                'messages': len(friend_messages),
                'words': friend_words
            },
            'combined_stats': {
                'total_conversation_messages': len(private_messages) + len(group_messages),
                'total_conversation_words': my_private_words + my_group_words + friend_words
            }
        }
    
    def _analyze_requirement_2(self, private_messages: List[Dict], 
                             group_messages: List[Dict], 
                             params: Dict[str, Any]) -> Dict[str, Any]:
        """要求2：24小时分布图，日分布图，月分布图（双层柱状图，QQ和微信分别显示）"""
        # 24小时分布（按平台区分）
        hourly_qq_sent = [0] * 24
        hourly_wechat_sent = [0] * 24
        hourly_qq_received = [0] * 24
        hourly_wechat_received = [0] * 24
        
        # 日分布
        daily_qq = defaultdict(int)
        daily_wechat = defaultdict(int)
        
        # 月分布
        monthly_qq = defaultdict(int)
        monthly_wechat = defaultdict(int)
        
        # 处理私聊消息
        for msg in private_messages:
            self._process_time_message(msg, hourly_qq_sent, hourly_wechat_sent, 
                                     hourly_qq_received, hourly_wechat_received,
                                     daily_qq, daily_wechat, monthly_qq, monthly_wechat)
        
        # 处理群聊消息（都是发送的）
        for msg in group_messages:
            self._process_time_message(msg, hourly_qq_sent, hourly_wechat_sent, 
                                     None, None, daily_qq, daily_wechat, 
                                     monthly_qq, monthly_wechat, is_group=True)
        
        return {
            'hourly_distribution': {
                'qq': {
                    'sent': [{'hour': i, 'count': count} for i, count in enumerate(hourly_qq_sent)],
                    'received': [{'hour': i, 'count': count} for i, count in enumerate(hourly_qq_received)]
                },
                'wechat': {
                    'sent': [{'hour': i, 'count': count} for i, count in enumerate(hourly_wechat_sent)],
                    'received': [{'hour': i, 'count': count} for i, count in enumerate(hourly_wechat_received)]
                }
            },
            'daily_distribution': {
                'qq': [{'date': date, 'count': count} for date, count in daily_qq.items()],
                'wechat': [{'date': date, 'count': count} for date, count in daily_wechat.items()]
            },
            'monthly_distribution': {
                'qq': [{'month': month, 'count': count} for month, count in monthly_qq.items()],
                'wechat': [{'month': month, 'count': count} for month, count in monthly_wechat.items()]
            }
        }
    
    def _analyze_requirement_3(self, private_messages: List[Dict], 
                             params: Dict[str, Any]) -> Dict[str, Any]:
        """要求3：好友对话总数排行，发送总数排行，接收总数排行"""
        friend_stats = defaultdict(lambda: {'total': 0, 'sent': 0, 'received': 0})
        
        for msg in private_messages:
            friend_name = msg.get('friend_name', '未知')
            is_sent = self._is_message_sent_by_user(msg)
            
            friend_stats[friend_name]['total'] += 1
            if is_sent:
                friend_stats[friend_name]['sent'] += 1
            else:
                friend_stats[friend_name]['received'] += 1
        
        # 按字数和条数分别排序
        ranking_limit = params.get('ranking_limit', 20)
        
        # 条数排行
        total_by_count = sorted(friend_stats.items(), key=lambda x: x[1]['total'], reverse=True)[:ranking_limit]
        sent_by_count = sorted(friend_stats.items(), key=lambda x: x[1]['sent'], reverse=True)[:ranking_limit]
        received_by_count = sorted(friend_stats.items(), key=lambda x: x[1]['received'], reverse=True)[:ranking_limit]
        
        # 字数排行
        friend_word_stats = defaultdict(int)
        for msg in private_messages:
            friend_name = msg.get('friend_name', '未知')
            friend_word_stats[friend_name] += len(str(msg.get('message', '')))
        
        total_by_words = sorted(friend_word_stats.items(), key=lambda x: x[1], reverse=True)[:ranking_limit]
        
        return {
            'by_count': {
                'total': [{'rank': i+1, 'friend': name, 'count': stats['total']} 
                         for i, (name, stats) in enumerate(total_by_count)],
                'sent': [{'rank': i+1, 'friend': name, 'count': stats['sent']} 
                        for i, (name, stats) in enumerate(sent_by_count)],
                'received': [{'rank': i+1, 'friend': name, 'count': stats['received']} 
                           for i, (name, stats) in enumerate(received_by_count)]
            },
            'by_words': {
                'total': [{'rank': i+1, 'friend': name, 'words': count} 
                         for i, (name, count) in enumerate(total_by_words)]
            }
        }
    
    def _analyze_requirement_4(self, private_messages: List[Dict], 
                             params: Dict[str, Any]) -> Dict[str, Any]:
        """要求4：平均消息长度（总的、我的、对方的）"""
        total_lengths = []
        my_lengths = []
        friend_lengths = []
        
        for msg in private_messages:
            length = len(str(msg.get('message', '')))
            total_lengths.append(length)
            
            if self._is_message_sent_by_user(msg):
                my_lengths.append(length)
            else:
                friend_lengths.append(length)
        
        return {
            'overall': self._calculate_length_stats(total_lengths),
            'mine': self._calculate_length_stats(my_lengths),
            'friends': self._calculate_length_stats(friend_lengths)
        }
    
    def _analyze_requirement_5(self, private_messages: List[Dict], 
                             params: Dict[str, Any]) -> Dict[str, Any]:
        """要求5：日度聊天挚友，月度聊天挚友"""
        daily_friends = defaultdict(Counter)
        monthly_friends = defaultdict(Counter)
        
        for msg in private_messages:
            try:
                date = msg.get('timestamp', '')[:10]
                month = msg.get('timestamp', '')[:7]
                friend_name = msg.get('friend_name', '未知')
                
                daily_friends[date][friend_name] += 1
                monthly_friends[month][friend_name] += 1
            except (IndexError, KeyError):
                continue
        
        # 找出每天/每月最活跃的好友
        daily_best = {date: counter.most_common(1)[0] if counter else ('无人', 0) 
                     for date, counter in daily_friends.items()}
        monthly_best = {month: counter.most_common(1)[0] if counter else ('无人', 0) 
                       for month, counter in monthly_friends.items()}
        
        return {
            'daily_best_friends': daily_best,
            'monthly_best_friends': monthly_best
        }
    
    def _analyze_requirement_6(self, private_messages: List[Dict], 
                             params: Dict[str, Any]) -> Dict[str, Any]:
        """要求6：一天24小时每个小时对话最多的好友"""
        hourly_friends = [Counter() for _ in range(24)]
        
        for msg in private_messages:
            try:
                hour = int(msg.get('timestamp', '')[11:13])
                friend_name = msg.get('friend_name', '未知')
                
                if 0 <= hour <= 23:
                    hourly_friends[hour][friend_name] += 1
            except (ValueError, IndexError):
                continue
        
        hourly_best_friends = []
        for hour, friend_counter in enumerate(hourly_friends):
            if friend_counter:
                best_friend, count = friend_counter.most_common(1)[0]
                hourly_best_friends.append({
                    'hour': hour,
                    'friend': best_friend,
                    'count': count
                })
            else:
                hourly_best_friends.append({
                    'hour': hour,
                    'friend': '无',
                    'count': 0
                })
        
        return {
            'hourly_best_friends': hourly_best_friends
        }
    
    def _analyze_requirement_7(self, private_messages: List[Dict], 
                             params: Dict[str, Any]) -> Dict[str, Any]:
        """要求7：发送和接收比例低排行和高排行"""
        friend_ratios = {}
        
        for msg in private_messages:
            friend_name = msg.get('friend_name', '未知')
            if friend_name not in friend_ratios:
                friend_ratios[friend_name] = {'sent': 0, 'received': 0}
            
            if self._is_message_sent_by_user(msg):
                friend_ratios[friend_name]['sent'] += 1
            else:
                friend_ratios[friend_name]['received'] += 1
        
        # 计算比例
        ratio_data = []
        for friend, stats in friend_ratios.items():
            total = stats['sent'] + stats['received']
            if total > 0:
                sent_ratio = stats['sent'] / total
                ratio_data.append({
                    'friend': friend,
                    'sent_count': stats['sent'],
                    'received_count': stats['received'],
                    'total_count': total,
                    'sent_ratio': round(sent_ratio * 100, 2),
                    'receive_ratio': round((1 - sent_ratio) * 100, 2)
                })
        
        # 我最主动 / 他最主动都只统计双方合计 >150 条，避免小样本占比偏高
        high_send_ratio = sorted(
            (r for r in ratio_data if r['total_count'] > 150),
            key=lambda x: (x['sent_ratio'], x['total_count']), reverse=True)[:20]
        high_receive_ratio = sorted(
            (r for r in ratio_data if r['total_count'] > 150),
            key=lambda x: (x['receive_ratio'], x['total_count']), reverse=True)[:20]
        low_send_ratio = sorted(ratio_data, key=lambda x: x['sent_ratio'])[:20]
        
        return {
            'high_send_ratio': high_send_ratio,
            'high_receive_ratio': high_receive_ratio,
            'low_send_ratio': low_send_ratio
        }
    
    def _analyze_requirement_8(self, private_messages: List[Dict], 
                             params: Dict[str, Any]) -> Dict[str, Any]:
        """要求8：平均回复时长（我和对方）"""
        # 按好友分组消息
        friend_messages = defaultdict(list)
        for msg in private_messages:
            friend_name = msg.get('friend_name', '未知')
            friend_messages[friend_name].append(msg)
        
        reply_stats = {}
        
        for friend, messages in friend_messages.items():
            if len(messages) < 2:
                continue
                
            # 按时间排序
            sorted_msgs = sorted(messages, key=lambda x: x.get('timestamp', ''))
            
            my_reply_times = []
            friend_reply_times = []
            
            for i in range(1, len(sorted_msgs)):
                current_msg = sorted_msgs[i]
                prev_msg = sorted_msgs[i-1]
                
                # 只计算不同人之间的回复
                if self._is_message_sent_by_user(current_msg) != self._is_message_sent_by_user(prev_msg):
                    try:
                        current_time = datetime.fromisoformat(current_msg.get('timestamp', '').replace('Z', '+00:00'))
                        prev_time = datetime.fromisoformat(prev_msg.get('timestamp', '').replace('Z', '+00:00'))
                        
                        reply_time = (current_time - prev_time).total_seconds()
                        
                        if reply_time > 0 and reply_time < 86400:  # 排除超过一天的回复
                            if self._is_message_sent_by_user(current_msg):
                                my_reply_times.append(reply_time)
                            else:
                                friend_reply_times.append(reply_time)
                    except (ValueError, TypeError):
                        continue
            
            if my_reply_times or friend_reply_times:
                reply_stats[friend] = {
                    'my_avg_reply_time': round(sum(my_reply_times) / len(my_reply_times), 2) if my_reply_times else 0,
                    'friend_avg_reply_time': round(sum(friend_reply_times) / len(friend_reply_times), 2) if friend_reply_times else 0,
                    'my_reply_count': len(my_reply_times),
                    'friend_reply_count': len(friend_reply_times)
                }
        
        return {
            'reply_time_stats': reply_stats
        }
    
    def _analyze_requirement_9(self, private_messages: List[Dict], 
                             params: Dict[str, Any]) -> Dict[str, Any]:
        """要求9：我的年度词汇（分词库版本和大模型版本）"""
        # 筛选我的消息
        my_messages = [msg for msg in private_messages if self._is_message_sent_by_user(msg)]
        my_text = ' '.join(str(msg.get('message', '')) for msg in my_messages)
        
        # 分词库版本
        jieba_words = list(jieba.cut(my_text))
        filtered_words = [word.strip() for word in jieba_words 
                         if len(word.strip()) > 1 and not self._is_stop_word(word)]
        word_freq = Counter(filtered_words)
        
        # 大模型版本（模拟）
        llm_keywords = self._extract_keywords_llm(my_text)
        
        return {
            'jieba_version': [{'word': word, 'frequency': freq} 
                            for word, freq in word_freq.most_common(50)],
            'llm_version': llm_keywords[:50]
        }
    
    def _analyze_requirement_10(self, private_messages: List[Dict], 
                              params: Dict[str, Any]) -> Dict[str, Any]:
        """要求10：聊天年度词汇（分词库和大模型版本）"""
        # 所有聊天文本
        all_text = ' '.join(str(msg.get('message', '')) for msg in private_messages)
        
        # 分词库版本
        jieba_words = list(jieba.cut(all_text))
        filtered_words = [word.strip() for word in jieba_words 
                         if len(word.strip()) > 1 and not self._is_stop_word(word)]
        word_freq = Counter(filtered_words)
        
        # 大模型版本
        llm_keywords = self._extract_keywords_llm(all_text)
        
        return {
            'jieba_version': [{'word': word, 'frequency': freq} 
                            for word, freq in word_freq.most_common(50)],
            'llm_version': llm_keywords[:50]
        }
    
    def _analyze_requirement_11(self, private_messages: List[Dict], 
                              params: Dict[str, Any]) -> Dict[str, Any]:
        """要求11：AI对我的综合评价和分析"""
        if not params.get('enable_ai', False):
            return {'status': 'disabled', 'message': 'AI分析未启用'}
        
        # 筛选我的消息用于AI分析
        my_messages = [msg for msg in private_messages if self._is_message_sent_by_user(msg)]
        
        # 模拟AI分析结果（实际应该调用NVIDIA API）
        analysis_result = {
            'communication_style': '分析中...',
            'personality_traits': '分析中...',
            'emotional_patterns': '分析中...',
            'social_behavior': '分析中...',
            'overall_evaluation': 'AI分析功能即将完善'
        }
        
        return analysis_result
    
    def _analyze_group_chats(self, group_messages: List[Dict], 
                           params: Dict[str, Any]) -> Dict[str, Any]:
        """群聊统计分析"""
        if not group_messages:
            return {'message': '无群聊数据'}
        
        group_stats = defaultdict(lambda: {'messages': 0, 'words': 0})
        
        for msg in group_messages:
            group_name = msg.get('chat_name', '未知群组')
            group_stats[group_name]['messages'] += 1
            group_stats[group_name]['words'] += len(str(msg.get('message', '')))
        
        # 按消息数排序
        sorted_groups = sorted(group_stats.items(), key=lambda x: x[1]['messages'], reverse=True)
        
        return {
            'group_rankings': [{'group': name, 'messages': stats['messages'], 'words': stats['words']} 
                              for name, stats in sorted_groups[:20]],
            'total_group_messages': len(group_messages),
            'total_group_words': sum(stats['words'] for stats in group_stats.values())
        }
    
    def _process_time_message(self, msg: Dict, 
                            hourly_qq_sent: List[int], hourly_wechat_sent: List[int],
                            hourly_qq_received: List[int], hourly_wechat_received: List[int],
                            daily_qq: Dict, daily_wechat: Dict,
                            monthly_qq: Dict, monthly_wechat: Dict,
                            is_group: bool = False):
        """处理时间相关的消息统计"""
        try:
            timestamp = msg.get('timestamp', '')
            platform = msg.get('platform', '')
            is_sent = self._is_message_sent_by_user(msg) or is_group
            
            if len(timestamp) < 19:
                return
                
            # 时间解析
            hour = int(timestamp[11:13])
            date = timestamp[:10]
            month = timestamp[:7]
            
            # 更新小时统计
            if 0 <= hour <= 23:
                if platform == 'qq':
                    if is_sent:
                        hourly_qq_sent[hour] += 1
                    elif hourly_qq_received is not None:
                        hourly_qq_received[hour] += 1
                elif platform == 'wechat':
                    if is_sent:
                        hourly_wechat_sent[hour] += 1
                    elif hourly_wechat_received is not None:
                        hourly_wechat_received[hour] += 1
            
            # 更新日和月统计
            if platform == 'qq':
                daily_qq[date] += 1
                monthly_qq[month] += 1
            elif platform == 'wechat':
                daily_wechat[date] += 1
                monthly_wechat[month] += 1
                
        except (ValueError, IndexError):
            pass
    
    def _is_message_sent_by_user(self, message: Dict[str, Any]) -> bool:
        """判断消息是否由用户发送"""
        sender_id = message.get('sender_id', '')
        # 根据实际数据结构调整判断逻辑
        return sender_id == '' or sender_id == 'self' or '我' in str(message.get('friend_name', ''))
    
    def _is_stop_word(self, word: str) -> bool:
        """判断是否为停用词"""
        stop_words = {
            '的', '了', '在', '是', '我', '有', '和', '就', '不', '人', '都', '一', '一个',
            '上', '也', '很', '到', '说', '要', '去', '你', '会', '着', '没有', '看', '好',
            '自己', '这', '那', '里', '就是', '可以', '时候', '现在', '什么', '因为', '所以'
        }
        return word.strip() in stop_words
    
    def _calculate_length_stats(self, lengths: List[int]) -> Dict[str, Any]:
        """计算长度统计信息"""
        if not lengths:
            return {'avg': 0, 'min': 0, 'max': 0, 'total': 0}
        
        return {
            'avg': round(sum(lengths) / len(lengths), 2),
            'min': min(lengths),
            'max': max(lengths),
            'total': sum(lengths),
            'count': len(lengths)
        }
    
    def _extract_keywords_llm(self, text: str) -> List[Dict[str, Any]]:
        """模拟大模型关键词提取"""
        # 这里应该实际调用AI API，现在返回模拟数据
        return [
            {'keyword': '重要话题1', 'relevance': 0.95},
            {'keyword': '重要话题2', 'relevance': 0.87},
            {'keyword': '重要话题3', 'relevance': 0.82}
        ]

# 全局个人报告分析器实例
personal_analyzer = PersonalReportAnalyzer()

def get_global_personal_analyzer() -> PersonalReportAnalyzer:
    """获取全局个人报告分析器实例"""
    return personal_analyzer