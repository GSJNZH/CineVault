@echo off
setlocal
cd /d "%~dp0"

set "PYCMD="
py -3 -c "import sys" >nul 2>nul
if not errorlevel 1 set "PYCMD=py -3"
if not defined PYCMD (
  python -c "import sys" >nul 2>nul
  if not errorlevel 1 set "PYCMD=python"
)
if not defined PYCMD (
  echo.
  echo   [!] 没有找到可用的 Python。请先安装 Python 3.11 或更高版本（64 位），再双击本文件。
  echo       下载地址：https://www.python.org/downloads/
  echo.
  pause
  exit /b 1
)

start "CineVault - close this window to quit" /min %PYCMD% "%~dp0app.py"
exit /b 0
