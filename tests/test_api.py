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

    def test_configure_mac_window_vibrancy_sibling_hierarchy_and_modes(self) -> None:
        from types import SimpleNamespace

        from backend.desktop import _configure_mac_window_vibrancy

        class _FakeSize:
            def __init__(self, width: float, height: float) -> None:
                self.width = width
                self.height = height

        class _FakeOrigin:
            def __init__(self, x: float, y: float) -> None:
                self.x = x
                self.y = y

        class _FakeRect:
            def __init__(self, x: float, y: float, w: float, h: float) -> None:
                self.origin = _FakeOrigin(x, y)
                self.size = _FakeSize(w, h)

        call_log: list[str] = []

        class _FakeNSView:
            def __init__(self, frame: _FakeRect | None = None) -> None:
                self._frame = frame or _FakeRect(0, 0, 1240, 820)
                self._subviews: list[object] = []
                self._superview: object | None = None
                self.autoresizing_mask: int | None = None
                self.translates_mask: bool | None = None
                self.hidden = False
                self.wants_layer_called = False
                self.layer_called = False
                self.needs_layout = False
                self.layout_ran = False
                self.needs_display = False

            @classmethod
            def alloc(cls):
                return SimpleNamespace(initWithFrame_=lambda frame: cls(frame))

            def frame(self) -> _FakeRect:
                return self._frame

            def bounds(self) -> _FakeRect:
                return _FakeRect(0, 0, self._frame.size.width, self._frame.size.height)

            def setFrame_(self, frame: _FakeRect) -> None:
                self._frame = frame

            def subviews(self) -> list[object]:
                return list(self._subviews)

            def superview(self) -> object | None:
                return self._superview

            def removeFromSuperview(self) -> None:
                call_log.append(f"removeFromSuperview:{type(self).__name__}")
                if self._superview is not None and hasattr(self._superview, "_subviews"):
                    self._superview._subviews = [v for v in self._superview._subviews if v is not self]
                self._superview = None

            def addSubview_(self, view: object) -> None:
                call_log.append(f"addSubview:{type(view).__name__}")
                self._subviews.append(view)
                view._superview = self

            def addSubview_positioned_relativeTo_(self, view: object, positioned: int, relative_to: object) -> None:
                call_log.append(f"addSubviewPositioned:{type(view).__name__}:{positioned}:{type(relative_to).__name__}")
                if relative_to in self._subviews:
                    idx = self._subviews.index(relative_to)
                    insert_at = idx + 1 if positioned == 1 else idx
                    self._subviews.insert(insert_at, view)
                else:
                    self._subviews.append(view)
                view._superview = self

            def setAutoresizingMask_(self, mask: int) -> None:
                self.autoresizing_mask = mask

            def setTranslatesAutoresizingMaskIntoConstraints_(self, val: bool) -> None:
                self.translates_mask = val

            def setHidden_(self, hidden: bool) -> None:
                self.hidden = hidden

            def setWantsLayer_(self, _val: bool) -> None:
                self.wants_layer_called = True
                raise AssertionError("setWantsLayer_ must not be called")

            def layer(self) -> None:
                self.layer_called = True
                raise AssertionError("layer() must not be called")

            def setNeedsLayout_(self, val: bool) -> None:
                self.needs_layout = val

            def layoutSubtreeIfNeeded(self) -> None:
                self.layout_ran = True

            def setNeedsDisplay_(self, val: bool) -> None:
                self.needs_display = val

        class _FakeNSVisualEffectView(_FakeNSView):
            def __init__(self, frame: _FakeRect | None = None) -> None:
                super().__init__(frame)
                self.material: int | None = None
                self.blending_mode: int | None = None
                self.state: int | None = None

            def setMaterial_(self, val: int) -> None:
                self.material = val

            def setBlendingMode_(self, val: int) -> None:
                self.blending_mode = val

            def setState_(self, val: int) -> None:
                self.state = val

        class _FakeWKWebView(_FakeNSView):
            def __init__(self, frame: _FakeRect | None = None) -> None:
                super().__init__(frame)
                self.kv_values: dict[str, object] = {}
                self.under_page_bg: object = None

            def loadRequest_(self, _req: object) -> None:
                return None

            def setValue_forKey_(self, value: object, key: str) -> None:
                self.kv_values[key] = value

            def setUnderPageBackgroundColor_(self, color: object) -> None:
                self.under_page_bg = color

        class _FakeNSWindow:
            def __init__(self, content_view: object | None = None, frame: _FakeRect | None = None) -> None:
                self._frame = frame or _FakeRect(0, 0, 1240, 820)
                self._theme_frame = _FakeNSView(self._frame)
                self._content_view = content_view
                if self._content_view is not None:
                    self._content_view._superview = self._theme_frame
                self.opaque: bool | None = None
                self.has_shadow: bool | None = None
                self.bg_color: object = None
                self.first_responder: object = None

            def contentView(self) -> object | None:
                return self._content_view

            def setContentView_(self, view: object) -> None:
                call_log.append(f"setContentView:{type(view).__name__}")
                if self._content_view is not None:
                    self._content_view._superview = None
                self._content_view = view
                if view is not None:
                    view._superview = self._theme_frame

            def frame(self) -> _FakeRect:
                return self._frame

            def contentLayoutRect(self) -> _FakeRect:
                return _FakeRect(0, 0, self._frame.size.width, self._frame.size.height)

            def contentRectForFrameRect_(self, frame: _FakeRect) -> _FakeRect:
                return _FakeRect(0, 0, frame.size.width, frame.size.height)

            def makeFirstResponder_(self, view: object) -> None:
                self.first_responder = view

            def setOpaque_(self, val: bool) -> None:
                self.opaque = val

            def setHasShadow_(self, val: bool) -> None:
                self.has_shadow = val

            def setBackgroundColor_(self, color: object) -> None:
                self.bg_color = color

        fake_appkit = SimpleNamespace(
            NSView=_FakeNSView,
            NSVisualEffectView=_FakeNSVisualEffectView,
            NSViewWidthSizable=2,
            NSViewHeightSizable=16,
            NSWindowAbove=1,
            NSVisualEffectBlendingModeBehindWindow=0,
            NSVisualEffectStateActive=1,
            NSVisualEffectStateInactive=2,
            NSVisualEffectMaterialUnderWindowBackground=21,
            NSVisualEffectMaterialHUDWindow=13,
            NSVisualEffectMaterialSidebar=7,
            NSMakeRect=lambda x, y, w, h: _FakeRect(x, y, w, h),
        )
        bg = object()
        clear = object()

        # Case 1: wk not yet attached to any window, vibrant modes (acrylic, mica, mica_alt)
        for mat, expected_mat in (("acrylic", 13), ("mica", 21), ("mica_alt", 7)):
            call_log.clear()
            win = _FakeNSWindow(content_view=_FakeNSView(_FakeRect(0, 0, 1240, 820)))
            wk = _FakeWKWebView(_FakeRect(0, 0, 1240, 820))
            root, vev, ok = _configure_mac_window_vibrancy(
                win,
                wk,
                fake_appkit,
                theme="dark",
                material=mat,
                bg_color=bg,
                clear_color=clear,
            )
            self.assertTrue(ok)
            self.assertIs(win.contentView(), root)
            self.assertIs(type(root), _FakeNSView)
            self.assertIsNot(type(root), _FakeNSVisualEffectView)
            self.assertEqual(root.subviews(), [vev, wk])
            self.assertIs(wk.superview(), root)
            self.assertIs(vev.superview(), root)
            self.assertIs(win.first_responder, wk)
            self.assertIn("addSubviewPositioned:_FakeWKWebView:1:_FakeNSVisualEffectView", call_log)
            self.assertFalse(wk.wants_layer_called)
            self.assertFalse(wk.layer_called)
            self.assertFalse(vev.wants_layer_called)
            self.assertFalse(vev.layer_called)
            self.assertEqual(wk.kv_values, {"drawsBackground": False})
            self.assertIs(wk.under_page_bg, clear)
            self.assertFalse(win.opaque)
            self.assertTrue(win.has_shadow)
            self.assertIs(win.bg_color, clear)
            self.assertFalse(vev.hidden)
            self.assertEqual(vev.blending_mode, 0)
            self.assertEqual(vev.state, 1)
            self.assertEqual(vev.material, expected_mat)

        # Case 2: wk already started as ns_win.contentView() inside NSThemeFrame
        call_log.clear()
        wk2 = _FakeWKWebView(_FakeRect(0, 0, 1240, 820))
        win2 = _FakeNSWindow(content_view=wk2)
        self.assertIs(wk2.superview(), win2._theme_frame)
        root2, vev2, ok2 = _configure_mac_window_vibrancy(
            win2,
            wk2,
            fake_appkit,
            theme="dark",
            material="mica",
            bg_color=bg,
            clear_color=clear,
        )
        self.assertTrue(ok2)
        self.assertEqual(call_log[0], "setContentView:_FakeNSView")
        self.assertNotIn("removeFromSuperview:_FakeWKWebView", call_log)
        self.assertEqual(root2.subviews(), [vev2, wk2])
        self.assertEqual((wk2.bounds().size.width, wk2.bounds().size.height), (1240, 820))
        self.assertEqual((vev2.bounds().size.width, vev2.bounds().size.height), (1240, 820))

        # Case 3: mode switching mica -> acrylic -> solid -> mica_alt reuses root & vev
        r_acr, v_acr, ok_acr = _configure_mac_window_vibrancy(
            win2, wk2, fake_appkit, theme="dark", material="acrylic", bg_color=bg, clear_color=clear
        )
        self.assertTrue(ok_acr)
        self.assertIs(r_acr, root2)
        self.assertIs(v_acr, vev2)
        self.assertEqual(len(root2.subviews()), 2)
        self.assertEqual(vev2.material, 13)

        r_sol, v_sol, ok_sol = _configure_mac_window_vibrancy(
            win2, wk2, fake_appkit, theme="light", material="solid", bg_color=bg, clear_color=clear
        )
        self.assertTrue(ok_sol)
        self.assertIs(r_sol, root2)
        self.assertIs(v_sol, vev2)
        self.assertEqual(len(root2.subviews()), 2)
        self.assertTrue(vev2.hidden)
        self.assertEqual(vev2.state, 2)
        self.assertTrue(win2.opaque)
        self.assertIs(win2.bg_color, bg)
        self.assertEqual(wk2.kv_values, {"drawsBackground": True})
        self.assertIs(wk2.under_page_bg, bg)

        r_alt, v_alt, ok_alt = _configure_mac_window_vibrancy(
            win2, wk2, fake_appkit, theme="dark", material="mica_alt", bg_color=bg, clear_color=clear
        )
        self.assertTrue(ok_alt)
        self.assertIs(r_alt, root2)
        self.assertIs(v_alt, vev2)
        self.assertEqual(len(root2.subviews()), 2)
        self.assertFalse(vev2.hidden)
        self.assertEqual(vev2.material, 7)
        self.assertEqual(vev2.state, 1)
        self.assertFalse(win2.opaque)
        self.assertIs(win2.bg_color, clear)
        self.assertEqual(wk2.kv_values, {"drawsBackground": False})
        self.assertIs(wk2.under_page_bg, clear)

        # Case 4: legacy fallback to drawsTransparentBackground when drawsBackground raises
        class _LegacyWKWebView(_FakeWKWebView):
            def setValue_forKey_(self, value: object, key: str) -> None:
                if key == "drawsBackground":
                    raise KeyError("drawsBackground")
                super().setValue_forKey_(value, key)

        wk4 = _LegacyWKWebView(_FakeRect(0, 0, 1240, 820))
        win4 = _FakeNSWindow(content_view=_FakeNSView(_FakeRect(0, 0, 1240, 820)))
        _r4, _v4, ok4_acr = _configure_mac_window_vibrancy(
            win4, wk4, fake_appkit, theme="dark", material="acrylic", bg_color=bg, clear_color=clear
        )
        self.assertTrue(ok4_acr)
        self.assertEqual(wk4.kv_values, {"drawsTransparentBackground": True})

        _r4b, _v4b, ok4_sol = _configure_mac_window_vibrancy(
            win4, wk4, fake_appkit, theme="light", material="solid", bg_color=bg, clear_color=clear
        )
        self.assertTrue(ok4_sol)
        self.assertEqual(wk4.kv_values, {"drawsTransparentBackground": False})

    def test_resolve_mac_target_window_ignores_other_app_windows(self) -> None:
        from types import SimpleNamespace

        from backend.desktop import _configure_mac_window_vibrancy, _resolve_mac_target_window

        class _Rect:
            def __init__(self, w: float, h: float) -> None:
                self.origin = SimpleNamespace(x=0.0, y=0.0)
                self.size = SimpleNamespace(width=w, height=h)

        class _View:
            def __init__(self, frame: _Rect) -> None:
                self._frame = frame
                self._subviews: list[object] = []
                self._superview: object | None = None

            @classmethod
            def alloc(cls):
                return SimpleNamespace(initWithFrame_=lambda frame: cls(frame))

            def frame(self) -> _Rect:
                return self._frame

            def bounds(self) -> _Rect:
                return _Rect(self._frame.size.width, self._frame.size.height)

            def setFrame_(self, frame: _Rect) -> None:
                self._frame = frame

            def subviews(self) -> list[object]:
                return list(self._subviews)

            def superview(self) -> object | None:
                return self._superview

            def removeFromSuperview(self) -> None:
                if self._superview is not None and hasattr(self._superview, "_subviews"):
                    self._superview._subviews = [v for v in self._superview._subviews if v is not self]
                self._superview = None

            def addSubview_(self, view: object) -> None:
                self._subviews.append(view)
                view._superview = self

            def addSubview_positioned_relativeTo_(self, view: object, positioned: int, relative_to: object) -> None:
                if relative_to in self._subviews:
                    idx = self._subviews.index(relative_to)
                    self._subviews.insert(idx + 1 if positioned == 1 else idx, view)
                else:
                    self._subviews.append(view)
                view._superview = self

            def setAutoresizingMask_(self, _mask: int) -> None:
                return None

            def setHidden_(self, _hidden: bool) -> None:
                return None

        class _VEV(_View):
            def setMaterial_(self, _val: int) -> None:
                return None

            def setBlendingMode_(self, _val: int) -> None:
                return None

            def setState_(self, _val: int) -> None:
                return None

        class _WK(_View):
            def loadRequest_(self, _req: object) -> None:
                return None

            def setValue_forKey_(self, _val: object, _key: str) -> None:
                return None

        class _Win:
            def __init__(self, frame: _Rect, cv: object) -> None:
                self._frame = frame
                self._cv = cv

            def contentView(self) -> object:
                return self._cv

            def setContentView_(self, view: object) -> None:
                self._cv = view

            def frame(self) -> _Rect:
                return self._frame

            def contentLayoutRect(self) -> _Rect:
                return _Rect(self._frame.size.width, self._frame.size.height)

            def makeFirstResponder_(self, _view: object) -> None:
                return None

            def setOpaque_(self, _val: bool) -> None:
                return None

            def setHasShadow_(self, _val: bool) -> None:
                return None

            def setBackgroundColor_(self, _color: object) -> None:
                return None

        wk = _WK(_Rect(1240, 820))
        camup_win = _Win(_Rect(1240, 820), wk)
        decoy_cv = _View(_Rect(500, 500))
        decoy_wk = _WK(_Rect(500, 500))
        decoy_win = _Win(_Rect(500, 500), decoy_cv)
        py_win = SimpleNamespace(uid="master", native=camup_win)
        # Put decoy first so a bug that picks the first BrowserView entry fails.
        bv_map = {
            "decoy": SimpleNamespace(window=decoy_win, webview=decoy_wk),
            "master": SimpleNamespace(window=camup_win, webview=wk),
        }

        target_win, target_wk = _resolve_mac_target_window(py_win, bv_map)
        self.assertIs(target_win, camup_win)
        self.assertIsNot(target_win, decoy_win)
        self.assertIs(target_wk, wk)

        # Direct contentView loadRequest_ fallback before vibrancy wraps contentView in root.
        fb_direct_win, fb_direct_wk = _resolve_mac_target_window(py_win, {})
        self.assertIs(fb_direct_win, camup_win)
        self.assertIs(fb_direct_wk, wk)

        fake_appkit = SimpleNamespace(
            NSView=_View,
            NSVisualEffectView=_VEV,
            NSViewWidthSizable=2,
            NSViewHeightSizable=16,
            NSWindowAbove=1,
            NSVisualEffectBlendingModeBehindWindow=0,
            NSVisualEffectStateActive=1,
            NSVisualEffectStateInactive=2,
            NSVisualEffectMaterialHUDWindow=13,
            NSAppearanceNameDarkAqua="NSAppearanceNameDarkAqua",
            NSAppearanceNameAqua="NSAppearanceNameAqua",
            NSAppearance=SimpleNamespace(appearanceNamed_=lambda _name: object()),
            NSApplication=SimpleNamespace(
                sharedApplication=lambda: SimpleNamespace(
                    setAppearance_=lambda _a: None,
                    windows=lambda: [decoy_win, camup_win],
                )
            ),
            NSColor=SimpleNamespace(
                colorWithSRGBRed_green_blue_alpha_=lambda *args: args,
                clearColor=lambda: "clear",
            ),
            NSWindowCloseButton=0,
            NSWindowMiniaturizeButton=1,
            NSWindowZoomButton=2,
            NSWindowStyleMaskFullSizeContentView=1 << 15,
            NSWindowTitleHidden=1,
            NSEventMaskLeftMouseDown=1 << 1,
            NSWindowStyleMaskFullScreen=1 << 14,
            NSEvent=SimpleNamespace(
                addLocalMonitorForEventsMatchingMask_handler_=lambda _mask, handler: handler
            ),
            NSMakeRect=lambda _x, _y, w, h: _Rect(w, h),
        )
        # Add window chrome hooks required by DesktopWindow.apply_appearance.
        for win_obj in (camup_win, decoy_win):
            win_obj.setAppearance_ = lambda _a: None
            win_obj.styleMask = lambda: 0
            win_obj.setStyleMask_ = lambda _m: None
            win_obj.setTitlebarAppearsTransparent_ = lambda _v: None
            win_obj.setTitleVisibility_ = lambda _v: None
            win_obj.standardWindowButton_ = lambda _b: None
            win_obj.setMovable_ = lambda _v: None
            win_obj.setMovableByWindowBackground_ = lambda _v: None
            win_obj.invalidateShadow = lambda: None

        from backend.desktop import DesktopWindow

        fake_app_helper = SimpleNamespace(callAfter=lambda fn: fn())
        fake_pyobjc_tools = SimpleNamespace(AppHelper=fake_app_helper)
        fake_cocoa = SimpleNamespace(BrowserView=SimpleNamespace(instances=bv_map))
        desktop = DesktopWindow(url="http://127.0.0.1:18781", start_hidden=False)
        desktop._window = py_win

        with patch("backend.desktop.sys.platform", "darwin"), patch.dict(
            "sys.modules",
            {
                "AppKit": fake_appkit,
                "PyObjCTools": fake_pyobjc_tools,
                "PyObjCTools.AppHelper": fake_app_helper,
                "webview.platforms.cocoa": fake_cocoa,
            },
        ):
            res = desktop.apply_appearance("dark", "acrylic")

        self.assertTrue(res["applied"])
        self.assertTrue(res["native_backdrop"])
        root = desktop._mac_root_view
        vev = desktop._mac_vev
        self.assertIsNotNone(root)
        self.assertIsNotNone(vev)
        self.assertEqual(camup_win.contentView().subviews(), [vev, wk])
        self.assertIs(camup_win.contentView(), root)
        self.assertEqual((wk.bounds().size.width, wk.bounds().size.height), (1240, 820))
        self.assertIs(decoy_win.contentView(), decoy_cv)
        self.assertEqual(decoy_cv.subviews(), [])

        # Post-wrap fallback without BrowserView entry still resolves native window and child WKWebView.
        fb_win, fb_wk = _resolve_mac_target_window(py_win, {})
        self.assertIs(fb_win, camup_win)
        self.assertIs(fb_wk, wk)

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

    def test_spa_index_disables_http_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_dist = tmp_path / "dist"
            fake_dist.mkdir(parents=True)
            (fake_dist / "index.html").write_text("<html><body>CamUP</body></html>", encoding="utf-8")
            env = {
                "CAMUP_DATA_DIR": str(tmp_path / "data"),
                "CAMUP_DISABLE_USB_WATCHER": "1",
            }
            with patch.dict(os.environ, env, clear=False), patch("backend.api.FRONTEND_DIST", fake_dist):
                app = create_app()
                client = TestClient(app)
                res = client.get("/")
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.headers.get("cache-control"), "no-store")
                fallback = client.get("/settings")
                self.assertEqual(fallback.status_code, 200)
                self.assertEqual(fallback.headers.get("cache-control"), "no-store")
                direct = client.get("/index.html")
                self.assertEqual(direct.status_code, 200)
                self.assertEqual(direct.headers.get("cache-control"), "no-store")

    def test_resolve_win32_webview2_runtime_fallback(self) -> None:
        import build_exe
        from backend.desktop import _resolve_win32_webview2_runtime_fallback

        self.assertIn("certifi", build_exe.COLLECT_ALL)
        self.assertIn("certifi", build_exe.HIDDEN_IMPORTS)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "EdgeWebView" / "Application"
            broken = root / "159.0.4402.78"
            broken.mkdir(parents=True)
            older_good = root / "158.0.1.1"
            older_good.mkdir(parents=True)
            (older_good / "msedgewebview2.exe").write_bytes(b"mz")
            newest_good = root / "159.0.4402.72"
            newest_good.mkdir(parents=True)
            (newest_good / "msedgewebview2.exe").write_bytes(b"mz")
            (root / "SetupMetrics").mkdir()

            with patch.dict(os.environ, {"WEBVIEW2_BROWSER_EXECUTABLE_FOLDER": ""}, clear=False):
                # Broken registered .78 falls back to newest intact .72
                hit = _resolve_win32_webview2_runtime_fallback(
                    registered_version="159.0.4402.78",
                    search_roots=[root],
                )
                self.assertEqual(hit, newest_good)

                # Healthy registered .72 returns None (use default system runtime)
                self.assertIsNone(
                    _resolve_win32_webview2_runtime_fallback(
                        registered_version="159.0.4402.72",
                        search_roots=[root],
                    )
                )

                # No intact runtime returns None
                empty_root = Path(tmp) / "Empty"
                empty_root.mkdir()
                self.assertIsNone(
                    _resolve_win32_webview2_runtime_fallback(
                        registered_version="159.0.4402.78",
                        search_roots=[empty_root],
                    )
                )

            # Explicit env override returns None
            with patch.dict(os.environ, {"WEBVIEW2_BROWSER_EXECUTABLE_FOLDER": str(older_good)}, clear=False):
                self.assertIsNone(
                    _resolve_win32_webview2_runtime_fallback(
                        registered_version="159.0.4402.78",
                        search_roots=[root],
                    )
                )


if __name__ == "__main__":
    unittest.main()
