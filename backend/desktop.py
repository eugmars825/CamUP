"""Native Windows desktop window host built on pywebview and Edge WebView2."""

from __future__ import annotations

import ctypes
import os
import re
import sys
import threading
from pathlib import Path
from typing import Callable

from .config import get_data_dir
from .tray import ensure_tray_icon

WINDOW_TITLE = "CamUP"

_WEBVIEW2_CLIENT_GUID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
_VERSION_DIR_RE = re.compile(r"^\d+(?:\.\d+)*$")


def _parse_version_tuple(raw: str) -> tuple[int, ...]:
    parts = [int(p) for p in raw.strip().split(".") if p.isdigit()]
    return tuple(parts)


def _read_registered_webview2_version() -> str | None:
    try:
        import winreg
    except ImportError:
        return None
    locations = (
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2_CLIENT_GUID}"),
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2_CLIENT_GUID}"),
        (winreg.HKEY_CURRENT_USER, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2_CLIENT_GUID}"),
    )
    for hive, subkey in locations:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                val, _ = winreg.QueryValueEx(key, "pv")
                text = str(val or "").strip()
                if text and _VERSION_DIR_RE.fullmatch(text):
                    return text
        except OSError:
            continue
    return None


def _default_webview2_roots() -> list[Path]:
    roots: list[Path] = []
    for env_key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(env_key, "").strip()
        if base:
            roots.append(Path(base) / "Microsoft" / "EdgeWebView" / "Application")
    return roots


def _resolve_win32_webview2_runtime_fallback(
    registered_version: str | None = None,
    search_roots: list[Path] | None = None,
) -> Path | None:
    """Return the newest intact WebView2 runtime dir when the registered version is missing msedgewebview2.exe."""
    if os.environ.get("WEBVIEW2_BROWSER_EXECUTABLE_FOLDER", "").strip():
        return None
    reg_ver = registered_version if registered_version is not None else _read_registered_webview2_version()
    roots = search_roots if search_roots is not None else _default_webview2_roots()

    if reg_ver:
        for root in roots:
            if (root / reg_ver / "msedgewebview2.exe").is_file():
                return None

    candidates: list[tuple[tuple[int, ...], Path]] = []
    for root in roots:
        if not root.is_dir():
            continue
        try:
            for child in root.iterdir():
                if not child.is_dir() or not _VERSION_DIR_RE.fullmatch(child.name):
                    continue
                if (child / "msedgewebview2.exe").is_file():
                    candidates.append((_parse_version_tuple(child.name), child))
        except OSError:
            continue

    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]

DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_SYSTEMBACKDROP_TYPE = 38
DWMWCP_ROUND = 2
# DWM backdrop values: 1=none, 2=Mica, 3=Acrylic, 4=Mica Alt.
DWMSBT_MAP: dict[str, int] = {
    "solid": 1,
    "mica": 2,
    "acrylic": 3,
    "mica_alt": 4,
}
# AppKit NSVisualEffectMaterial mappings for macOS behind-window vibrancy.
MAC_VIBRANCY_MATERIAL_MAP: dict[str, tuple[str, int] | None] = {
    "solid": None,
    "mica": ("NSVisualEffectMaterialUnderWindowBackground", 21),
    "acrylic": ("NSVisualEffectMaterialHUDWindow", 13),
    "mica_alt": ("NSVisualEffectMaterialSidebar", 7),
}

GWLP_WNDPROC = -4
GWL_STYLE = -16
WS_SYSMENU = 0x00080000
WM_DESTROY = 0x0002
WM_NCCALCSIZE = 0x0083
WM_NCLBUTTONDOWN = 0x00A1
HTCAPTION = 2
HTTOP = 12
HTTOPLEFT = 13
HTTOPRIGHT = 14
SM_CXSIZEFRAME = 32
SM_CYSIZEFRAME = 33
SM_CXPADDEDBORDER = 92
SW_MINIMIZE = 6
SW_MAXIMIZE = 3
SW_RESTORE = 9
# SWP_FRAMECHANGED | SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE (never shows hidden windows).
SWP_CUSTOM_FRAME_FLAGS = 0x0037
_NC_HIT_MAP: dict[str, int] = {
    "drag": HTCAPTION,
    "resize_top": HTTOP,
    "resize_top_left": HTTOPLEFT,
    "resize_top_right": HTTOPRIGHT,
}

MAC_TITLEBAR_RESIZE_EDGE_PT = 5.0
MAC_TITLEBAR_DRAG_HEIGHT_PT = 34.0
MAC_TRAFFIC_LIGHTS_SAFE_X_PT = 76.0
MAC_NARROW_MENU_BREAKPOINT_PT = 960.0
MAC_NARROW_MENU_SAFE_RIGHT_PT = 72.0


