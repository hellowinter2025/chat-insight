import sqlite3
from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta
import json

from core.config import config
from core.cache import QueryCache
from core.database import db_manager
from analyzers.statistics_analyzer import ChatStatisticsAnalyzer
from analyzers.ai_analyzer import NVIDIAAnalyzer, AIConfigManager

# 代表“我”的 sender_id 集合（'self' 以及历史 QQ 自身 UIN），进程内缓存
_SELF_SENDER_CACHE = QueryCache(capacity=1)

# 不作为双人聊天对象展示的系统号 / 公众号名称关键字
_SYSTEM_CONTACT_KEYWORDS = (
    '文件传输助手', '微信团队', '微信支付', '服务通知', '订阅号', '公众号',
    'QQ团队', 'QQ邮箱提醒', '系统消息', '系统通知', '群助手', '折叠的群聊',
)


def _self_sender_ids(conn) -> tuple:
    # 只按时间缓存：本人 QQ 号来自 chat_messages / users，报告写入同一个 SQLite 文件
    # 会推进 data_version，若跟随它失效则每次生成报告都要重扫 300 万次 json_extract（约 3 秒）。
    return _SELF_SENDER_CACHE.get('senders', 300, lambda: _load_self_ids(conn))


def warmup_self_sender_ids(db_path: Optional[str] = None) -> bool:
    """预热本人 QQ 号集合缓存（首次需扫描 QQ 私聊的 json_extract，约 3 秒），放到启动后台线程避免首份报告等待。"""
    try:
        path = db_path or config.get('database.path', 'chat_analyzer.db')
        conn = sqlite3.connect(path, timeout=30)
        try:
            _self_sender_ids(conn)
        finally:
            conn.close()
        return True
    except Exception:
        return False


def _load_self_ids(conn):
    ids = {'self'}
    for (ident,) in conn.execute("SELECT identifier FROM users WHERE platform = 'self'").fetchall():
        if ident:
            ids.add(str(ident))
    # 仅在私聊会话中跨 20+ 联系人的 sender_id 才可能是本人旧记录（群消息里 Q群管家等机器人会横跨几十上百个群，不能据此判本人）
    for (sid,) in conn.execute('''
        SELECT sender_id FROM chat_messages
        WHERE platform = 'qq' AND chat_type = 'private' AND sender_id NOT IN ('', 'self', '系统', '未知发送者', '未知')
        GROUP BY sender_id HAVING COUNT(DISTINCT user_id) >= 20
    ''').fetchall():
        if sid:
            ids.add(str(sid))
    # 显式 isSend / is_sender 方向标记对应的 sender_uin 是最可靠的本人 QQ 号集合
    try:
        for (su,) in conn.execute('''
            SELECT DISTINCT json_extract(raw_data, '$.sender_uin') FROM chat_messages
            WHERE platform = 'qq'
              AND (json_extract(raw_data, '$.isSend') = 1 OR json_extract(raw_data, '$.is_sender') = 1)
              AND json_extract(raw_data, '$.sender_uin') IS NOT NULL
        ''').fetchall():
            su_s = str(su or '').strip()
            if su_s.isdigit():
                ids.add(su_s)
    except sqlite3.Error:
        pass
    return tuple(ids)


def _is_system_contact(identifier: Any, name: Any) -> bool:
    ident = str(identifier or '').lower()
    if 'openim' in ident:
        return True
    text = str(name or '')
    return any(keyword in text for keyword in _SYSTEM_CONTACT_KEYWORDS)


