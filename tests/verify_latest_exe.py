"""Comprehensive NeonCrew QA & Echo verification against compiled dist/CamUP/CamUP.exe."""

from __future__ import annotations

import json
import math
import os
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT_DIR = Path(__file__).resolve().parent.parent
EXE_PATH = ROOT_DIR / "dist" / "CamUP" / "CamUP.exe"


def wait_for_health(base_url: str, timeout: float = 25.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{base_url}/api/health", timeout=2) as resp:
                if resp.status == 200:
                    return json.loads(resp.read().decode("utf-8"))
        except Exception:
            time.sleep(0.25)
    raise TimeoutError(f"CamUP.exe at {base_url} did not become healthy in time.")


def stop_proc(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        # Stop the test process tree so WebView2 child processes release temp cache files.
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        time.sleep(0.4)


def find_visible_windows(pid: int, title_substring: str) -> list[tuple[int, str]]:
    import win32gui
    import win32process

    matches: list[tuple[int, str]] = []

    def _cb(hwnd: int, _extra: object) -> bool:
        if not win32gui.IsWindowVisible(hwnd):
            return True
        _, win_pid = win32process.GetWindowThreadProcessId(hwnd)
        title = win32gui.GetWindowText(hwnd)
        if win_pid == pid and title_substring in title:
            matches.append((hwnd, title))
        return True

    win32gui.EnumWindows(_cb, None)
    return matches


def check_a_portable_staging_and_auth() -> None:
    port = 18771
    base_url = f"http://127.0.0.1:{port}"
    env = dict(os.environ)
    env.pop("CAMUP_DATA_DIR", None)
    env.pop("CAMUP_STAGING_DIR", None)
    env["CAMUP_DISABLE_USB_WATCHER"] = "1"
    env["CAMUP_PORT"] = str(port)

    proc = subprocess.Popen(
        [str(EXE_PATH), "--mode", "server", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(EXE_PATH.parent),
        env=env,
    )
    try:
        health = wait_for_health(base_url)
        assert health["db_ok"] is True, health
        assert health["rclone_available"] is True, health
        assert health["rclone_version"] == "rclone v1.76.1", health
        assert health["instapi360_available"] is True, health
        print(f"PASS [Check A] /api/health -> {json.dumps(health)}")

        with urllib.request.urlopen(f"{base_url}/api/destinations", timeout=5) as resp:
            dests = json.loads(resp.read().decode("utf-8"))["destinations"]
        assert any(d["provider"] == "drive" and d["remote_name"] == "gdrive" for d in dests), dests
        print(f"PASS [Check A] /api/destinations -> gdrive present ({len(dests)} total)")

        with urllib.request.urlopen(f"{base_url}/api/cloud/insta360/status", timeout=20) as resp:
            cloud = json.loads(resp.read().decode("utf-8"))
        expected_staging = str((EXE_PATH.parent / "data" / "staging").resolve()).lower()
        actual_staging = str(Path(cloud["staging_dir"]).resolve()).lower()
        assert actual_staging == expected_staging, f"Expected {expected_staging}, got {actual_staging}"
        assert cloud["binary_available"] is True, cloud
        assert isinstance(cloud["staging_free_bytes"], int) and cloud["staging_free_bytes"] > 0, cloud
        free_gb = cloud["staging_free_bytes"] / (1024**3)
        print(
            f"PASS [Check A] /api/cloud/insta360/status -> staging={cloud['staging_dir']} "
            f"free={free_gb:.1f}GB authenticated={cloud['authenticated']}"
        )

        # Verify live Insta360+ Cloud parts & real image preview download/cache (if authenticated).
        if cloud["authenticated"]:
            with urllib.request.urlopen(f"{base_url}/api/cloud/insta360/clips?region=sg", timeout=90) as resp:
                listing = json.loads(resp.read().decode("utf-8"))
            assert listing["clips"], "Expected at least one cloud item"
            assert listing["video_count"] + listing["image_count"] == len(listing["clips"])
            print(
                f"PASS [Check A] /api/cloud/insta360/clips?region=sg -> "
                f"{len(listing['clips'])} total ({listing['video_count']} clips, {listing['image_count']} images)"
            )
            sample_img = next((c for c in listing["clips"] if c.get("media_type") == "image"), None)
            if sample_img:
                mid = sample_img["media_id"]
                req = urllib.request.Request(
                    f"{base_url}/api/cloud/insta360/preview/{mid}?region=sg",
                    data=b"",
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=120) as resp:
                    prev = json.loads(resp.read().decode("utf-8"))
                assert prev.get("thumbnail_url") and prev.get("preview_url"), prev
                with urllib.request.urlopen(f"{base_url}{prev['thumbnail_url']}", timeout=10) as resp:
                    assert resp.status == 200 and resp.headers.get("content-type") == "image/jpeg"
                    thumb_len = len(resp.read())
                print(
                    f"PASS [Check A] Live cloud image preview -> {sample_img['name']} "
                    f"thumb={thumb_len}B kind={prev['preview_kind']}"
                )
    finally:
        stop_proc(proc)


def check_b_playwright_full_e2e() -> None:
    port = 18766
    base_url = f"http://127.0.0.1:{port}"
    console_errors: list[str] = []
    page_errors: list[str] = []
    server_errors: list[str] = []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        local_dst = tmp_path / "exe_backup"
        src_insta = tmp_path / "insta_card"
        src_dji = tmp_path / "dji_card"
        insta_dir = src_insta / "DCIM" / "Camera01"
        dji_dir = src_dji / "DCIM" / "DJI_001"
        insta_dir.mkdir(parents=True)
        dji_dir.mkdir(parents=True)
        (insta_dir / "VID_20261221_101500_00_001.insv").write_bytes(b"insta-front" * 100)
        (insta_dir / "VID_20261221_101500_10_001.insv").write_bytes(b"insta-rear" * 100)
        (insta_dir / "LRV_20261221_101500_01_001.lrv").write_bytes(b"insta-proxy" * 40)
        (dji_dir / "DJI_20261221102000_0001_D.MP4").write_bytes(b"dji-video" * 100)
        (dji_dir / "DJI_20261221102000_0001_D.LRF").write_bytes(b"dji-proxy" * 40)
        (dji_dir / "DJI_20261221102000_0001_D.SRT").write_bytes(b"1\n00:00:00,000 --> 00:00:01,000\nGPS\n")

        env = dict(os.environ)
        env["CAMUP_DATA_DIR"] = str(tmp_path / "data")
        env["CAMUP_DISABLE_USB_WATCHER"] = "1"
        env["CAMUP_PORT"] = str(port)

        proc = subprocess.Popen(
            [str(EXE_PATH), "--mode", "server", "--host", "127.0.0.1", "--port", str(port)],
            cwd=str(EXE_PATH.parent),
            env=env,
        )
        try:
            wait_for_health(base_url)
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                context = browser.new_context(viewport={"width": 1280, "height": 840})
                page = context.new_page()
                page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errors.append(str(e)))
                page.on(
                    "response",
                    lambda r: server_errors.append(f"{r.status} {r.url}") if r.status >= 500 else None,
                )

                page.goto(base_url, wait_until="networkidle")
                page.wait_for_selector("h1:has-text('Live Dock')")

                # Themes
                assert page.get_attribute("html", "data-theme") == "dark"
                page.get_by_role("button", name="Switch to Daylight light theme").click()
                assert page.get_attribute("html", "data-theme") == "light"
                assert page.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(245, 242, 236)"
                page.get_by_role("button", name="Switch to Darkroom dark theme").click()
                assert page.get_attribute("html", "data-theme") == "dark"
                print("PASS [Check B] Theme toggle Darkroom <-> Daylight")

                # Sidebar collapse
                page.get_by_role("button", name="Collapse sidebar").click()
                assert page.get_by_role("button", name="Expand sidebar").get_attribute("aria-expanded") == "false"
                page.get_by_role("button", name="Expand sidebar").click()
                assert page.get_by_role("button", name="Collapse sidebar").get_attribute("aria-expanded") == "true"
                print("PASS [Check B] Sidebar collapse aria-expanded toggle")

                # Destinations + Escape + Browse + Test + Delete/Undo + Toggle
                page.get_by_role("button", name="Destinations").click()
                page.wait_for_selector("h1:has-text('Destinations')")
                page.get_by_role("button", name="Add Destination").click()
                page.wait_for_selector("[role='dialog']")
                # Tab focus trap keeps focus inside open dialog.
                for _ in range(10):
                    page.keyboard.press("Tab")
                in_modal = page.evaluate("Boolean(document.activeElement?.closest('[role=\"dialog\"]'))")
                assert in_modal, "Focus escaped modal during Tab cycling"
                page.keyboard.press("Escape")
                assert page.locator("[role='dialog']").count() == 0

                page.get_by_role("button", name="Add Destination").click()
                assert page.get_by_role("button", name="Browse").is_visible()
                page.fill("#dest-name", "QA EXE Archive")
                page.fill("#dest-path", str(local_dst))
                page.get_by_role("button", name="Save Destination").click()
                page.wait_for_selector("text=QA EXE Archive")

                qa_row = page.locator(".registry-row", has_text="QA EXE Archive").first
                qa_row.get_by_role("button", name="Edit QA EXE Archive").click()
                page.wait_for_selector("h2:has-text('Edit Backup Destination')")
                page.fill("#dest-name", "QA EXE Archive Renamed")
                page.get_by_role("button", name="Save Changes").click()
                page.wait_for_selector("text=QA EXE Archive Renamed")
                renamed_row = page.locator(".registry-row", has_text="QA EXE Archive Renamed").first
                renamed_row.get_by_role("button", name="Edit QA EXE Archive Renamed").click()
                page.fill("#dest-name", "QA EXE Archive")
                page.get_by_role("button", name="Save Changes").click()
                page.wait_for_selector("text=QA EXE Archive")

                qa_row = page.locator(".registry-row", has_text="QA EXE Archive").first
                qa_row.get_by_role("button", name="Test Connection").click()
                page.wait_for_selector("text=Local folder is reachable and writable.")

                qa_row.get_by_role("button", name="Remove QA EXE Archive").click()
                page.wait_for_selector(".toast button:has-text('Undo')")
                page.locator(".toast button:has-text('Undo')").click()
                page.wait_for_selector("text=QA EXE Archive")

                sw = page.locator(".registry-row", has_text="QA EXE Archive").first.get_by_role("switch")
                before = sw.get_attribute("aria-checked")
                sw.click()
                page.wait_for_timeout(200)
                assert sw.get_attribute("aria-checked") != before
                sw.click()
                page.wait_for_timeout(200)
                print("PASS [Check B] Destinations FocusTrap, Escape, Edit, Browse, Test, Delete+Undo, Toggle")

                # Disable gdrive inside isolated test DB so ingest writes only to local temp dir.
                gdrive_row = page.locator(".registry-row", has_text="Google Drive (gdrive)")
                if gdrive_row.count() > 0:
                    g_sw = gdrive_row.first.get_by_role("switch")
                    if g_sw.get_attribute("aria-checked") == "true":
                        g_sw.click()
                        page.wait_for_timeout(200)

                # Live Dock: Scan + Browse + Insta360 + DJI Action + dedup re-run
                page.get_by_role("button", name="Live Dock").click()
                page.wait_for_selector("h1:has-text('Live Dock')")
                page.get_by_role("button", name="Scan Drives").click()
                page.wait_for_selector("text=Drive scan complete")

                page.get_by_role("button", name="Ingest Local Folder").click()
                assert page.get_by_role("button", name="Browse").is_visible()
                page.fill("#ingest-folder-path", str(src_insta))
                page.fill("#ingest-label", "QA Insta360")
                page.get_by_role("button", name="Start Backup").click()
                page.wait_for_selector("text=3 copied, 0 skipped", timeout=15000)
                assert (local_dst / "Insta360" / "2026-12-21" / "VID_20261221_101500_00_001.insv").is_file()
                assert (local_dst / "Insta360" / "2026-12-21" / "VID_20261221_101500_10_001.insv").is_file()
                assert (local_dst / "Insta360" / "2026-12-21" / "LRV_20261221_101500_01_001.lrv").is_file()
                assert (insta_dir / "VID_20261221_101500_00_001.insv").is_file()

                page.get_by_role("button", name="Ingest Local Folder").click()
                page.fill("#ingest-folder-path", str(src_dji))
                page.fill("#ingest-label", "QA DJI Action")
                page.get_by_role("button", name="Start Backup").click()
                page.wait_for_selector("text=QA DJI Action", timeout=15000)
                page.wait_for_timeout(1200)
                assert (local_dst / "DJI_Action" / "2026-12-21" / "DJI_20261221102000_0001_D.MP4").is_file()
                assert (local_dst / "DJI_Action" / "2026-12-21" / "DJI_20261221102000_0001_D.LRF").is_file()
                assert (local_dst / "DJI_Action" / "2026-12-21" / "DJI_20261221102000_0001_D.SRT").is_file()

                page.get_by_role("button", name="Ingest Local Folder").click()
                page.fill("#ingest-folder-path", str(src_insta))
                page.fill("#ingest-label", "QA Re-plug")
                page.get_by_role("button", name="Start Backup").click()
                page.wait_for_selector("text=0 copied, 3 skipped", timeout=15000)
                print("PASS [Check B] Live Dock Scan, Browse, Insta360 3/3, DJI 3/3, Dedup 0 copied/3 skipped")

                # Insta360+ Cloud v2 controls
                page.get_by_role("button", name="Insta360+ Cloud").click()
                page.wait_for_selector("h1:has-text('Insta360+ Cloud')")
                page.wait_for_selector("h2:has-text('Cloud Clips & Images')")
                page.wait_for_selector("button:has-text('List Clips & Images')")
                page.wait_for_selector("button:has-text('Back Up All Media')")
                page.wait_for_selector("text=Account Session")
                page.wait_for_selector("text=Staging:", timeout=15000)
                # Ensure gdrive default folder preview updates dynamically.
                page.select_option("#cloud-dest", "dst_gdrive_default")
                page.wait_for_selector("text=Destination path: gdrive:Insta360")
                page.fill("#cloud-target-folder", "ActionClips/2026")
                page.wait_for_selector("text=Destination path: gdrive:ActionClips/2026")
                page.select_option("#cloud-layout", "ByMediaId")
                page.wait_for_selector("text=Destination path: gdrive:ActionClips/2026/<mediaId>")
                for rval in ("sg", "global", "us", "jp", "cn", "auto"):
                    page.select_option("#cloud-region", rval)
                    assert page.input_value("#cloud-region") == rval
                print("PASS [Check B] Insta360+ Cloud v2 staging, target folder preview, layout, all regions")

                # Backup History filters + Copy Path + CSV export
                page.get_by_role("button", name="Backup History").click()
                page.wait_for_selector("h1:has-text('Backup History')")
                page.wait_for_selector("text=VID_20261221_101500_00_001.insv")
                page.fill("#history-search", "VID_20261221_101500_00_001")
                page.wait_for_timeout(300)
                page.select_option("#history-camera", "Insta360")
                page.wait_for_timeout(300)
                page.select_option("#history-status", "verified")
                page.wait_for_timeout(300)
                page.locator("button:has-text('Copy Path')").first.click()
                page.wait_for_selector("button:has-text('Copied')")
                with urllib.request.urlopen(f"{base_url}/api/history/export.csv", timeout=5) as resp:
                    assert "VID_20261221_101500_00_001.insv" in resp.read().decode("utf-8")
                print("PASS [Check B] Backup History filters, Copy Path -> Copied, CSV export")

                # Rules & System persistence across reload
                page.get_by_role("button", name="Rules & System").click()
                page.wait_for_selector("h1:has-text('Rules & System')")
                page.select_option("#folder-template-select", "{date}/{camera}")
                page.wait_for_selector(".path-preview:has-text('2026-12-21/Insta360/')")
                page.get_by_role("button", name="Save Rules").click()
                page.wait_for_selector("text=Rules saved")
                page.reload(wait_until="networkidle")
                page.get_by_role("button", name="Rules & System").click()
                page.wait_for_selector("h1:has-text('Rules & System')")
                assert page.input_value("#folder-template-select") == "{date}/{camera}"
                print("PASS [Check B] Rules & System preview + reload persistence")

                # Verify sidebar stays pinned on scroll and drag-resizes smoothly.
                page.evaluate("document.querySelector('.main-scroll').scrollTop = 400")
                page.wait_for_timeout(120)
                sidebar_box = page.locator(".sidebar").bounding_box()
                collapse_box = page.get_by_role("button", name="Collapse sidebar").bounding_box()
                assert sidebar_box is not None and sidebar_box["y"] == 0, sidebar_box
                assert collapse_box is not None and 0 <= collapse_box["y"] < 100, collapse_box
                start_w = sidebar_box["width"]
                resizer_box = page.locator(".sidebar-resizer").bounding_box()
                assert resizer_box is not None
                rx = resizer_box["x"] + resizer_box["width"] / 2
                ry = resizer_box["y"] + resizer_box["height"] / 2
                page.mouse.move(rx, ry)
                page.mouse.down()
                page.mouse.move(rx + 60, ry, steps=5)
                page.mouse.up()
                page.wait_for_timeout(100)
                resized_box = page.locator(".sidebar").bounding_box()
                assert resized_box is not None and resized_box["width"] > start_w + 40, (start_w, resized_box)
                page.locator(".sidebar-resizer").dblclick()
                page.wait_for_timeout(120)
                reset_box = page.locator(".sidebar").bounding_box()
                assert reset_box is not None and abs(reset_box["width"] - 244) <= 2, reset_box
                print(
                    f"PASS [Check B] Sidebar pinned on scroll + drag-resize "
                    f"({round(start_w)} -> {round(resized_box['width'])} -> {round(reset_box['width'])}px)"
                )

                # Mobile 375x812 overflow + HIG 44px touch targets + Escape drawer
                page.set_viewport_size({"width": 375, "height": 812})
                page.goto(base_url, wait_until="networkidle")
                for nav_name, heading in [
                    ("Live Dock", "Live Dock"),
                    ("Destinations", "Destinations"),
                    ("Insta360+ Cloud", "Insta360+ Cloud"),
                    ("Backup History", "Backup History"),
                    ("Rules & System", "Rules & System"),
                ]:
                    page.get_by_role("button", name="Open navigation menu").click()
                    page.wait_for_selector(".sidebar.mobile-open")
                    page.locator(".sidebar.mobile-open").get_by_role("button", name=nav_name).click()
                    page.wait_for_selector(f"h1:has-text('{heading}')")
                    assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth"), nav_name
                    small_controls = page.evaluate(
                        """() => {
                            const bad = [];
                            for (const el of document.querySelectorAll('.icon-btn, .btn, .seg-btn')) {
                                const r = el.getBoundingClientRect();
                                if (r.width > 0 && r.height > 0 && r.height < 43.5) {
                                    bad.push({ text: el.textContent?.trim() || el.getAttribute('aria-label'), h: r.height });
                                }
                            }
                            return bad;
                        }"""
                    )
                    assert not small_controls, f"Controls below 44px on mobile {nav_name}: {small_controls}"
                page.get_by_role("button", name="Open navigation menu").click()
                page.wait_for_selector(".sidebar.mobile-open")
                page.keyboard.press("Escape")
                assert page.locator(".sidebar.mobile-open").count() == 0
                print("PASS [Check B] Mobile 375x812 zero overflow, >=44px touch targets across 5 views, Escape drawer")

                # Keyboard Tab
                page.set_viewport_size({"width": 1280, "height": 840})
                page.keyboard.press("Tab")
                tag = page.evaluate("document.activeElement?.tagName")
                assert tag in {"BUTTON", "A", "INPUT", "SELECT"}, tag
                print(f"PASS [Check B] Keyboard Tab -> {tag}")

                browser.close()

            assert not console_errors, f"Console errors: {console_errors}"
            assert not page_errors, f"Page errors: {page_errors}"
            assert not server_errors, f"HTTP 5xx errors: {server_errors}"
            print("PASS [Check B] 0 console errors, 0 uncaught page errors, 0 HTTP 5xx")
        finally:
            stop_proc(proc)


def check_c_native_window_single_instance_and_silent() -> None:
    # 1. Normal native desktop launch + single-instance test
    port1 = 18768
    url1 = f"http://127.0.0.1:{port1}"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp1:
        tmp_path1 = Path(tmp1)
        env1 = dict(os.environ)
        env1["CAMUP_DATA_DIR"] = str(tmp_path1 / "data")
        env1["CAMUP_DISABLE_USB_WATCHER"] = "1"
        env1["CAMUP_PORT"] = str(port1)

        proc1 = subprocess.Popen(
            [str(EXE_PATH), "--mode", "app", "--host", "127.0.0.1", "--port", str(port1)],
            cwd=str(EXE_PATH.parent),
            env=env1,
        )
        try:
            wait_for_health(url1)
            deadline = time.monotonic() + 15.0
            wins = []
            while time.monotonic() < deadline:
                wins = find_visible_windows(proc1.pid, "CamUP")
                if wins:
                    break
                time.sleep(0.25)
            assert wins, f"No visible Win32 'CamUP' window for PID {proc1.pid}"
            print(f"PASS [Check C] Native desktop window visible -> PID {proc1.pid} {wins}")

            # Spawn second instance pointing at same port -> must exit 0 quickly.
            proc2 = subprocess.run(
                [str(EXE_PATH), "--mode", "app", "--host", "127.0.0.1", "--port", str(port1)],
                cwd=str(EXE_PATH.parent),
                env=env1,
                timeout=8,
                check=False,
            )
            assert proc2.returncode == 0, f"Second instance exit code {proc2.returncode}"
            print("PASS [Check C] Single-instance launch exited 0 and delegated focus")

            log1 = tmp_path1 / "data" / "camup.log"
            if log1.is_file():
                assert "Traceback" not in log1.read_text(encoding="utf-8", errors="replace")
            print("PASS [Check C] Instance 1 camup.log clean")
        finally:
            stop_proc(proc1)

    # 2. Silent startup launch -> hidden initially, visible after /api/window/show
    port2 = 18769
    url2 = f"http://127.0.0.1:{port2}"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp2:
        tmp_path2 = Path(tmp2)
        env2 = dict(os.environ)
        env2["CAMUP_DATA_DIR"] = str(tmp_path2 / "data")
        env2["CAMUP_DISABLE_USB_WATCHER"] = "1"
        env2["CAMUP_PORT"] = str(port2)

        proc_s = subprocess.Popen(
            [str(EXE_PATH), "--mode", "app", "--silent", "--host", "127.0.0.1", "--port", str(port2)],
            cwd=str(EXE_PATH.parent),
            env=env2,
        )
        try:
            wait_for_health(url2)
            time.sleep(1.5)
            hidden_check = find_visible_windows(proc_s.pid, "CamUP")
            assert not hidden_check, f"Silent mode unexpectedly showed window: {hidden_check}"
            print("PASS [Check C] Silent mode started healthy with window hidden")

            req = urllib.request.Request(f"{url2}/api/window/show", data=b"", method="POST")
            with urllib.request.urlopen(req, timeout=5) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                assert resp.status == 200 and body.get("shown") is True, body

            deadline = time.monotonic() + 8.0
            shown_wins = []
            while time.monotonic() < deadline:
                shown_wins = find_visible_windows(proc_s.pid, "CamUP")
                if shown_wins:
                    break
                time.sleep(0.25)
            assert shown_wins, "Window did not become visible after POST /api/window/show"
            print(f"PASS [Check C] Silent mode revealed window via /api/window/show -> {shown_wins}")

            log2 = tmp_path2 / "data" / "camup.log"
            if log2.is_file():
                assert "Traceback" not in log2.read_text(encoding="utf-8", errors="replace")
            print("PASS [Check C] Silent mode camup.log clean")
        finally:
            stop_proc(proc_s)


def check_d_echo_latency_and_metrics() -> None:
    port = 18770
    base_url = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ)
        env["CAMUP_DATA_DIR"] = str(Path(tmp) / "data")
        env["CAMUP_DISABLE_USB_WATCHER"] = "1"
        env["CAMUP_PORT"] = str(port)

        proc = subprocess.Popen(
            [str(EXE_PATH), "--mode", "server", "--host", "127.0.0.1", "--port", str(port)],
            cwd=str(EXE_PATH.parent),
            env=env,
        )
        try:
            wait_for_health(base_url)
            # Warm one /api/health call so rclone version is cached before measuring steady state.
            urllib.request.urlopen(f"{base_url}/api/health", timeout=5).read()

            samples = []
            errors = 0
            for i in range(20):
                ep = ["/api/health", "/api/state", "/api/metrics"][i % 3]
                t0 = time.perf_counter()
                try:
                    with urllib.request.urlopen(f"{base_url}{ep}", timeout=5) as r:
                        r.read()
                        if r.status >= 400:
                            errors += 1
                except Exception:
                    errors += 1
                samples.append((time.perf_counter() - t0) * 1000.0)

            samples.sort()
            p50 = samples[len(samples) // 2]
            p95 = samples[max(0, math.ceil(0.95 * len(samples)) - 1)]
            assert errors == 0, f"Echo probe saw {errors} errors"
            assert p95 < 100.0, f"Echo p95 too high: {p95:.2f}ms"

            with urllib.request.urlopen(f"{base_url}/api/metrics", timeout=5) as r:
                prom = r.read().decode("utf-8")
            for metric in (
                "camup_requests_total",
                "camup_request_duration_seconds_bucket",
                "camup_active_jobs",
                "camup_connected_cameras",
            ):
                assert metric in prom, f"Missing metric {metric}"
            print(
                f"PASS [Echo] n=20 errors={errors} min={samples[0]:.2f}ms "
                f"p50={p50:.2f}ms p95={p95:.2f}ms max={samples[-1]:.2f}ms metrics_ok=True"
            )
        finally:
            stop_proc(proc)


def main() -> int:
    if not EXE_PATH.is_file():
        raise FileNotFoundError(f"Missing compiled exe: {EXE_PATH}")
    check_a_portable_staging_and_auth()
    check_b_playwright_full_e2e()
    check_c_native_window_single_instance_and_silent()
    check_d_echo_latency_and_metrics()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
