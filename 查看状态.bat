@echo off
cd /d "%~dp0"
set "PY=C:\Users\Admin\anaconda3\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" "%~dp0src\main.py" status
pause
