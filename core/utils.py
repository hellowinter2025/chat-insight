import os
import json
import hashlib
from typing import List, Dict, Any, Optional
from datetime import datetime
try:  # 可选依赖：未安装时退回常见编码探测
    import chardet as _chardet
except ImportError:  # pragma: no cover
    _chardet = None

def detect_encoding(file_path: str, sample_size: int = 10000) -> str:
    """智能编码检测"""
    try:
        # 先尝试读取文件头部进行检测
        with open(file_path, 'rb') as f:
            raw_data = f.read(sample_size)
        
        # 使用chardet检测（未安装时跳过）
        if _chardet is not None:
            result = _chardet.detect(raw_data)
            encoding = result.get('encoding') if isinstance(result, dict) else None
            if encoding:
                # 验证编码是否可用
                try:
                    raw_data.decode(encoding)
                    return encoding
                except (UnicodeDecodeError, UnicodeError):
                    pass
        
        # 尝试常见编码
        common_encodings = ['utf-8', 'gbk', 'gb2312', 'utf-8-sig', 'ascii']
        for enc in common_encodings:
            try:
                raw_data.decode(enc)
                return enc
            except (UnicodeDecodeError, UnicodeError):
                continue
                
        return 'utf-8'  # 默认返回utf-8
    except Exception:
        return 'utf-8'

def safe_json_load(file_path: str, encoding: Optional[str] = None) -> Dict[str, Any]:
    """安全的JSON加载，优先直接尝试 UTF-8（避免对超大文件运行 chardet）"""
    encodings_to_try = [encoding] if encoding else ['utf-8-sig']
    
    for enc in encodings_to_try:
        try:
            with open(file_path, 'r', encoding=enc) as f:
                content = f.read()
                return json.loads(content)
        except (UnicodeDecodeError, json.JSONDecodeError, UnicodeError):
            continue
    
    # 如果所有编码都失败，尝试二进制模式读取
    try:
        with open(file_path, 'rb') as f:
            raw_content = f.read()
            # 尝试UTF-8解码
            try:
                content = raw_content.decode('utf-8')
                return json.loads(content)
            except UnicodeDecodeError:
                # 尝试GBK解码
                content = raw_content.decode('gbk')
                return json.loads(content)
    except Exception as e:
        raise ValueError(f"无法解析JSON文件: {file_path}, 错误: {e}")

def get_file_hash(file_path: str) -> str:
    """获取文件的MD5哈希值"""
    hash_md5 = hashlib.md5()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(4096), b""):
            hash_md5.update(chunk)
    return hash_md5.hexdigest()

def format_bytes(bytes_size: int) -> str:
    """格式化字节大小为人类可读格式"""
    for unit in ['B', 'KB', 'MB', 'GB']:
        if bytes_size < 1024.0:
            return f"{bytes_size:.1f} {unit}"
        bytes_size /= 1024.0
    return f"{bytes_size:.1f} TB"

def timestamp_to_datetime(timestamp) -> datetime:
    """将时间戳转换为datetime对象（兼容秒/毫秒/字符串）"""
    try:
        if isinstance(timestamp, str):
            ts = timestamp.strip()
            if ts.isdigit():
                timestamp = int(ts)
            else:
                return datetime.fromisoformat(ts.replace('Z', '+00:00')).replace(tzinfo=None)
        ts_val = float(timestamp)
        # 处理毫秒和秒的时间戳
        if ts_val > 100000000000:  # 毫秒时间戳
            ts_val /= 1000.0
        return datetime.fromtimestamp(ts_val)
    except (ValueError, OSError, TypeError):
        return datetime.now()

def extract_message_content(content_data) -> str:
    """从消息内容数据中提取文本内容"""
    if isinstance(content_data, list):
        texts = []
        for item in content_data:
            if isinstance(item, dict):
                if item.get('text'):
                    texts.append(str(item['text']))
                elif isinstance(item.get('data'), dict) and item['data'].get('text'):
                    texts.append(str(item['data']['text']))
            elif item:
                texts.append(str(item))
        return ''.join(texts) if texts else json.dumps(content_data, ensure_ascii=False)
    if not isinstance(content_data, dict):
        return '' if content_data is None else str(content_data)
    
    # 优先级：text > elements > html > 其他
    if 'text' in content_data and content_data['text']:
        return str(content_data['text'])
    
    if 'elements' in content_data:
        elements = content_data['elements']
        if isinstance(elements, list):
            texts = []
            for element in elements:
                if isinstance(element, dict) and element.get('type') == 'text':
                    data = element.get('data', {})
                    if isinstance(data, dict) and 'text' in data:
                        texts.append(str(data['text']))
            if texts:
                return ''.join(texts)
    
    if 'html' in content_data and content_data['html']:
        return str(content_data['html'])
    
    # 如果都没有，返回整个字典的字符串表示
    return str(content_data)

def is_group_chat(chat_info: Dict[str, Any], file_name: str = "") -> bool:
    """判断是否为群聊"""
    # 多重判断逻辑
    chat_type = chat_info.get('type', '').lower()
    name = chat_info.get('name', '')
    
    # 1. 通过type字段判断
    if chat_type in ['group', '群聊']:
        return True
    elif chat_type in ['private', '好友', 'friend']:
        return False
    
    # 2. 通过文件名判断
    if 'group' in file_name.lower():
        return True
    elif 'friend' in file_name.lower():
        return False
    
    # 3. 通过名称特征判断
    group_indicators = ['群', 'GROUP', 'group', '-', '、', '，']
    for indicator in group_indicators:
        if indicator in name:
            return True
    
    return False

def normalize_uin(uin_value) -> Optional[str]:
    """标准化UIN值"""
    if uin_value is None:
        return None
    
    uin_str = str(uin_value).strip()
    
    # 过滤无效值
    if uin_str in ['0', '', 'None', 'null']:
        return None
    
    return uin_str

def get_memory_usage() -> Dict[str, Any]:
    """获取当前内存使用情况"""
    try:
        import psutil
        process = psutil.Process(os.getpid())
        memory_info = process.memory_info()
        
        return {
            'rss': memory_info.rss,  # 物理内存
            'vms': memory_info.vms,  # 虚拟内存
            'percent': process.memory_percent(),
            'formatted_rss': format_bytes(memory_info.rss),
            'formatted_vms': format_bytes(memory_info.vms)
        }
    except ImportError:
        return {'error': 'psutil not available'}

def chunk_list(lst: List[Any], chunk_size: int) -> List[List[Any]]:
    """将列表分块"""
    for i in range(0, len(lst), chunk_size):
        yield lst[i:i + chunk_size]

def sanitize_filename(filename: str) -> str:
    """清理文件名中的非法字符"""
    illegal_chars = '<>:"/\\|?*'
    for char in illegal_chars:
        filename = filename.replace(char, '_')
    return filename.strip()

# 全局常量
MESSAGE_TYPES = {
    'type_1': 'text',
    'type_2': 'image', 
    'type_3': 'reply',
    'type_4': 'file',
    'type_5': 'system',
    'type_6': 'record',
    'type_7': 'video',
    'type_8': 'face',
    'text': 'text',
    'image': 'image',
    'face': 'emoji',
    'reply': 'reply',
    'file': 'file',
    'system': 'system',
    'record': 'voice',
    'video': 'video'
}