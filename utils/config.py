#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
配置管理模块
"""

import os
import json
from typing import Any, Dict

class ConfigManager:
    """配置管理器"""
    
    def __init__(self):
        self._config = {
            'database': {
                'path': 'chat_analyzer.db'
            },
            'ai': {
                'enabled': False,
                'model': 'nvidia-llama3.1-nemotron'
            },
            'performance': {
                'max_memory_mb': 8192,
                'thread_pool_size': 4
            }
        }
    
    def get(self, key_path: str, default: Any = None) -> Any:
        """
        获取配置值
        
        Args:
            key_path: 配置键路径，如 'database.path'
            default: 默认值
            
        Returns:
            配置值或默认值
        """
        keys = key_path.split('.')
        current = self._config
        
        try:
            for key in keys:
                current = current[key]
            return current
        except (KeyError, TypeError):
            return default
    
    def set(self, key_path: str, value: Any):
        """
        设置配置值
        
        Args:
            key_path: 配置键路径
            value: 配置值
        """
        keys = key_path.split('.')
        current = self._config
        
        # 导航到目标位置
        for key in keys[:-1]:
            if key not in current:
                current[key] = {}
            current = current[key]
        
        # 设置最终值
        current[keys[-1]] = value

# 全局配置实例
config = ConfigManager()

# 便捷函数
def get_config(key_path: str, default: Any = None) -> Any:
    """获取配置值的便捷函数"""
    return config.get(key_path, default)