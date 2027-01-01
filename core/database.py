import sqlite3
from core.sqlite_options import configure_cache
import os
import threading
from datetime import datetime
from typing import Optional, Tuple, List, Dict, Any

from core.config import config

class DatabaseManager:
    """数据库管理器（首次真正访问时再建表，避免仅 import 就触发全量 DDL）"""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or config.get('database.path', 'chat_analyzer.db')
        self._initialized = False
        self._init_lock = threading.Lock()

    def ensure_initialized(self):
        if self._initialized:
            return
        with self._init_lock:
            if not self._initialized:
                self.init_database()

    def init_database(self):
        """初始化数据库表结构（幂等，每个进程只真正执行一次）"""
        if self._initialized:
            return
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.execute('PRAGMA busy_timeout=30000')
        cursor = conn.cursor()
        
        # 用户信息表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                platform TEXT NOT NULL,
                identifier TEXT NOT NULL,
                real_name TEXT NOT NULL,
                nickname TEXT,
                avatar_url TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(platform, identifier)
            )
        ''')
        
        # 聊天记录表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                chat_type TEXT NOT NULL,
                chat_name TEXT,
                sender_id TEXT NOT NULL,
                message TEXT,
                timestamp DATETIME,
                message_type TEXT,
                platform TEXT NOT NULL,
                raw_data TEXT,
                imported_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        ''')
        
        # 导入历史表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS import_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                platform TEXT NOT NULL,
                file_path TEXT NOT NULL,
                file_name TEXT,
                import_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                message_count INTEGER,
                status TEXT DEFAULT 'success'
            )
        ''')
        
        # 来源消息唯一标识（Moect server_id / MCP message_id），用于增量导入去重
        self._ensure_source_id_column(cursor)

        # 创建索引优化查询性能（单列索引已被复合索引覆盖，直接删除，不再每次启动重建）
        cursor.execute('DROP INDEX IF EXISTS idx_messages_user_id')
        cursor.execute('DROP INDEX IF EXISTS idx_messages_timestamp')
        cursor.execute('DROP INDEX IF EXISTS idx_messages_platform')
        # The UNIQUE constraint already owns this index on standard schemas.
        if any(row[3] == 'u' and [r[2] for r in conn.execute(
                'SELECT * FROM pragma_index_info(?)', (row[1],))] == ['platform', 'identifier']
               for row in conn.execute('PRAGMA index_list(users)')):
            cursor.execute('DROP INDEX IF EXISTS idx_users_platform_identifier')
        else:
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_users_platform_identifier ON users(platform, identifier)')
        # 同一平台下同一个 server_id 只保留一条，重复导入/多来源同步自动去重
        cursor.execute('''
            CREATE UNIQUE INDEX IF NOT EXISTS idx_messages_platform_source
            ON chat_messages(platform, source_id)
            WHERE source_id IS NOT NULL
        ''')
        # 覆盖索引：让用户排行、会话聚合、导出候选等查询只扫索引不扫 50 万行主表
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_messages_user_ts
            ON chat_messages(user_id, timestamp)
        ''')
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_messages_platform_chat_user
            ON chat_messages(platform, chat_type, user_id)
        ''')
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_messages_chattype_platform_user
            ON chat_messages(chat_type, platform, user_id)
        ''')
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_messages_type_only
            ON chat_messages(message_type)
        ''')
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_messages_ts_platform_type
            ON chat_messages(timestamp, platform, message_type)
        ''')
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_messages_user_type
            ON chat_messages(user_id, chat_type)
        ''')
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_messages_chattype_user_ts
            ON chat_messages(chat_type, user_id, timestamp)
        ''')
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_import_history_time
            ON import_history(import_time DESC)
        ''')
        # 表达式覆盖索引：日期去重、小时分布、星期分布、年度区间聚合全部走 index-only scan
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_messages_user_day
            ON chat_messages(user_id, substr(timestamp, 1, 10), platform)
        ''')
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_messages_hour_expr
            ON chat_messages(CAST(substr(timestamp, 12, 2) AS INTEGER))
        ''')
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_messages_weekday_cov
            ON chat_messages(strftime('%w', timestamp), timestamp)
        ''')
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_messages_ts_user
            ON chat_messages(timestamp, user_id)
        ''')
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_messages_date_expr
            ON chat_messages(substr(timestamp, 1, 10))
        ''')
        # 旧格式（无 source_id）孪生行吸收：按用户快速判断是否存在旧行，避免每次导入全表判断
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_messages_legacy_wechat
            ON chat_messages(user_id)
            WHERE platform = 'wechat' AND (source_id IS NULL OR source_id = '')
        ''')
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_messages_legacy_qq
            ON chat_messages(user_id)
            WHERE platform = 'qq' AND source_id IS NULL
        ''')

        # WAL 模式：读写互不阻塞（MCP 同步 / QCE 拉取写入时页面查询依然流畅）
        cursor.execute('PRAGMA journal_mode=WAL')
        cursor.execute('PRAGMA synchronous=NORMAL')
        cursor.execute('PRAGMA wal_autocheckpoint=20000')
        cursor.execute('PRAGMA cache_size=-262144')
        cursor.execute('PRAGMA temp_store=MEMORY')

        conn.commit()
        conn.close()
        self._initialized = True
        print(f"数据库初始化完成: {self.db_path}")

    @staticmethod
    def _ensure_source_id_column(cursor):
        """为旧库补充 source_id 列。"""
        columns = {row[1] for row in cursor.execute('PRAGMA table_info(chat_messages)')}
        if 'source_id' not in columns:
            cursor.execute('ALTER TABLE chat_messages ADD COLUMN source_id TEXT')

    def get_connection(self) -> sqlite3.Connection:
        """获取数据库连接（统一开启 WAL、busy_timeout、大页缓存与 mmap）"""
        self.ensure_initialized()
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.execute('PRAGMA busy_timeout=30000')
        conn.execute('PRAGMA synchronous=NORMAL')
        conn.execute('PRAGMA temp_store=MEMORY')
        configure_cache(conn)
        conn.execute('PRAGMA mmap_size=1073741824')
        return conn

    def insert_user(self, platform: str, identifier: str, real_name: str,
                   nickname: Optional[str] = None, avatar_url: Optional[str] = None) -> int:
        """插入或更新用户信息（保持已有 user id 不变，避免消息外键失联）"""
        conn = self.get_connection()
        cursor = conn.cursor()

        cursor.execute('''
            INSERT INTO users (platform, identifier, real_name, nickname, avatar_url)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(platform, identifier) DO UPDATE SET
                real_name = excluded.real_name,
                nickname = COALESCE(excluded.nickname, users.nickname),
                avatar_url = COALESCE(excluded.avatar_url, users.avatar_url)
        ''', (platform, identifier, real_name, nickname, avatar_url))

        user_id = cursor.execute(
            'SELECT id FROM users WHERE platform = ? AND identifier = ?',
            (platform, identifier)
        ).fetchone()[0]
        conn.commit()
        conn.close()
        return user_id
    
    def get_user_by_identifier(self, platform: str, identifier: str) -> Optional[Tuple]:
        """根据平台和标识符获取用户"""
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT id, real_name, nickname FROM users 
            WHERE platform = ? AND identifier = ?
        ''', (platform, identifier))
        
        result = cursor.fetchone()
        conn.close()
        return result
    
    def get_all_users(self) -> List[Tuple]:
        """获取所有用户"""
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('SELECT id, platform, identifier, real_name, nickname, avatar_url FROM users')
        results = cursor.fetchall()
        conn.close()
        return results
    
    def update_user_real_name(self, user_id: int, real_name: str):
        """更新用户真实姓名"""
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('UPDATE users SET real_name = ? WHERE id = ?', (real_name, user_id))
        conn.commit()
        conn.close()
    
    def insert_message(self, user_id: int, chat_type: str, chat_name: str, sender_id: str,
                      message: str, timestamp: datetime, message_type: str, 
                      platform: str, raw_data: Optional[str] = None) -> int:
        """插入聊天消息"""
        conn = self.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT INTO chat_messages 
            (user_id, chat_type, chat_name, sender_id, message, timestamp, 
             message_type, platform, raw_data)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (user_id, chat_type, chat_name, sender_id, message, timestamp, 
              message_type, platform, raw_data))
        
        message_id = cursor.lastrowid
        conn.commit()
        conn.close()
        return message_id
    
    def get_message_stats(self, user_id: Optional[int] = None) -> Tuple:
        """获取消息统计信息"""
        conn = self.get_connection()
        cursor = conn.cursor()
        
        where_clause = "WHERE user_id = ?" if user_id else ""
        params = [user_id] if user_id else []
        
        cursor.execute(f'''
            SELECT 
                COUNT(*) as total_messages,
                COUNT(DISTINCT DATE(timestamp)) as active_days,
                SUM(CASE WHEN message_type = 'text' THEN 1 ELSE 0 END) as text_messages
            FROM chat_messages {where_clause}
        ''', params)
        
        result = cursor.fetchone()
        conn.close()
        return result or (0, 0, 0)
    
    def get_messages_by_user(self, user_id: int, limit: Optional[int] = None) -> List[Dict[str, Any]]:
        """根据用户ID获取消息"""
        conn = self.get_connection()
        cursor = conn.cursor()
        
        query = '''
            SELECT id, chat_type, chat_name, sender_id, message, timestamp, message_type, platform
            FROM chat_messages 
            WHERE user_id = ?
            ORDER BY timestamp DESC
        '''
        params = [user_id]
        
        if limit:
            query += " LIMIT ?"
            params.append(limit)
        
        cursor.execute(query, params)
        results = cursor.fetchall()
        conn.close()
        
        return [
            {
                'id': row[0],
                'chat_type': row[1],
                'chat_name': row[2],
                'sender_id': row[3],
                'message': row[4],
                'timestamp': row[5],
                'message_type': row[6],
                'platform': row[7]
            } for row in results
        ]

# 全局数据库管理器实例
db_manager = DatabaseManager()

def init_db():
    """初始化数据库（兼容旧接口）"""
    db_manager.ensure_initialized()