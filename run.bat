@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>&1
if errorlevel 1 (
  echo Python не найден в PATH.
  pause
  exit /b 1
)

python -c "import webview" >nul 2>&1
if errorlevel 1 (
  echo Устанавливаю pywebview...
  python -m pip install pywebview
)

python app.py
if errorlevel 1 pause
