"""Windows USB volume arrival/removal watcher with PnP MTP VID detection."""

from __future__ import annotations

import ctypes
import hashlib
import json
import plistlib
import re
import string
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

from .camera_detector import has_camera_media_root, scan_camera_source

WM_DEVICECHANGE = 0x0219
DBT_DEVICEARRIVAL = 0x8000
DBT_DEVICEREMOVECOMPLETE = 0x8004
DBT_DEVTYP_VOLUME = 0x00000002

DRIVE_REMOVABLE = 2
DRIVE_FIXED = 3

PNP_VENDORS = {
    "VID_2E1A": ("Insta360", "Switch camera USB mode to U-Disk / File Transfer Mode so a drive volume mounts."),
    "VID_2CA3": ("DJI_Action", "Tap File Transfer: USB on the camera screen so a drive volume mounts."),
    "VID_2672": ("GoPro", "Set USB Connection to MTP or insert the microSD card directly into a reader."),
    "VID_054C": ("Sony", "Set USB Connection Mode to Mass Storage on the Sony camera so a drive volume mounts."),
    "VID_04A9": ("Canon", "Insert the SD/CFexpress card into a reader (Canon cameras expose PTP by default)."),
    "VID_04B0": ("Nikon", "Set USB mode to Mass Storage or insert the SD/CFexpress card into a reader."),
    "VID_04CB": ("Fujifilm", "Set PC Connection Mode to USB Card Reader on the Fujifilm camera."),
}


class DEV_BROADCAST_HDR(ctypes.Structure):
    _fields_ = [
        ("dbch_size", ctypes.c_uint32),
        ("dbch_devicetype", ctypes.c_uint32),
        ("dbch_reserved", ctypes.c_uint32),
    ]


class DEV_BROADCAST_VOLUME(ctypes.Structure):
    _fields_ = [
        ("dbcv_size", ctypes.c_uint32),
        ("dbcv_devicetype", ctypes.c_uint32),
        ("dbcv_reserved", ctypes.c_uint32),
        ("dbcv_unitmask", ctypes.c_uint32),
        ("dbcv_flags", ctypes.c_uint16),
    ]


def _drive_letters_from_mask(mask: int) -> list[str]:
    letters: list[str] = []
    for idx, ch in enumerate(string.ascii_uppercase):
        if mask & (1 << idx):
            letters.append(f"{ch}:\\")
    return letters


@dataclass
class ConnectedDevice:
    drive_id: str
    root_path: str
    label: str
    volume_serial: str
    camera_type: str
    drive_type: str
    total_files: int
    total_bytes: int
    proxy_count: int
    paired_groups: int
    free_bytes: int | None
    total_disk_bytes: int | None
    mtp_only: bool = False
    guidance: str | None = None
    ignored: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_MAC_SYSTEM_VOLUMES = {
    "preboot",
    "vm",
    "update",
    "recovery",
    "macintosh hd",
    "macintosh hd - data",
}


def mac_drive_id(vol_path: Path) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", vol_path.name).strip("_").upper()
    if not cleaned:
        cleaned = hashlib.sha1(str(vol_path).encode("utf-8")).hexdigest()[:10].upper()
    return f"VOL_{cleaned[:24]}"


