"""Playwright E2E click-through verification for CamUP (desktop, mobile, glass materials, themes, keyboard)."""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
TEST_PORT = 18765
BASE_URL = f"http://127.0.0.1:{TEST_PORT}"
DEFAULT_ARTIFACT_DIR = Path(
    os.environ.get("CAMUP_E2E_ARTIFACT_DIR")
    or (Path(tempfile.gettempdir()) / "camup_e2e_artifacts")
)

# Valid 1x1 PNG used for mocked media thumbnails and previews.
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
MATERIALS = [
    ("mica", "Mica"),
    ("mica_alt", "Mica Alt"),
    ("acrylic", "Acrylic"),
    ("solid", "Solid"),
]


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


def sample_min_opacity(page: Any, action_js: str) -> float:
    """Measure the lowest computed opacity of visible shell/view containers right after a JS action."""
    return float(
        page.evaluate(
            """async (js) => {
                const fn = new Function(js);
                let minOp = 1;
                const check = () => {
                    for (const sel of ['.app-shell', '.main-area', '.view-enter']) {
                        const el = document.querySelector(sel);
                        if (!el) continue;
                        const op = parseFloat(getComputedStyle(el).opacity);
                        if (!Number.isNaN(op) && op < minOp) minOp = op;
                    }
                };
                fn();
                check();
                await new Promise(r => requestAnimationFrame(() => { check(); requestAnimationFrame(() => { check(); r(); }); }));
                return minOp;
            }""",
            action_js,
        )
    )


def select_material(
    page: Any,
    trigger_id: str,
    value: str,
    label: str,
    appearance_calls: list[tuple[int, dict[str, Any]]],
) -> None:
    """Open a MaterialMenu popover, select an option, and verify dataset + POST /api/window/appearance."""
    before_count = len(appearance_calls)
    trigger = page.locator(f"#{trigger_id}")
    trigger.click()
    listbox = page.locator(f"#{trigger_id}-listbox")
    listbox.wait_for(state="visible")
    assert trigger.get_attribute("aria-expanded") == "true", f"{trigger_id} did not expand"

    option = listbox.get_by_role("option", name=label, exact=False).first
    option.click()
    page.wait_for_timeout(120)

    assert trigger.get_attribute("aria-expanded") == "false", f"{trigger_id} did not close after selecting {label}"
    assert page.get_attribute("html", "data-material") == value, (
        f"Expected html[data-material]={value}, got {page.get_attribute('html', 'data-material')}"
    )

    deadline = time.monotonic() + 3.0
    while len(appearance_calls) <= before_count and time.monotonic() < deadline:
        page.wait_for_timeout(50)
    assert len(appearance_calls) > before_count, f"POST /api/window/appearance not sent for {value}"
    status, payload = appearance_calls[-1]
    assert status == 200, f"Expected HTTP 200 from /api/window/appearance, got {status}"
    assert payload.get("material") == value, f"Expected payload material={value}, got {payload}"


def check_mobile_hit_targets(page: Any, view_name: str) -> None:
    """Assert visible interactive controls on 375x812 meet Apple HIG >= 44px touch target on height."""
    undersized = page.evaluate(
        """() => {
            const bad = [];
            const els = Array.from(document.querySelectorAll('a, button, input, select, [role="switch"], [role="tab"]'));
            for (const el of els) {
                if (el.disabled || el.getAttribute('aria-hidden') === 'true') continue;
                const style = getComputedStyle(el);
                if (style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity) === 0) continue;
                if (el.closest('[aria-hidden="true"]')) continue;
                if (el.classList.contains('skip-link')) continue;
                const rect = el.getBoundingClientRect();
                if (rect.width === 0 || rect.height === 0) continue;
                let h = rect.height;
                let w = rect.width;
                const before = getComputedStyle(el, '::before');
                if (el.classList.contains('switch') && before && before.content !== 'none') {
                    const top = parseFloat(before.top) || 0;
                    const bottom = parseFloat(before.bottom) || 0;
                    const left = parseFloat(before.left) || 0;
                    const right = parseFloat(before.right) || 0;
                    h = Math.max(h, rect.height - top - bottom);
                    w = Math.max(w, rect.width - left - right);
                }
                if (el.classList.contains('btn-link')) {
                    // Inline prose links keep line flow while we still flag tiny standalone buttons.
                    continue;
                }
                if (h < 43.5 || w < 43.5) {
                    bad.push({
                        tag: el.tagName,
                        text: (el.innerText || el.getAttribute('aria-label') || el.id || '').trim().slice(0, 40),
                        w: Math.round(w * 10) / 10,
                        h: Math.round(h * 10) / 10,
                    });
                }
            }
            return bad;
        }"""
    )
    assert not undersized, f"Undersized mobile touch targets (<44px) on {view_name}: {undersized}"


def verify_appearance_listener(page: Any, appearance_calls: list[tuple[int, dict[str, Any]]]) -> None:
    def on_response(resp: Any) -> None:
        if resp.url.endswith("/api/window/appearance") and resp.request.method == "POST":
            try:
                body = json.loads(resp.request.post_data or "{}")
            except Exception:
                body = {}
            appearance_calls.append((resp.status, body))

    page.on("response", on_response)


def run_mocked_empty_destinations_flow(browser: Any, evidence: list[str], console_errors: list[str], page_errors: list[str]) -> None:
    """Verify 0-destination banners, empty-state buttons, and truly empty History state deterministically."""
    context = browser.new_context(viewport={"width": 1280, "height": 840})
    page = context.new_page()
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
    page.on("pageerror", lambda err: page_errors.append(str(err)))

    empty_state = {
        "version": "1.0.0",
        "uptime_seconds": 10,
        "devices": [],
        "destinations": [],
        "jobs": [],
        "settings": {
            "auto_backup_enabled": True,
            "folder_template": "{camera}/{date}",
            "include_proxies": True,
            "include_telemetry_raw": True,
            "rclone_transfers": 4,
            "bandwidth_limit_mbps": 0,
            "ignored_volumes": [],
            "custom_camera_rules": [],
        },
        "autostart": {"supported": True, "enabled": False, "command": "CamUP.exe --tray", "platform": "win32"},
        "ledger_totals": {"files": 0, "bytes": 0},
        "rclone_available": True,
        "instapi360_available": True,
    }

    page.route("**/api/state", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(empty_state)))
    page.route(
        "**/api/history?*",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"items": [], "total": 0, "ledger_totals": {"files": 0, "bytes": 0}}),
        ),
    )
    page.route(
        "**/api/cloud/insta360/status",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(
                {
                    "binary_available": True,
                    "authenticated": False,
                    "account": None,
                    "browser_path": r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                    "staging_dir": r"C:\Temp\camup",
                    "staging_free_bytes": 10 * 1024**3,
                    "message": "Not signed in.",
                }
            ),
        ),
    )
    page.route(
        "**/api/destinations/rclone-remotes",
        lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps({"remotes": ["gdrive"]})),
    )

    page.goto(BASE_URL, wait_until="networkidle")
    page.wait_for_selector("h1:has-text('Live Dock')")
    page.wait_for_selector("text=No active backup destination.")

    # Banner Open Destinations navigates cleanly.
    page.locator(".inline-banner.warning button:has-text('Open Destinations')").click()
    page.wait_for_selector("h1:has-text('Destinations')")
    page.wait_for_selector("text=No backup destinations configured")
    page.get_by_role("button", name="Add First Destination").click()
    page.wait_for_selector("[role='dialog']")
    page.keyboard.press("Escape")
    assert page.locator("[role='dialog']").count() == 0
    evidence.append("0-dest Destinations -> Add First Destination opens modal and Escape closes")

    # Live Dock Choose Local Folder + Open Destinations inside modal.
    page.get_by_role("button", name="Live Dock").click()
    page.wait_for_selector("h1:has-text('Live Dock')")
    page.get_by_role("button", name="Choose Local Folder").click()
    modal = page.locator("[role='dialog']")
    modal.wait_for(state="visible")
    modal.get_by_role("button", name="Open Destinations").click()
    assert page.locator("[role='dialog']").count() == 0
    page.wait_for_selector("h1:has-text('Destinations')")
    evidence.append("0-dest Live Dock -> Choose Local Folder warning Open Destinations closes modal and navigates")

    # Insta360+ Cloud warning banner Open Destinations.
    page.get_by_role("button", name="Insta360+ Cloud").click()
    page.wait_for_selector("h1:has-text('Insta360+ Cloud')")
    page.wait_for_selector("text=No backup destination configured.")
    page.locator(".inline-banner.warning button:has-text('Open Destinations')").click()
    page.wait_for_selector("h1:has-text('Destinations')")
    evidence.append("0-dest Cloud -> warning banner Open Destinations navigates cleanly")

    # Backup History truly empty state Open Live Dock.
    page.get_by_role("button", name="Backup History").click()
    page.wait_for_selector("h1:has-text('Backup History')")
    page.wait_for_selector("text=No matching backup entries")
    page.get_by_role("button", name="Open Live Dock").click()
    page.wait_for_selector("h1:has-text('Live Dock')")
    evidence.append("0-dest History -> truly empty state Open Live Dock navigates cleanly")

    context.close()


