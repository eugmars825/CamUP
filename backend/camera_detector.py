"""Camera fingerprinting, media discovery, capture-date extraction, and fast hashing."""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

EXCLUDED_DIRS = {
    "system volume information",
    "$recycle.bin",
    ".trashes",
    ".spotlight-v100",
    "misc",
    "found.000",
}

MASTER_MEDIA_EXTS = {
    ".insv",
    ".insp",
    ".mp4",
    ".mov",
    ".mkv",
    ".jpg",
    ".jpeg",
    ".heic",
    ".png",
    ".wav",
    ".m4a",
}

PROXY_EXTS = {".lrv", ".lrf"}
TELEMETRY_RAW_EXTS = {".srt", ".dng", ".raw", ".arw", ".cr2", ".cr3"}
ALL_MEDIA_EXTS = MASTER_MEDIA_EXTS | PROXY_EXTS | TELEMETRY_RAW_EXTS

INSTA360_EXTS = {".insv", ".insp"}
INSTA360_NAME_RE = re.compile(r"^(?:VID|IMG|LRV|PRO_VID|PRO_LRV)_(\d{8})_\d{6}_(?:00|01|10|11)_", re.IGNORECASE)
DJI_NAME_RE = re.compile(r"^DJI_(\d{8})\d{6}_\d+", re.IGNORECASE)
GENERIC_DATE_RE = re.compile(r"(?:^|[^0-9])(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?:[^0-9]|$)")

FAST_HASH_CHUNK = 1024 * 1024


@dataclass
class MediaFile:
    source_path: str
    relative_path: str
    file_name: str
    extension: str
    file_size: int
    mtime_ns: int
    capture_date: str
    is_proxy: bool
    is_telemetry_raw: bool


@dataclass
class ScanResult:
    root_path: str
    camera_type: str
    device_label: str
    volume_serial: str
    has_dcim: bool
    files: list[MediaFile] = field(default_factory=list)
    total_files: int = 0
    total_bytes: int = 0
    proxy_count: int = 0
    paired_groups: int = 0
    camera_confidence: str = "detected"


def detect_camera_type(
    root_path: Path,
    volume_label: str = "",
    sample_rel_paths: list[str] | None = None,
    custom_rules: list[dict[str, Any]] | None = None,
) -> str:
    label_upper = (volume_label or "").upper()
    rel_paths = sample_rel_paths or []

    for rule in custom_rules or []:
        match_label = str(rule.get("volume_label_contains", "")).strip().upper()
        match_folder = str(rule.get("folder_contains", "")).strip().lower()
        target_type = str(rule.get("camera_type", "")).strip()
        if not target_type:
            continue
        if match_label and match_label in label_upper:
            return target_type
        if match_folder and any(match_folder in p.lower() for p in rel_paths):
            return target_type

    lower_rels = [p.replace("\\", "/").lower() for p in rel_paths]
    has_insta_ext = any(Path(p).suffix.lower() in INSTA360_EXTS for p in lower_rels)
    has_insta_dir = any("camera01" in p or "camera02" in p for p in lower_rels)
    has_insta_lrv = any(p.endswith(".lrv") for p in lower_rels)
    has_insta_name = any(INSTA360_NAME_RE.match(Path(p).name) for p in rel_paths)
    if "INSTA360" in label_upper or has_insta_ext or has_insta_dir or (has_insta_lrv and has_insta_name):
        return "Insta360"

    has_dji_dir = any("/dji_" in f"/{p}" for p in lower_rels)
    has_dji_name = any(Path(p).name.upper().startswith("DJI_") for p in rel_paths)
    has_dji_lrf = any(p.endswith(".lrf") for p in lower_rels)
    if "DJI" in label_upper or "OSMO" in label_upper or has_dji_dir or has_dji_lrf or has_dji_name:
        return "DJI_Action"

    dcim_dir = root_path / "DCIM"
    if dcim_dir.is_dir():
        try:
            for entry in dcim_dir.iterdir():
                if not entry.is_dir():
                    continue
                name_low = entry.name.lower()
                if name_low.startswith("camera0"):
                    return "Insta360"
                if name_low.startswith("dji_"):
                    return "DJI_Action"
        except OSError:
            pass

    return "USB_Camera"


def extract_capture_date(file_name: str, file_path: Path, mtime: float | None = None) -> str:
    dji_match = DJI_NAME_RE.match(file_name)
    if dji_match:
        ymd = dji_match.group(1)
        return f"{ymd[0:4]}-{ymd[4:6]}-{ymd[6:8]}"

    insta_match = INSTA360_NAME_RE.match(file_name)
    if insta_match:
        ymd = insta_match.group(1)
        return f"{ymd[0:4]}-{ymd[4:6]}-{ymd[6:8]}"

    generic_match = GENERIC_DATE_RE.search(file_name)
    if generic_match:
        return f"{generic_match.group(1)}-{generic_match.group(2)}-{generic_match.group(3)}"

    ts = mtime
    if ts is None:
        try:
            ts = file_path.stat().st_mtime
        except OSError:
            return datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def compute_fast_hash(file_path: Path) -> str:
    """Hash size + first 1 MiB + last 1 MiB so multi-GB video deduplication stays fast."""
    stat = file_path.stat()
    size = stat.st_size
    hasher = hashlib.sha256()
    hasher.update(f"{size}:".encode("ascii"))
    with file_path.open("rb") as fh:
        head = fh.read(FAST_HASH_CHUNK)
        hasher.update(head)
        if size > FAST_HASH_CHUNK:
            offset = max(FAST_HASH_CHUNK, size - FAST_HASH_CHUNK)
            fh.seek(offset)
            hasher.update(fh.read(FAST_HASH_CHUNK))
    return hasher.hexdigest()


