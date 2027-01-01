#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
线程池管理器 - 管理多线程执行
"""

import threading
from concurrent.futures import ThreadPoolExecutor, Future
from typing import Callable, Any, List, Optional
import logging
import time

from utils.memory_manager import get_global_memory_manager

logger = logging.getLogger(__name__)

class ThreadPoolManager:
    """线程池管理器"""
    
    def __init__(self, max_workers: int = 4, queue_size: int = 100):
        """
        初始化线程池管理器
        
        Args:
            max_workers: 最大工作线程数
            queue_size: 任务队列最大大小
        """
        self.max_workers = max_workers
        self.queue_size = queue_size
        self.executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="ReportWorker")
        self.active_tasks: List[Future] = []
        self.completed_tasks = 0
        self.failed_tasks = 0
        self.lock = threading.Lock()
        
        logger.info(f"线程池管理器初始化，最大线程数: {max_workers}")
    
    def submit_task(self, func: Callable, *args, **kwargs) -> Future:
        """
        提交任务到线程池
        
        Args:
            func: 要执行的函数
            *args: 函数参数
            **kwargs: 函数关键字参数
            
        Returns:
            Future: 任务Future对象
        """
        # 检查队列是否已满
        with self.lock:
            if len(self.active_tasks) >= self.queue_size:
                raise RuntimeError(f"任务队列已满，当前任务数: {len(self.active_tasks)}")
        
        # 内存检查
        memory_manager = get_global_memory_manager()
        memory_manager.check_memory_usage()
        
        # 提交任务
        future = self.executor.submit(self._wrapped_task, func, *args, **kwargs)
        
        # 添加到活动任务列表
        with self.lock:
            self.active_tasks.append(future)
        
        # 添加回调处理任务完成
        future.add_done_callback(self._task_completed_callback)
        
        logger.debug(f"提交任务，当前活动任务数: {len(self.active_tasks)}")
        return future
    
    def _wrapped_task(self, func: Callable, *args, **kwargs) -> Any:
        """
        包装任务执行，添加异常处理和内存监控
        
        Args:
            func: 要执行的函数
            *args: 函数参数
            **kwargs: 函数关键字参数
            
        Returns:
            任务执行结果
        """
        try:
            # 内存检查
            memory_manager = get_global_memory_manager()
            memory_manager.check_memory_usage()
            
            # 执行任务
            result = func(*args, **kwargs)
            
            # 执行后内存检查
            memory_manager.check_memory_usage()
            
            return result
        except Exception as e:
            logger.error(f"任务执行失败: {e}")
            raise
    
    def _task_completed_callback(self, future: Future):
        """任务完成回调"""
        with self.lock:
            if future in self.active_tasks:
                self.active_tasks.remove(future)
            
            if future.exception():
                self.failed_tasks += 1
                logger.error(f"任务失败: {future.exception()}")
            else:
                self.completed_tasks += 1
                logger.debug(f"任务完成，总计完成: {self.completed_tasks}, 失败: {self.failed_tasks}")
    
    def wait_for_completion(self, timeout: Optional[float] = None) -> bool:
        """
        等待所有任务完成
        
        Args:
            timeout: 超时时间（秒），None表示无限等待
            
        Returns:
            bool: 是否在超时前完成所有任务
        """
        start_time = time.time()
        
        while True:
            with self.lock:
                active_count = len(self.active_tasks)
                if active_count == 0:
                    logger.info("所有任务已完成")
                    return True
            
            # 检查超时
            if timeout and (time.time() - start_time) > timeout:
                logger.warning(f"等待超时，仍有 {active_count} 个任务在运行")
                return False
            
            # 短暂休眠避免过度CPU使用
            time.sleep(0.1)
    
    def get_status(self) -> dict:
        """获取线程池状态"""
        with self.lock:
            return {
                'max_workers': self.max_workers,
                'active_tasks': len(self.active_tasks),
                'completed_tasks': self.completed_tasks,
                'failed_tasks': self.failed_tasks,
                'queue_size': self.queue_size,
                'queue_utilization': len(self.active_tasks) / self.queue_size if self.queue_size > 0 else 0
            }
    
    def cancel_all_tasks(self):
        """取消所有活动任务"""
        with self.lock:
            cancelled_count = 0
            for future in list(self.active_tasks):
                if not future.done():
                    future.cancel()
                    cancelled_count += 1
            logger.info(f"取消了 {cancelled_count} 个活动任务")
    
    def shutdown(self, wait: bool = True):
        """
        关闭线程池
        
        Args:
            wait: 是否等待所有任务完成
        """
        logger.info("关闭线程池...")
        self.executor.shutdown(wait=wait)
        logger.info("线程池已关闭")

# 全局线程池管理器实例
thread_pool_manager = ThreadPoolManager(max_workers=4, queue_size=50)

def get_global_thread_pool() -> ThreadPoolManager:
    """获取全局线程池管理器实例"""
    return thread_pool_manager