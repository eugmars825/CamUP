"""CamUP entrypoint supporting native desktop app, tray+browser, and headless server modes."""

from __future__ import annotations

import argparse
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from .api import create_app
from .config import DEFAULT_HOST, DEFAULT_PORT, IS_FROZEN, get_log_path
from .tray import TrayController


def _ensure_stdio() -> None:
    # PyInstaller --noconsole leaves stdout/stderr as None, which breaks Uvicorn tty checks.
    if sys.stdout is None or sys.stderr is None:
        log_path = get_log_path()
        try:
            if log_path.is_file() and log_path.stat().st_size > 5 * 1024 * 1024:
                backup_path = log_path.with_suffix(".log.1")
                log_path.replace(backup_path)
        except OSError:
            pass
        log_file = open(log_path, "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = log_file
        if sys.stderr is None:
            sys.stderr = log_file


def _already_running(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=0.6) as resp:
            return resp.status == 200
    except Exception:
        return False


def _request_show_window(url: str) -> bool:
    req = urllib.request.Request(f"{url}/api/window/show", data=b"", method="POST")
    try:
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            return resp.status == 200
    except Exception:
        return False


def _wait_for_server(server: uvicorn.Server, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)


def _mac_notify(title: str, body: str) -> None:
    if sys.platform != "darwin":
        return
    try:
        safe_title = title.replace("\\", "\\\\").replace('"', '\\"')
        safe_body = body.replace("\\", "\\\\").replace('"', '\\"')
        subprocess.run(
            ["osascript", "-e", f'display notification "{safe_body}" with title "{safe_title}"'],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
    except Exception:
        pass


def parse_args() -> argparse.Namespace:
    default_mode = "app" if IS_FROZEN else "server"
    parser = argparse.ArgumentParser(description="CamUP automatic USB camera backup app.")
    parser.add_argument("--mode", choices=("app", "tray", "server"), default=default_mode)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--open-browser", action="store_true")
    parser.add_argument("--silent", action="store_true")
    args, _unknown = parser.parse_known_args()
    return args


def main() -> int:
    _ensure_stdio()
    args = parse_args()
    url = f"http://{args.host}:{args.port}"

    if args.mode in {"app", "tray"} and _already_running(url):
        if not args.silent:
            if not _request_show_window(url) and args.mode == "tray":
                webbrowser.open(url)
        return 0

    if args.mode == "server":
        app = create_app()
        if args.open_browser:
            threading.Timer(1.0, lambda: webbrowser.open(url)).start()
        uvicorn.run(app, host=args.host, port=args.port, log_level="warning", log_config=None)
        return 0

    if args.mode == "tray":
        tray_ref: list[TrayController] = []
        quit_ref: list = []

        def _notify(title: str, body: str) -> None:
            if tray_ref:
                tray_ref[0].show_notification(title, body)

        app = create_app(
            on_notify=_notify,
            on_request_quit=lambda: quit_ref[0]() if quit_ref else None,
        )
        config = uvicorn.Config(app, host=args.host, port=args.port, log_level="warning", log_config=None)
        server = uvicorn.Server(config)
        server_thread = threading.Thread(target=server.run, daemon=True, name="camup-uvicorn")
        server_thread.start()
        _wait_for_server(server)

        if args.open_browser or not args.silent:
            webbrowser.open(url)

        def _quit_tray() -> None:
            app.state.ctx.shutdown()
            server.should_exit = True

        quit_ref.append(_quit_tray)

        tray = TrayController(
            url=url,
            on_scan=lambda: app.state.ctx.watcher.force_rescan(notify_arrivals=True),
            get_auto_enabled=lambda: bool(app.state.ctx.db.get_settings().get("auto_backup_enabled", True)),
            set_auto_enabled=lambda enabled: app.state.ctx.db.update_settings({"auto_backup_enabled": enabled}),
            on_quit=_quit_tray,
            get_active_job_count=lambda: app.state.ctx.engine.active_job_count() + app.state.ctx.cloud.active_job_count(),
        )
        tray_ref.append(tray)
        tray.run_blocking()
        app.state.ctx.shutdown()
        server_thread.join(timeout=5.0)
        return 0

    # Native desktop app mode: WebView2 window runs on the main thread (Windows STA requirement).
    from .desktop import DesktopWindow

    tray_ref: list[TrayController] = []
    quit_ref: list = []

    def _notify_app(title: str, body: str) -> None:
        if tray_ref:
            tray_ref[0].show_notification(title, body)
        elif sys.platform == "darwin":
            _mac_notify(title, body)

    desktop = DesktopWindow(
        url=url,
        start_hidden=args.silent,
        on_hide_to_tray=lambda: _notify_app(
            "CamUP is running in the tray",
            "USB camera auto-backup remains active. Right-click the tray icon to quit.",
        ),
    )

    app = create_app(
        on_notify=_notify_app,
        on_show_window=desktop.show_window,
        on_pick_folder=desktop.pick_folder,
        on_apply_appearance=desktop.apply_appearance,
        on_window_control=desktop.control_window,
        on_request_quit=lambda: quit_ref[0]() if quit_ref else None,
    )
    config = uvicorn.Config(app, host=args.host, port=args.port, log_level="warning", log_config=None)
    server = uvicorn.Server(config)
    server_thread = threading.Thread(target=server.run, daemon=True, name="camup-uvicorn")
    server_thread.start()
    _wait_for_server(server)

    def _quit_all() -> None:
        app.state.ctx.shutdown()
        desktop.quit()
        server.should_exit = True

    quit_ref.append(_quit_all)

    tray: TrayController | None = None
    tray_thread: threading.Thread | None = None
    if sys.platform == "win32":
        tray = TrayController(
            url=url,
            on_scan=lambda: app.state.ctx.watcher.force_rescan(notify_arrivals=True),
            get_auto_enabled=lambda: bool(app.state.ctx.db.get_settings().get("auto_backup_enabled", True)),
            set_auto_enabled=lambda enabled: app.state.ctx.db.update_settings({"auto_backup_enabled": enabled}),
            on_quit=_quit_all,
            on_open=desktop.show_window,
            get_active_job_count=lambda: app.state.ctx.engine.active_job_count() + app.state.ctx.cloud.active_job_count(),
        )
        tray_ref.append(tray)
        tray_thread = threading.Thread(target=tray.run_blocking, daemon=True, name="camup-tray")
        tray_thread.start()

    try:
        desktop.run_blocking()
    finally:
        app.state.ctx.shutdown()
        if tray:
            tray.stop()
        server.should_exit = True
        if tray_thread:
            tray_thread.join(timeout=3.0)
        server_thread.join(timeout=5.0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
