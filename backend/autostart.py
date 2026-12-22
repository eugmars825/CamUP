"""Login autostart toggle for Windows HKCU Run key and macOS LaunchAgent plist."""

from __future__ import annotations

import os
import plistlib
import shlex
import sys
from pathlib import Path

from .config import ROOT_DIR

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_VALUE_NAME = "CamUP"
MAC_AGENT_LABEL = "com.camup.agent"


def default_mac_plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{MAC_AGENT_LABEL}.plist"


def get_startup_command(
    root_dir: Path = ROOT_DIR,
    frozen: bool | None = None,
    executable: str | None = None,
    platform: str | None = None,
) -> str:
    plat = platform or sys.platform
    is_frozen = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    exe_str = executable or sys.executable
    if plat == "darwin":
        app_exe = os.environ.get("CAMUP_APP_EXECUTABLE", "").strip()
        if is_frozen:
            return f'"{exe_str}" --mode app --silent'
        if executable is None and app_exe:
            return f'"{app_exe}" --mode app --silent'
        return f'"{exe_str}" -m backend.main --mode app --silent'
    if is_frozen:
        exe_path = Path(exe_str).resolve()
        return f'"{exe_path}" --mode app --silent'
    vbs_path = root_dir / "Launch_CamUP_Silent.vbs"
    return f'wscript.exe "{vbs_path}"'


def _mac_program_args(
    frozen: bool | None = None,
    executable: str | None = None,
) -> list[str]:
    is_frozen = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    exe_str = executable or sys.executable
    if is_frozen:
        return [exe_str, "--mode", "app", "--silent"]
    app_exe = os.environ.get("CAMUP_APP_EXECUTABLE", "").strip()
    if executable is None and app_exe:
        return [app_exe, "--mode", "app", "--silent"]
    return [exe_str, "-m", "backend.main", "--mode", "app", "--silent"]


def get_autostart_status(
    key_path: str = RUN_KEY_PATH,
    value_name: str = APP_VALUE_NAME,
    plist_path: Path | None = None,
    platform: str | None = None,
) -> dict[str, object]:
    plat = platform or sys.platform
    if plat == "darwin":
        target = plist_path or default_mac_plist_path()
        if not target.is_file():
            return {"supported": True, "enabled": False, "command": "", "platform": plat}
        try:
            data = plistlib.loads(target.read_bytes())
            args = data.get("ProgramArguments") or []
            cmd = " ".join(shlex.quote(str(a)) for a in args) if isinstance(args, list) else str(target)
            return {"supported": True, "enabled": True, "command": cmd, "platform": plat}
        except (OSError, plistlib.InvalidFileException) as exc:
            return {"supported": True, "enabled": False, "command": "", "platform": plat, "error": str(exc)}

    if plat != "win32":
        return {"supported": False, "enabled": False, "command": "", "platform": plat}

    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, value_name)
            return {"supported": True, "enabled": bool(val), "command": str(val), "platform": plat}
    except FileNotFoundError:
        return {"supported": True, "enabled": False, "command": "", "platform": plat}
    except OSError as exc:
        return {"supported": True, "enabled": False, "command": "", "platform": plat, "error": str(exc)}


def set_autostart(
    enabled: bool,
    root_dir: Path = ROOT_DIR,
    key_path: str = RUN_KEY_PATH,
    value_name: str = APP_VALUE_NAME,
    plist_path: Path | None = None,
    platform: str | None = None,
) -> dict[str, object]:
    plat = platform or sys.platform
    if plat == "darwin":
        target = plist_path or default_mac_plist_path()
        if enabled:
            args = _mac_program_args()
            payload = {
                "Label": MAC_AGENT_LABEL,
                "ProgramArguments": args,
                "RunAtLoad": True,
                "WorkingDirectory": str(root_dir),
            }
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(plistlib.dumps(payload))
            cmd = " ".join(shlex.quote(a) for a in args)
            return {"supported": True, "enabled": True, "command": cmd, "platform": plat}
        target.unlink(missing_ok=True)
        return {"supported": True, "enabled": False, "command": "", "platform": plat}

    if plat != "win32":
        return {"supported": False, "enabled": False, "command": "", "platform": plat}

    import winreg

    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            cmd = get_startup_command(root_dir, platform=plat)
            winreg.SetValueEx(key, value_name, 0, winreg.REG_SZ, cmd)
            return {"supported": True, "enabled": True, "command": cmd, "platform": plat}
        try:
            winreg.DeleteValue(key, value_name)
        except FileNotFoundError:
            pass
        return {"supported": True, "enabled": False, "command": "", "platform": plat}
