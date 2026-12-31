"""Unit tests for portable macOS CamUP.app packaging and Mach-O validation."""

from __future__ import annotations

import plistlib
import re
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

import build_mac
from build_mac import _audit_app_macho, _format_sha256sums, _patch_info_plist
from scripts.package_macos_portable import (
    FAT_MAGIC_BE,
    MACHO_64_LE,
    audit_macos_zip,
    build_package,
    verify_macho_arch,
)
from scripts.prepare_universal2_wheels import is_macho_bytes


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

    def test_patch_info_plist_and_format_sha256sums(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app_bundle = Path(tmp) / "CamUP.app"
            contents = app_bundle / "Contents"
            contents.mkdir(parents=True)
            plist_path = contents / "Info.plist"
            with plist_path.open("wb") as fh:
                plistlib.dump({"CFBundleIdentifier": "com.eugmars825.camup"}, fh, fmt=plistlib.FMT_XML)

            updated = _patch_info_plist(app_bundle, "v0.3.0")
            self.assertEqual(updated["CFBundleShortVersionString"], "0.3.0")
            self.assertEqual(updated["CFBundleVersion"], "0.3.0")
            self.assertEqual(updated["CFBundleDisplayName"], "CamUP")
            self.assertEqual(updated["CFBundleName"], "CamUP")
            self.assertEqual(updated["LSMinimumSystemVersion"], "12.0")
            self.assertIs(updated["NSHighResolutionCapable"], True)

            with plist_path.open("rb") as fh:
                reloaded = plistlib.load(fh)
            self.assertEqual(reloaded["CFBundleIdentifier"], "com.eugmars825.camup")
            self.assertEqual(reloaded["CFBundleShortVersionString"], "0.3.0")
            self.assertEqual(reloaded["CFBundleVersion"], "0.3.0")
            self.assertIs(reloaded["NSHighResolutionCapable"], True)

            bumped = _patch_info_plist(app_bundle, "v0.4.0", build_number="1020")
            self.assertEqual(bumped["CFBundleShortVersionString"], "0.4.0")
            self.assertEqual(bumped["CFBundleVersion"], "1020")
            with plist_path.open("rb") as fh:
                reloaded_bumped = plistlib.load(fh)
            self.assertEqual(reloaded_bumped["CFBundleShortVersionString"], "0.4.0")
            self.assertEqual(reloaded_bumped["CFBundleVersion"], "1020")

        sums = _format_sha256sums([
            ("a" * 64, "CamUP-v0.3.0-macos-x86_64.dmg"),
            ("b" * 64, "CamUP-v0.3.0-macos-x86_64.zip"),
        ])
        self.assertEqual(
            sums,
            f"{'a' * 64}  CamUP-v0.3.0-macos-x86_64.dmg\n"
            f"{'b' * 64}  CamUP-v0.3.0-macos-x86_64.zip\n",
        )

    def test_is_macho_bytes(self) -> None:
        self.assertTrue(is_macho_bytes(_fake_macho64_le(0x0100000C)[:4]))
        self.assertTrue(is_macho_bytes(_fake_fat_be([0x01000007, 0x0100000C])[:4]))
        self.assertFalse(is_macho_bytes(b"MZ\x90\x00"))
        self.assertFalse(is_macho_bytes(b"abc"))

    def test_audit_app_macho_accepts_matching_and_rejects_mismatched(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for arch, cpu in (("arm64", 0x0100000C), ("x86_64", 0x01000007)):
                bundle = Path(tmp) / f"CamUP-{arch}.app"
                macos_dir = bundle / "Contents" / "MacOS"
                bin_dir = bundle / "Contents" / "Resources" / "bin"
                fw_dir = bundle / "Contents" / "Frameworks"
                macos_dir.mkdir(parents=True)
                bin_dir.mkdir(parents=True)
                fw_dir.mkdir(parents=True)
                (macos_dir / "CamUP").write_bytes(_fake_macho64_le(cpu))
                (bin_dir / "rclone").write_bytes(_fake_macho64_le(cpu))
                (bin_dir / "instapi360").write_bytes(_fake_macho64_le(cpu))
                (fw_dir / "ext.so").write_bytes(_fake_macho64_le(cpu))
                (fw_dir / "readme.txt").write_text("not macho", encoding="utf-8")

                self.assertEqual(_audit_app_macho(bundle, arch), 4)

            bad_bundle = Path(tmp) / "CamUP-arm64.app"
            (bad_bundle / "Contents" / "Frameworks" / "wrong.so").write_bytes(_fake_macho64_le(0x01000007))
            with self.assertRaises(ValueError):
                _audit_app_macho(bad_bundle, "arm64")

    def test_macos_release_workflow_avoids_pipefail_sigpipe(self) -> None:
        workflow_path = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "release-macos.yml"
        text = workflow_path.read_text(encoding="utf-8")
        forbidden = (
            (
                r"\|\s*head\b",
                "Avoid '| head' under 'set -euo pipefail' (SIGPIPE exit 141); use \"sed -n '1p'\" or print directly.",
            ),
            (
                r"\|\s*grep\b[^|\n]*\s-[A-Za-z]*[qm]",
                "Avoid '| grep -q/-m' under 'set -euo pipefail' (SIGPIPE exit 141); capture output first and use 'grep -Fx'.",
            ),
            (
                r"\|\s*sed\b[^|\n]*[0-9]*q\b",
                "Avoid early-quit '| sed ... q' under 'set -euo pipefail' (SIGPIPE exit 141); use \"sed -n '1p'\" to drain stdin.",
            ),
        )
        for pattern, message in forbidden:
            self.assertIsNone(re.search(pattern, text), message)
        self.assertGreaterEqual(text.count("--build-number"), 2)

    def test_macos_build_bundles_certifi(self) -> None:
        self.assertIn("certifi", build_mac.COLLECT_ALL)
        self.assertIn("certifi", build_mac.HIDDEN_IMPORTS)


if __name__ == "__main__":
    unittest.main()
