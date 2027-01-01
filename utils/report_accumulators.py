#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""可增量合并的报告统计累加器（仅依赖标准库）。

作用：把 `_analyze_basic_stats` 与 `_analyze_time_distribution` 的逐条消息统计
抽成“逐条 add → 多份局部结果 merge → result()”的形式，使统计可以在消息读取子进程里
并行完成（读取时顺手累计），主进程只做合并，避免 4 个分析线程争抢 GIL。

`result()` 的输出与原逐条实现逐字段一致（含排序、并列项的取用规则）。
"""
from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, List, Optional

WEEKDAY_NAMES = ('周一', '周二', '周三', '周四', '周五', '周六', '周日')


class BasicAccumulator:
    """基础统计累加器（总消息/字数、活跃天数、好友与群会话数、分平台与分类型明细等）。"""

    __slots__ = (
        'total_messages', 'total_words', 'dates', 'private_friends', 'group_sessions',
        'private_count', 'group_count', 'sent_count', 'sent_words', 'received_count',
        'received_words', 'private_sent_count', 'private_received_count', 'group_sent_count',
        'group_received_count', 'text_count', 'first_time', 'last_time', 'platform_stats',
        'platform_detail', 'type_stats',
    )

    def __init__(self):
        self.total_messages = 0
        self.total_words = 0
        self.dates = set()
        self.private_friends = set()
        self.group_sessions = set()
        self.private_count = 0
        self.group_count = 0
        self.sent_count = 0
        self.sent_words = 0
        self.received_count = 0
        self.received_words = 0
        self.private_sent_count = 0
        self.private_received_count = 0
        self.group_sent_count = 0
        self.group_received_count = 0
        self.text_count = 0
        self.first_time = None
        self.last_time = None
        self.platform_stats: Dict[str, int] = {}
        self.platform_detail: Dict[str, Dict[str, int]] = {}
        self.type_stats: Dict[Any, int] = {}

    def add(self, wc: int, ts: Any, is_self: bool, chat_type: Any, friend_name: str,
            user_id: Any, message_type: Any, platform: str):
        self.total_messages += 1
        self.total_words += wc
        if ts:
            self.dates.add(ts[:10])
            if self.first_time is None or ts < self.first_time:
                self.first_time = ts
            if self.last_time is None or ts > self.last_time:
                self.last_time = ts
        if chat_type == 'private':
            self.private_friends.add(friend_name)
            self.private_count += 1
            if is_self:
                self.private_sent_count += 1
            else:
                self.private_received_count += 1
        elif chat_type == 'group':
            self.group_sessions.add(user_id)
            self.group_count += 1
            if is_self:
                self.group_sent_count += 1
            else:
                self.group_received_count += 1
        if is_self:
            self.sent_count += 1
            self.sent_words += wc
        else:
            self.received_count += 1
            self.received_words += wc
        if message_type in ('text', 'reply'):
            self.text_count += 1
        ps = self.platform_stats
        ps[platform] = ps.get(platform, 0) + 1
        detail = self.platform_detail.get(platform)
        if detail is None:
            detail = self.platform_detail[platform] = {
                'total': 0, 'sent': 0, 'received': 0, 'words': 0, 'sent_words': 0, 'received_words': 0,
            }
        detail['total'] += 1
        detail['words'] += wc
        if is_self:
            detail['sent'] += 1
            detail['sent_words'] += wc
        else:
            detail['received'] += 1
            detail['received_words'] += wc
        type_stats = self.type_stats
        type_stats[message_type] = type_stats.get(message_type, 0) + 1

    def to_state(self) -> Dict[str, Any]:
        return {
            'total_messages': self.total_messages,
            'total_words': self.total_words,
            'dates': self.dates,
            'private_friends': self.private_friends,
            'group_sessions': self.group_sessions,
            'private_count': self.private_count,
            'group_count': self.group_count,
            'sent_count': self.sent_count,
            'sent_words': self.sent_words,
            'received_count': self.received_count,
            'received_words': self.received_words,
            'private_sent_count': self.private_sent_count,
            'private_received_count': self.private_received_count,
            'group_sent_count': self.group_sent_count,
            'group_received_count': self.group_received_count,
            'text_count': self.text_count,
            'first_time': self.first_time,
            'last_time': self.last_time,
            'platform_stats': self.platform_stats,
            'platform_detail': self.platform_detail,
            'type_stats': self.type_stats,
        }

    def load_state(self, state: Dict[str, Any]):
        self.total_messages = state['total_messages']
        self.total_words = state['total_words']
        self.dates = set(state['dates'])
        self.private_friends = set(state['private_friends'])
        self.group_sessions = set(state['group_sessions'])
        self.private_count = state['private_count']
        self.group_count = state['group_count']
        self.sent_count = state['sent_count']
        self.sent_words = state['sent_words']
        self.received_count = state['received_count']
        self.received_words = state['received_words']
        self.private_sent_count = state['private_sent_count']
        self.private_received_count = state['private_received_count']
        self.group_sent_count = state['group_sent_count']
        self.group_received_count = state['group_received_count']
        self.text_count = state['text_count']
        self.first_time = state['first_time']
        self.last_time = state['last_time']
        self.platform_stats = dict(state['platform_stats'])
        self.platform_detail = {k: dict(v) for k, v in state['platform_detail'].items()}
        self.type_stats = dict(state['type_stats'])
        return self

    def merge_state(self, state: Dict[str, Any]):
        self.total_messages += state['total_messages']
        self.total_words += state['total_words']
        self.dates |= state['dates']
        self.private_friends |= state['private_friends']
        self.group_sessions |= state['group_sessions']
        self.private_count += state['private_count']
        self.group_count += state['group_count']
        self.sent_count += state['sent_count']
        self.sent_words += state['sent_words']
        self.received_count += state['received_count']
        self.received_words += state['received_words']
        self.private_sent_count += state['private_sent_count']
        self.private_received_count += state['private_received_count']
        self.group_sent_count += state['group_sent_count']
        self.group_received_count += state['group_received_count']
        self.text_count += state['text_count']
        ft = state['first_time']
        if ft is not None and (self.first_time is None or ft < self.first_time):
            self.first_time = ft
        lt = state['last_time']
        if lt is not None and (self.last_time is None or lt > self.last_time):
            self.last_time = lt
        ps = self.platform_stats
        for platform, cnt in state['platform_stats'].items():
            ps[platform] = ps.get(platform, 0) + cnt
        pd = self.platform_detail
        for platform, detail in state['platform_detail'].items():
            tgt = pd.get(platform)
            if tgt is None:
                pd[platform] = dict(detail)
            else:
                for k, v in detail.items():
                    tgt[k] = tgt.get(k, 0) + v
        ts_stats = self.type_stats
        for k, v in state['type_stats'].items():
            ts_stats[k] = ts_stats.get(k, 0) + v
        return self

    def result(self) -> Dict[str, Any]:
        total_messages = self.total_messages
        total_words = self.total_words
        active_days = len(self.dates)
        return {
            'total_messages': total_messages,
            'total_words': total_words,
            'active_days': active_days,
            'friends_count': len(self.private_friends),
            'private_friends_count': len(self.private_friends),
            'group_sessions_count': len(self.group_sessions),
            'platform_distribution': dict(self.platform_stats),
            'platform_detail': {k: dict(v) for k, v in self.platform_detail.items()},
            'type_distribution': dict(self.type_stats),
            'sent_messages': self.sent_count,
            'sent_words': self.sent_words,
            'received_messages': self.received_count,
            'received_words': self.received_words,
            'private_sent_messages': self.private_sent_count,
            'private_received_messages': self.private_received_count,
            'group_sent_messages': self.group_sent_count,
            'group_received_messages': self.group_received_count,
            'private_messages': self.private_count,
            'group_messages': self.group_count,
            'text_messages': self.text_count,
            'avg_words_per_message': round(total_words / total_messages, 2) if total_messages else 0,
            'avg_messages_per_active_day': round(total_messages / active_days, 2) if active_days else 0,
            'first_message_at': self.first_time,
            'last_message_at': self.last_time,
        }


class TimeAccumulator:
    """时间分布累加器（24 小时 / 每日 / 每周 / 每月 / 星期，分平台与收发方向）。"""

    __slots__ = (
        'hourly_dist', 'hourly_platform', 'hourly_sent', 'hourly_received',
        'daily_messages', 'daily_words', 'daily_platform', 'weekly_messages',
        'monthly_messages', 'monthly_platform', 'weekday_messages', '_date_info',
    )

    def __init__(self):
        self.hourly_dist: List[int] = [0] * 24
        self.hourly_platform: List[Dict[str, int]] = [{} for _ in range(24)]
        self.hourly_sent: List[int] = [0] * 24
        self.hourly_received: List[int] = [0] * 24
        self.daily_messages: Dict[str, int] = {}
        self.daily_words: Dict[str, int] = {}
        self.daily_platform: Dict[str, Dict[str, int]] = {}
        self.weekly_messages: Dict[str, int] = {}
        self.monthly_messages: Dict[str, int] = {}
        self.monthly_platform: Dict[str, Dict[str, int]] = {}
        self.weekday_messages: List[int] = [0] * 7
        # 日期 -> (weekday, iso 周键)；一年最多 366 个日期，避免每条消息重复解析
        self._date_info: Dict[str, tuple] = {}

    def add(self, ts: Any, is_self: bool, platform: str, wc: int):
        timestamp = ts or ''
        try:
            date = timestamp[:10]
            info = self._date_info.get(date)
            if info is None:
                d = datetime.strptime(date, '%Y-%m-%d')
                iso = d.isocalendar()
                info = (d.weekday(), f'{iso[0]}-W{iso[1]:02d}')
                self._date_info[date] = info
            hour = int(timestamp[11:13])
            if 0 <= hour <= 23:
                self.hourly_dist[hour] += 1
                hp = self.hourly_platform[hour]
                hp[platform] = hp.get(platform, 0) + 1
                if is_self:
                    self.hourly_sent[hour] += 1
                else:
                    self.hourly_received[hour] += 1
            daily_messages = self.daily_messages
            daily_messages[date] = daily_messages.get(date, 0) + 1
            self.daily_words[date] = self.daily_words.get(date, 0) + wc
            dp = self.daily_platform.get(date)
            if dp is None:
                dp = self.daily_platform[date] = {}
            dp[platform] = dp.get(platform, 0) + 1
            month = timestamp[:7]
            monthly_messages = self.monthly_messages
            monthly_messages[month] = monthly_messages.get(month, 0) + 1
            mp = self.monthly_platform.get(month)
            if mp is None:
                mp = self.monthly_platform[month] = {}
            mp[platform] = mp.get(platform, 0) + 1
            weekday_idx, weekly_key = info
            weekly_messages = self.weekly_messages
            weekly_messages[weekly_key] = weekly_messages.get(weekly_key, 0) + 1
            self.weekday_messages[weekday_idx] += 1
        except (ValueError, IndexError, TypeError):
            return

    def to_state(self) -> Dict[str, Any]:
        return {
            'hourly_dist': self.hourly_dist,
            'hourly_platform': self.hourly_platform,
            'hourly_sent': self.hourly_sent,
            'hourly_received': self.hourly_received,
            'daily_messages': self.daily_messages,
            'daily_words': self.daily_words,
            'daily_platform': self.daily_platform,
            'weekly_messages': self.weekly_messages,
            'monthly_messages': self.monthly_messages,
            'monthly_platform': self.monthly_platform,
            'weekday_messages': self.weekday_messages,
        }

    def load_state(self, state: Dict[str, Any]):
        self.hourly_dist = list(state['hourly_dist'])
        self.hourly_platform = [dict(v) for v in state['hourly_platform']]
        self.hourly_sent = list(state['hourly_sent'])
        self.hourly_received = list(state['hourly_received'])
        self.daily_messages = dict(state['daily_messages'])
        self.daily_words = dict(state['daily_words'])
        self.daily_platform = {k: dict(v) for k, v in state['daily_platform'].items()}
        self.weekly_messages = dict(state['weekly_messages'])
        self.monthly_messages = dict(state['monthly_messages'])
        self.monthly_platform = {k: dict(v) for k, v in state['monthly_platform'].items()}
        self.weekday_messages = list(state['weekday_messages'])
        return self

    def merge_state(self, state: Dict[str, Any]):
        hd, shd = self.hourly_dist, state['hourly_dist']
        hp, shp = self.hourly_platform, state['hourly_platform']
        hs, shs = self.hourly_sent, state['hourly_sent']
        hr, shr = self.hourly_received, state['hourly_received']
        for h in range(24):
            hd[h] += shd[h]
            hs[h] += shs[h]
            hr[h] += shr[h]
            src = shp[h]
            if src:
                tgt = hp[h]
                for platform, cnt in src.items():
                    tgt[platform] = tgt.get(platform, 0) + cnt
        dm, sdm = self.daily_messages, state['daily_messages']
        for k, v in sdm.items():
            dm[k] = dm.get(k, 0) + v
        dw, sdw = self.daily_words, state['daily_words']
        for k, v in sdw.items():
            dw[k] = dw.get(k, 0) + v
        dp, sdp = self.daily_platform, state['daily_platform']
        for k, src in sdp.items():
            tgt = dp.get(k)
            if tgt is None:
                dp[k] = dict(src)
            else:
                for platform, cnt in src.items():
                    tgt[platform] = tgt.get(platform, 0) + cnt
        wm, swm = self.weekly_messages, state['weekly_messages']
        for k, v in swm.items():
            wm[k] = wm.get(k, 0) + v
        mm, smm = self.monthly_messages, state['monthly_messages']
        for k, v in smm.items():
            mm[k] = mm.get(k, 0) + v
        mp, smp = self.monthly_platform, state['monthly_platform']
        for k, src in smp.items():
            tgt = mp.get(k)
            if tgt is None:
                mp[k] = dict(src)
            else:
                for platform, cnt in src.items():
                    tgt[platform] = tgt.get(platform, 0) + cnt
        wd, swd = self.weekday_messages, state['weekday_messages']
        for i in range(7):
            wd[i] += swd[i]
        return self

    def result(self) -> Dict[str, Any]:
        hourly_dist = self.hourly_dist
        busiest_hour = max(enumerate(hourly_dist), key=lambda x: x[1]) if hourly_dist else (0, 0)
        quietest_hour = min(enumerate(hourly_dist), key=lambda x: x[1]) if hourly_dist else (0, 0)
        daily_messages = self.daily_messages
        monthly_messages = self.monthly_messages
        # 并列时取最早日期/月份（原实现按插入顺序即时间顺序迭代，max 取首个最大值）
        busiest_day = max(sorted(daily_messages.items()), key=lambda x: x[1]) if daily_messages else (None, 0)
        busiest_month = max(sorted(monthly_messages.items()), key=lambda x: x[1]) if monthly_messages else (None, 0)
        weekday_messages = self.weekday_messages
        return {
            'hourly_distribution': [{'hour': i, 'count': count} for i, count in enumerate(hourly_dist)],
            'hourly_platform_distribution': [
                {'hour': hour, **dict(values)} for hour, values in enumerate(self.hourly_platform)
            ],
            'hourly_direction_distribution': [
                {'hour': hour, 'sent': self.hourly_sent[hour], 'received': self.hourly_received[hour]}
                for hour in range(24)
            ],
            'daily_distribution': [
                {'date': date, 'count': count, 'words': self.daily_words.get(date, 0),
                 **dict(self.daily_platform.get(date, {}))}
                for date, count in sorted(daily_messages.items())
            ],
            'weekly_distribution': [{'week': week, 'count': count} for week, count in sorted(self.weekly_messages.items())],
            'weekday_distribution': [
                {'weekday': name, 'count': weekday_messages[i]} for i, name in enumerate(WEEKDAY_NAMES)
            ],
            'monthly_distribution': [
                {'month': month, 'count': count, **dict(self.monthly_platform.get(month, {}))}
                for month, count in sorted(monthly_messages.items())
            ],
            'summary': {
                'busiest_hour': {'hour': busiest_hour[0], 'count': busiest_hour[1]},
                'quietest_hour': {'hour': quietest_hour[0], 'count': quietest_hour[1]},
                'busiest_day': {'date': busiest_day[0], 'count': busiest_day[1]},
                'busiest_month': {'month': busiest_month[0], 'count': busiest_month[1]},
            },
        }
