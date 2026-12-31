"""Empirical diagnostic probe for WKWebView + NSVisualEffectView vibrancy on macOS."""

from __future__ import annotations

import argparse
import http.server
import io
import json
import os
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

RECIPES = (
    "R0_opaque_baseline",
    "R1_current_sibling",
    "R2_sibling_root_wantslayer",
    "R3_pywebview_native_vibrancy",
    "R4_opaque_win_sibling_vev",
    "R5_camup_real_frontend",
)

WIN_X = 220
WIN_Y = 140
WIN_W = 800
WIN_H = 520

PROBE_HTML = """<!doctype html>
<html>
<head>
<meta charset="utf-8" />
<style>
  html, body {
    margin: 0;
    padding: 0;
    width: 100%;
    height: 100%;
    background: transparent;
    overflow: hidden;
    font-family: -apple-system, sans-serif;
  }
  .wrap {
    display: flex;
    width: 100vw;
    height: 100vh;
  }
  .left {
    width: 50%;
    height: 100%;
    background: rgba(0, 0, 0, 0);
  }
  .right {
    width: 50%;
    height: 100%;
    background: #e07a2e;
    color: #ffffff;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 28px;
    font-weight: 700;
  }
</style>
</head>
<body>
  <div class="wrap">
    <div class="left"></div>
    <div class="right">CAMUP_PROBE_OK</div>
  </div>
  <script>
    (function () {
      var bg = getComputedStyle(document.body).backgroundColor;
      fetch("/ping?w=" + window.innerWidth + "&h=" + window.innerHeight + "&bg=" + encodeURIComponent(bg)).catch(function () {});
    })();
  </script>
</body>
</html>
"""


