import json
import os
from database import db_manager
from pathlib import Path

class ConfigManager:
    """配置管理器"""
    
    def __init__(self, config_file='config.json'):
        self.config_file = config_file
        self.config = self.load_config()
    
    def load_config(self):
        """加载配置文件"""
        if os.path.exists(self.config_file):
            try:
                with open(self.config_file, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception as e:
                print(f"加载配置文件失败: {e}")
                return {}
        return {}
    
    def save_config(self):
        """保存配置文件"""
        try:
            with open(self.config_file, 'w', encoding='utf-8') as f:
                json.dump(self.config, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"保存配置文件失败: {e}")
    
    def get(self, key, default=None):
        """获取配置值"""
        return self.config.get(key, default)
    
    def set(self, key, value):
        """设置配置值"""
        self.config[key] = value
        self.save_config()
    
    def delete(self, key):
        """删除配置项"""
        if key in self.config:
            del self.config[key]
            self.save_config()
    
    def get_data_paths(self):
        """获取数据路径配置"""
        return {
            'wechat_path': self.get('wechat_data_path', ''),
            'qq_path': self.get('qq_data_path', ''),
            'backup_path': self.get('backup_path', '')
        }
    
    def set_data_paths(self, wechat_path='', qq_path='', backup_path=''):
        """设置数据路径"""
        self.set('wechat_data_path', wechat_path)
        self.set('qq_data_path', qq_path)
        self.set('backup_path', backup_path)
    
    def get_display_settings(self):
        """获取显示设置"""
        return {
            'theme': self.get('theme', 'light'),
            'language': self.get('language', 'zh-CN'),
            'items_per_page': self.get('items_per_page', 50)
        }
    
    def set_display_settings(self, theme='light', language='zh-CN', items_per_page=50):
        """设置显示设置"""
        self.set('theme', theme)
        self.set('language', language)
        self.set('items_per_page', items_per_page)

class UserManager:
    """用户管理器"""
    
    def __init__(self):
        self.db = db_manager
    
    def get_all_users_with_stats(self):
        """获取所有用户及其统计信息"""
        users = self.db.get_all_users()
        user_list = []
        
        for user in users:
            user_id, platform, identifier, real_name, nickname = user
            stats = self.db.get_message_stats(user_id)
            
            user_info = {
                'id': user_id,
                'platform': platform,
                'identifier': identifier,
                'real_name': real_name,
                'nickname': nickname,
                'message_count': stats[0] if stats[0] else 0,
                'active_days': stats[1] if stats[1] else 0,
                'text_messages': stats[2] if stats[2] else 0
            }
            user_list.append(user_info)
        
        return user_list
    
    def update_user_real_name(self, user_id, real_name):
        """更新用户真实姓名"""
        self.db.update_user_real_name(user_id, real_name)
        return True
    
    def batch_update_real_names(self, updates):
        """批量更新真实姓名"""
        success_count = 0
        for user_id, real_name in updates.items():
            try:
                self.update_user_real_name(int(user_id), real_name)
                success_count += 1
            except Exception as e:
                print(f"更新用户 {user_id} 失败: {e}")
        return success_count
    
    def merge_users(self, user_ids, target_real_name):
        """合并多个用户为一个"""
        if not user_ids or len(user_ids) < 2:
            return False, "至少需要选择两个用户进行合并"
        
        try:
            # 使用第一个用户作为目标用户
            target_user_id = user_ids[0]
            
            # 更新目标用户的真实姓名
            self.update_user_real_name(target_user_id, target_real_name)
            
            # 将其他用户的消息转移到目标用户
            conn = self.db.get_connection()
            cursor = conn.cursor()
            
            for user_id in user_ids[1:]:
                cursor.execute('''
                    UPDATE chat_messages 
                    SET user_id = ? 
                    WHERE user_id = ?
                ''', (target_user_id, user_id))
                
                # 删除被合并的用户记录
                cursor.execute('DELETE FROM users WHERE id = ?', (user_id,))
            
            conn.commit()
            conn.close()
            
            return True, f"成功合并 {len(user_ids)} 个用户"
            
        except Exception as e:
            return False, f"合并用户失败: {str(e)}"
    
    def get_unconfigured_users(self):
        """获取未配置真实姓名的用户"""
        users = self.db.get_all_users()
        unconfigured = []
        
        for user in users:
            user_id, platform, identifier, real_name, nickname = user
            # 如果真实姓名为空或者等于标识符，则认为未配置
            if not real_name or real_name == identifier:
                unconfigured.append({
                    'id': user_id,
                    'platform': platform,
                    'identifier': identifier,
                    'real_name': real_name,
                    'nickname': nickname
                })
        
        return unconfigured
    
    def auto_suggest_real_names(self):
        """自动建议真实姓名"""
        suggestions = {}
        users = self.db.get_all_users()
        
        for user in users:
            user_id, platform, identifier, real_name, nickname = user
            
            if not real_name or real_name == identifier:
                suggested_name = self.suggest_real_name(platform, identifier, nickname)
                if suggested_name and suggested_name != identifier:
                    suggestions[user_id] = suggested_name
        
        return suggestions
    
    def suggest_real_name(self, platform, identifier, nickname):
        """为单个用户建议真实姓名"""
        if platform == 'qq':
            # QQ: 从备注名解析
            return self.parse_qq_remark(nickname or identifier)
        elif platform == 'wechat':
            # 微信: 使用备注名或昵称
            return nickname or identifier
        else:
            return identifier
    
    def parse_qq_remark(self, remark):
        """解析QQ备注名获取真实姓名"""
        import re
        if not remark:
            return remark
        
        # 规则：提取第一个数字之前的部分
        match = re.match(r'^([^\d\u4e00-\u9fa5]*[\u4e00-\u9fa5]+[^\d]*)', remark.strip())
        if match:
            return match.group(1).strip()
        return remark

class ImportHistoryManager:
    """导入历史管理器"""
    
    def __init__(self):
        self.db = db_manager
    
    def get_import_history(self, platform=None, limit=50):
        """获取导入历史"""
        conn = self.db.get_connection()
        cursor = conn.cursor()
        
        if platform:
            cursor.execute('''
                SELECT id, platform, file_path, import_time, message_count, status
                FROM import_history 
                WHERE platform = ?
                ORDER BY import_time DESC
                LIMIT ?
            ''', (platform, limit))
        else:
            cursor.execute('''
                SELECT id, platform, file_path, import_time, message_count, status
                FROM import_history 
                ORDER BY import_time DESC
                LIMIT ?
            ''', (limit,))
        
        results = cursor.fetchall()
        conn.close()
        
        history = []
        for row in results:
            history.append({
                'id': row[0],
                'platform': row[1],
                'file_path': row[2],
                'import_time': row[3],
                'message_count': row[4],
                'status': row[5]
            })
        
        return history
    
    def clear_import_history(self, days_old=30):
        """清理旧的导入历史"""
        import datetime
        cutoff_date = datetime.datetime.now() - datetime.timedelta(days=days_old)
        
        conn = self.db.get_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            DELETE FROM import_history 
            WHERE import_time < ?
        ''', (cutoff_date,))
        
        deleted_count = cursor.rowcount
        conn.commit()
        conn.close()
        
        return deleted_count

# 全局实例
config_manager = ConfigManager()
user_manager = UserManager()
import_history_manager = ImportHistoryManager()