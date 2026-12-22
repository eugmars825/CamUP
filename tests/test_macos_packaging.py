"""Unit tests for portable macOS CamUP.app packaging and Mach-O validation."""

from __future__ import annotations

import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

from scripts.package_macos_portable import (
    FAT_MAGIC_BE,
    MACHO_64_LE,
    audit_macos_zip,
    build_package,
    verify_macho_arch,
)


def _fake_macho64_le(cputype: int) -> bytes:
    return struct.pack("<IIIIIIII", MACHO_64_LE, cputype, 0, 2, 0, 0, 0, 0) + b"\x00" * 64


def _fake_fat_be(cputypes: list[int]) -> bytes:
    header = struct.pack(">II", FAT_MAGIC_BE, len(cputypes))
    entries = b"".join(struct.pack(">IIIII", cpu, 0, 0, 0, 0) for cpu in cputypes)
    return header + entries + b"\x00" * 64


class MacOSPackagingTests(unittest.TestCase):
    def test_verify_macho_arch_accepts_matching_and_rejects_mismatched(self) -> None:
        arm64_bin = _fake_macho64_le(0x0100000C)
        x64_bin = _fake_macho64_le(0x01000007)
        fat_bin = _fake_fat_be([0x01000007, 0x0100000C])

        verify_macho_arch(arm64_bin, "arm64", "arm64_bin")
        verify_macho_arch(x64_bin, "x86_64", "x64_bin")
        verify_macho_arch(fat_bin, "arm64", "fat_bin")
        verify_macho_arch(fat_bin, "x86_64", "fat_bin")

        with self.assertRaises(ValueError):
            verify_macho_arch(arm64_bin, "x86_64", "arm64_bin")
        with self.assertRaises(ValueError):
            verify_macho_arch(x64_bin, "arm64", "x64_bin")
        with self.assertRaises(ValueError):
            verify_macho_arch(b"MZ\x90\x00not-macho-data", "arm64", "pe_bin")
        with self.assertRaises(ValueError):
            verify_macho_arch(b"abc", "arm64", "short_bin")

    def test_build_and_audit_synthetic_arm64_and_x86_64_packages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            frontend_dist = root / "frontend_dist"
            (frontend_dist / "assets").mkdir(parents=True)
            (frontend_dist / "index.html").write_text("<html><body>CamUP</body></html>", encoding="utf-8")
            (frontend_dist / "assets" / "app.js").write_text("console.log('ok');", encoding="utf-8")

            out_dir = root / "out"
            repo_root = Path(__file__).resolve().parent.parent

            for arch, cpu in (("arm64", 0x0100000C), ("x86_64", 0x01000007)):
                bin_dir = root / f"bins_{arch}"
                bin_dir.mkdir(parents=True)
                bins = {}
                for name in ("rclone", "instapi360", "uv"):
                    p = bin_dir / name
                    p.write_bytes(_fake_macho64_le(cpu))
                    bins[name] = p

                zip_path, sums_path, hex_digest = build_package(
                    arch=arch,
                    version="v0.2.0",
                    out_dir=out_dir,
                    bin_paths=bins,
                    root_dir=repo_root,
                    frontend_dist=frontend_dist,
                )
                self.assertTrue(zip_path.is_file())
                self.assertTrue(sums_path.is_file())
                sums_text = sums_path.read_text(encoding="utf-8")
                self.assertEqual(sums_text, f"{hex_digest}  CamUP-v0.2.0-macos-{arch}.zip\n")
                audit_macos_zip(zip_path, f"CamUP-v0.2.0-macos-{arch}", arch)

                with zipfile.ZipFile(zip_path, "r") as zf:
                    launcher = zf.read(f"CamUP-v0.2.0-macos-{arch}/CamUP.app/Contents/MacOS/CamUP")
                    self.assertIn(b'APP_VERSION="0.2.0"', launcher)
                    self.assertNotIn(b"\r", launcher)
                    installer = zf.read(f"CamUP-v0.2.0-macos-{arch}/Install_CamUP.command")
                    self.assertNotIn(b"\r", installer)
                    self.assertIn(b"xattr -cr", installer)


if __name__ == "__main__":
    unittest.main()
