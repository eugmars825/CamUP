"""Package portable architecture-specific macOS CamUP.app release zips.

Bundles native Mach-O binaries (rclone, instapi360, uv), the prebuilt React/Vite
frontend, and the CamUP Python backend inside a valid CamUP.app bundle. On first
launch on macOS, bundled uv provisions an isolated Python 3.12 runtime under
~/Library/Application Support/CamUP/venv; subsequent launches run offline.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import plistlib
import re
import struct
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.tray import ensure_mac_icon  # noqa: E402

FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"

RCLONE_VERSION = "v1.76.1"
INSTAPI_VERSION = "v0.2.0"
UV_VERSION = "0.14.0"

ARCH_MAP = {
    "arm64": {
        "cputype": 0x0100000C,  # CPU_TYPE_ARM64
        "rclone_arch": "arm64",
        "rust_triple": "aarch64-apple-darwin",
    },
    "x86_64": {
        "cputype": 0x01000007,  # CPU_TYPE_X86_64
        "rclone_arch": "amd64",
        "rust_triple": "x86_64-apple-darwin",
    },
}

MACHO_64_LE = 0xFEEDFACF
MACHO_64_BE = 0xCFFAEDFE
FAT_MAGIC_BE = 0xCAFEBABE
FAT_MAGIC_LE = 0xBEBAFECA


def _normalize_arch(raw: str) -> str:
    val = raw.strip().lower()
    if val in {"arm64", "aarch64"}:
        return "arm64"
    if val in {"x86_64", "amd64", "x64"}:
        return "x86_64"
    raise ValueError(f"Unsupported macOS architecture: {raw}")


def _normalize_tag(version: str) -> str:
    val = version.strip()
    return val if val.startswith("v") else f"v{val}"


def verify_macho_arch(data: bytes, arch: str, label: str) -> None:
    """Validate that a binary is a 64-bit Mach-O or fat binary containing arch."""
    norm_arch = _normalize_arch(arch)
    expected_cpu = ARCH_MAP[norm_arch]["cputype"]
    if len(data) < 8:
        raise ValueError(f"{label} is too short to be a Mach-O binary ({len(data)} bytes)")

    magic_be = struct.unpack_from(">I", data, 0)[0]
    if magic_be == FAT_MAGIC_BE:
        nfat = struct.unpack_from(">I", data, 4)[0]
        if nfat == 0 or len(data) < 8 + nfat * 20:
            raise ValueError(f"{label} has an invalid fat Mach-O header (nfat={nfat})")
        cpus = [struct.unpack_from(">I", data, 8 + i * 20)[0] for i in range(nfat)]
        if expected_cpu not in cpus:
            raise ValueError(
                f"{label} fat Mach-O does not contain {norm_arch} (expected {expected_cpu:#x}, got {[hex(c) for c in cpus]})"
            )
        return

    magic_le = struct.unpack_from("<I", data, 0)[0]
    if magic_le == FAT_MAGIC_LE:
        nfat = struct.unpack_from("<I", data, 4)[0]
        if nfat == 0 or len(data) < 8 + nfat * 20:
            raise ValueError(f"{label} has an invalid little-endian fat Mach-O header (nfat={nfat})")
        cpus = [struct.unpack_from("<I", data, 8 + i * 20)[0] for i in range(nfat)]
        if expected_cpu not in cpus:
            raise ValueError(
                f"{label} fat Mach-O does not contain {norm_arch} (expected {expected_cpu:#x}, got {[hex(c) for c in cpus]})"
            )
        return

    if magic_le == MACHO_64_LE:
        cputype = struct.unpack_from("<I", data, 4)[0]
    elif magic_le == MACHO_64_BE:
        cputype = struct.unpack_from(">I", data, 4)[0]
    else:
        raise ValueError(f"{label} is not a 64-bit or fat Mach-O binary (magic={data[:4].hex()})")

    if cputype != expected_cpu:
        raise ValueError(
            f"{label} Mach-O architecture mismatch for {norm_arch}: expected cputype {expected_cpu:#x}, got {cputype:#x}"
        )


def build_info_plist(version: str) -> bytes:
    short_ver = _normalize_tag(version).lstrip("v")
    payload = {
        "CFBundleName": "CamUP",
        "CFBundleDisplayName": "CamUP",
        "CFBundleIdentifier": "com.eugmars825.camup",
        "CFBundleVersion": short_ver,
        "CFBundleShortVersionString": short_ver,
        "CFBundleExecutable": "CamUP",
        "CFBundlePackageType": "APPL",
        "CFBundleIconFile": "camup.icns",
        "LSMinimumSystemVersion": "12.0",
        "NSHighResolutionCapable": True,
        "NSAppTransportSecurity": {
            "NSAllowsLocalNetworking": True,
        },
    }
    return plistlib.dumps(payload, fmt=plistlib.FMT_XML)


def build_launcher_script(version: str) -> bytes:
    short_ver = _normalize_tag(version).lstrip("v")
    script = f"""#!/bin/bash
