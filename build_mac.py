"""Build, sign, smoke-test, and package the macOS CamUP.app bundle via PyInstaller."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import plistlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

from backend.tray import ensure_mac_icon
from scripts.package_macos_portable import (
    FAT_MAGIC_BE,
    FAT_MAGIC_LE,
    MACHO_64_BE,
    MACHO_64_LE,
    verify_macho_arch,
)

MACHO_MAGICS = {FAT_MAGIC_BE, FAT_MAGIC_LE, MACHO_64_BE, MACHO_64_LE}

ROOT_DIR = Path(__file__).resolve().parent
FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"
BIN_DIR = ROOT_DIR / "bin"
ASSETS_DIR = ROOT_DIR / "build_assets"
APP_BUNDLE = ROOT_DIR / "dist" / "CamUP.app"

COLLECT_ALL = ["webview", "certifi"]

HIDDEN_IMPORTS = [
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "PIL.Image",
    "PIL.ImageDraw",
    "PIL.ImageOps",
    "PIL.IcnsImagePlugin",
    "webview",
    "webview.platforms.cocoa",
    "objc",
    "Foundation",
    "AppKit",
    "WebKit",
    "PyObjCTools",
    "PyObjCTools.AppHelper",
    "backend.desktop",
    "backend.preview_service",
    "certifi",
]


def _normalize_arch(raw: str) -> str:
    val = raw.strip().lower()
    if val in {"arm64", "aarch64"}:
        return "arm64"
    if val in {"x86_64", "amd64", "x64"}:
        return "x86_64"
    return val


def _smoke_test_bundle(exe_path: Path) -> None:
    port = 18779
    base_url = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ)
        env["CAMUP_DATA_DIR"] = str(Path(tmp) / "data")
        env["CAMUP_DISABLE_USB_WATCHER"] = "1"
        env["CAMUP_PORT"] = str(port)
        proc = subprocess.Popen(
            [str(exe_path), "--mode", "server", "--host", "127.0.0.1", "--port", str(port)],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            deadline = time.monotonic() + 25.0
            last_err: Exception | None = None
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    out, err = proc.communicate(timeout=2)
                    raise RuntimeError(
                        f"CamUP.app exited early (code {proc.returncode}): "
                        f"{err.decode('utf-8', errors='replace') or out.decode('utf-8', errors='replace')}"
                    )
                try:
                    with urllib.request.urlopen(f"{base_url}/api/health", timeout=2) as resp:
                        if resp.status == 200:
                            health = json.loads(resp.read().decode("utf-8"))
                            assert health.get("status") == "ok", health
                            assert health.get("db_ok") is True, health
                            assert health.get("rclone_available") is True, health
                            assert health.get("instapi360_available") is True, health
                            print(f"Smoke test OK: {json.dumps(health)}")
                            return
                except Exception as exc:
                    last_err = exc
                    time.sleep(0.25)
            raise RuntimeError(f"CamUP.app health check timed out: {last_err}")
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)


def _patch_info_plist(
    app_bundle: Path,
    version_tag: str,
    build_number: str | None = None,
) -> dict[str, object]:
    plist_path = app_bundle / "Contents" / "Info.plist"
    with plist_path.open("rb") as fh:
        data = plistlib.load(fh)
    short_ver = version_tag.lstrip("v").strip() or "0.0.0"
    bundle_ver = (build_number or "").strip() or short_ver
    data["CFBundleShortVersionString"] = short_ver
    data["CFBundleVersion"] = bundle_ver
    data["CFBundleDisplayName"] = "CamUP"
    data["CFBundleName"] = "CamUP"
    data["LSMinimumSystemVersion"] = "12.0"
    data["NSHighResolutionCapable"] = True
    with plist_path.open("wb") as fh:
        plistlib.dump(data, fh, fmt=plistlib.FMT_XML)
    return data


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _format_sha256sums(entries: list[tuple[str, str]]) -> str:
    return "".join(f"{digest}  {filename}\n" for digest, filename in entries)


def _create_dmg(app_bundle: Path, dmg_path: Path, root_dir: Path, vol_name: str = "CamUP") -> None:
    if dmg_path.exists():
        dmg_path.unlink()
    with tempfile.TemporaryDirectory() as stage_tmp:
        stage_dir = Path(stage_tmp)
        shutil.copytree(app_bundle, stage_dir / "CamUP.app", symlinks=True)
        os.symlink("/Applications", stage_dir / "Applications")
        shutil.copy2(root_dir / "LICENSE", stage_dir / "LICENSE")
        shutil.copy2(root_dir / "README.md", stage_dir / "README.md")

        cmd = [
            "hdiutil",
            "create",
            "-volname",
            vol_name,
            "-srcfolder",
            str(stage_dir),
            "-ov",
            "-format",
            "UDZO",
            "-imagekey",
            "zlib-level=9",
            str(dmg_path),
        ]
        last_err = ""
        for attempt in range(1, 4):
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if proc.returncode == 0 and dmg_path.is_file() and dmg_path.stat().st_size > 0:
                return
            last_err = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
            if attempt < 3:
                print(f"hdiutil create attempt {attempt} failed ({last_err}); retrying in 3s...")
                time.sleep(3)
        raise RuntimeError(f"hdiutil create failed after 3 attempts: {last_err}")


def _audit_dmg(dmg_path: Path) -> None:
    assert dmg_path.is_file() and dmg_path.stat().st_size > 0, f"Missing or empty DMG: {dmg_path}"
    verify = subprocess.run(
        ["hdiutil", "verify", str(dmg_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if verify.returncode != 0:
        raise RuntimeError(
            f"hdiutil verify failed for {dmg_path}: "
            f"{(verify.stderr or verify.stdout or f'exit code {verify.returncode}').strip()}"
        )

    bad_dir_names = {"data", "staging", "previews", "webview2"}
    bad_file_names = {"camup.db"}
    bad_suffixes = (".log", ".db-wal", ".db-shm")

    with tempfile.TemporaryDirectory() as mnt_tmp:
        mnt = Path(mnt_tmp)
        attach = subprocess.run(
            ["hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", str(mnt), str(dmg_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if attach.returncode != 0:
            raise RuntimeError(
                f"hdiutil attach failed for {dmg_path}: "
                f"{(attach.stderr or attach.stdout or f'exit code {attach.returncode}').strip()}"
            )
        try:
            assert (mnt / "CamUP.app" / "Contents" / "MacOS" / "CamUP").is_file(), "Missing CamUP executable in DMG"
            assert (mnt / "CamUP.app" / "Contents" / "Resources" / "bin" / "rclone").is_file(), "Missing rclone in DMG"
            assert (
                mnt / "CamUP.app" / "Contents" / "Resources" / "bin" / "instapi360"
            ).is_file(), "Missing instapi360 in DMG"
            apps_link = mnt / "Applications"
            assert apps_link.is_symlink() and os.readlink(apps_link) == "/Applications", (
                "Missing or invalid /Applications symlink in DMG"
            )
            license_text = (mnt / "LICENSE").read_text(encoding="utf-8")
            assert "MITNC-1.0" in license_text, "LICENSE in DMG missing MITNC-1.0"

            bad_hits: list[str] = []
            for walk_root, dir_names, file_names in os.walk(mnt / "CamUP.app"):
                rel_root = Path(walk_root).relative_to(mnt)
                for dname in dir_names:
                    if dname.lower() in bad_dir_names:
                        bad_hits.append(str(rel_root / dname))
                for fname in file_names:
                    lower = fname.lower()
                    if lower in bad_file_names or lower.endswith(bad_suffixes):
                        bad_hits.append(str(rel_root / fname))
            assert not bad_hits, f"Disallowed runtime artifacts found in DMG: {bad_hits[:10]}"
        finally:
            detach = subprocess.run(
                ["hdiutil", "detach", str(mnt), "-force"],
                capture_output=True,
                text=True,
                check=False,
            )
            if detach.returncode != 0:
                time.sleep(2)
                subprocess.run(["hdiutil", "detach", str(mnt), "-force"], check=False)


def _is_macho_file(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            header = fh.read(4)
    except OSError:
        return False
    if len(header) < 4:
        return False
    magic_be = struct.unpack_from(">I", header, 0)[0]
    magic_le = struct.unpack_from("<I", header, 0)[0]
    return magic_be in MACHO_MAGICS or magic_le in MACHO_MAGICS


def _audit_app_macho(app_bundle: Path, arch: str) -> int:
    contents = app_bundle / "Contents"
    required = {
        "Contents/MacOS/CamUP",
        "Contents/Resources/bin/rclone",
        "Contents/Resources/bin/instapi360",
    }
    checked = 0
    seen_required: set[str] = set()
    for path in sorted(contents.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        if not _is_macho_file(path):
            continue
        rel = path.relative_to(app_bundle).as_posix()
        verify_macho_arch(path.read_bytes(), arch, rel)
        checked += 1
        if rel in required:
            seen_required.add(rel)

    missing_req = sorted(required - seen_required)
    if missing_req:
        raise RuntimeError(f"Required Mach-O binaries missing or unchecked for {arch}: {missing_req}")
    if checked < 3:
        raise RuntimeError(f"Expected at least 3 Mach-O binaries in {app_bundle}, verified {checked}")
    print(f"Verified {checked} Mach-O binaries in CamUP.app for {arch}")
    return checked


def _audit_zip(zip_path: Path, root_name: str) -> None:
    bad_re = re.compile(
        r"(^[^/]+/(data|staging|previews|webview2|_staging)/"
        r"|CamUP\.app/Contents/(MacOS|Resources)/(data|staging|previews|webview2)/"
        r"|/(camup\.db|transfer_manifest\.csv)$"
        r"|\.(db-wal|db-shm|log|dng|insv|lrv|lrf)$)",
        re.IGNORECASE,
    )
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = zf.namelist()
        assert f"{root_name}/CamUP.app/Contents/MacOS/CamUP" in names, "Missing CamUP executable in zip"
        assert f"{root_name}/CamUP.app/Contents/Resources/bin/rclone" in names, "Missing rclone in zip"
        assert f"{root_name}/CamUP.app/Contents/Resources/bin/instapi360" in names, "Missing instapi360 in zip"
        bad = [n for n in names if bad_re.search(n)]
        assert not bad, f"Disallowed files found in zip: {bad[:10]}"
        top_license = f"{root_name}/LICENSE"
        assert top_license in names, "Missing LICENSE in zip"
        assert "MITNC-1.0" in zf.read(top_license).decode("utf-8"), "LICENSE missing MITNC-1.0"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build macOS CamUP.app bundle and release zip.")
    parser.add_argument("--version", default="v0.4.0")
    parser.add_argument("--build-number", default=os.environ.get("CAMUP_BUILD_NUMBER", ""))
    parser.add_argument("--arch", default=_normalize_arch(platform.machine()))
    parser.add_argument("--out-dir", default=str(ROOT_DIR / "dist" / "release"))
    parser.add_argument("--skip-smoke-test", action="store_true")
    args = parser.parse_args()

    arch = _normalize_arch(args.arch)
    tag = args.version if args.version.startswith("v") else f"v{args.version}"
    out_dir = Path(args.out_dir).resolve()

    for required in (
        FRONTEND_DIST / "index.html",
        BIN_DIR / "rclone",
        BIN_DIR / "instapi360",
    ):
        if not required.is_file():
            raise FileNotFoundError(f"Missing required build input: {required}")

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    icon_target = ASSETS_DIR / "camup.icns"
    if icon_target.exists():
        icon_target.unlink()
    icon_path = ensure_mac_icon(icon_target)

    if APP_BUNDLE.exists():
        shutil.rmtree(APP_BUNDLE)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--target-arch",
        arch,
        "--name",
        "CamUP",
        "--osx-bundle-identifier",
        "com.eugmars825.camup",
        "--icon",
        str(icon_path),
        "--add-data",
        f"{FRONTEND_DIST}:frontend/dist",
    ]
    for pkg in COLLECT_ALL:
        cmd.extend(["--collect-all", pkg])
    for mod in HIDDEN_IMPORTS:
        cmd.extend(["--hidden-import", mod])
    cmd.append(str(ROOT_DIR / "camup_entry.py"))

    proc = subprocess.run(cmd, cwd=str(ROOT_DIR), check=False)
    if proc.returncode != 0:
        return proc.returncode

    res_bin = APP_BUNDLE / "Contents" / "Resources" / "bin"
    res_bin.mkdir(parents=True, exist_ok=True)
    for binary in ("rclone", "instapi360"):
        dst = res_bin / binary
        shutil.copy2(BIN_DIR / binary, dst)
        dst.chmod(0o755)
        helper_sign = subprocess.run(
            ["codesign", "--force", "--sign", "-", str(dst)],
            check=False,
        )
        if helper_sign.returncode != 0:
            raise RuntimeError(f"codesign failed for {binary} with exit code {helper_sign.returncode}")

    _patch_info_plist(APP_BUNDLE, tag, build_number=args.build_number or None)

    # Ad-hoc sign the full .app bundle so macOS accepts the modified Resources/bin executables.
    sign = subprocess.run(
        ["codesign", "--force", "--deep", "--sign", "-", str(APP_BUNDLE)],
        check=False,
    )
    if sign.returncode != 0:
        raise RuntimeError(f"codesign failed with exit code {sign.returncode}")

    verify_sign = subprocess.run(
        ["codesign", "--verify", "--deep", "--strict", str(APP_BUNDLE)],
        check=False,
    )
    if verify_sign.returncode != 0:
        raise RuntimeError(f"codesign verify failed with exit code {verify_sign.returncode}")

    _audit_app_macho(APP_BUNDLE, arch)

    exe_path = APP_BUNDLE / "Contents" / "MacOS" / "CamUP"
    if not exe_path.is_file():
        raise RuntimeError(f"Expected macOS executable not found: {exe_path}")

    if not args.skip_smoke_test:
        _smoke_test_bundle(exe_path)

    out_dir.mkdir(parents=True, exist_ok=True)
    zip_name = f"CamUP-{tag}-macos-{arch}.zip"
    zip_path = out_dir / zip_name
    sums_path = out_dir / f"SHA256SUMS-macos-{arch}.txt"
    if zip_path.exists():
        zip_path.unlink()

    with tempfile.TemporaryDirectory() as stage_tmp:
        stage_root = Path(stage_tmp) / f"CamUP-{tag}-macos-{arch}"
        stage_root.mkdir(parents=True, exist_ok=True)
        shutil.copytree(APP_BUNDLE, stage_root / "CamUP.app", symlinks=True)
        shutil.copy2(ROOT_DIR / "LICENSE", stage_root / "LICENSE")
        shutil.copy2(ROOT_DIR / "README.md", stage_root / "README.md")

        ditto = subprocess.run(
            ["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(stage_root), str(zip_path)],
            check=False,
        )
        if ditto.returncode != 0:
            raise RuntimeError(f"ditto zip creation failed with exit code {ditto.returncode}")

    _audit_zip(zip_path, stage_root.name)

    dmg_name = f"CamUP-{tag}-macos-{arch}.dmg"
    dmg_path = out_dir / dmg_name
    _create_dmg(APP_BUNDLE, dmg_path, ROOT_DIR, vol_name="CamUP")
    _audit_dmg(dmg_path)

    dmg_digest = _sha256_file(dmg_path)
    zip_digest = _sha256_file(zip_path)
    sums_path.write_text(
        _format_sha256sums([(dmg_digest, dmg_name), (zip_digest, zip_name)]),
        encoding="utf-8",
    )
    dmg_mb = dmg_path.stat().st_size / (1024 * 1024)
    zip_mb = zip_path.stat().st_size / (1024 * 1024)
    print(f"Built macOS DMG installer: {dmg_path} ({dmg_mb:.2f} MB)")
    print(f"SHA256 (DMG): {dmg_digest}")
    print(f"Built macOS release archive: {zip_path} ({zip_mb:.2f} MB)")
    print(f"SHA256 (ZIP): {zip_digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
