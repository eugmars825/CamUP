"""Insta360+ Cloud wrapper over bin/instapi360.exe using rolling clip-by-clip transfer."""

from __future__ import annotations

import base64
import binascii
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

from .backup_engine import EventBroker, MetricsStore
from .config import INSTAPI_BIN, get_previews_dir, get_staging_dir, get_staging_free_bytes
from .database import Database, utc_now_iso
from .preview_service import (
    PREVIEWABLE_IMAGE_EXTS,
    classify_media_type,
    generate_image_preview,
    generate_image_thumbnail,
    generate_video_thumbnail,
    prepare_playable_video,
    prune_preview_cache,
)
from .rclone_service import RcloneService, is_upload_limit_error, join_remote_target

MEDIA_LINE_RE = re.compile(r"^(\S+)\s+(\d+(?:\.\d+)?\s+(?:B|KB|MB|GB|TB))\s+(\d+)\s+part\(s\)\s+(.*)$")
PART_LINE_RE = re.compile(r"^([^\t]+)\t(\d+)\t([^\t]+)$")
HEX_MD5_RE = re.compile(r"^[0-9a-fA-F]{32}$")
CAPTURE_DATE_RE = re.compile(r"(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])")


def _creation_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _safe_name(name: str) -> str:
    safe = re.sub(r"[^\w.-]", "_", name)
    return f"_{safe}" if re.fullmatch(r"\.*", safe) else safe


