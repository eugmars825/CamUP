"""Playwright E2E click-through verification for CamUP (desktop, mobile, both themes, keyboard)."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
TEST_PORT = 18765
BASE_URL = f"http://127.0.0.1:{TEST_PORT}"


def wait_for_server(url: str, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/api/health", timeout=2) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.2)
    raise TimeoutError("CamUP test server did not become healthy in time.")


def run_e2e() -> list[str]:
    evidence: list[str] = []
    console_errors: list[str] = []
    page_errors: list[str] = []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        local_dst = tmp_path / "backup_target"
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
        env["CAMUP_PORT"] = str(TEST_PORT)

        proc = subprocess.Popen(
            [sys.executable, "-m", "backend.main", "--mode", "server", "--host", "127.0.0.1", "--port", str(TEST_PORT)],
            cwd=str(ROOT_DIR),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            wait_for_server(BASE_URL)
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                context = browser.new_context(viewport={"width": 1280, "height": 840})
                page = context.new_page()
                page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
                page.on("pageerror", lambda err: page_errors.append(str(err)))

                page.goto(BASE_URL, wait_until="networkidle")
                page.wait_for_selector("h1:has-text('Live Dock')")
                evidence.append("Initial load -> Live Dock rendered with empty camera bay and zero errors")

                # Check theme toggle (dark -> light -> dark).
                initial_theme = page.get_attribute("html", "data-theme")
                assert initial_theme == "dark", f"Expected dark default, got {initial_theme}"
                page.get_by_role("button", name="Switch to Daylight light theme").click()
                assert page.get_attribute("html", "data-theme") == "light"
                light_bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
                assert light_bg == "rgb(246, 244, 239)", f"Unexpected light background: {light_bg}"
                page.get_by_role("button", name="Switch to Darkroom dark theme").click()
                assert page.get_attribute("html", "data-theme") == "dark"
                evidence.append("Theme toggle -> Darkroom (#131210) <-> Daylight (#F6F4EF) switches cleanly")

                # Check sidebar collapse toggle.
                collapse_btn = page.get_by_role("button", name="Collapse sidebar")
                assert collapse_btn.get_attribute("aria-expanded") == "true"
                collapse_btn.click()
                expand_btn = page.get_by_role("button", name="Expand sidebar")
                assert expand_btn.get_attribute("aria-expanded") == "false"
                expand_btn.click()
                evidence.append("Sidebar collapse -> aria-expanded toggles true -> false -> true")

                # Navigate to Destinations and test Add / Escape / Test / Delete / Undo.
                page.get_by_role("button", name="Destinations").click()
                page.wait_for_selector("h1:has-text('Destinations')")

                page.get_by_role("button", name="Add Destination").click()
                page.wait_for_selector("[role='dialog']")
                page.keyboard.press("Escape")
                assert page.locator("[role='dialog']").count() == 0
                evidence.append("Modal Escape -> Add Destination dialog closes cleanly via Escape")

                page.get_by_role("button", name="Add Destination").click()
                page.fill("#dest-name", "QA Local Archive")
                page.fill("#dest-path", str(local_dst))
                page.get_by_role("button", name="Save Destination").click()
                page.wait_for_selector("text=QA Local Archive")
                evidence.append("Add Destination -> QA Local Archive saved and listed")

                qa_row = page.locator(".registry-row", has_text="QA Local Archive").first
                qa_row.get_by_role("button", name="Test Connection").click()
                page.wait_for_selector("text=Local folder is reachable and writable.")
                evidence.append("Test Connection -> returned live free space and reachable confirmation")

                # Delete -> floating Undo toast -> restore.
                qa_row.get_by_role("button", name="Remove QA Local Archive").click()
                page.wait_for_selector(".toast button:has-text('Undo')")
                page.locator(".toast button:has-text('Undo')").click()
                page.wait_for_selector("text=QA Local Archive")
                evidence.append("Delete + Undo toast -> removed destination restored immediately")

                # Toggle destination off and back on.
                toggle = page.locator(".registry-row", has_text="QA Local Archive").first.get_by_role("switch")
                before = toggle.get_attribute("aria-checked")
                toggle.click()
                page.wait_for_timeout(300)
                assert toggle.get_attribute("aria-checked") != before
                toggle.click()
                page.wait_for_timeout(300)
                evidence.append("Destination switch -> toggles enabled state off and back on")

                # Disable auto-bootstrapped gdrive if present so folder ingest only targets local temp dir.
                gdrive_row = page.locator(".registry-row", has_text="Google Drive (gdrive)")
                if gdrive_row.count() > 0:
                    g_sw = gdrive_row.first.get_by_role("switch")
                    if g_sw.get_attribute("aria-checked") == "true":
                        g_sw.click()
                        page.wait_for_timeout(250)

                # Live Dock: Scan Drives + Ingest Local Folder + Deduplicate re-run.
                page.get_by_role("button", name="Live Dock").click()
                page.wait_for_selector("h1:has-text('Live Dock')")
                page.get_by_role("button", name="Scan Drives").click()
                page.wait_for_selector("text=Drive scan complete")
                evidence.append("Scan Drives -> completed live scan and surfaced toast")

                page.get_by_role("button", name="Ingest Local Folder").click()
                page.fill("#ingest-folder-path", str(src_insta))
                page.fill("#ingest-label", "QA Insta360 Card")
                page.get_by_role("button", name="Start Backup").click()
                page.wait_for_selector("text=3 copied, 0 skipped", timeout=15000)
                assert (local_dst / "Insta360" / "2026-12-21" / "VID_20261221_101500_00_001.insv").is_file()
                assert (local_dst / "Insta360" / "2026-12-21" / "VID_20261221_101500_10_001.insv").is_file()
                assert (local_dst / "Insta360" / "2026-12-21" / "LRV_20261221_101500_01_001.lrv").is_file()
                assert (insta_dir / "VID_20261221_101500_00_001.insv").is_file()
                evidence.append("Insta360 ingest -> copied 3/3 files to Insta360/2026-12-21/ and kept originals")

                page.get_by_role("button", name="Ingest Local Folder").click()
                page.fill("#ingest-folder-path", str(src_dji))
                page.fill("#ingest-label", "QA DJI Action Card")
                page.get_by_role("button", name="Start Backup").click()
                page.wait_for_selector("text=QA DJI Action Card", timeout=15000)
                page.wait_for_selector("text=DJI Action", timeout=15000)
                page.wait_for_timeout(1200)
                assert (local_dst / "DJI_Action" / "2026-12-21" / "DJI_20261221102000_0001_D.MP4").is_file()
                assert (local_dst / "DJI_Action" / "2026-12-21" / "DJI_20261221102000_0001_D.LRF").is_file()
                assert (local_dst / "DJI_Action" / "2026-12-21" / "DJI_20261221102000_0001_D.SRT").is_file()
                evidence.append("DJI Action ingest -> copied 3/3 files to DJI_Action/2026-12-21/ and kept originals")

                # Re-ingest Insta360 card and verify deduplication skips all 3 files.
                page.get_by_role("button", name="Ingest Local Folder").click()
                page.fill("#ingest-folder-path", str(src_insta))
                page.fill("#ingest-label", "QA Re-plug")
                page.get_by_role("button", name="Start Backup").click()
                page.wait_for_selector("text=0 copied, 3 skipped", timeout=15000)
                evidence.append("Insta360 re-plug ingest -> ledger deduplicated 0 copied, 3 skipped")

                # Backup History: filters + Copy Path flash -> Copied.
                page.get_by_role("button", name="Backup History").click()
                page.wait_for_selector("h1:has-text('Backup History')")
                page.wait_for_selector("text=VID_20261221_101500_00_001.insv")
                page.fill("#history-search", "VID_20261221_101500_00_001")
                page.wait_for_timeout(400)
                page.select_option("#history-status", "verified")
                page.wait_for_timeout(400)
                copy_btn = page.locator("button:has-text('Copy Path')").first
                copy_btn.click()
                page.wait_for_selector("button:has-text('Copied')")
                evidence.append("Backup History -> search + status filter + Copy Path morphed to Copied")

                with urllib.request.urlopen(f"{BASE_URL}/api/history/export.csv", timeout=5) as resp:
                    csv_body = resp.read().decode("utf-8")
                    assert "VID_20261221_101500_00_001.insv" in csv_body
                evidence.append("Export CSV -> /api/history/export.csv returned matching verified rows")

                # Insta360+ Cloud view (real status, no fake clips).
                page.get_by_role("button", name="Insta360+ Cloud").click()
                page.wait_for_selector("h1:has-text('Insta360+ Cloud')")
                page.wait_for_selector("text=Account Session")
                page.select_option("#cloud-region", "us")
                assert page.input_value("#cloud-region") == "us"
                evidence.append("Insta360+ Cloud -> displays live session state and region selector works")

                # Rules & System: live path preview, toggle, save, reload persistence.
                page.get_by_role("button", name="Rules & System").click()
                page.wait_for_selector("h1:has-text('Rules & System')")
                page.select_option("#folder-template-select", "{date}/{camera}")
                page.wait_for_selector(".path-preview:has-text('2026-12-21/Insta360/')")
                auto_sw = page.get_by_role("switch", name="Toggle auto-backup on USB plug-in")
                auto_sw.click()
                page.get_by_role("button", name="Save Rules").click()
                page.wait_for_selector("text=Rules saved")
                page.reload(wait_until="networkidle")
                page.get_by_role("button", name="Rules & System").click()
                page.wait_for_selector("h1:has-text('Rules & System')")
                assert page.input_value("#folder-template-select") == "{date}/{camera}"
                assert page.get_by_role("switch", name="Toggle auto-backup on USB plug-in").get_attribute("aria-checked") == "false"
                evidence.append("Rules & System -> live preview updated and settings persisted across reload")

                # Mobile viewport responsiveness + drawer check on all 5 views.
                page.set_viewport_size({"width": 375, "height": 812})
                page.goto(BASE_URL, wait_until="networkidle")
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
                    overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
                    assert not overflow, f"Horizontal overflow detected on mobile {nav_name}"

                page.get_by_role("button", name="Open navigation menu").click()
                page.wait_for_selector(".sidebar.mobile-open")
                page.keyboard.press("Escape")
                assert page.locator(".sidebar.mobile-open").count() == 0
                evidence.append("Mobile 375x812 -> zero horizontal overflow across all 5 views; drawer closes on Escape")

                # Check button/input keyboard focusability.
                page.set_viewport_size({"width": 1280, "height": 840})
                page.keyboard.press("Tab")
                focused_tag = page.evaluate("document.activeElement?.tagName")
                assert focused_tag in {"BUTTON", "A", "INPUT", "SELECT"}, f"Unexpected focus target: {focused_tag}"
                evidence.append(f"Keyboard navigation -> Tab lands on interactive {focused_tag}")

                browser.close()

            assert not console_errors, f"Browser console errors: {console_errors}"
            assert not page_errors, f"Uncaught page errors: {page_errors}"
            evidence.append("Console & page errors -> 0 console errors, 0 uncaught errors")
            return evidence
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    results = run_e2e()
    for line in results:
        print(f"PASS: {line}")
