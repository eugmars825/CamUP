"""Build, sign, smoke-test, and package the macOS CamUP.app bundle via PyInstaller."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

from backend.tray import ensure_mac_icon

ROOT_DIR = Path(__file__).resolve().parent
FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"
BIN_DIR = ROOT_DIR / "bin"
ASSETS_DIR = ROOT_DIR / "build_assets"
APP_BUNDLE = ROOT_DIR / "dist" / "CamUP.app"

COLLECT_ALL = ["webview"]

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
    "backend.desktop",
    "backend.preview_service",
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
    parser.add_argument("--version", default="v0.3.0")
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

    # Ad-hoc sign the full .app bundle so macOS accepts the modified Resources/bin executables.
    sign = subprocess.run(
        ["codesign", "--force", "--deep", "--sign", "-", str(APP_BUNDLE)],
        check=False,
    )
    if sign.returncode != 0:
        raise RuntimeError(f"codesign failed with exit code {sign.returncode}")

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

    h = hashlib.sha256()
    with zip_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    digest = h.hexdigest()
    sums_path.write_text(f"{digest}  {zip_name}\n", encoding="utf-8")
    size_mb = zip_path.stat().st_size / (1024 * 1024)
    print(f"Built macOS release archive: {zip_path} ({size_mb:.2f} MB)")
    print(f"SHA256: {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
