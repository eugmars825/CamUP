"""In-app software update checker, SHA-256 verifier, and one-click installer for CamUP."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from .config import IS_FROZEN, get_data_dir
from .database import Database, utc_now_iso

GITHUB_REPO = "eugmars825/CamUP"
LATEST_RELEASE_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
ALLOWED_DOWNLOAD_HOSTS = {
    "github.com",
    "api.github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
}
_CHECKSUM_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?(.+)$")
_ACTIVE_STATES = {"checking", "downloading", "verifying", "installing"}


def parse_semver(raw: str) -> tuple[int, int, int]:
    """Parse a version tag like 'v0.4.0' into a 3-integer comparison tuple."""
    cleaned = str(raw or "").strip().lstrip("vV")
    nums = [int(n) for n in re.findall(r"\d+", cleaned)[:3]]
    while len(nums) < 3:
        nums.append(0)
    return (nums[0], nums[1], nums[2])


def is_newer_version(latest: str, current: str) -> bool:
    """Return True when latest is strictly newer than current."""
    return parse_semver(latest) > parse_semver(current)


def validate_download_url(url: str) -> None:
    """Enforce HTTPS and GitHub release hosts for the CamUP repository."""
    parsed = urlparse(str(url or "").strip())
    if parsed.scheme.lower() != "https":
        raise ValueError(f"Update URL must use HTTPS: {url}")
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_DOWNLOAD_HOSTS:
        raise ValueError(f"Disallowed update host: {host}")
    if host == "github.com" and not parsed.path.startswith(f"/{GITHUB_REPO}/"):
        raise ValueError(f"Update URL must target {GITHUB_REPO}: {url}")
    if host == "api.github.com" and not parsed.path.startswith(f"/repos/{GITHUB_REPO}/"):
        raise ValueError(f"Update API URL must target {GITHUB_REPO}: {url}")


def normalize_arch(machine: str) -> str:
    """Normalize platform.machine() values to 'arm64' or 'x86_64'."""
    val = str(machine or "").strip().lower()
    if val in {"arm64", "aarch64"}:
        return "arm64"
    if val in {"x86_64", "amd64", "x64"}:
        return "x86_64"
    return val


def select_release_assets(
    assets: list[dict[str, Any]],
    platform_name: str,
    machine_arch: str,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Select the matching installer asset and SHA256SUMS file for a platform."""
    if platform_name == "win32":
        installer = next(
            (a for a in assets if str(a.get("name", "")).endswith("-windows-x64.zip")),
            None,
        )
        checksum = next(
            (a for a in assets if str(a.get("name", "")) == "SHA256SUMS-windows-x64.txt"),
            None,
        )
        return installer, checksum

    if platform_name == "darwin":
        arch = normalize_arch(machine_arch)
        dmg = next(
            (a for a in assets if str(a.get("name", "")).endswith(f"-macos-{arch}.dmg")),
            None,
        )
        zip_asset = next(
            (a for a in assets if str(a.get("name", "")).endswith(f"-macos-{arch}.zip")),
            None,
        )
        checksum = next(
            (a for a in assets if str(a.get("name", "")) == f"SHA256SUMS-macos-{arch}.txt"),
            None,
        )
        return dmg or zip_asset, checksum

    return None, None


def parse_sha256sums(text: str, filename: str) -> str | None:
    """Extract the expected lowercase SHA-256 hex digest for filename."""
    target = str(filename or "").strip()
    for line in str(text or "").splitlines():
        match = _CHECKSUM_LINE_RE.match(line.strip())
        if match and match.group(2).strip() == target:
            return match.group(1).lower()
    return None


def verify_file_sha256(path: Path, expected_hex: str) -> str:
    """Compute streaming SHA-256 and raise ValueError on mismatch."""
    expected = str(expected_hex or "").strip().lower()
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1024 * 1024):
            digest.update(chunk)
    actual = digest.hexdigest().lower()
    if actual != expected:
        raise ValueError(f"SHA-256 mismatch for {path.name}: expected {expected}, got {actual}")
    return actual


