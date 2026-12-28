@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0.."
set "PYTHONUTF8=1"

if defined ZAXI_PYTHON goto run_custom

if not exist ".venv\Scripts\python.exe" goto check_python
".venv\Scripts\python.exe" --version >nul 2>&1
if not errorlevel 1 goto run_venv

:check_python
python --version >nul 2>&1
if not errorlevel 1 goto run_python

py -3.12 --version >nul 2>&1
if not errorlevel 1 goto run_py

echo 未找到 Python。请安装 64 位 Python 3.12，或设置 ZAXI_PYTHON。
exit /b 2

:run_custom
"%ZAXI_PYTHON%" "platform\start_openwebui.py" %*
exit /b %ERRORLEVEL%

:run_venv
".venv\Scripts\python.exe" "platform\start_openwebui.py" %*
exit /b %ERRORLEVEL%

:run_python
python "platform\start_openwebui.py" %*
exit /b %ERRORLEVEL%

:run_py
py -3.12 "platform\start_openwebui.py" %*
exit /b %ERRORLEVEL%
