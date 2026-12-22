"""Native Windows system tray icon and context menu built with pywin32."""

from __future__ import annotations

import sys
import threading
import webbrowser
from pathlib import Path
from typing import Any, Callable

from .autostart import get_autostart_status, set_autostart
from .config import get_icon_path

WM_TRAY_CALLBACK = 0x0400 + 20
NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
NIF_INFO = 0x00000010
NIIF_INFO = 0x00000001

ID_OPEN = 1001
ID_SCAN = 1002
ID_TOGGLE_AUTO = 1003
ID_TOGGLE_STARTUP = 1004
ID_QUIT = 1005


def ensure_tray_icon(icon_path: Path | None = None) -> Path:
    path = icon_path or get_icon_path()
    if path.is_file():
        return path
    from PIL import Image, ImageDraw

    size = 256
    img = Image.new("RGBA", (size, size), (19, 18, 16, 255))
    draw = ImageDraw.Draw(img)
    bracket = (243, 239, 232, 255)
    accent = (224, 122, 46, 255)
    # Minimal viewfinder corner brackets framing an amber aperture dot.
    pad = 24
    t = 20
    arm = 64
    draw.rectangle([pad, pad, pad + arm, pad + t], fill=bracket)
    draw.rectangle([pad, pad, pad + t, pad + arm], fill=bracket)
    draw.rectangle([size - pad - arm, pad, size - pad, pad + t], fill=bracket)
    draw.rectangle([size - pad - t, pad, size - pad, pad + arm], fill=bracket)
    draw.rectangle([pad, size - pad - t, pad + arm, size - pad], fill=bracket)
    draw.rectangle([pad, size - pad - arm, pad + t, size - pad], fill=bracket)
    draw.rectangle([size - pad - arm, size - pad - t, size - pad, size - pad], fill=bracket)
    draw.rectangle([size - pad - t, size - pad - arm, size - pad, size - pad], fill=bracket)
    draw.ellipse([80, 80, 176, 176], fill=accent)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(
        path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    return path


def ensure_mac_icon(icon_path: Path) -> Path:
    if icon_path.is_file():
        return icon_path
    from PIL import Image, ImageDraw

    size = 512
    img = Image.new("RGBA", (size, size), (19, 18, 16, 255))
    draw = ImageDraw.Draw(img)
    bracket = (243, 239, 232, 255)
    accent = (224, 122, 46, 255)
    pad = 48
    t = 40
    arm = 128
    draw.rectangle([pad, pad, pad + arm, pad + t], fill=bracket)
    draw.rectangle([pad, pad, pad + t, pad + arm], fill=bracket)
    draw.rectangle([size - pad - arm, pad, size - pad, pad + t], fill=bracket)
    draw.rectangle([size - pad - t, pad, size - pad, pad + arm], fill=bracket)
    draw.rectangle([pad, size - pad - t, pad + arm, size - pad], fill=bracket)
    draw.rectangle([pad, size - pad - arm, pad + t, size - pad], fill=bracket)
    draw.rectangle([size - pad - arm, size - pad - t, size - pad, size - pad], fill=bracket)
    draw.rectangle([size - pad - t, size - pad - arm, size - pad, size - pad], fill=bracket)
    draw.ellipse([160, 160, 352, 352], fill=accent)
    icon_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        img.save(icon_path, format="ICNS")
    except Exception:
        img.save(icon_path.with_suffix(".png"), format="PNG")
        return icon_path.with_suffix(".png")
    return icon_path


class TrayController:
    """Runs a quiet Windows Shell_NotifyIcon loop on a background thread."""

    def __init__(
        self,
        url: str,
        on_scan: Callable[[], Any],
        get_auto_enabled: Callable[[], bool],
        set_auto_enabled: Callable[[bool], Any],
        on_quit: Callable[[], None],
        on_open: Callable[[], None] | None = None,
        get_active_job_count: Callable[[], int] | None = None,
    ) -> None:
        self.url = url
        self.on_scan = on_scan
        self.get_auto_enabled = get_auto_enabled
        self.set_auto_enabled = set_auto_enabled
        self.on_quit = on_quit
        self.on_open = on_open
        self.get_active_job_count = get_active_job_count
        self._hwnd: int | None = None
        self._hicon: int | None = None

    def _open_ui(self) -> None:
        if self.on_open:
            self.on_open()
        else:
            webbrowser.open(self.url)

    def stop(self) -> None:
        if sys.platform != "win32" or not self._hwnd:
            return
        try:
            import win32con
            import win32gui

            win32gui.PostMessage(self._hwnd, win32con.WM_CLOSE, 0, 0)
        except Exception:
            pass

    def show_notification(self, title: str, message: str) -> None:
        if sys.platform != "win32" or not self._hwnd or not self._hicon:
            return
        try:
            import win32gui

            nid = (
                self._hwnd,
                0,
                NIF_INFO | NIF_ICON | NIF_TIP,
                WM_TRAY_CALLBACK,
                self._hicon,
                "CamUP Media Backup",
                message[:250],
                200,
                title[:60],
                NIIF_INFO,
            )
            win32gui.Shell_NotifyIcon(NIM_MODIFY, nid)
        except Exception:
            pass

    def run_blocking(self) -> None:
        if sys.platform != "win32":
            return
        import win32api
        import win32con
        import win32gui

        icon_path = ensure_tray_icon()
        class_name = f"CamUPTray_{id(self)}"

        def _show_menu(hwnd: int) -> None:
            menu = win32gui.CreatePopupMenu()
            try:
                auto_on = self.get_auto_enabled()
                startup_on = bool(get_autostart_status().get("enabled", False))
                win32gui.AppendMenu(menu, win32con.MF_STRING, ID_OPEN, "Open CamUP Console")
                win32gui.AppendMenu(menu, win32con.MF_STRING, ID_SCAN, "Scan Connected Cameras")
                win32gui.AppendMenu(menu, win32con.MF_SEPARATOR, 0, "")
                win32gui.AppendMenu(
                    menu,
                    win32con.MF_STRING | (win32con.MF_CHECKED if auto_on else win32con.MF_UNCHECKED),
                    ID_TOGGLE_AUTO,
                    "Auto-Backup on USB Plug-in",
                )
                win32gui.AppendMenu(
                    menu,
                    win32con.MF_STRING | (win32con.MF_CHECKED if startup_on else win32con.MF_UNCHECKED),
                    ID_TOGGLE_STARTUP,
                    "Start with Windows",
                )
                win32gui.AppendMenu(menu, win32con.MF_SEPARATOR, 0, "")
                win32gui.AppendMenu(menu, win32con.MF_STRING, ID_QUIT, "Quit CamUP")
                pos = win32gui.GetCursorPos()
                win32gui.SetForegroundWindow(hwnd)
                win32gui.TrackPopupMenu(
                    menu,
                    win32con.TPM_LEFTALIGN | win32con.TPM_BOTTOMALIGN,
                    pos[0],
                    pos[1],
                    0,
                    hwnd,
                    None,
                )
                win32gui.PostMessage(hwnd, win32con.WM_NULL, 0, 0)
            finally:
                win32gui.DestroyMenu(menu)

        def _wndproc(hwnd: int, msg: int, wparam: int, lparam: int) -> int:
            if msg == WM_TRAY_CALLBACK:
                if lparam == win32con.WM_LBUTTONUP:
                    self._open_ui()
                elif lparam == win32con.WM_RBUTTONUP:
                    _show_menu(hwnd)
                return 0
            if msg == win32con.WM_COMMAND:
                cmd_id = win32api.LOWORD(wparam)
                if cmd_id == ID_OPEN:
                    self._open_ui()
                elif cmd_id == ID_SCAN:
                    threading.Thread(target=self.on_scan, daemon=True).start()
                elif cmd_id == ID_TOGGLE_AUTO:
                    self.set_auto_enabled(not self.get_auto_enabled())
                elif cmd_id == ID_TOGGLE_STARTUP:
                    cur = bool(get_autostart_status().get("enabled", False))
                    set_autostart(not cur)
                elif cmd_id == ID_QUIT:
                    active_count = self.get_active_job_count() if self.get_active_job_count else 0
                    if active_count > 0:
                        answer = win32gui.MessageBox(
                            hwnd,
                            f"{active_count} backup transfer(s) are currently running. Quit CamUP and stop them?",
                            "Quit CamUP",
                            win32con.MB_YESNO | win32con.MB_ICONWARNING | win32con.MB_TOPMOST,
                        )
                        if answer != win32con.IDYES:
                            return 0
                    win32gui.DestroyWindow(hwnd)
                return 0
            if msg == win32con.WM_CLOSE:
                win32gui.DestroyWindow(hwnd)
                return 0
            if msg == win32con.WM_DESTROY:
                try:
                    win32gui.Shell_NotifyIcon(NIM_DELETE, (hwnd, 0))
                except Exception:
                    pass
                if self._hicon:
                    try:
                        win32gui.DestroyIcon(self._hicon)
                    except Exception:
                        pass
                    self._hicon = None
                self._hwnd = None
                win32gui.PostQuitMessage(0)
                self.on_quit()
                return 0
            return win32gui.DefWindowProc(hwnd, msg, wparam, lparam)

        wc = win32gui.WNDCLASS()
        wc.hInstance = win32api.GetModuleHandle(None)
        wc.lpszClassName = class_name
        wc.lpfnWndProc = _wndproc
        win32gui.RegisterClass(wc)

        self._hwnd = win32gui.CreateWindow(
            class_name,
            "CamUP Tray",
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
        self._hicon = win32gui.LoadImage(
            wc.hInstance,
            str(icon_path),
            win32con.IMAGE_ICON,
            0,
            0,
            win32con.LR_LOADFROMFILE | win32con.LR_DEFAULTSIZE,
        )
        nid = (
            self._hwnd,
            0,
            NIF_ICON | NIF_MESSAGE | NIF_TIP,
            WM_TRAY_CALLBACK,
            self._hicon,
            "CamUP Media Backup",
        )
        win32gui.Shell_NotifyIcon(NIM_ADD, nid)
        win32gui.PumpMessages()
