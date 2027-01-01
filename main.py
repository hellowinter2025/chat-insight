#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
聊天记录分析系统 - 主入口文件
支持微信 / QQ 私聊与群聊记录导入、统计分析、年度报告与图片导出
"""

import sys
import time
from pathlib import Path

# 设置控制台编码（直接切 Python 输出编码，不再额外拉起 chcp 子进程）
if sys.platform.startswith('win'):
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except Exception:
        pass

# 添加项目根目录到Python路径
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))


def _path_status(path_str: str, label: str) -> str:
    """把配置路径转成符合实际情况的展示文本。"""
    if not path_str:
        return f'{label}: 未配置'
    p = Path(path_str)
    if p.exists():
        return f'{label}: {path_str}（已找到）'
    return f'{label}: {path_str}（路径不存在）'


def _format_size(num_bytes: int) -> str:
    mb = num_bytes / 1024 / 1024
    if mb >= 1024:
        return f'{mb / 1024:.2f} GB'
    return f'{mb:.1f} MB'


def main():
    """主函数"""
    started = time.time()
    print("=" * 60)
    print("聊天记录分析系统")
    print("微信 / QQ 私聊与群聊记录分析 · 年度报告与图片导出")
    print("=" * 60)

    try:
        # 1. 加载模块
        t_import = time.time()
        from web.app import app, init_app
        from core.config import config
        print(f"[1/3] 加载模块完成（{time.time() - t_import:.2f}s）")

        # 2. 初始化数据库与后台预热
        t_init = time.time()
        init_app()
        print(f"[2/3] 初始化完成（{time.time() - t_init:.2f}s）")

        # 3. 输出实际生效的运行信息
        host = config.get('api.host', '0.0.0.0')
        port = int(config.get('api.port', 5000))
        debug = bool(config.get('api.debug', False))
        db_path = Path(config.get('database.path', 'chat_analyzer.db'))
        db_desc = str(db_path.resolve())
        try:
            if db_path.exists():
                db_desc += f"（{_format_size(db_path.stat().st_size)}）"
        except OSError:
            pass

        print("[3/3] 启动信息")
        print(f"  访问地址: http://127.0.0.1:{port}" + (f"（监听 {host}:{port}）" if host not in ('127.0.0.1', 'localhost') else ''))
        print(f"  数据库文件: {db_desc}")
        print(f"  {_path_status(config.get('paths.wechat_data', ''), '微信数据目录')}")
        from parsers.moect_mcp import moect_detection
        from parsers.qce_client import qce_detection
        moect_info = moect_detection(config.get('paths.moect_mcp', '') or None)
        moect_exe = moect_info.get('exe') or ''
        moect_desc = moect_exe or '未检测到（需安装第三方工具 Moect：https://github.com/mofan6/Moect/releases）'
        if moect_exe and moect_info.get('source') == 'detected':
            moect_desc += '（自动检测）'
        print(f"  Moect MCP 程序: {moect_desc}")
        qce_info = qce_detection()
        qce_dir_print = qce_info.get('dir') if qce_info.get('launcher_exists') else ''
        qce_desc = qce_dir_print or '未检测到（需安装第三方工具 QQ Chat Exporter：https://github.com/shuakami/qq-chat-exporter/releases）'
        if qce_dir_print and qce_info.get('source') == 'detected':
            qce_desc += '（自动检测）'
        print(f"  QQ QCE 目录: {qce_desc}")
        print(f"  调试模式: {'开启' if debug else '关闭'} · 后台预热: 头像缓存、关键词分词（不阻塞访问）")
        print(f"  启动总耗时: {time.time() - started:.2f}s")
        print("=" * 60)

        # 启动Flask应用
        app.run(
            host=host,
            port=port,
            debug=debug,
            threaded=True
        )

    except KeyboardInterrupt:
        print("\n服务已停止")
    except Exception as e:
        print(f"启动失败: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == '__main__':
    main()
