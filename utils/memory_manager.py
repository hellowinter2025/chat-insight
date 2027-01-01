#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
内存管理器 - 控制内存使用，防止超出8GB限制
"""

import psutil
import gc
import threading
from typing import Generator, Any, List
import logging

logger = logging.getLogger(__name__)

class MemoryManager:
    """内存管理器"""
    
    def __init__(self, max_memory_gb: float = 8.0):
        """
        初始化内存管理器
        
        Args:
            max_memory_gb: 最大内存限制(GB)
        """
        self.max_memory_bytes = int(max_memory_gb * 1024 * 1024 * 1024)
        self.warning_threshold = 0.8  # 80%内存使用警告
        self.critical_threshold = 0.95  # 95%内存使用临界值
        self.lock = threading.Lock()
        
        logger.info(f"内存管理器初始化，限制: {max_memory_gb}GB")
    
    def get_current_memory_usage(self) -> int:
        """获取当前内存使用量(字节)"""
        try:
            process = psutil.Process()
            return process.memory_info().rss
        except Exception as e:
            logger.error(f"获取内存使用量失败: {e}")
            return 0
    
    def get_memory_usage_percentage(self) -> float:
        """获取内存使用百分比"""
        current = self.get_current_memory_usage()
        return (current / self.max_memory_bytes) * 100
    
    def check_memory_usage(self) -> bool:
        """
        检查内存使用情况
        
        Returns:
            bool: 内存使用是否在安全范围内
        """
        current_memory = self.get_current_memory_usage()
        usage_percentage = self.get_memory_usage_percentage()
        
        if usage_percentage >= self.critical_threshold * 100:
            logger.critical(f"内存使用达到临界值: {usage_percentage:.1f}%")
            # 尝试强制垃圾回收
            self.force_gc()
            # 再次检查
            current_memory = self.get_current_memory_usage()
            if current_memory > self.max_memory_bytes:
                raise MemoryError(f"内存使用超出限制: {current_memory / (1024**3):.2f}GB > {self.max_memory_bytes / (1024**3):.2f}GB")
            return False
        elif usage_percentage >= self.warning_threshold * 100:
            logger.warning(f"内存使用较高: {usage_percentage:.1f}%")
            # 触发垃圾回收
            self.trigger_gc()
            return True
        else:
            return True
    
    def trigger_gc(self):
        """触发垃圾回收"""
        with self.lock:
            collected = gc.collect()
            logger.debug(f"垃圾回收完成，回收对象数: {collected}")
    
    def force_gc(self):
        """强制垃圾回收"""
        with self.lock:
            # 多次垃圾回收确保彻底清理
            for i in range(3):
                collected = gc.collect()
                logger.debug(f"强制垃圾回收第{i+1}次，回收对象数: {collected}")
    
    def process_in_batches(self, data: List[Any], batch_size: int = 1000) -> Generator[List[Any], None, None]:
        """
        分批处理大数据集
        
        Args:
            data: 要处理的数据列表
            batch_size: 批次大小
            
        Yields:
            List[Any]: 每个批次的数据
        """
        total_items = len(data)
        logger.info(f"开始分批处理 {total_items} 条数据，批次大小: {batch_size}")
        
        for i in range(0, total_items, batch_size):
            batch = data[i:i + batch_size]
            batch_num = (i // batch_size) + 1
            total_batches = (total_items + batch_size - 1) // batch_size
            
            logger.debug(f"处理批次 {batch_num}/{total_batches}，包含 {len(batch)} 条数据")
            
            # 检查内存使用
            self.check_memory_usage()
            
            yield batch
            
            # 每处理几个批次后进行一次垃圾回收
            if batch_num % 5 == 0:
                self.trigger_gc()
    
    def safe_execute(self, func, *args, **kwargs):
        """
        安全执行函数，监控内存使用
        
        Args:
            func: 要执行的函数
            *args: 函数参数
            **kwargs: 函数关键字参数
            
        Returns:
            函数执行结果
        """
        # 执行前检查内存
        self.check_memory_usage()
        
        try:
            result = func(*args, **kwargs)
            
            # 执行后检查内存
            self.check_memory_usage()
            
            return result
        except MemoryError:
            raise
        except Exception as e:
            logger.error(f"函数执行出错: {e}")
            raise
    
    def get_memory_info(self) -> dict:
        """获取详细的内存信息"""
        current_memory = self.get_current_memory_usage()
        usage_percentage = self.get_memory_usage_percentage()
        
        return {
            'current_usage_bytes': current_memory,
            'current_usage_gb': current_memory / (1024**3),
            'max_limit_bytes': self.max_memory_bytes,
            'max_limit_gb': self.max_memory_bytes / (1024**3),
            'usage_percentage': usage_percentage,
            'warning_threshold': self.warning_threshold * 100,
            'critical_threshold': self.critical_threshold * 100,
            'status': 'normal' if usage_percentage < self.warning_threshold * 100 
                     else 'warning' if usage_percentage < self.critical_threshold * 100 
                     else 'critical'
        }

# 全局内存管理器实例
memory_manager = MemoryManager(max_memory_gb=8.0)

def get_global_memory_manager() -> MemoryManager:
    """获取全局内存管理器实例"""
    return memory_manager