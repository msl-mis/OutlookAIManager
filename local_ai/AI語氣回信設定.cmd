@echo off
rem Outlook AI tone replies (optional): setup, rebuild, test or turn off.
rem conhost --headless runs PowerShell without any console window; errors show as message boxes and go to work\.
set "LOG=%~dp0..\work\AI-setup-launch.txt"
echo %date% %time% cmd start "%~dp0" >> "%LOG%"
start "" "%SystemRoot%\System32\conhost.exe" --headless "%~dp0..\runtime\pwsh\pwsh.exe" -NoProfile -STA -ExecutionPolicy Bypass -File "%~dp0setup.ps1"
