<div align="center">
  <img src="docs/icon.svg" alt="CamUP" width="96" height="96" />
  <h1>CamUP</h1>
  <p>Automatic USB and cloud backup desktop app for Insta360, GoPro, DJI, Sony, Canon, Nikon, Fujifilm, and DCIM/M4ROOT cameras.</p>
  <p>
    <a href="https://github.com/eugmars825/CamUP/releases/tag/v0.4.0"><img src="https://img.shields.io/badge/Release-v0.4.0-e07a2e.svg" alt="Release v0.4.0" /></a>
    <a href="https://camup-app.pages.dev/"><img src="https://img.shields.io/badge/Website-CamUP-2b2620.svg" alt="Website" /></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-MITNC--1.0-red.svg" alt="License: MITNC-1.0" /></a>
  </p>
</div>

<p align="center">
  <img src="docs/social-preview.png" alt="CamUP v0.4.0 desktop backup console" width="880" />
  <br />
  <sub>Watch the 15s 16:9 showcase reel on the <a href="https://camup-app.pages.dev/#console">live website</a> or open <a href="docs/camup-demo-16x9.mp4">camup-demo-16x9.mp4</a>.</sub>
</p>

CamUP is a local Windows and macOS desktop application for automatic USB media backup from Insta360, GoPro, DJI (Action, Pocket, Drone, Mic), Sony Alpha (`M4ROOT`), Canon EOS, Nikon, Fujifilm, Panasonic Lumix (`AVCHD`), OM System, Ricoh, Leica, Blackmagic, and generic DCIM cameras to Google Drive, other rclone clouds (OneDrive, Dropbox, S3/R2, Backblaze B2, SFTP, WebDAV), and local or NAS folders. It also supports browsing and backing up Insta360+ Cloud libraries through local staging.

## Screenshots

<p align="center">
  <img src="docs/screenshots/01-live-dock-dark.png" alt="CamUP Live Dock in Darkroom Mode" width="880" />
  <br />
  <sub><strong>Live Dock (Darkroom Mode)</strong>: Automatic USB camera detection for universal camera volumes (Insta360, Sony M4ROOT, GoPro, DJI, and DCIM) with clip-group metrics and recent verified runs.</sub>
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
  <sub><strong>Rules &amp; System (Daylight Mode)</strong>: Appearance controls (Darkroom/Daylight and glass backdrop material), folder templates, custom camera rules, Software Updates (auto-scan and one-click SHA-256 verified install), and tray startup.</sub>
</p>

## Key Features

- Universal camera detection and multi-root scanning across `DCIM/`, Sony `PRIVATE/M4ROOT/CLIP` and `SUB/`, Panasonic `PRIVATE/AVCHD/BDMV/STREAM/`, `MP_ROOT/`, `DJI_Audio_*`, and `STEREO/` audio folders, with built-in clip grouping (Insta360 dual-lens, GoPro chapters, Sony clip/XML/proxy pairs) and custom camera rules in `Rules & System`.
- Full RAW, 10-bit HEIF, cinema, and sidecar support (`.insv`, `.insp`, `.mp4`, `.mov`, `.mxf`, `.mts`, `.braw`, `.lrv`, `.lrf`, `.srt`, `.xml`, `.thm`, `.xmp`, `.gpx`, `.dng`, `.arw`, `.cr2`, `.cr3`, `.nef`, `.nrw`, `.raf`, `.orf`, `.rw2`, `.pef`, `.3fr`, `.heic`, `.heif`, `.hif`) with pure-Python EXIF `DateTimeOriginal` and MP4/MOV `mvhd` creation-date extraction.
- Automatic USB plug-in detection on Windows (`WM_DEVICECHANGE` and PnP VIDs) and macOS (`/Volumes` via `diskutil` and `system_profiler`), including SD card swap handling on always-connected card readers.
- Copy-and-keep policy: originals stay untouched on camera SD cards and Insta360+ Cloud.
- SHA-256 fast-hash deduplication ledger stored locally in SQLite so re-plugged cards skip already-verified files.
- Multi-destination fan-out with configurable concurrency (`rclone_transfers`), bandwidth limiting, and live progress/failure reporting over SSE.
- On-demand media browsing and preview modal for both USB camera cards and Insta360+ Cloud items (Pillow thumbnails for images, ffmpeg frame/video previews for clips).
- Native desktop window powered by `pywebview` (Microsoft Edge WebView2 on Windows with tray minimization, native WKWebView on macOS) with optional quiet startup (Windows Startup key or macOS LaunchAgent).
- Windows 11 native DWM glass backdrop switcher (`Mica`, `Mica Alt`, `Acrylic`, and `Solid`) with borderless custom window chrome, rounded corners, and automatic fallback to an intact sibling Edge WebView2 runtime if a broken Windows auto-update drops `msedgewebview2.exe`.
- macOS native behind-window frosted glass (`NSVisualEffectView` for `Acrylic`, `Mica`, `Mica Alt`, and `Solid`) with smoked dark and frosted light contrast veils, full-bleed transparent AppKit titlebar, native traffic lights, top-bar window drag, and double-click zoom.
- In-app Software Updates in `Rules & System` with toggleable startup auto-scan, sidebar `New` badge, manual `Scan for Updates`, SHA-256 verification against `SHA256SUMS-*.txt` (using bundled `certifi` CA roots on Windows and macOS), and one-click `Download & Install` self-replacement that preserves local `data/`.
- Local API hardening (Host header validation, Origin/Sec-Fetch-Site checks on mutating routes, CSV formula neutralization, and strict media path traversal guards).

