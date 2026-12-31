"""Camera fingerprinting, media discovery, capture-date extraction, and fast hashing."""

from __future__ import annotations

import hashlib
import os
import re
import struct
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
    ".mxf",
    ".mts",
    ".braw",
    ".jpg",
    ".jpeg",
    ".heic",
    ".heif",
    ".hif",
    ".png",
    ".wav",
    ".m4a",
}

PROXY_EXTS = {".lrv", ".lrf"}
TELEMETRY_RAW_EXTS = {
    ".srt",
    ".dng",
    ".raw",
    ".arw",
    ".cr2",
    ".cr3",
    ".nef",
    ".nrw",
    ".raf",
    ".orf",
    ".rw2",
    ".pef",
    ".3fr",
    ".xml",
    ".thm",
    ".xmp",
    ".gpx",
}
ALL_MEDIA_EXTS = MASTER_MEDIA_EXTS | PROXY_EXTS | TELEMETRY_RAW_EXTS
EXIF_IMAGE_EXTS = {
    ".jpg",
    ".jpeg",
    ".tif",
    ".tiff",
    ".dng",
    ".arw",
    ".cr2",
    ".nef",
    ".orf",
    ".rw2",
    ".pef",
    ".heic",
    ".heif",
    ".hif",
    ".insp",
}
ISOBMFF_EXTS = {".mp4", ".mov", ".insv", ".lrv", ".lrf", ".m4a", ".cr3"}
AUDIO_EXTS = {".wav", ".m4a"}

INSTA360_EXTS = {".insv", ".insp"}
INSTA360_NAME_RE = re.compile(r"^(?:VID|IMG|LRV|PRO_VID|PRO_LRV)_(\d{8})_\d{6}_(?:00|01|10|11)_", re.IGNORECASE)
DJI_NAME_RE = re.compile(r"^DJI_(\d{8})\d{6}_\d+", re.IGNORECASE)
GOPRO_NAME_RE = re.compile(r"^(?:GX|GH|GP|GL|GOPR)\d{4,6}", re.IGNORECASE)
GOPRO_CHAPTER_RE = re.compile(r"^(?:GX|GH|GP|GL)\d{2}(\d{4})$", re.IGNORECASE)
SONY_CLIP_RE = re.compile(r"^(C\d{4})(?:M\d{2}|S\d{2})$", re.IGNORECASE)
GENERIC_DATE_RE = re.compile(r"(?:^|[^0-9])(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?:[^0-9]|$)")
EXIF_DATE_RE = re.compile(r"^(20\d{2}):(0[1-9]|1[0-2]):(0[1-9]|[12]\d|3[01])\b")

DJI_DRONE_LABEL_TOKENS = ("MAVIC", "MINI", "AVATA", "AIR2", "AIR3", "AIR ", "INSPIRE", "FPV", "NEO", "FLIP", "DRONE")
MP4_EPOCH_OFFSET = 2082844800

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


def _dir_has_audio(directory: Path) -> bool:
    try:
        for _, dirnames, filenames in os.walk(directory):
            dirnames[:] = [d for d in dirnames if d.lower() not in EXCLUDED_DIRS and not d.startswith(".")]
            for fname in filenames:
                if fname.startswith("."):
                    continue
                if Path(fname).suffix.lower() in AUDIO_EXTS:
                    return True
    except OSError:
        return False
    return False


def discover_camera_roots(root_path: Path) -> list[Path]:
    """Return all standard camera media roots present on a mounted card or folder."""
    if not root_path.is_dir():
        return []
    candidates = [
        root_path / "DCIM",
        root_path / "PRIVATE" / "M4ROOT" / "CLIP",
        root_path / "PRIVATE" / "M4ROOT" / "SUB",
        root_path / "PRIVATE" / "AVCHD" / "BDMV" / "STREAM",
        root_path / "MP_ROOT",
    ]
    roots: list[Path] = []
    seen: set[Path] = set()
    for cand in candidates:
        if cand.is_dir():
            resolved = cand.resolve()
            if resolved not in seen:
                seen.add(resolved)
                roots.append(cand)
    try:
        for child in sorted(root_path.iterdir(), key=lambda p: p.name.lower()):
            if not child.is_dir():
                continue
            low = child.name.lower()
            if low.startswith("dji_audio_") or (low == "stereo" and _dir_has_audio(child)):
                resolved = child.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    roots.append(child)
    except OSError:
        pass
    return roots


