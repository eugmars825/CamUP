@echo off
title Move Insta360+ Cloud to Google Drive (Insta360)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0move_insta360_to_gdrive.ps1" %*
echo.
pause
