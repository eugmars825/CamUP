"""SQLite persistence layer for CamUP settings, destinations, jobs, and ledger."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

DEFAULT_SETTINGS: dict[str, Any] = {
    "auto_backup_enabled": True,
    "folder_template": "{camera}/{date}",
    "include_proxies": True,
    "include_telemetry_raw": True,
    "rclone_transfers": 4,
    "bandwidth_limit_mbps": 0,
    "ignored_volumes": [],
    "custom_camera_rules": [],
    "auto_check_updates": True,
    "last_update_check_at": None,
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    """Thread-safe SQLite wrapper using WAL mode for concurrent reads during transfers."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        # sqlite3's built-in context manager commits without closing the Windows file handle.
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS settings (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS destinations (
                        id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        provider TEXT NOT NULL,
                        remote_name TEXT,
                        target_path TEXT NOT NULL,
                        enabled INTEGER NOT NULL DEFAULT 1,
                        deleted INTEGER NOT NULL DEFAULT 0,
                        last_status TEXT,
                        last_checked_at TEXT,
                        free_bytes INTEGER,
                        total_bytes INTEGER,
                        created_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS backup_jobs (
                        id TEXT PRIMARY KEY,
                        source_type TEXT NOT NULL,
                        camera_type TEXT NOT NULL,
                        device_label TEXT NOT NULL,
                        source_path TEXT NOT NULL,
                        volume_serial TEXT,
                        status TEXT NOT NULL,
                        total_files INTEGER NOT NULL DEFAULT 0,
                        completed_files INTEGER NOT NULL DEFAULT 0,
                        skipped_files INTEGER NOT NULL DEFAULT 0,
                        failed_files INTEGER NOT NULL DEFAULT 0,
                        total_bytes INTEGER NOT NULL DEFAULT 0,
                        transferred_bytes INTEGER NOT NULL DEFAULT 0,
                        speed_bps REAL NOT NULL DEFAULT 0,
                        started_at TEXT NOT NULL,
                        finished_at TEXT,
                        error_message TEXT
                    );

                    CREATE TABLE IF NOT EXISTS backup_items (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        job_id TEXT NOT NULL,
                        destination_id TEXT NOT NULL,
                        destination_name TEXT NOT NULL,
                        camera_type TEXT NOT NULL,
                        source_path TEXT NOT NULL,
                        relative_path TEXT NOT NULL,
                        file_name TEXT NOT NULL,
                        capture_date TEXT NOT NULL,
                        file_size INTEGER NOT NULL,
                        mtime_ns INTEGER NOT NULL,
                        fast_hash TEXT NOT NULL,
                        remote_path TEXT NOT NULL,
                        status TEXT NOT NULL,
                        bytes_transferred INTEGER NOT NULL DEFAULT 0,
                        error_message TEXT,
                        updated_at TEXT NOT NULL,
                        FOREIGN KEY (job_id) REFERENCES backup_jobs (id) ON DELETE CASCADE
                    );

                    CREATE TABLE IF NOT EXISTS verified_ledger (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        volume_serial TEXT NOT NULL,
                        relative_path TEXT NOT NULL,
                        file_size INTEGER NOT NULL,
                        mtime_ns INTEGER NOT NULL,
                        fast_hash TEXT NOT NULL,
                        destination_id TEXT NOT NULL,
                        remote_path TEXT NOT NULL,
                        camera_type TEXT NOT NULL,
                        file_name TEXT NOT NULL,
                        capture_date TEXT NOT NULL,
                        verified_at TEXT NOT NULL,
                        UNIQUE(fast_hash, file_size, destination_id)
                    );

                    CREATE INDEX IF NOT EXISTS idx_ledger_vol_rel
                        ON verified_ledger (volume_serial, relative_path, file_size, mtime_ns, destination_id);
                    CREATE INDEX IF NOT EXISTS idx_items_job
                        ON backup_items (job_id);
                    CREATE INDEX IF NOT EXISTS idx_items_status
                        ON backup_items (status);
                    """
                )
                for key, value in DEFAULT_SETTINGS.items():
                    conn.execute(
                        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                        (key, json.dumps(value)),
                    )

    def ping(self) -> bool:
        with self._lock:
            with self._connect() as conn:
                conn.execute("SELECT 1").fetchone()
                return True

    def reconcile_interrupted_jobs(self) -> int:
        now = utc_now_iso()
        with self._lock:
            with self._connect() as conn:
                cur = conn.execute(
                    """
                    UPDATE backup_jobs
                    SET status = 'failed',
                        speed_bps = 0.0,
                        finished_at = ?,
                        error_message = 'Interrupted before completion (app exited or restarted). Click Retry to resume.'
                    WHERE status = 'running'
                    """,
                    (now,),
                )
                return int(cur.rowcount)

    def get_settings(self) -> dict[str, Any]:
        with self._lock:
            with self._connect() as conn:
                rows = conn.execute("SELECT key, value FROM settings").fetchall()
        data = dict(DEFAULT_SETTINGS)
        for row in rows:
            try:
                data[row["key"]] = json.loads(row["value"])
            except json.JSONDecodeError:
                data[row["key"]] = row["value"]
        return data

    def update_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            with self._connect() as conn:
                for key, value in updates.items():
                    if key in DEFAULT_SETTINGS and value is not None:
                        conn.execute(
                            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                            (key, json.dumps(value)),
                        )
        return self.get_settings()

    def list_destinations(self, include_deleted: bool = False) -> list[dict[str, Any]]:
        query = "SELECT * FROM destinations"
        if not include_deleted:
            query += " WHERE deleted = 0"
        query += " ORDER BY created_at ASC"
        with self._lock:
            with self._connect() as conn:
                rows = conn.execute(query).fetchall()
        return [self._row_to_dest(row) for row in rows]

    def get_destination(self, dest_id: str, include_deleted: bool = False) -> dict[str, Any] | None:
        query = "SELECT * FROM destinations WHERE id = ?"
        if not include_deleted:
            query += " AND deleted = 0"
        with self._lock:
            with self._connect() as conn:
                row = conn.execute(query, (dest_id,)).fetchone()
        return self._row_to_dest(row) if row else None

    def create_destination(
        self,
        name: str,
        provider: str,
        remote_name: str | None,
        target_path: str,
        enabled: bool = True,
        dest_id: str | None = None,
    ) -> dict[str, Any]:
        new_id = dest_id or f"dst_{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO destinations (
                        id, name, provider, remote_name, target_path,
                        enabled, deleted, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 0, ?)
                    """,
                    (new_id, name, provider, remote_name, target_path, int(enabled), now),
                )
        created = self.get_destination(new_id)
        assert created is not None
        return created

    def update_destination(self, dest_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {"name", "target_path", "enabled", "deleted", "last_status", "last_checked_at", "free_bytes", "total_bytes"}
        fields = {k: v for k, v in updates.items() if k in allowed}
        if not fields:
            return self.get_destination(dest_id, include_deleted=True)
        if "enabled" in fields and fields["enabled"] is not None:
            fields["enabled"] = int(bool(fields["enabled"]))
        if "deleted" in fields and fields["deleted"] is not None:
            fields["deleted"] = int(bool(fields["deleted"]))
        assignments = ", ".join(f"{k} = ?" for k in fields.keys())
        values = list(fields.values()) + [dest_id]
        with self._lock:
            with self._connect() as conn:
                cur = conn.execute(f"UPDATE destinations SET {assignments} WHERE id = ?", values)
                if cur.rowcount == 0:
                    return None
        return self.get_destination(dest_id, include_deleted=True)

    def soft_delete_destination(self, dest_id: str) -> dict[str, Any] | None:
        return self.update_destination(dest_id, {"deleted": 1})

    def restore_destination(self, dest_id: str) -> dict[str, Any] | None:
        return self.update_destination(dest_id, {"deleted": 0})

    def bootstrap_rclone_gdrive(self, remote_names: list[str]) -> bool:
        """Register existing gdrive remote automatically only when no destinations exist yet."""
        if self.list_destinations(include_deleted=True):
            return False
        if "gdrive" in remote_names:
            self.create_destination(
                name="Google Drive (gdrive)",
                provider="drive",
                remote_name="gdrive",
                target_path="CamUP",
                enabled=True,
                dest_id="dst_gdrive_default",
            )
            return True
        return False

    def create_job(
        self,
        source_type: str,
        camera_type: str,
        device_label: str,
        source_path: str,
        volume_serial: str | None,
        total_files: int,
        total_bytes: int,
        job_id: str | None = None,
    ) -> dict[str, Any]:
        jid = job_id or f"job_{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO backup_jobs (
                        id, source_type, camera_type, device_label, source_path,
                        volume_serial, status, total_files, total_bytes, started_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'running', ?, ?, ?)
                    """,
                    (jid, source_type, camera_type, device_label, source_path, volume_serial, total_files, total_bytes, now),
                )
        job = self.get_job(jid)
        assert job is not None
        return job

    def update_job(self, job_id: str, **fields: Any) -> dict[str, Any] | None:
        if not fields:
            return self.get_job(job_id)
        allowed = {
            "status",
            "total_files",
            "completed_files",
            "skipped_files",
            "failed_files",
            "total_bytes",
            "transferred_bytes",
            "speed_bps",
            "finished_at",
            "error_message",
        }
        clean = {k: v for k, v in fields.items() if k in allowed}
        if not clean:
            return self.get_job(job_id)
        assignments = ", ".join(f"{k} = ?" for k in clean.keys())
        values = list(clean.values()) + [job_id]
        with self._lock:
            with self._connect() as conn:
                conn.execute(f"UPDATE backup_jobs SET {assignments} WHERE id = ?", values)
        return self.get_job(job_id)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            with self._connect() as conn:
                row = conn.execute("SELECT * FROM backup_jobs WHERE id = ?", (job_id,)).fetchone()
        return dict(row) if row else None

    def list_jobs(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT * FROM backup_jobs ORDER BY started_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(row) for row in rows]

    def create_backup_item(
        self,
        job_id: str,
        destination_id: str,
        destination_name: str,
        camera_type: str,
        source_path: str,
        relative_path: str,
        file_name: str,
        capture_date: str,
        file_size: int,
        mtime_ns: int,
        fast_hash: str,
        remote_path: str,
        status: str,
        bytes_transferred: int = 0,
        error_message: str | None = None,
    ) -> int:
        now = utc_now_iso()
        with self._lock:
            with self._connect() as conn:
                cur = conn.execute(
                    """
                    INSERT INTO backup_items (
                        job_id, destination_id, destination_name, camera_type,
                        source_path, relative_path, file_name, capture_date,
                        file_size, mtime_ns, fast_hash, remote_path, status,
                        bytes_transferred, error_message, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        job_id,
                        destination_id,
                        destination_name,
                        camera_type,
                        source_path,
                        relative_path,
                        file_name,
                        capture_date,
                        file_size,
                        mtime_ns,
                        fast_hash,
                        remote_path,
                        status,
                        bytes_transferred,
                        error_message,
                        now,
                    ),
                )
                return int(cur.lastrowid)

    def update_backup_item(
        self,
        item_id: int,
        status: str,
        bytes_transferred: int | None = None,
        error_message: str | None = None,
    ) -> None:
        now = utc_now_iso()
        with self._lock:
            with self._connect() as conn:
                if bytes_transferred is None:
                    conn.execute(
                        "UPDATE backup_items SET status = ?, error_message = ?, updated_at = ? WHERE id = ?",
                        (status, error_message, now, item_id),
                    )
                else:
                    conn.execute(
                        "UPDATE backup_items SET status = ?, bytes_transferred = ?, error_message = ?, updated_at = ? WHERE id = ?",
                        (status, bytes_transferred, error_message, now, item_id),
                    )

    def list_job_items(self, job_id: str) -> list[dict[str, Any]]:
        with self._lock:
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT * FROM backup_items WHERE job_id = ? ORDER BY id ASC",
                    (job_id,),
                ).fetchall()
        return [dict(row) for row in rows]

    def is_verified(self, fast_hash: str, file_size: int, destination_id: str) -> dict[str, Any] | None:
        with self._lock:
            with self._connect() as conn:
                row = conn.execute(
                    """
                    SELECT * FROM verified_ledger
                    WHERE fast_hash = ? AND file_size = ? AND destination_id = ?
                    LIMIT 1
                    """,
                    (fast_hash, file_size, destination_id),
                ).fetchone()
        return dict(row) if row else None

    def record_verified(
        self,
        volume_serial: str,
        relative_path: str,
        file_size: int,
        mtime_ns: int,
        fast_hash: str,
        destination_id: str,
        remote_path: str,
        camera_type: str,
        file_name: str,
        capture_date: str,
    ) -> None:
        now = utc_now_iso()
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO verified_ledger (
                        volume_serial, relative_path, file_size, mtime_ns,
                        fast_hash, destination_id, remote_path, camera_type,
                        file_name, capture_date, verified_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        volume_serial,
                        relative_path,
                        file_size,
                        mtime_ns,
                        fast_hash,
                        destination_id,
                        remote_path,
                        camera_type,
                        file_name,
                        capture_date,
                        now,
                    ),
                )

    def query_history(
        self,
        q: str = "",
        camera: str = "",
        destination_id: str = "",
        status: str = "",
        limit: int = 200,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        where_clauses: list[str] = []
        params: list[Any] = []
        if q.strip():
            like = f"%{q.strip()}%"
            where_clauses.append("(file_name LIKE ? OR remote_path LIKE ? OR capture_date LIKE ?)")
            params.extend([like, like, like])
        if camera.strip():
            where_clauses.append("camera_type = ?")
            params.append(camera.strip())
        if destination_id.strip():
            where_clauses.append("destination_id = ?")
            params.append(destination_id.strip())
        if status.strip():
            where_clauses.append("status = ?")
            params.append(status.strip())
        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
        with self._lock:
            with self._connect() as conn:
                total = conn.execute(
                    f"SELECT COUNT(*) FROM backup_items {where_sql}",
                    params,
                ).fetchone()[0]
                rows = conn.execute(
                    f"SELECT * FROM backup_items {where_sql} ORDER BY updated_at DESC, id DESC LIMIT ? OFFSET ?",
                    params + [limit, offset],
                ).fetchall()
        return [dict(row) for row in rows], int(total)

    def ledger_totals(self) -> dict[str, int]:
        with self._lock:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT COUNT(*) AS count, COALESCE(SUM(file_size), 0) AS bytes FROM verified_ledger"
                ).fetchone()
        return {"files": int(row["count"]), "bytes": int(row["bytes"])}

    @staticmethod
    def _row_to_dest(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["enabled"] = bool(item["enabled"])
        item["deleted"] = bool(item["deleted"])
        return item
