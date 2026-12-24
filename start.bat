@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 招聘筛选助手

echo ============================================
echo   招聘筛选助手 · HR 智能匹配
echo ============================================
echo.

if not exist ".venv\Scripts\python.exe" (
  echo [1/3] 首次运行，正在创建虚拟环境...
  python -m venv .venv
  if errorlevel 1 (
    echo 创建虚拟环境失败，请确认已安装 Python 3.10+ 并加入 PATH。
    pause
    exit /b 1
  )
)

echo [2/3] 检查依赖...
".venv\Scripts\python.exe" -c "import fastapi, uvicorn, docx, pypdf, httpx" 2>nul
if errorlevel 1 (
  echo       正在安装依赖，请稍候...
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)

echo [3/3] 启动服务...
echo.
".venv\Scripts\python.exe" run.py
pause