def run_mocked_hardware_and_cloud_flow(
    browser: Any,
    evidence: list[str],
    console_errors: list[str],
    page_errors: list[str],
) -> None:
    """Exercise mounted USB camera, active/failed jobs, Cloud media/preview/transfer, and mocked Autostart."""
    context = browser.new_context(viewport={"width": 1280, "height": 840})
    page = context.new_page()
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
    page.on("pageerror", lambda err: page_errors.append(str(err)))

    ignored_state = {"value": False}
    autostart_state = {"enabled": False}
    preview_attempts = {"usb": 0}
    canceled_jobs: list[str] = []
    retried_jobs: list[str] = []
    backed_up_drives: list[str] = []
    cloud_transfers: list[dict[str, Any]] = []

    mock_dests = [
        {
            "id": "dst-mock-1",
            "name": "Mock Local NAS",
            "provider": "local",
            "remote_name": None,
            "target_path": r"Z:\CamUP",
            "enabled": True,
            "deleted": False,
            "last_status": "ok",
            "last_checked_at": "2026-12-26T01:00:00Z",
            "free_bytes": 500 * 1024**3,
            "total_bytes": 1024**4,
            "created_at": "2026-12-25T00:00:00Z",
        },
        {
            "id": "dst-mock-2",
            "name": "Mock Drive Remote",
            "provider": "drive",
            "remote_name": "gdrive",
            "target_path": "CamUP",
            "enabled": True,
            "deleted": False,
            "last_status": "ok",
            "last_checked_at": "2026-12-26T01:00:00Z",
            "free_bytes": 200 * 1024**3,
            "total_bytes": 2048 * 1024**3,
            "created_at": "2026-12-25T00:00:00Z",
        },
    ]

    mock_jobs: list[dict[str, Any]] = [
        {
            "id": "job-running-1",
            "source_type": "usb",
            "camera_type": "Insta360",
            "device_label": "X4_CARD",
            "source_path": "E:\\",
            "volume_serial": "ABCD-1234",
            "status": "running",
            "total_files": 4,
            "completed_files": 2,
            "skipped_files": 0,
            "failed_files": 0,
            "total_bytes": 4000,
            "transferred_bytes": 2000,
            "speed_bps": 1024 * 1024 * 42,
            "started_at": "2026-12-26T02:00:00Z",
            "finished_at": None,
            "error_message": None,
        },
        {
            "id": "job-failed-1",
            "source_type": "usb",
            "camera_type": "DJI_Action",
            "device_label": "DJI_CARD",
            "source_path": "F:\\",
            "volume_serial": "DCBA-5678",
            "status": "failed",
            "total_files": 2,
            "completed_files": 0,
            "skipped_files": 0,
            "failed_files": 2,
            "total_bytes": 2000,
            "transferred_bytes": 0,
            "speed_bps": 0,
            "started_at": "2026-12-26T01:30:00Z",
            "finished_at": "2026-12-26T01:31:00Z",
            "error_message": "Simulated cable disconnect",
        },
    ]

    def build_state() -> dict[str, Any]:
        return {
            "version": "1.0.0",
            "uptime_seconds": 42,
            "devices": [
                {
                    "drive_id": "E",
                    "root_path": "E:\\",
                    "label": "X4_CARD",
                    "volume_serial": "ABCD-1234",
                    "camera_type": "Insta360",
                    "drive_type": "removable",
                    "total_files": 2,
                    "total_bytes": 2048000,
                    "proxy_count": 1,
                    "paired_groups": 1,
                    "free_bytes": 32 * 1024**3,
                    "total_disk_bytes": 128 * 1024**3,
                    "mtp_only": False,
                    "guidance": None,
                    "ignored": ignored_state["value"],
                }
            ],
            "destinations": mock_dests,
            "jobs": mock_jobs,
            "settings": {
                "auto_backup_enabled": True,
                "folder_template": "{camera}/{date}",
                "include_proxies": True,
                "include_telemetry_raw": True,
                "rclone_transfers": 4,
                "bandwidth_limit_mbps": 0,
                "ignored_volumes": [],
                "custom_camera_rules": [],
            },
            "autostart": {
                "supported": True,
                "enabled": autostart_state["enabled"],
                "command": "CamUP.exe --tray",
                "platform": "win32",
            },
            "ledger_totals": {"files": 0, "bytes": 0},
            "rclone_available": True,
            "instapi360_available": True,
        }

    page.route("**/api/state", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(build_state())))
    page.route(
        "**/api/devices/E/backup",
        lambda route: (backed_up_drives.append("E"), route.fulfill(status=200, content_type="application/json", body=json.dumps({"job": mock_jobs[0]}))),
    )

    def handle_ignore(route: Any) -> None:
        ignored_state["value"] = not ignored_state["value"]
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"settings": build_state()["settings"], "devices": build_state()["devices"]}))

    page.route("**/api/devices/E/ignore", handle_ignore)
    page.route(
        "**/api/devices/E/media",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(
                {
                    "drive_id": "E",
                    "camera_type": "Insta360",
                    "video_count": 1,
                    "image_count": 1,
                    "items": [
                        {
                            "relative_path": "DCIM/Camera01/VID_001.insv",
                            "file_name": "VID_001.insv",
                            "media_type": "video",
                            "file_size": 1024000,
                            "capture_date": "2026-12-26",
                            "is_proxy": False,
                            "thumbnail_url": "/mock-thumb/usb-vid.png",
                            "preview_url": "/mock-preview/usb-vid.png",
                        },
                        {
                            "relative_path": "DCIM/Camera01/IMG_001.insp",
                            "file_name": "IMG_001.insp",
                            "media_type": "image",
                            "file_size": 512000,
                            "capture_date": "2026-12-26",
                            "is_proxy": False,
                            "thumbnail_url": "/mock-thumb/usb-img.png",
                            "preview_url": "/mock-preview/usb-img.png",
                        },
                    ],
                }
            ),
        ),
    )
    page.route("**/mock-thumb/*.png", lambda route: route.fulfill(status=200, content_type="image/png", body=TINY_PNG))

    def handle_usb_preview(route: Any) -> None:
        preview_attempts["usb"] += 1
        if preview_attempts["usb"] == 1:
            # Corrupt bytes trigger img onError without emitting a network 404 console error.
            route.fulfill(status=200, content_type="image/png", body=b"invalid-png-bytes")
        else:
            route.fulfill(status=200, content_type="image/png", body=TINY_PNG)

    page.route("**/mock-preview/usb-img.png", handle_usb_preview)
    page.route("**/mock-preview/usb-vid.png", lambda route: route.fulfill(status=200, content_type="image/png", body=TINY_PNG))
    page.route(
        "**/api/jobs/*/cancel",
        lambda route: (canceled_jobs.append(route.request.url), route.fulfill(status=200, content_type="application/json", body=json.dumps({"canceling": True}))),
    )
    page.route(
        "**/api/jobs/*/retry",
        lambda route: (retried_jobs.append(route.request.url), route.fulfill(status=200, content_type="application/json", body=json.dumps({"job": mock_jobs[1]}))),
    )
    page.route(
        "**/api/system/pick-folder",
        lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps({"path": r"C:\MockCamera\DCIM"})),
    )
    page.route(
        "**/api/cloud/insta360/status",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(
                {
                    "binary_available": True,
                    "authenticated": True,
                    "account": "qa@example.com",
                    "browser_path": r"C:\Chrome\chrome.exe",
                    "staging_dir": r"C:\Temp\camup",
                    "staging_free_bytes": 25 * 1024**3,
                    "message": "Connected",
                }
            ),
        ),
    )
    page.route(
        "**/api/cloud/insta360/clips?*",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(
                {
                    "region": "sg",
                    "video_count": 1,
                    "image_count": 1,
                    "errors": [],
                    "clips": [
                        {
                            "media_id": "cloud-vid-1",
                            "size_text": "120 MB",
                            "approx_bytes": 120 * 1024 * 1024,
                            "part_count": 2,
                            "name": "VID_CLOUD_001.insv",
                            "media_type": "video",
                            "capture_date": "2026-12-25",
                            "has_thumbnail": True,
                            "thumbnail_url": "/mock-thumb/cloud-vid.png",
                        },
                        {
                            "media_id": "cloud-img-1",
                            "size_text": "18 MB",
                            "approx_bytes": 18 * 1024 * 1024,
                            "part_count": 1,
                            "name": "IMG_CLOUD_001.insp",
                            "media_type": "image",
                            "capture_date": "2026-12-25",
                            "has_thumbnail": True,
                            "thumbnail_url": "/mock-thumb/cloud-img.png",
                        },
                    ],
                }
            ),
        ),
    )
    page.route(
        "**/api/cloud/insta360/parts/*",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(
                {
                    "media_id": "cloud-img-1",
                    "region": "sg",
                    "media_type": "image",
                    "total_bytes": 18 * 1024 * 1024,
                    "parts": [{"file_name": "IMG_CLOUD_001.insp", "size": 18 * 1024 * 1024, "md5": "abc123"}],
                    "thumbnail_url": "/mock-thumb/cloud-img.png",
                    "preview_url": "/mock-preview/usb-vid.png",
                    "preview_kind": "image",
                }
            ),
        ),
    )

    def handle_cloud_transfer(route: Any) -> None:
        cloud_transfers.append(json.loads(route.request.post_data or "{}"))
        cloud_job = {
            "id": "job-cloud-1",
            "source_type": "cloud",
            "camera_type": "Insta360_Cloud",
            "device_label": "Insta360+ Cloud",
            "source_path": "cloud://sg",
            "volume_serial": None,
            "status": "running",
            "total_files": 2,
            "completed_files": 1,
            "skipped_files": 0,
            "failed_files": 0,
            "total_bytes": 138 * 1024 * 1024,
            "transferred_bytes": 69 * 1024 * 1024,
            "speed_bps": 12 * 1024 * 1024,
            "started_at": "2026-12-26T02:10:00Z",
            "finished_at": None,
            "error_message": None,
        }
        mock_jobs.insert(0, cloud_job)
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"dry_run": False, "job": cloud_job, "region": "sg", "clip_count": 2}),
        )

    page.route("**/api/cloud/insta360/transfer", handle_cloud_transfer)

    def handle_autostart(route: Any) -> None:
        payload = json.loads(route.request.post_data or "{}")
        autostart_state["enabled"] = bool(payload.get("enabled"))
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(
                {
                    "autostart": {
                        "supported": True,
                        "enabled": autostart_state["enabled"],
                        "command": "CamUP.exe --tray",
                        "platform": "win32",
                    }
                }
            ),
        )

    page.route("**/api/settings/autostart", handle_autostart)

    page.goto(BASE_URL, wait_until="networkidle")
    page.wait_for_selector("h1:has-text('Live Dock')")
    page.wait_for_selector("text=X4_CARD")

    # USB card Back Up Now, Ignore/Enable Auto-Backup, active Stop Transfer, failed Retry.
    page.get_by_role("button", name="Back Up Now").click()
    page.wait_for_selector("text=Backup started for E:")
    assert backed_up_drives == ["E"]

    page.get_by_role("button", name="Ignore Auto-Backup").click()
    page.wait_for_selector("button:has-text('Enable Auto-Backup')")
    page.get_by_role("button", name="Enable Auto-Backup").click()
    page.wait_for_selector("button:has-text('Ignore Auto-Backup')")

    page.locator("#active-transfer-job-running-1").get_by_role("button", name="Stop Transfer").click()
    page.wait_for_timeout(150)
    assert any("job-running-1/cancel" in u for u in canceled_jobs)

    page.get_by_role("button", name="Retry").click()
    page.wait_for_timeout(150)
    assert any("job-failed-1/retry" in u for u in retried_jobs)
    evidence.append("Mocked USB card -> Back Up Now, Ignore/Enable Auto-Backup, Stop Transfer, Retry all pass")

    # Ingest Local Folder Browse button (mocked picker) + validation + Cancel.
    page.get_by_role("button", name="Ingest Local Folder").click()
    modal = page.locator("[role='dialog']")
    modal.wait_for(state="visible")
    modal.get_by_role("button", name="Browse").click()
    page.wait_for_timeout(150)
    assert page.input_value("#ingest-folder-path") == r"C:\MockCamera\DCIM"
    modal.get_by_role("button", name="Cancel").click()
    assert page.locator("[role='dialog']").count() == 0
    evidence.append("Mocked Browse picker -> filled C:\\MockCamera\\DCIM and Cancel closed dialog")

    # Browse Media modal: All/Clips/Images tabs, search, Clear Filters, Grid/Table toggle, Preview + Retry Preview.
    page.get_by_role("button", name="Browse Media").click()
    browse_modal = page.locator("[role='dialog']").last
    browse_modal.wait_for(state="visible")
    browse_modal.wait_for(state="visible")
    browse_modal.locator(".media-card").first.wait_for(state="visible")

    browse_modal.get_by_role("tab", name="Clips").click()
    assert browse_modal.locator(".media-card").count() == 1
    browse_modal.get_by_role("tab", name="Images").click()
    assert browse_modal.locator(".media-card").count() == 1
    browse_modal.get_by_role("tab", name="All").click()
    assert browse_modal.locator(".media-card").count() == 2

    browse_modal.locator("#usb-media-filter").fill("no-such-file")
    browse_modal.wait_for(state="visible")
    browse_modal.locator("text=No items match this filter").wait_for(state="visible")
    browse_modal.get_by_role("button", name="Clear Filters").click()
    assert browse_modal.locator(".media-card").count() == 2

    browse_modal.get_by_role("button", name="Table view").click()
    browse_modal.locator("table.ledger-table").wait_for(state="visible")
    browse_modal.get_by_role("button", name="Grid view").click()
    browse_modal.locator(".media-grid").wait_for(state="visible")

    # Open broken image preview -> assert Retry Preview recovers cleanly.
    img_card = browse_modal.locator(".media-card", has_text="IMG_001.insp")
    img_card.get_by_role("button", name="Preview").first.click()
    preview_modal = page.locator("[role='dialog']").last
    preview_modal.wait_for(state="visible")
    preview_modal.get_by_role("button", name="Retry Preview").wait_for(state="visible", timeout=5000)
    preview_modal.get_by_role("button", name="Retry Preview").click()
    img_loc = preview_modal.locator("img.preview-media")
    img_loc.wait_for(state="visible", timeout=5000)
    img_handle = img_loc.element_handle(timeout=5000)
    page.wait_for_function("el => el.complete && el.naturalWidth > 0", arg=img_handle, timeout=5000)
    preview_modal.get_by_role("button", name="Close dialog").click()
    page.locator("[role='dialog']").last.get_by_role("button", name="Close dialog").click()
    assert page.locator("[role='dialog']").count() == 0
    evidence.append("Mocked Browse Media -> tabs, search, Clear Filters, Grid/Table, broken preview Retry Preview pass")

    # Insta360+ Cloud mocked flow.
    page.get_by_role("button", name="Insta360+ Cloud").click()
    page.wait_for_selector("h1:has-text('Insta360+ Cloud')")
    page.wait_for_selector("text=qa@example.com")
    page.get_by_role("button", name="Refresh Status").click()
    page.wait_for_selector("text=qa@example.com")

    page.select_option("#cloud-region", "sg")
    page.select_option("#cloud-layout", "ByMediaId")
    page.select_option("#cloud-dest", "dst-mock-2")
    page.fill("#cloud-target-folder", "QA_Cloud_Folder")
    page.reload(wait_until="networkidle")
    page.get_by_role("button", name="Insta360+ Cloud").click()
    page.wait_for_selector("h1:has-text('Insta360+ Cloud')")
    page.select_option("#cloud-dest", "dst-mock-2")
    assert page.input_value("#cloud-target-folder") == "QA_Cloud_Folder"

    page.get_by_role("button", name="List Clips & Images").click()
    page.wait_for_selector("text=VID_CLOUD_001.insv")
    page.get_by_role("tab", name="Clips").click()
    assert page.locator(".media-card").count() == 1
    page.get_by_role("tab", name="Images").click()
    assert page.locator(".media-card").count() == 1
    page.get_by_role("tab", name="All").click()
    assert page.locator(".media-card").count() == 2

    page.fill("#cloud-clip-filter", "nonexistent-clip")
    page.wait_for_selector("text=No items match this filter")
    page.get_by_role("button", name="Clear Filters").click()
    assert page.locator(".media-card").count() == 2

    page.get_by_role("button", name="Table view").click()
    page.wait_for_selector("table.ledger-table")
    page.get_by_role("button", name="Grid view").click()
    page.wait_for_selector(".media-grid")

    page.locator(".media-card", has_text="IMG_CLOUD_001.insp").get_by_role("button", name="Preview").first.click()
    cloud_prev = page.locator("[role='dialog']")
    cloud_prev.wait_for(state="visible")
    cloud_prev.locator("img.preview-media").wait_for(state="visible")
    cloud_prev.get_by_role("button", name="Close dialog").click()
    assert page.locator("[role='dialog']").count() == 0

    page.get_by_role("button", name="Back Up All Media").click()
    page.wait_for_selector("#active-cloud-transfer-title")
    assert len(cloud_transfers) == 1
    assert cloud_transfers[0]["target_folder"] == "QA_Cloud_Folder"
    page.locator("#active-cloud-transfer-title").get_by_role("button", name="Stop Transfer").click()
    page.wait_for_timeout(150)
    assert any("job-cloud-1/cancel" in u for u in canceled_jobs)
    evidence.append("Mocked Cloud -> Refresh, selectors, target folder persistence, List, tabs, filter, Clear, Grid/Table, Preview, Back Up All, Stop pass")

    # Mocked Autostart toggle (never touches real Windows Registry).
    page.get_by_role("button", name="Rules & System").click()
    page.wait_for_selector("h1:has-text('Rules & System')")
    win_sw = page.get_by_role("switch", name="Toggle start CamUP with Windows")
    assert win_sw.get_attribute("aria-checked") == "false"
    win_sw.click()
    page.wait_for_selector("text=Windows startup enabled")
    assert win_sw.get_attribute("aria-checked") == "true"
    win_sw.click()
    page.wait_for_selector("text=Windows startup disabled")
    assert win_sw.get_attribute("aria-checked") == "false"
    evidence.append("Mocked Autostart switch -> toggled false -> true -> false without mutating Registry")

    context.close()


