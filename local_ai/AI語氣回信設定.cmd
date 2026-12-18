@echo off
rem Outlook AI tone replies (optional): setup, rebuild, test or turn off.
set "LOG=%~dp0..\work\AI-setup-launch.txt"
echo %date% %time% cmd start "%~dp0" >> "%LOG%"
"%~dp0..\runtime\pwsh\pwsh.exe" -NoProfile -STA -ExecutionPolicy Bypass -WindowStyle Minimized -File "%~dp0setup.ps1" 2>> "%LOG%"
echo %date% %time% cmd end code %errorlevel% >> "%LOG%"
if errorlevel 1 pause
