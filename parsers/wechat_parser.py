#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
微信聊天记录解析器（Moect 2.x 导出格式）

旧的 WeFlow / chatInfo 格式已不再支持：旧数据已清理，
微信 4.x 记录统一由 Moect（https://github.com/mofan6/Moect）读取与导出。

- 导出目录导入：MoectExportParser
- 免导出直连：parsers.moect_mcp + processors.moect_sync
"""

import logging
from typing import Any, Dict, List

from parsers.moect_parser import MoectExportParser

logger = logging.getLogger(__name__)


class WeChatParser:
    """微信聊天记录解析器（委托给 Moect 导出解析器）。"""

    def __init__(self):
        self._impl = MoectExportParser()
        self.stats = self._impl.stats

    def parse_wechat_folder(self, folder_path: str, progress_callback=None) -> List[Dict[str, Any]]:
        """解析 Moect 批量导出目录（或单个会话所在目录）。"""
        return self._impl.parse_folder(folder_path, progress_callback)

    def get_statistics(self) -> Dict[str, Any]:
        return self._impl.get_statistics()


__all__ = ['WeChatParser']
