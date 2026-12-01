@echo off
cd /d "%~dp0"
if not exist "%~dp0Monitor.exe" (
  echo Monitor.exe not found in this folder.
  pause
  goto :eof
)
powershell -NoProfile -Command "$w=New-Object -ComObject WScript.Shell; $s=$w.CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Monitor.lnk'); $s.TargetPath='%~dp0Monitor.exe'; $s.WorkingDirectory='%~dp0'; $s.IconLocation='%~dp0Monitor.ico'; $s.Description='Monitor - local computer usage panel'; $s.Save()"
echo Desktop shortcut "Monitor" created.
pause
