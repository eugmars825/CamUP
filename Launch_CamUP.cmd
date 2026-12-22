@echo off
title CamUP Media Backup
cd /d "%~dp0"
if exist "%~dp0dist\CamUP\CamUP.exe" (
    start "" "%~dp0dist\CamUP\CamUP.exe" --mode app %*
) else (
    python -m backend.main --mode app %*
)
