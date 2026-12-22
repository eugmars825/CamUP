"""End-to-end verification against the compiled dist/CamUP/CamUP.exe binary (server + native app window)."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT_DIR = Path(__file__).resolve().parent.parent
EXE_PATH = ROOT_DIR / "dist" / "CamUP" / "CamUP.exe"
SERVER_PORT = 18766
APP_PORT = 18767


def wait_for_health(base_url: str, timeout: float = 20.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{base_url}/api/health", timeout=2) as resp:
                if resp.status == 200:
                    return json.loads(resp.read().decode("utf-8"))
        except Exception:
            time.sleep(0.25)
    raise TimeoutError(f"CamUP.exe at {base_url} did not become healthy in time.")


def find_visible_window_for_pid(pid: int, expected_title: str) -> list[tuple[int, str]]:
    import win32gui
    import win32process

    matches: list[tuple[int, str]] = []

    def _cb(hwnd: int, _extra: object) -> bool:
        if not win32gui.IsWindowVisible(hwnd):
            return True
        _, win_pid = win32process.GetWindowThreadProcessId(hwnd)
        title = win32gui.GetWindowText(hwnd)
        if win_pid == pid and expected_title in title:
            matches.append((hwnd, title))
        return True

    win32gui.EnumWindows(_cb, None)
    return matches


def verify_server_and_playwright() -> None:
    base_url = f"http://127.0.0.1:{SERVER_PORT}"
    console_errors: list[str] = []
    page_errors: list[str] = []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        local_dst = tmp_path / "exe_backup"
        src_dir = tmp_path / "exe_card" / "DCIM" / "Camera01"
        src_dir.mkdir(parents=True)
        (src_dir / "VID_20261221_140500_00_007.insv").write_bytes(b"exe-test-clip" * 80)

        env = dict(os.environ)
        env["CAMUP_DATA_DIR"] = str(tmp_path / "data")
        env["CAMUP_DISABLE_USB_WATCHER"] = "1"
        env["CAMUP_PORT"] = str(SERVER_PORT)

        proc = subprocess.Popen(
            [str(EXE_PATH), "--mode", "server", "--host", "127.0.0.1", "--port", str(SERVER_PORT)],
            cwd=str(EXE_PATH.parent),
            env=env,
        )
        try:
            health = wait_for_health(base_url)
            assert health["db_ok"] is True, health
            assert health["rclone_available"] is True, health
            assert health["rclone_version"] == "rclone v1.76.1", health
            assert health["instapi360_available"] is True, health
            print(f"PASS: /api/health -> {json.dumps(health)}")

            with urllib.request.urlopen(f"{base_url}/api/destinations", timeout=5) as resp:
                dests = json.loads(resp.read().decode("utf-8"))["destinations"]
            assert any(d["provider"] == "drive" and d["remote_name"] == "gdrive" for d in dests)
            print(f"PASS: /api/destinations -> auto-bootstrapped gdrive ({len(dests)} total)")

            with urllib.request.urlopen(f"{base_url}/", timeout=5) as resp:
                html = resp.read().decode("utf-8")
            assert "CamUP Media Backup Console" in html
            print("PASS: GET / -> served bundled React SPA")

            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page(viewport={"width": 1280, "height": 840})
                page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errors.append(str(e)))

                page.goto(base_url, wait_until="networkidle")
                page.wait_for_selector("h1:has-text('Live Dock')")
                page.get_by_role("button", name="Switch to Daylight light theme").click()
                assert page.get_attribute("html", "data-theme") == "light"
                page.get_by_role("button", name="Switch to Darkroom dark theme").click()
                assert page.get_attribute("html", "data-theme") == "dark"

                page.get_by_role("button", name="Destinations").click()
                gdrive_row = page.locator(".registry-row", has_text="Google Drive (gdrive)")
                if gdrive_row.count() > 0:
                    g_sw = gdrive_row.first.get_by_role("switch")
                    if g_sw.get_attribute("aria-checked") == "true":
                        g_sw.click()
                        page.wait_for_timeout(200)

                page.get_by_role("button", name="Add Destination").click()
                assert page.get_by_role("button", name="Browse").is_visible()
                page.fill("#dest-name", "EXE Local Target")
                page.fill("#dest-path", str(local_dst))
                page.get_by_role("button", name="Save Destination").click()
                page.wait_for_selector("text=EXE Local Target")

                page.get_by_role("button", name="Live Dock").click()
                page.get_by_role("button", name="Ingest Local Folder").click()
                assert page.get_by_role("button", name="Browse").is_visible()
                page.fill("#ingest-folder-path", str(tmp_path / "exe_card"))
                page.fill("#ingest-label", "EXE Verification Card")
                page.get_by_role("button", name="Start Backup").click()
                page.wait_for_selector("text=1 copied, 0 skipped", timeout=15000)

                expected = local_dst / "Insta360" / "2026-12-21" / "VID_20261221_140500_00_007.insv"
                assert expected.is_file()
                assert (src_dir / "VID_20261221_140500_00_007.insv").is_file()
                print("PASS: Playwright UI + Browse buttons + ingest via CamUP.exe")
                browser.close()

            assert not console_errors, f"Console errors: {console_errors}"
            assert not page_errors, f"Page errors: {page_errors}"
            print("PASS: 0 console errors, 0 uncaught page errors")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


def verify_native_desktop_window() -> None:
    base_url = f"http://127.0.0.1:{APP_PORT}"
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        env = dict(os.environ)
        env["CAMUP_DATA_DIR"] = str(tmp_path / "data")
        env["CAMUP_DISABLE_USB_WATCHER"] = "1"
        env["CAMUP_PORT"] = str(APP_PORT)

        proc = subprocess.Popen(
            [str(EXE_PATH), "--mode", "app", "--host", "127.0.0.1", "--port", str(APP_PORT)],
            cwd=str(EXE_PATH.parent),
            env=env,
        )
        try:
            health = wait_for_health(base_url, timeout=25.0)
            assert health["status"] == "ok", health

            deadline = time.monotonic() + 15.0
            windows: list[tuple[int, str]] = []
            while time.monotonic() < deadline:
                windows = find_visible_window_for_pid(proc.pid, "CamUP")
                if windows:
                    break
                time.sleep(0.25)
            assert windows, f"No visible native Win32 window titled 'CamUP' found for PID {proc.pid}"
            print(f"PASS: Native Win32 window detected for PID {proc.pid} -> {windows}")

            req = urllib.request.Request(f"{base_url}/api/window/show", data=b"", method="POST")
            with urllib.request.urlopen(req, timeout=5) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                assert resp.status == 200 and body.get("shown") is True, body
            print(f"PASS: POST /api/window/show -> {body}")

            log_path = tmp_path / "data" / "camup.log"
            if log_path.is_file():
                log_text = log_path.read_text(encoding="utf-8", errors="replace")
                assert "Traceback" not in log_text, f"Traceback found in camup.log:\n{log_text}"
            print("PASS: camup.log clean (no Python tracebacks)")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


def main() -> int:
    if not EXE_PATH.is_file():
        raise FileNotFoundError(f"Missing compiled exe: {EXE_PATH}")
    verify_server_and_playwright()
    verify_native_desktop_window()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
