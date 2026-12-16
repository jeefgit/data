@echo off
chcp 936 >nul
setlocal
cd /d "%~dp0"

echo ============================================================
echo   TeslaMate 数据大盘 - 一键启动
echo ============================================================
echo.

set "PYTHON="
if exist ".venv\Scripts\python.exe" (
  set "PYTHON=.venv\Scripts\python.exe"
) else (
  where py >nul 2>nul
  if not errorlevel 1 (
    py -3 -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PYTHON=py -3"
  )
  if not defined PYTHON (
    where python >nul 2>nul
    if not errorlevel 1 (
      python -c "import sys" >nul 2>nul
      if not errorlevel 1 set "PYTHON=python"
    )
  )
  if not defined PYTHON (
    echo [ERROR] Python 3 could not be found. Install Python 3.9 or later.
    echo         Download: https://www.python.org/downloads/
    pause
    exit /b 1
  )
)

set "PYTHON_VERSION="
for /f "delims=" %%v in ('%PYTHON% -c "import sys; print(sys.version.split()[0])"') do set "PYTHON_VERSION=%%v"
echo [信息] Python 版本: %PYTHON_VERSION%

if not exist ".venv\Scripts\python.exe" (
  echo [信息] 未找到 .venv,正在创建虚拟环境...
  %PYTHON% -m venv .venv
  if errorlevel 1 (
    echo [错误] 创建虚拟环境失败,请检查 Python 安装是否完整。
    pause
    exit /b 1
  )
) else (
  echo [信息] 虚拟环境已存在,跳过创建。
)

".venv\Scripts\python.exe" -c "import psycopg2" >nul 2>nul
if errorlevel 1 (
  echo [信息] 安装依赖...
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo [错误] 依赖安装失败,请检查网络或 pip 源配置。
    pause
    exit /b 1
  )
) else (
  echo [信息] 依赖已安装,跳过 pip install。
)

if not exist ".env" (
  echo [警告] 未找到 .env 配置文件。
  echo        请复制 .env.example 为 .env,并填写数据库连接信息。
  echo        命令示例: copy .env.example .env
  pause
  exit /b 1
)

for /f "delims=" %%p in ('.venv\Scripts\python.exe -c "from src import config; print(config.app.port)"') do set "APP_PORT=%%p"
for /f "delims=" %%h in ('.venv\Scripts\python.exe -c "from src import config; print(config.app.host)"') do set "APP_HOST=%%h"

".venv\Scripts\python.exe" -c "import socket, sys; s = socket.socket(); s.bind((sys.argv[1], int(sys.argv[2]))); s.close()" %APP_HOST% %APP_PORT% >nul 2>nul
if errorlevel 1 (
  ".venv\Scripts\python.exe" -c "import sys, urllib.request; body=urllib.request.urlopen('http://127.0.0.1:%s/' % sys.argv[1], timeout=3).read(); sys.exit(0 if b'Tesla' in body and b'/js/app.js' in body else 1)" %APP_PORT% >nul 2>nul
  if not errorlevel 1 (
    echo [INFO] Dashboard is already running. Opening it in your browser.
    start "" "http://localhost:%APP_PORT%"
    exit /b 0
  )
  echo.
  echo [错误] 端口 %APP_PORT% 无法监听:可能被其他程序占用,或访问权限不足。
  echo        查看占用进程:
  echo          netstat -ano ^| findstr :%APP_PORT%
  echo        结束对应进程:
  echo          taskkill /PID 进程号 /F
  echo        或修改 .env 中的 APP_PORT 后重试。
  pause
  exit /b 1
)

echo.
echo [信息] 启动服务,按 Ctrl+C 停止。
echo [信息] 访问地址: http://localhost:%APP_PORT%
echo.
".venv\Scripts\python.exe" app.py

if errorlevel 1 (
  echo.
  echo [错误] 服务异常退出,请查看上方日志。
  pause
  exit /b 1
)

endlocal
