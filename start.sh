#!/bin/bash
echo "========================================"
echo "聊天记录分析系统启动器"
echo "========================================"
echo ""

# 检查Python环境
if ! command -v python3 &> /dev/null; then
    echo "错误: 未找到Python环境"
    echo "请确保已安装Python 3.7+"
    exit 1
fi

echo "正在启动聊天记录分析系统..."
echo "访问地址: http://localhost:5000"
echo ""

python3 main.py