def run_mocked_custom_chrome_traffic_lights_flow(
    browser: Any,
    evidence: list[str],
    console_errors: list[str],
    page_errors: list[str],
) -> None:
    """Verify macOS-style traffic-light controls when native custom_chrome is active."""
    context = browser.new_context(viewport={"width": 1280, "height": 840})
    page = context.new_page()
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
    page.on("pageerror", lambda err: page_errors.append(str(err)))

    control_actions: list[str] = []

    def on_appearance(route: Any) -> None:
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"ok": True, "native_backdrop": True, "custom_chrome": True, "maximized": False}),
        )

    def on_control(route: Any) -> None:
        try:
            body = json.loads(route.request.post_data or "{}")
        except Exception:
            body = {}
        action = str(body.get("action") or "")
        control_actions.append(action)
        maximized = action == "toggle_maximize"
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"ok": True, "maximized": maximized}),
        )

    page.route("**/api/window/appearance", on_appearance)
    page.route("**/api/window/control", on_control)

    page.goto(BASE_URL, wait_until="networkidle")
    page.wait_for_selector(".sidebar-traffic-bar .window-traffic-lights")

    assert page.locator(".window-btn, .window-controls").count() == 0, "Old Windows caption controls should be removed"

    close_btn = page.locator(".sidebar-traffic-bar .traffic-close")
    min_btn = page.locator(".sidebar-traffic-bar .traffic-minimize")
    max_btn = page.locator(".sidebar-traffic-bar .traffic-maximize")
    close_box = close_btn.bounding_box()
    min_box = min_btn.bounding_box()
    max_box = max_btn.bounding_box()
    assert close_box and min_box and max_box, "All 3 traffic-light dots must be visible"
    assert close_box["x"] < min_box["x"] < max_box["x"], "Traffic lights must be ordered red, yellow, green"
    assert close_btn.get_attribute("aria-label") == "Hide window to tray"
    assert min_btn.get_attribute("aria-label") == "Minimize window"
    assert max_btn.get_attribute("aria-label") == "Maximize window"

    close_btn.click()
    min_btn.click()
    max_btn.click()
    page.wait_for_timeout(150)
    assert control_actions == ["close", "minimize", "toggle_maximize"], control_actions
    assert max_btn.get_attribute("aria-label") == "Restore window"

    page.get_by_role("button", name="Collapse sidebar").click()
    page.wait_for_timeout(220)
    sb_box = page.locator(".sidebar").bounding_box()
    assert sb_box is not None
    for btn in (close_btn, min_btn, max_btn):
        b = btn.bounding_box()
        assert b is not None and b["x"] >= sb_box["x"] and b["x"] + b["width"] <= sb_box["x"] + sb_box["width"]

    evidence.append("Custom chrome traffic lights -> red/yellow/green order, actions, restore label, collapsed fit pass")
    context.close()


