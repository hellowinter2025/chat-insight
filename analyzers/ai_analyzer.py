import requests
import json
import time
import random
from typing import List, Dict, Any, Optional
import hashlib
from datetime import datetime

class NVIDIAAnalyzer:
    """NVIDIA AI大模型分析器"""
    
    def __init__(self, api_key: str = None, model: str = "qwen/qwen3.5-397b-a17b"):
        self.api_key = api_key or self._load_api_key()
        self.model = model
        self.invoke_url = "https://integrate.api.nvidia.com/v1/chat/completions"
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        })
    
    @classmethod
    def configured(cls, settings):
        analyzer = cls(settings["api_key"], settings.get("model") or "qwen/qwen3.5-397b-a17b")
        base = (settings.get("base_url") or "https://integrate.api.nvidia.com").rstrip("/")
        if not base.endswith("/chat/completions"):
            base += "/chat/completions" if base.endswith("/v1") else "/v1/chat/completions"
        analyzer.invoke_url = base
        return analyzer

    def summarize_counts(self, stats):
        # An allowlist avoids accidentally sending names, keywords, or original messages.
        fields = ("total_messages", "active_days", "sent_messages", "received_messages",
                  "private_messages", "group_messages", "avg_words_per_message")
        counts = {key: stats[key] for key in fields if isinstance(stats.get(key), (int, float))}
        prompt = "根据以下汇总数字用中文简要说明聊天活跃度与收发比例，避免推断性格或私生活。" + json.dumps(counts)
        response = self._make_request({"model": self.model, "messages": [{"role": "user", "content": prompt}]})
        try:
            summary = response["choices"][0]["message"]["content"]
            if isinstance(summary, str) and summary.strip():
                return {"summary": summary}
        except (TypeError, KeyError, IndexError):
            pass
        return {"error": "服务未返回点评，请检查模型、地址和密钥。"}

    def _load_api_key(self) -> str:
        """从配置文件加载API密钥"""
        try:
            with open('ai_config.json', 'r', encoding='utf-8') as f:
                config = json.load(f)
                return config.get('api_key', '')
        except FileNotFoundError:
            return ''
        except Exception as e:
            print(f"加载API配置失败: {e}")
            return ''
    
    def _make_request(self, payload: Dict[str, Any], stream: bool = False) -> Optional[Dict]:
        """发送API请求"""
        try:
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Accept": "text/event-stream" if stream else "application/json"
            }
            
            response = self.session.post(
                self.invoke_url,
                headers=headers,
                json=payload,
                stream=stream,
                timeout=120
            )
            
            if stream:
                return response
            else:
                response.raise_for_status()
                return response.json()
                
        except requests.exceptions.RequestException as e:
            print(f"API请求失败: {e}")
            return None
        except Exception as e:
            print(f"请求处理失败: {e}")
            return None
    
    def _prepare_payload(self, messages: List[Dict[str, str]], **kwargs) -> Dict[str, Any]:
        """准备请求载荷"""
        payload = {
            "model": self.model,
            "messages": messages,
            "max_tokens": kwargs.get('max_tokens', 16384),
            "temperature": kwargs.get('temperature', 0.60),
            "top_p": kwargs.get('top_p', 0.95),
            "top_k": kwargs.get('top_k', 20),
            "presence_penalty": kwargs.get('presence_penalty', 0),
            "repetition_penalty": kwargs.get('repetition_penalty', 1),
            "stream": kwargs.get('stream', False)
        }
        
        # 添加工具（如果需要）
        if 'tools' in kwargs:
            payload['tools'] = kwargs['tools']
            payload['tool_choice'] = kwargs.get('tool_choice', 'auto')
        
        return payload
    
    def analyze_personal_style(self, messages: List[Dict[str, Any]], sample_size: int = 100) -> Dict[str, Any]:
        """分析个人聊天风格"""
        if not messages:
            return {"error": "没有消息可供分析"}
        
        # 随机采样消息
        sampled_messages = random.sample(messages, min(sample_size, len(messages)))
        
        # 格式化消息内容
        formatted_messages = self._format_messages_for_ai(sampled_messages)
        
        # 构造提示词
        prompt = f"""
请分析以下聊天记录，总结我的聊天风格特点：

{formatted_messages}

请从以下几个维度进行分析：
1. 语言风格特征
2. 表达习惯
3. 情感表达方式
4. 沟通偏好
5. 文字特点

请用中文回答，要求具体、客观、有见地。
"""
        
        messages_payload = [{"role": "user", "content": prompt}]
        payload = self._prepare_payload(messages_payload)
        
        response = self._make_request(payload)
        if not response:
            return {"error": "AI分析请求失败"}
        
        try:
            analysis_result = response['choices'][0]['message']['content']
            return {
                "analysis": analysis_result,
                "model_used": self.model,
                "message_count": len(sampled_messages),
                "timestamp": datetime.now().isoformat()
            }
        except (KeyError, IndexError) as e:
            return {"error": f"解析AI响应失败: {e}"}
    
    def analyze_vocabulary_patterns(self, messages: List[Dict[str, Any]], sample_size: int = 200) -> Dict[str, Any]:
        """分析词汇使用模式"""
        if not messages:
            return {"error": "没有消息可供分析"}
        
        # 采样更多消息用于词汇分析
        sampled_messages = random.sample(messages, min(sample_size, len(messages)))
        
        # 提取纯文本内容
        texts = [msg.get('content', '') for msg in sampled_messages if msg.get('content')]
        combined_text = '\n'.join(texts)
        
        prompt = f"""
请分析以下文本中的词汇使用特点：

{combined_text[:8000]}  # 限制长度

请分析：
1. 常用词汇和表达
2. 语言的正式程度
3. 是否有特定的口头禅或习惯用语
4. 词汇丰富度
5. 表达的独特性

请给出具体的观察和建议。
"""
        
        messages_payload = [{"role": "user", "content": prompt}]
        payload = self._prepare_payload(messages_payload, max_tokens=8192)
        
        response = self._make_request(payload)
        if not response:
            return {"error": "词汇分析请求失败"}
        
        try:
            vocabulary_analysis = response['choices'][0]['message']['content']
            return {
                "vocabulary_analysis": vocabulary_analysis,
                "sample_size": len(sampled_messages),
                "text_length": len(combined_text),
                "timestamp": datetime.now().isoformat()
            }
        except (KeyError, IndexError) as e:
            return {"error": f"解析词汇分析响应失败: {e}"}
    
    def generate_comprehensive_evaluation(self, personal_analysis: str, 
                                        vocabulary_analysis: str) -> Dict[str, Any]:
        """生成综合评价"""
        prompt = f"""
基于以下两个分析结果，请给出一个综合性的个人评价：

【个人风格分析】
{personal_analysis}

【词汇使用分析】
{vocabulary_analysis}

请结合以上分析，给出：
1. 整体沟通能力评估
2. 优势特点总结
3. 可改进的方面
4. 个性特征推测
5. 社交适应性分析

要求评价客观、建设性，用中文回答。
"""
        
        messages_payload = [{"role": "user", "content": prompt}]
        payload = self._prepare_payload(messages_payload, max_tokens=12288)
        
        response = self._make_request(payload)
        if not response:
            return {"error": "综合评价请求失败"}
        
        try:
            comprehensive_evaluation = response['choices'][0]['message']['content']
            return {
                "comprehensive_evaluation": comprehensive_evaluation,
                "timestamp": datetime.now().isoformat()
            }
        except (KeyError, IndexError) as e:
            return {"error": f"解析综合评价响应失败: {e}"}
    
    def analyze_conversation_partner(self, partner_messages: List[Dict[str, Any]]) -> Dict[str, Any]:
        """分析对话伙伴的特点"""
        if not partner_messages:
            return {"error": "没有对方消息可供分析"}
        
        sampled_messages = random.sample(partner_messages, min(150, len(partner_messages)))
        formatted_messages = self._format_messages_for_ai(sampled_messages, include_sender=False)
        
        prompt = f"""
请分析以下对话内容中对方的交流特点：

{formatted_messages}

请从以下角度分析：
1. 沟通风格
2. 表达习惯
3. 情感倾向
4. 话题偏好
5. 互动模式

请给出客观、具体的分析。
"""
        
        messages_payload = [{"role": "user", "content": prompt}]
        payload = self._prepare_payload(messages_payload, max_tokens=10240)
        
        response = self._make_request(payload)
        if not response:
            return {"error": "对话伙伴分析请求失败"}
        
        try:
            partner_analysis = response['choices'][0]['message']['content']
            return {
                "partner_analysis": partner_analysis,
                "message_count": len(sampled_messages),
                "timestamp": datetime.now().isoformat()
            }
        except (KeyError, IndexError) as e:
            return {"error": f"解析伙伴分析响应失败: {e}"}
    
    def _format_messages_for_ai(self, messages: List[Dict[str, Any]], 
                              include_sender: bool = True) -> str:
        """格式化消息供AI分析"""
        formatted_lines = []
        current_date = None
        
        for msg in messages:
            # 提取日期
            timestamp = msg.get('timestamp')
            if timestamp:
                try:
                    msg_date = datetime.fromisoformat(timestamp.replace('Z', '+00:00')).date()
                    if msg_date != current_date:
                        formatted_lines.append(f"\n[{msg_date}]")
                        current_date = msg_date
                except ValueError:
                    pass
            
            # 格式化消息内容
            sender = msg.get('sender', '我') if include_sender else ''
            content = msg.get('content', '')[:500]  # 限制长度
            
            if include_sender:
                formatted_lines.append(f"{sender}：{content}")
            else:
                formatted_lines.append(f"{content}")
        
        return '\n'.join(formatted_lines)
    
    def batch_analyze_with_sampling(self, all_messages: List[Dict[str, Any]], 
                                  max_calls: int = 4) -> Dict[str, Any]:
        """批量分析，控制API调用次数"""
        if not all_messages:
            return {"error": "没有消息可供分析"}
        
        # 按时间排序
        sorted_messages = sorted(all_messages, key=lambda x: x.get('timestamp', ''))
        
        # 分批采样
        total_messages = len(sorted_messages)
        batch_size = max(50, total_messages // max_calls)
        
        analyses = []
        call_count = 0
        
        for i in range(0, min(total_messages, batch_size * max_calls), batch_size):
            if call_count >= max_calls:
                break
                
            batch = sorted_messages[i:i + batch_size]
            
            # 分析个人风格
            personal_result = self.analyze_personal_style(batch)
            if "error" not in personal_result:
                analyses.append(personal_result.get("analysis", ""))
            
            call_count += 1
            time.sleep(5)  # 避免请求过于频繁
        
        # 合并分析结果
        combined_analysis = "\n\n--- 分析片段 ---\n\n".join(analyses)
        
        # 生成最终综合评价
        final_prompt = f"""
基于以下多个时间段的分析结果，请给出一个整体的综合性评价：

{combined_analysis}

请总结：
1. 一致的性格特征
2. 行为模式变化
3. 沟通能力总体评估
4. 发展趋势分析

要求全面、深入、有洞察力。
"""
        
        messages_payload = [{"role": "user", "content": final_prompt}]
        payload = self._prepare_payload(messages_payload, max_tokens=16384)
        
        response = self._make_request(payload)
        if not response:
            return {"error": "最终综合分析失败"}
        
        try:
            final_evaluation = response['choices'][0]['message']['content']
            return {
                "final_evaluation": final_evaluation,
                "analysis_segments": len(analyses),
                "total_messages_analyzed": len(sorted_messages[:batch_size * max_calls]),
                "api_calls_made": call_count + 1,
                "timestamp": datetime.now().isoformat()
            }
        except (KeyError, IndexError) as e:
            return {"error": f"解析最终评价响应失败: {e}"}
    
    def health_check(self) -> bool:
        """检查API连接健康状态"""
        test_payload = self._prepare_payload([{"role": "user", "content": "你好"}], max_tokens=10)
        response = self._make_request(test_payload)
        return response is not None

# 配置管理类
class AIConfigManager:
    """AI配置管理器"""
    
    @staticmethod
    def save_config(api_key: str, model: str = "qwen/qwen3.5-397b-a17b", 
                   base_url: str = "https://integrate.api.nvidia.com"):
        """保存AI配置"""
        config = {
            "api_key": api_key,
            "model": model,
            "base_url": base_url,
            "updated_at": datetime.now().isoformat()
        }
        
        try:
            with open('ai_config.json', 'w', encoding='utf-8') as f:
                json.dump(config, f, indent=2, ensure_ascii=False)
            return True
        except Exception as e:
            print(f"保存配置失败: {e}")
            return False
    
    @staticmethod
    def load_config() -> Dict[str, Any]:
        """加载AI配置"""
        try:
            with open('ai_config.json', 'r', encoding='utf-8') as f:
                return json.load(f)
        except FileNotFoundError:
            return {}
        except Exception as e:
            print(f"加载配置失败: {e}")
            return {}

# 测试代码
if __name__ == '__main__':
    # 测试配置管理
    config = AIConfigManager.load_config()
    print("当前配置:", config)
    
    # 如果有API密钥，测试连接
    if config.get('api_key'):
        analyzer = NVIDIAAnalyzer(config['api_key'], config.get('model'))
        if analyzer.health_check():
            print("✅ API连接正常")
            
            # 测试简单分析
            test_messages = [
                {"sender": "我", "content": "今天天气真不错", "timestamp": "2024-01-01T10:00:00"},
                {"sender": "我", "content": "一起去吃饭吧", "timestamp": "2024-01-01T12:00:00"},
                {"sender": "朋友", "content": "好的，你想吃什么？", "timestamp": "2024-01-01T12:05:00"}
            ]
            
            result = analyzer.analyze_personal_style(test_messages)
            print("分析结果:", result)
        else:
            print("❌ API连接失败")
    else:
        print("⚠️  请先配置API密钥")