def _is_mac_titlebar_drag_point(
    x: float,
    y: float,
    width: float,
    height: float,
    *,
    fullscreen: bool = False,
) -> bool:
    """Return True when an AppKit window point sits in the draggable top titlebar band."""
    if fullscreen or width <= 0 or height <= 0:
        return False
    dist_from_top = height - y
    if dist_from_top < MAC_TITLEBAR_RESIZE_EDGE_PT or dist_from_top > MAC_TITLEBAR_DRAG_HEIGHT_PT:
        return False
    if x < MAC_TRAFFIC_LIGHTS_SAFE_X_PT or x > width:
        return False
    if width <= MAC_NARROW_MENU_BREAKPOINT_PT and x >= width - MAC_NARROW_MENU_SAFE_RIGHT_PT:
        return False
    return True


def _resolve_mac_target_window(
    py_window: object | None,
    browser_view_instances: dict[object, object] | None = None,
) -> tuple[object | None, object | None]:
    """Return only the NSWindow and WKWebView owned by py_window, never unrelated app windows."""
    if py_window is None:
        return None, None
    instances = browser_view_instances
    if instances is None:
        try:
            from webview.platforms.cocoa import BrowserView

            instances = BrowserView.instances
        except Exception:
            instances = {}
    uid = getattr(py_window, "uid", None)
    bv = instances.get(uid) if uid is not None and isinstance(instances, dict) else None

    ns_win = getattr(bv, "window", None) if bv is not None else None
    if ns_win is None:
        ns_win = getattr(py_window, "native", None)

    wk = getattr(bv, "webview", None) if bv is not None else None
    if wk is None and ns_win is not None:
        cv = ns_win.contentView()
        if cv is not None and hasattr(cv, "loadRequest_"):
            wk = cv
        elif cv is not None and hasattr(cv, "subviews"):
            for sub in cv.subviews():
                if hasattr(sub, "loadRequest_"):
                    wk = sub
                    break
    return ns_win, wk


def _rect_has_positive_size(rect: object) -> bool:
    try:
        return float(rect.size.width) > 0 and float(rect.size.height) > 0
    except Exception:
        return False