set -euo pipefail

APP_VERSION="{short_ver}"
CONTENTS_DIR="$(cd "$(dirname "$0")/.." && pwd)"
RES_DIR="$CONTENTS_DIR/Resources"
UV_BIN="$RES_DIR/bin/uv"
DATA_DIR="$HOME/Library/Application Support/CamUP"
VENV_DIR="$DATA_DIR/venv"
PY_DIR="$DATA_DIR/python"
STAMP_FILE="$VENV_DIR/.camup_version"
LOG_FILE="$DATA_DIR/camup_launch.log"

mkdir -p "$DATA_DIR" "$PY_DIR"

export CAMUP_DATA_DIR="$DATA_DIR"
export CAMUP_APP_EXECUTABLE="$CONTENTS_DIR/MacOS/CamUP"
export UV_PYTHON_INSTALL_DIR="$PY_DIR"
export PATH="$RES_DIR/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

SETUP_ONLY=0
VERBOSE_SETUP=0
HAS_MODE=0
APP_ARGS=()

for arg in "$@"; do
  case "$arg" in
    -psn_*)
      ;;
    --setup-only)
      SETUP_ONLY=1
      ;;
    --verbose-setup)
      VERBOSE_SETUP=1
      ;;
    --mode|--mode=*)
      HAS_MODE=1
      APP_ARGS+=("$arg")
      ;;
    *)
      APP_ARGS+=("$arg")
      ;;
  esac
done

fail_with_alert() {{
  local msg="$1"
  echo "$msg" >>"$LOG_FILE"
  if [ "$VERBOSE_SETUP" -eq 1 ]; then
    echo "$msg" >&2
  elif command -v osascript >/dev/null 2>&1; then
    osascript -e "display alert \\"CamUP Setup Failed\\" message \\"$msg See: $LOG_FILE\\" as critical" >/dev/null 2>&1 || true
  fi
  exit 1
}}

run_setup() {{
  if [ ! -x "$UV_BIN" ]; then
    chmod 0755 "$UV_BIN" 2>/dev/null || true
  fi
  if [ ! -x "$UV_BIN" ]; then
    fail_with_alert "Bundled runtime manager (uv) is missing or not executable."
  fi

  if [ "$VERBOSE_SETUP" -eq 1 ]; then
    echo "Setting up isolated Python 3.12 runtime for CamUP $APP_VERSION..."
    "$UV_BIN" venv --clear --python 3.12 "$VENV_DIR" 2>&1 | tee -a "$LOG_FILE" || fail_with_alert "Could not create Python 3.12 virtual environment."
    "$UV_BIN" pip install --python "$VENV_DIR/bin/python" -r "$RES_DIR/requirements.txt" 2>&1 | tee -a "$LOG_FILE" || fail_with_alert "Could not install CamUP Python dependencies."
  else
    if command -v osascript >/dev/null 2>&1; then
      osascript -e 'display notification "Preparing isolated Python 3.12 runtime (first launch only)..." with title "CamUP"' >/dev/null 2>&1 || true
    fi
    "$UV_BIN" venv --clear --python 3.12 "$VENV_DIR" >>"$LOG_FILE" 2>&1 || fail_with_alert "Could not create Python 3.12 virtual environment."
    "$UV_BIN" pip install --python "$VENV_DIR/bin/python" -r "$RES_DIR/requirements.txt" >>"$LOG_FILE" 2>&1 || fail_with_alert "Could not install CamUP Python dependencies."
  fi
  printf '%s' "$APP_VERSION" >"$STAMP_FILE"
}}

