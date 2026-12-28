@echo off
setlocal EnableExtensions

rem 普通双击路径使用 start /b 后台启动，不需要终端窗口。
rem --check、--console 和 --no-gui 保留给命令行验收与故障排查。
if /i "%~1"=="--check" goto console
if /i "%~1"=="--console" goto console
if /i "%~1"=="--no-gui" goto console

cd /d "%~dp0.."
set "PYTHONUTF8=1"

if defined ZAXI_PYTHON goto hidden_custom
if exist ".venv\Scripts\pythonw.exe" goto hidden_venv
if exist ".venv\Scripts\python.exe" goto hidden_venv_console
for %%P in (pythonw.exe) do set "PYTHONW=%%~$PATH:P"
if defined PYTHONW goto hidden_path
for %%P in (python.exe) do set "PYTHONW=%%~$PATH:P"
if defined PYTHONW goto hidden_path
if exist "%SystemRoot%\System32\wscript.exe" "%SystemRoot%\System32\wscript.exe" "%~dp0start_openwebui_windows.vbs" %*
exit /b 2

:hidden_custom
start "" /b "%ZAXI_PYTHON%" -B -u "platform\start_openwebui.py" --windows-gui --shell %*
exit /b 0

:hidden_venv
start "" /b ".venv\Scripts\pythonw.exe" -B -u "platform\start_openwebui.py" --windows-gui --shell %*
exit /b 0

:hidden_venv_console
start "" /b ".venv\Scripts\python.exe" -B -u "platform\start_openwebui.py" --windows-gui --shell %*
exit /b 0

:hidden_path
start "" /b "%PYTHONW%" -B -u "platform\start_openwebui.py" --windows-gui --shell %*
exit /b 0

:console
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
