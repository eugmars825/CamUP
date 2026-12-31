"""Merge single-arch macOS wheels into universal2 wheels for cross-arch PyInstaller builds."""

from __future__ import annotations

import argparse
import importlib.metadata
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.package_macos_portable import (  # noqa: E402
    FAT_MAGIC_BE,
    FAT_MAGIC_LE,
    MACHO_64_BE,
    MACHO_64_LE,
    verify_macho_arch,
)

MACHO_MAGICS = {FAT_MAGIC_BE, FAT_MAGIC_LE, MACHO_64_BE, MACHO_64_LE}

DEFAULT_EXCLUDED_DISTS = {
    "delocate",
    "pip",
    "setuptools",
    "wheel",
    "pyinstaller",
    "pyinstaller-hooks-contrib",
    "altgraph",
    "macholib",
    "packaging",
    "httpx",
}

X86_64_PLATFORMS = [
    "macosx_15_0_x86_64",
    "macosx_14_0_x86_64",
    "macosx_13_0_x86_64",
    "macosx_12_0_x86_64",
    "macosx_11_0_x86_64",
    "macosx_10_15_x86_64",
    "macosx_10_13_x86_64",
    "macosx_10_12_x86_64",
    "macosx_10_9_x86_64",
]

ARM64_PLATFORMS = [
    "macosx_15_0_arm64",
    "macosx_14_0_arm64",
    "macosx_13_0_arm64",
    "macosx_12_0_arm64",
    "macosx_11_0_arm64",
]


def _normalize_dist_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def is_macho_bytes(header: bytes) -> bool:
    """Return True if the first 4 bytes match a 64-bit or fat Mach-O magic."""
    if len(header) < 4:
        return False
    magic_be = struct.unpack_from(">I", header, 0)[0]
    magic_le = struct.unpack_from("<I", header, 0)[0]
    return magic_be in MACHO_MAGICS or magic_le in MACHO_MAGICS


def find_distributions_missing_arch(
    target_arch: str = "arm64",
    exclude: set[str] | None = None,
) -> list[tuple[str, str, list[str]]]:
    """Scan installed distributions for Mach-O files lacking target_arch."""
    excluded = DEFAULT_EXCLUDED_DISTS if exclude is None else {_normalize_dist_name(d) for d in exclude}
    missing: list[tuple[str, str, list[str]]] = []
    seen: set[str] = set()

    for dist in importlib.metadata.distributions():
        raw_name = dist.metadata.get("Name") or ""
        if not raw_name:
            continue
        norm_name = _normalize_dist_name(raw_name)
        if norm_name in excluded or norm_name in seen:
            continue
        seen.add(norm_name)

        bad_files: list[str] = []
        for dist_file in dist.files or ():
            name_lower = dist_file.name.lower()
            if not (name_lower.endswith(".so") or name_lower.endswith(".dylib")):
                continue
            located = Path(dist_file.locate())
            if not located.is_file() or located.is_symlink():
                continue
            data = located.read_bytes()
            if not is_macho_bytes(data[:4]):
                continue
            try:
                verify_macho_arch(data, target_arch, str(dist_file))
            except ValueError:
                bad_files.append(str(dist_file))

        if bad_files:
            missing.append((raw_name, dist.version, bad_files))

    missing.sort(key=lambda item: _normalize_dist_name(item[0]))
    return missing


def _download_arch_wheel(name: str, version: str, dest_dir: Path, platforms: list[str]) -> Path:
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}"
    cp_tag = f"cp{sys.version_info.major}{sys.version_info.minor}"
    cmd = [
        sys.executable,
        "-m",
        "pip",
        "download",
        "--no-deps",
        "--only-binary=:all:",
        "--python-version",
        py_ver,
        "--implementation",
        "cp",
        "--abi",
        cp_tag,
    ]
    for plat in platforms:
        cmd.extend(["--platform", plat])
    cmd.extend(["-d", str(dest_dir), f"{name}=={version}"])

    proc = subprocess.run(cmd, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"Failed downloading wheel for {name}=={version} (exit {proc.returncode})")
    wheels = sorted(dest_dir.glob("*.whl"))
    if len(wheels) != 1:
        raise RuntimeError(f"Expected 1 downloaded wheel for {name}=={version}, got {len(wheels)}: {wheels}")
    return wheels[0]


def merge_and_reinstall_distribution(name: str, version: str) -> Path:
    """Download x86_64 and arm64 wheels for name==version, merge via delocate-merge, and reinstall."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        x64_dir = root / "x86_64"
        arm_dir = root / "arm64"
        merged_dir = root / "merged"
        x64_dir.mkdir()
        arm_dir.mkdir()
        merged_dir.mkdir()

        x64_whl = _download_arch_wheel(name, version, x64_dir, X86_64_PLATFORMS)
        arm_whl = _download_arch_wheel(name, version, arm_dir, ARM64_PLATFORMS)

        merge_cmd = [
            sys.executable,
            "-m",
            "delocate.cmd.delocate_merge",
            str(arm_whl),
            str(x64_whl),
            "-w",
            str(merged_dir),
        ]
        merge_proc = subprocess.run(merge_cmd, check=False)
        if merge_proc.returncode != 0:
            raise RuntimeError(f"delocate-merge failed for {name}=={version} (exit {merge_proc.returncode})")

        merged_wheels = sorted(merged_dir.glob("*.whl"))
        if len(merged_wheels) != 1:
            raise RuntimeError(f"Expected 1 merged wheel for {name}=={version}, got {merged_wheels}")
        merged_whl = merged_wheels[0]

        install_cmd = [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-deps",
            "--force-reinstall",
            str(merged_whl),
        ]
        inst_proc = subprocess.run(install_cmd, check=False)
        if inst_proc.returncode != 0:
            raise RuntimeError(f"pip reinstall failed for {merged_whl.name} (exit {inst_proc.returncode})")
        return merged_whl


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare universal2 wheels for cross-arch macOS builds.")
    parser.add_argument("--target-arch", default="arm64", choices=["arm64", "x86_64"])
    args = parser.parse_args()

    missing = find_distributions_missing_arch(args.target_arch)
    if not missing:
        print(f"All checked distributions already include {args.target_arch} slices.")
        return 0

    print(f"Distributions missing {args.target_arch}: {[(n, v, len(f)) for n, v, f in missing]}")
    for name, version, bad_files in missing:
        print(f"Merging {name}=={version} ({len(bad_files)} single-arch binaries)...")
        merged = merge_and_reinstall_distribution(name, version)
        print(f"Reinstalled universal2 wheel: {merged.name}")

    remaining = find_distributions_missing_arch(args.target_arch)
    if remaining:
        details = "; ".join(f"{n}=={v}: {files[:5]}" for n, v, files in remaining)
        raise RuntimeError(f"Distributions still missing {args.target_arch} slices after merge: {details}")

    print(f"Verified all checked distributions include {args.target_arch} slices.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