NEED_SETUP=0
if [ ! -x "$VENV_DIR/bin/python" ]; then
  NEED_SETUP=1
elif [ ! -f "$STAMP_FILE" ] || [ "$(cat "$STAMP_FILE" 2>/dev/null || true)" != "$APP_VERSION" ]; then
  NEED_SETUP=1
fi

if [ "$NEED_SETUP" -eq 1 ]; then
  run_setup
fi

if [ "$SETUP_ONLY" -eq 1 ]; then
  if [ "$VERBOSE_SETUP" -eq 1 ]; then
    echo "CamUP $APP_VERSION runtime is ready."
  fi
  exit 0
fi

cd "$RES_DIR"
if [ "$HAS_MODE" -eq 0 ]; then
  exec "$VENV_DIR/bin/python" -B "$RES_DIR/camup_entry.py" --mode app "${{APP_ARGS[@]}}"
else
  exec "$VENV_DIR/bin/python" -B "$RES_DIR/camup_entry.py" "${{APP_ARGS[@]}}"
fi
"""
    return script.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")


def build_crossmac_main_py() -> bytes:
    script = '''"""Compatibility launcher for CrossMac generic-python bottles and standalone runs."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

RES_DIR = Path(__file__).resolve().parent
if str(RES_DIR) not in sys.path:
    sys.path.insert(0, str(RES_DIR))


def _ensure_dependencies() -> None:
    if importlib.util.find_spec("fastapi") and importlib.util.find_spec("uvicorn"):
        return
    req = RES_DIR / "requirements.txt"
    if req.is_file():
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "-r", str(req)],
            cwd=str(RES_DIR),
            check=True,
        )


def main() -> int:
    _ensure_dependencies()
    import camup_entry

    return int(camup_entry.main() or 0)


if __name__ == "__main__":
    raise SystemExit(main())
