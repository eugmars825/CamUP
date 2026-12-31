"""API integration tests for CamUP FastAPI routes and isolated autostart registry."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.api import create_app
from backend.autostart import get_autostart_status, get_startup_command, set_autostart


class ApiTests(unittest.TestCase):
    def test_destinations_ingest_history_and_settings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            env = {
                "CAMUP_DATA_DIR": str(tmp_path / "data"),
                "CAMUP_DISABLE_USB_WATCHER": "1",
            }
            with patch.dict(os.environ, env, clear=False):
                app = create_app()
                # Clear auto-bootstrapped gdrive remote so test remains isolated.
                for d in app.state.ctx.db.list_destinations():
                    app.state.ctx.db.soft_delete_destination(d["id"])

                client = TestClient(app)

                health = client.get("/api/health")
                self.assertEqual(health.status_code, 200)
                self.assertEqual(health.json()["status"], "ok")

                metrics = client.get("/api/metrics")
                self.assertEqual(metrics.status_code, 200)
                self.assertIn("camup_requests_total", metrics.text)

                local_dst = tmp_path / "local_backup"
                create_res = client.post(
                    "/api/destinations",
                    json={
                        "name": "Temp SSD",
                        "provider": "local",
                        "target_path": str(local_dst),
                        "enabled": True,
                    },
                )
                self.assertEqual(create_res.status_code, 201)
                dest_id = create_res.json()["destination"]["id"]

                test_res = client.post(f"/api/destinations/{dest_id}/test")
                self.assertEqual(test_res.status_code, 200)
                self.assertTrue(test_res.json()["result"]["ok"])
                self.assertIsNotNone(test_res.json()["result"]["free_bytes"])

                # Delete + restore (Undo flow).
                del_res = client.delete(f"/api/destinations/{dest_id}")
                self.assertEqual(del_res.status_code, 200)
                self.assertEqual(len(client.get("/api/destinations").json()["destinations"]), 0)
                restore_res = client.post(f"/api/destinations/{dest_id}/restore")
                self.assertEqual(restore_res.status_code, 200)
                self.assertEqual(len(client.get("/api/destinations").json()["destinations"]), 1)

                # Folder ingest -> verify history -> CSV export.
                media_src = tmp_path / "src_media" / "DCIM" / "Camera01"
                media_src.mkdir(parents=True)
                (media_src / "VID_20261221_120000_00_010.insv").write_bytes(b"clip-data" * 50)
                ingest = client.post(
                    "/api/ingest/folder",
                    json={"folder_path": str(tmp_path / "src_media"), "start_backup": True},
                )
                self.assertEqual(ingest.status_code, 200)
                job_id = ingest.json()["job"]["id"]

                deadline = time.monotonic() + 10.0
                while time.monotonic() < deadline:
                    jobs = client.get("/api/jobs").json()["jobs"]
                    cur = next(j for j in jobs if j["id"] == job_id)
                    if cur["status"] != "running":
                        break
                    time.sleep(0.05)

                hist = client.get("/api/history?camera=Insta360")
                self.assertEqual(hist.status_code, 200)
                self.assertEqual(hist.json()["total"], 1)
                self.assertEqual(hist.json()["items"][0]["status"], "verified")

                csv_res = client.get("/api/history/export.csv")
                self.assertEqual(csv_res.status_code, 200)
                self.assertIn("VID_20261221_120000_00_010.insv", csv_res.text)

                patch_res = client.patch(
                    "/api/settings",
                    json={"folder_template": "{date}/{camera}", "include_proxies": False},
                )
                self.assertEqual(patch_res.status_code, 200)
                self.assertEqual(patch_res.json()["settings"]["folder_template"], "{date}/{camera}")
                self.assertFalse(patch_res.json()["settings"]["include_proxies"])

    def test_autostart_isolated_registry_key(self) -> None:
        if os.name != "nt":
            self.skipTest("Windows registry test")
        import winreg

        test_key = r"Software\CamUP_UnitTest_Temp"
        try:
            enabled = set_autostart(True, key_path=test_key, value_name="CamUPTest")
            self.assertTrue(enabled["enabled"])
            checked = get_autostart_status(key_path=test_key, value_name="CamUPTest")
            self.assertTrue(checked["enabled"])
            disabled = set_autostart(False, key_path=test_key, value_name="CamUPTest")
            self.assertFalse(disabled["enabled"])
        finally:
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, test_key)
            except OSError:
                pass

    def test_startup_command_frozen_and_source(self) -> None:
        frozen_cmd = get_startup_command(frozen=True, executable=r"C:\Apps\CamUP\CamUP.exe", platform="win32")
        self.assertTrue(frozen_cmd.endswith('CamUP.exe" --mode app --silent'))
        source_cmd = get_startup_command(root_dir=Path(r"D:\CamUP"), frozen=False, platform="win32")
        self.assertIn("Launch_CamUP_Silent.vbs", source_cmd)

        mac_frozen = get_startup_command(
            frozen=True,
            executable="/Applications/CamUP.app/Contents/MacOS/CamUP",
            platform="darwin",
        )
        self.assertEqual(mac_frozen, '"/Applications/CamUP.app/Contents/MacOS/CamUP" --mode app --silent')

        with patch.dict(os.environ, {"CAMUP_APP_EXECUTABLE": "/Applications/CamUP.app/Contents/MacOS/CamUP"}, clear=False):
            mac_launcher = get_startup_command(frozen=False, platform="darwin")
            self.assertEqual(mac_launcher, '"/Applications/CamUP.app/Contents/MacOS/CamUP" --mode app --silent')

    def test_macos_launchagent_autostart_isolated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plist = Path(tmp) / "Library" / "LaunchAgents" / "com.camup.agent.plist"
            status0 = get_autostart_status(plist_path=plist, platform="darwin")
            self.assertTrue(status0["supported"])
            self.assertFalse(status0["enabled"])
            self.assertEqual(status0["platform"], "darwin")

            enabled = set_autostart(True, root_dir=Path(tmp), plist_path=plist, platform="darwin")
            self.assertTrue(enabled["enabled"])
            self.assertTrue(plist.is_file())
            status1 = get_autostart_status(plist_path=plist, platform="darwin")
            self.assertTrue(status1["enabled"])

            disabled = set_autostart(False, root_dir=Path(tmp), plist_path=plist, platform="darwin")
            self.assertFalse(disabled["enabled"])
            self.assertFalse(plist.is_file())

    def test_window_show_route_hook(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "CAMUP_DATA_DIR": str(Path(tmp) / "data"),
                "CAMUP_DISABLE_USB_WATCHER": "1",
            }
            called = []
            with patch.dict(os.environ, env, clear=False):
                app = create_app(on_show_window=lambda: (called.append(True) or True))
                client = TestClient(app)
                res = client.post("/api/window/show")
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.json(), {"shown": True})
                self.assertEqual(len(called), 1)

    def test_window_appearance_route_and_backdrop_map(self) -> None:
        from backend.desktop import DWMSBT_MAP, MAC_VIBRANCY_MATERIAL_MAP, apply_win32_backdrop

        self.assertEqual(
            DWMSBT_MAP,
            {"solid": 1, "mica": 2, "acrylic": 3, "mica_alt": 4},
        )
        self.assertEqual(
            MAC_VIBRANCY_MATERIAL_MAP,
            {
                "solid": None,
                "mica": ("NSVisualEffectMaterialUnderWindowBackground", 21),
                "acrylic": ("NSVisualEffectMaterialHUDWindow", 13),
                "mica_alt": ("NSVisualEffectMaterialSidebar", 7),
            },
        )
        self.assertFalse(apply_win32_backdrop(0, "dark", "mica"))
        self.assertFalse(apply_win32_backdrop(1234, "dark", "invalid"))

        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "CAMUP_DATA_DIR": str(Path(tmp) / "data"),
                "CAMUP_DISABLE_USB_WATCHER": "1",
            }
            calls: list[tuple[str, str]] = []

            def _apply(theme: str, material: str) -> dict[str, object]:
                calls.append((theme, material))
                return {
                    "applied": True,
                    "native_backdrop": True,
                    "custom_chrome": True,
                    "maximized": False,
                    "platform": "win32",
                    "theme": theme,
                    "material": material,
                }

            control_calls: list[str] = []

            def _control(action: str) -> dict[str, object]:
                control_calls.append(action)
                return {
                    "ok": True,
                    "action": action,
                    "maximized": action == "toggle_maximize",
                }

            with patch.dict(os.environ, env, clear=False):
                app = create_app(on_apply_appearance=_apply, on_window_control=_control)
                client = TestClient(app)

                ok = client.post("/api/window/appearance", json={"theme": "light", "material": "acrylic"})
                self.assertEqual(ok.status_code, 200)
                self.assertEqual(
                    ok.json(),
                    {
                        "applied": True,
                        "native_backdrop": True,
                        "custom_chrome": True,
                        "maximized": False,
                        "platform": "win32",
                        "theme": "light",
                        "material": "acrylic",
                    },
                )
                self.assertEqual(calls, [("light", "acrylic")])

                bad_theme = client.post("/api/window/appearance", json={"theme": "sepia", "material": "mica"})
                self.assertEqual(bad_theme.status_code, 422)

                bad_mat = client.post("/api/window/appearance", json={"theme": "dark", "material": "glass"})
                self.assertEqual(bad_mat.status_code, 422)

                cross = client.post(
                    "/api/window/appearance",
                    json={"theme": "dark", "material": "mica"},
                    headers={"Origin": "https://evil.example"},
                )
                self.assertEqual(cross.status_code, 403)

                for action in (
                    "minimize",
                    "toggle_maximize",
                    "close",
                    "drag",
                    "resize_top",
                    "resize_top_left",
                    "resize_top_right",
                ):
                    ctrl = client.post("/api/window/control", json={"action": action})
                    self.assertEqual(ctrl.status_code, 200)
                    self.assertEqual(
                        ctrl.json(),
                        {
                            "ok": True,
                            "action": action,
                            "maximized": action == "toggle_maximize",
                        },
                    )
                self.assertEqual(
                    control_calls,
                    [
                        "minimize",
                        "toggle_maximize",
                        "close",
                        "drag",
                        "resize_top",
                        "resize_top_left",
                        "resize_top_right",
                    ],
                )
                bad_ctrl = client.post("/api/window/control", json={"action": "explode"})
                self.assertEqual(bad_ctrl.status_code, 422)
                cross_ctrl = client.post(
                    "/api/window/control",
                    json={"action": "minimize"},
                    headers={"Origin": "https://evil.example"},
                )
                self.assertEqual(cross_ctrl.status_code, 403)

                default_app = create_app()
                default_client = TestClient(default_app)
                fallback = default_client.post("/api/window/appearance", json={"theme": "dark", "material": "mica_alt"})
                self.assertEqual(fallback.status_code, 200)
                body = fallback.json()
                self.assertFalse(body["applied"])
                self.assertFalse(body["native_backdrop"])
                self.assertFalse(body["custom_chrome"])
                self.assertFalse(body["maximized"])
                self.assertEqual(body["theme"], "dark")
                self.assertEqual(body["material"], "mica_alt")
                self.assertIn("platform", body)

                fallback_ctrl = default_client.post("/api/window/control", json={"action": "minimize"})
                self.assertEqual(fallback_ctrl.status_code, 200)
                self.assertEqual(
                    fallback_ctrl.json(),
                    {"ok": False, "action": "minimize", "maximized": False},
                )

    def test_mac_titlebar_drag_point_hit_test(self) -> None:
        from backend.desktop import _is_mac_titlebar_drag_point

        self.assertFalse(_is_mac_titlebar_drag_point(20, 802, 1240, 820))
        self.assertFalse(_is_mac_titlebar_drag_point(66, 802, 1240, 820))
        self.assertFalse(_is_mac_titlebar_drag_point(300, 818, 1240, 820))
        self.assertTrue(_is_mac_titlebar_drag_point(140, 802, 1240, 820))
        self.assertTrue(_is_mac_titlebar_drag_point(640, 802, 1240, 820))
        self.assertFalse(_is_mac_titlebar_drag_point(640, 780, 1240, 820))
        self.assertFalse(_is_mac_titlebar_drag_point(900, 802, 920, 820))
        self.assertTrue(_is_mac_titlebar_drag_point(400, 802, 920, 820))
        self.assertFalse(_is_mac_titlebar_drag_point(640, 802, 1240, 820, fullscreen=True))

    def test_security_guards_csv_sanitization_and_readonly_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            env = {
                "CAMUP_DATA_DIR": str(tmp_path / "data"),
                "CAMUP_DISABLE_USB_WATCHER": "1",
            }
            with patch.dict(os.environ, env, clear=False):
                app = create_app()
                client = TestClient(app)

                # Invalid Host header -> 400
                bad_host = client.get("/api/health", headers={"Host": "evil.example"})
                self.assertEqual(bad_host.status_code, 400)

                # Cross-origin POST -> 403
                bad_origin = client.post("/api/window/show", headers={"Origin": "https://evil.example"})
                self.assertEqual(bad_origin.status_code, 403)

                # Cross-site Sec-Fetch-Site POST -> 403
                bad_fetch = client.post("/api/window/show", headers={"Sec-Fetch-Site": "cross-site"})
                self.assertEqual(bad_fetch.status_code, 403)

                # Read-only local destination test must not create missing directory.
                missing_dir = tmp_path / "must_not_be_created"
                self.assertFalse(missing_dir.exists())
                create_res = client.post(
                    "/api/destinations",
                    json={"name": "Future Dir", "provider": "local", "target_path": str(missing_dir), "enabled": True},
                )
                self.assertEqual(create_res.status_code, 201)
                dest_id = create_res.json()["destination"]["id"]
                test_res = client.post(f"/api/destinations/{dest_id}/test")
                self.assertEqual(test_res.status_code, 200)
                self.assertTrue(test_res.json()["result"]["ok"])
                self.assertFalse(missing_dir.exists())

                # PATCH destination edits name & target_path and rejects blank name.
                blank_patch = client.patch(f"/api/destinations/{dest_id}", json={"name": "   "})
                self.assertEqual(blank_patch.status_code, 400)
                ok_patch = client.patch(
                    f"/api/destinations/{dest_id}",
                    json={"name": "Renamed Dir", "target_path": str(tmp_path / "renamed")},
                )
                self.assertEqual(ok_patch.status_code, 200)
                self.assertEqual(ok_patch.json()["destination"]["name"], "Renamed Dir")

                # CSV formula injection neutralization.
                job = app.state.ctx.db.create_job("folder", "Insta360", "Card", str(tmp_path), "S1", 1, 10)
                app.state.ctx.db.create_backup_item(
                    job_id=job["id"],
                    destination_id=dest_id,
                    destination_name="Renamed Dir",
                    camera_type="Insta360",
                    source_path="=cmd|'/C calc'!A0",
                    relative_path="=cmd",
                    file_name="=SUM(1,2).mp4",
                    capture_date="2026-12-21",
                    file_size=10,
                    mtime_ns=0,
                    fast_hash="hash_csv",
                    remote_path="@danger/path",
                    status="verified",
                )
                csv_res = client.get("/api/history/export.csv")
                self.assertEqual(csv_res.status_code, 200)
                self.assertIn("'=SUM(1,2).mp4", csv_res.text)
                self.assertIn("'@danger/path", csv_res.text)

    def test_usb_watcher_detects_sd_card_swap(self) -> None:
        from backend.camera_detector import ScanResult
        from backend.usb_watcher import ConnectedDevice, USBWatcher

        if os.name != "nt":
            self.skipTest("Windows USB watcher test")

        arrivals: list[ConnectedDevice] = []
        removals: list[str] = []
        watcher = USBWatcher(
            get_settings=lambda: {},
            on_camera_arrived=lambda d: arrivals.append(d),
            on_camera_removed=lambda did: removals.append(did),
            disabled=False,
        )
        old_dev = ConnectedDevice(
            drive_id="E",
            root_path="E:\\",
            label="CARD_1",
            volume_serial="11111111",
            camera_type="Insta360",
            drive_type="removable",
            total_files=1,
            total_bytes=100,
            proxy_count=0,
            paired_groups=1,
            free_bytes=500,
            total_disk_bytes=1000,
        )
        watcher._devices["E"] = old_dev

        new_scan = ScanResult(
            root_path="E:\\",
            camera_type="DJI_Action",
            device_label="CARD_2",
            volume_serial="22222222",
            has_dcim=True,
            total_files=2,
            total_bytes=200,
            proxy_count=0,
            paired_groups=2,
        )
        with patch("backend.usb_watcher._list_candidate_drives", return_value=[("E:\\", "removable")]), patch(
            "backend.usb_watcher._query_volume_info", return_value=("CARD_2", "22222222")
        ), patch("backend.usb_watcher.scan_camera_source", return_value=new_scan), patch(
            "backend.usb_watcher._query_disk_space", return_value=(400, 1000)
        ), patch("backend.usb_watcher._detect_mtp_pnp_devices", return_value=[]):
            watcher.force_rescan(notify_arrivals=True)

        self.assertEqual(removals, ["E"])
        self.assertEqual(len(arrivals), 1)
        self.assertEqual(arrivals[0].volume_serial, "22222222")
        self.assertEqual(arrivals[0].camera_type, "DJI_Action")

    def test_macos_volumes_watcher_arrival_and_swap(self) -> None:
        from backend.camera_detector import ScanResult
        from backend.usb_watcher import ConnectedDevice, USBWatcher, mac_drive_id

        arrivals: list[ConnectedDevice] = []
        removals: list[str] = []
        watcher = USBWatcher(
            get_settings=lambda: {},
            on_camera_arrived=lambda d: arrivals.append(d),
            on_camera_removed=lambda did: removals.append(did),
            disabled=False,
        )
        vol_path = "/Volumes/INSTA360"
        expected_id = mac_drive_id(Path(vol_path))
        scan1 = ScanResult(
            root_path=vol_path,
            camera_type="Insta360",
            device_label="INSTA360",
            volume_serial="UUID-1111",
            has_dcim=True,
            total_files=4,
            total_bytes=400,
            proxy_count=1,
            paired_groups=2,
        )
        scan2 = ScanResult(
            root_path=vol_path,
            camera_type="DJI_Action",
            device_label="INSTA360",
            volume_serial="UUID-2222",
            has_dcim=True,
            total_files=2,
            total_bytes=200,
            proxy_count=0,
            paired_groups=1,
        )
        with patch("backend.usb_watcher.sys.platform", "darwin"), patch(
            "backend.usb_watcher._list_candidate_drives", return_value=[(vol_path, "removable")]
        ), patch("backend.usb_watcher._query_disk_space", return_value=(1000, 2000)), patch(
            "backend.usb_watcher._detect_mtp_pnp_devices", return_value=[]
        ):
            with patch("backend.usb_watcher._query_volume_info", return_value=("INSTA360", "UUID-1111")), patch(
                "backend.usb_watcher.scan_camera_source", return_value=scan1
            ):
                watcher.force_rescan(notify_arrivals=True)
            self.assertEqual(len(arrivals), 1)
            self.assertEqual(arrivals[0].drive_id, expected_id)
            self.assertEqual(removals, [])

            with patch("backend.usb_watcher._query_volume_info", return_value=("INSTA360", "UUID-2222")), patch(
                "backend.usb_watcher.scan_camera_source", return_value=scan2
            ):
                watcher.force_rescan(notify_arrivals=True)
            self.assertEqual(removals, [expected_id])
            self.assertEqual(len(arrivals), 2)
            self.assertEqual(arrivals[1].volume_serial, "UUID-2222")


if __name__ == "__main__":
    unittest.main()
