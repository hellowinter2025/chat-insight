import sqlite3
from contextlib import closing
from typing import Any, Dict, List, Optional

from core.config import config


class DatabaseAdmin:
    """受控的 SQLite 数据库查看与修改工具。"""

    TABLE_LABELS = {
        'users': '用户信息表',
        'chat_messages': '聊天记录表',
        'import_history': '导入历史表'
    }

    COLUMN_LABELS = {
        'id': '主键ID',
        'platform': '平台',
        'identifier': '用户标识',
        'real_name': '真实姓名',
        'nickname': '昵称/备注',
        'avatar_url': '头像地址',
        'created_at': '创建时间',
        'user_id': '关联用户ID',
        'chat_type': '聊天类型',
        'chat_name': '会话名称',
        'sender_id': '发送者ID',
        'message': '消息内容',
        'timestamp': '消息时间',
        'message_type': '消息类型',
        'raw_data': '原始数据',
        'source_id': '来源消息标识',
        'imported_at': '导入时间',
        'file_path': '文件路径',
        'file_name': '文件名',
        'import_time': '导入时间',
        'message_count': '消息数量',
        'status': '状态'
    }

    READONLY_COLUMNS = {
        'users': {'id', 'created_at'},
        'chat_messages': {'id', 'imported_at', 'source_id'},
        'import_history': {'id', 'import_time'}
    }

    MAX_LIMIT = 500

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or config.get('database.path', 'chat_analyzer.db')

    def get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute('PRAGMA busy_timeout=30000')
        conn.execute('PRAGMA synchronous=NORMAL')
        conn.execute('PRAGMA temp_store=MEMORY')
        return conn

    def list_tables(self) -> List[Dict[str, Any]]:
        with closing(self.get_connection()) as conn:
            rows = conn.execute("""
                SELECT name FROM sqlite_master
                WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                ORDER BY name
            """).fetchall()
            tables = []
            for row in rows:
                name = row['name']
                if name not in self.TABLE_LABELS:
                    continue
                count = conn.execute(f'SELECT COUNT(*) AS total FROM {self._quote_identifier(name)}').fetchone()['total']
                tables.append({
                    'name': name,
                    'label': self.TABLE_LABELS.get(name, name),
                    'row_count': count,
                    'columns': self.get_columns(name, conn=conn)
                })
            return tables

    def get_columns(self, table: str, conn: Optional[sqlite3.Connection] = None) -> List[Dict[str, Any]]:
        self._validate_table(table)
        owns_conn = conn is None
        conn = conn or self.get_connection()
        try:
            rows = conn.execute(f'PRAGMA table_info({self._quote_identifier(table)})').fetchall()
            readonly = self.READONLY_COLUMNS.get(table, set())
            return [
                {
                    'name': row['name'],
                    'label': self.COLUMN_LABELS.get(row['name'], row['name']),
                    'type': row['type'],
                    'notnull': bool(row['notnull']),
                    'primary_key': bool(row['pk']),
                    'editable': row['name'] not in readonly
                }
                for row in rows
            ]
        finally:
            if owns_conn:
                conn.close()

    def query_rows(self, table: str, page: int = 1, limit: int = 50, search: str = '', order_by: str = 'id', order_dir: str = 'DESC') -> Dict[str, Any]:
        self._validate_table(table)
        columns = self.get_columns(table)
        column_names = [column['name'] for column in columns]
        if order_by not in column_names:
            order_by = 'id' if 'id' in column_names else column_names[0]
        order_dir = 'ASC' if str(order_dir).upper() == 'ASC' else 'DESC'
        limit = max(1, min(int(limit), self.MAX_LIMIT))
        page = max(1, int(page))
        offset = (page - 1) * limit

        where_sql = ''
        params: List[Any] = []
        if search:
            searchable = [name for name in column_names if name not in {'raw_data', 'avatar_url'}]
            where_sql = 'WHERE ' + ' OR '.join([f'CAST({self._quote_identifier(name)} AS TEXT) LIKE ?' for name in searchable])
            params.extend([f'%{search}%'] * len(searchable))

        table_sql = self._quote_identifier(table)
        order_sql = self._quote_identifier(order_by)
        # 列表页只取预览片段，避免把 raw_data / base64 头像整块读出（单页可达数百 MB）
        select_parts = []
        for name in column_names:
            q = self._quote_identifier(name)
            if name in {'raw_data', 'avatar_url'}:
                select_parts.append(f'substr({q}, 1, 200) AS {q}')
            elif name == 'message':
                select_parts.append(f'substr({q}, 1, 500) AS {q}')
            else:
                select_parts.append(q)
        select_sql = ', '.join(select_parts)
        with closing(self.get_connection()) as conn:
            total = conn.execute(f'SELECT COUNT(*) AS total FROM {table_sql} {where_sql}', params).fetchone()['total']
            rows = conn.execute(
                f'SELECT {select_sql} FROM {table_sql} {where_sql} ORDER BY {order_sql} {order_dir} LIMIT ? OFFSET ?',
                [*params, limit, offset]
            ).fetchall()

        return {
            'table': table,
            'table_label': self.TABLE_LABELS.get(table, table),
            'columns': columns,
            'rows': [dict(row) for row in rows],
            'preview_truncated': True,
            'pagination': {
                'page': page,
                'limit': limit,
                'total': total,
                'pages': (total + limit - 1) // limit if limit else 0
            }
        }

    def get_row(self, table: str, row_id: int) -> Dict[str, Any]:
        """获取单行完整数据（供编辑弹窗加载，避免列表页传输大字段）。"""
        self._validate_table(table)
        with closing(self.get_connection()) as conn:
            row = conn.execute(
                f'SELECT * FROM {self._quote_identifier(table)} WHERE id = ?', (int(row_id),)
            ).fetchone()
        if row is None:
            raise ValueError(f'未找到 ID 为 {row_id} 的记录')
        return dict(row)

    def update_row(self, table: str, row_id: int, changes: Dict[str, Any]) -> Dict[str, Any]:
        self._validate_table(table)
        if not changes:
            raise ValueError('没有提供需要修改的字段')

        columns = self.get_columns(table)
        editable = {column['name'] for column in columns if column['editable']}
        clean_changes = {key: value for key, value in changes.items() if key in editable}
        if not clean_changes:
            raise ValueError('没有可修改字段，主键和系统时间字段不可直接修改')

        set_sql = ', '.join([f'{self._quote_identifier(key)} = ?' for key in clean_changes.keys()])
        params = [self._normalize_value(value) for value in clean_changes.values()]
        params.append(int(row_id))

        with closing(self.get_connection()) as conn:
            cursor = conn.execute(f'UPDATE {self._quote_identifier(table)} SET {set_sql} WHERE id = ?', params)
            conn.commit()
            if cursor.rowcount == 0:
                raise ValueError(f'未找到 ID 为 {row_id} 的记录')
        return {'status': 'success', 'message': '记录已更新', 'updated_fields': list(clean_changes.keys())}

    def delete_row(self, table: str, row_id: int) -> Dict[str, Any]:
        self._validate_table(table)
        with closing(self.get_connection()) as conn:
            cursor = conn.execute(f'DELETE FROM {self._quote_identifier(table)} WHERE id = ?', (int(row_id),))
            conn.commit()
            if cursor.rowcount == 0:
                raise ValueError(f'未找到 ID 为 {row_id} 的记录')
        return {'status': 'success', 'message': '记录已删除'}

    def _validate_table(self, table: str) -> None:
        if table not in self.TABLE_LABELS:
            raise ValueError(f'不允许访问的数据表: {table}')

    def _quote_identifier(self, identifier: str) -> str:
        safe = ''.join(ch for ch in identifier if ch.isalnum() or ch == '_')
        if safe != identifier or not safe:
            raise ValueError(f'非法标识符: {identifier}')
        return f'"{safe}"'

    def _normalize_value(self, value: Any) -> Any:
        if value == '':
            return None
        return value