def _configure_mac_window_vibrancy(
    ns_win: object,
    wk: object,
    appkit: object,
    *,
    theme: str,
    material: str,
    bg_color: object,
    clear_color: object,
) -> tuple[object, object, bool]:
    """Attach NSVisualEffectView as a sibling behind WKWebView without touching WKWebView's layer."""
    _ = theme
    mat_spec = MAC_VIBRANCY_MATERIAL_MAP.get(material)
    use_vibrancy = mat_spec is not None
    resize_mask = getattr(appkit, "NSViewWidthSizable", 2) | getattr(appkit, "NSViewHeightSizable", 16)
    ns_window_above = getattr(appkit, "NSWindowAbove", 1)

    cv = ns_win.contentView()
    root = None
    vev = None
    if cv is not None and cv is not wk and not isinstance(cv, appkit.NSVisualEffectView):
        subs = list(cv.subviews())
        found_vev = next((sub for sub in subs if isinstance(sub, appkit.NSVisualEffectView)), None)
        found_wk = any(sub is wk for sub in subs)
        if found_vev is not None and found_wk:
            root = cv
            vev = found_vev

    if root is None or vev is None:
        root_frame = cv.frame() if cv is not None else ns_win.contentLayoutRect()
        if not _rect_has_positive_size(root_frame):
            if hasattr(ns_win, "contentRectForFrameRect_"):
                root_frame = ns_win.contentRectForFrameRect_(ns_win.frame())
            else:
                root_frame = ns_win.frame()
        root = appkit.NSView.alloc().initWithFrame_(root_frame)
        root.setAutoresizingMask_(resize_mask)
        if hasattr(root, "setTranslatesAutoresizingMaskIntoConstraints_"):
            root.setTranslatesAutoresizingMaskIntoConstraints_(True)

        # Swap contentView before detaching wk so AppKit keeps wk intact while replacing NSThemeFrame's child.
        ns_win.setContentView_(root)
        if wk.superview() is not None and wk.superview() != root:
            wk.removeFromSuperview()

        bounds = root.bounds()
        if not _rect_has_positive_size(bounds):
            bounds = appkit.NSMakeRect(0.0, 0.0, float(root_frame.size.width), float(root_frame.size.height))

        vev = appkit.NSVisualEffectView.alloc().initWithFrame_(bounds)
        vev.setAutoresizingMask_(resize_mask)
        if hasattr(vev, "setTranslatesAutoresizingMaskIntoConstraints_"):
            vev.setTranslatesAutoresizingMaskIntoConstraints_(True)
        root.addSubview_(vev)

        if hasattr(wk, "setTranslatesAutoresizingMaskIntoConstraints_"):
            wk.setTranslatesAutoresizingMaskIntoConstraints_(True)
        wk.setFrame_(bounds)
        wk.setAutoresizingMask_(resize_mask)
        if hasattr(wk, "setHidden_"):
            wk.setHidden_(False)
        root.addSubview_positioned_relativeTo_(wk, ns_window_above, vev)
        ns_win.makeFirstResponder_(wk)
    else:
        bounds = root.bounds()
        if _rect_has_positive_size(bounds):
            vev.setFrame_(bounds)
            wk.setFrame_(bounds)
        if hasattr(wk, "setHidden_"):
            wk.setHidden_(False)

    draws_bg_ok = False
    if use_vibrancy and mat_spec is not None:
        mat_attr, mat_fallback = mat_spec
        mac_mat = getattr(appkit, mat_attr, mat_fallback)
        ns_win.setOpaque_(False)
        ns_win.setHasShadow_(True)
        ns_win.setBackgroundColor_(clear_color)
        vev.setMaterial_(mac_mat)
        vev.setBlendingMode_(getattr(appkit, "NSVisualEffectBlendingModeBehindWindow", 0))
        vev.setState_(getattr(appkit, "NSVisualEffectStateActive", 1))
        vev.setHidden_(False)
        try:
            wk.setValue_forKey_(False, "drawsBackground")
            draws_bg_ok = True
        except Exception:
            try:
                wk.setValue_forKey_(True, "drawsTransparentBackground")
                draws_bg_ok = True
            except Exception:
                draws_bg_ok = False
        if hasattr(wk, "setUnderPageBackgroundColor_"):
            wk.setUnderPageBackgroundColor_(clear_color)
    else:
        ns_win.setOpaque_(True)
        ns_win.setHasShadow_(True)
        ns_win.setBackgroundColor_(bg_color)
        vev.setState_(getattr(appkit, "NSVisualEffectStateInactive", 2))
        vev.setHidden_(True)
        try:
            wk.setValue_forKey_(True, "drawsBackground")
            draws_bg_ok = True
        except Exception:
            try:
                wk.setValue_forKey_(False, "drawsTransparentBackground")
                draws_bg_ok = True
            except Exception:
                draws_bg_ok = False
        if hasattr(wk, "setUnderPageBackgroundColor_"):
            wk.setUnderPageBackgroundColor_(bg_color)

    if hasattr(root, "setNeedsLayout_"):
        root.setNeedsLayout_(True)
    if hasattr(root, "layoutSubtreeIfNeeded"):
        root.layoutSubtreeIfNeeded()
    if hasattr(wk, "setNeedsDisplay_"):
        wk.setNeedsDisplay_(True)

    return root, vev, draws_bg_ok


class _DwmMargins(ctypes.Structure):
    _fields_ = [
        ("cxLeftWidth", ctypes.c_int),
        ("cxRightWidth", ctypes.c_int),
        ("cyTopHeight", ctypes.c_int),
        ("cyBottomHeight", ctypes.c_int),
    ]


