import os
import logging
from datetime import datetime
from pathlib import Path

class ImportLogger:
    """导入日志管理器"""
    
    def __init__(self):
        self.logs_dir = Path('logs')
        self.logs_dir.mkdir(exist_ok=True)
        
        # 创建日志格式
        self.formatter = logging.Formatter(
            '%(asctime)s - %(levelname)s - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        
        self.loggers = {}
    
    def get_logger(self, task_id: str) -> logging.Logger:
        """获取特定任务的日志记录器"""
        if task_id not in self.loggers:
            # 创建文件处理器
            log_file = self.logs_dir / f"{task_id}.log"
            file_handler = logging.FileHandler(log_file, encoding='utf-8')
            file_handler.setFormatter(self.formatter)
            
            # 创建logger
            logger = logging.Logger(task_id)
            logger.setLevel(logging.INFO)
            logger.addHandler(file_handler)
            
            # 避免重复添加处理器
            logger.propagate = False
            
            self.loggers[task_id] = logger
        
        return self.loggers[task_id]
    
    def log_import_start(self, task_id: str, platform: str, folder_path: str):
        """记录导入开始"""
        logger = self.get_logger(task_id)
        logger.info(f"开始导入{platform}数据")
        logger.info(f"数据路径: {folder_path}")
        logger.info(f"系统配置: 内存限制{config.get('memory.max_heap_size')}, "
                   f"工作线程{config.get('parsing.max_workers')}")
    
    def log_import_progress(self, task_id: str, message: str, percentage: float = None):
        """记录导入进度"""
        logger = self.get_logger(task_id)
        if percentage is not None:
            logger.info(f"[{percentage:.1f}%] {message}")
        else:
            logger.info(message)
    
    def log_import_completion(self, task_id: str, stats: dict):
        """记录导入完成"""
        logger = self.get_logger(task_id)
        logger.info("导入完成统计:")
        logger.info(f"  处理文件数: {stats.get('imported_files', 0)}")
        logger.info(f"  失败文件数: {stats.get('failed_files', 0)}")
        logger.info(f"  导入消息数: {stats.get('total_messages', 0):,}")
        logger.info(f"  处理用时: {stats.get('duration', 0):.2f}秒")
        logger.info(f"  平均速度: {stats.get('average_speed', 0):.0f}条/秒")
    
    def log_import_error(self, task_id: str, error: str):
        """记录导入错误"""
        logger = self.get_logger(task_id)
        logger.error(f"导入出错: {error}")
    
    def close_task(self, task_id: str):
        logger = self.loggers.pop(task_id, None)
        if logger:
            for handler in list(logger.handlers):
                logger.removeHandler(handler)
                handler.close()

    def log_system_event(self, event: str, details: str = ""):
        """记录系统事件"""
        system_logger = self._get_system_logger()
        if details:
            system_logger.info(f"{event}: {details}")
        else:
            system_logger.info(event)
    
    def _get_system_logger(self) -> logging.Logger:
        """获取系统日志记录器"""
        if 'system' not in self.loggers:
            log_file = self.logs_dir / "system.log"
            file_handler = logging.FileHandler(log_file, encoding='utf-8')
            file_handler.setFormatter(self.formatter)
            
            logger = logging.getLogger('system')
            logger.setLevel(logging.INFO)
            logger.addHandler(file_handler)
            logger.propagate = False
            
            self.loggers['system'] = logger
        
        return self.loggers['system']

# 全局日志管理器实例
import_logger = ImportLogger()

# 从配置模块导入配置
try:
    from core.config import config
except ImportError:
    # 如果无法导入，创建一个简单的配置对象
    class SimpleConfig:
        def get(self, key, default=None):
            defaults = {
                'memory.max_heap_size': '8GB',
                'parsing.max_workers': 32
            }
            return defaults.get(key, default)
    config = SimpleConfig()