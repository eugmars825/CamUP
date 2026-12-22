"""Native Windows desktop window host built on pywebview and Edge WebView2."""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path
from typing import Callable

from .config import get_data_dir
from .tray import ensure_tray_icon

WINDOW_TITLE = "CamUP"


class DesktopWindow:
    """Hosts the CamUP console inside a native WebView2 window with hide-to-tray close behavior."""

    def __init__(
        self,
        url: str,
        start_hidden: bool = False,
        on_hide_to_tray: Callable[[], None] | None = None,
    ) -> None:
        self.url = url
        self.start_hidden = start_hidden
        self._on_hide_to_tray = on_hide_to_tray
        self._notified_tray_hide = False
        self._window = None
        self._quitting = threading.Event()
        self._icon_path: Path = ensure_tray_icon()
        self._hicon_small: int | None = None
        self._hicon_big: int | None = None

    def _find_own_hwnd(self) -> int:
        if sys.platform != "win32":
            return 0
        try:
            import win32gui
            import win32process

            my_pid = os.getpid()
            matched: list[int] = []

            def _cb(hwnd: int, _extra: object) -> bool:
                _, win_pid = win32process.GetWindowThreadProcessId(hwnd)
                if win_pid == my_pid and win32gui.GetWindowText(hwnd) == WINDOW_TITLE:
                    matched.append(hwnd)
                    return False
                return True

            win32gui.EnumWindows(_cb, None)
            return matched[0] if matched else 0
        except Exception:
            return 0

    def _apply_win32_icon(self) -> None:
        if sys.platform != "win32":
            return
        try:
            import win32con
            import win32gui

            hwnd = self._find_own_hwnd()
            if not hwnd:
                return
            if not self._hicon_small:
                self._hicon_small = win32gui.LoadImage(
                    0,
                    str(self._icon_path),
                    win32con.IMAGE_ICON,
                    16,
                    16,
                    win32con.LR_LOADFROMFILE,
                )
            if not self._hicon_big:
                self._hicon_big = win32gui.LoadImage(
                    0,
                    str(self._icon_path),
                    win32con.IMAGE_ICON,
                    48,
                    48,
                    win32con.LR_LOADFROMFILE,
                )
            if self._hicon_small:
                win32gui.SendMessage(hwnd, win32con.WM_SETICON, win32con.ICON_SMALL, self._hicon_small)
            if self._hicon_big:
                win32gui.SendMessage(hwnd, win32con.WM_SETICON, win32con.ICON_BIG, self._hicon_big)
        except Exception:
            pass

    def show_window(self) -> bool:
        if self._window is None:
            return False
        try:
            self._window.show()
            self._window.restore()
            if sys.platform == "win32":
                import win32gui

                hwnd = self._find_own_hwnd()
                if hwnd:
                    win32gui.SetForegroundWindow(hwnd)
            elif sys.platform == "darwin":
                try:
                    import AppKit

                    AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
                except Exception:
                    pass
            return True
        except Exception:
            return False

    def pick_folder(self) -> str | None:
        if self._window is None:
            return None
        try:
            import webview

            selected = self._window.create_file_dialog(webview.FileDialog.FOLDER)
            if selected and len(selected) > 0:
                return str(selected[0])
            return None
        except Exception:
            return None

    def quit(self) -> None:
        self._quitting.set()
        if sys.platform == "win32":
            try:
                import win32gui

                if self._hicon_small:
                    win32gui.DestroyIcon(self._hicon_small)
                    self._hicon_small = None
                if self._hicon_big:
                    win32gui.DestroyIcon(self._hicon_big)
                    self._hicon_big = None
            except Exception:
                pass
        if self._window is not None:
            try:
                self._window.destroy()
            except Exception:
                pass

    def run_blocking(self) -> None:
        import webview

        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True

        window = webview.create_window(
            WINDOW_TITLE,
            url=self.url,
            width=1240,
            height=820,
            min_size=(860, 600),
            background_color="#131210",
            hidden=self.start_hidden,
            text_select=True,
        )
        self._window = window

        def _on_closing() -> bool:
            if self._quitting.is_set() or sys.platform != "win32":
                return True
            # On Windows, closing keeps CamUP running in the system tray for USB auto-backup.
            try:
                window.hide()
                if not self._notified_tray_hide and self._on_hide_to_tray:
                    self._notified_tray_hide = True
                    self._on_hide_to_tray()
            except Exception:
                pass
            return False

        def _on_shown() -> None:
            self._apply_win32_icon()

        window.events.closing += _on_closing
        window.events.shown += _on_shown

        storage_dir = get_data_dir() / "webview2"
        storage_dir.mkdir(parents=True, exist_ok=True)

        if sys.platform == "darwin":
            webview.start(
                gui="cocoa",
                private_mode=False,
                storage_path=str(storage_dir),
            )
        else:
            webview.start(
                gui="edgechromium",
                private_mode=False,
                storage_path=str(storage_dir),
                icon=str(self._icon_path),
            )
