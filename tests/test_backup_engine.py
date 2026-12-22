"""End-to-end tests for multi-destination backups, deduplication, and original preservation."""

from __future__ import annotations

import hashlib
import tempfile
import time
import unittest
from pathlib import Path

from backend.backup_engine import BackupEngine, EventBroker, MetricsStore
from backend.database import Database
from backend.rclone_service import RcloneService


class BackupEngineTests(unittest.TestCase):
    def _wait_job(self, db: Database, job_id: str, timeout: float = 10.0) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            job = db.get_job(job_id)
            if job and job["status"] != "running":
                return job
            time.sleep(0.05)
        raise TimeoutError(f"Job {job_id} did not finish within {timeout}s")

    def test_fanout_copy_verify_and_deduplication(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Database(root / "camup.db")
            rclone = RcloneService()
            broker = EventBroker()
            metrics = MetricsStore()
            engine = BackupEngine(db, rclone, broker, metrics)

            dst1 = root / "dest_one"
            dst2 = root / "dest_two"
            db.create_destination("Drive A", "local", None, str(dst1), True, "dst_a")
            db.create_destination("Drive B", "local", None, str(dst2), True, "dst_b")

            src = root / "camera_card"
            insta_dir = src / "DCIM" / "Camera01"
            insta_dir.mkdir(parents=True)
            f1 = insta_dir / "VID_20261221_101500_00_001.insv"
            f2 = insta_dir / "VID_20261221_101500_10_001.insv"
            payload1 = b"front-lens-video" * 128
            payload2 = b"rear-lens-video" * 128
            f1.write_bytes(payload1)
            f2.write_bytes(payload2)

            job1 = engine.start_usb_backup(src, "INSTA360_SD", "AABBCCDD", source_type="usb")
            done1 = self._wait_job(db, job1["id"])
            self.assertEqual(done1["status"], "completed")
            self.assertEqual(done1["completed_files"], 4)
            self.assertEqual(done1["skipped_files"], 0)
            self.assertEqual(done1["failed_files"], 0)

            expected1 = dst1 / "Insta360" / "2026-12-21" / f1.name
            expected2 = dst2 / "Insta360" / "2026-12-21" / f2.name
            self.assertTrue(expected1.is_file())
            self.assertTrue(expected2.is_file())
            self.assertEqual(
                hashlib.sha256(expected1.read_bytes()).hexdigest(),
                hashlib.sha256(payload1).hexdigest(),
            )
            # Originals on camera SD card must remain untouched.
            self.assertTrue(f1.is_file())
            self.assertTrue(f2.is_file())

            # Re-running the same source skips every file via SQLite ledger.
            job2 = engine.start_usb_backup(src, "INSTA360_SD", "AABBCCDD", source_type="usb")
            done2 = self._wait_job(db, job2["id"])
            self.assertEqual(done2["status"], "completed")
            self.assertEqual(done2["completed_files"], 0)
            self.assertEqual(done2["skipped_files"], 4)

    def test_dji_action_backup_organization(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Database(root / "camup.db")
            engine = BackupEngine(db, RcloneService(), EventBroker(), MetricsStore())
            dst = root / "archive"
            db.create_destination("Archive", "local", None, str(dst), True, "dst_arch")

            src = root / "dji_card"
            dji_dir = src / "DCIM" / "DJI_001"
            dji_dir.mkdir(parents=True)
            mp4 = dji_dir / "DJI_20261221102000_0001_D.MP4"
            lrf = dji_dir / "DJI_20261221102000_0001_D.LRF"
            srt = dji_dir / "DJI_20261221102000_0001_D.SRT"
            mp4.write_bytes(b"dji-mp4-data")
            lrf.write_bytes(b"dji-lrf-data")
            srt.write_bytes(b"1\n00:00:00,000 --> 00:00:01,000\nGPS\n")

            job = engine.start_usb_backup(src, "OSMO_ACTION", "11223344", source_type="usb")
            done = self._wait_job(db, job["id"])
            self.assertEqual(done["status"], "completed")
            self.assertTrue((dst / "DJI_Action" / "2026-12-21" / mp4.name).is_file())
            self.assertTrue((dst / "DJI_Action" / "2026-12-21" / lrf.name).is_file())
            self.assertTrue((dst / "DJI_Action" / "2026-12-21" / srt.name).is_file())

    def test_duplicate_concurrent_usb_backup_rejected(self) -> None:
        import threading

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Database(root / "camup.db")
            engine = BackupEngine(db, RcloneService(), EventBroker(), MetricsStore())
            dst = root / "archive"
            db.create_destination("Archive", "local", None, str(dst), True, "dst_arch")

            src = root / "card"
            cam_dir = src / "DCIM" / "Camera01"
            cam_dir.mkdir(parents=True)
            (cam_dir / "VID_20261221_101500_00_001.insv").write_bytes(b"data")

            with engine._lock:
                engine._active_volume_jobs["E"] = "job_existing"
            with self.assertRaises(ValueError):
                engine.start_usb_backup(src, "CARD", "SERIAL1", source_type="usb", drive_id="E")

            with engine._lock:
                engine._active_volume_jobs.clear()
                engine._active_source_paths[str(src.resolve()).lower()] = "job_existing"
            with self.assertRaises(ValueError):
                engine.start_usb_backup(src, "CARD", "SERIAL1", source_type="folder")

    def test_reconcile_interrupted_jobs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "camup.db")
            job = db.create_job("usb", "Insta360", "Card E", "E:\\", "SER1", 5, 1000)
            self.assertEqual(job["status"], "running")
            updated_count = db.reconcile_interrupted_jobs()
            self.assertEqual(updated_count, 1)
            reconciled = db.get_job(job["id"])
            assert reconciled is not None
            self.assertEqual(reconciled["status"], "failed")
            self.assertIsNotNone(reconciled["finished_at"])
            self.assertIn("Interrupted", reconciled["error_message"] or "")


if __name__ == "__main__":
    unittest.main()
