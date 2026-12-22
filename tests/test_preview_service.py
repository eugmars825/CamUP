"""Unit tests for media classification, thumbnail/preview generation, and USB path safety."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from backend.api import create_app
from backend.backup_engine import EventBroker
from backend.database import Database
from backend.insta360_cloud import Insta360CloudService
from backend.preview_service import (
    classify_media_type,
    find_ffmpeg_executable,
    generate_image_preview,
    generate_image_thumbnail,
    generate_video_thumbnail,
    prepare_playable_video,
)
from backend.rclone_service import RcloneService
from backend.usb_watcher import ConnectedDevice


class PreviewServiceTests(unittest.TestCase):
    def test_classify_media_type(self) -> None:
        self.assertEqual(classify_media_type("VID_20261220_190039_00_113.mp4"), "video")
        self.assertEqual(classify_media_type("VID_20261220_190039_00_113.insv"), "video")
        self.assertEqual(classify_media_type("LRV_20261220_190039_01_113.lrv"), "video")
        self.assertEqual(classify_media_type("DJI_20261221102000_0001_D.MP4"), "video")
        self.assertEqual(classify_media_type("IMG_20261220_184146_00_109.jpg"), "image")
        self.assertEqual(classify_media_type("IMG_20261220_184146_00_109.insp"), "image")
        self.assertEqual(classify_media_type("PHOTO_001.DNG"), "image")

    def test_image_thumbnail_and_insp_preview(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_jpg = root / "IMG_20261220_001.jpg"
            src_insp = root / "IMG_20261220_002.insp"
            Image.new("RGB", (1200, 600), (224, 122, 46)).save(src_jpg, format="JPEG")
            Image.new("RGB", (1200, 600), (40, 80, 140)).save(src_insp, format="JPEG")

            thumb = root / "thumb.jpg"
            preview = root / "preview.jpg"
            self.assertTrue(generate_image_thumbnail(src_jpg, thumb))
            self.assertTrue(thumb.is_file())
            with Image.open(thumb) as im:
                self.assertLessEqual(im.width, 480)

            self.assertTrue(generate_image_preview(src_insp, preview))
            self.assertTrue(preview.is_file())

    def test_video_thumbnail_and_faststart_preview(self) -> None:
        ffmpeg = find_ffmpeg_executable()
        if not ffmpeg:
            self.skipTest("ffmpeg not installed")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mp4 = root / "sample.mp4"
            subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=orange:s=320x180:d=1",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    str(mp4),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
            )
            thumb = root / "video_thumb.jpg"
            out_mp4 = root / "video_preview.mp4"
            self.assertTrue(generate_video_thumbnail(mp4, thumb))
            self.assertTrue(thumb.is_file())
            self.assertGreater(thumb.stat().st_size, 0)
            self.assertTrue(prepare_playable_video(mp4, out_mp4))
            self.assertTrue(out_mp4.is_file())
            self.assertGreater(out_mp4.stat().st_size, 0)

    def test_cloud_generate_preview_caches_and_cleans_temp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"
            fake_bin = root / "instapi360.exe"
            fake_bin.write_bytes(b"bin")
            with patch.dict(os.environ, {"CAMUP_DATA_DIR": str(data_dir)}, clear=False):
                db = Database(data_dir / "camup.db")
                svc = Insta360CloudService(db, RcloneService(), EventBroker(), instapi_bin=fake_bin)

                parts_data = [
                    {"file_name": "IMG_20261220_184146_00_109.jpg", "safe_name": "IMG_20261220_184146_00_109.jpg", "size": 100, "md5": None},
                    {"file_name": "IMG_20261220_184146_00_109.dng", "safe_name": "IMG_20261220_184146_00_109.dng", "size": 500, "md5": None},
                ]

                def fake_dl(_region: str, media_id: str, out_dir: Path, _cancel, timeout_sec: float = 600.0):
                    clip_dir = out_dir / media_id
                    clip_dir.mkdir(parents=True, exist_ok=True)
                    Image.new("RGB", (800, 600), (190, 95, 35)).save(clip_dir / "IMG_20261220_184146_00_109.jpg", format="JPEG")
                    (clip_dir / "IMG_20261220_184146_00_109.dng").write_bytes(b"raw" * 100)
                    return True, "OK"

                with patch.object(svc, "_get_parts", return_value=parts_data), patch.object(
                    svc, "_download_clip_cancellable", side_effect=fake_dl
                ) as dl_mock:
                    res1 = svc.generate_preview("467789891971842048", region="sg")
                    self.assertFalse(res1["cached"])
                    self.assertEqual(res1["preview_kind"], "image")
                    self.assertTrue(svc.get_cached_thumbnail_path("467789891971842048").is_file())
                    # Temp preview folder including bulky .dng must be removed after caching.
                    self.assertFalse((data_dir / "staging" / "_preview_tmp" / "467789891971842048").exists())
                    self.assertEqual(dl_mock.call_count, 1)

                    res2 = svc.generate_preview("467789891971842048", region="sg")
                    self.assertTrue(res2["cached"])
                    self.assertEqual(dl_mock.call_count, 1)

    def test_usb_media_endpoint_and_path_traversal_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            card = root / "usb_card"
            cam_dir = card / "DCIM" / "Camera01"
            cam_dir.mkdir(parents=True)
            Image.new("RGB", (640, 480), (20, 120, 90)).save(cam_dir / "IMG_20261221_090000_00_001.jpg", format="JPEG")
            (root / "secret.txt").write_text("nope", encoding="utf-8")

            env = {"CAMUP_DATA_DIR": str(root / "data"), "CAMUP_DISABLE_USB_WATCHER": "1"}
            with patch.dict(os.environ, env, clear=False):
                app = create_app()
                dev = ConnectedDevice(
                    drive_id="E",
                    root_path=str(card),
                    label="INSTA360",
                    volume_serial="ABCD1234",
                    camera_type="Insta360",
                    drive_type="removable",
                    total_files=1,
                    total_bytes=100,
                    proxy_count=0,
                    paired_groups=1,
                    free_bytes=1000,
                    total_disk_bytes=2000,
                )
                with app.state.ctx.watcher._lock:
                    app.state.ctx.watcher._devices["E"] = dev

                client = TestClient(app)
                listing = client.get("/api/devices/E/media")
                self.assertEqual(listing.status_code, 200)
                body = listing.json()
                self.assertEqual(body["image_count"], 1)
                self.assertEqual(body["video_count"], 0)

                thumb = client.get(body["items"][0]["thumbnail_url"])
                self.assertEqual(thumb.status_code, 200)
                self.assertEqual(thumb.headers["content-type"], "image/jpeg")

                bad = client.get("/api/media/stream?drive_id=E&rel=../secret.txt")
                self.assertEqual(bad.status_code, 403)


if __name__ == "__main__":
    unittest.main()
