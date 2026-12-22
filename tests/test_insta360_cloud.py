"""Unit tests for CamUP Insta360+ Cloud service upgrades and portable staging config."""

from __future__ import annotations

import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import config as camup_config
from backend.backup_engine import EventBroker, MetricsStore
from backend.database import Database
from backend.insta360_cloud import (
    Insta360CloudService,
    find_chromium_executable,
    normalize_md5_hex,
)
from backend.rclone_service import RcloneService, is_upload_limit_error


class Insta360CloudTests(unittest.TestCase):
    def test_normalize_md5_hex(self) -> None:
        self.assertEqual(normalize_md5_hex("/LwBxcb94kJgevRY5sfJRg=="), "fcbc01c5c6fde242607af458e6c7c946")
        self.assertEqual(normalize_md5_hex("FCBC01C5C6FDE242607AF458E6C7C946"), "fcbc01c5c6fde242607af458e6c7c946")
        self.assertIsNone(normalize_md5_hex("-"))
        self.assertIsNone(normalize_md5_hex(""))
        self.assertIsNone(normalize_md5_hex(None))
        self.assertIsNone(normalize_md5_hex("not-a-valid-md5"))

    def test_is_upload_limit_error(self) -> None:
        self.assertTrue(is_upload_limit_error("googleapi: Error 403: User rate limit exceeded, userRateLimitExceeded"))
        self.assertTrue(is_upload_limit_error("daily upload limit reached"))
        self.assertFalse(is_upload_limit_error("temporary network timeout"))

    def test_find_chromium_discovers_playwright(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            local_app = Path(tmp) / "LocalApp"
            pw_exe = local_app / "ms-playwright" / "chromium-1255" / "chrome-win64" / "chrome.exe"
            pw_exe.parent.mkdir(parents=True)
            pw_exe.write_bytes(b"chrome")
            env = {
                "CHROME": "",
                "ProgramFiles": str(Path(tmp) / "PF"),
                "ProgramFiles(x86)": str(Path(tmp) / "PF86"),
                "LOCALAPPDATA": str(local_app),
            }
            with patch("backend.insta360_cloud.sys.platform", "win32"), patch.dict(os.environ, env, clear=False):
                self.assertEqual(find_chromium_executable(), str(pw_exe))

    def test_find_chromium_macos_discovers_playwright(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp)
            pw_exe = (
                fake_home
                / "Library"
                / "Caches"
                / "ms-playwright"
                / "chromium-1255"
                / "chrome-mac-arm64"
                / "Google Chrome for Testing.app"
                / "Contents"
                / "MacOS"
                / "Google Chrome for Testing"
            )
            pw_exe.parent.mkdir(parents=True)
            pw_exe.write_bytes(b"chrome")
            with patch("backend.insta360_cloud.sys.platform", "darwin"), patch.dict(
                os.environ, {"CHROME": ""}, clear=False
            ), patch.object(Path, "home", return_value=fake_home), patch.object(Path, "is_file", autospec=True) as mock_is_file:
                mock_is_file.side_effect = lambda p: str(p) == str(pw_exe)
                self.assertEqual(find_chromium_executable(), str(pw_exe))

    def test_list_clips_auto_prefers_sg(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_bin = root / "instapi360.exe"
            fake_bin.write_bytes(b"bin")
            db = Database(root / "camup.db")
            svc = Insta360CloudService(db, RcloneService(), EventBroker(), instapi_bin=fake_bin)
            probed: list[str] = []

            def fake_list_region(region: str):
                probed.append(region)
                if region == "sg":
                    return True, [{"media_id": "123", "size_text": "0 B", "approx_bytes": 0, "part_count": 2, "name": "VID_1.mp4"}], ""
                return False, [], "forbidden"

            with patch.object(svc, "_list_region", side_effect=fake_list_region):
                res = svc.list_clips("auto")
            self.assertEqual(res["region"], "sg")
            self.assertEqual(len(res["clips"]), 1)
            self.assertEqual(probed, ["sg"])

    def test_frozen_get_data_dir_prefers_writable_app_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "CamUP"
            app_dir.mkdir()
            env = {"CAMUP_DATA_DIR": "", "LOCALAPPDATA": str(Path(tmp) / "LocalApp")}
            with patch.object(camup_config.sys, "platform", "win32"), patch.dict(
                os.environ, env, clear=False
            ), patch.object(camup_config, "IS_FROZEN", True), patch.object(
                camup_config, "APP_DIR", app_dir
            ):
                data_dir = camup_config.get_data_dir()
                self.assertEqual(data_dir, app_dir / "data")
                self.assertTrue((app_dir / "data").is_dir())

    def test_frozen_get_data_dir_macos_uses_application_support(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp)
            with patch.object(camup_config.sys, "platform", "darwin"), patch.dict(
                os.environ, {"CAMUP_DATA_DIR": ""}, clear=False
            ), patch.object(camup_config, "IS_FROZEN", True), patch.object(
                Path, "home", return_value=fake_home
            ):
                data_dir = camup_config.get_data_dir()
                expected = fake_home / "Library" / "Application Support" / "CamUP"
                self.assertEqual(data_dir, expected)
                self.assertTrue(expected.is_dir())

    def test_rolling_transfer_deletes_staging_skips_and_handles_collision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging_root = root / "staging"
            staging_root.mkdir()
            dest_root = root / "dest"
            dest_root.mkdir()
            fake_bin = root / "instapi360.exe"
            fake_bin.write_bytes(b"bin")

            db = Database(root / "camup.db")
            dest = db.create_destination("Local Archive", "local", None, str(dest_root), True, "dst_local")
            broker = EventBroker()
            metrics = MetricsStore()
            svc = Insta360CloudService(db, RcloneService(), broker, instapi_bin=fake_bin, metrics=metrics)

            clips = [
                {"media_id": "m1", "name": "VID_20261220_0001.mp4", "size_text": "0 B", "approx_bytes": 0, "part_count": 1},
                {"media_id": "m2", "name": "VID_20261220_0001.mp4", "size_text": "0 B", "approx_bytes": 0, "part_count": 1},
            ]
            payload_map = {
                "m1": b"clip-one-payload",
                "m2": b"clip-two-different-len",
            }

            def fake_parts(_region: str, media_id: str):
                data = payload_map[media_id]
                return [{"file_name": "VID_20261220_0001.mp4", "safe_name": "VID_20261220_0001.mp4", "size": len(data), "md5": None}]

            def fake_download(_region: str, media_id: str, out_dir: Path, _cancel: threading.Event):
                clip_dir = out_dir / media_id
                clip_dir.mkdir(parents=True, exist_ok=True)
                (clip_dir / "VID_20261220_0001.mp4").write_bytes(payload_map[media_id])
                return True, "OK"

            with patch.dict(os.environ, {"CAMUP_STAGING_DIR": str(staging_root)}, clear=False), patch.object(
                svc, "_get_parts", side_effect=fake_parts
            ), patch.object(svc, "_download_clip_cancellable", side_effect=fake_download):
                # First run moves m1 to flat root and m2 to m2/ subfolder due to collision.
                job1 = db.create_job("insta360_cloud", "Insta360_Cloud", "Test", "insta360+://sg", "CLOUD_SG", 2, 0)
                cancel1 = threading.Event()
                svc._transfer_lock.acquire()
                svc._run_transfer(job1["id"], "sg", clips, dest, "Flat", "Insta360", cancel1)

                done1 = db.get_job(job1["id"])
                assert done1 is not None
                self.assertEqual(done1["status"], "completed")
                self.assertEqual(done1["completed_files"], 2)
                self.assertEqual(done1["skipped_files"], 0)
                self.assertEqual(done1["failed_files"], 0)

                f1 = dest_root / "Insta360" / "VID_20261220_0001.mp4"
                f2 = dest_root / "Insta360" / "m2" / "VID_20261220_0001.mp4"
                self.assertTrue(f1.is_file())
                self.assertTrue(f2.is_file())
                self.assertEqual(f1.read_bytes(), payload_map["m1"])
                self.assertEqual(f2.read_bytes(), payload_map["m2"])
                # Staging copies must be removed automatically after each clip verifies.
                self.assertFalse((staging_root / "m1").exists())
                self.assertFalse((staging_root / "m2").exists())

                items1 = db.list_job_items(job1["id"])
                self.assertEqual(len(items1), 2)
                self.assertTrue(all(i["status"] == "verified" for i in items1))
                self.assertEqual(db.ledger_totals()["files"], 2)

                # Second run skips both clips without calling download.
                with patch.object(svc, "_download_clip_cancellable", side_effect=AssertionError("Should skip")):
                    job2 = db.create_job("insta360_cloud", "Insta360_Cloud", "Test", "insta360+://sg", "CLOUD_SG", 2, 0)
                    svc._transfer_lock.acquire()
                    svc._run_transfer(job2["id"], "sg", clips, dest, "Flat", "Insta360", threading.Event())
                    done2 = db.get_job(job2["id"])
                    assert done2 is not None
                    self.assertEqual(done2["status"], "completed")
                    self.assertEqual(done2["completed_files"], 0)
                    self.assertEqual(done2["skipped_files"], 2)

    def test_cancel_job_signals_active_event(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "camup.db")
            svc = Insta360CloudService(db, RcloneService(), EventBroker())
            ev = threading.Event()
            with svc._state_lock:
                svc._active_job_id = "job_abc"
                svc._active_cancel = ev
            self.assertEqual(svc.active_job_count(), 1)
            self.assertFalse(svc.cancel_job("other"))
            self.assertTrue(svc.cancel_job("job_abc"))
            self.assertTrue(ev.is_set())

    def test_transfer_caches_thumbnail_before_staging_move(self) -> None:
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"
            dest_root = root / "dest"
            dest_root.mkdir()
            fake_bin = root / "instapi360.exe"
            fake_bin.write_bytes(b"bin")

            with patch.dict(os.environ, {"CAMUP_DATA_DIR": str(data_dir)}, clear=False):
                db = Database(data_dir / "camup.db")
                dest = db.create_destination("Local Archive", "local", None, str(dest_root), True, "dst_local")
                svc = Insta360CloudService(db, RcloneService(), EventBroker(), instapi_bin=fake_bin)

                img_src = root / "source_photo.jpg"
                Image.new("RGB", (800, 600), (224, 122, 46)).save(img_src, format="JPEG")
                img_bytes = img_src.read_bytes()

                clips = [
                    {"media_id": "img_thumb_1", "name": "IMG_20261221_0001.jpg", "size_text": "10 KB", "approx_bytes": len(img_bytes), "part_count": 1},
                ]

                def fake_parts(_region: str, _media_id: str):
                    return [{"file_name": "IMG_20261221_0001.jpg", "safe_name": "IMG_20261221_0001.jpg", "size": len(img_bytes), "md5": None}]

                def fake_download(_region: str, media_id: str, out_dir: Path, _cancel: threading.Event):
                    clip_dir = out_dir / media_id
                    clip_dir.mkdir(parents=True, exist_ok=True)
                    (clip_dir / "IMG_20261221_0001.jpg").write_bytes(img_bytes)
                    return True, "OK"

                with patch.object(svc, "_get_parts", side_effect=fake_parts), patch.object(
                    svc, "_download_clip_cancellable", side_effect=fake_download
                ):
                    job = db.create_job("insta360_cloud", "Insta360_Cloud", "Test", "insta360+://sg", "CLOUD_SG", 1, len(img_bytes))
                    svc._transfer_lock.acquire()
                    svc._run_transfer(job["id"], "sg", clips, dest, "Flat", "Insta360", threading.Event())

                self.assertTrue(svc.get_cached_thumbnail_path("img_thumb_1").is_file())
                self.assertTrue((dest_root / "Insta360" / "IMG_20261221_0001.jpg").is_file())

    def test_cancel_preview_signals_registered_event(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "camup.db")
            svc = Insta360CloudService(db, RcloneService(), EventBroker())
            ev = threading.Event()
            with svc._preview_locks_guard:
                svc._preview_cancels["mid_123"] = ev
            self.assertFalse(svc.cancel_preview("other_mid"))
            self.assertTrue(svc.cancel_preview("mid_123"))
            self.assertTrue(ev.is_set())


if __name__ == "__main__":
    unittest.main()