'''
    return script.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")


def build_install_command() -> bytes:
    script = """#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SOURCE_APP="$SCRIPT_DIR/CamUP.app"
DEST_APP="/Applications/CamUP.app"

if [ ! -d "$SOURCE_APP" ]; then
  echo "CamUP.app was not found next to Install_CamUP.command." >&2
  exit 1
fi

echo "Clearing macOS quarantine flag..."
xattr -cr "$SOURCE_APP" 2>/dev/null || true

TARGET_APP="$SOURCE_APP"
if [ -w "/Applications" ]; then
  echo "Installing CamUP.app to /Applications..."
  rm -rf "$DEST_APP"
  if command -v ditto >/dev/null 2>&1; then
    ditto "$SOURCE_APP" "$DEST_APP"
  else
    cp -R "$SOURCE_APP" "$DEST_APP"
  fi
  xattr -cr "$DEST_APP" 2>/dev/null || true
  TARGET_APP="$DEST_APP"
else
  echo "Note: /Applications is not writable by this user. Running CamUP.app from its extracted folder."
fi

chmod 0755 "$TARGET_APP/Contents/MacOS/CamUP" "$TARGET_APP/Contents/Resources/bin/rclone" "$TARGET_APP/Contents/Resources/bin/instapi360" "$TARGET_APP/Contents/Resources/bin/uv" 2>/dev/null || true

echo "Running first-time CamUP runtime setup..."
"$TARGET_APP/Contents/MacOS/CamUP" --setup-only --verbose-setup

echo "Launching CamUP..."
open -a "$TARGET_APP"
"""
    return script.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")


def _write_zip_bytes(zf: zipfile.ZipFile, arcname: str, data: bytes, mode: int = 0o644) -> None:
    info = zipfile.ZipInfo(arcname)
    info.date_time = (2026, 12, 22, 0, 0, 0)
    info.create_system = 3  # UNIX
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = (0o100000 | mode) << 16
    zf.writestr(info, data)


def _download_bytes(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "CamUP-Release-Packager/0.2.0"})
    with urllib.request.urlopen(req, timeout=180) as resp:
        return resp.read()


def _extract_member_from_zip(raw: bytes, target_name: str) -> bytes:
    with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
        for name in zf.namelist():
            if name.endswith(f"/{target_name}") or name == target_name:
                return zf.read(name)
    raise FileNotFoundError(f"{target_name} not found in zip archive")


def _extract_member_from_targz(raw: bytes, target_name: str) -> bytes:
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tf:
        for member in tf.getmembers():
            if member.isfile() and (member.name.endswith(f"/{target_name}") or member.name == target_name):
                fh = tf.extractfile(member)
                if fh is not None:
                    return fh.read()
    raise FileNotFoundError(f"{target_name} not found in tar.gz archive")


def download_macos_binaries(arch: str, cache_dir: Path | None = None) -> dict[str, Path]:
    norm_arch = _normalize_arch(arch)
    meta = ARCH_MAP[norm_arch]
    if cache_dir is None:
        raise ValueError("cache_dir must be provided")
    arch_dir = cache_dir / norm_arch
    arch_dir.mkdir(parents=True, exist_ok=True)

    specs = [
        (
            "rclone",
            f"https://github.com/rclone/rclone/releases/download/{RCLONE_VERSION}/rclone-{RCLONE_VERSION}-osx-{meta['rclone_arch']}.zip",
            "zip",
        ),
        (
            "instapi360",
            f"https://github.com/sunsided/instapi360/releases/download/{INSTAPI_VERSION}/instapi360-{INSTAPI_VERSION}-{meta['rust_triple']}.tar.gz",
            "targz",
        ),
        (
            "uv",
            f"https://github.com/astral-sh/uv/releases/download/{UV_VERSION}/uv-{meta['rust_triple']}.tar.gz",
            "targz",
        ),
    ]

    result: dict[str, Path] = {}
    for name, url, kind in specs:
        target = arch_dir / name
        if target.is_file():
            verify_macho_arch(target.read_bytes(), norm_arch, f"{name} ({norm_arch})")
            result[name] = target
            continue
        print(f"Downloading {name} for macOS {norm_arch}: {url}")
        raw = _download_bytes(url)
        binary = _extract_member_from_zip(raw, name) if kind == "zip" else _extract_member_from_targz(raw, name)
        verify_macho_arch(binary, norm_arch, f"{name} ({norm_arch})")
        target.write_bytes(binary)
        result[name] = target
        print(f"Verified {name} ({norm_arch}): {len(binary):,} bytes")
    return result


def audit_macos_zip(zip_path: Path, root_name: str, arch: str) -> None:
    norm_arch = _normalize_arch(arch)
    required_files = [
        f"{root_name}/CamUP.app/Contents/Info.plist",
        f"{root_name}/CamUP.app/Contents/MacOS/CamUP",
        f"{root_name}/CamUP.app/Contents/Resources/camup.icns",
        f"{root_name}/CamUP.app/Contents/Resources/camup_entry.py",
        f"{root_name}/CamUP.app/Contents/Resources/main.py",
        f"{root_name}/CamUP.app/Contents/Resources/requirements.txt",
        f"{root_name}/CamUP.app/Contents/Resources/frontend/dist/index.html",
        f"{root_name}/CamUP.app/Contents/Resources/bin/rclone",
        f"{root_name}/CamUP.app/Contents/Resources/bin/instapi360",
        f"{root_name}/CamUP.app/Contents/Resources/bin/uv",
        f"{root_name}/Install_CamUP.command",
        f"{root_name}/LICENSE",
        f"{root_name}/README.md",
    ]
    exec_files = [
        f"{root_name}/CamUP.app/Contents/MacOS/CamUP",
        f"{root_name}/CamUP.app/Contents/Resources/bin/rclone",
        f"{root_name}/CamUP.app/Contents/Resources/bin/instapi360",
        f"{root_name}/CamUP.app/Contents/Resources/bin/uv",
        f"{root_name}/Install_CamUP.command",
    ]
    bad_re = re.compile(
        r"(__pycache__/|\.pyc$|^[^/]+/(data|staging|previews|webview2|_staging)/"
        r"|CamUP\.app/Contents/(MacOS|Resources)/(data|staging|previews|webview2)/"
        r"|/(camup\.db|transfer_manifest\.csv)$"
        r"|\.(db-wal|db-shm|log|dng|insv|lrv|lrf)$)",
        re.IGNORECASE,
    )

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        for req in required_files:
            assert req in names, f"Missing required zip entry: {req}"
        bad = [n for n in names if bad_re.search(n)]
        assert not bad, f"Disallowed files in zip: {bad[:10]}"

        for exe in exec_files:
            info = zf.getinfo(exe)
            assert info.create_system == 3, f"Expected UNIX create_system=3 on {exe}"
            mode = (info.external_attr >> 16) & 0o777
            assert (mode & 0o111) == 0o111, f"Missing executable bits on {exe}: {oct(mode)}"

        for lf_script in (f"{root_name}/CamUP.app/Contents/MacOS/CamUP", f"{root_name}/Install_CamUP.command"):
            content = zf.read(lf_script)
            assert b"\r" not in content, f"CR byte found in shell script {lf_script}"
            assert content.startswith(b"#!/bin/bash\n"), f"Unexpected shebang in {lf_script}"

        plist_data = plistlib.loads(zf.read(f"{root_name}/CamUP.app/Contents/Info.plist"))
        assert plist_data.get("CFBundleExecutable") == "CamUP", plist_data
        assert plist_data.get("CFBundleIconFile") == "camup.icns", plist_data
        assert plist_data.get("CFBundleIdentifier") == "com.eugmars825.camup", plist_data

        icns_bytes = zf.read(f"{root_name}/CamUP.app/Contents/Resources/camup.icns")
        assert icns_bytes[:4] == b"icns", f"Invalid ICNS header: {icns_bytes[:4]!r}"

        for bin_name in ("rclone", "instapi360", "uv"):
            bin_path = f"{root_name}/CamUP.app/Contents/Resources/bin/{bin_name}"
            verify_macho_arch(zf.read(bin_path), norm_arch, bin_path)

        license_text = zf.read(f"{root_name}/LICENSE").decode("utf-8")
        assert "MITNC-1.0" in license_text, "Top-level LICENSE missing MITNC-1.0"


def build_package(
    arch: str,
    version: str,
    out_dir: Path,
    bin_paths: dict[str, Path],
    root_dir: Path = ROOT_DIR,
    frontend_dist: Path = FRONTEND_DIST,
) -> tuple[Path, Path, str]:
    norm_arch = _normalize_arch(arch)
    tag = _normalize_tag(version)
    root_name = f"CamUP-{tag}-macos-{norm_arch}"
    zip_name = f"{root_name}.zip"
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = out_dir / zip_name
    sums_path = out_dir / f"SHA256SUMS-macos-{norm_arch}.txt"

    if not (frontend_dist / "index.html").is_file():
        raise FileNotFoundError(f"Missing frontend build output: {frontend_dist / 'index.html'}")

    for bin_name in ("rclone", "instapi360", "uv"):
        if bin_name not in bin_paths or not bin_paths[bin_name].is_file():
            raise FileNotFoundError(f"Missing macOS binary for {bin_name}")
        verify_macho_arch(bin_paths[bin_name].read_bytes(), norm_arch, f"{bin_name} ({norm_arch})")

    with tempfile.TemporaryDirectory() as icon_tmp:
        icns_file = ensure_mac_icon(Path(icon_tmp) / "camup.icns")
        icns_bytes = icns_file.read_bytes()
        if icns_bytes[:4] != b"icns":
            raise RuntimeError(f"ensure_mac_icon did not generate an ICNS file: {icns_file}")

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        app_root = f"{root_name}/CamUP.app/Contents"
        res_root = f"{app_root}/Resources"

        _write_zip_bytes(zf, f"{app_root}/Info.plist", build_info_plist(tag), 0o644)
        _write_zip_bytes(zf, f"{app_root}/MacOS/CamUP", build_launcher_script(tag), 0o755)
        _write_zip_bytes(zf, f"{res_root}/camup.icns", icns_bytes, 0o644)
        _write_zip_bytes(zf, f"{res_root}/camup_entry.py", (root_dir / "camup_entry.py").read_bytes(), 0o644)
        _write_zip_bytes(zf, f"{res_root}/main.py", build_crossmac_main_py(), 0o644)
        _write_zip_bytes(zf, f"{res_root}/requirements.txt", (root_dir / "requirements.txt").read_bytes(), 0o644)

        backend_dir = root_dir / "backend"
        for py_file in sorted(backend_dir.rglob("*.py")):
            if "__pycache__" in py_file.parts:
                continue
            rel = py_file.relative_to(backend_dir).as_posix()
            _write_zip_bytes(zf, f"{res_root}/backend/{rel}", py_file.read_bytes(), 0o644)

        for asset in sorted(frontend_dist.rglob("*")):
            if not asset.is_file():
                continue
            rel = asset.relative_to(frontend_dist).as_posix()
            _write_zip_bytes(zf, f"{res_root}/frontend/dist/{rel}", asset.read_bytes(), 0o644)

        for bin_name in ("rclone", "instapi360", "uv"):
            _write_zip_bytes(zf, f"{res_root}/bin/{bin_name}", bin_paths[bin_name].read_bytes(), 0o755)

        _write_zip_bytes(zf, f"{root_name}/Install_CamUP.command", build_install_command(), 0o755)
        _write_zip_bytes(zf, f"{root_name}/LICENSE", (root_dir / "LICENSE").read_bytes(), 0o644)
        _write_zip_bytes(zf, f"{root_name}/README.md", (root_dir / "README.md").read_bytes(), 0o644)

    audit_macos_zip(zip_path, root_name, norm_arch)

    digest = hashlib.sha256()
    with zip_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    hex_digest = digest.hexdigest()
    sums_path.write_text(f"{hex_digest}  {zip_name}\n", encoding="utf-8")
    size_mb = zip_path.stat().st_size / (1024 * 1024)
    print(f"Packaged {zip_path} ({size_mb:.2f} MB) SHA256={hex_digest}")
    return zip_path, sums_path, hex_digest


def main() -> int:
    parser = argparse.ArgumentParser(description="Package portable macOS CamUP.app release zips.")
    parser.add_argument("--version", default="v0.3.0")
    parser.add_argument("--arch", choices=["arm64", "x86_64", "both"], default="both")
    parser.add_argument("--out-dir", default=str(ROOT_DIR / "dist" / "release"))
    parser.add_argument("--bin-cache-dir", default="")
    args = parser.parse_args()

    out_dir = Path(args.out_dir).resolve()
    arches = ["arm64", "x86_64"] if args.arch == "both" else [args.arch]

    if args.bin_cache_dir:
        cache_dir = Path(args.bin_cache_dir).resolve()
        for arch in arches:
            bins = download_macos_binaries(arch, cache_dir=cache_dir)
            build_package(arch, args.version, out_dir, bins)
    else:
        with tempfile.TemporaryDirectory() as tmp_cache:
            cache_dir = Path(tmp_cache)
            for arch in arches:
                bins = download_macos_binaries(arch, cache_dir=cache_dir)
                build_package(arch, args.version, out_dir, bins)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