def run_mocked_macos_titlebar_and_color_scheme_flow(
    browser: Any,
    evidence: list[str],
    console_errors: list[str],
    page_errors: list[str],
) -> None:
    """Verify native macOS unified titlebar inset, zero duplicate traffic lights, and color-scheme."""
    context = browser.new_context(viewport={"width": 1280, "height": 840})
    page = context.new_page()
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
    page.on("pageerror", lambda err: page_errors.append(str(err)))

    def on_appearance(route: Any) -> None:
        try:
            body = json.loads(route.request.post_data or "{}")
        except Exception:
            body = {}
        mat = body.get("material", "mica")
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({
                "applied": True,
                "native_backdrop": mat != "solid",
                "custom_chrome": False,
                "maximized": False,
                "platform": "darwin",
                "theme": body.get("theme", "dark"),
                "material": mat,
            }),
        )

    page.route("**/api/window/appearance", on_appearance)
    page.goto(BASE_URL, wait_until="networkidle")
    page.wait_for_selector("h1:has-text('Live Dock')")
    page.wait_for_function("document.documentElement.dataset.macTitlebar === 'true'")

    assert page.evaluate("document.documentElement.dataset.customChrome") == "false"
    assert page.evaluate("document.documentElement.dataset.nativeGlass") == "true"
    assert page.locator(".window-traffic-lights").count() == 0, "macOS must not render duplicate custom traffic lights"

    pad_top = page.evaluate("parseFloat(getComputedStyle(document.querySelector('.sidebar')).paddingTop)")
    assert pad_top >= 38, f"Expected macOS sidebar top inset >= 38px, got {pad_top}px"

    main_pad_top = page.evaluate("parseFloat(getComputedStyle(document.querySelector('.main-area')).paddingTop)")
    assert main_pad_top >= 40, f"Expected macOS main-area top inset >= 40px, got {main_pad_top}px"

    dark_scheme = page.evaluate("getComputedStyle(document.documentElement).colorScheme")
    assert "dark" in dark_scheme, f"Expected dark color-scheme in Darkroom mode, got {dark_scheme!r}"

    page.get_by_role("button", name="Switch to Daylight light theme").click()
    page.wait_for_function("document.documentElement.dataset.theme === 'light'")
    light_scheme = page.evaluate("getComputedStyle(document.documentElement).colorScheme")
    assert "light" in light_scheme, f"Expected light color-scheme in Daylight mode, got {light_scheme!r}"

    evidence.append("macOS unified titlebar & color-scheme -> data-mac-titlebar=true, 0 duplicate dots, paddingTop>=38px, dark/light color-scheme pass")
    context.close()