def _start_probe_server() -> tuple[socketserver.TCPServer, str, dict[str, Any]]:
    state: dict[str, Any] = {"received": False}
    lock = threading.Lock()

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/ping":
                qs = urllib.parse.parse_qs(parsed.query)
                with lock:
                    state["received"] = True
                    state["w"] = qs.get("w", [""])[0]
                    state["h"] = qs.get("h", [""])[0]
                    state["bg"] = qs.get("bg", [""])[0]
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(b"ok")
                return
            body = PROBE_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, _fmt: str, *_args: object) -> None:
            return

    class _ReuseTCP(socketserver.TCPServer):
        allow_reuse_address = True

    srv = _ReuseTCP(("127.0.0.1", 0), _Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{port}/", state


def _analyze_snapshot_bytes(png_bytes: bytes) -> dict[str, Any]:
    from PIL import Image

    img = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
    w, h = img.size
    pixels = list(img.getdata())
    total = max(1, len(pixels))
    orange = 0
    opaque = 0
    left_alpha = 0
    left_count = 0
    right_orange = 0
    right_count = 0
    for idx, (r, g, b, a) in enumerate(pixels):
        x = idx % w
        if a > 10:
            opaque += 1
        is_orange = r > 180 and 80 < g < 165 and b < 90
        if is_orange:
            orange += 1
        if x < w // 2:
            left_count += 1
            if a > 10:
                left_alpha += 1
        else:
            right_count += 1
            if is_orange:
                right_orange += 1
    mean_alpha = sum(p[3] for p in pixels) / total
    return {
        "size": f"{w}x{h}",
        "mean_alpha": round(mean_alpha, 1),
        "opaque_ratio": round(opaque / total, 4),
        "orange_ratio": round(orange / total, 4),
        "left_opaque_ratio": round(left_alpha / max(1, left_count), 4),
        "right_orange_ratio": round(right_orange / max(1, right_count), 4),
    }


def _analyze_screencapture(png_path: Path, ns_win: object, appkit: object) -> dict[str, Any]:
    from PIL import Image

    img = Image.open(png_path).convert("RGB")
    img_w, img_h = img.size
    screen = ns_win.screen() or appkit.NSScreen.mainScreen()
    sf = screen.frame()
    scale_x = img_w / max(1.0, float(sf.size.width))
    scale_y = img_h / max(1.0, float(sf.size.height))
    wf = ns_win.frame()

    left_pt = float(wf.origin.x) - float(sf.origin.x)
    top_pt = (float(sf.origin.y) + float(sf.size.height)) - (float(wf.origin.y) + float(wf.size.height))
    x0 = max(0, min(img_w - 1, int(round(left_pt * scale_x))))
    y0 = max(0, min(img_h - 1, int(round(top_pt * scale_y))))
    x1 = max(x0 + 1, min(img_w, int(round((left_pt + float(wf.size.width)) * scale_x))))
    y1 = max(y0 + 1, min(img_h, int(round((top_pt + float(wf.size.height)) * scale_y))))

    crop = img.crop((x0, y0, x1, y1))
    cw, ch = crop.size
    # Sample interior away from rounded borders and top traffic lights.
    margin_x = max(4, cw // 20)
    margin_y = max(4, ch // 12)
    left_box = crop.crop((margin_x, margin_y, max(margin_x + 1, cw // 2 - margin_x), max(margin_y + 1, ch - margin_y)))
    right_box = crop.crop((min(cw - 1, cw // 2 + margin_x), margin_y, max(cw // 2 + margin_x + 1, cw - margin_x), max(margin_y + 1, ch - margin_y)))

    lpix = list(left_box.getdata())
    rpix = list(right_box.getdata())
    lr = sum(p[0] for p in lpix) / max(1, len(lpix))
    lg = sum(p[1] for p in lpix) / max(1, len(lpix))
    lb = sum(p[2] for p in lpix) / max(1, len(lpix))
    magenta_score = (lr + lb) / 2.0 - lg

    rr = sum(p[0] for p in rpix) / max(1, len(rpix))
    rg = sum(p[1] for p in rpix) / max(1, len(rpix))
    rb = sum(p[2] for p in rpix) / max(1, len(rpix))
    full_pix = list(crop.getdata())
    full_orange = sum(1 for r, g, b in full_pix if r > 180 and 80 < g < 165 and b < 90)
    r_orange = sum(1 for r, g, b in rpix if r > 180 and 80 < g < 165 and b < 90)
    return {
        "screen_img": f"{img_w}x{img_h}",
        "crop_box": [x0, y0, x1, y1],
        "scale": round(scale_x, 2),
        "left_rgb": [round(lr, 1), round(lg, 1), round(lb, 1)],
        "left_magenta_score": round(magenta_score, 1),
        "right_rgb": [round(rr, 1), round(rg, 1), round(rb, 1)],
        "right_orange_ratio": round(r_orange / max(1, len(rpix)), 4),
        "full_orange_ratio": round(full_orange / max(1, len(full_pix)), 4),
    }


def _find_ns_window_and_wk(py_win: object, appkit: object) -> tuple[object | None, object | None]:
    ns_win = getattr(py_win, "native", None)
    if ns_win is None:
        app = appkit.NSApplication.sharedApplication()
        wins = list(app.windows())
        ns_win = wins[0] if wins else None
    wk = None
    try:
        from webview.platforms.cocoa import BrowserView

        bv = BrowserView.instances.get(py_win.uid)
        if bv is not None:
            wk = getattr(bv, "webview", None)
    except Exception:
        wk = None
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


def _make_magenta_backdrop(ns_win: object, appkit: object) -> object | None:
    try:
        frame = ns_win.frame()
        pad = 24.0
        bf = appkit.NSMakeRect(
            float(frame.origin.x) - pad,
            float(frame.origin.y) - pad,
            float(frame.size.width) + pad * 2.0,
            float(frame.size.height) + pad * 2.0,
        )
        style = getattr(appkit, "NSWindowStyleMaskBorderless", 0)
        backing = getattr(appkit, "NSBackingStoreBuffered", 2)
        bg_win = appkit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            bf, style, backing, False
        )
        bg_win.setOpaque_(True)
        bg_win.setBackgroundColor_(appkit.NSColor.colorWithSRGBRed_green_blue_alpha_(1.0, 0.0, 1.0, 1.0))
        bg_win.setHasShadow_(False)
        bg_win.orderWindow_relativeTo_(getattr(appkit, "NSWindowBelow", -1), ns_win.windowNumber())
        return bg_win
    except Exception:
        return None


def _take_wk_snapshot(wk: object, appkit: object, timeout: float = 8.0) -> dict[str, Any]:
    from PyObjCTools import AppHelper

    done = threading.Event()
    box: dict[str, Any] = {}

    def _cb(image: object, error: object) -> None:
        try:
            if error is not None:
                box["error"] = str(error)
            elif image is None:
                box["error"] = "snapshot returned None"
            else:
                tiff = image.TIFFRepresentation()
                rep = appkit.NSBitmapImageRep.imageRepWithData_(tiff)
                png_data = rep.representationUsingType_properties_(appkit.NSBitmapImageFileTypePNG, None)
                box["analysis"] = _analyze_snapshot_bytes(bytes(png_data))
        except Exception as exc:
            box["error"] = str(exc)
        finally:
            done.set()

    def _invoke() -> None:
        try:
            wk.takeSnapshotWithConfiguration_completionHandler_(None, _cb)
        except Exception as exc:
            box["error"] = str(exc)
            done.set()

    AppHelper.callAfter(_invoke)
    if not done.wait(timeout=timeout):
        return {"error": "takeSnapshot timeout"}
    return box.get("analysis", {"error": box.get("error", "unknown")})


def _collect_measurements(
    recipe: str,
    py_win: object,
    appkit: object,
    ping_state: dict[str, Any],
    draws_bg_ok: bool | None,
    *,
    is_camup: bool = False,
) -> dict[str, Any]:
    from PyObjCTools import AppHelper

    result: dict[str, Any] = {"recipe": recipe, "ping": dict(ping_state), "draws_bg_ok": draws_bg_ok}
    ns_win, wk = _find_ns_window_and_wk(py_win, appkit)
    if ns_win is None or wk is None:
        result["error"] = f"missing ns_win={ns_win is not None} wk={wk is not None}"
        return result

    info_done = threading.Event()
    bg_holder: list[object] = []

    def _inspect_on_main() -> None:
        try:
            bg_win = _make_magenta_backdrop(ns_win, appkit)
            if bg_win is not None:
                bg_holder.append(bg_win)
            ns_win.makeKeyAndOrderFront_(None)
            appkit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
            cv = ns_win.contentView()
            subs = [type(s).__name__ for s in list(cv.subviews())] if cv is not None and hasattr(cv, "subviews") else []
            wf = wk.frame()
            cf = cv.frame() if cv is not None else None
            sup = wk.superview()
            result["view_info"] = {
                "content_view": type(cv).__name__ if cv is not None else None,
                "content_size": f"{cf.size.width:.0f}x{cf.size.height:.0f}" if cf is not None else None,
                "subviews": subs,
                "wk_class": type(wk).__name__,
                "wk_frame": f"{wf.size.width:.0f}x{wf.size.height:.0f}",
                "wk_superview": type(sup).__name__ if sup is not None else None,
                "wk_has_window": wk.window() is not None,
                "wk_url": str(wk.URL()) if wk.URL() is not None else None,
                "wk_loading": bool(wk.isLoading()),
                "win_opaque": bool(ns_win.isOpaque()),
                "backdrop_created": bg_win is not None,
            }
        except Exception as exc:
            result["view_info_error"] = str(exc)
        finally:
            info_done.set()

    AppHelper.callAfter(_inspect_on_main)
    info_done.wait(timeout=5.0)
    time.sleep(1.0)

    if is_camup:
        try:
            js_info = py_win.evaluate_js(
                """(function() {
                    var r = document.getElementById('root');
                    var rect = r ? r.getBoundingClientRect() : null;
                    return {
                        title: document.title,
                        text: (document.body.innerText || '').slice(0, 140),
                        dataset: {
                            theme: document.documentElement.dataset.theme || '',
                            material: document.documentElement.dataset.material || '',
                            nativeGlass: document.documentElement.dataset.nativeGlass || '',
                            macTitlebar: document.documentElement.dataset.macTitlebar || ''
                        },
                        rootRect: rect ? Math.round(rect.width) + 'x' + Math.round(rect.height) : null
                    };
                })()"""
            )
            result["dom"] = js_info
        except Exception as exc:
            result["dom_error"] = str(exc)

    result["wk_snapshot"] = _take_wk_snapshot(wk, appkit)

    with tempfile.TemporaryDirectory() as tmp:
        cap_path = Path(tmp) / "screen.png"
        proc = subprocess.run(
            ["screencapture", "-x", str(cap_path)],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode == 0 and cap_path.is_file() and cap_path.stat().st_size > 0:
            try:
                result["screen_capture"] = _analyze_screencapture(cap_path, ns_win, appkit)
            except Exception as exc:
                result["screen_capture_error"] = str(exc)
        else:
            result["screen_capture_error"] = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()

    def _cleanup_bg() -> None:
        for bg_win in bg_holder:
            try:
                bg_win.close()
            except Exception as exc:
                print(f"[CamUP probe] backdrop close failed: {exc}", file=sys.stderr, flush=True)

    AppHelper.callAfter(_cleanup_bg)
    return result


def _run_synthetic_recipe(recipe: str) -> None:
    import AppKit
    import webview
    from PyObjCTools import AppHelper

    from backend.desktop import _configure_mac_window_vibrancy

    srv, url, ping_state = _start_probe_server()
    use_native_vibrancy = recipe == "R3_pywebview_native_vibrancy"
    use_transparent = recipe == "R3_pywebview_native_vibrancy"
    loaded_ev = threading.Event()
    draws_bg_box: list[bool | None] = [None]

    win = webview.create_window(
        f"CamUP Probe {recipe}",
        url=url,
        x=WIN_X,
        y=WIN_Y,
        width=WIN_W,
        height=WIN_H,
        frameless=True,
        transparent=use_transparent,
        vibrancy=use_native_vibrancy,
        easy_drag=False,
    )

    def _apply_recipe_hook() -> None:
        if recipe == "R0_opaque_baseline":
            return

        def _on_main() -> None:
            ns_win, wk = _find_ns_window_and_wk(win, AppKit)
            if ns_win is None or wk is None:
                return
            bg_color = AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(19 / 255.0, 18 / 255.0, 16 / 255.0, 1.0)
            clear_color = AppKit.NSColor.clearColor()
            resize_mask = getattr(AppKit, "NSViewWidthSizable", 2) | getattr(AppKit, "NSViewHeightSizable", 16)
            ns_window_above = getattr(AppKit, "NSWindowAbove", 1)

            if recipe == "R1_current_sibling":
                _r, _v, ok = _configure_mac_window_vibrancy(
                    ns_win,
                    wk,
                    AppKit,
                    theme="dark",
                    material="acrylic",
                    bg_color=bg_color,
                    clear_color=clear_color,
                )
                draws_bg_box[0] = ok
            elif recipe == "R2_sibling_root_wantslayer":
                cv = ns_win.contentView()
                root = None
                vev = None
                if cv is not None and cv is not wk and not isinstance(cv, AppKit.NSVisualEffectView):
                    subs = list(cv.subviews())
                    vev = next((s for s in subs if isinstance(s, AppKit.NSVisualEffectView)), None)
                    if vev is not None and any(s is wk for s in subs):
                        root = cv
                if root is None or vev is None:
                    rf = cv.frame() if cv is not None else ns_win.contentLayoutRect()
                    root = AppKit.NSView.alloc().initWithFrame_(rf)
                    root.setAutoresizingMask_(resize_mask)
                    root.setWantsLayer_(True)
                    ns_win.setContentView_(root)
                    if wk.superview() is not None and wk.superview() != root:
                        wk.removeFromSuperview()
                    bounds = root.bounds()
                    vev = AppKit.NSVisualEffectView.alloc().initWithFrame_(bounds)
                    vev.setAutoresizingMask_(resize_mask)
                    vev.setWantsLayer_(True)
                    root.addSubview_(vev)
                    wk.setFrame_(bounds)
                    wk.setAutoresizingMask_(resize_mask)
                    root.addSubview_positioned_relativeTo_(wk, ns_window_above, vev)
                ns_win.setOpaque_(False)
                ns_win.setHasShadow_(True)
                ns_win.setBackgroundColor_(clear_color)
                vev.setMaterial_(getattr(AppKit, "NSVisualEffectMaterialHUDWindow", 13))
                vev.setBlendingMode_(getattr(AppKit, "NSVisualEffectBlendingModeBehindWindow", 0))
                vev.setState_(getattr(AppKit, "NSVisualEffectStateActive", 1))
                vev.setHidden_(False)
                wk.setValue_forKey_(False, "drawsBackground")
                if hasattr(wk, "setUnderPageBackgroundColor_"):
                    wk.setUnderPageBackgroundColor_(clear_color)
                draws_bg_box[0] = True
            elif recipe == "R3_pywebview_native_vibrancy":
                ns_win.setHasShadow_(True)
                ns_win.setBackgroundColor_(clear_color)
                for sub in list(wk.subviews()):
                    if isinstance(sub, AppKit.NSVisualEffectView):
                        sub.setMaterial_(getattr(AppKit, "NSVisualEffectMaterialHUDWindow", 13))
                        sub.setBlendingMode_(getattr(AppKit, "NSVisualEffectBlendingModeBehindWindow", 0))
                        sub.setState_(getattr(AppKit, "NSVisualEffectStateActive", 1))
                try:
                    wk.setValue_forKey_(False, "drawsBackground")
                    draws_bg_box[0] = True
                except Exception:
                    draws_bg_box[0] = False
            elif recipe == "R4_opaque_win_sibling_vev":
                cv = ns_win.contentView()
                root = None
                vev = None
                if cv is not None and cv is not wk and not isinstance(cv, AppKit.NSVisualEffectView):
                    subs = list(cv.subviews())
                    vev = next((s for s in subs if isinstance(s, AppKit.NSVisualEffectView)), None)
                    if vev is not None and any(s is wk for s in subs):
                        root = cv
                if root is None or vev is None:
                    rf = cv.frame() if cv is not None else ns_win.contentLayoutRect()
                    root = AppKit.NSView.alloc().initWithFrame_(rf)
                    root.setAutoresizingMask_(resize_mask)
                    root.setWantsLayer_(True)
                    ns_win.setContentView_(root)
                    if wk.superview() is not None and wk.superview() != root:
                        wk.removeFromSuperview()
                    bounds = root.bounds()
                    vev = AppKit.NSVisualEffectView.alloc().initWithFrame_(bounds)
                    vev.setAutoresizingMask_(resize_mask)
                    vev.setWantsLayer_(True)
                    root.addSubview_(vev)
                    wk.setFrame_(bounds)
                    wk.setAutoresizingMask_(resize_mask)
                    root.addSubview_positioned_relativeTo_(wk, ns_window_above, vev)
                ns_win.setOpaque_(True)
                ns_win.setHasShadow_(True)
                vev.setMaterial_(getattr(AppKit, "NSVisualEffectMaterialHUDWindow", 13))
                vev.setBlendingMode_(getattr(AppKit, "NSVisualEffectBlendingModeBehindWindow", 0))
                vev.setState_(getattr(AppKit, "NSVisualEffectStateActive", 1))
                vev.setHidden_(False)
                wk.setValue_forKey_(False, "drawsBackground")
                if hasattr(wk, "setUnderPageBackgroundColor_"):
                    wk.setUnderPageBackgroundColor_(clear_color)
                draws_bg_box[0] = True

        AppHelper.callAfter(_on_main)

    win.events.before_show += _apply_recipe_hook
    win.events.shown += _apply_recipe_hook
    win.events.loaded += lambda: (loaded_ev.set(), _apply_recipe_hook())

    def _worker() -> None:
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if ping_state.get("received") and loaded_ev.is_set():
                break
            time.sleep(0.1)
        time.sleep(1.5)
        try:
            res = _collect_measurements(recipe, win, AppKit, ping_state, draws_bg_box[0], is_camup=False)
        except Exception as exc:
            res = {"recipe": recipe, "error": str(exc)}
        print(f"PROBE_RESULT {json.dumps(res)}", flush=True)
        try:
            srv.shutdown()
        except Exception as exc:
            print(f"[CamUP probe] server shutdown failed: {exc}", file=sys.stderr, flush=True)
        os._exit(0)

    threading.Thread(target=_worker, daemon=True).start()
    webview.start(gui="cocoa", private_mode=True)


def _run_camup_real_recipe() -> None:
    import AppKit
    import uvicorn

    from backend.api import create_app
    from backend.desktop import DesktopWindow

    with tempfile.TemporaryDirectory() as tmp:
        os.environ["CAMUP_DATA_DIR"] = str(Path(tmp) / "data")
        os.environ["CAMUP_DISABLE_USB_WATCHER"] = "1"
        os.environ["CAMUP_DISABLE_UPDATE_CHECK"] = "1"
        port = 18791
        url = f"http://127.0.0.1:{port}"
        desktop = DesktopWindow(url=url, start_hidden=False)
        desktop._theme = "dark"
        desktop._material = "acrylic"

        app = create_app(on_apply_appearance=desktop.apply_appearance)
        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", log_config=None)
        server = uvicorn.Server(config)
        server_thread = threading.Thread(target=server.run, daemon=True)
        server_thread.start()
        deadline = time.monotonic() + 10.0
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.05)

        def _worker() -> None:
            wait_end = time.monotonic() + 10.0
            while desktop._window is None and time.monotonic() < wait_end:
                time.sleep(0.1)
            time.sleep(4.0)
            try:
                res = _collect_measurements(
                    "R5_camup_real_frontend",
                    desktop._window,
                    AppKit,
                    {"received": server.started},
                    True,
                    is_camup=True,
                )
            except Exception as exc:
                res = {"recipe": "R5_camup_real_frontend", "error": str(exc)}
            print(f"PROBE_RESULT {json.dumps(res)}", flush=True)
            server.should_exit = True
            os._exit(0)

        threading.Thread(target=_worker, daemon=True).start()
        desktop.run_blocking()


def main() -> int:
    parser = argparse.ArgumentParser(description="Empirical macOS WKWebView vibrancy probe.")
    parser.add_argument("--recipe", choices=RECIPES)
    args = parser.parse_args()

    if sys.platform != "darwin":
        print("This probe only runs on macOS (darwin).")
        return 0

    if args.recipe:
        if args.recipe == "R5_camup_real_frontend":
            _run_camup_real_recipe()
        else:
            _run_synthetic_recipe(args.recipe)
        return 0

    print("=== macOS WKWebView Vibrancy Probe ===", flush=True)
    failures = 0
    results_by_recipe: dict[str, dict[str, Any]] = {}
    for recipe in RECIPES:
        print(f"--- Running {recipe} ---", flush=True)
        try:
            proc = subprocess.run(
                [sys.executable, "-B", str(Path(__file__).resolve()), "--recipe", recipe],
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
            )
            combined = "\n".join(part for part in (proc.stdout, proc.stderr) if part).strip()
            for line in combined.splitlines():
                if line.startswith("PROBE_RESULT "):
                    try:
                        results_by_recipe[recipe] = json.loads(line[len("PROBE_RESULT "):])
                    except json.JSONDecodeError as exc:
                        print(
                            f"[CamUP probe] malformed PROBE_RESULT JSON for {recipe}: {exc}",
                            file=sys.stderr,
                            flush=True,
                        )
                        failures += 1
                if line.startswith("PROBE_RESULT ") or "[CamUP macOS]" in line or "Traceback" in line or "Error" in line:
                    print(line, flush=True)
            if proc.returncode != 0:
                print(f"PROBE_RESULT {json.dumps({'recipe': recipe, 'exit_code': proc.returncode})}", flush=True)
                failures += 1
        except subprocess.TimeoutExpired:
            print(f"PROBE_RESULT {json.dumps({'recipe': recipe, 'error': 'subprocess timeout'})}", flush=True)
            failures += 1

    r5 = results_by_recipe.get("R5_camup_real_frontend")
    if not r5:
        print("R5_ASSERT_FAIL: missing R5_camup_real_frontend result", flush=True)
        failures += 1
    else:
        vi = r5.get("view_info") or {}
        subs = vi.get("subviews") or []
        dom = r5.get("dom") or {}
        sc = r5.get("screen_capture") or {}
        checks = []
        if "NSVisualEffectView" not in subs:
            checks.append(f"missing NSVisualEffectView in subviews={subs}")
        if not any(("WebKitHost" in s or "WKWebView" in s) for s in subs):
            checks.append(f"missing WebKitHost/WKWebView in subviews={subs}")
        wk_frame = str(vi.get("wk_frame") or "")
        if "x" not in wk_frame:
            checks.append(f"invalid wk_frame={wk_frame!r}")
        else:
            try:
                ww, wh = (int(v) for v in wk_frame.split("x", 1))
                if abs(ww - 1240) > 20 or abs(wh - 820) > 20:
                    checks.append(f"wk_frame={wk_frame!r} not within 20px of 1240x820")
            except ValueError:
                checks.append(f"non-integer wk_frame={wk_frame!r}")
        root_rect = str(dom.get("rootRect") or "")
        if "x" not in root_rect:
            checks.append(f"invalid rootRect={root_rect!r}")
        else:
            try:
                rw, rh = (int(v) for v in root_rect.split("x", 1))
                if abs(rw - 1240) > 20 or abs(rh - 820) > 20:
                    checks.append(f"rootRect={root_rect!r} not within 20px of 1240x820")
            except ValueError:
                checks.append(f"non-integer rootRect={root_rect!r}")
        full_orange = float(sc.get("full_orange_ratio") or 0.0)
        if full_orange <= 0.002:
            checks.append(f"full_orange_ratio={full_orange} <= 0.002")
        if checks:
            print(f"R5_ASSERT_FAIL: {'; '.join(checks)}", flush=True)
            failures += 1
        else:
            print(
                f"R5_ASSERT_PASS: subviews={subs} wk_frame={vi.get('wk_frame')} "
                f"rootRect={root_rect} full_orange_ratio={full_orange}",
                flush=True,
            )

    print(f"=== Probe complete (failures={failures}) ===", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
