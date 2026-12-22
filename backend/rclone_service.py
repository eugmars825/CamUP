"""rclone CLI wrapper and atomic verified local file copier."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable

from .config import RCLONE_BIN

REMOTE_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
OAUTH_PROVIDERS = {"drive", "onedrive", "dropbox", "google photos"}
ALLOWED_RCLONE_PROVIDERS = {
    "local",
    "drive",
    "onedrive",
    "dropbox",
    "google photos",
    "s3",
    "b2",
    "sftp",
    "webdav",
    "smb",
    "pcloud",
    "mega",
}
UPLOAD_LIMIT_RE = re.compile(
    r"upload limit|userRateLimitExceeded|quotaExceeded|daily limit|storageQuotaExceeded",
    re.IGNORECASE,
)


def _creation_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def validate_remote_name(name: str) -> str:
    cleaned = name.strip()
    if not REMOTE_NAME_RE.match(cleaned):
        raise ValueError("Remote name must be 1 to 40 letters, digits, underscores, or hyphens.")
    return cleaned


def is_upload_limit_error(message: str) -> bool:
    return bool(UPLOAD_LIMIT_RE.search(message or ""))


def join_remote_target(remote_name: str, target_path: str, rel_subpath: str = "") -> str:
    base = target_path.strip().strip("/\\").replace("\\", "/")
    rel = rel_subpath.strip().strip("/\\").replace("\\", "/")
    parts = [p for p in (base, rel) if p]
    return f"{remote_name}:{'/'.join(parts)}"


class RcloneService:
    """Thin subprocess wrapper around bin/rclone.exe with shell=False everywhere."""

    def __init__(self, rclone_bin: Path = RCLONE_BIN) -> None:
        self.rclone_bin = rclone_bin
        self._cached_version: str | None = None

    def is_available(self) -> bool:
        return self.rclone_bin.is_file()

    def get_version(self) -> str | None:
        if not self.is_available():
            self._cached_version = None
            return None
        if self._cached_version is not None:
            return self._cached_version
        try:
            proc = subprocess.run(
                [str(self.rclone_bin), "version"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
                creationflags=_creation_flags(),
                check=False,
            )
            if proc.returncode == 0 and proc.stdout:
                self._cached_version = proc.stdout.splitlines()[0].strip()
                return self._cached_version
        except (OSError, subprocess.SubprocessError):
            pass
        return None

    def list_remotes(self) -> list[str]:
        if not self.is_available():
            return []
        try:
            proc = subprocess.run(
                [str(self.rclone_bin), "listremotes"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
                creationflags=_creation_flags(),
                check=False,
            )
            if proc.returncode != 0:
                return []
            return [
                line.strip().rstrip(":")
                for line in proc.stdout.splitlines()
                if line.strip()
            ]
        except (OSError, subprocess.SubprocessError):
            return []

    def check_destination(self, dest: dict[str, Any]) -> dict[str, Any]:
        started = time.perf_counter()
        provider = dest["provider"]
        target_path = dest["target_path"]

        if provider == "local":
            path = Path(target_path)
            try:
                if path.exists():
                    if not path.is_dir():
                        return {
                            "ok": False,
                            "message": f"Target is not a directory: {target_path}",
                            "free_bytes": None,
                            "total_bytes": None,
                            "latency_ms": round((time.perf_counter() - started) * 1000, 1),
                        }
                    if not os.access(path, os.W_OK):
                        return {
                            "ok": False,
                            "message": f"Target folder is not writable: {target_path}",
                            "free_bytes": None,
                            "total_bytes": None,
                            "latency_ms": round((time.perf_counter() - started) * 1000, 1),
                        }
                    usage = shutil.disk_usage(path)
                else:
                    ancestor = path.parent
                    while not ancestor.exists() and ancestor != ancestor.parent:
                        ancestor = ancestor.parent
                    if not ancestor.exists() or not ancestor.is_dir() or not os.access(ancestor, os.W_OK):
                        return {
                            "ok": False,
                            "message": f"Target drive or parent folder is not reachable: {target_path}",
                            "free_bytes": None,
                            "total_bytes": None,
                            "latency_ms": round((time.perf_counter() - started) * 1000, 1),
                        }
                    usage = shutil.disk_usage(ancestor)
                return {
                    "ok": True,
                    "message": "Local folder is reachable and writable.",
                    "free_bytes": int(usage.free),
                    "total_bytes": int(usage.total),
                    "latency_ms": round((time.perf_counter() - started) * 1000, 1),
                }
            except OSError as exc:
                return {
                    "ok": False,
                    "message": f"Local folder check failed: {exc}",
                    "free_bytes": None,
                    "total_bytes": None,
                    "latency_ms": round((time.perf_counter() - started) * 1000, 1),
                }

        remote_name = dest.get("remote_name") or ""
        if not remote_name or not self.is_available():
            return {
                "ok": False,
                "message": "rclone binary or remote name is missing.",
                "free_bytes": None,
                "total_bytes": None,
                "latency_ms": round((time.perf_counter() - started) * 1000, 1),
            }

        try:
            proc = subprocess.run(
                [str(self.rclone_bin), "about", f"{remote_name}:", "--json"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=25,
                creationflags=_creation_flags(),
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                about = json.loads(proc.stdout)
                return {
                    "ok": True,
                    "message": f"Connected to {remote_name}:",
                    "free_bytes": int(about["free"]) if about.get("free") is not None else None,
                    "total_bytes": int(about["total"]) if about.get("total") is not None else None,
                    "latency_ms": round((time.perf_counter() - started) * 1000, 1),
                }
            # Providers such as SFTP or S3 may not support `about`; fall back to listing.
            target_uri = join_remote_target(remote_name, target_path)
            lsd = subprocess.run(
                [str(self.rclone_bin), "lsd", f"{remote_name}:"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=25,
                creationflags=_creation_flags(),
                check=False,
            )
            if lsd.returncode == 0:
                return {
                    "ok": True,
                    "message": f"Connected to {target_uri} (quota info unavailable for provider).",
                    "free_bytes": None,
                    "total_bytes": None,
                    "latency_ms": round((time.perf_counter() - started) * 1000, 1),
                }
            err_msg = (lsd.stderr or proc.stderr or "Connection failed").strip()
            return {
                "ok": False,
                "message": err_msg[:300],
                "free_bytes": None,
                "total_bytes": None,
                "latency_ms": round((time.perf_counter() - started) * 1000, 1),
            }
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
            return {
                "ok": False,
                "message": str(exc)[:300],
                "free_bytes": None,
                "total_bytes": None,
                "latency_ms": round((time.perf_counter() - started) * 1000, 1),
            }

    def create_remote(
        self,
        name: str,
        provider: str,
        params: dict[str, str],
        on_oauth_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        if provider not in ALLOWED_RCLONE_PROVIDERS or provider == "local":
            raise ValueError(f"Unsupported rclone provider: {provider}")
        remote_name = validate_remote_name(name)
        if not self.is_available():
            raise RuntimeError(f"rclone binary was not found ({self.rclone_bin}).")

        cmd = [str(self.rclone_bin), "config", "create", remote_name, provider]
        if provider == "drive" and "scope" not in params:
            cmd.append("scope=drive")
        for key, value in params.items():
            clean_key = re.sub(r"[^A-Za-z0-9_]", "", str(key))
            if clean_key and value != "":
                cmd.append(f"{clean_key}={value}")

        if provider in OAUTH_PROVIDERS:
            def _run_oauth() -> None:
                if on_oauth_event:
                    on_oauth_event({"remote": remote_name, "provider": provider, "status": "waiting_browser"})
                try:
                    proc = subprocess.run(
                        cmd,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=300,
                        creationflags=_creation_flags(),
                        check=False,
                    )
                    if proc.returncode == 0 and on_oauth_event:
                        on_oauth_event({"remote": remote_name, "provider": provider, "status": "connected"})
                    elif on_oauth_event:
                        on_oauth_event(
                            {
                                "remote": remote_name,
                                "provider": provider,
                                "status": "error",
                                "message": (proc.stderr or proc.stdout or "OAuth setup failed").strip()[:240],
                            }
                        )
                except (OSError, subprocess.SubprocessError) as exc:
                    if on_oauth_event:
                        on_oauth_event(
                            {"remote": remote_name, "provider": provider, "status": "error", "message": str(exc)}
                        )

            threading.Thread(target=_run_oauth, daemon=True, name=f"rclone-oauth-{remote_name}").start()
            return {"remote_name": remote_name, "status": "oauth_started"}

        # Never log raw command arguments because they may carry secrets.
        cmd.append("--non-interactive")
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            creationflags=_creation_flags(),
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout or "rclone config create failed").strip()[:300])
        return {"remote_name": remote_name, "status": "created"}

    def transfer_file(
        self,
        src_path: Path,
        dest: dict[str, Any],
        remote_rel_path: str,
        on_progress: Callable[[int, int, float], None] | None = None,
        cancel_event: threading.Event | None = None,
        bwlimit_mbps: int = 0,
    ) -> tuple[bool, str, str]:
        """Copy one file to a local or rclone target without modifying the source."""
        if dest["provider"] == "local":
            return self._copy_local_verified(src_path, Path(dest["target_path"]), remote_rel_path, on_progress, cancel_event)
        return self._copy_rclone(src_path, dest, remote_rel_path, on_progress, cancel_event, bwlimit_mbps)

    def _copy_local_verified(
        self,
        src_path: Path,
        target_root: Path,
        remote_rel_path: str,
        on_progress: Callable[[int, int, float], None] | None,
        cancel_event: threading.Event | None,
    ) -> tuple[bool, str, str]:
        final_path = target_root / Path(*remote_rel_path.split("/"))
        part_path = final_path.with_name(f"{final_path.name}.camup.part")
        try:
            final_path.parent.mkdir(parents=True, exist_ok=True)
            total_size = src_path.stat().st_size
            copied = 0
            started = time.perf_counter()
            src_hash = hashlib.sha256()

            with src_path.open("rb") as src, part_path.open("wb") as dst:
                while True:
                    if cancel_event and cancel_event.is_set():
                        part_path.unlink(missing_ok=True)
                        return False, str(final_path), "Transfer canceled by user."
                    chunk = src.read(1024 * 1024)
                    if not chunk:
                        break
                    dst.write(chunk)
                    src_hash.update(chunk)
                    copied += len(chunk)
                    elapsed = max(time.perf_counter() - started, 0.001)
                    if on_progress:
                        on_progress(copied, total_size, copied / elapsed)

            if part_path.stat().st_size != total_size:
                part_path.unlink(missing_ok=True)
                return False, str(final_path), "Size mismatch after copy."

            dst_hash = hashlib.sha256()
            with part_path.open("rb") as check_fh:
                while True:
                    buf = check_fh.read(1024 * 1024)
                    if not buf:
                        break
                    dst_hash.update(buf)

            if dst_hash.hexdigest() != src_hash.hexdigest():
                part_path.unlink(missing_ok=True)
                return False, str(final_path), "SHA-256 checksum mismatch after copy."

            os.replace(part_path, final_path)
            if on_progress:
                elapsed = max(time.perf_counter() - started, 0.001)
                on_progress(total_size, total_size, total_size / elapsed)
            return True, str(final_path), "OK"
        except FileNotFoundError:
            part_path.unlink(missing_ok=True)
            return False, str(final_path), "Source file disappeared. Camera may have been disconnected."
        except OSError as exc:
            part_path.unlink(missing_ok=True)
            return False, str(final_path), str(exc)[:300]

    def _copy_rclone(
        self,
        src_path: Path,
        dest: dict[str, Any],
        remote_rel_path: str,
        on_progress: Callable[[int, int, float], None] | None,
        cancel_event: threading.Event | None,
        bwlimit_mbps: int,
    ) -> tuple[bool, str, str]:
        remote_name = dest.get("remote_name") or ""
        remote_uri = join_remote_target(remote_name, dest["target_path"], remote_rel_path)
        if not self.is_available():
            return False, remote_uri, "bin/rclone.exe was not found."
        if not src_path.is_file():
            return False, remote_uri, "Source file disappeared. Camera may have been disconnected."

        total_size = src_path.stat().st_size
        cmd = [
            str(self.rclone_bin),
            "copyto",
            str(src_path),
            remote_uri,
            "--use-json-log",
            "--stats=1s",
            "--stats-log-level=NOTICE",
            "--checksum",
            "--retries=3",
            "--low-level-retries=10",
            "--tpslimit=4",
            "--tpslimit-burst=2",
            "--drive-chunk-size=32M",
            "--drive-stop-on-upload-limit",
        ]
        if bwlimit_mbps and bwlimit_mbps > 0:
            # Convert Mbps to rclone KiB/s limit so UI stays in user-friendly Mbps.
            kib_per_sec = max(1, int((bwlimit_mbps * 1000) / 8))
            cmd.append(f"--bwlimit={kib_per_sec}k")

        last_err_lines: list[str] = []
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=_creation_flags(),
        )
        try:
            assert proc.stderr is not None
            for line in proc.stderr:
                if cancel_event and cancel_event.is_set():
                    proc.terminate()
                    return False, remote_uri, "Transfer canceled by user."
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    payload = json.loads(stripped)
                except json.JSONDecodeError:
                    last_err_lines.append(stripped)
                    continue
                stats = payload.get("stats")
                if isinstance(stats, dict) and on_progress:
                    done = int(stats.get("bytes", 0))
                    speed = float(stats.get("speed", 0.0))
                    on_progress(min(done, total_size), total_size, speed)
                if payload.get("level") in {"error", "critical"}:
                    msg = str(payload.get("msg", "")).strip()
                    if msg:
                        last_err_lines.append(msg)
            proc.wait()
        finally:
            if proc.poll() is None:
                proc.terminate()

        if proc.returncode == 0:
            if on_progress:
                on_progress(total_size, total_size, 0.0)
            return True, remote_uri, "OK"

        joined = " | ".join(last_err_lines[-4:]) if last_err_lines else f"rclone exited with code {proc.returncode}"
        if UPLOAD_LIMIT_RE.search(joined):
            return False, remote_uri, f"Cloud upload/storage quota reached: {joined[:240]}"
        return False, remote_uri, joined[:300]

    def list_remote_index(
        self,
        dest: dict[str, Any],
        target_override: str | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Snapshot existing files at destination as {rel_posix: {'size': int, 'md5': str|None}}."""
        effective_target = (
            target_override.strip()
            if (target_override is not None and target_override.strip())
            else dest["target_path"]
        )
        index: dict[str, dict[str, Any]] = {}

        if dest["provider"] == "local":
            if target_override is not None and target_override.strip():
                override_path = Path(target_override.strip())
                base_dir = override_path if override_path.is_absolute() else (Path(dest["target_path"]) / override_path)
            else:
                base_dir = Path(dest["target_path"])
            if not base_dir.is_dir():
                return index
            for file_path in base_dir.rglob("*"):
                if not file_path.is_file():
                    continue
                rel = file_path.relative_to(base_dir).as_posix()
                try:
                    size = int(file_path.stat().st_size)
                except OSError:
                    continue
                index[rel] = {"size": size, "md5": None}
            return index

        remote_name = dest.get("remote_name") or ""
        if not remote_name or not self.is_available():
            raise RuntimeError("rclone binary or remote name is missing.")

        remote_root = join_remote_target(remote_name, effective_target)
        # Ensuring the folder exists is safe and idempotent on Drive.
        try:
            subprocess.run(
                [str(self.rclone_bin), "mkdir", remote_root],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                creationflags=_creation_flags(),
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass

        proc = subprocess.run(
            [str(self.rclone_bin), "lsjson", remote_root, "--recursive", "--files-only", "--hash"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
            creationflags=_creation_flags(),
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout or "lsjson failed").strip()[:240])

        raw = proc.stdout.strip()
        if not raw or raw == "[]":
            return index
        entries = json.loads(raw)
        if not isinstance(entries, list):
            return index
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            rel_path = str(entry.get("Path", "")).replace("\\", "/")
            if not rel_path:
                continue
            hashes = entry.get("Hashes")
            md5_val = None
            if isinstance(hashes, dict):
                raw_md5 = hashes.get("md5")
                if isinstance(raw_md5, str) and raw_md5.strip():
                    md5_val = raw_md5.strip().lower()
            index[rel_path] = {"size": int(entry.get("Size", 0)), "md5": md5_val}
        return index

    def move_dir_rclone(
        self,
        local_dir: Path,
        dest: dict[str, Any],
        dest_subpath: str,
        transfers: int = 4,
        cancel_event: threading.Event | None = None,
        target_override: str | None = None,
        bwlimit_mbps: int = 0,
        on_progress: Callable[[int, int, float], None] | None = None,
    ) -> tuple[bool, str]:
        """Move verified staging directory to an rclone destination and remove uploaded source files."""
        remote_name = dest.get("remote_name") or ""
        base_target = (
            target_override.strip()
            if (target_override is not None and target_override.strip())
            else dest["target_path"]
        )
        remote_uri = join_remote_target(remote_name, base_target, dest_subpath)
        cmd = [
            str(self.rclone_bin),
            "move",
            str(local_dir),
            remote_uri,
            f"--transfers={transfers}",
            "--checkers=8",
            "--retries=3",
            "--low-level-retries=10",
            "--tpslimit=4",
            "--tpslimit-burst=2",
            "--checksum",
            "--drive-chunk-size=32M",
            "--drive-stop-on-upload-limit",
            "--use-json-log",
            "--stats=1s",
            "--stats-log-level=NOTICE",
        ]
        if bwlimit_mbps and bwlimit_mbps > 0:
            kib_per_sec = max(1, int((bwlimit_mbps * 1000) / 8))
            cmd.append(f"--bwlimit={kib_per_sec}k")

        errors: list[str] = []
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=_creation_flags(),
        )
        try:
            assert proc.stderr is not None
            for line in proc.stderr:
                if cancel_event and cancel_event.is_set():
                    proc.terminate()
                    return False, "Cloud move canceled by user."
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    payload = json.loads(stripped)
                except json.JSONDecodeError:
                    errors.append(stripped)
                    continue
                stats = payload.get("stats")
                if isinstance(stats, dict) and on_progress:
                    on_progress(
                        int(stats.get("bytes", 0)),
                        int(stats.get("totalBytes", 0)),
                        float(stats.get("speed", 0.0)),
                    )
                if payload.get("level") in {"error", "critical"}:
                    msg = str(payload.get("msg", "")).strip()
                    if msg:
                        errors.append(msg)
            proc.wait()
        finally:
            if proc.poll() is None:
                proc.terminate()

        if proc.returncode == 0:
            return True, "OK"
        msg = " | ".join(e for e in errors[-3:] if e) or f"rclone move exited with code {proc.returncode}"
        return False, msg[:300]
