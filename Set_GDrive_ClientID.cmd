@echo off
title Set Personal Google Drive Client ID for rclone
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference = 'Stop';" ^
  "$rclone = Join-Path '%~dp0' 'bin\rclone.exe';" ^
  "Write-Host '=== Configure Personal Google Drive OAuth Client ID ===' -ForegroundColor Cyan;" ^
  "Write-Host 'Your credentials are saved ONLY in local rclone config (never uploaded or logged here).';" ^
  "Write-Host '';" ^
  "$cid = (Read-Host 'Paste your Google OAuth Client ID').Trim();" ^
  "if ([string]::IsNullOrWhiteSpace($cid)) { Write-Host 'Client ID cannot be empty.' -ForegroundColor Red; exit 1 };" ^
  "$csec = (Read-Host 'Paste your Google OAuth Client Secret').Trim();" ^
  "if ([string]::IsNullOrWhiteSpace($csec)) { Write-Host 'Client Secret cannot be empty.' -ForegroundColor Red; exit 1 };" ^
  "Write-Host '';" ^
  "Write-Host 'Updating rclone remote gdrive: and opening browser to re-authorize...' -ForegroundColor Yellow;" ^
  "& $rclone config update gdrive \"client_id=$cid\" \"client_secret=$csec\" 'scope=drive';" ^
  "if ($LASTEXITCODE -ne 0) { Write-Host 'rclone config update failed.' -ForegroundColor Red; exit $LASTEXITCODE };" ^
  "Write-Host '';" ^
  "Write-Host 'Testing connection (verify no shared client_id notice appears):' -ForegroundColor Cyan;" ^
  "& $rclone about 'gdrive:';" ^
  "if ($LASTEXITCODE -ne 0) { Write-Host 'rclone about failed.' -ForegroundColor Red; exit $LASTEXITCODE };" ^
  "Write-Host '';" ^
  "Write-Host 'SUCCESS! Now press Ctrl+C in any old Run_Move_Insta360.cmd window and double-click Run_Move_Insta360.cmd to resume at full speed.' -ForegroundColor Green;"
echo.
pause
