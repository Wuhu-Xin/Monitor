@echo off
cd /d "%~dp0"
set "EXE=%~dp0Monitor.exe"
if exist "%EXE%" (
  start "" "%EXE%" --collect
  goto :eof
)
set "PYW=C:\Users\Admin\anaconda3\pythonw.exe"
if not exist "%PYW%" set "PYW=pythonw"
start "" "%PYW%" "%~dp0src\main.py" collect