def run_mocked_software_updates_flow(
    browser: Any,
    evidence: list[str],
    console_errors: list[str],
    page_errors: list[str],
) -> None:
    """Verify Software Updates auto-scan toggle persistence, manual scan, sidebar badge, and install UI."""
    context = browser.new_context(viewport={"width": 1280, "height": 840})
    page = context.new_page()
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
    page.on("pageerror", lambda err: page_errors.append(str(err)))

    update_payload = {
        "current_version": "0.4.0",
        "status": "available",
        "update_available": True,
        "latest_version": "0.5.0",
        "release_url": "https://github.com/eugmars825/CamUP/releases/tag/v0.5.0",
        "release_notes": "Universal camera update and faster glass UI.",
        "published_at": "2026-12-31T12:00:00Z",
        "asset_name": "CamUP-v0.5.0-windows-x64.zip",
        "asset_size": 84000000,
        "bytes_done": 0,
        "total_bytes": 84000000,
        "percent": 0,
        "sha256_verified": False,
        "downloaded_path": None,
        "install_mode": "self_replace_win",
        "auto_check_updates": False,
        "last_checked_at": "2026-12-31T12:00:00+00:00",
        "error": None,
    }
    downloading_payload = {
        **update_payload,
        "status": "downloading",
        "bytes_done": 35280000,
        "percent": 42,
    }

    page.route(
        "**/api/updates/check",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(update_payload),
        ),
    )
    page.route(
        "**/api/updates/install",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(downloading_payload),
        ),
    )

    page.goto(BASE_URL, wait_until="networkidle")
    page.get_by_role("button", name="Rules & System").click()
    page.wait_for_selector("h2:has-text('Software Updates')")

    toggle = page.get_by_role("switch", name="Toggle automatic update scan")
    initial_checked = toggle.get_attribute("aria-checked")
    assert initial_checked == "true", f"Expected auto_check_updates default true, got {initial_checked}"
    toggle.click()
    page.wait_for_selector("text=Auto update scan paused")

    page.reload(wait_until="networkidle")
    page.get_by_role("button", name="Rules & System").click()
    page.wait_for_selector("h2:has-text('Software Updates')")
    assert page.get_by_role("switch", name="Toggle automatic update scan").get_attribute("aria-checked") == "false"

    page.locator("#btn-check-updates").click()
    page.wait_for_selector("#btn-install-update")
    assert "Download & Install" in page.locator("#btn-install-update").inner_text()
    assert page.locator(".sidebar .nav-item:has-text('Rules & System') .nav-badge").inner_text().strip() == "New"

    page.locator("#btn-install-update").click()
    page.wait_for_selector(".update-progress-fill")
    assert "42%" in page.locator(".update-progress-wrap").inner_text()

    page.get_by_role("switch", name="Toggle automatic update scan").click()
    page.wait_for_selector("text=Auto update scan enabled")

    evidence.append("Software Updates -> auto-scan toggle persistence, Scan for Updates, sidebar New badge, Download & Install progress pass")
    context.close()


