#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
进度跟踪器 - 跟踪报告生成进度
"""

import threading
import uuid
from datetime import datetime
from typing import Dict, Any, Optional
import json
import logging

logger = logging.getLogger(__name__)

class ProgressTracker:
    """进度跟踪器"""
    
    def __init__(self):
        self.tasks: Dict[str, Dict[str, Any]] = {}
        self.lock = threading.Lock()
        logger.info("进度跟踪器初始化完成")
    
    def create_task(self, task_type: str, params: Dict[str, Any]) -> str:
        """
        创建新任务
        
        Args:
            task_type: 任务类型 ('personal' 或 'duo')
            params: 任务参数
            
        Returns:
            str: 任务ID
        """
        task_id = str(uuid.uuid4())
        now = datetime.now()
        now_iso = now.isoformat()
        
        with self.lock:
            # 顺带清理超过 2 小时的历史任务，避免内存中 tasks 只增不减
            self._prune_locked(now, hours_threshold=2)
            self.tasks[task_id] = {
                'id': task_id,
                'type': task_type,
                'params': params,
                'status': 'started',
                'progress': 0,
                'message': '任务已创建',
                'created_at': now_iso,
                'updated_at': now_iso
            }
        
        logger.info(f"创建任务 {task_id}，类型: {task_type}")
        return task_id

    def _prune_locked(self, now: datetime, hours_threshold: int = 2):
        """在持有锁的前提下清理已结束且超时的任务记录。"""
        from datetime import timedelta
        cutoff = now - timedelta(hours=hours_threshold)
        terminal_statuses = ('completed', 'failed', 'cancelled')
        stale_ids = []
        for tid, info in self.tasks.items():
            if info.get('status') not in terminal_statuses:
                continue
            ts = info.get('completed_at') or info.get('failed_at') or info.get('cancelled_at') or info.get('updated_at') or info.get('created_at')
            try:
                if datetime.fromisoformat(ts) < cutoff:
                    stale_ids.append(tid)
            except Exception:
                continue
        for tid in stale_ids:
            self.tasks.pop(tid, None)
    
    def update(self, task_id: str, progress: int, message: str):
        """
        更新任务进度
        
        Args:
            task_id: 任务ID
            progress: 进度百分比 (0-100)
            message: 进度描述信息
        """
        with self.lock:
            task = self.tasks.get(task_id)
            if task is None:
                logger.warning(f"尝试更新不存在的任务: {task_id}")
                return
            if task.get('status') in ('completed', 'failed', 'cancelled'):
                # 终态任务不再接受进度覆盖，避免出现“已完成又被改回处理中”
                return
            new_progress = min(max(int(progress), 0), 100)
            current = int(task.get('progress') or 0)
            if new_progress < current:
                # 进度只增不减，防止并发回调导致倒退
                new_progress = current
            task.update({
                'progress': new_progress,
                'message': message,
                'updated_at': datetime.now().isoformat(),
                'status': 'processing'
            })
            logger.debug(f"任务 {task_id} 进度更新: {new_progress}% - {message}")
    
    def complete(self, task_id: str, result: Any = None):
        """
        标记任务完成
        
        Args:
            task_id: 任务ID
            result: 任务结果
        """
        with self.lock:
            if task_id in self.tasks:
                self.tasks[task_id].update({
                    'status': 'completed',
                    'progress': 100,
                    'message': '任务完成',
                    'result': result,
                    'completed_at': datetime.now().isoformat(),
                    'updated_at': datetime.now().isoformat()
                })
                logger.info(f"任务 {task_id} 已完成")
            else:
                logger.warning(f"尝试完成不存在的任务: {task_id}")
    
    def fail(self, task_id: str, error_message: str):
        """
        标记任务失败
        
        Args:
            task_id: 任务ID
            error_message: 错误信息
        """
        with self.lock:
            if task_id in self.tasks:
                self.tasks[task_id].update({
                    'status': 'failed',
                    'message': f'任务失败: {error_message}',
                    'error': error_message,
                    'failed_at': datetime.now().isoformat(),
                    'updated_at': datetime.now().isoformat()
                })
                logger.error(f"任务 {task_id} 失败: {error_message}")
            else:
                logger.warning(f"尝试标记不存在的任务为失败: {task_id}")
    
    def get_progress(self, task_id: str) -> Dict[str, Any]:
        """
        获取任务进度信息
        
        Args:
            task_id: 任务ID
            
        Returns:
            Dict[str, Any]: 任务进度信息
        """
        with self.lock:
            if task_id in self.tasks:
                return self.tasks[task_id].copy()
            else:
                return {
                    'status': 'not_found',
                    'message': f'任务 {task_id} 不存在'
                }
    
    def get_all_tasks(self) -> Dict[str, Dict[str, Any]]:
        """
        获取所有任务信息
        
        Returns:
            Dict[str, Dict[str, Any]]: 所有任务信息
        """
        with self.lock:
            return {task_id: task_info.copy() for task_id, task_info in self.tasks.items()}
    
    def cleanup_completed_tasks(self, hours_threshold: int = 24):
        """
        清理已结束的任务（超过指定小时数）
        
        Args:
            hours_threshold: 清理阈值（小时）
        """
        with self.lock:
            before = len(self.tasks)
            self._prune_locked(datetime.now(), hours_threshold=hours_threshold)
            removed = before - len(self.tasks)
        
        if removed:
            logger.info(f"清理了 {removed} 个已完成的任务")
    
    def get_active_tasks(self) -> Dict[str, Dict[str, Any]]:
        """
        获取正在进行的任务
        
        Returns:
            Dict[str, Dict[str, Any]]: 正在进行的任务
        """
        with self.lock:
            active_tasks = {}
            for task_id, task_info in self.tasks.items():
                if task_info['status'] in ['started', 'processing']:
                    active_tasks[task_id] = task_info.copy()
            return active_tasks
    
    def cancel_task(self, task_id: str) -> bool:
        """
        取消任务
        
        Args:
            task_id: 任务ID
            
        Returns:
            bool: 是否成功取消
        """
        with self.lock:
            if task_id in self.tasks:
                if self.tasks[task_id]['status'] in ['started', 'processing']:
                    self.tasks[task_id].update({
                        'status': 'cancelled',
                        'message': '任务已被取消',
                        'cancelled_at': datetime.now().isoformat(),
                        'updated_at': datetime.now().isoformat()
                    })
                    logger.info(f"任务 {task_id} 已被取消")
                    return True
                else:
                    logger.warning(f"无法取消已完成或失败的任务: {task_id}")
                    return False
            else:
                logger.warning(f"尝试取消不存在的任务: {task_id}")
                return False

# 全局进度跟踪器实例
progress_tracker = ProgressTracker()

def get_global_progress_tracker() -> ProgressTracker:
    """获取全局进度跟踪器实例"""
    return progress_tracker