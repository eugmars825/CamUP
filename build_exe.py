"""Build the portable Windows CamUP.exe native desktop app bundle via PyInstaller."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from backend.tray import ensure_tray_icon

ROOT_DIR = Path(__file__).resolve().parent
FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"
BIN_DIR = ROOT_DIR / "bin"
ASSETS_DIR = ROOT_DIR / "build_assets"
ICON_PATH = ASSETS_DIR / "camup.ico"
OUT_DIR = ROOT_DIR / "dist" / "CamUP"

COLLECT_ALL = ["webview", "pythonnet", "clr_loader", "certifi"]

HIDDEN_IMPORTS = [
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "win32gui",
    "win32con",
    "win32api",
    "win32file",
    "win32com.client",
    "pythoncom",
    "pywintypes",
    "PIL.Image",
    "PIL.ImageDraw",
    "PIL.ImageOps",
    "PIL.IcoImagePlugin",
    "clr",
    "webview",
    "webview.platforms.winforms",
    "webview.platforms.edgechromium",
    "backend.desktop",
    "backend.preview_service",
    "certifi",
]


def main() -> int:
    for required in (
        FRONTEND_DIST / "index.html",
        BIN_DIR / "rclone.exe",
        BIN_DIR / "instapi360.exe",
    ):
        if not required.is_file():
            raise FileNotFoundError(f"Missing required build input: {required}")

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    if ICON_PATH.exists():
        ICON_PATH.unlink()
    ensure_tray_icon(ICON_PATH)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--noconsole",
        "--name",
        "CamUP",
        "--icon",
        str(ICON_PATH),
        "--add-data",
        f"{FRONTEND_DIST};frontend/dist",
    ]
    for pkg in COLLECT_ALL:
        cmd.extend(["--collect-all", pkg])
    for mod in HIDDEN_IMPORTS:
        cmd.extend(["--hidden-import", mod])
    cmd.append(str(ROOT_DIR / "camup_entry.py"))

    proc = subprocess.run(cmd, cwd=str(ROOT_DIR), check=False)
    if proc.returncode != 0:
        return proc.returncode

    dist_bin = OUT_DIR / "bin"
    dist_bin.mkdir(parents=True, exist_ok=True)
    for binary in ("rclone.exe", "instapi360.exe"):
        shutil.copy2(BIN_DIR / binary, dist_bin / binary)

    exe_path = OUT_DIR / "CamUP.exe"
    if not exe_path.is_file():
        raise RuntimeError(f"Expected executable not found: {exe_path}")
    print(f"Built native desktop bundle: {exe_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
