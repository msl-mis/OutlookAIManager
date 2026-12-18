@echo off
rem AI 語氣回信（選用）：第一次設定、重建範例、試寫或關閉。
start "" "%~dp0..\runtime\pwsh\pwsh.exe" -NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File "%~dp0setup.ps1"