def safe_extract_zip(zip_path: Path, dest_dir: Path) -> None:
    """Extract a zip archive while rejecting path traversal members."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    root_resolved = dest_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            member_path = (dest_dir / member.filename).resolve()
            try:
                member_path.relative_to(root_resolved)
            except ValueError as exc:
                raise ValueError(f"Unsafe zip path rejected: {member.filename}") from exc
        zf.extractall(dest_dir)


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _sh_quote(value: str) -> str:
    return "'" + value.replace("'", "'\\''") + "'"


def build_windows_updater_script(
    pid: int,
    extracted_app_dir: Path,
    target_app_dir: Path,
    exe_name: str = "CamUP.exe",
) -> str:
    """Build a PowerShell script that replaces the frozen app while preserving data/."""
    src_q = _ps_quote(str(extracted_app_dir))
    dst_q = _ps_quote(str(target_app_dir))
    exe_path_q = _ps_quote(str(target_app_dir / exe_name))
    extract_root_q = _ps_quote(str(extracted_app_dir.parent))
    script = f"""$ErrorActionPreference = 'Stop'
$targetPid = {int(pid)}
$srcDir = {src_q}
$dstDir = {dst_q}
$exePath = {exe_path_q}
$extractRoot = {extract_root_q}

for ($i = 0; $i -lt 60; $i++) {{
  if (-not (Get-Process -Id $targetPid -ErrorAction SilentlyContinue)) {{
    break
  }}
  Start-Sleep -Milliseconds 500
}}

if (-not (Test-Path $dstDir)) {{
  New-Item -ItemType Directory -Path $dstDir -Force | Out-Null
}}

Get-ChildItem -Path $srcDir -Force | ForEach-Object {{
  if ($_.Name.ToLowerInvariant() -eq 'data') {{
    return
  }}
  $destItem = Join-Path $dstDir $_.Name
  if ($_.PSIsContainer) {{
    if (Test-Path $destItem) {{
      Remove-Item -Path $destItem -Recurse -Force
    }}
    Copy-Item -Path $_.FullName -Destination $destItem -Recurse -Force
  }} else {{
    Copy-Item -Path $_.FullName -Destination $destItem -Force
  }}
}}

if (Test-Path $exePath) {{
  Start-Process -FilePath $exePath -ArgumentList '--mode', 'app' -WorkingDirectory $dstDir
}}

if (Test-Path $extractRoot) {{
  Remove-Item -Path $extractRoot -Recurse -Force -ErrorAction SilentlyContinue
}}
"""
    return script


def build_macos_updater_script(
    pid: int,
    installer_path: Path,
    target_app_bundle: Path,
) -> str:
    """Build an LF-only bash script to replace CamUP.app from a DMG or ZIP and relaunch."""
    inst_q = _sh_quote(str(installer_path))
    target_q = _sh_quote(str(target_app_bundle))
    script = f"""#!/bin/bash
set -euo pipefail

TARGET_PID={int(pid)}
INSTALLER={inst_q}
TARGET_APP={target_q}
TMP_DIR="$(mktemp -d)"
MNT_DIR="$TMP_DIR/mnt"
STAGING_APP="${{TARGET_APP}}.new"
BACKUP_APP="${{TARGET_APP}}.bak"

cleanup() {{
  if [ -d "$MNT_DIR" ]; then
    hdiutil detach "$MNT_DIR" -force >/dev/null 2>&1 || true
  fi
  rm -rf "$TMP_DIR" >/dev/null 2>&1 || true
}}
trap cleanup EXIT

for _ in $(seq 1 60); do
  if ! kill -0 "$TARGET_PID" >/dev/null 2>&1; then
    break
  fi
  sleep 0.5
done

SRC_APP=""
case "$INSTALLER" in
  *.dmg)
    mkdir -p "$MNT_DIR"
    hdiutil attach -nobrowse -readonly -mountpoint "$MNT_DIR" "$INSTALLER" >/dev/null
    SRC_APP="$MNT_DIR/CamUP.app"
    ;;
  *.zip)
    mkdir -p "$TMP_DIR/unzipped"
    ditto -x -k "$INSTALLER" "$TMP_DIR/unzipped"
    SRC_APP="$(find "$TMP_DIR/unzipped" -maxdepth 3 -type d -name 'CamUP.app' | sed -n '1p')"
    ;;
esac

if [ -z "$SRC_APP" ] || [ ! -d "$SRC_APP" ]; then
  exit 1
fi

rm -rf "$STAGING_APP" "$BACKUP_APP"
ditto "$SRC_APP" "$STAGING_APP"
if [ -d "$TARGET_APP" ]; then
  mv "$TARGET_APP" "$BACKUP_APP"