def _human_size_to_bytes(size_text: str) -> int:
    match = re.match(r"^(\d+(?:\.\d+)?)\s+(B|KB|MB|GB|TB)$", size_text.strip())
    if not match:
        return 0
    val = float(match.group(1))
    mult = {"B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3, "TB": 1024**4}[match.group(2)]
    return int(round(val * mult))


def normalize_md5_hex(raw: str | None) -> str | None:
    """Normalize either 32-char hex MD5 or 16-byte Base64 MD5 into lowercase hex."""
    if not raw:
        return None
    trimmed = raw.strip()
    if not trimmed or trimmed == "-":
        return None
    if HEX_MD5_RE.match(trimmed):
        return trimmed.lower()
    try:
        decoded = base64.b64decode(trimmed, validate=True)
        if len(decoded) == 16:
            return decoded.hex()
    except (binascii.Error, ValueError):
        return None
    return None


def _extract_capture_date(name: str) -> str:
    match = CAPTURE_DATE_RE.search(name)
    if match:
        return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
    return utc_now_iso()[:10]


def _remote_part_matches(
    remote_index: dict[str, dict[str, Any]],
    rel_path: str,
    expected_size: int,
    expected_md5: str | None,
) -> bool:
    entry = remote_index.get(rel_path)
    if not entry:
        return False
    if int(entry.get("size", -1)) != expected_size:
        return False
    remote_md5 = entry.get("md5")
    if expected_md5 and remote_md5:
        return remote_md5.lower() == expected_md5.lower()
    return True


def _resolve_local_base_dir(dest: dict[str, Any], target_folder: str | None) -> Path:
    if target_folder and target_folder.strip():
        override = Path(target_folder.strip())
        return override if override.is_absolute() else (Path(dest["target_path"]) / override)
    return Path(dest["target_path"])


def _format_dest_uri(dest: dict[str, Any], target_folder: str | None, subpath: str = "") -> str:
    if dest["provider"] == "local":
        base = _resolve_local_base_dir(dest, target_folder)
        return str(base / subpath) if subpath else str(base)
    base_target = target_folder.strip() if (target_folder and target_folder.strip()) else dest["target_path"]
    return join_remote_target(dest.get("remote_name") or "", base_target, subpath)


def find_chromium_executable() -> str | None:
    env_chrome = os.environ.get("CHROME", "").strip()
    if env_chrome and Path(env_chrome).is_file():
        return env_chrome

    if sys.platform == "darwin":
        mac_candidates = [
            Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            Path("/Applications/Chromium.app/Contents/MacOS/Chromium"),
            Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
            Path("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"),
        ]
        for path in mac_candidates:
            if path.is_file():
                return str(path)
        pw_root = Path.home() / "Library" / "Caches" / "ms-playwright"
        if pw_root.is_dir():
            for pw_dir in sorted(
                (p for p in pw_root.iterdir() if p.is_dir() and p.name.startswith("chromium-")),
                key=lambda p: p.name,
                reverse=True,
            ):
                for exe in pw_dir.glob("chrome-mac*/*.app/Contents/MacOS/*"):
                    if exe.is_file():
                        return str(exe)
        return None

    standard_candidates = [
        Path(os.environ.get("ProgramFiles", "")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("ProgramFiles(x86)", "")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
    ]
    for path in standard_candidates:
        if path.is_file():
            return str(path)

    pw_root = Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright"
    if pw_root.is_dir():
        pw_dirs = sorted(
            (p for p in pw_root.iterdir() if p.is_dir() and p.name.startswith("chromium-")),
            key=lambda p: p.name,
            reverse=True,
        )
        for pw_dir in pw_dirs:
            exe = pw_dir / "chrome-win64" / "chrome.exe"
            if exe.is_file():
                return str(exe)

    edge_candidates = [
        Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("ProgramFiles", "")) / "Microsoft/Edge/Application/msedge.exe",
    ]
    for path in edge_candidates:
        if path.is_file():
            return str(path)
    return None


class Insta360CloudService:
    """Downloads Insta360+ Cloud clips to staging, verifies sizes, and moves to target."""

    def __init__(
        self,
        db: Database,
        rclone: RcloneService,
        broker: EventBroker,
        instapi_bin: Path = INSTAPI_BIN,
        metrics: MetricsStore | None = None,
        on_notify: Callable[[str, str], None] | None = None,
    ) -> None:
        self.db = db
        self.rclone = rclone
        self.broker = broker
        self.instapi_bin = instapi_bin
        self.metrics = metrics
        self._on_notify = on_notify
        self._transfer_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._preview_locks_guard = threading.Lock()
        self._preview_locks: dict[str, threading.Lock] = {}
        self._preview_cancels: dict[str, threading.Event] = {}
        self._active_cancel: threading.Event | None = None
        self._active_job_id: str | None = None

    def _get_preview_lock(self, media_id: str) -> threading.Lock:
        with self._preview_locks_guard:
            lock = self._preview_locks.get(media_id)
            if lock is None:
                lock = threading.Lock()
                self._preview_locks[media_id] = lock
            return lock

    def get_cached_thumbnail_path(self, media_id: str) -> Path:
        return get_previews_dir() / f"cloud_{_safe_name(media_id)}_thumb.jpg"

    def get_cached_preview_path(self, media_id: str) -> tuple[Path | None, str | None]:
        safe_id = _safe_name(media_id)
        previews_dir = get_previews_dir()
        img_p = previews_dir / f"cloud_{safe_id}_preview.jpg"
        if img_p.is_file():
            return img_p, "image"
        vid_p = previews_dir / f"cloud_{safe_id}_preview.mp4"
        if vid_p.is_file():
            return vid_p, "video"
        return None, None

    def _notify(self, title: str, body: str) -> None:
        if self._on_notify:
            try:
                self._on_notify(title, body)
            except Exception:
                pass

    def active_job_count(self) -> int:
        with self._state_lock:
            return 1 if self._active_job_id else 0

    def cancel_job(self, job_id: str) -> bool:
        with self._state_lock:
            if self._active_job_id == job_id and self._active_cancel is not None:
                self._active_cancel.set()
                return True
            return False

    def cancel_preview(self, media_id: str) -> bool:
        with self._preview_locks_guard:
            ev = self._preview_cancels.get(media_id)
            if ev is not None:
                ev.set()
                return True
            return False

    def cancel_all(self) -> None:
        with self._state_lock:
            if self._active_cancel is not None:
                self._active_cancel.set()
        with self._preview_locks_guard:
            for ev in self._preview_cancels.values():
                ev.set()

    def retry_job(self, job_id: str) -> dict[str, Any]:
        prev = self.db.get_job(job_id)
        if not prev:
            raise ValueError("Job not found.")
        if prev.get("source_type") != "insta360_cloud":
            raise ValueError("Job is not an Insta360+ Cloud transfer.")
        source_path = str(prev.get("source_path") or "")
        region = source_path.replace("insta360+://", "").strip("/") or "auto"
        device_label = str(prev.get("device_label") or "")
        target_folder = device_label.split(" -> ", 1)[1].strip() if " -> " in device_label else None
        enabled_dests = [d for d in self.db.list_destinations() if d["enabled"]]
        if not enabled_dests:
            raise ValueError("No enabled backup destination. Add or enable one in Destinations first.")
        dest_id = enabled_dests[0]["id"]
        return self.start_transfer(
            destination_id=dest_id,
            region=region,
            layout="Flat",
            dry_run=False,
            target_folder=target_folder,
        )

    def get_status(self) -> dict[str, Any]:
        available = self.instapi_bin.is_file()
        chrome = find_chromium_executable()
        staging_dir = str(get_staging_dir())
        staging_free = get_staging_free_bytes()
        if not available:
            return {
                "binary_available": False,
                "authenticated": False,
                "account": None,
                "browser_path": chrome,
                "staging_dir": staging_dir,
                "staging_free_bytes": staging_free,
                "message": f"instapi360 binary was not found ({self.instapi_bin}).",
            }
        try:
            proc = subprocess.run(
                [str(self.instapi_bin), "whoami"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
                creationflags=_creation_flags(),
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return {
                    "binary_available": True,
                    "authenticated": True,
                    "account": proc.stdout.strip(),
                    "browser_path": chrome,
                    "staging_dir": staging_dir,
                    "staging_free_bytes": staging_free,
                    "message": "Insta360+ Cloud session is active.",
                }
            return {
                "binary_available": True,
                "authenticated": False,
                "account": None,
                "browser_path": chrome,
                "staging_dir": staging_dir,
                "staging_free_bytes": staging_free,
                "message": (proc.stderr or "Not signed in to Insta360+ Cloud.").strip()[:240],
            }
        except (OSError, subprocess.SubprocessError) as exc:
            return {
                "binary_available": True,
                "authenticated": False,
                "account": None,
                "browser_path": chrome,
                "staging_dir": staging_dir,
                "staging_free_bytes": staging_free,
                "message": str(exc)[:240],
            }

    def start_login(self) -> dict[str, Any]:
        if not self.instapi_bin.is_file():
            raise RuntimeError(f"instapi360 binary was not found ({self.instapi_bin}).")
        chrome = find_chromium_executable()
        if not chrome:
            raise RuntimeError("No Chrome, Chromium, or Edge browser executable found for Insta360+ login.")
        env = dict(os.environ)
        env["CHROME"] = chrome
        chrome_dir = str(Path(chrome).parent)
        existing_path = env.get("PATH", "")
        if chrome_dir.lower() not in existing_path.lower():
            env["PATH"] = f"{chrome_dir}{os.pathsep}{existing_path}" if existing_path else chrome_dir

        def _worker() -> None:
            self.broker.publish("cloud_update", {"stage": "login_started", "message": "Browser opened for Insta360+ sign-in."})
            try:
                proc = subprocess.run(
                    [str(self.instapi_bin), "login"],
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=300,
                    creationflags=_creation_flags(),
                    check=False,
                )
                if proc.returncode == 0:
                    self.broker.publish("cloud_update", {"stage": "login_success", "message": "Insta360+ Cloud connected."})
                else:
                    msg = (proc.stderr or proc.stdout or "Login exited with error.").strip()[:240]
                    self.broker.publish("cloud_update", {"stage": "login_error", "message": msg})
            except (OSError, subprocess.SubprocessError) as exc:
                self.broker.publish("cloud_update", {"stage": "login_error", "message": str(exc)[:240]})

        threading.Thread(target=_worker, daemon=True, name="camup-insta360-login").start()
        return {"started": True, "browser_path": chrome}

    def _list_region(self, region: str) -> tuple[bool, list[dict[str, Any]], str]:
        try:
            proc = subprocess.run(
                [str(self.instapi_bin), "--region", region, "list", "--count", "100", "--all"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=180,
                creationflags=_creation_flags(),
                check=False,
            )
            if proc.returncode != 0:
                return False, [], (proc.stderr or proc.stdout or "Region query failed").strip()[:200]
            clips: list[dict[str, Any]] = []
            for line in proc.stdout.splitlines():
                match = MEDIA_LINE_RE.match(line.strip())
                if match:
                    media_id = match.group(1)
                    name = match.group(4).strip()
                    thumb_exists = self.get_cached_thumbnail_path(media_id).is_file()
                    clips.append(
                        {
                            "media_id": media_id,
                            "size_text": match.group(2),
                            "approx_bytes": _human_size_to_bytes(match.group(2)),
                            "part_count": int(match.group(3)),
                            "name": name,
                            "media_type": classify_media_type(name),
                            "capture_date": _extract_capture_date(name),
                            "has_thumbnail": thumb_exists,
                            "thumbnail_url": f"/api/cloud/insta360/thumbnail/{media_id}" if thumb_exists else None,
                        }
                    )
            return True, clips, ""
        except (OSError, subprocess.SubprocessError) as exc:
            return False, [], str(exc)[:200]

    def list_clips(self, region: str = "auto") -> dict[str, Any]:
        if not self.instapi_bin.is_file():
            return {
                "region": region,
                "clips": [],
                "video_count": 0,
                "image_count": 0,
                "errors": [f"instapi360 binary was not found ({self.instapi_bin})."],
            }
        # Probe sg first for APAC libraries while tolerating older binaries without sg/jp.
        candidates = ["sg", "global", "us", "jp", "cn"] if region == "auto" else [region]
        errors: list[str] = []
        selected_region = region if region != "auto" else "sg"
        for candidate in candidates:
            ok, clips, err = self._list_region(candidate)
            if ok:
                selected_region = candidate
                if clips or region != "auto":
                    video_count = sum(1 for c in clips if c.get("media_type") == "video")
                    image_count = sum(1 for c in clips if c.get("media_type") == "image")
                    return {
                        "region": selected_region,
                        "clips": clips,
                        "video_count": video_count,
                        "image_count": image_count,
                        "errors": errors,
                    }
            elif err:
                errors.append(f"{candidate}: {err}")
        return {
            "region": selected_region,
            "clips": [],
            "video_count": 0,
            "image_count": 0,
            "errors": errors,
        }

    def _resolve_region_for_item(self, media_id: str, region: str) -> tuple[str, list[dict[str, Any]]]:
        candidates = ["sg", "global", "us", "jp", "cn"] if region == "auto" else [region]
        last_err: Exception | None = None
        for candidate in candidates:
            try:
                parts = self._get_parts(candidate, media_id)
                if parts:
                    return candidate, parts
            except Exception as exc:
                last_err = exc
        if last_err:
            raise last_err
        raise RuntimeError(f"No parts returned for media item {media_id}.")

    def get_clip_parts(self, media_id: str, region: str = "auto") -> dict[str, Any]:
        active_region, parts = self._resolve_region_for_item(media_id, region)
        first_name = parts[0]["file_name"] if parts else media_id
        media_type = classify_media_type(first_name)
        thumb_path = self.get_cached_thumbnail_path(media_id)
        preview_path, preview_kind = self.get_cached_preview_path(media_id)
        return {
            "media_id": media_id,
            "region": active_region,
            "media_type": media_type,
            "total_bytes": sum(int(p["size"]) for p in parts),
            "parts": [
                {"file_name": p["file_name"], "size": int(p["size"]), "md5": p["md5"]}
                for p in parts
            ],
            "thumbnail_url": f"/api/cloud/insta360/thumbnail/{media_id}" if thumb_path.is_file() else None,
            "preview_url": f"/api/cloud/insta360/preview-file/{media_id}" if preview_path else None,
            "preview_kind": preview_kind,
        }

    def _pick_preview_part(self, parts: list[dict[str, Any]], local_dir: Path) -> tuple[Path | None, str]:
        def _exists(part: dict[str, Any]) -> bool:
            return (local_dir / part["safe_name"]).is_file()

        for part in parts:
            if Path(part["file_name"]).suffix.lower() in PREVIEWABLE_IMAGE_EXTS and _exists(part):
                return local_dir / part["safe_name"], "image"
        for part in parts:
            if Path(part["file_name"]).suffix.lower() == ".lrv" and _exists(part):
                return local_dir / part["safe_name"], "video"
        for part in parts:
            if Path(part["file_name"]).suffix.lower() in {".mp4", ".mov", ".insv"} and _exists(part):
                return local_dir / part["safe_name"], "video"
        return None, "none"

    def _generate_cached_media_from_dir(self, media_id: str, parts: list[dict[str, Any]], local_dir: Path) -> tuple[bool, bool, str | None]:
        src, kind = self._pick_preview_part(parts, local_dir)
        if src is None:
            return False, False, None
        previews_dir = get_previews_dir()
        safe_id = _safe_name(media_id)
        thumb_path = self.get_cached_thumbnail_path(media_id)
        thumb_ok = thumb_path.is_file()
        preview_ok = False
        if kind == "image":
            preview_path = previews_dir / f"cloud_{safe_id}_preview.jpg"
            if not thumb_ok:
                thumb_ok = generate_image_thumbnail(src, thumb_path)
            preview_ok = preview_path.is_file() or generate_image_preview(src, preview_path)
            prune_preview_cache(previews_dir)
            return thumb_ok, preview_ok, ("image" if preview_ok else None)
        if kind == "video":
            preview_path = previews_dir / f"cloud_{safe_id}_preview.mp4"
            if not thumb_ok:
                thumb_ok = generate_video_thumbnail(src, thumb_path)
            preview_ok = preview_path.is_file() or prepare_playable_video(src, preview_path)
            prune_preview_cache(previews_dir)
            return thumb_ok, preview_ok, ("video" if preview_ok else None)
        return False, False, None

    def generate_preview(self, media_id: str, region: str = "auto") -> dict[str, Any]:
        if not self.instapi_bin.is_file():
            raise RuntimeError(f"instapi360 binary was not found ({self.instapi_bin}).")
        lock = self._get_preview_lock(media_id)
        with lock:
            active_region, parts = self._resolve_region_for_item(media_id, region)
            first_name = parts[0]["file_name"] if parts else media_id
            media_type = classify_media_type(first_name)
            total_bytes = sum(int(p["size"]) for p in parts)
            thumb_path = self.get_cached_thumbnail_path(media_id)
            preview_path, preview_kind = self.get_cached_preview_path(media_id)

            if thumb_path.is_file() and preview_path is not None:
                return {
                    "media_id": media_id,
                    "region": active_region,
                    "media_type": media_type,
                    "total_bytes": total_bytes,
                    "parts": [{"file_name": p["file_name"], "size": int(p["size"]), "md5": p["md5"]} for p in parts],
                    "thumbnail_url": f"/api/cloud/insta360/thumbnail/{media_id}",
                    "preview_url": f"/api/cloud/insta360/preview-file/{media_id}",
                    "preview_kind": preview_kind,
                    "cached": True,
                }

            preview_tmp = get_staging_dir() / "_preview_tmp" / _safe_name(media_id)
            preview_tmp.mkdir(parents=True, exist_ok=True)
            clip_dir = preview_tmp / _safe_name(media_id)
            cancel_ev = threading.Event()
            with self._preview_locks_guard:
                self._preview_cancels[media_id] = cancel_ev
            try:
                ok, msg = self._download_clip_cancellable(active_region, media_id, preview_tmp, cancel_ev, timeout_sec=600.0)
                if not ok:
                    raise RuntimeError(msg)
                thumb_ok, preview_ok, resolved_kind = self._generate_cached_media_from_dir(media_id, parts, clip_dir)
                if not thumb_ok and not preview_ok:
                    raise RuntimeError("Could not extract a viewable preview for this item.")
                return {
                    "media_id": media_id,
                    "region": active_region,
                    "media_type": media_type,
                    "total_bytes": total_bytes,
                    "parts": [{"file_name": p["file_name"], "size": int(p["size"]), "md5": p["md5"]} for p in parts],
                    "thumbnail_url": f"/api/cloud/insta360/thumbnail/{media_id}" if thumb_ok else None,
                    "preview_url": f"/api/cloud/insta360/preview-file/{media_id}" if preview_ok else None,
                    "preview_kind": resolved_kind,
                    "cached": False,
                }
            finally:
                with self._preview_locks_guard:
                    if self._preview_cancels.get(media_id) is cancel_ev:
                        self._preview_cancels.pop(media_id, None)
                shutil.rmtree(preview_tmp, ignore_errors=True)

    def _get_parts(self, region: str, media_id: str) -> list[dict[str, Any]]:
        proc = subprocess.run(
            [str(self.instapi_bin), "--region", region, "parts", media_id],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            creationflags=_creation_flags(),
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout or "parts command failed").strip()[:200])
        parts: list[dict[str, Any]] = []
        for line in proc.stdout.splitlines():
            match = PART_LINE_RE.match(line.strip())
            if match:
                fname = match.group(1)
                parts.append(
                    {
                        "file_name": fname,
                        "safe_name": _safe_name(fname),
                        "size": int(match.group(2)),
                        "md5": normalize_md5_hex(match.group(3)),
                    }
                )
        return parts

    def _download_clip_cancellable(
        self,
        region: str,
        media_id: str,
        staging_root: Path,
        cancel_ev: threading.Event,
        timeout_sec: float = 3600.0,
    ) -> tuple[bool, str]:
        with tempfile.TemporaryFile(mode="w+b") as err_fh:
            proc = subprocess.Popen(
                [
                    str(self.instapi_bin),
                    "--region",
                    region,
                    "download",
                    media_id,
                    "--out",
                    str(staging_root),
                    "--resume",
                ],
                stdout=subprocess.DEVNULL,
                stderr=err_fh,
                creationflags=_creation_flags(),
            )
            deadline = time.monotonic() + timeout_sec
            try:
                while proc.poll() is None:
                    if cancel_ev.is_set():
                        proc.terminate()
                        try:
                            proc.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                        return False, "Cloud download canceled by user."
                    if time.monotonic() >= deadline:
                        proc.terminate()
                        return False, "Download timed out."
                    time.sleep(0.25)
                if proc.returncode == 0:
                    return True, "OK"
                err_fh.seek(0)
                raw_err = err_fh.read().decode("utf-8", errors="replace").strip()
                return False, (raw_err or f"Download exited with code {proc.returncode}")[:240]
            finally:
                if proc.poll() is None:
                    proc.terminate()

    def start_transfer(
        self,
        destination_id: str | None = None,
        region: str = "auto",
        layout: str = "Flat",
        dry_run: bool = False,
        target_folder: str | None = None,
    ) -> dict[str, Any]:
        destinations = [d for d in self.db.list_destinations() if d["enabled"]]
        dest = self.db.get_destination(destination_id) if destination_id else (destinations[0] if destinations else None)
        if not dest:
            raise ValueError("No backup destination available. Add or enable one in Destinations first.")
        listing = self.list_clips(region)
        clips = listing["clips"]
        active_region = listing["region"]
        effective_target = (target_folder or "").strip() or None
        if dry_run:
            return {
                "dry_run": True,
                "region": active_region,
                "clip_count": len(clips),
                "clips": clips,
                "destination": dest["name"],
                "target_folder": effective_target or dest["target_path"],
            }
        if not self._transfer_lock.acquire(blocking=False):
            raise RuntimeError("An Insta360+ Cloud transfer is already running.")

        total_bytes = sum(int(c["approx_bytes"]) for c in clips)
        label_target = effective_target or dest["target_path"]
        job = self.db.create_job(
            source_type="insta360_cloud",
            camera_type="Insta360_Cloud",
            device_label=f"Insta360+ Cloud ({active_region}) -> {label_target}",
            source_path=f"insta360+://{active_region}",
            volume_serial=f"CLOUD_{active_region.upper()}",
            total_files=len(clips),
            total_bytes=total_bytes,
        )
        cancel_ev = threading.Event()
        with self._state_lock:
            self._active_cancel = cancel_ev
            self._active_job_id = job["id"]
        self.broker.publish("job_update", {"job": job})

        threading.Thread(
            target=self._run_transfer,
            args=(job["id"], active_region, clips, dest, layout, effective_target, cancel_ev),
            daemon=True,
            name=f"camup-cloud-{job['id']}",
        ).start()
        return {"dry_run": False, "job": job, "region": active_region, "clip_count": len(clips)}

    def _run_transfer(
        self,
        job_id: str,
        region: str,
        clips: list[dict[str, Any]],
        dest: dict[str, Any],
        layout: str,
        effective_target: str | None,
        cancel_ev: threading.Event,
    ) -> None:
        staging_root = get_staging_dir()
        settings = self.db.get_settings()
        transfers = int(settings.get("rclone_transfers", 4))
        bwlimit_mbps = int(settings.get("bandwidth_limit_mbps", 0))

        remote_index: dict[str, dict[str, Any]] = {}
        try:
            remote_index = self.rclone.list_remote_index(dest, target_override=effective_target)
        except Exception as exc:
            self.broker.publish(
                "toast",
                {
                    "level": "warning",
                    "title": "Remote snapshot unavailable",
                    "message": f"Proceeding without pre-skip check: {str(exc)[:180]}",
                },
            )

        completed = 0
        skipped = 0
        failed = 0
        bytes_done = 0
        last_err: str | None = None
        hit_upload_limit = False
        claimed_flat_names: dict[str, str] = {}
        dest_display = _format_dest_uri(dest, effective_target)

        try:
            for clip in clips:
                if cancel_ev.is_set():
                    break
                media_id = clip["media_id"]
                clip_name = clip.get("name") or media_id
                safe_id = _safe_name(media_id)
                local_clip_dir = staging_root / safe_id
                capture_date = _extract_capture_date(clip_name)

                try:
                    parts = self._get_parts(region, media_id)
                    if not parts:
                        raise RuntimeError("No downloadable parts returned.")
                except Exception as exc:
                    failed += 1
                    last_err = str(exc)[:260]
                    self.db.create_backup_item(
                        job_id=job_id,
                        destination_id=dest["id"],
                        destination_name=dest["name"],
                        camera_type="Insta360_Cloud",
                        source_path=f"insta360+://{region}/{media_id}",
                        relative_path=media_id,
                        file_name=clip_name,
                        capture_date=capture_date,
                        file_size=int(clip.get("approx_bytes", 0)),
                        mtime_ns=0,
                        fast_hash=f"cloud:{media_id}:parts_error",
                        remote_path=dest_display,
                        status="failed",
                        bytes_transferred=0,
                        error_message=last_err,
                    )
                    updated = self.db.update_job(job_id, failed_files=failed, error_message=last_err)
                    if updated:
                        self.broker.publish("job_update", {"job": updated})
                    continue

                clip_bytes = sum(int(p["size"]) for p in parts)

                # Skip clips where every part already matches in the destination.
                all_in_flat = all(
                    _remote_part_matches(remote_index, p["safe_name"], p["size"], p["md5"]) for p in parts
                )
                all_in_sub = all(
                    _remote_part_matches(remote_index, f"{safe_id}/{p['safe_name']}", p["size"], p["md5"])
                    for p in parts
                )
                if all_in_flat or all_in_sub:
                    existing_sub = "" if all_in_flat else safe_id
                    if all_in_flat:
                        for p in parts:
                            claimed_flat_names[p["safe_name"]] = media_id
                    last_item_id = 0
                    for p in parts:
                        remote_uri = _format_dest_uri(dest, effective_target, f"{existing_sub}/{p['safe_name']}".strip("/"))
                        fast_hash = p["md5"] or f"cloud:{media_id}:{p['safe_name']}:{p['size']}"
                        last_item_id = self.db.create_backup_item(
                            job_id=job_id,
                            destination_id=dest["id"],
                            destination_name=dest["name"],
                            camera_type="Insta360_Cloud",
                            source_path=f"insta360+://{region}/{media_id}/{p['file_name']}",
                            relative_path=f"{media_id}/{p['file_name']}",
                            file_name=p["file_name"],
                            capture_date=capture_date,
                            file_size=p["size"],
                            mtime_ns=0,
                            fast_hash=fast_hash,
                            remote_path=remote_uri,
                            status="skipped",
                            bytes_transferred=0,
                            error_message="Already verified in destination",
                        )
                    skipped += 1
                    bytes_done += clip_bytes
                    updated = self.db.update_job(
                        job_id,
                        skipped_files=skipped,
                        transferred_bytes=bytes_done,
                        speed_bps=0.0,
                    )
                    self.broker.publish(
                        "item_progress",
                        {
                            "job_id": job_id,
                            "item_id": last_item_id,
                            "file_name": clip_name,
                            "destination": dest_display,
                            "status": "skipped",
                            "bytes_done": clip_bytes,
                            "total_bytes": clip_bytes,
                            "speed_bps": 0.0,
                        },
                    )
                    if updated:
                        self.broker.publish("job_update", {"job": updated})
                    continue

                # Determine destination subpath (collision-safe fallback in Flat mode).
                subpath = ""
                if layout == "ByMediaId":
                    subpath = safe_id
                else:
                    has_collision = False
                    for p in parts:
                        if claimed_flat_names.get(p["safe_name"]) not in (None, media_id):
                            has_collision = True
                            break
                        if p["safe_name"] in remote_index and not _remote_part_matches(
                            remote_index, p["safe_name"], p["size"], p["md5"]
                        ):
                            has_collision = True
                            break
                    if has_collision:
                        subpath = safe_id

                # Download clip with up to 2 attempts and exact size verification.
                download_ok = False
                dl_err = ""
                for _attempt in range(2):
                    if cancel_ev.is_set():
                        dl_err = "Cloud download canceled by user."
                        break
                    self.broker.publish(
                        "item_progress",
                        {
                            "job_id": job_id,
                            "item_id": 0,
                            "file_name": clip_name,
                            "destination": dest_display,
                            "status": "downloading",
                            "bytes_done": 0,
                            "total_bytes": clip_bytes,
                            "speed_bps": 0.0,
                        },
                    )
                    ok, msg = self._download_clip_cancellable(region, media_id, staging_root, cancel_ev)
                    if not ok:
                        dl_err = msg
                        if cancel_ev.is_set():
                            break
                        continue
                    all_valid = True
                    for part in parts:
                        fp = local_clip_dir / part["safe_name"]
                        if not fp.is_file() or fp.stat().st_size != part["size"]:
                            all_valid = False
                            dl_err = f"Part verification failed for {part['safe_name']}"
                            break
                    if all_valid:
                        download_ok = True
                        break

                if cancel_ev.is_set():
                    break

                if not download_ok:
                    failed += 1
                    last_err = dl_err or "Download failed"
                    self.db.create_backup_item(
                        job_id=job_id,
                        destination_id=dest["id"],
                        destination_name=dest["name"],
                        camera_type="Insta360_Cloud",
                        source_path=f"insta360+://{region}/{media_id}",
                        relative_path=media_id,
                        file_name=clip_name,
                        capture_date=capture_date,
                        file_size=clip_bytes,
                        mtime_ns=0,
                        fast_hash=f"cloud:{media_id}:dl_error",
                        remote_path=_format_dest_uri(dest, effective_target, subpath),
                        status="failed",
                        bytes_transferred=0,
                        error_message=last_err,
                    )
                    updated = self.db.update_job(job_id, failed_files=failed, error_message=last_err)
                    if updated:
                        self.broker.publish("job_update", {"job": updated})
                    continue

                # Cache a small thumbnail while staged files are still on disk, before move/unlink deletes them.
                try:
                    self._generate_cached_media_from_dir(media_id, parts, local_clip_dir)
                except Exception:
                    pass

                # Upload from staging -> destination and remove local staging copy.
                last_emit = [0.0]

                def _upload_progress(done: int, total: int, speed: float) -> None:
                    now = time.monotonic()
                    if (now - last_emit[0]) < 0.4 and done < total:
                        return
                    last_emit[0] = now
                    eff_total = total or clip_bytes
                    self.broker.publish(
                        "item_progress",
                        {
                            "job_id": job_id,
                            "item_id": 0,
                            "file_name": clip_name,
                            "destination": dest_display,
                            "status": "copying",
                            "bytes_done": min(done, eff_total),
                            "total_bytes": eff_total,
                            "speed_bps": speed,
                        },
                    )
                    live = self.db.update_job(
                        job_id,
                        transferred_bytes=bytes_done + min(done, eff_total),
                        speed_bps=speed,
                    )
                    if live:
                        self.broker.publish("job_update", {"job": live})

                self.broker.publish(
                    "item_progress",
                    {
                        "job_id": job_id,
                        "item_id": 0,
                        "file_name": clip_name,
                        "destination": dest_display,
                        "status": "copying",
                        "bytes_done": 0,
                        "total_bytes": clip_bytes,
                        "speed_bps": 0.0,
                    },
                )

                upload_ok = False
                upload_msg = ""
                if dest["provider"] == "local":
                    try:
                        base_dir = _resolve_local_base_dir(dest, effective_target)
                        target_dir = base_dir / subpath if subpath else base_dir
                        target_dir.mkdir(parents=True, exist_ok=True)
                        for part in parts:
                            if cancel_ev.is_set():
                                raise RuntimeError("Cloud move canceled by user.")
                            src_f = local_clip_dir / part["safe_name"]
                            final_f = target_dir / part["safe_name"]
                            tmp_f = final_f.with_name(f"{final_f.name}.camup.part")
                            shutil.copy2(src_f, tmp_f)
                            if tmp_f.stat().st_size != part["size"]:
                                tmp_f.unlink(missing_ok=True)
                                raise RuntimeError(f"Size mismatch after copy for {part['safe_name']}")
                            os.replace(tmp_f, final_f)
                            src_f.unlink(missing_ok=True)
                        upload_ok = True
                        upload_msg = "OK"
                    except Exception as exc:
                        upload_ok = False
                        upload_msg = str(exc)[:260]
                else:
                    upload_ok, upload_msg = self.rclone.move_dir_rclone(
                        local_clip_dir,
                        dest,
                        subpath,
                        transfers=transfers,
                        cancel_event=cancel_ev,
                        target_override=effective_target,
                        bwlimit_mbps=bwlimit_mbps,
                        on_progress=_upload_progress,
                    )

                if cancel_ev.is_set():
                    break

                if not upload_ok:
                    failed += 1
                    last_err = upload_msg[:260]
                    if is_upload_limit_error(upload_msg):
                        hit_upload_limit = True
                    self.db.create_backup_item(
                        job_id=job_id,
                        destination_id=dest["id"],
                        destination_name=dest["name"],
                        camera_type="Insta360_Cloud",
                        source_path=f"insta360+://{region}/{media_id}",
                        relative_path=media_id,
                        file_name=clip_name,
                        capture_date=capture_date,
                        file_size=clip_bytes,
                        mtime_ns=0,
                        fast_hash=f"cloud:{media_id}:upload_error",
                        remote_path=_format_dest_uri(dest, effective_target, subpath),
                        status="failed",
                        bytes_transferred=0,
                        error_message=last_err,
                    )
                    updated = self.db.update_job(job_id, failed_files=failed, error_message=last_err, speed_bps=0.0)
                    if updated:
                        self.broker.publish("job_update", {"job": updated})
                    if hit_upload_limit:
                        self.broker.publish(
                            "toast",
                            {
                                "level": "warning",
                                "title": "Google Drive daily limit reached",
                                "message": "Stopped cleanly. Run the transfer again after the quota resets to resume.",
                            },
                        )
                        break
                    continue

                shutil.rmtree(local_clip_dir, ignore_errors=True)
                last_item_id = 0
                for p in parts:
                    rel_key = f"{subpath}/{p['safe_name']}".strip("/")
                    remote_index[rel_key] = {"size": p["size"], "md5": p["md5"]}
                    if not subpath:
                        claimed_flat_names[p["safe_name"]] = media_id
                    remote_uri = _format_dest_uri(dest, effective_target, rel_key)
                    fast_hash = p["md5"] or f"cloud:{media_id}:{p['safe_name']}:{p['size']}"
                    last_item_id = self.db.create_backup_item(
                        job_id=job_id,
                        destination_id=dest["id"],
                        destination_name=dest["name"],
                        camera_type="Insta360_Cloud",
                        source_path=f"insta360+://{region}/{media_id}/{p['file_name']}",
                        relative_path=f"{media_id}/{p['file_name']}",
                        file_name=p["file_name"],
                        capture_date=capture_date,
                        file_size=p["size"],
                        mtime_ns=0,
                        fast_hash=fast_hash,
                        remote_path=remote_uri,
                        status="verified",
                        bytes_transferred=p["size"],
                        error_message=None,
                    )
                    self.db.record_verified(
                        volume_serial=f"CLOUD_{region.upper()}",
                        relative_path=f"{media_id}/{p['file_name']}",
                        file_size=p["size"],
                        mtime_ns=0,
                        fast_hash=fast_hash,
                        destination_id=dest["id"],
                        remote_path=remote_uri,
                        camera_type="Insta360_Cloud",
                        file_name=p["file_name"],
                        capture_date=capture_date,
                    )
                    if self.metrics:
                        self.metrics.record_file_success(p["size"])

                completed += 1
                bytes_done += clip_bytes
                updated = self.db.update_job(
                    job_id,
                    completed_files=completed,
                    transferred_bytes=bytes_done,
                    speed_bps=0.0,
                )
                self.broker.publish(
                    "item_progress",
                    {
                        "job_id": job_id,
                        "item_id": last_item_id,
                        "file_name": clip_name,
                        "destination": dest_display,
                        "status": "verified",
                        "bytes_done": clip_bytes,
                        "total_bytes": clip_bytes,
                        "speed_bps": 0.0,
                    },
                )
                if updated:
                    self.broker.publish("job_update", {"job": updated})

            if cancel_ev.is_set():
                status = "canceled"
            elif hit_upload_limit:
                status = "completed_with_errors"
            elif failed > 0 and completed == 0 and skipped == 0:
                status = "failed"
                if self.metrics:
                    self.metrics.record_job_failure()
            elif failed > 0:
                status = "completed_with_errors"
            else:
                status = "completed"

            final_job = self.db.update_job(
                job_id,
                status=status,
                completed_files=completed,
                skipped_files=skipped,
                failed_files=failed,
                transferred_bytes=bytes_done,
                speed_bps=0.0,
                finished_at=utc_now_iso(),
                error_message=last_err,
            )
            if final_job:
                self.broker.publish("job_update", {"job": final_job})
                level = (
                    "error"
                    if status == "failed"
                    else ("warning" if status in {"completed_with_errors", "canceled"} else "success")
                )
                summary = f"{completed} moved, {skipped} skipped, {failed} failed."
                self.broker.publish(
                    "toast",
                    {
                        "level": level,
                        "title": f"Insta360+ Cloud backup {status.replace('_', ' ')}",
                        "message": summary,
                    },
                )
                self._notify(f"CamUP: Insta360+ Cloud {status.replace('_', ' ')}", summary)
        finally:
            with self._state_lock:
                self._active_cancel = None
                self._active_job_id = None
            self._transfer_lock.release()
