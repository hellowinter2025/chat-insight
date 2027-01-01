import re
import jieba
from collections import Counter
from typing import List, Dict, Tuple

class NameResolver:
    """姓名解析器"""
    
    def __init__(self):
        # 初始化jieba分词
        jieba.initialize()
        
        # 常见姓氏列表
        self.common_surnames = {
            '王', '李', '张', '刘', '陈', '杨', '赵', '黄', '周', '吴',
            '徐', '孙', '胡', '朱', '高', '林', '何', '郭', '马', '罗',
            '梁', '宋', '郑', '谢', '韩', '唐', '冯', '于', '董', '萧',
            '程', '曹', '袁', '邓', '许', '傅', '沈', '曾', '彭', '吕',
            '苏', '卢', '蒋', '蔡', '贾', '丁', '魏', '薛', '叶', '阎',
            '余', '潘', '杜', '戴', '夏', '钟', '汪', '田', '任', '姜'
        }
        
        # 常见的非姓名词汇
        self.non_name_words = {
            '老师', '同学', '朋友', '同事', '老板', '经理', '主任', '教授',
            '医生', '律师', '工程师', '设计师', '学生', '家长', '领导',
            '先生', '女士', '小姐', '同志', '师傅', '教练', '顾问'
        }
    
    def resolve_qq_remarks(self, remarks: List[str]) -> List[Dict]:
        """
        解析QQ备注名列表
        返回解析结果列表
        """
        results = []
        
        for remark in remarks:
            result = self.parse_single_qq_remark(remark)
            results.append(result)
        
        return results
    
    def parse_single_qq_remark(self, remark: str) -> Dict:
        """
        解析单个QQ备注名
        """
        if not remark:
            return {
                'original': remark,
                'resolved_name': '',
                'confidence': 0,
                'method': 'empty'
            }
        
        # 方法1: 基于数字分割的解析
        method1_result = self._parse_by_number_split(remark)
        
        # 方法2: 基于常见姓氏的解析
        method2_result = self._parse_by_surname(remark)
        
        # 方法3: 基于分词的解析
        method3_result = self._parse_by_segmentation(remark)
        
        # 选择最佳结果
        best_result = self._select_best_result([
            method1_result, method2_result, method3_result
        ])
        
        return {
            'original': remark,
            'resolved_name': best_result['name'],
            'confidence': best_result['confidence'],
            'method': best_result['method'],
            'alternatives': [r['name'] for r in [method1_result, method2_result, method3_result]]
        }
    
    def _parse_by_number_split(self, remark: str) -> Dict:
        """
        方法1: 基于数字分割解析
        规则：提取第一个数字之前的部分作为姓名
        """
        # 匹配第一个数字的位置
        match = re.search(r'[0-9]', remark)
        
        if match:
            # 提取数字前的部分
            name_part = remark[:match.start()].strip()
            
            # 清理特殊字符
            name_part = re.sub(r'[^\u4e00-\u9fa5a-zA-Z]', '', name_part)
            
            if len(name_part) >= 2:  # 至少2个字符
                return {
                    'name': name_part,
                    'confidence': 0.8,
                    'method': 'number_split'
                }
        
        # 如果没有找到数字，返回原字符串
        clean_remark = re.sub(r'[^\u4e00-\u9fa5a-zA-Z]', '', remark)
        return {
            'name': clean_remark[:10] if clean_remark else remark,
            'confidence': 0.3,
            'method': 'fallback'
        }
    
    def _parse_by_surname(self, remark: str) -> Dict:
        """
        方法2: 基于常见姓氏解析
        """
        # 清理输入
        clean_text = re.sub(r'[^\u4e00-\u9fa5a-zA-Z0-9]', '', remark)
        
        # 寻找常见姓氏
        for i in range(min(len(clean_text), 5)):
            # 检查1-2个字符的可能姓氏
            for length in [1, 2]:
                if i + length <= len(clean_text):
                    potential_surname = clean_text[i:i+length]
                    if potential_surname in self.common_surnames:
                        # 找到姓氏，提取后面的名字部分
                        full_name = clean_text[i:i+4]  # 最多取4个字符
                        if len(full_name) >= 2:
                            return {
                                'name': full_name,
                                'confidence': 0.7,
                                'method': 'surname_match'
                            }
        
        return {
            'name': clean_text[:10] if clean_text else remark,
            'confidence': 0.2,
            'method': 'surname_fallback'
        }
    
    def _parse_by_segmentation(self, remark: str) -> Dict:
        """
        方法3: 基于jieba分词解析
        """
        # 清理文本
        clean_text = re.sub(r'[^\u4e00-\u9fa5a-zA-Z0-9]', '', remark)
        
        if not clean_text:
            return {
                'name': remark,
                'confidence': 0.1,
                'method': 'segmentation_empty'
            }
        
        # 使用jieba分词
        words = list(jieba.cut(clean_text))
        
        # 寻找可能的姓名组合
        potential_names = []
        
        for i, word in enumerate(words):
            # 检查是否为姓氏
            if word in self.common_surnames:
                # 寻找后面的字组成姓名
                for j in range(i+1, min(i+3, len(words))):
                    candidate = ''.join(words[i:j+1])
                    if 2 <= len(candidate) <= 4:  # 合理的姓名长度
                        # 检查是否包含非姓名词汇
                        if not any(non_word in candidate for non_word in self.non_name_words):
                            potential_names.append(candidate)
        
        if potential_names:
            # 选择最长的作为结果
            best_name = max(potential_names, key=len)
            return {
                'name': best_name,
                'confidence': 0.6,
                'method': 'segmentation'
            }
        
        # 如果没有找到合适的，返回第一个词
        first_word = words[0] if words else clean_text[:10]
        return {
            'name': first_word,
            'confidence': 0.2,
            'method': 'segmentation_fallback'
        }
    
    def _select_best_result(self, results: List[Dict]) -> Dict:
        """
        选择最佳解析结果
        """
        if not results:
            return {'name': '', 'confidence': 0, 'method': 'none'}
        
        # 按置信度排序
        sorted_results = sorted(results, key=lambda x: x['confidence'], reverse=True)
        
        # 如果最高置信度的结果明显优于其他结果
        if len(sorted_results) >= 2:
            best = sorted_results[0]
            second = sorted_results[1]
            if best['confidence'] - second['confidence'] > 0.3:
                return best
        
        # 否则选择最合理的长度
        reasonable_results = [r for r in sorted_results if 2 <= len(r['name']) <= 4]
        if reasonable_results:
            return max(reasonable_results, key=lambda x: x['confidence'])
        
        # 最后返回置信度最高的
        return sorted_results[0]
    
    def batch_resolve_and_validate(self, remarks: List[str]) -> Dict:
        """
        批量解析并验证结果
        """
        results = self.resolve_qq_remarks(remarks)
        
        # 统计分析
        name_counter = Counter()
        confidence_sum = 0
        
        for result in results:
            name_counter[result['resolved_name']] += 1
            confidence_sum += result['confidence']
        
        # 计算平均置信度
        avg_confidence = confidence_sum / len(results) if results else 0
        
        # 找出最常见的姓名
        most_common_names = name_counter.most_common(10)
        
        return {
            'total_processed': len(results),
            'average_confidence': round(avg_confidence, 3),
            'most_common_names': most_common_names,
            'detailed_results': results
        }
    
    def manual_correction_interface(self, remark: str, suggestions: List[str] = None) -> Dict:
        """
        提供手动修正界面的数据
        """
        auto_result = self.parse_single_qq_remark(remark)
        
        return {
            'original_remark': remark,
            'auto_parsed': auto_result['resolved_name'],
            'confidence': auto_result['confidence'],
            'method': auto_result['method'],
            'suggestions': suggestions or [],
            'alternatives': auto_result['alternatives']
        }
    
    def learn_from_feedback(self, remark: str, corrected_name: str):
        """
        从用户反馈中学习（简单的规则学习）
        """
        # 这里可以实现简单的学习机制
        # 比如记录特定模式的解析规则
        pass

# 测试代码
if __name__ == '__main__':
    resolver = NameResolver()
    
    # 测试数据
    test_remarks = [
        "张三123456",
        "李四同学987",
        "王五-好朋友",
        "赵六(工作)",
        "陈七_备注",
        "刘八·特殊符号"
    ]
    
    results = resolver.resolve_qq_remarks(test_remarks)
    
    print("QQ备注名解析测试结果:")
    for result in results:
        print(f"原备注: {result['original']}")
        print(f"解析名: {result['resolved_name']}")
        print(f"置信度: {result['confidence']}")
        print(f"方法: {result['method']}")
        print("-" * 30)