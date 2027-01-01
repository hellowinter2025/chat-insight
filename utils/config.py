"""Compatibility import for older analyzers. Use the same configuration as the UI."""
from core.config import Config as ConfigManager, config

get_config = config.get
