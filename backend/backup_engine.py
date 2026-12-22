"""Backup job orchestrator, deduplication ledger, SSE hub, and Prometheus metrics."""

from __future__ import annotations

import asyncio
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
import threading
import time
from pathlib import Path
from typing import Any, Callable

from .camera_detector import (
    MediaFile,
    ScanResult,
    build_remote_subpath,
    compute_fast_hash,
    scan_camera_source,
)
from .database import Database, utc_now_iso
from .rclone_service import RcloneService


class MetricsStore:
    """In-memory counters exposed at /api/metrics in Prometheus text format."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.requests_total: dict[tuple[str, int], int] = {}
        self.duration_sum_seconds: float = 0.0
        self.duration_count: int = 0
        self.duration_buckets: dict[float, int] = {
            0.005: 0,
            0.01: 0,
            0.025: 0,
            0.05: 0,
            0.1: 0,
            0.25: 0,
            0.5: 0,
            1.0: 0,
        }
        self.files_backed_up_total: int = 0
        self.bytes_transferred_total: int = 0
        self.jobs_failed_total: int = 0

    def observe_request(self, path: str, status_code: int, duration_sec: float) -> None:
        with self._lock:
            key = (path, status_code)
            self.requests_total[key] = self.requests_total.get(key, 0) + 1
            self.duration_sum_seconds += duration_sec
            self.duration_count += 1
            for bound in self.duration_buckets:
                if duration_sec <= bound:
                    self.duration_buckets[bound] += 1

    def record_file_success(self, byte_count: int) -> None:
        with self._lock:
            self.files_backed_up_total += 1
            self.bytes_transferred_total += byte_count

    def record_job_failure(self) -> None:
        with self._lock:
            self.jobs_failed_total += 1

    def render_prometheus(self, connected_cameras: int, active_jobs: int) -> str:
        lines = [
            "# HELP camup_requests_total Total HTTP requests handled by CamUP.",
            "# TYPE camup_requests_total counter",
        ]
        with self._lock:
            for (path, code), count in sorted(self.requests_total.items()):
                safe_path = path.replace('"', "")
                lines.append(f'camup_requests_total{{path="{safe_path}",status="{code}"}} {count}')
            lines.extend(
                [
                    "# HELP camup_request_duration_seconds HTTP request duration histogram.",
                    "# TYPE camup_request_duration_seconds histogram",
                ]
            )
            for bound, count in sorted(self.duration_buckets.items()):
                lines.append(f'camup_request_duration_seconds_bucket{{le="{bound}"}} {count}')
            lines.append(f'camup_request_duration_seconds_bucket{{le="+Inf"}} {self.duration_count}')
            lines.append(f"camup_request_duration_seconds_sum {self.duration_sum_seconds:.6f}")
            lines.append(f"camup_request_duration_seconds_count {self.duration_count}")
            lines.extend(
                [
                    "# HELP camup_files_backed_up_total Files verified and backed up in this process.",
                    "# TYPE camup_files_backed_up_total counter",
                    f"camup_files_backed_up_total {self.files_backed_up_total}",
                    "# HELP camup_bytes_transferred_total Bytes transferred in this process.",
                    "# TYPE camup_bytes_transferred_total counter",
                    f"camup_bytes_transferred_total {self.bytes_transferred_total}",
                    "# HELP camup_jobs_failed_total Backup jobs ending with error status.",
                    "# TYPE camup_jobs_failed_total counter",
                    f"camup_jobs_failed_total {self.jobs_failed_total}",
                ]
            )
        lines.extend(
            [
                "# HELP camup_connected_cameras Currently mounted USB cameras with DCIM media.",
                "# TYPE camup_connected_cameras gauge",
                f"camup_connected_cameras {connected_cameras}",
                "# HELP camup_active_jobs Currently running backup jobs.",
                "# TYPE camup_active_jobs gauge",
                f"camup_active_jobs {active_jobs}",
            ]
        )
        return "\n".join(lines) + "\n"


class EventBroker:
    """Thread-safe pub/sub delivering SSE JSON events to connected browser tabs."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]] = []

    def subscribe(self, loop: asyncio.AbstractEventLoop) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=250)
        with self._lock:
            self._subscribers.append((loop, q))
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._subscribers = [(lp, existing) for lp, existing in self._subscribers if existing is not q]

    def publish(self, event_type: str, data: dict[str, Any]) -> None:
        payload = {"type": event_type, "data": data, "ts": utc_now_iso()}
        with self._lock:
            subs = list(self._subscribers)
        for loop, q in subs:
            try:
                loop.call_soon_threadsafe(self._safe_put, q, payload)
            except RuntimeError:
                continue

    @staticmethod
    def _safe_put(q: asyncio.Queue[dict[str, Any]], payload: dict[str, Any]) -> None:
        if q.full():
            try:
                q.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            q.put_nowait(payload)
        except asyncio.QueueFull:
            pass


