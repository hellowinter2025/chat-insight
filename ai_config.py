import json
import os
from typing import Dict, Any, Optional

class AIConfig:
    """AI模型配置管理类"""
    
    def __init__(self, config_file: str = "ai_config.json"):
        self.config_file = config_file
        self.default_config = {
            "nvidia_api": {
                "base_url": "https://integrate.api.nvidia.com/v1/chat/completions",
                "api_key": "$NVIDIA_API_KEY",
                "model": "qwen/qwen3.5-397b-a17b",
                "stream": True,
                "max_tokens": 16384,
                "temperature": 0.60,
                "top_p": 0.95,
                "top_k": 20,
                "presence_penalty": 0,
                "repetition_penalty": 1,
                "chat_template_kwargs": {"enable_thinking": True}
            },
            "sampling_settings": {
                "max_sample_calls": 4,
                "sample_wait_time": 5,
                "context_window": 256000  # 256k tokens
            },
            "message_format": {
                "use_compact_format": True,
                "include_date_only_first": True,
                "sender_prefix": {
                    "me": "我",
                    "other": "对方"
                }
            }
        }
        self.config = self.load_config()
    
    def load_config(self) -> Dict[str, Any]:
        """加载配置文件"""
        if os.path.exists(self.config_file):
            try:
                with open(self.config_file, 'r', encoding='utf-8') as f:
                    config = json.load(f)
                    # 合并默认配置和用户配置
                    merged_config = self.default_config.copy()
                    for key, value in config.items():
                        if key in merged_config:
                            merged_config[key].update(value)
                        else:
                            merged_config[key] = value
                    return merged_config
            except Exception as e:
                print(f"加载配置文件失败: {e}")
                return self.default_config
        else:
            self.save_config(self.default_config)
            return self.default_config
    
    def save_config(self, config: Dict[str, Any] = None):
        """保存配置文件"""
        config_to_save = config or self.config
        try:
            with open(self.config_file, 'w', encoding='utf-8') as f:
                json.dump(config_to_save, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"保存配置文件失败: {e}")
    
    def get_nvidia_config(self) -> Dict[str, Any]:
        """获取NVIDIA API配置"""
        return self.config.get("nvidia_api", {})
    
    def update_nvidia_config(self, **kwargs):
        """更新NVIDIA API配置"""
        if "nvidia_api" not in self.config:
            self.config["nvidia_api"] = {}
        self.config["nvidia_api"].update(kwargs)
        self.save_config()
    
    def get_sampling_settings(self) -> Dict[str, Any]:
        """获取采样设置"""
        return self.config.get("sampling_settings", {})
    
    def get_message_format(self) -> Dict[str, Any]:
        """获取消息格式设置"""
        return self.config.get("message_format", {})
    
    def validate_config(self) -> bool:
        """验证配置有效性"""
        try:
            nvidia_config = self.get_nvidia_config()
            required_fields = ["base_url", "api_key", "model"]
            for field in required_fields:
                if not nvidia_config.get(field):
                    print(f"缺少必需配置项: {field}")
                    return False
            return True
        except Exception as e:
            print(f"配置验证失败: {e}")
            return False

# 全局配置实例
ai_config = AIConfig()

if __name__ == "__main__":
    # 测试配置功能
    config = AIConfig()
    print("当前NVIDIA配置:")
    print(json.dumps(config.get_nvidia_config(), indent=2, ensure_ascii=False))
    print("\n配置验证:", config.validate_config())