fi
mv "$STAGING_APP" "$TARGET_APP"
rm -rf "$BACKUP_APP"
xattr -cr "$TARGET_APP" 2>/dev/null || true
open -a "$TARGET_APP"
"""
    return script.replace("\r\n", "\n").replace("\r", "\n")


class _ValidatingRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_download_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _build_ssl_context() -> ssl.SSLContext:
    """Build an SSLContext backed by certifi's CA bundle when available."""
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except (ImportError, OSError, ssl.SSLError):
        return ssl.create_default_context()


def _open_validated_url(url: str, headers: dict[str, str], timeout: float = 20.0):
    validate_download_url(url)
    https_handler = urllib.request.HTTPSHandler(context=_build_ssl_context())
    opener = urllib.request.build_opener(https_handler, _ValidatingRedirectHandler())
    req = urllib.request.Request(url, headers=headers)
    resp = opener.open(req, timeout=timeout)
    final_url = resp.geturl()
    if final_url:
        validate_download_url(final_url)
    return resp


def _truncate_notes(raw: str, limit: int = 360) -> str:
    text = " ".join(str(raw or "").strip().splitlines()).strip()
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


def _resolve_macos_app_bundle() -> Path:
    exe = Path(sys.executable).resolve()
    for parent in exe.parents:
        if parent.name.endswith(".app"):
            return parent
    return Path("/Applications/CamUP.app")


def _find_extracted_windows_app_dir(extract_root: Path) -> Path:
    direct = extract_root / "CamUP.exe"
    if direct.is_file():
        return extract_root
    matches = sorted(extract_root.rglob("CamUP.exe"))
    if not matches:
        raise RuntimeError("Downloaded update archive does not contain CamUP.exe.")
    return matches[0].parent