class BackupEngine:
    """Runs copy-and-keep backups from USB cameras or local folders to all enabled destinations."""

    def __init__(
        self,
        db: Database,
        rclone: RcloneService,
        broker: EventBroker,
        metrics: MetricsStore,
        on_notify: Callable[[str, str], None] | None = None,
    ) -> None:
        self.db = db
        self.rclone = rclone
        self.broker = broker
        self.metrics = metrics
        self._on_notify = on_notify

        self._lock = threading.RLock()
        self._cancel_events: dict[str, threading.Event] = {}
        self._active_volume_jobs: dict[str, str] = {}
        self._active_source_paths: dict[str, str] = {}
        self._disconnected_volumes: set[str] = set()

    def active_job_count(self) -> int:
        with self._lock:
            return len(self._cancel_events)

    def is_drive_busy(self, drive_id: str) -> bool:
        with self._lock:
            return drive_id.upper() in self._active_volume_jobs

    def cancel_all(self) -> None:
        with self._lock:
            for ev in self._cancel_events.values():
                ev.set()

    def notify(self, title: str, body: str) -> None:
        if self._on_notify:
            try:
                self._on_notify(title, body)
            except Exception:
                pass

    def handle_camera_removed(self, drive_id: str) -> None:
        with self._lock:
            job_id = self._active_volume_jobs.get(drive_id.upper())
            if job_id:
                self._disconnected_volumes.add(drive_id.upper())
                ev = self._cancel_events.get(job_id)
                if ev:
                    ev.set()

    def start_usb_backup(
        self,
        root_path: Path,
        label: str,
        volume_serial: str,
        source_type: str = "usb",
        camera_type_override: str | None = None,
        allow_non_dcim: bool = False,
        drive_id: str | None = None,
    ) -> dict[str, Any]:
        norm_src = str(root_path.resolve()).lower()
        drive_key = drive_id.upper() if drive_id else None

        with self._lock:
            if (drive_key and drive_key in self._active_volume_jobs) or norm_src in self._active_source_paths:
                raise ValueError(f"A backup for {label} is already running.")

            settings = self.db.get_settings()
            destinations = [d for d in self.db.list_destinations() if d["enabled"]]
            if not destinations:
                raise ValueError("No enabled backup destination. Add and enable a destination first.")

            scan = scan_camera_source(
                root_path,
                volume_label=label,
                volume_serial=volume_serial,
                include_proxies=bool(settings.get("include_proxies", True)),
                include_telemetry_raw=bool(settings.get("include_telemetry_raw", True)),
                custom_rules=settings.get("custom_camera_rules", []),
                camera_type_override=camera_type_override,
                allow_non_dcim=allow_non_dcim,
            )

            total_target_ops = scan.total_files * len(destinations)
            total_target_bytes = scan.total_bytes * len(destinations)
            job = self.db.create_job(
                source_type=source_type,
                camera_type=scan.camera_type,
                device_label=scan.device_label,
                source_path=scan.root_path,
                volume_serial=scan.volume_serial,
                total_files=total_target_ops,
                total_bytes=total_target_bytes,
            )

            cancel_ev = threading.Event()
            self._cancel_events[job["id"]] = cancel_ev
            if drive_key:
                self._active_volume_jobs[drive_key] = job["id"]
            self._active_source_paths[norm_src] = job["id"]

        self.broker.publish("job_update", {"job": job})
        self.notify(
            f"CamUP detected {scan.camera_type}",
            f"Starting backup of {scan.total_files} file(s) to {len(destinations)} destination(s).",
        )

        worker = threading.Thread(
            target=self._run_job,
            args=(job["id"], scan, destinations, settings, cancel_ev, drive_id, norm_src),
            daemon=True,
            name=f"camup-job-{job['id']}",
        )
        worker.start()
        return job

    def cancel_job(self, job_id: str) -> bool:
        with self._lock:
            ev = self._cancel_events.get(job_id)
            if not ev:
                return False
            ev.set()
            return True

    def retry_job(self, job_id: str) -> dict[str, Any]:
        prev = self.db.get_job(job_id)
        if not prev:
            raise ValueError("Job not found.")
        src = Path(prev["source_path"])
        if not src.exists():
            raise ValueError("Source path is no longer accessible. Reconnect the camera or folder first.")
        src_str = str(prev["source_path"])
        drive_id: str | None = None
        if prev["source_type"] == "usb":
            if len(src_str) >= 2 and src_str[1] == ":":
                drive_id = src_str[0].upper()
            elif src_str.startswith("/Volumes/"):
                from .usb_watcher import mac_drive_id

                drive_id = mac_drive_id(src)
        return self.start_usb_backup(
            root_path=src,
            label=prev["device_label"],
            volume_serial=prev.get("volume_serial") or "",
            source_type=prev["source_type"],
            camera_type_override=prev["camera_type"],
            allow_non_dcim=(prev["source_type"] == "folder"),
            drive_id=drive_id,
        )

    def _run_job(
        self,
        job_id: str,
        scan: ScanResult,
        destinations: list[dict[str, Any]],
        settings: dict[str, Any],
        cancel_ev: threading.Event,
        drive_id: str | None,
        norm_src: str | None = None,
    ) -> None:
        folder_template = str(settings.get("folder_template", "{camera}/{date}"))
        bwlimit_mbps = int(settings.get("bandwidth_limit_mbps", 0))
        max_workers = max(1, min(16, int(settings.get("rclone_transfers", 4))))

        state_lock = threading.Lock()
        completed = 0
        skipped = 0
        failed = 0
        bytes_done_total = 0
        in_flight_bytes: dict[int, int] = {}
        current_speed = 0.0
        last_error: str | None = None
        disconnected = False

        def _is_disconnected() -> bool:
            with state_lock:
                if disconnected:
                    return True
            if drive_id:
                with self._lock:
                    return drive_id.upper() in self._disconnected_volumes
            return False

        def _process_target(media: MediaFile, src_path: Path, fast_hash: str, dest: dict[str, Any]) -> None:
            nonlocal completed, skipped, failed, bytes_done_total, current_speed, last_error, disconnected
            if cancel_ev.is_set() or _is_disconnected():
                return

            rel_dest = build_remote_subpath(
                folder_template,
                scan.camera_type,
                media.capture_date,
                media.file_name,
            )

            existing = self.db.is_verified(fast_hash, media.file_size, dest["id"])
            if existing:
                item_id = self.db.create_backup_item(
                    job_id=job_id,
                    destination_id=dest["id"],
                    destination_name=dest["name"],
                    camera_type=scan.camera_type,
                    source_path=media.source_path,
                    relative_path=media.relative_path,
                    file_name=media.file_name,
                    capture_date=media.capture_date,
                    file_size=media.file_size,
                    mtime_ns=media.mtime_ns,
                    fast_hash=fast_hash,
                    remote_path=existing["remote_path"],
                    status="skipped",
                    bytes_transferred=0,
                    error_message="Already verified in ledger",
                )
                with state_lock:
                    skipped += 1
                    bytes_done_total += media.file_size
                    cur_skipped = skipped
                    cur_bytes = bytes_done_total + sum(in_flight_bytes.values())
                updated_job = self.db.update_job(
                    job_id,
                    skipped_files=cur_skipped,
                    transferred_bytes=cur_bytes,
                )
                self.broker.publish(
                    "item_progress",
                    {
                        "job_id": job_id,
                        "item_id": item_id,
                        "file_name": media.file_name,
                        "destination": dest["name"],
                        "status": "skipped",
                        "bytes_done": media.file_size,
                        "total_bytes": media.file_size,
                        "speed_bps": 0,
                    },
                )
                if updated_job:
                    self.broker.publish("job_update", {"job": updated_job})
                return

            item_id = self.db.create_backup_item(
                job_id=job_id,
                destination_id=dest["id"],
                destination_name=dest["name"],
                camera_type=scan.camera_type,
                source_path=media.source_path,
                relative_path=media.relative_path,
                file_name=media.file_name,
                capture_date=media.capture_date,
                file_size=media.file_size,
                mtime_ns=media.mtime_ns,
                fast_hash=fast_hash,
                remote_path=rel_dest,
                status="copying",
            )

            last_emit = [0.0]

            def _progress(done: int, total: int, speed: float) -> None:
                nonlocal current_speed
                now = time.monotonic()
                if (now - last_emit[0]) < 0.25 and done < total:
                    return
                last_emit[0] = now
                with state_lock:
                    current_speed = speed
                    in_flight_bytes[item_id] = done
                    cur_bytes = bytes_done_total + sum(in_flight_bytes.values())
                self.broker.publish(
                    "item_progress",
                    {
                        "job_id": job_id,
                        "item_id": item_id,
                        "file_name": media.file_name,
                        "destination": dest["name"],
                        "status": "copying",
                        "bytes_done": done,
                        "total_bytes": total,
                        "speed_bps": speed,
                    },
                )
                live_job = self.db.update_job(
                    job_id,
                    transferred_bytes=cur_bytes,
                    speed_bps=speed,
                )
                if live_job:
                    self.broker.publish("job_update", {"job": live_job})

            ok, remote_uri, msg = self.rclone.transfer_file(
                src_path=src_path,
                dest=dest,
                remote_rel_path=rel_dest,
                on_progress=_progress,
                cancel_event=cancel_ev,
                bwlimit_mbps=bwlimit_mbps,
            )

            if ok:
                self.db.update_backup_item(item_id, "verified", bytes_transferred=media.file_size, error_message=None)
                self.db.record_verified(
                    volume_serial=scan.volume_serial,
                    relative_path=media.relative_path,
                    file_size=media.file_size,
                    mtime_ns=media.mtime_ns,
                    fast_hash=fast_hash,
                    destination_id=dest["id"],
                    remote_path=remote_uri,
                    camera_type=scan.camera_type,
                    file_name=media.file_name,
                    capture_date=media.capture_date,
                )
                with state_lock:
                    in_flight_bytes.pop(item_id, None)
                    completed += 1
                    bytes_done_total += media.file_size
                    cur_completed = completed
                    cur_bytes = bytes_done_total + sum(in_flight_bytes.values())
                    cur_speed = current_speed
                self.metrics.record_file_success(media.file_size)
                updated_job = self.db.update_job(
                    job_id,
                    completed_files=cur_completed,
                    transferred_bytes=cur_bytes,
                    speed_bps=cur_speed,
                )
                self.broker.publish(
                    "item_progress",
                    {
                        "job_id": job_id,
                        "item_id": item_id,
                        "file_name": media.file_name,
                        "destination": dest["name"],
                        "status": "verified",
                        "bytes_done": media.file_size,
                        "total_bytes": media.file_size,
                        "speed_bps": cur_speed,
                    },
                )
                if updated_job:
                    self.broker.publish("job_update", {"job": updated_job})
            else:
                with self._lock:
                    vol_disconnected = bool(drive_id and drive_id.upper() in self._disconnected_volumes)
                with state_lock:
                    in_flight_bytes.pop(item_id, None)
                    if vol_disconnected:
                        disconnected = True
                        status_val = "paused_disconnected"
                        msg = "Camera disconnected before backup finished. Reconnect USB to resume remaining clips."
                    elif "canceled" in msg.lower():
                        status_val = "canceled"
                    else:
                        status_val = "failed"
                        failed += 1
                    last_error = msg
                    cur_failed = failed
                    cur_err = last_error
                self.db.update_backup_item(item_id, status_val, bytes_transferred=0, error_message=msg)
                self.broker.publish(
                    "item_progress",
                    {
                        "job_id": job_id,
                        "item_id": item_id,
                        "file_name": media.file_name,
                        "destination": dest["name"],
                        "status": status_val,
                        "bytes_done": 0,
                        "total_bytes": media.file_size,
                        "speed_bps": 0,
                        "error": msg,
                    },
                )
                if status_val == "failed":
                    updated_fail = self.db.update_job(
                        job_id,
                        failed_files=cur_failed,
                        error_message=cur_err,
                    )
                    if updated_fail:
                        self.broker.publish("job_update", {"job": updated_fail})

        try:
            if max_workers == 1:
                for media in scan.files:
                    if cancel_ev.is_set() or _is_disconnected():
                        break
                    src_path = Path(media.source_path)
                    try:
                        fast_hash = compute_fast_hash(src_path)
                    except FileNotFoundError:
                        with state_lock:
                            disconnected = True
                            last_error = "Camera disconnected before backup finished. Reconnect USB to resume remaining clips."
                        break
                    except OSError as exc:
                        with state_lock:
                            failed += len(destinations)
                            last_error = str(exc)[:240]
                            cur_failed = failed
                            cur_err = last_error
                        updated_fail = self.db.update_job(job_id, failed_files=cur_failed, error_message=cur_err)
                        if updated_fail:
                            self.broker.publish("job_update", {"job": updated_fail})
                        continue
                    for dest in destinations:
                        if cancel_ev.is_set() or _is_disconnected():
                            break
                        _process_target(media, src_path, fast_hash, dest)
            else:
                pending: set[Future[None]] = set()
                with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix=f"camup-xfer-{job_id}") as pool:
                    for media in scan.files:
                        if cancel_ev.is_set() or _is_disconnected():
                            break
                        src_path = Path(media.source_path)
                        try:
                            fast_hash = compute_fast_hash(src_path)
                        except FileNotFoundError:
                            with state_lock:
                                disconnected = True
                                last_error = "Camera disconnected before backup finished. Reconnect USB to resume remaining clips."
                            break
                        except OSError as exc:
                            with state_lock:
                                failed += len(destinations)
                                last_error = str(exc)[:240]
                                cur_failed = failed
                                cur_err = last_error
                            updated_fail = self.db.update_job(job_id, failed_files=cur_failed, error_message=cur_err)
                            if updated_fail:
                                self.broker.publish("job_update", {"job": updated_fail})
                            continue
                        for dest in destinations:
                            if cancel_ev.is_set() or _is_disconnected():
                                break
                            pending.add(pool.submit(_process_target, media, src_path, fast_hash, dest))
                            if len(pending) >= max_workers * 2:
                                done_futs, pending = wait(pending, return_when=FIRST_COMPLETED)
                                for fut in done_futs:
                                    fut.result()
                    if pending:
                        done_futs, _ = wait(pending)
                        for fut in done_futs:
                            fut.result()

            if _is_disconnected():
                final_status = "paused_disconnected"
                last_error = last_error or "Camera disconnected before backup finished. Reconnect USB to resume remaining clips."
            elif cancel_ev.is_set():
                final_status = "canceled"
            elif failed > 0 and completed == 0 and skipped == 0:
                final_status = "failed"
                self.metrics.record_job_failure()
            elif failed > 0:
                final_status = "completed_with_errors"
            else:
                final_status = "completed"

            final_job = self.db.update_job(
                job_id,
                status=final_status,
                completed_files=completed,
                skipped_files=skipped,
                failed_files=failed,
                transferred_bytes=bytes_done_total,
                speed_bps=0.0,
                finished_at=utc_now_iso(),
                error_message=last_error,
            )
            if final_job:
                self.broker.publish("job_update", {"job": final_job})
                self.broker.publish(
                    "toast",
                    {
                        "level": "error" if final_status == "failed" else ("warning" if final_status in {"paused_disconnected", "completed_with_errors"} else "success"),
                        "title": f"{scan.camera_type} backup {final_status.replace('_', ' ')}",
                        "message": f"{completed} copied, {skipped} skipped, {failed} failed.",
                    },
                )
                self.notify(
                    f"CamUP: {scan.camera_type} {final_status.replace('_', ' ')}",
                    f"{completed} copied, {skipped} skipped, {failed} failed.",
                )
        finally:
            with self._lock:
                self._cancel_events.pop(job_id, None)
                if drive_id:
                    key = drive_id.upper()
                    if self._active_volume_jobs.get(key) == job_id:
                        self._active_volume_jobs.pop(key, None)
                    self._disconnected_volumes.discard(key)
                if norm_src and self._active_source_paths.get(norm_src) == job_id:
                    self._active_source_paths.pop(norm_src, None)
