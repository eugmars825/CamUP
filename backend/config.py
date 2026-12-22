"""Runtime paths and environment overrides for CamUP (source and frozen exe)."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

IS_FROZEN = bool(getattr(sys, "frozen", False))
APP_DIR = Path(sys.executable).resolve().parent if IS_FROZEN else Path(__file__).resolve().parent.parent
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR)).resolve()
ROOT_DIR = APP_DIR


def _resolve_resource(relative_path: str) -> Path:
    app_candidate = APP_DIR / relative_path
    if app_candidate.exists():
        return app_candidate
    bundle_candidate = BUNDLE_DIR / relative_path
    if bundle_candidate.exists():
        return bundle_candidate
    return app_candidate


BIN_DIR = _resolve_resource("bin")
RCLONE_BIN = _resolve_resource("bin/rclone.exe")
INSTAPI_BIN = _resolve_resource("bin/instapi360.exe")
FRONTEND_DIST = _resolve_resource("frontend/dist")

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = int(os.environ.get("CAMUP_PORT", "8765"))


def _is_dir_writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".camup_write_test"
        probe.write_bytes(b"ok")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def get_data_dir() -> Path:
    override = os.environ.get("CAMUP_DATA_DIR", "").strip()
    if override:
        path = Path(override).resolve()
    elif IS_FROZEN:
        portable_data = APP_DIR / "data"
        if (portable_data / "camup.db").exists() or _is_dir_writable(portable_data):
            path = portable_data
        else:
            local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
            base = Path(local_app_data) if local_app_data else (Path.home() / "AppData" / "Local")
            path = base / "CamUP"
    else:
        path = ROOT_DIR / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_db_path() -> Path:
    return get_data_dir() / "camup.db"


def get_staging_dir() -> Path:
    override = os.environ.get("CAMUP_STAGING_DIR", "").strip()
    path = Path(override).resolve() if override else (get_data_dir() / "staging")
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_staging_free_bytes() -> int | None:
    try:
        return int(shutil.disk_usage(get_staging_dir()).free)
    except OSError:
        return None


def get_previews_dir() -> Path:
    path = get_data_dir() / "previews"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_icon_path() -> Path:
    return get_data_dir() / "camup.ico"


def get_log_path() -> Path:
    return get_data_dir() / "camup.log"


def usb_watcher_disabled() -> bool:
    return os.environ.get("CAMUP_DISABLE_USB_WATCHER", "").strip().lower() in {
        "1",
        "true",
        "yes",
    }
