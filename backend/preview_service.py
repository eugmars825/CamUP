"""Media classification, thumbnail generation, and playable preview helpers."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Literal

from .config import BIN_DIR, FFMPEG_NAME

IMAGE_EXTS = {
    ".jpg",
    ".jpeg",
    ".insp",
    ".png",
    ".heic",
    ".heif",
    ".hif",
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
}
PREVIEWABLE_IMAGE_EXTS = {".jpg", ".jpeg", ".insp", ".png"}
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".mxf", ".mts", ".braw", ".insv", ".lrv", ".lrf"}


def _creation_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def classify_media_type(file_name: str) -> Literal["image", "video"]:
    ext = Path(file_name).suffix.lower()
    if ext in IMAGE_EXTS:
        return "image"
    if file_name.upper().startswith("IMG_"):
        return "image"
    return "video"


def find_ffmpeg_executable() -> str | None:
    bundled = BIN_DIR / FFMPEG_NAME
    if bundled.is_file():
        return str(bundled)

    on_path = shutil.which("ffmpeg")
    if on_path:
        return on_path

    if sys.platform == "darwin":
        for brew_path in (Path("/opt/homebrew/bin/ffmpeg"), Path("/usr/local/bin/ffmpeg")):
            if brew_path.is_file():
                return str(brew_path)
        return None

    if sys.platform == "win32":
        winget_root = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
        if winget_root.is_dir():
            for pkg in sorted(winget_root.glob("Gyan.FFmpeg*"), reverse=True):
                for candidate in pkg.rglob("ffmpeg.exe"):
                    if candidate.is_file():
                        return str(candidate)
    return None


def generate_image_thumbnail(
    src_path: Path,
    thumb_path: Path,
    max_size: tuple[int, int] = (480, 320),
    quality: int = 82,
) -> bool:
    return _save_resized_image(src_path, thumb_path, max_size=max_size, quality=quality)


def generate_image_preview(
    src_path: Path,
    preview_path: Path,
    max_size: tuple[int, int] = (1600, 1600),
    quality: int = 88,
) -> bool:
    return _save_resized_image(src_path, preview_path, max_size=max_size, quality=quality)


def _save_resized_image(
    src_path: Path,
    dest_path: Path,
    max_size: tuple[int, int],
    quality: int,
) -> bool:
    if not src_path.is_file():
        return False
    tmp_path = dest_path.with_name(f"{dest_path.name}.tmp")
    try:
        from PIL import Image, ImageOps

        dest_path.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(src_path) as raw:
            img = ImageOps.exif_transpose(raw)
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            elif img.mode == "L":
                img = img.convert("RGB")
            img.thumbnail(max_size, Image.Resampling.LANCZOS)
            img.save(tmp_path, format="JPEG", quality=quality, optimize=True)
        os.replace(tmp_path, dest_path)
        return True
    except Exception:
        tmp_path.unlink(missing_ok=True)

    # Fallback to ffmpeg for RAW and HEIF formats Pillow cannot decode.
    if src_path.suffix.lower() in {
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
        ".heic",
        ".heif",
        ".hif",
    }:
        ffmpeg = find_ffmpeg_executable()
        if ffmpeg:
            ff_tmp = dest_path.with_name(f"{dest_path.name}.tmp.jpg")
            cmd = [
                ffmpeg,
                "-y",
                "-i",
                str(src_path),
                "-frames:v",
                "1",
                "-vf",
                f"scale={max_size[0]}:-2",
                "-q:v",
                "4",
                str(ff_tmp),
            ]
            try:
                proc = subprocess.run(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=30,
                    creationflags=_creation_flags(),
                    check=False,
                )
                if proc.returncode == 0 and ff_tmp.is_file() and ff_tmp.stat().st_size > 0:
                    os.replace(ff_tmp, dest_path)
                    return True
            except (OSError, subprocess.SubprocessError):
                pass
            ff_tmp.unlink(missing_ok=True)
    return False


def generate_video_thumbnail(src_path: Path, thumb_path: Path, width: int = 480) -> bool:
    if not src_path.is_file():
        return False
    ffmpeg = find_ffmpeg_executable()
    if not ffmpeg:
        return False

    thumb_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = thumb_path.with_name(f"{thumb_path.name}.tmp.jpg")
    # Try seeking slightly past frame 0 to skip black fades, then fall back to frame 0.
    for seek in ("00:00:00.5", "00:00:00"):
        tmp_path.unlink(missing_ok=True)
        cmd = [
            ffmpeg,
            "-y",
            "-ss",
            seek,
            "-i",
            str(src_path),
            "-frames:v",
            "1",
            "-vf",
            f"scale={width}:-2",
            "-q:v",
            "4",
            str(tmp_path),
        ]
        try:
            proc = subprocess.run(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
                creationflags=_creation_flags(),
                check=False,
            )
            if proc.returncode == 0 and tmp_path.is_file() and tmp_path.stat().st_size > 0:
                os.replace(tmp_path, thumb_path)
                return True
        except (OSError, subprocess.SubprocessError):
            continue
    tmp_path.unlink(missing_ok=True)
    return False


def _probe_video_codec(ffmpeg_path: str, src_path: Path) -> str | None:
    ffprobe_name = "ffprobe.exe" if ffmpeg_path.lower().endswith(".exe") else "ffprobe"
    ffprobe_candidate = Path(ffmpeg_path).with_name(ffprobe_name)
    ffprobe = str(ffprobe_candidate) if ffprobe_candidate.is_file() else shutil.which("ffprobe")
    if not ffprobe:
        return None
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=codec_name",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(src_path),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            creationflags=_creation_flags(),
            check=False,
        )
        if proc.returncode == 0:
            codec = proc.stdout.strip().splitlines()
            return codec[0].strip().lower() if codec else None
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def prepare_playable_video(src_path: Path, out_mp4: Path) -> bool:
    if not src_path.is_file():
        return False
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_mp4.with_name(f"{out_mp4.name}.tmp.mp4")
    ffmpeg = find_ffmpeg_executable()
    ext = src_path.suffix.lower()
    if ffmpeg:
        codec = _probe_video_codec(ffmpeg, src_path)
        prefer_copy = ext != ".insv" and (codec is None or codec == "h264")
        if prefer_copy:
            cmd = [
                ffmpeg,
                "-y",
                "-i",
                str(src_path),
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                str(tmp_path),
            ]
            try:
                proc = subprocess.run(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=90,
                    creationflags=_creation_flags(),
                    check=False,
                )
                if proc.returncode == 0 and tmp_path.is_file() and tmp_path.stat().st_size > 0:
                    os.replace(tmp_path, out_mp4)
                    return True
            except (OSError, subprocess.SubprocessError):
                pass
            tmp_path.unlink(missing_ok=True)

        # Transcode .insv or non-H.264 streams (such as 10-bit HEVC) into a playable H.264 preview.
        transcode_cmd = [
            ffmpeg,
            "-y",
            "-i",
            str(src_path),
            "-t",
            "60",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "24",
            "-pix_fmt",
            "yuv420p",
            "-vf",
            "scale='min(1280,iw)':-2",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            str(tmp_path),
        ]
        try:
            proc = subprocess.run(
                transcode_cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=180,
                creationflags=_creation_flags(),
                check=False,
            )
            if proc.returncode == 0 and tmp_path.is_file() and tmp_path.stat().st_size > 0:
                os.replace(tmp_path, out_mp4)
                return True
        except (OSError, subprocess.SubprocessError):
            pass
        tmp_path.unlink(missing_ok=True)

    if ext == ".mp4":
        try:
            shutil.copy2(src_path, tmp_path)
            os.replace(tmp_path, out_mp4)
            return True
        except OSError:
            tmp_path.unlink(missing_ok=True)
    return False


def prune_preview_cache(previews_dir: Path, max_bytes: int = 500 * 1024 * 1024) -> None:
    """Drop oldest full previews once cache exceeds max_bytes while keeping small thumbnails."""
    if not previews_dir.is_dir():
        return
    preview_files: list[tuple[float, int, Path]] = []
    total = 0
    for entry in previews_dir.iterdir():
        if not entry.is_file():
            continue
        try:
            st = entry.stat()
        except OSError:
            continue
        total += st.st_size
        if "_preview." in entry.name:
            preview_files.append((st.st_mtime, st.st_size, entry))
    if total <= max_bytes:
        return
    preview_files.sort(key=lambda item: item[0])
    for _mtime, size, path in preview_files:
        if total <= max_bytes:
            break
        try:
            path.unlink(missing_ok=True)
            total -= size
        except OSError:
            continue