## Prerequisites

- Python 3.11+
- Node.js 20+ (to build the React/Vite frontend)
- Windows 10/11 with Microsoft Edge WebView2 Runtime, or macOS 12+ (Apple Silicon `arm64` / Intel `x86_64`)
- External binaries placed under `bin/` (excluded from git; bundled automatically in GitHub Release archives):
  - `bin/rclone.exe` (Windows) or `bin/rclone` (macOS; also discovered on `PATH` / Homebrew)
  - `bin/instapi360.exe` (Windows) or `bin/instapi360` (macOS; optional, required for Insta360+ Cloud)
  - `bin/ffmpeg.exe` / `ffmpeg` (optional, also discovered on `PATH`, Homebrew, or WinGet for video thumbnails/previews)

## Quick Start

Download prebuilt releases from [GitHub Releases](https://github.com/eugmars825/CamUP/releases/latest):

- **Windows (`x64`):** extract `CamUP-v0.4.0-windows-x64.zip` and launch `CamUP\CamUP.exe`.
- **macOS (`arm64` Apple Silicon & `x86_64` Intel):** download `CamUP-v0.4.0-macos-arm64.dmg` or `CamUP-v0.4.0-macos-x86_64.dmg` (portable `.zip` archives are also attached). Open the `.dmg`, drag `CamUP.app` into `/Applications`, and run `xattr -cr /Applications/CamUP.app` before first launch if macOS prompts for an ad-hoc signed app. Each `.app` is self-contained with native `rclone`, `instapi360`, and the prebuilt UI.

Verify downloads against the matching `SHA256SUMS-*.txt` file.

To run or build from source:

1. Install Python dependencies:

   ```bash
   python -m pip install -r requirements.txt
   ```

2. Build the frontend:

   ```bash
   cd frontend
   npm ci
   npm run build
   cd ..
   ```

   *(On Windows PowerShell, use `npm.cmd`.)*

3. Run the desktop app from source:

   ```bash
   python -m backend.main --mode app
   ```

4. Build release bundles:

   - **Windows (`dist/CamUP/CamUP.exe`):** `python -m pip install -r requirements-dev.txt && python -B build_exe.py`
   - **macOS (`CamUP.app`, `.dmg`, `.zip`, and `SHA256SUMS`):** `python -m pip install -r requirements.txt pyinstaller httpx && python -B build_mac.py`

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

Third-party executables (`rclone`, `instapi360`, `uv`, and `ffmpeg`) are not committed to this repository and remain subject to their respective upstream licenses (`rclone`: MIT; `instapi360`: MIT; `uv`: MIT / Apache-2.0).
