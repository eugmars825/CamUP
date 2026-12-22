# CamUP Windows Packaging and Rollout Plan

Portable native Windows desktop executable built via PyInstaller (`--onedir`, `--noconsole`) with **`pywebview` + Microsoft Edge WebView2**.

## Build Output

- Executable: `dist/CamUP/CamUP.exe` (native WebView2 desktop app window, custom 16px to 256px ICO icon)
- Bundled tools: `dist/CamUP/bin/rclone.exe` (`v1.76.1`), `dist/CamUP/bin/instapi360.exe` (`0.2.0`)
- Bundled runtime & UI: `dist/CamUP/_internal/` (`frontend/dist/`, `webview`, `pythonnet`, `clr_loader`)
- Total portable folder size: `195.2 MB`

## Rebuild Command

```powershell
Set-Location frontend; npm.cmd run build
Set-Location ..; python -B build_exe.py
```

## Startup Modes

1. **Native Desktop App (default for `CamUP.exe`):** Double-click `dist/CamUP/CamUP.exe` (or `Launch_CamUP.cmd`) to open the native `CamUP` desktop window. Clicking `X` hides to the Windows system tray so USB auto-backup keeps running; double-clicking `CamUP.exe` again focuses the existing window via `POST /api/window/show`.
2. **Silent Background Startup:** `dist/CamUP/CamUP.exe --mode app --silent` (registered under `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\CamUP` when enabled in Rules & System).
3. **Tray + Browser Fallback:** `dist/CamUP/CamUP.exe --mode tray`.
4. **Headless API Server:** `dist/CamUP/CamUP.exe --mode server --host 127.0.0.1 --port 8765`.

## Data Directory & Rollback

- Frozen builds store `camup.db`, `camup.ico`, `camup.log`, `staging/`, and `webview2/` under `%LOCALAPPDATA%\CamUP` (or `dist/CamUP/data/` when writable / portable, or `CAMUP_DATA_DIR` override).
- Verify `GET /api/health` returns `db_ok: true`, `rclone_available: true`, and `instapi360_available: true`.
- Rollback: exit via tray menu (`Quit CamUP`), restore previous `dist/CamUP/` and `camup.db`, and remove `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\CamUP` if disabling startup.