class DuoReportGenerator:
    """双人报告生成器（语义：我 vs 选定联系人的私聊记录）"""
    
    def __init__(self):
        self.db_manager = db_manager
        self.stats_analyzer = ChatStatisticsAnalyzer()
    
    def generate_duo_report(self, user1_id: Optional[int] = None, user2_id: Optional[int] = None,
                          start_date: Optional[str] = None, 
                          end_date: Optional[str] = None,
                          use_ai: bool = False,
                          contact_id: Optional[int] = None,
                          progress_callback=None) -> Dict[str, Any]:
        """
        生成双人聊天报告。

        默认按「我 + 选定联系人」生成：只需传入 contact_id（该联系人的私聊会话）。
        为兼容旧调用，仍支持传 user1_id / user2_id 两位真实用户。
        progress_callback(percent, message): 可选的真实阶段进度回调。
        """
        def _p(pct, msg):
            if progress_callback is not None:
                try:
                    progress_callback(pct, msg)
                except Exception:
                    pass

        _p(2, "正在读取双方信息与聊天记录...")
        self_mode = contact_id is not None
        if not self_mode:
            if user1_id and not user2_id:
                contact_id, self_mode = user1_id, True
            elif user2_id and not user1_id:
                contact_id, self_mode = user2_id, True

        if self_mode:
            user2_info = self._get_user_info(contact_id)
            if not user2_info:
                return {"error": "聊天对象不存在"}
            user1_info = self._get_self_info(user2_info)
            messages = self._get_contact_messages(contact_id, start_date, end_date)
        else:
            user1_info = self._get_user_info(user1_id)
            user2_info = self._get_user_info(user2_id)
            if not user1_info or not user2_info:
                return {"error": "用户信息不存在"}
            messages = self._get_duo_messages(user1_id, user2_id, start_date, end_date)
        
        if not messages:
            return {"error": "两人之间没有聊天记录"}
        _p(24, f"已读取 {len(messages):,} 条私聊消息，正在统计基础数据...")

        # 生成基础统计
        basic_stats = self._generate_basic_stats(messages, user1_info, user2_info)
        _p(42, "正在统计时间分布...")

        # 生成时间分布
        time_distribution = self._generate_time_distribution(messages)
        _p(55, "正在分析互动关系与回复节奏...")

        # 生成互动分析
        interaction_analysis = self._generate_interaction_analysis(messages, user1_info, user2_info)
        _p(72, "正在清洗文本并提取高频词...")

        # 生成关键词分析
        keywords_analysis = self._generate_keywords_analysis(messages)
        _p(92, "双人报告内容已生成...")

        # 生成AI分析（如果启用）
        ai_analysis = None
        if use_ai:
            _p(94, "正在执行 AI 分析...")
            ai_analysis = self._generate_ai_analysis(messages, user1_info, user2_info)
        
        # 组装报告
        _p(97, "正在整理并保存报告...")
        report = {
            "generated_at": datetime.now().isoformat(),
            "participants": {
                "user1": user1_info,
                "user2": user2_info
            },
            "period": {
                "start_date": start_date,
                "end_date": end_date,
                "total_days": self._calculate_active_days(messages)
            },
            "basic_stats": basic_stats,
            "time_distribution": time_distribution,
            "interaction_analysis": interaction_analysis,
            "keywords_analysis": keywords_analysis,
            "ai_analysis": ai_analysis
        }
        
        return report
    
    def _get_user_info(self, user_id: int) -> Optional[Dict[str, Any]]:
        """获取用户信息"""
        conn = self.db_manager.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT id, platform, identifier, real_name, nickname, avatar_url
            FROM users WHERE id = ?
        ''', (user_id,))
        
        result = cursor.fetchone()
        conn.close()
        
        if result:
            return {
                "id": result[0],
                "platform": result[1],
                "identifier": result[2],
                "real_name": result[3],
                "nickname": result[4],
                "name": result[3] or result[4] or str(result[2] or ''),
                "avatar_url": f"/api/users/{result[0]}/avatar"
            }
        return None

    def _get_self_info(self, contact_info: Dict[str, Any]) -> Dict[str, Any]:
        """构造“我”的参与者信息（虚拟用户，用于与选定联系人对比）。"""
        conn = self.db_manager.get_connection()
        try:
            self_ids = list(_self_sender_ids(conn))
        finally:
            conn.close()
        return {
            "id": None,
            "platform": contact_info.get("platform"),
            "identifier": "self",
            "real_name": "我",
            "nickname": "我",
            "name": "我",
            "avatar_url": "",
            "is_self": True,
            "self_ids": self_ids,
        }

    def _get_contact_messages(self, contact_id: int,
                              start_date: Optional[str],
                              end_date: Optional[str]) -> List[Dict[str, Any]]:
        """获取「我」与指定联系人的全部私聊消息（含己方与对方双方消息）。"""
        conn = self.db_manager.get_connection()
        cursor = conn.cursor()

        time_condition = ""
        params: List[Any] = [contact_id]
        if start_date:
            time_condition += " AND timestamp >= ?"
            params.append(start_date)
        if end_date:
            # end_date 为日期字符串，需包含当天全部消息
            try:
                end_exclusive = (datetime.strptime(end_date[:10], '%Y-%m-%d') + timedelta(days=1)).strftime('%Y-%m-%d')
            except ValueError:
                end_exclusive = end_date
            time_condition += " AND timestamp < ?"
            params.append(end_exclusive)

        cursor.execute(f'''
            SELECT id, user_id, chat_type, chat_name, sender_id, message,
                   timestamp, message_type, platform, raw_data
            FROM chat_messages
            WHERE chat_type = 'private' AND user_id = ?
            {time_condition}
            ORDER BY timestamp
        ''', params)

        results = cursor.fetchall()
        conn.close()

        return [
            {
                "id": row[0],
                "user_id": row[1],
                "chat_type": row[2],
                "chat_name": row[3],
                "sender_id": row[4],
                "message": row[5],
                "timestamp": row[6],
                "message_type": row[7],
                "platform": row[8],
                "raw_data": row[9]
            }
            for row in results
        ]

    def _get_duo_messages(self, user1_id: int, user2_id: int, 
                         start_date: Optional[str], end_date: Optional[str]) -> List[Dict[str, Any]]:
        """获取两人之间的消息"""
        conn = self.db_manager.get_connection()
        cursor = conn.cursor()
        
        # 构建时间条件
        time_condition = ""
        params = [user1_id, user2_id, user1_id, user2_id, user1_id, user2_id]
        if start_date:
            time_condition += " AND timestamp >= ?"
            params.append(start_date)
        if end_date:
            time_condition += " AND timestamp <= ?"
            params.append(end_date)
        
        # 同时纳入 u1/u2 各自的完整私聊会话（包含己方回复 self / 对方不同格式标识发来的消息）以及跨格式匹配行
        cursor.execute(f'''
            SELECT id, user_id, chat_type, chat_name, sender_id, message,
                   timestamp, message_type, platform, raw_data
            FROM chat_messages
            WHERE ((chat_type = 'private' AND (user_id = ? OR user_id = ?))
                   OR (user_id = ? AND sender_id IN (SELECT identifier FROM users WHERE id = ?))
                   OR (user_id = ? AND sender_id IN (SELECT identifier FROM users WHERE id = ?)))
            {time_condition}
            ORDER BY timestamp
        ''', params)
        
        results = cursor.fetchall()
        conn.close()
        
        return [
            {
                "id": row[0],
                "user_id": row[1],
                "chat_type": row[2],
                "chat_name": row[3],
                "sender_id": row[4],
                "message": row[5],
                "timestamp": row[6],
                "message_type": row[7],
                "platform": row[8],
                "raw_data": row[9]
            }
            for row in results
        ]
    
    @staticmethod
    def _speaker_side(msg: Dict[str, Any], user1_info: Dict, user2_info: Dict) -> str:
        """按真实发言者 sender_id 归属到 user1 / user2（会话 user_id 仅代表会话归属，不代表发言方）。"""
        sender = str(msg.get('sender_id') or '')
        if sender in ('系统', '未知发送者', 'system'):
            return ''
        self_ids = {str(x) for x in (user1_info.get('self_ids') or ()) if x}
        ident1 = str(user1_info.get('identifier') or '')
        if ident1 and ident1 != 'self':
            self_ids.add(ident1)
        u2_idents = {str(x) for x in (user2_info.get('identifiers') or ()) if x}
        ident2 = str(user2_info.get('identifier') or '')
        if ident2:
            u2_idents.add(ident2)
        if sender and sender in self_ids:
            return 'u1'
        if sender and sender in u2_idents:
            return 'u2'
        # 兜底：按会话归属判断（旧的双真实用户模式）
        if not user1_info.get('is_self') and msg.get('user_id') == user1_info.get('id'):
            return 'u1'
        if msg.get('user_id') == user2_info.get('id'):
            return 'u2'
        return ''

    def _generate_basic_stats(self, messages: List[Dict],
                            user1_info: Dict, user2_info: Dict) -> Dict[str, Any]:
        """生成基础统计"""
        total_messages = len(messages)

        user1_messages = [msg for msg in messages if self._speaker_side(msg, user1_info, user2_info) == 'u1']
        user2_messages = [msg for msg in messages if self._speaker_side(msg, user1_info, user2_info) == 'u2']
        
        user1_chars = sum(len(msg['message'] or '') for msg in user1_messages)
        user2_chars = sum(len(msg['message'] or '') for msg in user2_messages)
        
        # 消息类型统计
        message_types = {}
        for msg in messages:
            msg_type = msg['message_type']
            message_types[msg_type] = message_types.get(msg_type, 0) + 1
        
        # 平台分布
        platforms = {}
        for msg in messages:
            platform = msg['platform']
            platforms[platform] = platforms.get(platform, 0) + 1
        
        return {
            "total_messages": total_messages,
            "user1_stats": {
                "message_count": len(user1_messages),
                "character_count": user1_chars,
                "avg_message_length": round(user1_chars / len(user1_messages), 2) if user1_messages else 0
            },
            "user2_stats": {
                "message_count": len(user2_messages),
                "character_count": user2_chars,
                "avg_message_length": round(user2_chars / len(user2_messages), 2) if user2_messages else 0
            },
            "message_types": message_types,
            "platforms": platforms,
            "interaction_ratio": round(len(user1_messages) / len(user2_messages), 2) if user2_messages else None
        }
    
    def _generate_time_distribution(self, messages: List[Dict]) -> Dict[str, Any]:
        """生成时间分布统计"""
        # 24小时分布
        hourly_dist = [0] * 24
        for msg in messages:
            if msg['timestamp']:
                try:
                    hour = datetime.fromisoformat(msg['timestamp'].replace('Z', '+00:00')).hour
                    hourly_dist[hour] += 1
                except:
                    continue
        
        # 星期分布
        weekday_dist = [0] * 7
        for msg in messages:
            if msg['timestamp']:
                try:
                    weekday = datetime.fromisoformat(msg['timestamp'].replace('Z', '+00:00')).weekday()
                    weekday_dist[weekday] += 1
                except:
                    continue
        
        # 月份分布
        monthly_dist = {}
        for msg in messages:
            if msg['timestamp']:
                try:
                    month = datetime.fromisoformat(msg['timestamp'].replace('Z', '+00:00')).strftime('%Y-%m')
                    monthly_dist[month] = monthly_dist.get(month, 0) + 1
                except:
                    continue
        
        return {
            "hourly_distribution": hourly_dist,
            "weekday_distribution": weekday_dist,
            "monthly_distribution": monthly_dist
        }
    
    def _generate_interaction_analysis(self, messages: List[Dict], 
                                     user1_info: Dict, user2_info: Dict) -> Dict[str, Any]:
        """生成互动分析"""
        # 回复时长分析（简化版）
        reply_times = []
        last_sender = None
        last_time = None
        
        for msg in messages:
            if msg['timestamp']:
                try:
                    current_time = datetime.fromisoformat(msg['timestamp'].replace('Z', '+00:00'))
                    current_sender = self._speaker_side(msg, user1_info, user2_info) or msg['user_id']

                    if last_sender and last_sender != current_sender and last_time:
                        time_diff = (current_time - last_time).total_seconds() / 60  # 转换为分钟
                        if time_diff < 1440:  # 排除超过一天的间隔
                            reply_times.append(time_diff)
                    
                    last_sender = current_sender
                    last_time = current_time
                except:
                    continue
        
        avg_reply_time = sum(reply_times) / len(reply_times) if reply_times else 0
        
        # 活跃时段分析
        user1_hours = [0] * 24
        user2_hours = [0] * 24
        
        for msg in messages:
            if msg['timestamp']:
                try:
                    hour = datetime.fromisoformat(msg['timestamp'].replace('Z', '+00:00')).hour
                    side = self._speaker_side(msg, user1_info, user2_info)
                    if side == 'u1':
                        user1_hours[hour] += 1
                    elif side == 'u2':
                        user2_hours[hour] += 1
                except:
                    continue
        
        # 找出最活跃的时段
        user1_peak_hour = user1_hours.index(max(user1_hours)) if max(user1_hours) > 0 else None
        user2_peak_hour = user2_hours.index(max(user2_hours)) if max(user2_hours) > 0 else None
        
        return {
            "average_reply_time_minutes": round(avg_reply_time, 2),
            "reply_time_samples": len(reply_times),
            "peak_activity_hours": {
                "user1": user1_peak_hour,
                "user2": user2_peak_hour
            },
            "conversation_flow": self._analyze_conversation_flow(messages, user1_info, user2_info)
        }
    
    def _analyze_conversation_flow(self, messages: List[Dict],
                                   user1_info: Optional[Dict] = None,
                                   user2_info: Optional[Dict] = None) -> List[Dict[str, Any]]:
        """分析对话流向"""
        flow_data = []
        current_speaker = None
        turn_count = 0
        
        for msg in messages:
            if user1_info and user2_info:
                speaker = self._speaker_side(msg, user1_info, user2_info) or msg.get('sender_id') or msg['user_id']
            else:
                speaker = msg.get('sender_id') or msg['user_id']
            if speaker != current_speaker:
                if current_speaker is not None:
                    flow_data.append({
                        "speaker_id": current_speaker,
                        "turn_length": turn_count
                    })
                current_speaker = speaker
                turn_count = 1
            else:
                turn_count += 1
        
        # 添加最后一次发言
        if current_speaker is not None:
            flow_data.append({
                "speaker_id": current_speaker,
                "turn_length": turn_count
            })
        
        return flow_data[-50:] if len(flow_data) > 50 else flow_data  # 只返回最近50次轮换
    
    def _generate_keywords_analysis(self, messages: List[Dict]) -> Dict[str, Any]:
        """生成关键词分析（基于当前双人对话自身的文本，不再误用全库关键词）"""
        from analyzers.keyword_utils import extract_keywords_from_texts

        texts = [str(msg['message'] or '') for msg in messages if msg.get('message_type') in ('text', 'reply')]
        all_text = ' '.join(texts)
        keywords_result = extract_keywords_from_texts(texts, limit=40)

        return {
            "shared_keywords": keywords_result,
            "total_text_length": len(all_text),
            "unique_words_count": len(set(all_text.split())) if all_text else 0
        }
    
    def _generate_ai_analysis(self, messages: List[Dict], 
                            user1_info: Dict, user2_info: Dict) -> Optional[Dict[str, Any]]:
        """生成AI分析"""
        try:
            ai_config = AIConfigManager.load_config()
            if not ai_config.get('api_key'):
                return {"error": "未配置AI API密钥"}
            
            ai_analyzer = NVIDIAAnalyzer.configured(ai_config)
            
            # 格式化消息供AI分析
            formatted_messages = []
            for msg in messages[:300]:  # 限制分析的消息数量
                side = self._speaker_side(msg, user1_info, user2_info)
                if side == 'u1':
                    sender_name = user1_info.get('real_name') or user1_info.get('name') or '我'
                elif side == 'u2':
                    sender_name = user2_info.get('real_name') or user2_info.get('name') or '对方'
                else:
                    sender_name = '系统'
                formatted_messages.append({
                    'sender': sender_name,
                    'content': msg['message'] or '',
                    'timestamp': msg['timestamp']
                })
            
            # 分析对话模式
            pattern_analysis = ai_analyzer.analyze_conversation_partner(formatted_messages)
            
            # 分析关系特点
            relationship_analysis = self._analyze_relationship(messages, user1_info, user2_info)
            
            return {
                "pattern_analysis": pattern_analysis,
                "relationship_insights": relationship_analysis
            }
            
        except Exception as e:
            return {"error": f"AI分析失败: {str(e)}"}
    
    def _analyze_relationship(self, messages: List[Dict], 
                            user1_info: Dict, user2_info: Dict) -> Dict[str, Any]:
        """分析两人关系特点"""
        total_messages = len(messages)
        user1_msgs = [m for m in messages if self._speaker_side(m, user1_info, user2_info) == 'u1']
        user2_msgs = [m for m in messages if self._speaker_side(m, user1_info, user2_info) == 'u2']
        user1_messages = len(user1_msgs)
        user2_messages = len(user2_msgs)
        
        # 消息频率平衡度
        balance_ratio = min(user1_messages, user2_messages) / max(user1_messages, user2_messages) if max(user1_messages, user2_messages) > 0 else 0
        
        # 长消息比例
        long_messages_user1 = len([m for m in user1_msgs if len(m['message'] or '') > 50])
        long_messages_user2 = len([m for m in user2_msgs if len(m['message'] or '') > 50])
        
        return {
            "communication_balance": round(balance_ratio, 2),
            "long_message_ratio": {
                "user1": round(long_messages_user1 / user1_messages, 2) if user1_messages > 0 else 0,
                "user2": round(long_messages_user2 / user2_messages, 2) if user2_messages > 0 else 0
            },
            "interaction_intensity": "high" if total_messages > 1000 else "medium" if total_messages > 100 else "low"
        }
    
    def _calculate_active_days(self, messages: List[Dict]) -> int:
        """计算活跃天数"""
        dates = set()
        for msg in messages:
            if msg['timestamp']:
                try:
                    date = datetime.fromisoformat(msg['timestamp'].replace('Z', '+00:00')).date()
                    dates.add(date)
                except:
                    continue
        return len(dates)
    
    def get_duo_candidates(self) -> List[Dict[str, Any]]:
        """获取可选的私聊联系人（双人报告 = 我 vs 该联系人），按私聊消息数降序。"""
        conn = self.db_manager.get_connection()
        try:
            rows = conn.execute('''
                SELECT u.id, u.platform, u.identifier, u.real_name, u.nickname,
                       COUNT(*) AS c, MAX(cm.timestamp) AS last_ts
                FROM chat_messages cm
                JOIN users u ON u.id = cm.user_id
                WHERE cm.chat_type = 'private'
                GROUP BY u.id
                ORDER BY c DESC
            ''').fetchall()
        finally:
            conn.close()

        # 过滤系统号/公众号，并合并同一平台下同名联系人的重复导入行（保留消息数最多的一条）
        groups: Dict[Any, Dict[str, Any]] = {}
        for row in rows:
            uid, platform, identifier, real_name, nickname, count, last_ts = row
            name = (real_name or nickname or identifier or '').strip()
            if not name or _is_system_contact(identifier, name):
                continue
            display_key = ((nickname or '').strip() or (real_name or '').strip()).lower()
            key = (platform, display_key) if display_key else (platform, identifier)
            existing = groups.get(key)
            if existing is None or count > existing['message_count']:
                groups[key] = {
                    'id': uid,
                    'user_id': uid,
                    'platform': platform,
                    'identifier': identifier,
                    'real_name': real_name,
                    'nickname': nickname,
                    'name': real_name or nickname or identifier,
                    'avatar_url': f'/api/users/{uid}/avatar',
                    'message_count': count,
                    'last_message_at': last_ts,
                }

        return sorted(groups.values(), key=lambda item: item['message_count'], reverse=True)

# API端点扩展
def add_duo_report_endpoints(app):
    """为Flask应用添加双人报告相关端点"""
    
    @app.route('/api/duo/candidates')
    def api_get_duo_candidates():
        """获取双人组合候选"""
        try:
            generator = DuoReportGenerator()
            candidates = generator.get_duo_candidates()
            return jsonify({
                'status': 'success',
                'candidates': candidates
            })
        except Exception as e:
            return jsonify({'status': 'error', 'message': str(e)}), 500
    
    @app.route('/api/duo/report', methods=['POST'])
    def api_generate_duo_report():
        """生成双人报告"""
        try:
            data = request.get_json()
            contact_id = data.get('contact_id') or data.get('user2_id') or data.get('user1_id')
            start_date = data.get('start_date')
            end_date = data.get('end_date')
            use_ai = bool(data.get('use_ai') or data.get('enable_ai'))
            
            if not contact_id:
                return jsonify({'status': 'error', 'message': '请选择要对比的联系人'}), 400
            
            generator = DuoReportGenerator()
            report = generator.generate_duo_report(
                contact_id=contact_id, start_date=start_date, end_date=end_date, use_ai=use_ai
            )
            
            if 'error' in report:
                return jsonify({'status': 'error', 'message': report['error']}), 400
            
            return jsonify({
                'status': 'success',
                'report': report
            })
            
        except Exception as e:
            return jsonify({'status': 'error', 'message': str(e)}), 500