import json
import os
from pathlib import Path
from typing import Generator, Dict, Any
import gzip

class StreamProcessor:
    """大文件流式处理器"""
    
    @staticmethod
    def stream_json_lines(file_path: str, chunk_size: int = 8192) -> Generator[Dict[Any, Any], None, None]:
        """
        流式读取JSON行格式文件
        适用于每行一个JSON对象的文件
        """
        with open(file_path, 'r', encoding='utf-8') as f:
            buffer = ""
            while True:
                chunk = f.read(chunk_size)
                if not chunk:
                    # 处理最后剩余的缓冲区
                    if buffer.strip():
                        try:
                            yield json.loads(buffer)
                        except json.JSONDecodeError:
                            pass
                    break
                
                buffer += chunk
                lines = buffer.split('\n')
                buffer = lines[-1]  # 保留不完整的最后一行
                
                # 处理完整的行
                for line in lines[:-1]:
                    line = line.strip()
                    if line:
                        try:
                            yield json.loads(line)
                        except json.JSONDecodeError:
                            continue
    
    @staticmethod
    def stream_large_json_array(file_path: str, chunk_size: int = 8192) -> Generator[Dict[Any, Any], None, None]:
        """
        流式读取大型JSON数组
        适用于包含大型数组的JSON文件
        """
        with open(file_path, 'r', encoding='utf-8') as f:
            # 跳过开头的[
            char = f.read(1)
            while char != '[' and char:
                char = f.read(1)
            
            if not char:
                return
            
            buffer = ""
            in_string = False
            escape_next = False
            bracket_count = 0
            
            while True:
                chunk = f.read(chunk_size)
                if not chunk:
                    break
                
                for char in chunk:
                    if escape_next:
                        escape_next = False
                        buffer += char
                        continue
                    
                    if char == '\\':
                        escape_next = True
                        buffer += char
                        continue
                    
                    if char == '"' and not escape_next:
                        in_string = not in_string
                    
                    if not in_string:
                        if char == '{':
                            bracket_count += 1
                            if bracket_count == 1:
                                buffer = char  # 开始新的对象
                                continue
                        elif char == '}':
                            bracket_count -= 1
                            if bracket_count == 0:
                                buffer += char
                                try:
                                    obj = json.loads(buffer)
                                    yield obj
                                except json.JSONDecodeError:
                                    pass
                                buffer = ""
                                continue
                    
                    if bracket_count > 0:
                        buffer += char
    
    @staticmethod
    def parse_partial_json(content: str) -> tuple:
        """
        解析不完整的JSON内容
        返回 (解析的对象, 剩余未解析的内容)
        """
        try:
            # 尝试完整解析
            obj = json.loads(content)
            return obj, ""
        except json.JSONDecodeError as e:
            # 如果解析失败，尝试找到最后一个完整的对象
            error_pos = e.pos
            
            # 向前搜索最后一个完整的JSON对象
            last_brace = content.rfind('}', 0, error_pos)
            if last_brace != -1:
                try:
                    partial_content = content[:last_brace + 1]
                    obj = json.loads(partial_content)
                    remaining = content[last_brace + 1:]
                    return obj, remaining
                except json.JSONDecodeError:
                    pass
            
            return None, content
    
    @staticmethod
    def estimate_file_progress(file_path: str, current_position: int) -> float:
        """
        估算文件处理进度百分比
        """
        try:
            total_size = os.path.getsize(file_path)
            if total_size == 0:
                return 0.0
            return min(100.0, (current_position / total_size) * 100)
        except OSError:
            return 0.0

class FileAnalyzer:
    """文件分析工具"""
    
    @staticmethod
    def analyze_file_structure(file_path: str, sample_size: int = 10000) -> Dict[str, Any]:
        """
        分析文件结构，返回基本信息
        """
        file_path = Path(file_path)
        analysis = {
            'file_name': file_path.name,
            'file_size': file_path.stat().st_size,
            'encoding': 'unknown',
            'structure_type': 'unknown',
            'sample_data': None
        }
        
        try:
            # 检测编码和基本结构
            with open(file_path, 'rb') as f:
                sample = f.read(sample_size)
                
                # 检测是否为gzip压缩
                if sample.startswith(b'\x1f\x8b'):
                    analysis['encoding'] = 'gzip'
                    return analysis
                
                # 检测文本编码
                try:
                    sample.decode('utf-8')
                    analysis['encoding'] = 'utf-8'
                except UnicodeDecodeError:
                    try:
                        sample.decode('gbk')
                        analysis['encoding'] = 'gbk'
                    except UnicodeDecodeError:
                        analysis['encoding'] = 'binary'
                
                # 分析结构类型
                sample_text = sample.decode(analysis['encoding'], errors='ignore')
                
                if sample_text.strip().startswith('{'):
                    analysis['structure_type'] = 'json_object'
                elif sample_text.strip().startswith('['):
                    analysis['structure_type'] = 'json_array'
                elif '\n{' in sample_text or '"{' in sample_text:
                    analysis['structure_type'] = 'json_lines'
                else:
                    analysis['structure_type'] = 'text'
                
                # 尝试解析样本数据
                try:
                    if analysis['structure_type'] == 'json_object':
                        analysis['sample_data'] = json.loads(sample_text[:min(1000, len(sample_text))])
                    elif analysis['structure_type'] == 'json_array':
                        # 找到第一个完整的对象
                        first_obj_end = sample_text.find('},') + 1
                        if first_obj_end > 0:
                            first_obj = sample_text[:first_obj_end]
                            analysis['sample_data'] = json.loads('[' + first_obj + ']')[0]
                except:
                    pass
                    
        except Exception as e:
            analysis['error'] = str(e)
        
        return analysis
    
    @staticmethod
    def get_file_stats(file_path: str) -> Dict[str, Any]:
        """
        获取文件详细统计信息
        """
        file_path = Path(file_path)
        stats = file_path.stat()
        
        return {
            'name': file_path.name,
            'size': stats.st_size,
            'created': stats.st_ctime,
            'modified': stats.st_mtime,
            'is_file': file_path.is_file(),
            'is_directory': file_path.is_dir()
        }

class ProgressTracker:
    """进度跟踪器"""
    
    def __init__(self, total_items: int = 0):
        self.total_items = total_items
        self.processed_items = 0
        self.errors = 0
        
    def update(self, processed: int = 1, has_error: bool = False):
        """更新进度"""
        self.processed_items += processed
        if has_error:
            self.errors += 1
    
    def get_progress(self) -> Dict[str, Any]:
        """获取当前进度信息"""
        progress_percent = 0
        if self.total_items > 0:
            progress_percent = min(100, (self.processed_items / self.total_items) * 100)
        
        return {
            'processed': self.processed_items,
            'total': self.total_items,
            'progress_percent': round(progress_percent, 2),
            'errors': self.errors,
            'remaining': max(0, self.total_items - self.processed_items)
        }
    
    def reset(self, new_total: int = 0):
        """重置进度"""
        self.total_items = new_total
        self.processed_items = 0
        self.errors = 0

# 使用示例和测试
if __name__ == '__main__':
    # 测试文件分析
    test_file = r"path/to/export/conversation.json"
    if os.path.exists(test_file):
        analyzer = FileAnalyzer()
        analysis = analyzer.analyze_file_structure(test_file)
        print("文件分析结果:")
        for key, value in analysis.items():
            print(f"  {key}: {value}")