def _clip_group_key(file_name: str) -> str:
    stem = Path(file_name).stem
    # Normalize Insta360 dual-lens (_00_ / _10_ / _01_) and DJI sidecars to one clip group.
    normalized = re.sub(r"_(?:00|01|10|11)_(\d+)$", r"_XX_\1", stem)
    return normalized.lower()


def sanitize_segment(segment: str, fallback: str = "Unknown") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", segment).strip("._")
    return cleaned or fallback


def build_remote_subpath(
    template: str,
    camera_type: str,
    capture_date: str,
    file_name: str,
) -> str:
    """Build organized destination path while preserving the exact original media filename."""
    safe_cam = sanitize_segment(camera_type, "USB_Camera")
    safe_date = sanitize_segment(capture_date, "undated")
    mapping = {
        "{camera}/{date}": f"{safe_cam}/{safe_date}",
        "{date}/{camera}": f"{safe_date}/{safe_cam}",
        "{camera}": safe_cam,
        "{date}": safe_date,
    }
    prefix = mapping.get(template, f"{safe_cam}/{safe_date}")
    return f"{prefix}/{file_name}"


def scan_camera_source(
    root_path: Path,
    volume_label: str = "",
    volume_serial: str = "",
    include_proxies: bool = True,
    include_telemetry_raw: bool = True,
    custom_rules: list[dict[str, Any]] | None = None,
    camera_type_override: str | None = None,
    allow_non_dcim: bool = False,
) -> ScanResult:
    resolved_root = root_path.resolve()
    dcim_path = resolved_root / "DCIM"
    has_dcim = dcim_path.is_dir()

    if has_dcim:
        scan_root = dcim_path
    elif allow_non_dcim and resolved_root.is_dir():
        scan_root = resolved_root
    else:
        return ScanResult(
            root_path=str(resolved_root),
            camera_type=camera_type_override or detect_camera_type(resolved_root, volume_label, [], custom_rules),
            device_label=volume_label or resolved_root.name or str(resolved_root),
            volume_serial=volume_serial or _fallback_source_id(resolved_root),
            has_dcim=False,
        )

    raw_entries: list[tuple[Path, str, os.stat_result]] = []
    for dirpath, dirnames, filenames in os.walk(scan_root):
        dirnames[:] = [
            d for d in dirnames
            if d.lower() not in EXCLUDED_DIRS and not d.startswith(".")
        ]
        for fname in filenames:
            if fname.startswith("._") or fname.startswith("."):
                continue
            full = Path(dirpath) / fname
            ext = full.suffix.lower()
            if ext not in ALL_MEDIA_EXTS:
                continue
            is_proxy = ext in PROXY_EXTS
            is_telemetry_raw = ext in TELEMETRY_RAW_EXTS
            if is_proxy and not include_proxies:
                continue
            if is_telemetry_raw and not include_telemetry_raw:
                continue
            try:
                st = full.stat()
            except OSError:
                continue
            rel = full.relative_to(resolved_root).as_posix()
            raw_entries.append((full, rel, st))

    sample_rels = [rel for _, rel, _ in raw_entries]
    camera_type = camera_type_override or detect_camera_type(
        resolved_root,
        volume_label=volume_label,
        sample_rel_paths=sample_rels,
        custom_rules=custom_rules,
    )

    files: list[MediaFile] = []
    groups: set[str] = set()
    total_bytes = 0
    proxy_count = 0

    for full, rel, st in sorted(raw_entries, key=lambda item: item[1]):
        ext = full.suffix.lower()
        is_proxy = ext in PROXY_EXTS
        is_telemetry_raw = ext in TELEMETRY_RAW_EXTS
        cap_date = extract_capture_date(full.name, full, mtime=st.st_mtime)
        files.append(
            MediaFile(
                source_path=str(full),
                relative_path=rel,
                file_name=full.name,
                extension=ext,
                file_size=int(st.st_size),
                mtime_ns=int(st.st_mtime_ns),
                capture_date=cap_date,
                is_proxy=is_proxy,
                is_telemetry_raw=is_telemetry_raw,
            )
        )
        total_bytes += int(st.st_size)
        if is_proxy:
            proxy_count += 1
        groups.add(_clip_group_key(full.name))

    label = volume_label or resolved_root.name or str(resolved_root)
    return ScanResult(
        root_path=str(resolved_root),
        camera_type=camera_type,
        device_label=label,
        volume_serial=volume_serial or _fallback_source_id(resolved_root),
        has_dcim=has_dcim,
        files=files,
        total_files=len(files),
        total_bytes=total_bytes,
        proxy_count=proxy_count,
        paired_groups=len(groups),
    )


def _fallback_source_id(path: Path) -> str:
    return "DIR_" + hashlib.sha1(str(path).lower().encode("utf-8")).hexdigest()[:10].upper()
