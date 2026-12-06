#!/usr/bin/env bash
# 启动工作台：在终端里运行 bash start.sh，然后浏览器打开 http://localhost:8501
cd "$(dirname "$0")"
# 依赖环境放在 WSL 自己的磁盘上：放在 Windows 盘（/mnt/c）上时加载很慢，页面会明显卡顿
export UV_PROJECT_ENVIRONMENT="$HOME/.venvs/agent-eval-workbench"
~/.local/bin/uv sync --quiet
~/.local/bin/uv run streamlit run app.py --server.headless true --server.port 8501
