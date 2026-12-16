#!/usr/bin/env bash
# TeslaMate 数据大盘 - 启动/停止脚本(Linux / macOS / Git Bash)
set -e

cd "$(dirname "$0")"

PID_FILE=".app.pid"
LOG_FILE="app.log"

usage() {
  echo "用法: $0 [start|stop|restart|status|foreground]"
  echo "  start      后台启动"
  echo "  stop       停止后台服务"
  echo "  restart    重启后台服务"
  echo "  status     查看服务状态"
  echo "  foreground 前台启动（默认）"
}

read_pid() {
  if [ ! -f "$PID_FILE" ]; then
    return 1
  fi
  PID="$(cat "$PID_FILE")"
  case "$PID" in
    ''|*[!0-9]*) return 1 ;;
  esac
  return 0
}

is_running() {
  if ! read_pid; then
    return 1
  fi
  if ! kill -0 "$PID" 2>/dev/null; then
    return 1
  fi
  COMMAND="$(ps -p "$PID" -o command= 2>/dev/null || true)"
  case "$COMMAND" in
    *"app.py"*) return 0 ;;
    *) return 1 ;;
  esac
}

ensure_environment() {
  if command -v python3 >/dev/null 2>&1; then
    PYTHON=python3
  elif command -v python >/dev/null 2>&1; then
    PYTHON=python
  else
    echo "[错误] 未检测到 Python,请先安装 Python 3.9 或更高版本。"
    echo "       下载地址: https://www.python.org/downloads/"
    exit 1
  fi

  if [ -x ".venv/bin/python" ]; then
    VENV_PYTHON=".venv/bin/python"
  else
    echo "[信息] 未找到 .venv,正在创建虚拟环境..."
    "$PYTHON" -m venv .venv
    VENV_PYTHON=".venv/bin/python"
  fi

  echo "[信息] Python 版本: $("$VENV_PYTHON" -c 'import sys; print(sys.version.split()[0])')"

  if ! "$VENV_PYTHON" -c "import psycopg2" >/dev/null 2>&1; then
    echo "[信息] 安装依赖..."
    "$VENV_PYTHON" -m pip install -r requirements.txt
  else
    echo "[信息] 依赖已安装,跳过 pip install。"
  fi

  if [ ! -f ".env" ]; then
    echo "[警告] 未找到 .env 配置文件。"
    echo "       请复制 .env.example 为 .env,并填写数据库连接信息。"
    echo "       命令示例: cp .env.example .env"
    exit 1
  fi

  PORT="$("$VENV_PYTHON" -c 'from src import config; print(config.app.port)' 2>/dev/null || echo 3000)"
}

start_background() {
  if is_running; then
    echo "[信息] 服务已在运行 (PID $PID)。"
    return 0
  fi

  rm -f "$PID_FILE"
  nohup "$VENV_PYTHON" app.py >>"$LOG_FILE" 2>&1 &
  PID=$!
  echo "$PID" >"$PID_FILE"
  sleep 1

  if ! is_running; then
    rm -f "$PID_FILE"
    echo "[错误] 服务启动失败，请查看 $LOG_FILE。"
    return 1
  fi

  echo "[信息] 服务已后台启动 (PID $PID)。"
  echo "[信息] 访问地址: http://localhost:${PORT}"
  echo "[信息] 日志文件: $LOG_FILE"
}

stop_background() {
  if ! is_running; then
    rm -f "$PID_FILE"
    echo "[信息] 服务未运行。"
    return 0
  fi

  echo "[信息] 正在停止服务 (PID $PID)..."
  kill "$PID"
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    if ! kill -0 "$PID" 2>/dev/null; then
      rm -f "$PID_FILE"
      echo "[信息] 服务已停止。"
      return 0
    fi
    sleep 1
  done

  kill -KILL "$PID" 2>/dev/null || true
  rm -f "$PID_FILE"
  echo "[信息] 服务已强制停止。"
}

show_status() {
  if is_running; then
    echo "[信息] 服务正在运行 (PID $PID)。"
    echo "[信息] 访问地址: http://localhost:${PORT:-3000}"
  else
    rm -f "$PID_FILE"
    echo "[信息] 服务未运行。"
  fi
}

COMMAND="${1:-foreground}"
case "$COMMAND" in
  start)
    ensure_environment
    start_background
    ;;
  stop)
    stop_background
    ;;
  restart)
    ensure_environment
    stop_background
    start_background
    ;;
  status)
    show_status
    ;;
  foreground)
    ensure_environment
    echo
    echo "[信息] 前台启动服务，按 Ctrl+C 停止。"
    echo "[信息] 访问地址: http://localhost:${PORT}"
    echo
    exec "$VENV_PYTHON" app.py
    ;;
  -h|--help|help)
    usage
    ;;
  *)
    usage
    exit 1
    ;;
esac
