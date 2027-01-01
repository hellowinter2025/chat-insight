#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
报告存储管理器 - 管理报告的存储和检索
"""

import json
import sqlite3
import logging
from datetime import datetime
from typing import Dict, Any, List, Optional, Union
import uuid

from reports.models import ReportType, ReportStatus
from core.config import config

logger = logging.getLogger(__name__)

class ReportStorage:
    """报告存储管理器"""
    
    def __init__(self):
        self.db_path = config.get('database.path', 'chat_analyzer.db')
        self._init_storage()
        
    def _init_storage(self):
        """初始化存储结构"""
        try:
            conn = sqlite3.connect(self.db_path, timeout=30)
            cursor = conn.cursor()
            
            # 创建报告表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS reports (
                    id TEXT PRIMARY KEY,
                    report_type TEXT NOT NULL,
                    start_date DATE NOT NULL,
                    end_date DATE NOT NULL,
                    generated_at TIMESTAMP NOT NULL,
                    report_data TEXT NOT NULL,
                    status TEXT DEFAULT 'completed',
                    ai_enabled BOOLEAN DEFAULT FALSE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            # 创建报告导出记录表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS report_exports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    report_id TEXT NOT NULL,
                    export_type TEXT NOT NULL,  -- 'pdf', 'image', 'json'
                    export_path TEXT,
                    exported_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (report_id) REFERENCES reports(id)
                )
            ''')
            
            # 创建索引
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_reports_type_date ON reports(report_type, start_date, end_date)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_reports_status ON reports(status)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_reports_recent ON reports(generated_at DESC, id DESC)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_reports_kind_recent ON reports(report_type, generated_at DESC, id DESC)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_exports_recent ON report_exports(report_id, exported_at DESC)')
            
            conn.commit()
            conn.close()
            
            logger.info("报告存储初始化完成")
            
        except Exception as e:
            logger.error(f"报告存储初始化失败: {e}")
            raise
    
    def save_report(self, report_data: Dict[str, Any], params: Dict[str, Any]) -> str:
        """
        保存报告数据
        
        Args:
            report_data: 报告数据字典
            params: 生成参数
            
        Returns:
            str: 报告ID
        """
        try:
            report_id = str(uuid.uuid4())
            
            conn = sqlite3.connect(self.db_path, timeout=30)
            cursor = conn.cursor()
            
            # 序列化报告数据
            serialized_data = json.dumps(report_data, ensure_ascii=False)
            
            cursor.execute('''
                INSERT INTO reports 
                (id, report_type, start_date, end_date, generated_at, report_data, status, ai_enabled)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                report_id,
                params.get('type', ReportType.PERSONAL),
                params['start_date'],
                params['end_date'],
                datetime.now().isoformat(),
                serialized_data,
                ReportStatus.COMPLETED,
                params.get('enable_ai', False)
            ))
            
            conn.commit()
            conn.close()
            
            logger.info(f"报告已保存，ID: {report_id}")
            return report_id
            
        except Exception as e:
            logger.error(f"保存报告失败: {e}")
            raise
    
    def get_report(self, report_id: str) -> Optional[Dict[str, Any]]:
        """
        获取报告数据
        
        Args:
            report_id: 报告ID
            
        Returns:
            Optional[Dict[str, Any]]: 报告数据，如果不存在则返回None
        """
        try:
            conn = sqlite3.connect(self.db_path, timeout=30)
            cursor = conn.cursor()
            
            cursor.execute('''
                SELECT report_data, report_type, start_date, end_date, generated_at, status
                FROM reports 
                WHERE id = ?
            ''', (report_id,))
            
            row = cursor.fetchone()
            conn.close()
            
            if row:
                report_data = json.loads(row[0])
                report_data.update({
                    'report_id': report_id,
                    'report_type': row[1],
                    'start_date': row[2],
                    'end_date': row[3],
                    'generated_at': row[4],
                    'status': row[5]
                })
                return report_data
            else:
                logger.warning(f"报告不存在: {report_id}")
                return None
                
        except Exception as e:
            logger.error(f"获取报告失败: {e}")
            return None
    
    def get_reports_list(self, report_type: Optional[str] = None, 
                        limit: int = 50, offset: int = 0) -> List[Dict[str, Any]]:
        """
        获取报告列表
        
        Args:
            report_type: 报告类型过滤
            limit: 返回数量限制
            offset: 偏移量
            
        Returns:
            List[Dict[str, Any]]: 报告列表
        """
        try:
            conn = sqlite3.connect(self.db_path, timeout=30)
            cursor = conn.cursor()
            
            # 构建查询
            query = '''
                SELECT id, report_type, start_date, end_date, generated_at, status, ai_enabled,
                       json_extract(report_data, '$.group_info.name') AS group_name,
                       json_extract(report_data, '$.group_info.is_merged') AS is_merged,
                       json_extract(report_data, '$.group_info.merged_count') AS merged_count,
                       COALESCE(json_extract(report_data, '$.participants.user2.real_name'),
                                json_extract(report_data, '$.participants.user2.nickname')) AS contact_name
                FROM reports
            '''
            params = []
            
            if report_type:
                query += ' WHERE report_type = ?'
                params.append(report_type)
            
            query += ' ORDER BY generated_at DESC, id DESC LIMIT ? OFFSET ?'
            params.extend([limit, offset])
            
            cursor.execute(query, params)
            rows = cursor.fetchall()
            conn.close()
            
            reports = []
            for row in rows:
                reports.append({
                    'id': row[0],
                    'report_type': row[1],
                    'start_date': row[2],
                    'end_date': row[3],
                    'generated_at': row[4],
                    'status': row[5],
                    'ai_enabled': bool(row[6]),
                    'group_name': row[7] if len(row) > 7 else None,
                    'is_merged': bool(row[8]) if len(row) > 8 and row[8] is not None else False,
                    'merged_count': row[9], 'contact_name': row[10]
                })
            
            return reports
            
        except Exception as e:
            logger.error(f"获取报告列表失败: {e}")
            return []
    
    def delete_report(self, report_id: str) -> bool:
        """
        删除报告
        
        Args:
            report_id: 报告ID
            
        Returns:
            bool: 是否删除成功
        """
        try:
            conn = sqlite3.connect(self.db_path, timeout=30)
            cursor = conn.cursor()
            
            # 先删除相关的导出记录
            cursor.execute('DELETE FROM report_exports WHERE report_id = ?', (report_id,))
            
            # 删除报告
            cursor.execute('DELETE FROM reports WHERE id = ?', (report_id,))
            
            affected_rows = cursor.rowcount
            conn.commit()
            conn.close()
            
            if affected_rows > 0:
                logger.info(f"报告已删除: {report_id}")
                return True
            else:
                logger.warning(f"报告不存在: {report_id}")
                return False
                
        except Exception as e:
            logger.error(f"删除报告失败: {e}")
            return False
    
    def update_report_status(self, report_id: str, status: str) -> bool:
        """
        更新报告状态
        
        Args:
            report_id: 报告ID
            status: 新状态
            
        Returns:
            bool: 是否更新成功
        """
        try:
            conn = sqlite3.connect(self.db_path, timeout=30)
            cursor = conn.cursor()
            
            cursor.execute('''
                UPDATE reports 
                SET status = ?, generated_at = ?
                WHERE id = ?
            ''', (status, datetime.now().isoformat(), report_id))
            
            affected_rows = cursor.rowcount
            conn.commit()
            conn.close()
            
            return affected_rows > 0
            
        except Exception as e:
            logger.error(f"更新报告状态失败: {e}")
            return False
    
    def record_export(self, report_id: str, export_type: str, export_path: Optional[str] = None) -> bool:
        """
        记录报告导出
        
        Args:
            report_id: 报告ID
            export_type: 导出类型
            export_path: 导出路径
            
        Returns:
            bool: 是否记录成功
        """
        try:
            conn = sqlite3.connect(self.db_path, timeout=30)
            cursor = conn.cursor()
            
            cursor.execute('''
                INSERT INTO report_exports (report_id, export_type, export_path)
                VALUES (?, ?, ?)
            ''', (report_id, export_type, export_path))
            
            conn.commit()
            conn.close()
            
            logger.info(f"导出记录已保存: {report_id} -> {export_type}")
            return True
            
        except Exception as e:
            logger.error(f"记录导出失败: {e}")
            return False
    
    def get_export_history(self, report_id: str) -> List[Dict[str, Any]]:
        """
        获取报告导出历史
        
        Args:
            report_id: 报告ID
            
        Returns:
            List[Dict[str, Any]]: 导出历史记录
        """
        try:
            conn = sqlite3.connect(self.db_path, timeout=30)
            cursor = conn.cursor()
            
            cursor.execute('''
                SELECT export_type, export_path, exported_at
                FROM report_exports
                WHERE report_id = ?
                ORDER BY exported_at DESC
            ''', (report_id,))
            
            rows = cursor.fetchall()
            conn.close()
            
            exports = []
            for row in rows:
                exports.append({
                    'export_type': row[0],
                    'export_path': row[1],
                    'exported_at': row[2]
                })
            
            return exports
            
        except Exception as e:
            logger.error(f"获取导出历史失败: {e}")
            return []
    
    def get_statistics(self) -> Dict[str, Any]:
        """
        获取存储统计信息
        
        Returns:
            Dict[str, Any]: 统计信息
        """
        try:
            conn = sqlite3.connect(self.db_path, timeout=30)
            cursor = conn.cursor()
            
            # 总报告数
            cursor.execute('SELECT COUNT(*) FROM reports')
            total_reports = cursor.fetchone()[0]
            
            # 按类型统计
            cursor.execute('''
                SELECT report_type, COUNT(*) 
                FROM reports 
                GROUP BY report_type
            ''')
            type_stats = dict(cursor.fetchall())
            
            # 按状态统计
            cursor.execute('''
                SELECT status, COUNT(*) 
                FROM reports 
                GROUP BY status
            ''')
            status_stats = dict(cursor.fetchall())
            
            # AI启用统计
            cursor.execute('SELECT COUNT(*) FROM reports WHERE ai_enabled = 1')
            ai_enabled_count = cursor.fetchone()[0]
            
            # 最近生成时间
            cursor.execute('SELECT MAX(generated_at) FROM reports')
            last_generated = cursor.fetchone()[0]
            
            conn.close()
            
            return {
                'total_reports': total_reports,
                'type_distribution': type_stats,
                'status_distribution': status_stats,
                'ai_enabled_count': ai_enabled_count,
                'last_generated': last_generated
            }
            
        except Exception as e:
            logger.error(f"获取存储统计失败: {e}")
            return {}

# 全局报告存储实例
report_storage = ReportStorage()

def get_global_report_storage() -> ReportStorage:
    """获取全局报告存储实例"""
    return report_storage