def has_camera_media_root(root_path: Path) -> bool:
    """Return True when root_path contains any supported camera media directory."""
    return bool(discover_camera_roots(root_path))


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
    exts = {Path(p).suffix.lower() for p in lower_rels}
    names = [Path(p).name for p in rel_paths]

    has_insta_ext = bool(exts & INSTA360_EXTS)
    has_insta_dir = any("camera01" in p or "camera02" in p for p in lower_rels)
    has_insta_lrv = ".lrv" in exts
    has_insta_name = any(INSTA360_NAME_RE.match(name) for name in names)
    if "INSTA360" in label_upper or has_insta_ext or has_insta_dir or (has_insta_lrv and has_insta_name):
        return "Insta360"

    has_gopro_dir = any(re.search(r"(?:^|/)\d{3}gopro(?:/|$)", p) for p in lower_rels)
    has_gopro_name = any(GOPRO_NAME_RE.match(name) for name in names)
    if "GOPRO" in label_upper or has_gopro_dir or has_gopro_name:
        return "GoPro"

    has_dji_audio_root = False
    try:
        if root_path.is_dir():
            has_dji_audio_root = any(
                c.is_dir() and c.name.lower().startswith("dji_audio_") for c in root_path.iterdir()
            )
    except OSError:
        has_dji_audio_root = False
    if (
        "DJI_MIC" in label_upper
        or "DJI MIC" in label_upper
        or has_dji_audio_root
        or any("/dji_audio_" in f"/{p}" for p in lower_rels)
    ):
        return "DJI_Mic"

    if "POCKET" in label_upper or any("osmo_pocket" in p or "dji_pocket" in p for p in lower_rels):
        return "DJI_Pocket"

    if any(tok in label_upper for tok in DJI_DRONE_LABEL_TOKENS):
        return "DJI_Drone"

    has_dji_dir = any("/dji_" in f"/{p}" for p in lower_rels)
    has_dji_name = any(name.upper().startswith("DJI_") for name in names)
    has_dji_lrf = ".lrf" in exts
    if "DJI" in label_upper or "OSMO" in label_upper or has_dji_dir or has_dji_lrf or has_dji_name:
        return "DJI_Action"

    if (
        "SONY" in label_upper
        or any("private/m4root" in p or re.search(r"(?:^|/)\d{3}msdcf(?:/|$)", p) for p in lower_rels)
        or (root_path / "PRIVATE" / "M4ROOT").is_dir()
        or ".arw" in exts
    ):
        return "Sony"

    if (
        "CANON" in label_upper
        or "EOS" in label_upper
        or any(re.search(r"(?:^|/)\d{3}canon(?:/|$)", p) for p in lower_rels)
        or bool(exts & {".cr2", ".cr3"})
    ):
        return "Canon"

    if (
        "NIKON" in label_upper
        or any(re.search(r"(?:^|/)\d{3}(?:nikon|ncz_|nd\d)", p) for p in lower_rels)
        or bool(exts & {".nef", ".nrw"})
    ):
        return "Nikon"

    if "FUJI" in label_upper or any(re.search(r"(?:^|/)\d{3}_fuji(?:/|$)", p) for p in lower_rels) or ".raf" in exts:
        return "Fujifilm"

    if (
        "PANASONIC" in label_upper
        or "LUMIX" in label_upper
        or any(re.search(r"(?:^|/)\d{3}_pana(?:/|$)", p) or "private/avchd" in p for p in lower_rels)
        or (root_path / "PRIVATE" / "AVCHD").is_dir()
        or ".rw2" in exts
    ):
        return "Panasonic"

    if (
        "OLYMPUS" in label_upper
        or "OM_SYSTEM" in label_upper
        or "OM SYSTEM" in label_upper
        or any(re.search(r"(?:^|/)\d{3}olymp(?:/|$)", p) for p in lower_rels)
        or ".orf" in exts
    ):
        return "OM_System"

    if "RICOH" in label_upper or any(re.search(r"(?:^|/)\d{3}ricoh(?:/|$)", p) for p in lower_rels):
        return "Ricoh"

    if "LEICA" in label_upper or any(re.search(r"(?:^|/)\d{3}leica(?:/|$)", p) for p in lower_rels):
        return "Leica"

    if "BLACKMAGIC" in label_upper or "BMPCC" in label_upper or ".braw" in exts:
        return "Blackmagic"

    dcim_dir = root_path / "DCIM"
    if dcim_dir.is_dir():
        try:
            for entry in dcim_dir.iterdir():
                if not entry.is_dir():
                    continue
                name_low = entry.name.lower()
                if name_low.startswith("camera0"):
                    return "Insta360"
                if name_low.endswith("gopro"):
                    return "GoPro"
                if name_low.startswith("dji_"):
                    return "DJI_Action"
                if name_low.endswith("msdcf"):
                    return "Sony"
                if name_low.endswith("canon"):
                    return "Canon"
                if name_low.endswith("nikon") or "ncz_" in name_low:
                    return "Nikon"
                if name_low.endswith("_fuji"):
                    return "Fujifilm"
                if name_low.endswith("_pana"):
                    return "Panasonic"
                if name_low.endswith("olymp"):
                    return "OM_System"
                if name_low.endswith("ricoh"):
                    return "Ricoh"
                if name_low.endswith("leica"):
                    return "Leica"
        except OSError:
            pass

    return "USB_Camera"


