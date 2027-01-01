import re
from typing import Dict, Optional

class QQRemarkParser:
    """QQ备注名解析器"""
    
    @staticmethod
    def parse_qq_remark(remark: str) -> Dict[str, Optional[str]]:
        """
        解析QQ备注名，提取真实姓名
        
        规则：
        1. 真实姓名+数字+其他（如：张三123456、李四2023备注）
        2. 提取第一个数字之前的部分作为真实姓名
        3. 自动去除特殊字符和多余空格
        
        Args:
            remark: QQ备注名字符串
            
        Returns:
            包含解析结果的字典
        """
        if not remark or not isinstance(remark, str):
            return {
                'original': remark,
                'real_name': None,
                'confidence': 0,
                'parse_method': 'invalid_input'
            }
        
        original_remark = remark.strip()
        
        # 方法1：提取第一个数字之前的部分
        digit_pattern = r'^([^\d]+?)\d'
        match = re.search(digit_pattern, original_remark)
        
        if match:
            # 提取姓名部分
            name_part = match.group(1).strip()
            # 清理姓名（去除特殊字符）
            cleaned_name = QQRemarkParser._clean_name(name_part)
            
            if QQRemarkParser._is_valid_chinese_name(cleaned_name):
                return {
                    'original': original_remark,
                    'real_name': cleaned_name,
                    'confidence': 0.9,
                    'parse_method': 'digit_separation'
                }
        
        # 方法2：直接提取中文姓名
        chinese_name = QQRemarkParser._extract_chinese_name(original_remark)
        if chinese_name:
            return {
                'original': original_remark,
                'real_name': chinese_name,
                'confidence': 0.7,
                'parse_method': 'chinese_extraction'
            }
        
        # 方法3：如果只有英文或拼音，尝试简单处理
        english_pattern = r'^([A-Za-z\s\u4e00-\u9fa5]{2,10})'
        match = re.search(english_pattern, original_remark)
        if match:
            potential_name = match.group(1).strip()
            if len(potential_name) >= 2:
                return {
                    'original': original_remark,
                    'real_name': potential_name,
                    'confidence': 0.5,
                    'parse_method': 'potential_name'
                }
        
        # 无法解析
        return {
            'original': original_remark,
            'real_name': original_remark,  # 返回原样
            'confidence': 0.1,
            'parse_method': 'fallback_original'
        }
    
    @staticmethod
    def _clean_name(name: str) -> str:
        """清理姓名字符串"""
        # 去除前后空格
        name = name.strip()
        
        # 去除常见的标点符号和特殊字符
        name = re.sub(r'[^\u4e00-\u9fa5A-Za-z\s]', '', name)
        
        # 去除多余的空格
        name = re.sub(r'\s+', ' ', name)
        
        return name.strip()
    
    @staticmethod
    def _is_valid_chinese_name(name: str) -> bool:
        """判断是否为有效的中文姓名"""
        if not name:
            return False
        
        # 长度检查（中文姓名通常2-4个字符）
        if len(name) < 2 or len(name) > 4:
            return False
        
        # 必须全是中文字符
        if not re.match(r'^[\u4e00-\u9fa5]+$', name):
            return False
        
        # 排除一些明显不是姓名的词
        invalid_words = ['群', '组', '官方', '客服', '机器人', '助手', '管理员']
        for word in invalid_words:
            if word in name:
                return False
        
        return True
    
    @staticmethod
    def _extract_chinese_name(text: str) -> Optional[str]:
        """从文本中提取中文姓名"""
        # 查找连续的2-4个中文字符
        chinese_pattern = r'[\u4e00-\u9fa5]{2,4}'
        matches = re.findall(chinese_pattern, text)
        
        # 返回第一个有效的中文姓名
        for match in matches:
            if QQRemarkParser._is_valid_chinese_name(match):
                return match
        
        return None
    
    @staticmethod
    def batch_parse(remarks: list) -> list:
        """
        批量解析QQ备注名
        
        Args:
            remarks: 备注名列表
            
        Returns:
            解析结果列表
        """
        results = []
        for remark in remarks:
            result = QQRemarkParser.parse_qq_remark(remark)
            results.append(result)
        return results
    
    @staticmethod
    def get_parse_statistics(results: list) -> Dict:
        """获取解析统计信息"""
        total = len(results)
        if total == 0:
            return {'total': 0}
        
        successful = sum(1 for r in results if r['confidence'] > 0.5)
        high_confidence = sum(1 for r in results if r['confidence'] > 0.8)
        low_confidence = sum(1 for r in results if r['confidence'] <= 0.5)
        
        methods = {}
        for result in results:
            method = result['parse_method']
            methods[method] = methods.get(method, 0) + 1
        
        return {
            'total': total,
            'successful': successful,
            'success_rate': round(successful/total*100, 2),
            'high_confidence': high_confidence,
            'low_confidence': low_confidence,
            'methods_distribution': methods
        }

# 测试代码
if __name__ == '__main__':
    test_cases = [
        '张三123456',
        '李四2023备注信息',
        '王五_important',
        '赵六-test',
        '孙七',
        '周八888',
        '吴九九九',
        '郑十10th',
        '陈十一',
        '林十二3rd',
        'Invalid123',
        'Test User',
        '群聊助手',
        '官方客服',
        ''  # 空字符串测试
    ]
    
    parser = QQRemarkParser()
    
    print("QQ备注名解析测试:")
    print("=" * 50)
    
    results = []
    for remark in test_cases:
        result = parser.parse_qq_remark(remark)
        results.append(result)
        print(f"原备注: '{result['original']}'")
        print(f"解析结果: '{result['real_name']}'")
        print(f"置信度: {result['confidence']}")
        print(f"方法: {result['parse_method']}")
        print("-" * 30)
    
    # 统计信息
    stats = parser.get_parse_statistics(results)
    print("\n解析统计:")
    print(f"总计: {stats['total']}")
    print(f"成功解析: {stats['successful']} ({stats['success_rate']}%)")
    print(f"高置信度: {stats['high_confidence']}")
    print(f"低置信度: {stats['low_confidence']}")
    print("方法分布:", stats['methods_distribution'])