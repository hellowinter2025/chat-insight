import os
import json
import tempfile
import threading
from copy import deepcopy
from typing import Dict, Any

class Config:
    """全局配置管理类"""
    
    def __init__(self):
        self.config_file = 'config.json'
        self.database_override = None  # --db applies only to this process
        self._lock = threading.RLock()
        self.default_config = {
            'database': {
                'path': 'chat_analyzer.db',
                'cache_kib': 16384,
                'max_connections': 20
            },
            'memory': {
                'max_heap_size': '8GB',  # 放开内存限制
                'batch_size': 5000,
                'cache_size': 10000
            },
            'parsing': {
                'max_workers': min(32, (os.cpu_count() or 1) * 4),
                'chunk_size': 1000,
                'encoding_retry_count': 3
            },
            'api': {
                'host': '127.0.0.1',
                'port': 5000,
                'debug': False
            },
            'paths': {
                'wechat_data': '',
                'qq_data': '',
                'moect_mcp': '',
                'moect_export': '',
                'qce_dir': '',
                'qce_port': 40653,
                'qce_token': ''
            }
        }
        self.config = self.load_config()
    
    def load_config(self) -> Dict[str, Any]:
        """加载配置文件"""
        if os.path.exists(self.config_file):
            try:
                with open(self.config_file, 'r', encoding='utf-8') as f:
                    user_config = json.load(f)
                    # 合并默认配置和用户配置
                    config = deepcopy(self.default_config)
                    self._merge_configs(config, user_config)
                    return config
            except Exception as e:
                print(f"配置文件加载失败: {e}")
        return deepcopy(self.default_config)
    
    def _merge_configs(self, base: Dict, update: Dict):
        """递归合并配置字典"""
        for key, value in update.items():
            if key in base and isinstance(base[key], dict) and isinstance(value, dict):
                self._merge_configs(base[key], value)
            else:
                base[key] = value
    
    def save_config(self, changes=None):
        """先持久化，成功后再发布新配置。写入失败由调用方处理。"""
        with self._lock:
            updated = deepcopy(self.config)
            self._merge_configs(updated, changes or {})
            directory = os.path.dirname(os.path.abspath(self.config_file))
            temp = tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=directory,
                                               suffix='.tmp', delete=False)
            try:
                with temp:
                    json.dump(updated, temp, indent=2, ensure_ascii=False)
                os.replace(temp.name, self.config_file)
            finally:
                if os.path.exists(temp.name):
                    os.unlink(temp.name)
            self.config = updated
    
    def get(self, key_path: str, default=None):
        """获取配置值，支持点号分隔的路径"""
        if key_path == 'database.path' and self.database_override is not None:
            return self.database_override
        keys = key_path.split('.')
        value = self.config
        try:
            for key in keys:
                value = value[key]
            return value
        except (KeyError, TypeError):
            return default
    
    def set(self, key_path: str, value):
        """设置配置值，支持点号分隔的路径"""
        keys = key_path.split('.')
        for key in reversed(keys):
            value = {key: value}
        self.save_config(value)

# 全局配置实例
config = Config()