def run_e2e(screenshot_dir: Path | None = None) -> list[str]:
    evidence: list[str] = []
    console_errors: list[str] = []
    page_errors: list[str] = []

    if screenshot_dir is not None:
        screenshot_dir.mkdir(parents=True, exist_ok=True)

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
        env["CAMUP_DISABLE_UPDATE_CHECK"] = "1"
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

                # Pass 1: Real backend end-to-end verification + screenshots.
                context = browser.new_context(viewport={"width": 1280, "height": 840})
                context.grant_permissions(["clipboard-read", "clipboard-write"])
                page = context.new_page()
                page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
                page.on("pageerror", lambda err: page_errors.append(str(err)))

                appearance_calls: list[tuple[int, dict[str, Any]]] = []
                verify_appearance_listener(page, appearance_calls)
                ingest_log: list[str] = []

                def on_ingest_resp(resp: Any) -> None:
                    if "/api/ingest/folder" in resp.url:
                        try:
                            ingest_log.append(f"REQ={resp.request.post_data} -> {resp.status} {resp.text()[:300]}")
                        except Exception:
                            ingest_log.append(f"REQ={resp.request.post_data} -> {resp.status} <unreadable>")

                page.on("response", on_ingest_resp)

                page.goto(BASE_URL, wait_until="networkidle")
                page.wait_for_selector("h1:has-text('Live Dock')")
                assert page.get_attribute("html", "data-material") == "mica"
                assert page.get_attribute("html", "data-theme") == "dark"
                page.wait_for_timeout(300)
                if screenshot_dir is not None:
                    page.screenshot(path=str(screenshot_dir / "live-dock-mica-dark.png"))
                evidence.append("Initial load -> Live Dock rendered with Mica + Darkroom defaults and 0 errors")

                # Skip link check.
                page.keyboard.press("Tab")
                skip_focused = page.evaluate("document.activeElement?.classList.contains('skip-link')")
                assert skip_focused, "Expected first Tab press to focus .skip-link"
                page.keyboard.press("Enter")
                assert page.evaluate("document.activeElement?.id") == "main-content"
                evidence.append("Skip link -> first Tab focuses .skip-link and Enter moves focus to #main-content")

                # Sidebar Glass Material dropdown: open, Escape close, outside click close, cycle all 4, persist.
                sidebar_trigger = page.locator("#sidebar-material-menu")
                sidebar_trigger.click()
                page.locator("#sidebar-material-menu-listbox").wait_for(state="visible")
                page.wait_for_timeout(220)
                if screenshot_dir is not None:
                    page.screenshot(path=str(screenshot_dir / "material-menu-open-dark.png"))
                page.keyboard.press("Escape")
                assert sidebar_trigger.get_attribute("aria-expanded") == "false"

                sidebar_trigger.click()
                page.locator("#sidebar-material-menu-listbox").wait_for(state="visible")
                page.locator("h1:has-text('Live Dock')").click()
                assert sidebar_trigger.get_attribute("aria-expanded") == "false"

                for mat_value, mat_label in [("mica_alt", "Mica Alt"), ("acrylic", "Acrylic"), ("solid", "Solid"), ("mica", "Mica")]:
                    min_op = sample_min_opacity(page, f"document.getElementById('sidebar-material-menu').click()")
                    assert min_op >= 0.85, f"Opacity flash detected opening MaterialMenu: {min_op}"
                    page.keyboard.press("Escape")
                    select_material(page, "sidebar-material-menu", mat_value, mat_label, appearance_calls)

                select_material(page, "sidebar-material-menu", "acrylic", "Acrylic", appearance_calls)
                page.reload(wait_until="networkidle")
                page.wait_for_selector("h1:has-text('Live Dock')")
                assert page.get_attribute("html", "data-material") == "acrylic"
                evidence.append("Sidebar MaterialMenu -> Escape, outside click, all 4 materials (HTTP 200), reload persistence pass")

                # Theme toggle + zero opacity flash.
                min_op = sample_min_opacity(page, "document.querySelector('.theme-toggle').click()")
                assert min_op >= 0.85, f"Opacity flash on theme toggle: {min_op}"
                assert page.get_attribute("html", "data-theme") == "light"
                light_bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
                assert light_bg == "rgb(245, 242, 236)", f"Unexpected light background: {light_bg}"
                page.get_by_role("button", name="Switch to Darkroom dark theme").click()
                assert page.get_attribute("html", "data-theme") == "dark"
                evidence.append("Theme toggle -> Darkroom <-> Daylight with zero opacity flash")

                # Sidebar collapse/expand + keyboard resizer (ArrowRight/ArrowLeft/Home).
                collapse_btn = page.get_by_role("button", name="Collapse sidebar")
                assert collapse_btn.get_attribute("aria-expanded") == "true"
                collapse_btn.click()
                expand_btn = page.get_by_role("button", name="Expand sidebar")
                assert expand_btn.get_attribute("aria-expanded") == "false"
                expand_btn.click()

                resizer = page.locator(".sidebar-resizer")
                initial_w = int(resizer.get_attribute("aria-valuenow") or "244")
                resizer.focus()
                page.keyboard.press("ArrowRight")
                assert int(resizer.get_attribute("aria-valuenow") or "0") == initial_w + 16
                page.keyboard.press("ArrowLeft")
                assert int(resizer.get_attribute("aria-valuenow") or "0") == initial_w
                page.keyboard.press("ArrowRight")
                page.keyboard.press("ArrowRight")
                page.keyboard.press("Home")
                assert int(resizer.get_attribute("aria-valuenow") or "0") == 244
                evidence.append("Sidebar collapse & resizer -> toggle expanded + ArrowRight/ArrowLeft/Home reset to 244px")

                # Navigate to Destinations (keeping Acrylic + Dark for screenshot).
                min_op = sample_min_opacity(
                    page,
                    "Array.from(document.querySelectorAll('.nav-item')).find(b => b.textContent.includes('Destinations')).click()",
                )
                assert min_op >= 0.85, f"Opacity flash switching to Destinations: {min_op}"
                page.wait_for_selector("h1:has-text('Destinations')")

                # Add Destination modal: switch providers, rclone setup params, validation error, Cancel, Escape, Save.
                page.get_by_role("button", name="Add Destination").click()
                dest_modal = page.locator("[role='dialog']")
                dest_modal.wait_for(state="visible")
                for prov in ["local", "drive", "s3", "b2", "sftp", "webdav"]:
                    page.select_option("#dest-provider", prov)
                    if prov in {"s3", "b2", "sftp", "webdav"}:
                        cb = dest_modal.locator("input[type='checkbox']")
                        if not cb.is_checked():
                            cb.check()
                        page.locator(".provider-params-grid").wait_for(state="visible")
                page.select_option("#dest-provider", "local")
                page.fill("#dest-name", "   ")
                page.fill("#dest-path", str(local_dst))
                dest_modal.get_by_role("button", name="Save Destination").click()
                dest_modal.locator(".inline-banner.error").wait_for(state="visible")
                dest_modal.get_by_role("button", name="Cancel").click()
                assert page.locator("[role='dialog']").count() == 0

                page.get_by_role("button", name="Add Destination").click()
                page.wait_for_selector("[role='dialog']")
                page.keyboard.press("Escape")
                assert page.locator("[role='dialog']").count() == 0

                page.get_by_role("button", name="Add Destination").click()
                page.fill("#dest-name", "QA Local Archive")
                page.fill("#dest-path", str(local_dst))
                page.get_by_role("button", name="Save Destination").click()
                page.wait_for_selector("text=QA Local Archive")

                if screenshot_dir is not None:
                    page.wait_for_timeout(250)
                    page.screenshot(path=str(screenshot_dir / "destinations-acrylic-dark.png"))

                # Edit modal (Cancel + Save Changes).
                qa_row = page.locator(".registry-row", has_text="QA Local Archive").first
                qa_row.get_by_role("button", name="Edit QA Local Archive").click()
                edit_modal = page.locator("[role='dialog']")
                edit_modal.wait_for(state="visible")
                page.fill("#dest-name", "QA Temp Edit")
                edit_modal.get_by_role("button", name="Cancel").click()
                assert page.locator("[role='dialog']").count() == 0
                assert page.locator("text=QA Local Archive").count() > 0

                qa_row.get_by_role("button", name="Edit QA Local Archive").click()
                page.fill("#dest-name", "QA Local Renamed")
                page.get_by_role("button", name="Save Changes").click()
                page.wait_for_selector("text=QA Local Renamed")
                qa_row = page.locator(".registry-row", has_text="QA Local Renamed").first
                qa_row.get_by_role("button", name="Edit QA Local Renamed").click()
                page.fill("#dest-name", "QA Local Archive")
                page.get_by_role("button", name="Save Changes").click()
                page.wait_for_selector("text=QA Local Archive")

                # Test Connection, switch toggle, Remove -> Undo, Remove -> Dismiss notification.
                qa_row = page.locator(".registry-row", has_text="QA Local Archive").first
                qa_row.get_by_role("button", name="Test Connection").click()
                page.wait_for_selector("text=Local folder is reachable and writable.")

                toggle = qa_row.get_by_role("switch")
                before = toggle.get_attribute("aria-checked")
                toggle.click()
                page.wait_for_timeout(300)
                assert toggle.get_attribute("aria-checked") != before
                toggle.click()
                page.wait_for_timeout(300)

                qa_row.get_by_role("button", name="Remove QA Local Archive").click()
                page.wait_for_selector(".toast button:has-text('Undo')")
                page.locator(".toast button:has-text('Undo')").click()
                page.locator(".registry-row", has_text="QA Local Archive").first.wait_for(state="visible")

                qa_row = page.locator(".registry-row", has_text="QA Local Archive").first
                qa_row.get_by_role("button", name="Remove QA Local Archive").click()
                page.locator(".registry-row", has_text="QA Local Archive").wait_for(state="hidden")
                page.wait_for_selector(".toast button[aria-label='Dismiss notification']")
                page.locator(".toast button[aria-label='Dismiss notification']").first.click()
                page.wait_for_timeout(200)
                # Re-add clean destination for Live Dock ingest verification.
                page.get_by_role("button", name="Add Destination").click()
                page.fill("#dest-name", "QA Local Archive")
                page.fill("#dest-path", str(local_dst))
                page.get_by_role("button", name="Save Destination").click()
                page.locator(".registry-row", has_text="QA Local Archive").first.wait_for(state="visible")
                evidence.append("Destinations -> all 6 providers + rclone params, validation, Edit, Test, switch, Remove+Undo, Dismiss pass")

                # Disable auto-bootstrapped gdrive if present so ingest writes only to temp dir.
                gdrive_row = page.locator(".registry-row", has_text="Google Drive (gdrive)")
                if gdrive_row.count() > 0:
                    g_sw = gdrive_row.first.get_by_role("switch")
                    if g_sw.get_attribute("aria-checked") == "true":
                        g_sw.click()
                        page.wait_for_timeout(300)
                        assert g_sw.get_attribute("aria-checked") == "false"

                # Live Dock: Scan Drives, Rescan USB Ports, Ingest validation/Escape/Close/Insta360/DJI/dedup.
                page.get_by_role("button", name="Live Dock").click()
                page.wait_for_selector("h1:has-text('Live Dock')")
                page.get_by_role("button", name="Scan Drives").click()
                page.wait_for_selector("text=Drive scan complete")
                page.locator(".toast button[aria-label='Dismiss notification']").first.click()
                page.wait_for_timeout(150)
                page.get_by_role("button", name="Rescan USB Ports").click()
                page.wait_for_selector("text=Drive scan complete")

                page.get_by_role("button", name="Ingest Local Folder").click()
                ingest_modal = page.locator("[role='dialog']")
                ingest_modal.wait_for(state="visible")
                page.fill("#ingest-folder-path", "   ")
                ingest_modal.get_by_role("button", name="Start Backup").click()
                ingest_modal.locator(".inline-banner.error").wait_for(state="visible")
                ingest_modal.get_by_role("button", name="Close dialog").click()
                assert page.locator("[role='dialog']").count() == 0

                page.get_by_role("button", name="Ingest Local Folder").click()
                page.wait_for_selector("[role='dialog']")
                page.keyboard.press("Escape")
                assert page.locator("[role='dialog']").count() == 0

                page.get_by_role("button", name="Ingest Local Folder").click()
                page.fill("#ingest-folder-path", str(src_insta))
                page.select_option("#ingest-camera-type", "Insta360")
                page.fill("#ingest-label", "QA Insta360 Card")
                page.get_by_role("button", name="Start Backup").click()
                try:
                    page.wait_for_selector("text=3 copied, 0 skipped", timeout=15000)
                except Exception:
                    print("DEBUG ingest_log:", ingest_log, file=sys.stderr)
                    print("DEBUG dialogs:", page.locator("[role='dialog']").count(), file=sys.stderr)
                    if page.locator("[role='dialog']").count() > 0:
                        print("DEBUG dialog_text:", page.locator("[role='dialog']").inner_text(), file=sys.stderr)
                    with urllib.request.urlopen(f"{BASE_URL}/api/state", timeout=5) as resp:
                        print("DEBUG /api/state:", resp.read().decode("utf-8"), file=sys.stderr)
                    raise
                assert (local_dst / "Insta360" / "2026-12-21" / "VID_20261221_101500_00_001.insv").is_file()
                assert (insta_dir / "VID_20261221_101500_00_001.insv").is_file()

                page.get_by_role("button", name="Ingest Local Folder").click()
                page.fill("#ingest-folder-path", str(src_dji))
                page.select_option("#ingest-camera-type", "DJI_Action")
                page.fill("#ingest-label", "QA DJI Action Card")
                page.get_by_role("button", name="Start Backup").click()
                dji_row = page.locator(".registry-row", has_text="QA DJI Action Card").first
                dji_row.wait_for(state="visible", timeout=15000)
                dji_row.locator("text=3 copied, 0 skipped").wait_for(state="visible", timeout=15000)
                assert (local_dst / "DJI_Action" / "2026-12-21" / "DJI_20261221102000_0001_D.MP4").is_file()

                page.get_by_role("button", name="Ingest Local Folder").click()
                page.fill("#ingest-folder-path", str(src_insta))
                page.fill("#ingest-label", "QA Re-plug")
                page.get_by_role("button", name="Start Backup").click()
                try:
                    replug_row = page.locator(".registry-row", has_text="QA Re-plug").first
                    replug_row.wait_for(state="visible", timeout=15000)
                    replug_row.locator("text=0 copied, 3 skipped").wait_for(state="visible", timeout=15000)
                except Exception:
                    print("DEBUG ingest_log:", ingest_log, file=sys.stderr)
                    print("DEBUG dialogs:", page.locator("[role='dialog']").count(), file=sys.stderr)
                    if page.locator("[role='dialog']").count() > 0:
                        print("DEBUG dialog_text:", page.locator("[role='dialog']").inner_text(), file=sys.stderr)
                    with urllib.request.urlopen(f"{BASE_URL}/api/state", timeout=5) as resp:
                        print("DEBUG /api/state on replug:", resp.read().decode("utf-8"), file=sys.stderr)
                    raise
                evidence.append("Live Dock -> Scan Drives, Rescan USB Ports, validation/Escape/Close, Insta360 + DJI + dedup re-plug pass")

                # Backup History: Export CSV href, all 4 filters, Clear Filters, Copy Path -> Copied.
                page.get_by_role("button", name="Backup History").click()
                page.wait_for_selector("h1:has-text('Backup History')")
                page.wait_for_selector("text=VID_20261221_101500_00_001.insv")
                export_href = page.locator("a:has-text('Export CSV')").get_attribute("href")
                assert export_href and export_href.startswith("/api/history/export.csv")

                page.fill("#history-search", "no-matching-xyz")
                page.wait_for_selector("text=No matching backup entries")
                page.get_by_role("button", name="Clear Filters").click()
                page.wait_for_selector("text=VID_20261221_101500_00_001.insv")

                page.fill("#history-search", "VID_20261221_101500_00_001")
                page.select_option("#history-camera", "Insta360")
                page.select_option("#history-dest", label="QA Local Archive")
                page.select_option("#history-status", "verified")
                page.wait_for_timeout(400)
                page.locator("button:has-text('Copy Path')").first.click()
                page.wait_for_selector("button:has-text('Copied')")

                with urllib.request.urlopen(f"{BASE_URL}/api/history/export.csv", timeout=5) as resp:
                    csv_body = resp.read().decode("utf-8")
                    assert "VID_20261221_101500_00_001.insv" in csv_body
                evidence.append("Backup History -> Export CSV, 4 filters, Clear Filters, Copy Path -> Copied pass")

                # Rules & System: Appearance theme toggle + MaterialMenu synced, 3 switches, numeric drafts/clamp, Discard, Save, reload.
                page.get_by_role("button", name="Rules & System").click()
                page.wait_for_selector("h1:has-text('Rules & System')")
                save_btn = page.get_by_role("button", name="Save Rules")
                assert save_btn.is_disabled(), "Save Rules should be disabled when clean"

                # Appearance sync (Settings -> Sidebar).
                for mat_value, mat_label in [("mica_alt", "Mica Alt"), ("solid", "Solid"), ("acrylic", "Acrylic"), ("mica", "Mica")]:
                    select_material(page, "settings-material-menu", mat_value, mat_label, appearance_calls)
                    assert mat_label in page.locator("#sidebar-material-menu").inner_text()

                page.get_by_role("button", name="Switch to Daylight", exact=True).click()
                assert page.get_attribute("html", "data-theme") == "light"
                select_material(page, "settings-material-menu", "mica_alt", "Mica Alt", appearance_calls)
                page.wait_for_timeout(250)
                if screenshot_dir is not None:
                    page.screenshot(path=str(screenshot_dir / "rules-mica-alt-light.png"))

                # All 3 rules switches + template preview + numeric draft typing & clamp on blur + Discard.
                sw_auto = page.get_by_role("switch", name="Toggle auto-backup on USB plug-in")
                sw_proxy = page.get_by_role("switch", name="Toggle proxy files backup")
                sw_telem = page.get_by_role("switch", name="Toggle telemetry and RAW sidecars")

                page.fill("#rclone-transfers", "")
                assert page.input_value("#rclone-transfers") == "", "Transfers input snapped mid-keystroke"
                page.fill("#rclone-transfers", "99")
                page.locator("#rclone-transfers").blur()
                assert page.input_value("#rclone-transfers") == "16"
                page.fill("#rclone-transfers", "0")
                page.locator("#rclone-transfers").blur()
                assert page.input_value("#rclone-transfers") == "1"

                page.fill("#bw-limit", "")
                assert page.input_value("#bw-limit") == "", "Max Mbps input snapped mid-keystroke"
                page.fill("#bw-limit", "20000")
                page.locator("#bw-limit").blur()
                assert page.input_value("#bw-limit") == "10000"
                page.fill("#bw-limit", "-5")
                page.locator("#bw-limit").blur()
                assert page.input_value("#bw-limit") == "0"

                assert not save_btn.is_disabled(), "Save Rules should be enabled when dirty"
                page.get_by_role("button", name="Discard").click()
                assert save_btn.is_disabled(), "Save Rules should be disabled after Discard"

                page.select_option("#folder-template-select", "{date}/{camera}")
                page.wait_for_selector(".path-preview:has-text('2026-12-21/Insta360/')")
                sw_auto.click()
                sw_proxy.click()
                sw_telem.click()
                page.fill("#rclone-transfers", "6")
                page.fill("#bw-limit", "120")
                page.get_by_role("button", name="Save Rules").click()
                page.wait_for_selector("text=Rules saved")

                page.reload(wait_until="networkidle")
                page.get_by_role("button", name="Rules & System").click()
                page.wait_for_selector("h1:has-text('Rules & System')")
                assert page.input_value("#folder-template-select") == "{date}/{camera}"
                assert page.get_by_role("switch", name="Toggle auto-backup on USB plug-in").get_attribute("aria-checked") == "false"
                assert page.get_by_role("switch", name="Toggle proxy files backup").get_attribute("aria-checked") == "false"
                assert page.get_by_role("switch", name="Toggle telemetry and RAW sidecars").get_attribute("aria-checked") == "false"
                assert page.input_value("#rclone-transfers") == "6"
                assert page.input_value("#bw-limit") == "120"
                assert page.get_attribute("html", "data-material") == "mica_alt"
                assert page.get_attribute("html", "data-theme") == "light"

                # Custom camera rules add, validation, save, reload persistence, and remove.
                page.get_by_role("button", name="Add Rule").click()
                page.wait_for_selector("text=Enter a camera name for the rule.")
                page.fill("#custom-rule-camera", "Sony_FX3")
                page.get_by_role("button", name="Add Rule").click()
                page.wait_for_selector("text=Provide a volume label match, a folder match, or both.")
                page.fill("#custom-rule-label", "FX3_CARD")
                page.get_by_role("button", name="Add Rule").click()
                page.wait_for_selector(".custom-rule-chip:has-text('Sony_FX3')")
                page.get_by_role("button", name="Save Rules").click()
                page.wait_for_selector("text=Rules saved")

                page.reload(wait_until="networkidle")
                page.get_by_role("button", name="Rules & System").click()
                page.wait_for_selector(".custom-rule-chip:has-text('Sony_FX3')")
                page.get_by_role("button", name="Remove rule Sony_FX3").click()
                page.get_by_role("button", name="Save Rules").click()
                page.wait_for_selector("text=Rules saved")
                assert page.locator(".custom-rule-chip").count() == 0

                evidence.append("Rules & System -> Appearance sync, 3 switches, template preview, numeric clamp, custom camera rules CRUD, Save, reload pass")

                # Switch back to Mica + Dark for clean mobile screenshot check.
                select_material(page, "settings-material-menu", "mica", "Mica", appearance_calls)
                page.get_by_role("button", name="Switch to Darkroom", exact=True).click()
                assert page.get_attribute("html", "data-theme") == "dark"

                # 200% zoom reflow check (640x420 effective viewport for 1280x840 @ 200%).
                page.set_viewport_size({"width": 640, "height": 420})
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
                    assert not overflow, f"Horizontal overflow detected at 200% zoom (640x420) on {nav_name}"
                evidence.append("200% zoom reflow (640x420) -> zero horizontal overflow across all 5 views")

                # Mobile 375x812 drawer + >=44px hit targets + zero horizontal overflow + screenshot.
                page.set_viewport_size({"width": 375, "height": 812})
                page.goto(BASE_URL, wait_until="networkidle")
                page.wait_for_selector("h1:has-text('Live Dock')")
                page.wait_for_timeout(250)
                if screenshot_dir is not None:
                    page.screenshot(path=str(screenshot_dir / "mobile-live-dock.png"))

                for nav_name, heading in [
                    ("Live Dock", "Live Dock"),
                    ("Destinations", "Destinations"),
                    ("Insta360+ Cloud", "Insta360+ Cloud"),
                    ("Backup History", "Backup History"),
                    ("Rules & System", "Rules & System"),
                ]:
                    check_mobile_hit_targets(page, nav_name)
                    overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
                    assert not overflow, f"Horizontal overflow detected on mobile 375x812 {nav_name}"
                    page.get_by_role("button", name="Open navigation menu").click()
                    page.wait_for_selector(".sidebar.mobile-open")
                    page.locator(".sidebar.mobile-open").get_by_role("button", name=nav_name).click()
                    page.wait_for_selector(f"h1:has-text('{heading}')")

                page.get_by_role("button", name="Open navigation menu").click()
                page.wait_for_selector(".sidebar.mobile-open")
                page.keyboard.press("Escape")
                assert page.locator(".sidebar.mobile-open").count() == 0
                evidence.append("Mobile 375x812 -> zero horizontal overflow, >=44px touch targets, Escape closes drawer across all 5 views")

                context.close()

                # Pass 2: Route-mocked 0-destination banners & empty states.
                run_mocked_empty_destinations_flow(browser, evidence, console_errors, page_errors)

                # Pass 3: Route-mocked mounted USB card, Cloud clips/preview/transfer, and Autostart switch.
                run_mocked_hardware_and_cloud_flow(browser, evidence, console_errors, page_errors)

                # Pass 4: Route-mocked custom chrome macOS traffic-light controls.
                run_mocked_custom_chrome_traffic_lights_flow(browser, evidence, console_errors, page_errors)

                # Pass 5: Route-mocked native macOS unified titlebar & WKWebView color-scheme.
                run_mocked_macos_titlebar_and_color_scheme_flow(browser, evidence, console_errors, page_errors)

                # Pass 6: Route-mocked Software Updates scan toggle & one-click install flow.
                run_mocked_software_updates_flow(browser, evidence, console_errors, page_errors)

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
    env_dir = os.environ.get("CAMUP_SCREENSHOT_DIR")
    shot_dir = Path(env_dir) if env_dir else (DEFAULT_ARTIFACT_DIR if DEFAULT_ARTIFACT_DIR.exists() else None)
    results = run_e2e(shot_dir)
    for line in results:
        print(f"PASS: {line}")
