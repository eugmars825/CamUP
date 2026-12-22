"""Unit tests for camera fingerprinting, date parsing, hashing, and folder organization."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from backend.camera_detector import (
    build_remote_subpath,
    compute_fast_hash,
    detect_camera_type,
    extract_capture_date,
    scan_camera_source,
)


class CameraDetectorTests(unittest.TestCase):
    def test_insta360_detection_and_pairing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cam_dir = root / "DCIM" / "Camera01"
            cam_dir.mkdir(parents=True)
            (cam_dir / "VID_20261221_101500_00_001.insv").write_bytes(b"front" * 100)
            (cam_dir / "VID_20261221_101500_10_001.insv").write_bytes(b"rear" * 100)
            (cam_dir / "LRV_20261221_101500_01_001.lrv").write_bytes(b"proxy" * 20)
            (cam_dir / "IMG_20261221_110000_00_002.insp").write_bytes(b"pano" * 40)

            res = scan_camera_source(root, volume_label="NO_NAME", include_proxies=True)
            self.assertEqual(res.camera_type, "Insta360")
            self.assertEqual(res.total_files, 4)
            self.assertEqual(res.proxy_count, 1)
            self.assertEqual(res.paired_groups, 3)

            no_proxy = scan_camera_source(root, include_proxies=False)
            self.assertEqual(no_proxy.total_files, 3)
            self.assertEqual(no_proxy.proxy_count, 0)

    def test_dji_action_detection_and_sidecars(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dji_dir = root / "DCIM" / "DJI_001"
            dji_dir.mkdir(parents=True)
            (dji_dir / "DJI_20261221102000_0001_D.MP4").write_bytes(b"mp4" * 200)
            (dji_dir / "DJI_20261221102000_0001_D.LRF").write_bytes(b"lrf" * 50)
            (dji_dir / "DJI_20261221102000_0001_D.SRT").write_bytes(b"telemetry")
            (dji_dir / "DJI_20261221102100_0002_D.DNG").write_bytes(b"raw")

            res = scan_camera_source(root, include_proxies=True, include_telemetry_raw=True)
            self.assertEqual(res.camera_type, "DJI_Action")
            self.assertEqual(res.total_files, 4)
            self.assertEqual(res.proxy_count, 1)

            masters_only = scan_camera_source(root, include_proxies=False, include_telemetry_raw=False)
            self.assertEqual(masters_only.total_files, 1)
            self.assertEqual(masters_only.files[0].file_name, "DJI_20261221102000_0001_D.MP4")

    def test_generic_dcim_and_custom_rule(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            media_dir = root / "DCIM" / "100MEDIA"
            media_dir.mkdir(parents=True)
            (media_dir / "CLIP_001.MP4").write_bytes(b"video")

            self.assertEqual(detect_camera_type(root, volume_label="CARD", sample_rel_paths=["DCIM/100MEDIA/CLIP_001.MP4"]), "USB_Camera")
            custom = [{"volume_label_contains": "CARD", "camera_type": "Sony_Alpha"}]
            self.assertEqual(detect_camera_type(root, volume_label="CARD_01", sample_rel_paths=[], custom_rules=custom), "Sony_Alpha")

    def test_capture_date_and_remote_subpath_preservation(self) -> None:
        dummy = Path("nonexistent.mp4")
        self.assertEqual(extract_capture_date("VID_20261221_101500_00_001.insv", dummy), "2026-12-21")
        self.assertEqual(extract_capture_date("DJI_20261105143022_0004_D.MP4", dummy), "2026-11-05")
        self.assertEqual(
            build_remote_subpath("{camera}/{date}", "Insta360", "2026-12-21", "VID_20261221_101500_10_001.insv"),
            "Insta360/2026-12-21/VID_20261221_101500_10_001.insv",
        )
        self.assertEqual(
            build_remote_subpath("{date}/{camera}", "DJI_Action", "2026-11-05", "DJI_20261105143022_0004_D.MP4"),
            "2026-11-05/DJI_Action/DJI_20261105143022_0004_D.MP4",
        )

    def test_fast_hash_is_deterministic_and_size_sensitive(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "a.bin"
            b = Path(tmp) / "b.bin"
            a.write_bytes(b"X" * 2048)
            b.write_bytes(b"X" * 2048)
            self.assertEqual(compute_fast_hash(a), compute_fast_hash(b))
            b.write_bytes(b"X" * 2049)
            self.assertNotEqual(compute_fast_hash(a), compute_fast_hash(b))


if __name__ == "__main__":
    unittest.main()
