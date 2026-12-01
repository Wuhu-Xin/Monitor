@echo off
cd /d "%~dp0"
rem Legacy shortcut: the desktop panel is now the main entry (no browser).
set "EXE=%~dp0Monitor.exe"
if exist "%EXE%" (
  start "" "%EXE%" --panel
  goto :eof
)
set "PYW=C:\Users\Admin\anaconda3\pythonw.exe"
if not exist "%PYW%" set "PYW=pythonw"
start "" "%PYW%" "%~dp0src\monitor_panel.py"
