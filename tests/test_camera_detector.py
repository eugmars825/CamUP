"""Unit tests for camera fingerprinting, date parsing, hashing, and folder organization."""

from __future__ import annotations

import struct
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from backend.camera_detector import (
    MP4_EPOCH_OFFSET,
    build_remote_subpath,
    compute_fast_hash,
    detect_camera_type,
    extract_capture_date,
    has_camera_media_root,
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

    def test_gopro_detection_and_chapter_grouping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gp = root / "DCIM" / "100GOPRO"
            gp.mkdir(parents=True)
            (gp / "GX010123.MP4").write_bytes(b"chap1")
            (gp / "GX020123.MP4").write_bytes(b"chap2")
            (gp / "GL010123.LRV").write_bytes(b"proxy")
            (gp / "GX010123.THM").write_bytes(b"thumb")

            res = scan_camera_source(root, volume_label="NO_NAME", include_proxies=True, include_telemetry_raw=True)
            self.assertEqual(res.camera_type, "GoPro")
            self.assertEqual(res.total_files, 4)
            self.assertEqual(res.proxy_count, 1)
            self.assertEqual(res.paired_groups, 1)

    def test_sony_m4root_multi_root_without_dcim(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clip_dir = root / "PRIVATE" / "M4ROOT" / "CLIP"
            sub_dir = root / "PRIVATE" / "M4ROOT" / "SUB"
            clip_dir.mkdir(parents=True)
            sub_dir.mkdir(parents=True)
            (clip_dir / "C0001.MP4").write_bytes(b"master")
            (clip_dir / "C0001M01.XML").write_bytes(b"<NonRealTimeMeta/>")
            (sub_dir / "C0001S03.MP4").write_bytes(b"proxy")

            self.assertTrue(has_camera_media_root(root))
            res = scan_camera_source(root, volume_label="UNTITLED", include_proxies=True, include_telemetry_raw=True)
            self.assertTrue(res.has_dcim)
            self.assertEqual(res.camera_type, "Sony")
            self.assertEqual(res.total_files, 3)
            self.assertEqual(res.proxy_count, 1)
            self.assertEqual(res.paired_groups, 1)

            no_proxy = scan_camera_source(root, include_proxies=False, include_telemetry_raw=True)
            self.assertEqual(no_proxy.total_files, 2)
            self.assertEqual(no_proxy.proxy_count, 0)

            no_sidecar = scan_camera_source(root, include_proxies=True, include_telemetry_raw=False)
            self.assertEqual(no_sidecar.total_files, 2)
            self.assertNotIn("C0001M01.XML", [f.file_name for f in no_sidecar.files])

    def test_dji_family_split_and_dji_audio_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root_pocket = Path(tmp) / "pocket"
            (root_pocket / "DCIM" / "DJI_001").mkdir(parents=True)
            (root_pocket / "DCIM" / "DJI_001" / "DJI_20261221102000_0001_D.MP4").write_bytes(b"v")
            self.assertEqual(scan_camera_source(root_pocket, volume_label="OSMO_POCKET_3").camera_type, "DJI_Pocket")

            root_drone = Path(tmp) / "drone"
            (root_drone / "DCIM" / "DJI_001").mkdir(parents=True)
            (root_drone / "DCIM" / "DJI_001" / "DJI_20261221102000_0001_D.MP4").write_bytes(b"v")
            self.assertEqual(scan_camera_source(root_drone, volume_label="MAVIC_3_PRO").camera_type, "DJI_Drone")

            root_mic = Path(tmp) / "mic"
            mic_dir = root_mic / "DJI_Audio_001"
            mic_dir.mkdir(parents=True)
            (mic_dir / "REC001.WAV").write_bytes(b"wav")
            res_mic = scan_camera_source(root_mic, volume_label="NO_NAME")
            self.assertTrue(res_mic.has_dcim)
            self.assertEqual(res_mic.camera_type, "DJI_Mic")
            self.assertEqual(res_mic.total_files, 1)

    def test_mirrorless_raw_brand_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cases = [
                ("canon", "100CANON", "IMG_0001.CR3", "Canon"),
                ("nikon", "100NCZ_8", "DSC_0001.NEF", "Nikon"),
                ("fuji", "100_FUJI", "DSCF0001.RAF", "Fujifilm"),
                ("pana", "100_PANA", "P1000001.RW2", "Panasonic"),
                ("om", "100OLYMP", "P1010001.ORF", "OM_System"),
            ]
            for folder, sub, fname, expected in cases:
                card = base / folder
                d = card / "DCIM" / sub
                d.mkdir(parents=True)
                (d / fname).write_bytes(b"raw")
                self.assertEqual(scan_camera_source(card).camera_type, expected)

    def test_exif_and_mp4_mvhd_capture_date_extraction(self) -> None:
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            jpg = root / "IMG_1234.JPG"
            img = Image.new("RGB", (8, 8), (10, 20, 30))
            exif = img.getexif()
            exif[36867] = "2026:07:14 15:22:10"
            exif[306] = "2026:07:14 15:22:10"
            img.save(jpg, format="JPEG", exif=exif.tobytes())
            self.assertEqual(extract_capture_date(jpg.name, jpg), "2026-07-14")

            target_ts = int(datetime(2026, 8, 19, 12, 0, 0, tzinfo=timezone.utc).timestamp()) + MP4_EPOCH_OFFSET
            ftyp = struct.pack(">I4s4sI", 16, b"ftyp", b"isom", 0)

            mvhd_v0_body = struct.pack(">IIII", 0, target_ts, target_ts, 1000) + b"\x00" * 8
            mvhd_v0 = struct.pack(">I4s", 8 + len(mvhd_v0_body), b"mvhd") + mvhd_v0_body
            moov_v0 = struct.pack(">I4s", 8 + len(mvhd_v0), b"moov") + mvhd_v0
            mp4_v0 = root / "GX010123.MP4"
            mp4_v0.write_bytes(ftyp + moov_v0)
            self.assertEqual(extract_capture_date(mp4_v0.name, mp4_v0), "2026-08-19")

            mvhd_v1_body = struct.pack(">IQQI", 0x01000000, target_ts, target_ts, 1000) + b"\x00" * 8
            mvhd_v1 = struct.pack(">I4s", 8 + len(mvhd_v1_body), b"mvhd") + mvhd_v1_body
            moov_v1 = struct.pack(">I4s", 8 + len(mvhd_v1), b"moov") + mvhd_v1
            mp4_v1 = root / "C0042.MP4"
            mp4_v1.write_bytes(ftyp + moov_v1)
            self.assertEqual(extract_capture_date(mp4_v1.name, mp4_v1), "2026-08-19")


if __name__ == "__main__":
    unittest.main()