def _diskutil_info(vol_path: Path) -> dict[str, Any]:
    if sys.platform != "darwin":
        return {}
    try:
        proc = subprocess.run(
            ["diskutil", "info", "-plist", str(vol_path)],
            capture_output=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout:
            data = plistlib.loads(proc.stdout)
            return data if isinstance(data, dict) else {}
    except (OSError, subprocess.SubprocessError, plistlib.InvalidFileException):
        pass
    return {}


def _query_volume_info(root: str) -> tuple[str, str]:
    if sys.platform == "darwin":
        vol = Path(root)
        info = _diskutil_info(vol)
        name = str(info.get("VolumeName") or vol.name or root)
        uuid = str(info.get("VolumeUUID") or info.get("DiskUUID") or "").strip().upper()
        if not uuid:
            uuid = hashlib.sha1(root.encode("utf-8")).hexdigest()[:10].upper()
        return name, uuid
    if sys.platform != "win32":
        return root, "UNKNOWN"
    try:
        import win32api

        vol_name, vol_serial, _, _, _ = win32api.GetVolumeInformation(root)
        serial_hex = f"{int(vol_serial) & 0xFFFFFFFF:08X}"
        return (vol_name or root.rstrip("\\")), serial_hex
    except Exception:
        return root.rstrip("\\"), "UNKNOWN"


def _query_disk_space(root: str) -> tuple[int | None, int | None]:
    try:
        import shutil

        usage = shutil.disk_usage(root)
        return int(usage.free), int(usage.total)
    except OSError:
        return None, None


def _list_candidate_drives() -> list[tuple[str, str]]:
    if sys.platform == "darwin":
        volumes_root = Path("/Volumes")
        if not volumes_root.is_dir():
            return []
        candidates: list[tuple[str, str]] = []
        try:
            entries = sorted(volumes_root.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            return []
        for vol in entries:
            if vol.name.startswith(".") or vol.name.lower() in _MAC_SYSTEM_VOLUMES:
                continue
            try:
                if vol.resolve() == Path("/"):
                    continue
            except OSError:
                continue
            if not vol.is_dir():
                continue
            info = _diskutil_info(vol)
            bus = str(info.get("BusProtocol") or "")
            virt = str(info.get("VirtualOrPhysical") or "")
            if bus == "Disk Image" or virt == "Virtual":
                continue
            removable = bool(
                info.get("Removable")
                or info.get("RemovableMedia")
                or info.get("Ejectable")
                or (info.get("Internal") is False)
            )
            if removable:
                candidates.append((str(vol), "removable"))
            elif has_camera_media_root(vol):
                candidates.append((str(vol), "fixed_dcim"))
        return candidates

    if sys.platform != "win32":
        return []
    import win32file

    mask = win32file.GetLogicalDrives()
    candidates: list[tuple[str, str]] = []
    for root in _drive_letters_from_mask(mask):
        drive_type = win32file.GetDriveType(root)
        if drive_type == DRIVE_REMOVABLE:
            candidates.append((root, "removable"))
        elif drive_type == DRIVE_FIXED and root.upper() != "C:\\":
            # Include external USB SSDs/cameras that Windows classifies as DRIVE_FIXED.
            if has_camera_media_root(Path(root)):
                candidates.append((root, "fixed_dcim"))
    return candidates


def _scan_mac_usb_tree(items: list[Any], found: list[dict[str, str]]) -> None:
    for item in items:
        if not isinstance(item, dict):
            continue
        vid_raw = str(item.get("vendor_id") or "").lower()
        name = str(item.get("_name") or "USB Camera")
        for vid, (cam_type, guidance) in PNP_VENDORS.items():
            mac_vid = f"0x{vid.split('_')[1].lower()}"
            if mac_vid in vid_raw:
                found.append(
                    {
                        "vid": vid,
                        "camera_type": cam_type,
                        "name": name,
                        "guidance": guidance,
                    }
                )
                break
        children = item.get("_items")
        if isinstance(children, list):
            _scan_mac_usb_tree(children, found)


def _detect_mtp_pnp_devices() -> list[dict[str, str]]:
    if sys.platform == "darwin":
        found: list[dict[str, str]] = []
        try:
            proc = subprocess.run(
                ["system_profiler", "SPUSBDataType", "-json"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=6,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                payload = json.loads(proc.stdout)
                items = payload.get("SPUSBDataType")
                if isinstance(items, list):
                    _scan_mac_usb_tree(items, found)
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
            return []
        return found

    if sys.platform != "win32":
        return []
    found: list[dict[str, str]] = []
    try:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        try:
            wmi = win32com.client.GetObject("winmgmts:")
            vid_clauses = " OR ".join(f"DeviceID LIKE '%{vid}%'" for vid in PNP_VENDORS.keys())
            query = f"SELECT DeviceID, Name FROM Win32_PnPEntity WHERE {vid_clauses}"
            for item in wmi.ExecQuery(query):
                dev_id = str(getattr(item, "DeviceID", "") or "")
                name = str(getattr(item, "Name", "") or "USB Camera")
                for vid, (cam_type, guidance) in PNP_VENDORS.items():
                    if vid in dev_id.upper():
                        found.append(
                            {
                                "vid": vid,
                                "camera_type": cam_type,
                                "name": name,
                                "guidance": guidance,
                            }
                        )
                        break
        finally:
            pythoncom.CoUninitialize()
    except Exception:
        return []
    return found


class USBWatcher:
    """Listens for WM_DEVICECHANGE volume broadcasts and reconciles removable DCIM drives."""

    def __init__(
        self,
        get_settings: Callable[[], dict[str, Any]],
        on_camera_arrived: Callable[[ConnectedDevice], None] | None = None,
        on_camera_removed: Callable[[str], None] | None = None,
        on_devices_changed: Callable[[list[dict[str, Any]]], None] | None = None,
        is_drive_busy: Callable[[str], bool] | None = None,
        disabled: bool = False,
    ) -> None:
        self._get_settings = get_settings
        self._on_camera_arrived = on_camera_arrived
        self._on_camera_removed = on_camera_removed
        self._on_devices_changed = on_devices_changed
        self._is_drive_busy = is_drive_busy
        self._disabled = disabled

        self._lock = threading.RLock()
        self._devices: dict[str, ConnectedDevice] = {}
        self._mtp_devices: list[ConnectedDevice] = []
        self._stop_event = threading.Event()
        self._hwnd: int | None = None
        self._threads: list[threading.Thread] = []
        self._last_pnp_check = 0.0

    def start(self) -> None:
        if self._disabled or sys.platform not in {"win32", "darwin"}:
            return
        self.force_rescan(notify_arrivals=False)
        threads: list[threading.Thread] = []
        if sys.platform == "win32":
            msg_thread = threading.Thread(target=self._run_win32_window, daemon=True, name="camup-usb-win32")
            msg_thread.start()
            threads.append(msg_thread)
        poll_thread = threading.Thread(target=self._run_reconcile_loop, daemon=True, name="camup-usb-poll")
        poll_thread.start()
        threads.append(poll_thread)
        self._threads = threads

    def stop(self) -> None:
        self._stop_event.set()
        if self._hwnd and sys.platform == "win32":
            try:
                import win32con
                import win32gui

                win32gui.PostMessage(self._hwnd, win32con.WM_CLOSE, 0, 0)
            except Exception:
                pass

    def get_connected_devices(self) -> list[dict[str, Any]]:
        with self._lock:
            mounted = [d.to_dict() for d in self._devices.values()]
            mtp = [d.to_dict() for d in self._mtp_devices]
        return mounted + mtp

    def get_device(self, drive_id: str) -> ConnectedDevice | None:
        with self._lock:
            return self._devices.get(drive_id)

    def connected_count(self) -> int:
        with self._lock:
            return len(self._devices)

    def force_rescan(self, notify_arrivals: bool = True, skip_busy: bool = False) -> list[dict[str, Any]]:
        if self._disabled or sys.platform not in {"win32", "darwin"}:
            return self.get_connected_devices()

        settings = self._get_settings()
        include_proxies = bool(settings.get("include_proxies", True))
        include_raw = bool(settings.get("include_telemetry_raw", True))
        ignored = {str(v).upper() for v in settings.get("ignored_volumes", [])}
        custom_rules = settings.get("custom_camera_rules", [])

        candidates = _list_candidate_drives()
        seen_ids: set[str] = set()
        arrived: list[ConnectedDevice] = []
        removed_ids: list[str] = []
        changed = False

        for root, drive_type in candidates:
            drive_id = mac_drive_id(Path(root)) if sys.platform == "darwin" else root[0].upper()
            label, serial = _query_volume_info(root)
            if skip_busy and self._is_drive_busy and self._is_drive_busy(drive_id):
                with self._lock:
                    existing = self._devices.get(drive_id)
                if existing is not None and existing.volume_serial == serial:
                    seen_ids.add(drive_id)
                    continue
            scan = scan_camera_source(
                Path(root),
                volume_label=label,
                volume_serial=serial,
                include_proxies=include_proxies,
                include_telemetry_raw=include_raw,
                custom_rules=custom_rules,
            )
            if not scan.has_dcim:
                continue
            free_b, total_b = _query_disk_space(root)
            dev = ConnectedDevice(
                drive_id=drive_id,
                root_path=root,
                label=label,
                volume_serial=serial,
                camera_type=scan.camera_type,
                drive_type=drive_type,
                total_files=scan.total_files,
                total_bytes=scan.total_bytes,
                proxy_count=scan.proxy_count,
                paired_groups=scan.paired_groups,
                free_bytes=free_b,
                total_disk_bytes=total_b,
                ignored=(serial.upper() in ignored),
            )
            seen_ids.add(drive_id)
            with self._lock:
                prev = self._devices.get(drive_id)
                if prev is None:
                    self._devices[drive_id] = dev
                    arrived.append(dev)
                    changed = True
                elif prev.volume_serial != dev.volume_serial:
                    # Handle SD card swap inside an always-connected card reader.
                    removed_ids.append(drive_id)
                    self._devices[drive_id] = dev
                    arrived.append(dev)
                    changed = True
                elif prev != dev:
                    self._devices[drive_id] = dev
                    changed = True

        with self._lock:
            stale = [k for k in self._devices.keys() if k not in seen_ids]
            for k in stale:
                removed_ids.append(k)
                del self._devices[k]
                changed = True

        now = time.monotonic()
        if (now - self._last_pnp_check) >= 5.0 or notify_arrivals:
            self._last_pnp_check = now
            mounted_types = {d.camera_type for d in self._devices.values()}
            new_mtp: list[ConnectedDevice] = []
            for pnp in _detect_mtp_pnp_devices():
                if pnp["camera_type"] in mounted_types:
                    continue
                new_mtp.append(
                    ConnectedDevice(
                        drive_id=f"MTP_{pnp['vid']}",
                        root_path="",
                        label=pnp["name"],
                        volume_serial=pnp["vid"],
                        camera_type=pnp["camera_type"],
                        drive_type="usb_mtp",
                        total_files=0,
                        total_bytes=0,
                        proxy_count=0,
                        paired_groups=0,
                        free_bytes=None,
                        total_disk_bytes=None,
                        mtp_only=True,
                        guidance=pnp["guidance"],
                    )
                )
            with self._lock:
                if new_mtp != self._mtp_devices:
                    self._mtp_devices = new_mtp
                    changed = True

        for rem in removed_ids:
            if self._on_camera_removed:
                self._on_camera_removed(rem)

        if notify_arrivals:
            for dev in arrived:
                if self._on_camera_arrived and not dev.ignored:
                    self._on_camera_arrived(dev)

        if changed and self._on_devices_changed:
            self._on_devices_changed(self.get_connected_devices())

        return self.get_connected_devices()

    def _run_reconcile_loop(self) -> None:
        while not self._stop_event.wait(2.5):
            try:
                self.force_rescan(notify_arrivals=True, skip_busy=True)
            except Exception:
                continue

    def _handle_volume_broadcast(self, wparam: int, lparam: int) -> None:
        if lparam == 0:
            return
        try:
            hdr = DEV_BROADCAST_HDR.from_address(lparam)
            if hdr.dbch_devicetype != DBT_DEVTYP_VOLUME:
                return
            vol = DEV_BROADCAST_VOLUME.from_address(lparam)
            drives = _drive_letters_from_mask(vol.dbcv_unitmask)
        except Exception:
            drives = []

        if wparam == DBT_DEVICEARRIVAL and drives:
            # Delay briefly so exFAT camera volumes settle before scanning DCIM/.
            def _delayed_scan() -> None:
                time.sleep(1.5)
                if not self._stop_event.is_set():
                    self.force_rescan(notify_arrivals=True)

            threading.Thread(target=_delayed_scan, daemon=True, name="camup-usb-settle").start()
        elif wparam == DBT_DEVICEREMOVECOMPLETE:
            self.force_rescan(notify_arrivals=False)

    def _run_win32_window(self) -> None:
        import win32api
        import win32con
        import win32gui

        class_name = f"CamUPUsbWatcher_{id(self)}"

        def _wndproc(hwnd: int, msg: int, wparam: int, lparam: int) -> int:
            if msg == WM_DEVICECHANGE:
                self._handle_volume_broadcast(wparam, lparam)
                return 1
            if msg == win32con.WM_CLOSE:
                win32gui.DestroyWindow(hwnd)
                return 0
            if msg == win32con.WM_DESTROY:
                win32gui.PostQuitMessage(0)
                return 0
            return win32gui.DefWindowProc(hwnd, msg, wparam, lparam)

        wc = win32gui.WNDCLASS()
        wc.hInstance = win32api.GetModuleHandle(None)
        wc.lpszClassName = class_name
        wc.lpfnWndProc = _wndproc
        win32gui.RegisterClass(wc)

        # Must be a top-level hidden window (parent=0); HWND_MESSAGE skips WM_DEVICECHANGE broadcasts.
        self._hwnd = win32gui.CreateWindow(
            class_name,
            "CamUP USB Watcher",
            win32con.WS_OVERLAPPED,
            0,
            0,
            0,
            0,
            0,
            0,
            wc.hInstance,
            None,
        )
        win32gui.PumpMessages()
