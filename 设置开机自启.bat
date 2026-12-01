@echo off
cd /d "%~dp0"
set "PY=C:\Users\Admin\anaconda3\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" "%~dp0src\main.py" autostart on
echo.
echo Monitor will start collecting automatically after every login.
echo No admin rights needed. You can turn it off in Panel ^> Settings.
pause
