#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
报告数据模型 - 定义报告的数据结构
"""

from dataclasses import dataclass
from datetime import datetime
from typing import List, Dict, Any, Optional
import json

@dataclass
class BasicStats:
    """基础统计信息"""
    total_messages: int
    total_words: int
    active_days: int
    friends_count: int
    platform_distribution: Dict[str, int]
    type_distribution: Dict[str, int]

@dataclass
class TimeDistribution:
    """时间分布数据"""
    hourly_distribution: List[Dict[str, int]]
    daily_distribution: List[Dict[str, Any]]
    monthly_distribution: List[Dict[str, Any]]

@dataclass
class FriendRanking:
    """好友排行榜项"""
    rank: int
    friend_name: str
    message_count: int
    word_count: int
    avg_length: float
    first_message: str
    last_message: str

@dataclass
class SocialRelations:
    """社交关系分析"""
    rankings: List[FriendRanking]
    total_friends: int

@dataclass
class AIAnalysis:
    """AI分析结果"""
    personal_style: str
    communication_patterns: str
    vocabulary_analysis: str
    overall_evaluation: str

@dataclass
class ReportMetadata:
    """报告元数据"""
    report_id: str
    report_type: str  # 'personal' or 'duo'
    start_date: str
    end_date: str
    generated_at: str
    ranking_limit: int
    enable_ai: bool

@dataclass
class PersonalReport:
    """个人报告"""
    metadata: ReportMetadata
    basic_stats: BasicStats
    time_distribution: TimeDistribution
    social_relations: SocialRelations
    ai_analysis: Optional[AIAnalysis] = None

@dataclass
class DuoReport:
    """双人报告"""
    metadata: ReportMetadata
    user1_stats: Dict[str, Any]
    user2_stats: Dict[str, Any]
    interaction_analysis: Dict[str, Any]
    ai_analysis: Optional[AIAnalysis] = None

class ReportDataConverter:
    """报告数据转换器"""
    
    @staticmethod
    def dict_to_basic_stats(data: Dict[str, Any]) -> BasicStats:
        """将字典转换为BasicStats对象"""
        return BasicStats(
            total_messages=data.get('total_messages', 0),
            total_words=data.get('total_words', 0),
            active_days=data.get('active_days', 0),
            friends_count=data.get('friends_count', 0),
            platform_distribution=data.get('platform_distribution', {}),
            type_distribution=data.get('type_distribution', {})
        )
    
    @staticmethod
    def dict_to_time_distribution(data: Dict[str, Any]) -> TimeDistribution:
        """将字典转换为TimeDistribution对象"""
        return TimeDistribution(
            hourly_distribution=data.get('hourly_distribution', []),
            daily_distribution=data.get('daily_distribution', []),
            monthly_distribution=data.get('monthly_distribution', [])
        )
    
    @staticmethod
    def dict_to_friend_ranking(data: Dict[str, Any]) -> FriendRanking:
        """将字典转换为FriendRanking对象"""
        return FriendRanking(
            rank=data.get('rank', 0),
            friend_name=data.get('friend_name', ''),
            message_count=data.get('message_count', 0),
            word_count=data.get('word_count', 0),
            avg_length=data.get('avg_length', 0.0),
            first_message=data.get('first_message', ''),
            last_message=data.get('last_message', '')
        )
    
    @staticmethod
    def dict_to_social_relations(data: Dict[str, Any]) -> SocialRelations:
        """将字典转换为SocialRelations对象"""
        rankings = [ReportDataConverter.dict_to_friend_ranking(item) 
                   for item in data.get('rankings', [])]
        return SocialRelations(
            rankings=rankings,
            total_friends=data.get('total_friends', 0)
        )
    
    @staticmethod
    def dict_to_ai_analysis(data: Dict[str, Any]) -> AIAnalysis:
        """将字典转换为AIAnalysis对象"""
        return AIAnalysis(
            personal_style=data.get('personal_style', ''),
            communication_patterns=data.get('communication_patterns', ''),
            vocabulary_analysis=data.get('vocabulary_analysis', ''),
            overall_evaluation=data.get('overall_evaluation', '')
        )
    
    @staticmethod
    def dict_to_report_metadata(data: Dict[str, Any]) -> ReportMetadata:
        """将字典转换为ReportMetadata对象"""
        period = data.get('period', {})
        parameters = data.get('parameters', {})
        
        return ReportMetadata(
            report_id='',  # 需要在外部设置
            report_type=data.get('report_type', 'personal'),
            start_date=period.get('start_date', ''),
            end_date=period.get('end_date', ''),
            generated_at=data.get('generated_at', ''),
            ranking_limit=parameters.get('ranking_limit', 20),
            enable_ai=parameters.get('enable_ai', False)
        )

# 报告类型枚举
class ReportType:
    PERSONAL = 'personal'
    DUO = 'duo'
    GROUP = 'group'

# 报告状态枚举
class ReportStatus:
    GENERATING = 'generating'
    COMPLETED = 'completed'
    FAILED = 'failed'
    CANCELLED = 'cancelled'