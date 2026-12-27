@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0.."
set "PYTHONUTF8=1"

if not "%ZAXI_PYTHON%"=="" (
  "%ZAXI_PYTHON%" "platform\launch.py" %*
  exit /b %ERRORLEVEL%
)

if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" "platform\launch.py" %*
  exit /b %ERRORLEVEL%
)

where python >nul 2>&1
if not errorlevel 1 (
  python "platform\launch.py" %*
  exit /b %ERRORLEVEL%
)

where py >nul 2>&1
if not errorlevel 1 (
  py -3.12 "platform\launch.py" %*
  exit /b %ERRORLEVEL%
)

echo 未找到 Python。请安装 64 位 Python 3.12，或设置 ZAXI_PYTHON。
exit /b 2