class UpdateService:
    """Checks GitHub Releases for newer CamUP builds and handles verified downloads/installs."""

    def __init__(
        self,
        db: Database,
        broker: Any,
        current_version: str,
        get_active_job_count: Callable[[], int],
        on_request_quit: Callable[[], None] | None = None,
        on_notify: Callable[[str, str], None] | None = None,
        api_url: str | None = None,
        platform_name: str | None = None,
        machine_arch: str | None = None,
        is_frozen: bool | None = None,
    ) -> None:
        self._db = db
        self._broker = broker
        self._current_version = str(current_version or "0.0.0").strip().lstrip("vV")
        self._get_active_job_count = get_active_job_count
        self._on_request_quit = on_request_quit
        self._on_notify = on_notify
        self._api_url = api_url or LATEST_RELEASE_API_URL
        self._platform_name = platform_name or sys.platform
        self._machine_arch = machine_arch or platform.machine()
        self._is_frozen = IS_FROZEN if is_frozen is None else bool(is_frozen)
        self._lock = threading.RLock()
        self._worker: threading.Thread | None = None

        if self._platform_name == "win32" and self._is_frozen:
            self._install_mode = "self_replace_win"
        elif self._platform_name == "darwin" and self._is_frozen:
            self._install_mode = "self_replace_mac"
        else:
            self._install_mode = "download_only"

        settings = self._db.get_settings()
        self._state: dict[str, Any] = {
            "current_version": self._current_version,
            "status": "idle",
            "update_available": False,
            "latest_version": None,
            "release_url": None,
            "release_notes": None,
            "published_at": None,
            "asset_name": None,
            "asset_size": 0,
            "asset_url": None,
            "checksum_url": None,
            "bytes_done": 0,
            "total_bytes": 0,
            "percent": 0,
            "sha256_verified": False,
            "downloaded_path": None,
            "install_mode": self._install_mode,
            "last_checked_at": settings.get("last_update_check_at"),
            "error": None,
        }

    def get_status(self) -> dict[str, Any]:
        settings = self._db.get_settings()
        with self._lock:
            snap = dict(self._state)
        snap.pop("asset_url", None)
        snap.pop("checksum_url", None)
        snap["auto_check_updates"] = bool(settings.get("auto_check_updates", True))
        snap["last_checked_at"] = snap.get("last_checked_at") or settings.get("last_update_check_at")
        return snap

    def _publish(self) -> dict[str, Any]:
        snap = self.get_status()
        if self._broker is not None:
            self._broker.publish("update_status", snap)
        return snap

    def _request_headers(self) -> dict[str, str]:
        return {
            "Accept": "application/vnd.github+json",
            "User-Agent": f"CamUP/{self._current_version}",
        }

    def check_for_updates(self, force: bool = True) -> dict[str, Any]:
        with self._lock:
            if self._state["status"] in {"downloading", "verifying", "installing"}:
                return self.get_status()
            self._state["status"] = "checking"
            self._state["error"] = None
        self._publish()

        now = utc_now_iso()
        try:
            with _open_validated_url(self._api_url, self._request_headers(), timeout=15.0) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            with self._lock:
                self._state["status"] = "error"
                self._state["error"] = str(exc)[:240]
                self._state["last_checked_at"] = now
            self._db.update_settings({"last_update_check_at": now})
            return self._publish()

        tag_name = str(payload.get("tag_name") or "").strip()
        latest_ver = tag_name.lstrip("vV") or None
        available = bool(latest_ver and is_newer_version(latest_ver, self._current_version))
        assets = payload.get("assets") if isinstance(payload.get("assets"), list) else []
        installer, checksum = select_release_assets(assets, self._platform_name, self._machine_arch)

        with self._lock:
            self._state.update({
                "status": "available" if available else "up_to_date",
                "update_available": available,
                "latest_version": latest_ver,
                "release_url": payload.get("html_url"),
                "release_notes": _truncate_notes(str(payload.get("body") or "")),
                "published_at": payload.get("published_at"),
                "asset_name": installer.get("name") if installer else None,
                "asset_size": int(installer.get("size") or 0) if installer else 0,
                "asset_url": installer.get("browser_download_url") if installer else None,
                "checksum_url": checksum.get("browser_download_url") if checksum else None,
                "bytes_done": 0,
                "total_bytes": int(installer.get("size") or 0) if installer else 0,
                "percent": 0,
                "sha256_verified": False,
                "downloaded_path": None,
                "last_checked_at": now,
                "error": None,
            })

        self._db.update_settings({"last_update_check_at": now})
        snap = self._publish()
        if available and not force:
            msg = f"CamUP v{latest_ver} is ready to download and install in Rules & System."
            if self._broker is not None:
                self._broker.publish("toast", {"level": "info", "title": "Update available", "message": msg})
            if self._on_notify is not None:
                self._on_notify("CamUP update available", msg)
        return snap

    def start_download_and_install(self, install: bool = True) -> dict[str, Any]:
        with self._lock:
            if self._state["status"] in {"downloading", "verifying", "installing"}:
                raise RuntimeError("An update download or installation is already in progress.")
            if install and self._get_active_job_count() > 0:
                raise RuntimeError("Wait for active backup transfers to finish before installing an update.")
            has_asset = bool(self._state.get("latest_version") and self._state.get("asset_url"))

        if not has_asset:
            self.check_for_updates(force=True)

        with self._lock:
            if self._state["status"] == "error" and not self._state.get("asset_url"):
                raise ValueError(self._state.get("error") or "Could not find a release update.")
            if not self._state.get("asset_url") or not self._state.get("asset_name"):
                raise ValueError("No compatible installer asset is available for this platform.")
            latest_ver = str(self._state["latest_version"])
            asset_name = str(self._state["asset_name"])
            asset_url = str(self._state["asset_url"])
            checksum_url = self._state.get("checksum_url")
            total_bytes = int(self._state.get("asset_size") or 0)
            self._state["status"] = "downloading"
            self._state["bytes_done"] = 0
            self._state["total_bytes"] = total_bytes
            self._state["percent"] = 0
            self._state["sha256_verified"] = False
            self._state["downloaded_path"] = None
            self._state["error"] = None

        validate_download_url(asset_url)
        if checksum_url:
            validate_download_url(str(checksum_url))

        snap = self._publish()
        worker = threading.Thread(
            target=self._run_download_and_install,
            args=(latest_ver, asset_name, asset_url, checksum_url, install),
            daemon=True,
            name="camup-updater",
        )
        self._worker = worker
        worker.start()
        return snap

    def _run_download_and_install(
        self,
        latest_ver: str,
        asset_name: str,
        asset_url: str,
        checksum_url: str | None,
        install: bool,
    ) -> None:
        updates_dir = get_data_dir() / "updates" / latest_ver
        updates_dir.mkdir(parents=True, exist_ok=True)
        part_path = updates_dir / f"{asset_name}.part"
        final_path = updates_dir / asset_name
        last_emit = 0.0

        try:
            with _open_validated_url(asset_url, self._request_headers(), timeout=120.0) as resp:
                header_len = resp.headers.get("Content-Length")
                expected_total = int(header_len) if header_len and header_len.isdigit() else 0
                bytes_done = 0
                with part_path.open("wb") as fh:
                    while True:
                        chunk = resp.read(256 * 1024)
                        if not chunk:
                            break
                        fh.write(chunk)
                        bytes_done += len(chunk)
                        now = time.monotonic()
                        if now - last_emit >= 0.15:
                            last_emit = now
                            with self._lock:
                                total = expected_total or self._state["total_bytes"]
                                pct = int(min(100, round((bytes_done / total) * 100))) if total > 0 else 0
                                self._state["bytes_done"] = bytes_done
                                self._state["total_bytes"] = total
                                self._state["percent"] = pct
                            self._publish()

            part_path.replace(final_path)
            with self._lock:
                self._state["status"] = "verifying"
                self._state["bytes_done"] = final_path.stat().st_size
                self._state["total_bytes"] = final_path.stat().st_size
                self._state["percent"] = 100
            self._publish()

            verified = False
            if checksum_url:
                with _open_validated_url(checksum_url, self._request_headers(), timeout=20.0) as resp:
                    sums_text = resp.read().decode("utf-8", errors="replace")
                expected_sha = parse_sha256sums(sums_text, asset_name)
                if not expected_sha:
                    raise ValueError(f"Checksum entry for {asset_name} was not found in SHA256SUMS.")
                verify_file_sha256(final_path, expected_sha)
                verified = True

            with self._lock:
                self._state["sha256_verified"] = verified
                self._state["downloaded_path"] = str(final_path)

            if install and self._install_mode == "self_replace_win":
                extract_root = updates_dir / "extracted"
                if extract_root.exists():
                    import shutil

                    shutil.rmtree(extract_root, ignore_errors=True)
                safe_extract_zip(final_path, extract_root)
                extracted_app_dir = _find_extracted_windows_app_dir(extract_root)
                target_app_dir = Path(sys.executable).resolve().parent
                script_path = updates_dir / "apply_update.ps1"
                script_path.write_text(
                    build_windows_updater_script(os.getpid(), extracted_app_dir, target_app_dir),
                    encoding="utf-8",
                )
                with self._lock:
                    self._state["status"] = "installing"
                self._publish()
                flags = (
                    getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                    | getattr(subprocess, "DETACHED_PROCESS", 0)
                    | getattr(subprocess, "CREATE_NO_WINDOW", 0)
                )
                subprocess.Popen(
                    [
                        "powershell.exe",
                        "-NoProfile",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-File",
                        str(script_path),
                    ],
                    creationflags=flags,
                    close_fds=True,
                )
                if self._on_request_quit is not None:
                    threading.Timer(0.6, self._on_request_quit).start()
                return

            if install and self._install_mode == "self_replace_mac":
                target_bundle = _resolve_macos_app_bundle()
                script_path = updates_dir / "apply_update.sh"
                script_path.write_text(
                    build_macos_updater_script(os.getpid(), final_path, target_bundle),
                    encoding="utf-8",
                    newline="\n",
                )
                script_path.chmod(0o755)
                with self._lock:
                    self._state["status"] = "installing"
                self._publish()
                subprocess.Popen(
                    ["/bin/bash", str(script_path)],
                    start_new_session=True,
                    close_fds=True,
                )
                if self._on_request_quit is not None:
                    threading.Timer(0.6, self._on_request_quit).start()
                return

            with self._lock:
                self._state["status"] = "downloaded"
            self._publish()
            msg = f"Verified installer saved to {final_path}"
            if self._broker is not None:
                self._broker.publish("toast", {"level": "success", "title": "Update downloaded", "message": msg})
            if self._on_notify is not None:
                self._on_notify("CamUP update downloaded", msg)
        except Exception as exc:
            for candidate in (part_path, final_path):
                if isinstance(exc, ValueError) and "SHA-256 mismatch" in str(exc) and candidate.exists():
                    try:
                        candidate.unlink()
                    except OSError:
                        pass
            if part_path.exists():
                try:
                    part_path.unlink()
                except OSError:
                    pass
            with self._lock:
                self._state["status"] = "error"
                self._state["error"] = str(exc)[:260]
            self._publish()
            if self._broker is not None:
                self._broker.publish(
                    "toast",
                    {"level": "error", "title": "Update failed", "message": str(exc)[:220]},
                )
