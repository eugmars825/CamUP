"""FastAPI application wiring CamUP REST endpoints, SSE events, metrics, and static SPA."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .autostart import get_autostart_status, set_autostart
from .backup_engine import BackupEngine, EventBroker, MetricsStore
from .camera_detector import scan_camera_source
from .config import FRONTEND_DIST, INSTAPI_BIN, RCLONE_BIN, get_db_path, get_previews_dir, usb_watcher_disabled
from .database import Database, utc_now_iso
from .insta360_cloud import Insta360CloudService
from .preview_service import classify_media_type, generate_image_thumbnail, generate_video_thumbnail
from .models import (
    AutostartUpdate,
    CloudTransferRequest,
    DestinationCreate,
    DestinationUpdate,
    FolderIngestRequest,
    SettingsUpdate,
    UpdateInstallRequest,
    WindowAppearanceUpdate,
    WindowControlRequest,
)
from .rclone_service import RcloneService, validate_remote_name
from .updater import UpdateService
from .usb_watcher import ConnectedDevice, USBWatcher


def _fmt_drive(drive_id: str) -> str:
    return f"{drive_id}:" if len(drive_id) == 1 else drive_id


class AppContext:
    """Holds long-lived services attached to a FastAPI app instance."""

    def __init__(self, on_notify: Any = None, on_request_quit: Any = None) -> None:
        self.started_at = time.monotonic()
        self.db = Database(get_db_path())
        self.db.reconcile_interrupted_jobs()
        self.rclone = RcloneService(RCLONE_BIN)
        self.broker = EventBroker()
        self.metrics = MetricsStore()
        self.engine = BackupEngine(self.db, self.rclone, self.broker, self.metrics, on_notify=on_notify)
        self.cloud = Insta360CloudService(
            self.db,
            self.rclone,
            self.broker,
            INSTAPI_BIN,
            metrics=self.metrics,
            on_notify=on_notify,
        )
        self.updater = UpdateService(
            db=self.db,
            broker=self.broker,
            current_version=__version__,
            get_active_job_count=lambda: self.engine.active_job_count() + self.cloud.active_job_count(),
            on_request_quit=on_request_quit,
            on_notify=on_notify,
        )
        self.watcher = USBWatcher(
            get_settings=self.db.get_settings,
            on_camera_arrived=self._on_camera_arrived,
            on_camera_removed=self._on_camera_removed,
            on_devices_changed=self._on_devices_changed,
            is_drive_busy=self.engine.is_drive_busy,
            disabled=usb_watcher_disabled(),
        )
        self.db.bootstrap_rclone_gdrive(self.rclone.list_remotes())

    def shutdown(self) -> None:
        self.engine.cancel_all()
        self.cloud.cancel_all()
        self.watcher.stop()

    def _on_devices_changed(self, devices: list[dict[str, Any]]) -> None:
        self.broker.publish("device_update", {"devices": devices})

    def _on_camera_removed(self, drive_id: str) -> None:
        self.engine.handle_camera_removed(drive_id)
        self.broker.publish("toast", {
            "level": "warning",
            "title": f"Drive {_fmt_drive(drive_id)} disconnected",
            "message": "Reconnect the camera via USB to resume any remaining files.",
        })

    def _on_camera_arrived(self, dev: ConnectedDevice) -> None:
        settings = self.db.get_settings()
        if not settings.get("auto_backup_enabled", True):
            self.broker.publish("toast", {
                "level": "info",
                "title": f"{dev.camera_type} detected on {_fmt_drive(dev.drive_id)}",
                "message": "Auto-backup is paused. Start backup manually from Live Dock.",
            })
            return
        if not [d for d in self.db.list_destinations() if d["enabled"]]:
            self.broker.publish("toast", {
                "level": "warning",
                "title": f"{dev.camera_type} detected on {_fmt_drive(dev.drive_id)}",
                "message": "No enabled destination configured yet. Add one in Destinations.",
            })
            return
        try:
            self.engine.start_usb_backup(
                root_path=Path(dev.root_path),
                label=dev.label,
                volume_serial=dev.volume_serial,
                source_type="usb",
                camera_type_override=dev.camera_type,
                drive_id=dev.drive_id,
            )
        except Exception as exc:
            self.broker.publish("toast", {
                "level": "error",
                "title": f"Auto-backup failed for {_fmt_drive(dev.drive_id)}",
                "message": str(exc)[:220],
            })


def create_app(
    on_notify: Any = None,
    on_show_window: Any = None,
    on_pick_folder: Any = None,
    on_apply_appearance: Any = None,
    on_window_control: Any = None,
    on_request_quit: Any = None,
) -> FastAPI:
    ctx = AppContext(on_notify=on_notify, on_request_quit=on_request_quit)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        ctx.watcher.start()
        update_timer: threading.Timer | None = None
        if os.environ.get("CAMUP_DISABLE_UPDATE_CHECK") != "1" and bool(
            ctx.db.get_settings().get("auto_check_updates", True)
        ):
            update_timer = threading.Timer(4.0, ctx.updater.check_for_updates, kwargs={"force": False})
            update_timer.daemon = True
            update_timer.start()
        try:
            yield
        finally:
            if update_timer is not None:
                update_timer.cancel()
            ctx.watcher.stop()

    app = FastAPI(title="CamUP", version=__version__, lifespan=lifespan)
    app.state.ctx = ctx

    ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1", "testserver"}
    ALLOWED_ORIGINS = {"127.0.0.1", "localhost", "::1"}

    def _csv_safe(value: Any) -> str:
        text = "" if value is None else str(value)
        if text.startswith(("=", "+", "-", "@", "\t", "\r")):
            return f"'{text}"
        return text

    def _extract_host(raw_host: str) -> str:
        host = raw_host.strip().lower()
        if host.startswith("["):
            end = host.find("]")
            return host[1:end] if end > 0 else host
        if ":" in host:
            return host.split(":", 1)[0]
        return host

    @app.middleware("http")
    async def _local_security_guard(request: Request, call_next: Any):
        host_header = request.headers.get("host", "")
        if host_header and _extract_host(host_header) not in ALLOWED_HOSTS:
            return JSONResponse(status_code=400, content={"detail": "Invalid Host header."})

        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin", "").strip()
            if origin:
                parsed_origin = urlparse(origin)
                origin_host = (parsed_origin.hostname or "").lower()
                if origin_host not in ALLOWED_ORIGINS:
                    return JSONResponse(status_code=403, content={"detail": "Cross-origin request blocked."})
            fetch_site = request.headers.get("sec-fetch-site", "").strip().lower()
            if fetch_site and fetch_site not in {"same-origin", "none"}:
                return JSONResponse(status_code=403, content={"detail": "Cross-site request blocked."})

        return await call_next(request)

    @app.middleware("http")
    async def _track_metrics(request: Request, call_next: Any):
        t0 = time.perf_counter()
        response = await call_next(request)
        if request.url.path.startswith("/api/") and request.url.path != "/api/events":
            route = request.scope.get("route")
            metric_path = getattr(route, "path", None) or "unmatched"
            ctx.metrics.observe_request(metric_path, response.status_code, time.perf_counter() - t0)
        return response

    @app.post("/api/window/show")
    def show_window() -> dict[str, bool]:
        if on_show_window is None:
            return {"shown": False}
        return {"shown": bool(on_show_window())}

    @app.post("/api/window/appearance")
    def apply_window_appearance(payload: WindowAppearanceUpdate) -> dict[str, Any]:
        if on_apply_appearance is None:
            return {
                "applied": False,
                "native_backdrop": False,
                "custom_chrome": False,
                "maximized": False,
                "platform": sys.platform,
                "theme": payload.theme,
                "material": payload.material,
            }
        return dict(on_apply_appearance(payload.theme, payload.material))

    @app.post("/api/window/control")
    def control_window(payload: WindowControlRequest) -> dict[str, Any]:
        if on_window_control is None:
            return {"ok": False, "action": payload.action, "maximized": False}
        return dict(on_window_control(payload.action))

    @app.post("/api/system/pick-folder")
    def pick_folder() -> dict[str, str]:
        if on_pick_folder is not None:
            return {"path": on_pick_folder() or ""}
        try:
            import tkinter as tk
            from tkinter import filedialog

            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            selected = filedialog.askdirectory(title="Select Folder")
            root.destroy()
            return {"path": selected or ""}
        except Exception:
            return {"path": ""}

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "uptime_seconds": round(time.monotonic() - ctx.started_at, 2),
            "db_ok": ctx.db.ping(),
            "rclone_available": ctx.rclone.is_available(),
            "rclone_version": ctx.rclone.get_version(),
            "instapi360_available": INSTAPI_BIN.is_file(),
            "usb_watcher_active": not usb_watcher_disabled(),
        }

    @app.get("/api/metrics", response_class=PlainTextResponse)
    def metrics() -> str:
        return ctx.metrics.render_prometheus(
            connected_cameras=ctx.watcher.connected_count(),
            active_jobs=ctx.engine.active_job_count() + ctx.cloud.active_job_count(),
        )

    @app.get("/api/state")
    def state() -> dict[str, Any]:
        return {
            "version": __version__,
            "uptime_seconds": round(time.monotonic() - ctx.started_at, 2),
            "devices": ctx.watcher.get_connected_devices(),
            "destinations": ctx.db.list_destinations(),
            "jobs": ctx.db.list_jobs(limit=25),
            "settings": ctx.db.get_settings(),
            "autostart": get_autostart_status(),
            "ledger_totals": ctx.db.ledger_totals(),
            "rclone_available": ctx.rclone.is_available(),
            "instapi360_available": INSTAPI_BIN.is_file(),
            "update_status": ctx.updater.get_status(),
        }

    @app.get("/api/events")
    async def events(request: Request) -> StreamingResponse:
        loop = asyncio.get_running_loop()
        q = ctx.broker.subscribe(loop)

        async def _stream():
            try:
                yield f"event: ready\ndata: {json.dumps({'ts': utc_now_iso()})}\n\n"
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        msg = await asyncio.wait_for(q.get(), timeout=15.0)
                        yield f"event: {msg['type']}\ndata: {json.dumps(msg)}\n\n"
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
            finally:
                ctx.broker.unsubscribe(q)

        return StreamingResponse(
            _stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/devices/rescan")
    def rescan_devices() -> dict[str, Any]:
        devices = ctx.watcher.force_rescan(notify_arrivals=False)
        ctx.broker.publish("device_update", {"devices": devices})
        return {"devices": devices}

    @app.post("/api/devices/{drive_id}/backup")
    def backup_device(drive_id: str) -> dict[str, Any]:
        dev = ctx.watcher.get_device(drive_id.upper())
        if not dev:
            raise HTTPException(status_code=404, detail=f"Drive {_fmt_drive(drive_id)} is not mounted.")
        try:
            job = ctx.engine.start_usb_backup(
                root_path=Path(dev.root_path),
                label=dev.label,
                volume_serial=dev.volume_serial,
                source_type="usb",
                camera_type_override=dev.camera_type,
                drive_id=dev.drive_id,
            )
            return {"job": job}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/devices/{drive_id}/ignore")
    def ignore_device(drive_id: str) -> dict[str, Any]:
        dev = ctx.watcher.get_device(drive_id.upper())
        if not dev:
            raise HTTPException(status_code=404, detail=f"Drive {_fmt_drive(drive_id)} is not mounted.")
        settings = ctx.db.get_settings()
        ignored = list(settings.get("ignored_volumes", []))
        serial = dev.volume_serial.upper()
        if serial in ignored:
            ignored = [v for v in ignored if v != serial]
        else:
            ignored.append(serial)
        updated = ctx.db.update_settings({"ignored_volumes": ignored})
        devices = ctx.watcher.force_rescan(notify_arrivals=False)
        return {"settings": updated, "devices": devices}

    @app.post("/api/ingest/folder")
    def ingest_folder(req: FolderIngestRequest) -> dict[str, Any]:
        folder = Path(req.folder_path.strip())
        if not folder.exists() or not folder.is_dir():
            raise HTTPException(status_code=400, detail="Folder does not exist or is not a directory.")
        settings = ctx.db.get_settings()
        scan = scan_camera_source(
            folder,
            volume_label=req.label or folder.name,
            include_proxies=bool(settings.get("include_proxies", True)),
            include_telemetry_raw=bool(settings.get("include_telemetry_raw", True)),
            custom_rules=settings.get("custom_camera_rules", []),
            camera_type_override=req.camera_type,
            allow_non_dcim=True,
        )
        if not req.start_backup:
            return {
                "scan": {
                    "root_path": scan.root_path,
                    "camera_type": scan.camera_type,
                    "device_label": scan.device_label,
                    "total_files": scan.total_files,
                    "total_bytes": scan.total_bytes,
                    "proxy_count": scan.proxy_count,
                    "paired_groups": scan.paired_groups,
                }
            }
        if scan.total_files == 0:
            raise HTTPException(status_code=400, detail="No supported camera media files found in that folder.")
        try:
            job = ctx.engine.start_usb_backup(
                root_path=folder,
                label=req.label or folder.name,
                volume_serial=scan.volume_serial,
                source_type="folder",
                camera_type_override=req.camera_type or scan.camera_type,
                allow_non_dcim=True,
            )
            return {"job": job, "scanned_files": scan.total_files}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/destinations/rclone-remotes")
    def list_rclone_remotes() -> dict[str, Any]:
        return {"remotes": ctx.rclone.list_remotes()}

    @app.get("/api/destinations")
    def list_destinations() -> dict[str, Any]:
        return {"destinations": ctx.db.list_destinations()}

    @app.post("/api/destinations", status_code=201)
    def create_destination(req: DestinationCreate) -> dict[str, Any]:
        provider = req.provider.strip().lower()
        target_path = req.target_path.strip()
        remote_name: str | None = None
        oauth_status: str | None = None

        if provider == "local":
            if not target_path:
                raise HTTPException(status_code=400, detail="Local folder path is required.")
        else:
            if not req.remote_name:
                raise HTTPException(status_code=400, detail="rclone remote name is required for cloud destinations.")
            try:
                remote_name = validate_remote_name(req.remote_name)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            if req.create_rclone_remote:
                try:
                    res = ctx.rclone.create_remote(
                        remote_name,
                        provider,
                        req.params,
                        on_oauth_event=lambda payload: ctx.broker.publish("oauth_status", payload),
                    )
                    oauth_status = res["status"]
                except (ValueError, RuntimeError) as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc

        clean_name = req.name.strip()
        if not clean_name:
            raise HTTPException(status_code=400, detail="Destination name cannot be blank.")
        dest = ctx.db.create_destination(
            name=clean_name,
            provider=provider,
            remote_name=remote_name,
            target_path=target_path or "CamUP",
            enabled=req.enabled,
        )
        ctx.broker.publish("destination_update", {"destinations": ctx.db.list_destinations()})
        return {"destination": dest, "oauth_status": oauth_status}

    @app.patch("/api/destinations/{dest_id}")
    def update_destination(dest_id: str, req: DestinationUpdate) -> dict[str, Any]:
        existing = ctx.db.get_destination(dest_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Destination not found.")
        payload = req.model_dump(exclude_none=True)
        if "name" in payload:
            clean_name = str(payload["name"]).strip()
            if not clean_name:
                raise HTTPException(status_code=400, detail="Destination name cannot be blank.")
            payload["name"] = clean_name
        if "target_path" in payload:
            clean_target = str(payload["target_path"]).strip()
            if not clean_target:
                raise HTTPException(status_code=400, detail="Target path cannot be blank.")
            payload["target_path"] = clean_target
        updated = ctx.db.update_destination(dest_id, payload)
        ctx.broker.publish("destination_update", {"destinations": ctx.db.list_destinations()})
        return {"destination": updated}

    @app.delete("/api/destinations/{dest_id}")
    def delete_destination(dest_id: str) -> dict[str, Any]:
        existing = ctx.db.get_destination(dest_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Destination not found.")
        ctx.db.soft_delete_destination(dest_id)
        ctx.broker.publish("destination_update", {"destinations": ctx.db.list_destinations()})
        return {"deleted": True, "destination": existing}

    @app.post("/api/destinations/{dest_id}/restore")
    def restore_destination(dest_id: str) -> dict[str, Any]:
        restored = ctx.db.restore_destination(dest_id)
        if not restored:
            raise HTTPException(status_code=404, detail="Destination not found.")
        ctx.broker.publish("destination_update", {"destinations": ctx.db.list_destinations()})
        return {"destination": restored}

    @app.post("/api/destinations/{dest_id}/test")
    def test_destination(dest_id: str) -> dict[str, Any]:
        dest = ctx.db.get_destination(dest_id)
        if not dest:
            raise HTTPException(status_code=404, detail="Destination not found.")
        result = ctx.rclone.check_destination(dest)
        updated = ctx.db.update_destination(
            dest_id,
            {
                "last_status": "ok" if result["ok"] else "error",
                "last_checked_at": utc_now_iso(),
                "free_bytes": result["free_bytes"],
                "total_bytes": result["total_bytes"],
            },
        )
        ctx.broker.publish("destination_update", {"destinations": ctx.db.list_destinations()})
        return {"result": result, "destination": updated}

    @app.get("/api/jobs")
    def list_jobs(limit: int = Query(default=30, ge=1, le=200)) -> dict[str, Any]:
        return {"jobs": ctx.db.list_jobs(limit=limit)}

    @app.get("/api/jobs/{job_id}/items")
    def list_job_items(job_id: str) -> dict[str, Any]:
        if not ctx.db.get_job(job_id):
            raise HTTPException(status_code=404, detail="Job not found.")
        return {"items": ctx.db.list_job_items(job_id)}

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel_job(job_id: str) -> dict[str, Any]:
        ok = ctx.engine.cancel_job(job_id) or ctx.cloud.cancel_job(job_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Active job not found.")
        return {"canceling": True}

    @app.post("/api/jobs/{job_id}/retry")
    def retry_job(job_id: str) -> dict[str, Any]:
        prev = ctx.db.get_job(job_id)
        try:
            if prev and prev.get("source_type") == "insta360_cloud":
                res = ctx.cloud.retry_job(job_id)
                return {"job": res["job"]}
            job = ctx.engine.retry_job(job_id)
            return {"job": job}
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/history")
    def history(
        q: str = "",
        camera: str = "",
        destination_id: str = "",
        status: str = "",
        limit: int = Query(default=200, ge=1, le=1000),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        items, total = ctx.db.query_history(q=q, camera=camera, destination_id=destination_id, status=status, limit=limit, offset=offset)
        return {"items": items, "total": total, "ledger_totals": ctx.db.ledger_totals()}

    @app.get("/api/history/export.csv")
    def export_history_csv(
        q: str = "",
        camera: str = "",
        destination_id: str = "",
        status: str = "",
    ) -> PlainTextResponse:
        items, _ = ctx.db.query_history(q=q, camera=camera, destination_id=destination_id, status=status, limit=5000, offset=0)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["UpdatedAt", "FileName", "Camera", "CaptureDate", "Destination", "RemotePath", "SizeBytes", "Status", "Error"])
        for row in items:
            writer.writerow([
                _csv_safe(row["updated_at"]),
                _csv_safe(row["file_name"]),
                _csv_safe(row["camera_type"]),
                _csv_safe(row["capture_date"]),
                _csv_safe(row["destination_name"]),
                _csv_safe(row["remote_path"]),
                row["file_size"],
                _csv_safe(row["status"]),
                _csv_safe(row["error_message"] or ""),
            ])
        return PlainTextResponse(
            content=buf.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="camup_backup_history.csv"'},
        )

    @app.get("/api/settings")
    def get_settings() -> dict[str, Any]:
        return {"settings": ctx.db.get_settings(), "autostart": get_autostart_status()}

    @app.patch("/api/settings")
    def update_settings(req: SettingsUpdate) -> dict[str, Any]:
        updated = ctx.db.update_settings(req.model_dump(exclude_none=True))
        ctx.broker.publish("settings_update", {"settings": updated})
        return {"settings": updated}

    @app.post("/api/settings/autostart")
    def update_autostart(req: AutostartUpdate) -> dict[str, Any]:
        status = set_autostart(req.enabled)
        return {"autostart": status}

    @app.get("/api/updates/status")
    def update_status() -> dict[str, Any]:
        return ctx.updater.get_status()

    @app.post("/api/updates/check")
    def check_updates() -> dict[str, Any]:
        return ctx.updater.check_for_updates(force=True)

    @app.post("/api/updates/install")
    def install_update(req: UpdateInstallRequest) -> dict[str, Any]:
        try:
            return ctx.updater.start_download_and_install(install=req.install)
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/cloud/insta360/status")
    def cloud_status() -> dict[str, Any]:
        return ctx.cloud.get_status()

    @app.post("/api/cloud/insta360/login")
    def cloud_login() -> dict[str, Any]:
        try:
            return ctx.cloud.start_login()
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/devices/{drive_id}/media")
    def list_device_media(drive_id: str) -> dict[str, Any]:
        from urllib.parse import quote

        dev = ctx.watcher.get_device(drive_id.upper())
        if not dev or not dev.root_path:
            raise HTTPException(status_code=404, detail=f"Drive {_fmt_drive(drive_id)} is not mounted.")
        settings = ctx.db.get_settings()
        scan = scan_camera_source(
            Path(dev.root_path),
            volume_label=dev.label,
            volume_serial=dev.volume_serial,
            include_proxies=bool(settings.get("include_proxies", True)),
            include_telemetry_raw=bool(settings.get("include_telemetry_raw", True)),
            custom_rules=settings.get("custom_camera_rules", []),
            camera_type_override=dev.camera_type,
        )
        items: list[dict[str, Any]] = []
        for f in scan.files:
            mtype = classify_media_type(f.file_name)
            rel_q = quote(f.relative_path, safe="")
            items.append(
                {
                    "relative_path": f.relative_path,
                    "file_name": f.file_name,
                    "media_type": mtype,
                    "file_size": f.file_size,
                    "capture_date": f.capture_date,
                    "is_proxy": f.is_proxy,
                    "thumbnail_url": f"/api/media/thumbnail?drive_id={quote(dev.drive_id, safe='')}&rel={rel_q}",
                    "preview_url": f"/api/media/stream?drive_id={quote(dev.drive_id, safe='')}&rel={rel_q}",
                }
            )
        return {
            "drive_id": dev.drive_id,
            "camera_type": scan.camera_type,
            "items": items,
            "video_count": sum(1 for i in items if i["media_type"] == "video"),
            "image_count": sum(1 for i in items if i["media_type"] == "image"),
        }

    def _resolve_device_file(drive_id: str, rel: str) -> Path:
        dev = ctx.watcher.get_device(drive_id.upper())
        if not dev or not dev.root_path:
            raise HTTPException(status_code=404, detail=f"Drive {_fmt_drive(drive_id)} is not mounted.")
        base = Path(dev.root_path).resolve()
        candidate = (base / rel).resolve()
        try:
            candidate.relative_to(base)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail="Invalid media path.") from exc
        if not candidate.is_file():
            raise HTTPException(status_code=404, detail="Media file not found.")
        return candidate

    @app.get("/api/media/thumbnail")
    def device_media_thumbnail(drive_id: str, rel: str):
        import hashlib

        target = _resolve_device_file(drive_id, rel)
        key = hashlib.sha1(f"{target}:{target.stat().st_size}:{target.stat().st_mtime_ns}".encode("utf-8")).hexdigest()[:20]
        thumb_path = get_previews_dir() / f"usb_{key}_thumb.jpg"
        if not thumb_path.is_file():
            mtype = classify_media_type(target.name)
            ok = generate_image_thumbnail(target, thumb_path) if mtype == "image" else generate_video_thumbnail(target, thumb_path)
            if not ok or not thumb_path.is_file():
                raise HTTPException(status_code=404, detail="Thumbnail unavailable for this file.")
        return FileResponse(str(thumb_path), media_type="image/jpeg")

    @app.get("/api/media/stream")
    def device_media_stream(drive_id: str, rel: str):
        import mimetypes

        target = _resolve_device_file(drive_id, rel)
        mime, _ = mimetypes.guess_type(target.name)
        if target.suffix.lower() == ".insp":
            mime = "image/jpeg"
        elif target.suffix.lower() in {".insv", ".lrv", ".lrf"}:
            mime = "video/mp4"
        return FileResponse(str(target), media_type=mime or "application/octet-stream")

    @app.get("/api/cloud/insta360/clips")
    def cloud_clips(region: str = "auto") -> dict[str, Any]:
        return ctx.cloud.list_clips(region=region)

    @app.get("/api/cloud/insta360/parts/{media_id}")
    def cloud_parts(media_id: str, region: str = "auto") -> dict[str, Any]:
        try:
            return ctx.cloud.get_clip_parts(media_id, region=region)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)[:240]) from exc

    @app.post("/api/cloud/insta360/preview/{media_id}")
    def cloud_preview(media_id: str, region: str = "auto") -> dict[str, Any]:
        try:
            return ctx.cloud.generate_preview(media_id, region=region)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)[:240]) from exc

    @app.post("/api/cloud/insta360/preview/{media_id}/cancel")
    def cloud_preview_cancel(media_id: str) -> dict[str, bool]:
        return {"canceled": ctx.cloud.cancel_preview(media_id)}

    @app.get("/api/cloud/insta360/thumbnail/{media_id}")
    def cloud_thumbnail(media_id: str):
        thumb_path = ctx.cloud.get_cached_thumbnail_path(media_id)
        if not thumb_path.is_file():
            raise HTTPException(status_code=404, detail="Thumbnail not cached yet.")
        return FileResponse(str(thumb_path), media_type="image/jpeg")

    @app.get("/api/cloud/insta360/preview-file/{media_id}")
    def cloud_preview_file(media_id: str):
        preview_path, kind = ctx.cloud.get_cached_preview_path(media_id)
        if preview_path is None:
            raise HTTPException(status_code=404, detail="Preview not cached yet.")
        media_type = "image/jpeg" if kind == "image" else "video/mp4"
        return FileResponse(str(preview_path), media_type=media_type)

    @app.post("/api/cloud/insta360/transfer")
    def cloud_transfer(req: CloudTransferRequest) -> dict[str, Any]:
        try:
            return ctx.cloud.start_transfer(
                destination_id=req.destination_id,
                region=req.region,
                layout=req.layout,
                dry_run=req.dry_run,
                target_folder=req.target_folder,
            )
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    if FRONTEND_DIST.is_dir():
        assets_dir = FRONTEND_DIST / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        def serve_spa(full_path: str):
            if full_path.startswith("api/"):
                return JSONResponse(status_code=404, content={"detail": "API route not found."})
            dist_root = FRONTEND_DIST.resolve()
            candidate = (FRONTEND_DIST / full_path).resolve()
            inside_dist = False
            try:
                candidate.relative_to(dist_root)
                inside_dist = True
            except ValueError:
                inside_dist = False
            index_file = FRONTEND_DIST / "index.html"
            if full_path and inside_dist and candidate.is_file():
                if index_file.is_file() and candidate == index_file.resolve():
                    return FileResponse(str(candidate), headers={"Cache-Control": "no-store"})
                return FileResponse(str(candidate))
            if index_file.is_file():
                return FileResponse(str(index_file), headers={"Cache-Control": "no-store"})
            return JSONResponse(status_code=503, content={"detail": "Frontend build missing. Run npm.cmd run build in frontend/."})
    else:
        @app.get("/")
        def missing_frontend():
            return JSONResponse(
                status_code=503,
                content={"detail": "Frontend build not found. Run npm.cmd run build in frontend/."},
            )

    return app
