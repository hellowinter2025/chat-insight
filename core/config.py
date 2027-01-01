import os
import json
from typing import Dict, Any

class Config:
    """全局配置管理类"""
    
    def __init__(self):
        self.config_file = 'config.json'
        self.default_config = {
            'database': {
                'path': 'chat_analyzer.db',
                'max_connections': 20
            },
            'memory': {
                'max_heap_size': '8GB',  # 放开内存限制
                'batch_size': 5000,
                'cache_size': 10000
            },
            'parsing': {
                'max_workers': min(32, os.cpu_count() * 4),
                'chunk_size': 1000,
                'encoding_retry_count': 3
            },
            'api': {
                'host': '0.0.0.0',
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
                    config = self.default_config.copy()
                    self._merge_configs(config, user_config)
                    return config
            except Exception as e:
                print(f"配置文件加载失败: {e}")
        return self.default_config.copy()
    
    def _merge_configs(self, base: Dict, update: Dict):
        """递归合并配置字典"""
        for key, value in update.items():
            if key in base and isinstance(base[key], dict) and isinstance(value, dict):
                self._merge_configs(base[key], value)
            else:
                base[key] = value
    
    def save_config(self):
        """保存配置到文件"""
        try:
            with open(self.config_file, 'w', encoding='utf-8') as f:
                json.dump(self.config, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"配置文件保存失败: {e}")
    
    def get(self, key_path: str, default=None):
        """获取配置值，支持点号分隔的路径"""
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
        config = self.config
        # 导航到最后一层的父级
        for key in keys[:-1]:
            if key not in config:
                config[key] = {}
            config = config[key]
        # 设置最终值
        config[keys[-1]] = value
        self.save_config()

# 全局配置实例
config = Config()