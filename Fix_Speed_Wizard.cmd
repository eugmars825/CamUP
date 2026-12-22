@echo off
title Fix Google Drive Speed (Wizard)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Fix_Speed_Wizard.ps1" %*
echo.
pause