class _Rect(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class _NcCalcSizeParams(ctypes.Structure):
    _fields_ = [
        ("rgrc", _Rect * 3),
        ("lppos", ctypes.c_void_p),
    ]


def apply_win32_backdrop(hwnd: int, theme: str, material: str) -> bool:
    """Apply Windows 11 immersive dark mode and system backdrop to a window handle."""
    if sys.platform != "win32" or not hwnd:
        return False
    backdrop_value = DWMSBT_MAP.get(material)
    if backdrop_value is None:
        return False
    try:
        from ctypes import wintypes

        dwmapi = ctypes.windll.dwmapi
        set_attr = dwmapi.DwmSetWindowAttribute
        set_attr.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        set_attr.restype = ctypes.c_long

        extend_frame = dwmapi.DwmExtendFrameIntoClientArea
        extend_frame.argtypes = [wintypes.HWND, ctypes.POINTER(_DwmMargins)]
        extend_frame.restype = ctypes.c_long

        # Set class brush to BLACK_BRUSH so WM_ERASEBKGND stays transparent under DWM.
        try:
            user32 = ctypes.windll.user32
            gdi32 = ctypes.windll.gdi32
            gdi32.GetStockObject.argtypes = [ctypes.c_int]
            gdi32.GetStockObject.restype = ctypes.c_void_p
            black_brush = gdi32.GetStockObject(4)
            gclp_hbrbackground = -10
            if hasattr(user32, "SetClassLongPtrW"):
                user32.SetClassLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
                user32.SetClassLongPtrW.restype = ctypes.c_void_p
                user32.SetClassLongPtrW(hwnd, gclp_hbrbackground, black_brush)
            else:
                user32.SetClassLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
                user32.SetClassLongW.restype = ctypes.c_long
                user32.SetClassLongW(hwnd, gclp_hbrbackground, int(black_brush or 0))
        except Exception:
            pass

        # Keep the extended frame active so toggling materials avoids a resize flash.
        margins = _DwmMargins(-1, -1, -1, -1)
        extend_frame(hwnd, ctypes.byref(margins))

        dark_value = ctypes.c_int(1 if theme == "dark" else 0)
        hr_dark = set_attr(
            hwnd,
            DWMWA_USE_IMMERSIVE_DARK_MODE,
            ctypes.byref(dark_value),
            ctypes.sizeof(dark_value),
        )
        backdrop_c = ctypes.c_int(backdrop_value)
        hr_backdrop = set_attr(
            hwnd,
            DWMWA_SYSTEMBACKDROP_TYPE,
            ctypes.byref(backdrop_c),
            ctypes.sizeof(backdrop_c),
        )
        # Round window corners on Windows 11 for clean glass framing.
        corner_c = ctypes.c_int(DWMWCP_ROUND)
        set_attr(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(corner_c), ctypes.sizeof(corner_c))
        try:
            user32 = ctypes.windll.user32
            user32.IsWindowVisible.argtypes = [wintypes.HWND]
            user32.IsWindowVisible.restype = wintypes.BOOL
            if user32.IsWindowVisible(hwnd):
                user32.InvalidateRect.argtypes = [wintypes.HWND, ctypes.c_void_p, wintypes.BOOL]
                user32.InvalidateRect.restype = wintypes.BOOL
                user32.InvalidateRect(hwnd, None, True)
                user32.RedrawWindow.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
                user32.RedrawWindow.restype = wintypes.BOOL
                # RDW_INVALIDATE (0x1) | RDW_ERASE (0x4) | RDW_FRAME (0x400) | RDW_ALLCHILDREN (0x80)
                user32.RedrawWindow(hwnd, None, None, 0x0485)
        except Exception:
            pass
        return hr_dark == 0 and hr_backdrop == 0
    except Exception:
        return False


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
        self._allow_show = not start_hidden
        self._on_hide_to_tray = on_hide_to_tray
        self._notified_tray_hide = False
        self._window = None
        self._quitting = threading.Event()
        self._icon_path: Path = ensure_tray_icon()
        self._hicon_small: int | None = None
        self._hicon_big: int | None = None
        self._theme = "dark"
        self._material = "mica"
        self._wv_hooked = False
        self._custom_chrome_hwnd = 0
        self._wndproc_cb = None
        self._old_wndproc = None
        self._mac_drag_monitor = None
        self._mac_root_view = None
        self._mac_vev = None

    def _install_mac_titlebar_drag_monitor(self, appkit: object) -> None:
        if self._mac_drag_monitor is not None:
            return
        left_down_mask = getattr(appkit, "NSEventMaskLeftMouseDown", 1 << 1)
        fullscreen_mask = getattr(appkit, "NSWindowStyleMaskFullScreen", 1 << 14)

        def _on_left_mouse_down(event: object) -> object:
            try:
                ns_win = event.window()
                target_win, _ = _resolve_mac_target_window(self._window)
                if ns_win is None or target_win is None or ns_win != target_win:
                    return event
                frame = ns_win.frame()
                loc = event.locationInWindow()
                is_fs = bool(ns_win.styleMask() & fullscreen_mask)
                if _is_mac_titlebar_drag_point(
                    float(loc.x),
                    float(loc.y),
                    float(frame.size.width),
                    float(frame.size.height),
                    fullscreen=is_fs,
                ):
                    if int(event.clickCount()) == 2:
                        ns_win.zoom_(None)
                        return None
                    ns_win.performWindowDragWithEvent_(event)
                    return None
            except Exception:
                pass
            return event

        self._mac_drag_monitor = appkit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
            left_down_mask,
            _on_left_mouse_down,
        )

    def _get_win32_hwnd(self) -> int:
        if sys.platform != "win32":
            return 0
        if self._window is not None:
            try:
                native = getattr(self._window, "native", None)
                if native is not None:
                    handle = int(native.Handle.ToInt64())
                    if handle:
                        return handle
            except Exception:
                pass
        return self._find_own_hwnd()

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

            hwnd = self._get_win32_hwnd()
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

    def _ensure_win32_glass_canvas(self) -> None:
        if sys.platform != "win32" or self._window is None:
            return
        try:
            from System import Action
            from System.Drawing import Color
            from webview.platforms.winforms import BrowserView

            form = getattr(self._window, "native", None) or BrowserView.instances.get(self._window.uid)
            if form is None:
                return

            def _apply_canvas() -> None:
                form.BackColor = Color.Black
                wv = getattr(form, "webview", None) or getattr(getattr(form, "browser", None), "webview", None)
                if wv is not None:
                    wv.BackColor = Color.Black
                    wv.DefaultBackgroundColor = Color.Transparent
                    if not self._allow_show:
                        browser = getattr(form, "browser", None)
                        nav_cb = getattr(browser, "on_navigation_start", None)
                        if nav_cb is not None:
                            try:
                                wv.NavigationStarting -= nav_cb
                            except Exception:
                                pass
                    if not self._wv_hooked:
                        self._wv_hooked = True

                        def _on_wv_ready(_sender: object, _args: object) -> None:
                            try:
                                wv.BackColor = Color.Black
                                wv.DefaultBackgroundColor = Color.Transparent
                                hwnd_inner = self._get_win32_hwnd()
                                if hwnd_inner:
                                    apply_win32_backdrop(hwnd_inner, self._theme, self._material)
                            except Exception:
                                pass

                        wv.CoreWebView2InitializationCompleted += _on_wv_ready

            if form.InvokeRequired:
                form.Invoke(Action(_apply_canvas))
            else:
                _apply_canvas()
        except Exception:
            pass

    def _restore_win32_wndproc(self) -> None:
        if sys.platform != "win32":
            return
        hwnd = self._custom_chrome_hwnd
        old_proc = self._old_wndproc
        if not hwnd or not old_proc:
            return
        try:
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
            user32.SetWindowLongPtrW.restype = ctypes.c_void_p
            user32.SetWindowLongPtrW(hwnd, GWLP_WNDPROC, old_proc)
        except Exception:
            pass
        self._custom_chrome_hwnd = 0
        self._old_wndproc = None
        self._wndproc_cb = None

    def _install_win32_custom_chrome(self, hwnd: int) -> bool:
        if sys.platform != "win32" or not hwnd:
            return False
        try:
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.GetWindowLongW.restype = ctypes.c_long
            user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
            user32.SetWindowLongW.restype = ctypes.c_long
            user32.SetWindowPos.argtypes = [
                wintypes.HWND,
                wintypes.HWND,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                wintypes.UINT,
            ]
            user32.SetWindowPos.restype = wintypes.BOOL

            def _strip_sysmenu() -> bool:
                style = int(user32.GetWindowLongW(hwnd, GWL_STYLE))
                if style & WS_SYSMENU:
                    user32.SetWindowLongW(hwnd, GWL_STYLE, style & ~WS_SYSMENU)
                    return True
                return False

            if self._custom_chrome_hwnd == hwnd and self._old_wndproc:
                if _strip_sysmenu():
                    user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP_CUSTOM_FRAME_FLAGS)
                return True

            if not hasattr(user32, "SetWindowLongPtrW"):
                return False

            user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
            user32.SetWindowLongPtrW.restype = ctypes.c_void_p
            user32.CallWindowProcW.argtypes = [
                ctypes.c_void_p,
                wintypes.HWND,
                wintypes.UINT,
                ctypes.c_size_t,
                ctypes.c_ssize_t,
            ]
            user32.CallWindowProcW.restype = ctypes.c_ssize_t
            user32.IsZoomed.argtypes = [wintypes.HWND]
            user32.IsZoomed.restype = wintypes.BOOL

            has_dpi_fn = hasattr(user32, "GetDpiForWindow") and hasattr(user32, "GetSystemMetricsForDpi")
            if has_dpi_fn:
                user32.GetDpiForWindow.argtypes = [wintypes.HWND]
                user32.GetDpiForWindow.restype = wintypes.UINT
                user32.GetSystemMetricsForDpi.argtypes = [ctypes.c_int, wintypes.UINT]
                user32.GetSystemMetricsForDpi.restype = ctypes.c_int
            else:
                user32.GetSystemMetrics.argtypes = [ctypes.c_int]
                user32.GetSystemMetrics.restype = ctypes.c_int

            wndproc_type = ctypes.WINFUNCTYPE(
                ctypes.c_ssize_t,
                wintypes.HWND,
                wintypes.UINT,
                ctypes.c_size_t,
                ctypes.c_ssize_t,
            )

            self._restore_win32_wndproc()

            def _metric(h: int, index: int) -> int:
                if has_dpi_fn:
                    dpi = user32.GetDpiForWindow(h) or 96
                    return int(user32.GetSystemMetricsForDpi(index, dpi))
                return int(user32.GetSystemMetrics(index))

            def _wndproc(h: int, msg: int, wp: int, lp: int) -> int:
                old_proc = self._old_wndproc
                if msg == WM_NCCALCSIZE and wp:
                    params = ctypes.cast(lp, ctypes.POINTER(_NcCalcSizeParams)).contents
                    pad = _metric(h, SM_CXPADDEDBORDER)
                    fx = _metric(h, SM_CXSIZEFRAME) + pad
                    fy = _metric(h, SM_CYSIZEFRAME) + pad
                    params.rgrc[0].left += fx
                    params.rgrc[0].right -= fx
                    params.rgrc[0].bottom -= fy
                    if user32.IsZoomed(h):
                        params.rgrc[0].top += fy
                    return 0
                if msg == WM_DESTROY and old_proc:
                    try:
                        user32.SetWindowLongPtrW(h, GWLP_WNDPROC, old_proc)
                    except Exception:
                        pass
                    self._custom_chrome_hwnd = 0
                    self._old_wndproc = None
                    self._wndproc_cb = None
                    return int(user32.CallWindowProcW(old_proc, h, msg, wp, lp))
                if old_proc:
                    return int(user32.CallWindowProcW(old_proc, h, msg, wp, lp))
                return 0

            cb = wndproc_type(_wndproc)
            old_proc = user32.SetWindowLongPtrW(hwnd, GWLP_WNDPROC, cb)
            if not old_proc:
                return False
            self._wndproc_cb = cb
            self._old_wndproc = old_proc
            self._custom_chrome_hwnd = hwnd
            _strip_sysmenu()
            user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP_CUSTOM_FRAME_FLAGS)
            return True
        except Exception:
            self._custom_chrome_hwnd = 0
            self._old_wndproc = None
            self._wndproc_cb = None
            return False

    def _hide_to_tray(self) -> None:
        if self._window is None:
            return
        self._allow_show = False
        self._window.transparent = False
        self._window.hide()
        if not self._notified_tray_hide and self._on_hide_to_tray:
            self._notified_tray_hide = True
            self._on_hide_to_tray()

    def apply_appearance(self, theme: str, material: str) -> dict[str, object]:
        self._theme = theme
        self._material = material
        if sys.platform == "win32":
            self._ensure_win32_glass_canvas()
            hwnd = self._get_win32_hwnd()
            custom_chrome = bool(hwnd) and self._install_win32_custom_chrome(hwnd)
            ok = bool(hwnd) and apply_win32_backdrop(hwnd, theme, material)
            maximized = False
            if hwnd:
                try:
                    from ctypes import wintypes

                    user32 = ctypes.windll.user32
                    user32.IsZoomed.argtypes = [wintypes.HWND]
                    user32.IsZoomed.restype = wintypes.BOOL
                    maximized = bool(user32.IsZoomed(hwnd))
                except Exception:
                    maximized = False
            return {
                "applied": ok,
                "native_backdrop": ok,
                "custom_chrome": custom_chrome,
                "maximized": maximized,
                "platform": sys.platform,
                "theme": theme,
                "material": material,
            }
        if sys.platform == "darwin":
            mat_spec = MAC_VIBRANCY_MATERIAL_MAP.get(material)
            use_vibrancy = mat_spec is not None
            applied = False
            try:
                import AppKit
                from PyObjCTools import AppHelper

                appearance_name = (
                    AppKit.NSAppearanceNameDarkAqua
                    if theme == "dark"
                    else AppKit.NSAppearanceNameAqua
                )
                bg_rgb = (
                    (19 / 255.0, 18 / 255.0, 16 / 255.0, 1.0)
                    if theme == "dark"
                    else (245 / 255.0, 242 / 255.0, 236 / 255.0, 1.0)
                )
                full_size_mask = getattr(AppKit, "NSWindowStyleMaskFullSizeContentView", 1 << 15)
                title_hidden = getattr(AppKit, "NSWindowTitleHidden", 1)
                btn_ids = (
                    AppKit.NSWindowCloseButton,
                    AppKit.NSWindowMiniaturizeButton,
                    AppKit.NSWindowZoomButton,
                )

                def _apply_mac_appearance() -> None:
                    app = AppKit.NSApplication.sharedApplication()
                    appearance = AppKit.NSAppearance.appearanceNamed_(appearance_name)
                    if appearance is not None:
                        app.setAppearance_(appearance)
                    bg_color = AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*bg_rgb)
                    clear_color = AppKit.NSColor.clearColor()
                    ns_win, wk = _resolve_mac_target_window(self._window)
                    if ns_win is not None:
                        try:
                            if appearance is not None:
                                ns_win.setAppearance_(appearance)
                            mask = ns_win.styleMask()
                            if not (mask & full_size_mask):
                                ns_win.setStyleMask_(mask | full_size_mask)
                            ns_win.setTitlebarAppearsTransparent_(True)
                            ns_win.setTitleVisibility_(title_hidden)
                            if hasattr(ns_win, "setTitlebarSeparatorStyle_"):
                                ns_win.setTitlebarSeparatorStyle_(
                                    getattr(AppKit, "NSTitlebarSeparatorStyleNone", 0)
                                )
                            for btn_id in btn_ids:
                                btn = ns_win.standardWindowButton_(btn_id)
                                if btn is not None:
                                    btn.setHidden_(False)
                            ns_win.setMovable_(True)
                            ns_win.setMovableByWindowBackground_(False)

                            if wk is not None:
                                was_init = self._mac_root_view is None
                                root, vev, draws_bg_ok = _configure_mac_window_vibrancy(
                                    ns_win,
                                    wk,
                                    AppKit,
                                    theme=theme,
                                    material=material,
                                    bg_color=bg_color,
                                    clear_color=clear_color,
                                )
                                self._mac_root_view = root
                                self._mac_vev = vev

                                for btn_id in btn_ids:
                                    btn = ns_win.standardWindowButton_(btn_id)
                                    if btn is not None:
                                        btn.setHidden_(False)

                                if was_init:
                                    win_f = ns_win.frame()
                                    rf = root.frame()
                                    wf = wk.frame()
                                    sub_count = len(list(root.subviews()))
                                    print(
                                        f"[CamUP macOS] vibrancy configured theme={theme} material={material} "
                                        f"vibrancy={use_vibrancy} draws_bg_ok={draws_bg_ok} "
                                        f"win={win_f.size.width:.0f}x{win_f.size.height:.0f} "
                                        f"root={rf.size.width:.0f}x{rf.size.height:.0f} "
                                        f"wk={wf.size.width:.0f}x{wf.size.height:.0f} subviews={sub_count}",
                                        file=sys.stderr,
                                        flush=True,
                                    )
                            else:
                                ns_win.setBackgroundColor_(bg_color)
                                cv = ns_win.contentView()
                                if cv is not None and hasattr(cv, "setUnderPageBackgroundColor_"):
                                    cv.setUnderPageBackgroundColor_(bg_color)

                            ns_win.invalidateShadow()
                        except Exception as exc:
                            print(
                                f"[CamUP macOS] vibrancy apply failed theme={theme} material={material}: {exc}",
                                file=sys.stderr,
                                flush=True,
                            )
                    self._install_mac_titlebar_drag_monitor(AppKit)

                AppHelper.callAfter(_apply_mac_appearance)
                applied = True
            except Exception as exc:
                print(
                    f"[CamUP macOS] AppKit appearance hook failed theme={theme} material={material}: {exc}",
                    file=sys.stderr,
                    flush=True,
                )
                applied = False
            return {
                "applied": applied,
                "native_backdrop": bool(applied and use_vibrancy),
                "custom_chrome": False,
                "maximized": False,
                "platform": sys.platform,
                "theme": theme,
                "material": material,
            }
        return {
            "applied": False,
            "native_backdrop": False,
            "custom_chrome": False,
            "maximized": False,
            "platform": sys.platform,
            "theme": theme,
            "material": material,
        }

    def control_window(self, action: str) -> dict[str, object]:
        if self._window is None or sys.platform != "win32":
            return {"ok": False, "action": action, "maximized": False}
        hwnd = self._get_win32_hwnd()
        if not hwnd:
            return {"ok": False, "action": action, "maximized": False}
        try:
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.ShowWindow.restype = wintypes.BOOL
            user32.IsZoomed.argtypes = [wintypes.HWND]
            user32.IsZoomed.restype = wintypes.BOOL

            if action == "close":
                if self._quitting.is_set():
                    self._restore_win32_wndproc()
                    self._window.destroy()
                else:
                    self._hide_to_tray()
                return {"ok": True, "action": action, "maximized": False}

            if action == "minimize":
                user32.ShowWindow(hwnd, SW_MINIMIZE)
                return {"ok": True, "action": action, "maximized": False}

            if action == "toggle_maximize":
                was_zoomed = bool(user32.IsZoomed(hwnd))
                user32.ShowWindow(hwnd, SW_RESTORE if was_zoomed else SW_MAXIMIZE)
                return {"ok": True, "action": action, "maximized": not was_zoomed}

            hit = _NC_HIT_MAP.get(action)
            if hit is not None:
                from System import Action
                from webview.platforms.winforms import BrowserView

                user32.ReleaseCapture.argtypes = []
                user32.ReleaseCapture.restype = wintypes.BOOL
                user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
                user32.SendMessageW.restype = ctypes.c_ssize_t

                form = getattr(self._window, "native", None) or BrowserView.instances.get(self._window.uid)
                if form is None:
                    return {"ok": False, "action": action, "maximized": bool(user32.IsZoomed(hwnd))}

                def _start_nc() -> None:
                    try:
                        user32.ReleaseCapture()
                        user32.SendMessageW(hwnd, WM_NCLBUTTONDOWN, hit, 0)
                    except Exception:
                        pass

                form.BeginInvoke(Action(_start_nc))
                return {"ok": True, "action": action, "maximized": bool(user32.IsZoomed(hwnd))}

            return {"ok": False, "action": action, "maximized": bool(user32.IsZoomed(hwnd))}
        except Exception:
            return {"ok": False, "action": action, "maximized": False}

    def show_window(self) -> bool:
        if self._window is None:
            return False
        try:
            self._allow_show = True
            self._window.show()
            try:
                self._window.restore()
            except Exception:
                pass
            if sys.platform == "win32":
                try:
                    self._apply_win32_icon()
                    self._ensure_win32_glass_canvas()
                    self.apply_appearance(self._theme, self._material)
                except Exception:
                    pass
                try:
                    import win32gui

                    hwnd = self._get_win32_hwnd()
                    if hwnd:
                        win32gui.SetForegroundWindow(hwnd)
                except Exception:
                    pass
            elif sys.platform == "darwin":
                try:
                    import AppKit
                    from PyObjCTools import AppHelper

                    AppHelper.callAfter(
                        lambda: AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
                    )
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
            self._restore_win32_wndproc()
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
        elif sys.platform == "darwin" and self._mac_drag_monitor is not None:
            monitor = self._mac_drag_monitor
            self._mac_drag_monitor = None
            try:
                import AppKit
                from PyObjCTools import AppHelper

                AppHelper.callAfter(lambda: AppKit.NSEvent.removeMonitor_(monitor))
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
            transparent=(sys.platform == "win32"),
            frameless=(sys.platform == "darwin"),
            easy_drag=False,
            hidden=self.start_hidden,
            text_select=True,
        )
        self._window = window

        def _on_closing() -> bool:
            if self._quitting.is_set() or sys.platform != "win32":
                return True
            # On Windows, closing keeps CamUP running in the system tray for USB auto-backup.
            try:
                self._hide_to_tray()
            except Exception:
                pass
            return False

        def _on_before_show() -> None:
            if not self._allow_show:
                window.transparent = False
            self._ensure_win32_glass_canvas()
            self.apply_appearance(self._theme, self._material)

        def _on_shown() -> None:
            self._apply_win32_icon()
            self._ensure_win32_glass_canvas()
            self.apply_appearance(self._theme, self._material)

        def _on_loaded() -> None:
            self._ensure_win32_glass_canvas()
            self.apply_appearance(self._theme, self._material)

        window.events.before_show += _on_before_show
        window.events.closing += _on_closing
        window.events.shown += _on_shown
        window.events.loaded += _on_loaded

        storage_dir = get_data_dir() / "webview2"
        storage_dir.mkdir(parents=True, exist_ok=True)

        if sys.platform == "darwin":
            webview.start(
                gui="cocoa",
                private_mode=False,
                storage_path=str(storage_dir),
            )
        else:
            fallback_wv2 = _resolve_win32_webview2_runtime_fallback()
            if fallback_wv2 is not None:
                webview.settings["WEBVIEW2_RUNTIME_PATH"] = str(fallback_wv2)
                print(f"[desktop] Using fallback Edge WebView2 runtime: {fallback_wv2}")
            webview.start(
                gui="edgechromium",
                private_mode=False,
                storage_path=str(storage_dir),
                icon=str(self._icon_path),
            )
