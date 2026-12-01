@echo off
cd /d "%~dp0"
set "PY=C:\Users\Admin\anaconda3\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" "%~dp0src\main.py" autostart off
echo.
echo Autostart disabled. Collector keeps running until you stop it.
pause
