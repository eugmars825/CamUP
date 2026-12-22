"""Windows HKCU Run-key autostart toggle for silent CamUP tray startup."""

from __future__ import annotations

import sys
from pathlib import Path

from .config import ROOT_DIR

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_VALUE_NAME = "CamUP"


def get_startup_command(
    root_dir: Path = ROOT_DIR,
    frozen: bool | None = None,
    executable: str | None = None,
) -> str:
    is_frozen = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    if is_frozen:
        exe_path = Path(executable or sys.executable).resolve()
        return f'"{exe_path}" --mode app --silent'
    vbs_path = root_dir / "Launch_CamUP_Silent.vbs"
    return f'wscript.exe "{vbs_path}"'


def get_autostart_status(
    key_path: str = RUN_KEY_PATH,
    value_name: str = APP_VALUE_NAME,
) -> dict[str, object]:
    if sys.platform != "win32":
        return {"supported": False, "enabled": False, "command": ""}
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, value_name)
            return {"supported": True, "enabled": bool(val), "command": str(val)}
    except FileNotFoundError:
        return {"supported": True, "enabled": False, "command": ""}
    except OSError as exc:
        return {"supported": True, "enabled": False, "command": "", "error": str(exc)}


def set_autostart(
    enabled: bool,
    root_dir: Path = ROOT_DIR,
    key_path: str = RUN_KEY_PATH,
    value_name: str = APP_VALUE_NAME,
) -> dict[str, object]:
    if sys.platform != "win32":
        return {"supported": False, "enabled": False, "command": ""}
    import winreg

    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            cmd = get_startup_command(root_dir)
            winreg.SetValueEx(key, value_name, 0, winreg.REG_SZ, cmd)
            return {"supported": True, "enabled": True, "command": cmd}
        try:
            winreg.DeleteValue(key, value_name)
        except FileNotFoundError:
            pass
        return {"supported": True, "enabled": False, "command": ""}
