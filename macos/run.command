#!/bin/bash
# Claude Desktop 模型启动器 —— macOS 双击启动脚本
# 首次使用：右键本文件 →「打开」→「打开」（macOS 对未签名脚本需要确认一次）。
# 也可以先执行：chmod +x macos/run.command
cd "$(dirname "$0")/.." || exit 1

if ! command -v python3 >/dev/null 2>&1; then
  osascript -e 'display dialog "未找到 python3：请先到 python.org 下载安装 Python 3.13（安装时勾选 Install launcher）。没有 python3 也能用网页版界面，但需要终端手动启动。" buttons {"好"} default button "好"' >/dev/null 2>&1
  exit 1
fi

# 后台启动服务与 GUI（nohup 保证终端窗口关闭后进程存活；GUI 窗口关闭时服务自动退出）
nohup python3 launcher.py >/dev/null 2>&1 &
disown
exit 0
