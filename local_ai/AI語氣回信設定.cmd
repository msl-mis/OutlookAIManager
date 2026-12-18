@echo off
rem Outlook AI tone replies (optional): setup, rebuild, test or turn off.
start "" "%~dp0..\runtime\pwsh\pwsh.exe" -NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File "%~dp0setup.ps1"
