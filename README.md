# CamUP

[![License: MITNC-1.0](https://img.shields.io/badge/License-MITNC--1.0-red.svg)](LICENSE)

CamUP is a local Windows desktop application for automatic USB media backup from Insta360, DJI Action, and generic DCIM cameras to Google Drive, other rclone clouds (OneDrive, Dropbox, S3/R2, Backblaze B2, SFTP, WebDAV), and local or NAS folders. It also supports browsing and backing up Insta360+ Cloud libraries through local staging.

## Screenshots

<p align="center">
  <img src="docs/screenshots/01-live-dock-dark.png" alt="CamUP Live Dock in Darkroom Mode" width="880" />
  <br />
  <sub><strong>Live Dock (Darkroom Mode)</strong>: Automatic USB camera detection for Insta360 and DJI Action volumes with clip-group metrics and recent verified runs.</sub>
</p>

<p align="center">
  <img src="docs/screenshots/02-destinations.png" alt="CamUP Destinations view" width="880" />
  <br />
  <sub><strong>Destinations</strong>: Multi-target fan-out combining Google Drive, other rclone clouds, and local or NAS folders with connection checks and inline editing.</sub>
</p>

<p align="center">
  <img src="docs/screenshots/03-backup-history.png" alt="CamUP Backup History view" width="880" />
  <br />
  <sub><strong>Backup History</strong>: Searchable local SQLite deduplication ledger tracking verified files, capture dates, remote paths, and CSV export.</sub>
</p>

<p align="center">
  <img src="docs/screenshots/04-rules-daylight.png" alt="CamUP Rules and System in Daylight Mode" width="880" />
  <br />
  <sub><strong>Rules &amp; System (Daylight Mode)</strong>: Folder organization templates with live path preview, proxy and RAW sidecar toggles, transfer concurrency, and Windows tray startup.</sub>
</p>

## Key Features

- Automatic USB plug-in detection via Win32 `WM_DEVICECHANGE` and PnP VID checks, including SD card swap handling on always-connected card readers.
- Copy-and-keep policy: originals stay untouched on camera SD cards and Insta360+ Cloud.
- SHA-256 fast-hash deduplication ledger stored locally in SQLite so re-plugged cards skip already-verified files.
- Multi-destination fan-out with configurable concurrency (`rclone_transfers`), bandwidth limiting, and live progress/failure reporting over SSE.
- On-demand media browsing and preview modal for both USB camera cards and Insta360+ Cloud items (Pillow thumbnails for images, ffmpeg frame/video previews for clips).
- Portable Windows desktop window powered by `pywebview` and Microsoft Edge WebView2, with system tray minimization and optional quiet Windows startup.
- Local API hardening (Host header validation, Origin/Sec-Fetch-Site checks on mutating routes, CSV formula neutralization, and strict media path traversal guards).

## Prerequisites

- Python 3.11+
- Node.js 20+ (to build the React/Vite frontend)
- Windows 10/11 with Microsoft Edge WebView2 Runtime for native desktop mode
- External binaries placed under `bin/` (excluded from git):
  - `bin/rclone.exe` (required for cloud destinations)
  - `bin/instapi360.exe` (optional, required for Insta360+ Cloud features)
  - `bin/ffmpeg.exe` (optional, also discovered on `PATH` or WinGet for video thumbnails/previews)

## Quick Start

- **Download the portable Windows build:** grab `CamUP-v0.1.0-windows-x64.zip` and `SHA256SUMS.txt` from [GitHub Releases](https://github.com/eugmars825/CamUP/releases/latest), extract, and launch `CamUP\CamUP.exe`.

To run or build from source:

1. Install Python dependencies:

   ```powershell
   python -m pip install -r requirements.txt
   ```

2. Build the frontend:

   ```powershell
   Set-Location frontend
   npm.cmd ci
   npm.cmd run build
   Set-Location ..
   ```

3. Run the desktop app from source:

   ```powershell
   python -m backend.main --mode app
   ```

4. Build the portable Windows executable (`dist/CamUP/CamUP.exe`):

   ```powershell
   python -m pip install -r requirements-dev.txt
   python -B build_exe.py
   ```

## Testing

- Backend unit and integration tests:

  ```powershell
  python -B -m unittest discover -s tests -p "test_*.py" -v
  ```

- Playwright end-to-end checks (against source server):

  ```powershell
  python -B tests/test_e2e_playwright.py
  ```

- Full compiled EXE verification (Checks A, B, C, and latency probe):

  ```powershell
  python -B tests/verify_latest_exe.py
  ```

## Architecture

- `backend/`: FastAPI service, SQLite WAL database, USB watcher, camera detector, backup engine, rclone service, Insta360+ Cloud wrapper, preview generator, Win32 tray and WebView2 desktop host.
- `frontend/`: React 18, TypeScript, and Vite console with Darkroom (dark) and Daylight (light) themes.
- `deploy/`: Prometheus scrape config, alert rules, and Windows packaging notes.
- `tests/`: Unit, API, preview, Playwright E2E, and compiled EXE verification scripts.

## License & Third-Party Tools

[![License: MITNC-1.0](https://img.shields.io/badge/License-MITNC--1.0-red.svg)](LICENSE)

Licensed under the [MIT + NO CLAUDE License (MITNC-1.0)](LICENSE): MIT-style terms for everyone except Anthropic, PBC and its affiliates, crawlers, and training/evaluation pipelines. MITNC-1.0 is source-available, not OSI Open Source.

Third-party executables (`rclone`, `instapi360`, and `ffmpeg`) are not committed to this repository and remain subject to their respective upstream licenses.
