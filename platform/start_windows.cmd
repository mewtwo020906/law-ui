@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0.."
set "PYTHONUTF8=1"

rem 双击启动时使用用户资料目录，避免把运行时数据写进源码包。
rem 可用 WORKBENCH_DATA_DIR 或显式 --data-dir 覆盖这个默认值。
if defined WORKBENCH_DATA_DIR goto select_python
if defined LOCALAPPDATA set "WORKBENCH_DATA_DIR=%LOCALAPPDATA%\LawWorkbench\data"
if not defined WORKBENCH_DATA_DIR set "WORKBENCH_DATA_DIR=%USERPROFILE%\LawWorkbenchData"

:select_python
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
"%ZAXI_PYTHON%" "platform\launch.py" --no-browser %*
exit /b %ERRORLEVEL%

:run_venv
".venv\Scripts\python.exe" "platform\launch.py" --no-browser %*
exit /b %ERRORLEVEL%

:run_python
python "platform\launch.py" --no-browser %*
exit /b %ERRORLEVEL%

:run_py
py -3.12 "platform\launch.py" --no-browser %*
exit /b %ERRORLEVEL%
