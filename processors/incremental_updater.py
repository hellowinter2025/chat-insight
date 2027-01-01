import os
import json
from datetime import datetime
from pathlib import Path
from database import db_manager
import hashlib

class IncrementalUpdater:
    """增量更新处理器"""
    
    def __init__(self):
        self.db = db_manager
        self.version_tracking = {}
        self.load_version_tracking()
    
    def load_version_tracking(self):
        """加载版本跟踪信息"""
        conn = self.db.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT key, value FROM config WHERE key LIKE 'file_version_%'
        ''')
        
        for key, value in cursor.fetchall():
            file_path = key.replace('file_version_', '')
            self.version_tracking[file_path] = value
        
        conn.close()
    
    def save_version_tracking(self, file_path, version_hash):
        """保存文件版本信息"""
        config_key = f'file_version_{file_path}'
        
        conn = self.db.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT OR REPLACE INTO config (key, value, updated_at)
            VALUES (?, ?, ?)
        ''', (config_key, version_hash, datetime.now()))
        
        conn.commit()
        conn.close()
        
        self.version_tracking[file_path] = version_hash
    
    def calculate_file_hash(self, file_path):
        """计算文件哈希值用于版本检测"""
        hash_md5 = hashlib.md5()
        try:
            with open(file_path, "rb") as f:
                # 分块读取大文件
                for chunk in iter(lambda: f.read(4096), b""):
                    hash_md5.update(chunk)
            return hash_md5.hexdigest()
        except Exception as e:
            print(f"计算文件哈希失败 {file_path}: {e}")
            return None
    
    def check_file_updated(self, file_path):
        """检查文件是否已更新"""
        current_hash = self.calculate_file_hash(file_path)
        if not current_hash:
            return False
        
        stored_hash = self.version_tracking.get(str(file_path))
        return stored_hash != current_hash
    
    def update_wechat_folder(self, folder_path):
        """增量更新微信文件夹"""
        folder = Path(folder_path)
        if not folder.exists():
            return {'status': 'error', 'message': '文件夹不存在'}
        
        results = {
            'total_files': 0,
            'updated_files': 0,
            'new_files': 0,
            'errors': []
        }
        
        json_files = list(folder.glob("*.json"))
        results['total_files'] = len(json_files)
        
        for json_file in json_files:
            try:
                if self.check_file_updated(str(json_file)):
                    # 文件已更新，重新导入
                    from parsers.wechat_parser import WeChatParser
                    parser = WeChatParser()
                    result = parser.parse_file(str(json_file))
                    
                    if result and result.get('status') == 'success':
                        # 保存新的版本信息
                        file_hash = self.calculate_file_hash(str(json_file))
                        if file_hash:
                            self.save_version_tracking(str(json_file), file_hash)
                        
                        results['updated_files'] += 1
                    else:
                        results['errors'].append(f"{json_file.name}: 解析失败")
                else:
                    # 检查是否为新文件
                    if str(json_file) not in self.version_tracking:
                        # 新文件，导入
                        from parsers.wechat_parser import WeChatParser
                        parser = WeChatParser()
                        result = parser.parse_file(str(json_file))
                        
                        if result and result.get('status') == 'success':
                            file_hash = self.calculate_file_hash(str(json_file))
                            if file_hash:
                                self.save_version_tracking(str(json_file), file_hash)
                            
                            results['new_files'] += 1
                        else:
                            results['errors'].append(f"{json_file.name}: 导入失败")
                            
            except Exception as e:
                results['errors'].append(f"{json_file.name}: {str(e)}")
        
        return {
            'status': 'success',
            'results': results
        }
    
    def update_qq_folder(self, folder_path):
        """增量更新QQ文件夹"""
        folder = Path(folder_path)
        if not folder.exists():
            return {'status': 'error', 'message': '文件夹不存在'}
        
        results = {
            'total_files': 0,
            'updated_files': 0,
            'new_files': 0,
            'errors': []
        }
        
        # 递归查找所有JSON文件
        json_files = list(folder.rglob("*.json"))
        results['total_files'] = len(json_files)
        
        for json_file in json_files:
            try:
                if self.check_file_updated(str(json_file)):
                    # 文件已更新
                    from parsers.qq_parser import QQParser
                    parser = QQParser()
                    result = parser.parse_file(str(json_file))
                    
                    if result and result.get('status') == 'success':
                        file_hash = self.calculate_file_hash(str(json_file))
                        if file_hash:
                            self.save_version_tracking(str(json_file), file_hash)
                        
                        results['updated_files'] += 1
                    else:
                        results['errors'].append(f"{json_file.name}: 解析失败")
                else:
                    # 检查是否为新文件
                    if str(json_file) not in self.version_tracking:
                        from parsers.qq_parser import QQParser
                        parser = QQParser()
                        result = parser.parse_file(str(json_file))
                        
                        if result and result.get('status') == 'success':
                            file_hash = self.calculate_file_hash(str(json_file))
                            if file_hash:
                                self.save_version_tracking(str(json_file), file_hash)
                            
                            results['new_files'] += 1
                        else:
                            results['errors'].append(f"{json_file.name}: 导入失败")
                            
            except Exception as e:
                results['errors'].append(f"{json_file.name}: {str(e)}")
        
        return {
            'status': 'success',
            'results': results
        }
    
    def cleanup_old_versions(self, days_old=30):
        """清理旧版本记录"""
        cutoff_date = datetime.now() - timedelta(days=days_old)
        
        conn = self.db.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            DELETE FROM config 
            WHERE key LIKE 'file_version_%' 
            AND updated_at < ?
        ''', (cutoff_date,))
        
        deleted_count = cursor.rowcount
        conn.commit()
        conn.close()
        
        return deleted_count
    
    def get_update_summary(self):
        """获取更新摘要信息"""
        conn = self.db.get_connection()
        cursor = conn.cursor()
        
        # 获取最近的导入记录
        cursor.execute('''
            SELECT platform, COUNT(*) as file_count, MAX(import_time) as last_import
            FROM import_history 
            WHERE import_time >= date('now', '-7 days')
            GROUP BY platform
        ''')
        
        recent_imports = cursor.fetchall()
        
        # 获取总统计
        cursor.execute('''
            SELECT COUNT(DISTINCT file_path) as total_tracked_files,
                   COUNT(*) as total_import_records
            FROM import_history
        ''')
        
        totals = cursor.fetchone()
        
        conn.close()
        
        return {
            'recent_imports': [
                {
                    'platform': row[0],
                    'file_count': row[1],
                    'last_import': row[2]
                } for row in recent_imports
            ],
            'totals': {
                'tracked_files': totals[0] if totals[0] else 0,
                'import_records': totals[1] if totals[1] else 0
            }
        }
    
    def detect_duplicate_messages(self, time_window_minutes=5):
        """
        检测重复消息
        在指定时间窗口内检测相似消息
        """
        conn = self.db.get_connection()
        cursor = conn.cursor()
        
        # 查找可能的重复消息
        cursor.execute('''
            SELECT cm1.id, cm1.user_id, cm1.message, cm1.timestamp,
                   cm2.id as duplicate_id
            FROM chat_messages cm1
            JOIN chat_messages cm2 ON cm1.user_id = cm2.user_id 
                                  AND cm1.message = cm2.message
                                  AND cm1.id != cm2.id
            WHERE ABS(JULIANDAY(cm1.timestamp) - JULIANDAY(cm2.timestamp)) * 1440 <= ?
            AND LENGTH(cm1.message) > 10
            LIMIT 100
        ''', (time_window_minutes,))
        
        duplicates = cursor.fetchall()
        conn.close()
        
        return [
            {
                'message_id': row[0],
                'user_id': row[1],
                'message': row[2],
                'timestamp': row[3],
                'duplicate_id': row[4]
            } for row in duplicates
        ]
    
    def remove_duplicates(self, duplicate_list):
        """移除重复消息"""
        if not duplicate_list:
            return 0
        
        conn = self.db.get_connection()
        cursor = conn.cursor()
        
        # 删除重复的消息（保留ID较小的）
        removed_count = 0
        for dup in duplicate_list:
            if dup['message_id'] > dup['duplicate_id']:
                cursor.execute('DELETE FROM chat_messages WHERE id = ?', (dup['message_id'],))
                removed_count += 1
        
        conn.commit()
        conn.close()
        
        return removed_count

class DataBackupManager:
    """数据备份管理器"""
    
    def __init__(self, backup_path='backups'):
        self.backup_path = Path(backup_path)
        self.backup_path.mkdir(exist_ok=True)
    
    def backup_database(self, db_path='chat_analyzer.db'):
        """备份数据库"""
        try:
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            backup_file = self.backup_path / f'backup_{timestamp}.db'
            
            # 复制数据库文件
            import shutil
            shutil.copy2(db_path, backup_file)
            
            return {
                'status': 'success',
                'backup_file': str(backup_file),
                'timestamp': timestamp
            }
        except Exception as e:
            return {
                'status': 'error',
                'message': str(e)
            }
    
    def list_backups(self):
        """列出所有备份"""
        backups = []
        for backup_file in self.backup_path.glob('backup_*.db'):
            stat = backup_file.stat()
            backups.append({
                'filename': backup_file.name,
                'path': str(backup_file),
                'size': stat.st_size,
                'created': datetime.fromtimestamp(stat.st_ctime)
            })
        
        # 按创建时间排序
        backups.sort(key=lambda x: x['created'], reverse=True)
        return backups
    
    def restore_backup(self, backup_file):
        """恢复备份"""
        try:
            import shutil
            shutil.copy2(backup_file, 'chat_analyzer.db')
            return {'status': 'success'}
        except Exception as e:
            return {'status': 'error', 'message': str(e)}

# 全局实例
incremental_updater = IncrementalUpdater()
backup_manager = DataBackupManager()