def _read_exif_capture_date(file_path: Path) -> str | None:
    try:
        from PIL import Image

        with Image.open(file_path) as img:
            exif = img.getexif()
            if not exif:
                return None
            candidates: list[object] = []
            try:
                sub_ifd = exif.get_ifd(0x8769)
                if sub_ifd:
                    candidates.append(sub_ifd.get(36867))
                    candidates.append(sub_ifd.get(36868))
            except Exception:
                pass
            candidates.append(exif.get(306))
            for raw in candidates:
                if not raw:
                    continue
                text = raw.decode("ascii", errors="ignore").strip() if isinstance(raw, bytes) else str(raw).strip()
                m = EXIF_DATE_RE.match(text)
                if m:
                    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    except Exception:
        return None
    return None


def _read_mp4_mvhd_date(file_path: Path) -> str | None:
    try:
        file_size = file_path.stat().st_size
        if file_size < 16:
            return None
        with file_path.open("rb") as fh:
            pos = 0
            while pos + 8 <= file_size:
                fh.seek(pos)
                hdr = fh.read(8)
                if len(hdr) < 8:
                    return None
                box_size, box_type = struct.unpack(">I4s", hdr)
                hdr_size = 8
                if box_size == 1:
                    ext = fh.read(8)
                    if len(ext) < 8:
                        return None
                    box_size = struct.unpack(">Q", ext)[0]
                    hdr_size = 16
                elif box_size == 0:
                    box_size = file_size - pos
                if box_size < hdr_size or pos + box_size > file_size:
                    return None
                if box_type == b"moov":
                    moov_end = pos + box_size
                    child = pos + hdr_size
                    while child + 8 <= moov_end:
                        fh.seek(child)
                        c_hdr = fh.read(8)
                        if len(c_hdr) < 8:
                            return None
                        c_size, c_type = struct.unpack(">I4s", c_hdr)
                        c_hdr_size = 8
                        if c_size == 1:
                            c_ext = fh.read(8)
                            if len(c_ext) < 8:
                                return None
                            c_size = struct.unpack(">Q", c_ext)[0]
                            c_hdr_size = 16
                        elif c_size == 0:
                            c_size = moov_end - child
                        if c_size < c_hdr_size or child + c_size > moov_end:
                            return None
                        if c_type == b"mvhd":
                            payload = fh.read(min(20, c_size - c_hdr_size))
                            if len(payload) < 8:
                                return None
                            version = payload[0]
                            if version == 0 and len(payload) >= 8:
                                raw_ts = struct.unpack(">I", payload[4:8])[0]
                            elif version == 1 and len(payload) >= 12:
                                raw_ts = struct.unpack(">Q", payload[4:12])[0]
                            else:
                                return None
                            if raw_ts <= MP4_EPOCH_OFFSET:
                                return None
                            dt = datetime.fromtimestamp(raw_ts - MP4_EPOCH_OFFSET, tz=timezone.utc)
                            if 2000 <= dt.year <= 2099:
                                return dt.strftime("%Y-%m-%d")
                            return None
                        child += c_size
                    return None
                pos += box_size
    except Exception:
        return None
    return None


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

    if file_path.is_file():
        ext = file_path.suffix.lower()
        meta_date: str | None = None
        if ext in EXIF_IMAGE_EXTS:
            meta_date = _read_exif_capture_date(file_path)
        elif ext in ISOBMFF_EXTS:
            meta_date = _read_mp4_mvhd_date(file_path)
        if meta_date:
            return meta_date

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
    gopro_match = GOPRO_CHAPTER_RE.match(stem)
    if gopro_match:
        return f"gopro_{gopro_match.group(1)}"
    sony_match = SONY_CLIP_RE.match(stem)
    if sony_match:
        return sony_match.group(1).lower()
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
    camera_roots = discover_camera_roots(resolved_root)
    has_dcim = bool(camera_roots)

    if has_dcim:
        scan_roots = camera_roots
    elif allow_non_dcim and resolved_root.is_dir():
        scan_roots = [resolved_root]
    else:
        return ScanResult(
            root_path=str(resolved_root),
            camera_type=camera_type_override or detect_camera_type(resolved_root, volume_label, [], custom_rules),
            device_label=volume_label or resolved_root.name or str(resolved_root),
            volume_serial=volume_serial or _fallback_source_id(resolved_root),
            has_dcim=False,
        )

    raw_entries: list[tuple[Path, str, os.stat_result]] = []
    seen_files: set[Path] = set()
    for scan_root in scan_roots:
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
                try:
                    resolved_file = full.resolve()
                except OSError:
                    continue
                if resolved_file in seen_files:
                    continue
                seen_files.add(resolved_file)
                rel = full.relative_to(resolved_root).as_posix()
                rel_low = f"/{rel.lower()}"
                is_proxy = (ext in PROXY_EXTS) or ("/private/m4root/sub/" in rel_low)
                is_telemetry_raw = ext in TELEMETRY_RAW_EXTS
                if is_proxy and not include_proxies:
                    continue
                if is_telemetry_raw and not include_telemetry_raw:
                    continue
                try:
                    st = full.stat()
                except OSError:
                    continue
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
        is_proxy = (ext in PROXY_EXTS) or ("/private/m4root/sub/" in f"/{rel.lower()}")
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
