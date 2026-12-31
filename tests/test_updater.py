"""Unit and API tests for CamUP in-app software update checking, verification, and installers."""

from __future__ import annotations

import hashlib
import io
import json
import os
import ssl
import tempfile
import time
import unittest
import urllib.request
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from backend.api import create_app
from backend.updater import (
    _ValidatingRedirectHandler,
    _build_ssl_context,
    _open_validated_url,
    build_macos_updater_script,
    build_windows_updater_script,
    is_newer_version,
    parse_semver,
    parse_sha256sums,
    safe_extract_zip,
    select_release_assets,
    validate_download_url,
    verify_file_sha256,
)


class _FakeHttpResponse:
    def __init__(self, body: bytes, url: str = "https://api.github.com/repos/eugmars825/CamUP/releases/latest") -> None:
        self._buf = io.BytesIO(body)
        self._url = url
        self.headers = {"Content-Length": str(len(body))}

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

    def geturl(self) -> str:
        return self._url

    def __enter__(self) -> "_FakeHttpResponse":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class UpdaterTests(unittest.TestCase):
    def test_semver_comparison(self) -> None:
        self.assertEqual(parse_semver("v0.4.0"), (0, 4, 0))
        self.assertEqual(parse_semver("1.2"), (1, 2, 0))
        self.assertTrue(is_newer_version("v0.5.0", "0.4.0"))
        self.assertTrue(is_newer_version("v0.4.1", "0.4.0"))
        self.assertFalse(is_newer_version("v0.4.0", "0.4.0"))
        self.assertFalse(is_newer_version("v0.3.9", "0.4.0"))

    def test_validate_download_url(self) -> None:
        validate_download_url("https://github.com/eugmars825/CamUP/releases/download/v0.5.0/CamUP-v0.5.0-windows-x64.zip")
        validate_download_url("https://api.github.com/repos/eugmars825/CamUP/releases/latest")
        validate_download_url("https://objects.githubusercontent.com/some-bucket/asset")
        validate_download_url("https://release-assets.githubusercontent.com/some-asset")

        for bad in (
            "http://github.com/eugmars825/CamUP/releases/latest",
            "https://evil.example.com/CamUP.zip",
            "https://github.com/otheruser/CamUP/releases/download/v1.0.0/CamUP.zip",
            "https://api.github.com/repos/otheruser/CamUP/releases/latest",
        ):
            with self.assertRaises(ValueError, msg=bad):
                validate_download_url(bad)

    def test_select_release_assets(self) -> None:
        assets = [
            {"name": "CamUP-v0.5.0-windows-x64.zip", "size": 100, "browser_download_url": "https://github.com/eugmars825/CamUP/releases/download/v0.5.0/CamUP-v0.5.0-windows-x64.zip"},
            {"name": "SHA256SUMS-windows-x64.txt", "size": 10, "browser_download_url": "https://github.com/eugmars825/CamUP/releases/download/v0.5.0/SHA256SUMS-windows-x64.txt"},
            {"name": "CamUP-v0.5.0-macos-arm64.zip", "size": 90, "browser_download_url": "https://github.com/eugmars825/CamUP/releases/download/v0.5.0/CamUP-v0.5.0-macos-arm64.zip"},
            {"name": "CamUP-v0.5.0-macos-arm64.dmg", "size": 95, "browser_download_url": "https://github.com/eugmars825/CamUP/releases/download/v0.5.0/CamUP-v0.5.0-macos-arm64.dmg"},
            {"name": "SHA256SUMS-macos-arm64.txt", "size": 12, "browser_download_url": "https://github.com/eugmars825/CamUP/releases/download/v0.5.0/SHA256SUMS-macos-arm64.txt"},
            {"name": "CamUP-v0.5.0-macos-x86_64.zip", "size": 88, "browser_download_url": "https://github.com/eugmars825/CamUP/releases/download/v0.5.0/CamUP-v0.5.0-macos-x86_64.zip"},
            {"name": "SHA256SUMS-macos-x86_64.txt", "size": 12, "browser_download_url": "https://github.com/eugmars825/CamUP/releases/download/v0.5.0/SHA256SUMS-macos-x86_64.txt"},
        ]

        win_inst, win_sum = select_release_assets(assets, "win32", "AMD64")
        self.assertEqual(win_inst["name"], "CamUP-v0.5.0-windows-x64.zip")
        self.assertEqual(win_sum["name"], "SHA256SUMS-windows-x64.txt")

        arm_inst, arm_sum = select_release_assets(assets, "darwin", "arm64")
        self.assertEqual(arm_inst["name"], "CamUP-v0.5.0-macos-arm64.dmg")
        self.assertEqual(arm_sum["name"], "SHA256SUMS-macos-arm64.txt")

        x64_inst, x64_sum = select_release_assets(assets, "darwin", "x86_64")
        self.assertEqual(x64_inst["name"], "CamUP-v0.5.0-macos-x86_64.zip")
        self.assertEqual(x64_sum["name"], "SHA256SUMS-macos-x86_64.txt")

    def test_sha256sums_and_verification(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "test.zip"
            p.write_bytes(b"camup-release-bytes")
            good = hashlib.sha256(b"camup-release-bytes").hexdigest()
            sums = f"{'a' * 64}  other.zip\n{good} *test.zip\n"
            self.assertEqual(parse_sha256sums(sums, "test.zip"), good)
            self.assertIsNone(parse_sha256sums(sums, "missing.zip"))
            self.assertEqual(verify_file_sha256(p, good), good)
            with self.assertRaises(ValueError):
                verify_file_sha256(p, "0" * 64)

    def test_safe_extract_zip_rejects_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            good_zip = root / "good.zip"
            with zipfile.ZipFile(good_zip, "w") as zf:
                zf.writestr("CamUP/CamUP.exe", b"exe")
            out_dir = root / "out"
            safe_extract_zip(good_zip, out_dir)
            self.assertTrue((out_dir / "CamUP" / "CamUP.exe").is_file())

            bad_zip = root / "bad.zip"
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("../evil.txt", b"boom")
            with self.assertRaises(ValueError):
                safe_extract_zip(bad_zip, root / "out2")

    def test_updater_scripts(self) -> None:
        win_script = build_windows_updater_script(1234, Path(r"C:\tmp\extracted\CamUP"), Path(r"C:\Apps\CamUP"))
        self.assertIn("if ($_.Name.ToLowerInvariant() -eq 'data')", win_script)
        self.assertIn("CamUP.exe", win_script)
        self.assertIn("Start-Process", win_script)

        mac_script = build_macos_updater_script(5678, Path("/tmp/CamUP-v0.5.0-macos-x86_64.dmg"), Path("/Applications/CamUP.app"))
        self.assertNotIn("\r", mac_script)
        self.assertIn("hdiutil attach", mac_script)
        self.assertIn("ditto", mac_script)
        self.assertIn("xattr -cr", mac_script)
        self.assertIn("open -a", mac_script)
        self.assertIn("sed -n '1p'", mac_script)
        self.assertNotIn("| head", mac_script)

    def test_build_ssl_context_loads_ca_certs(self) -> None:
        import certifi

        expected_ca = certifi.where()
        with patch(
            "backend.updater.ssl.create_default_context",
            wraps=ssl.create_default_context,
        ) as mock_ctx:
            ctx = _build_ssl_context()
            mock_ctx.assert_called_once_with(cafile=expected_ca)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertGreater(ctx.cert_store_stats().get("x509_ca", 0), 0)

        captured: dict[str, object] = {}

        class _DummyOpener:
            def open(self, req, timeout=20.0):
                captured["url"] = req.full_url
                captured["timeout"] = timeout
                return _FakeHttpResponse(b"{}", url=req.full_url)

        def fake_build_opener(*handlers):
            captured["handlers"] = handlers
            return _DummyOpener()

        with patch("backend.updater.urllib.request.build_opener", side_effect=fake_build_opener):
            with _open_validated_url(
                "https://api.github.com/repos/eugmars825/CamUP/releases/latest",
                {},
                timeout=5.0,
            ) as resp:
                self.assertEqual(resp.read(), b"{}")

        handlers = captured["handlers"]
        https_handlers = [h for h in handlers if isinstance(h, urllib.request.HTTPSHandler)]
        redirect_handlers = [h for h in handlers if isinstance(h, _ValidatingRedirectHandler)]
        self.assertEqual(len(https_handlers), 1)
        self.assertEqual(len(redirect_handlers), 1)
        self.assertIsNotNone(https_handlers[0]._context)
        self.assertEqual(https_handlers[0]._context.verify_mode, ssl.CERT_REQUIRED)

    def test_update_api_routes_and_verified_download(self) -> None:
        payload_bytes = b"synthetic-camup-v0.5.0-payload"
        payload_sha = hashlib.sha256(payload_bytes).hexdigest()
        win_asset_name = "CamUP-v0.5.0-windows-x64.zip"
        win_url = f"https://github.com/eugmars825/CamUP/releases/download/v0.5.0/{win_asset_name}"
        sum_url = "https://github.com/eugmars825/CamUP/releases/download/v0.5.0/SHA256SUMS-windows-x64.txt"
        mac_asset_name = "CamUP-v0.5.0-macos-arm64.dmg"
        mac_url = f"https://github.com/eugmars825/CamUP/releases/download/v0.5.0/{mac_asset_name}"
        mac_sum_url = "https://github.com/eugmars825/CamUP/releases/download/v0.5.0/SHA256SUMS-macos-arm64.txt"
        mac_x64_name = "CamUP-v0.5.0-macos-x86_64.dmg"
        mac_x64_url = f"https://github.com/eugmars825/CamUP/releases/download/v0.5.0/{mac_x64_name}"
        mac_x64_sum_url = "https://github.com/eugmars825/CamUP/releases/download/v0.5.0/SHA256SUMS-macos-x86_64.txt"

        release_json = {
            "tag_name": "v0.5.0",
            "html_url": "https://github.com/eugmars825/CamUP/releases/tag/v0.5.0",
            "body": "Major universal camera release.",
            "published_at": "2026-12-31T12:00:00Z",
            "assets": [
                {"name": win_asset_name, "size": len(payload_bytes), "browser_download_url": win_url},
                {"name": "SHA256SUMS-windows-x64.txt", "size": 96, "browser_download_url": sum_url},
                {"name": mac_asset_name, "size": len(payload_bytes), "browser_download_url": mac_url},
                {"name": "SHA256SUMS-macos-arm64.txt", "size": 96, "browser_download_url": mac_sum_url},
                {"name": mac_x64_name, "size": len(payload_bytes), "browser_download_url": mac_x64_url},
                {"name": "SHA256SUMS-macos-x86_64.txt", "size": 96, "browser_download_url": mac_x64_sum_url},
            ],
        }
        sums_bytes = (
            f"{payload_sha}  {win_asset_name}\n"
            f"{payload_sha}  {mac_asset_name}\n"
            f"{payload_sha}  {mac_x64_name}\n"
        ).encode("utf-8")

        def fake_open(url: str, headers: dict[str, str], timeout: float = 20.0):
            if url.endswith("/releases/latest"):
                return _FakeHttpResponse(json.dumps(release_json).encode("utf-8"), url=url)
            if "SHA256SUMS" in url:
                return _FakeHttpResponse(sums_bytes, url=url)
            return _FakeHttpResponse(payload_bytes, url=url)

        with tempfile.TemporaryDirectory() as tmp:
            env_patch = {
                "CAMUP_DATA_DIR": str(Path(tmp) / "data"),
                "CAMUP_DISABLE_USB_WATCHER": "1",
                "CAMUP_DISABLE_UPDATE_CHECK": "1",
            }
            with patch.dict(os.environ, env_patch, clear=False), patch(
                "backend.updater._open_validated_url", side_effect=fake_open
            ), patch("backend.updater.sys.platform", "win32"):
                app = create_app()
                with TestClient(app) as client:
                    st0 = client.get("/api/updates/status")
                    self.assertEqual(st0.status_code, 200)
                    self.assertEqual(st0.json()["status"], "idle")

                    chk = client.post("/api/updates/check")
                    self.assertEqual(chk.status_code, 200)
                    body = chk.json()
                    self.assertTrue(body["update_available"])
                    self.assertEqual(body["latest_version"], "0.5.0")
                    self.assertEqual(body["status"], "available")

                    # Simulate active transfer -> install blocked with HTTP 409
                    with patch.object(app.state.ctx.engine, "active_job_count", return_value=1):
                        conflict = client.post("/api/updates/install", json={"install": True})
                        self.assertEqual(conflict.status_code, 409)

                    # Download-only completes and verifies SHA-256
                    dl = client.post("/api/updates/install", json={"install": False})
                    self.assertEqual(dl.status_code, 200)
                    deadline = time.monotonic() + 5.0
                    final = dl.json()
                    while time.monotonic() < deadline:
                        final = client.get("/api/updates/status").json()
                        if final["status"] in {"downloaded", "error"}:
                            break
                        time.sleep(0.05)
                    self.assertEqual(final["status"], "downloaded", final)
                    self.assertTrue(final["sha256_verified"])
                    self.assertTrue(Path(final["downloaded_path"]).is_file())


if __name__ == "__main__":
    unittest.main()
