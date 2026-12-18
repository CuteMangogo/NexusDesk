"""Create/update Windows Desktop shortcut (.lnk) for NexusDesk with custom 3D icon."""

from __future__ import annotations

import ctypes
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LAUNCHER = PROJECT_ROOT / "scripts" / "launch_nexus.pyw"
CUSTOM_ICO = PROJECT_ROOT / "desktop" / "assets" / "nexus_desk.ico"


def find_pythonw() -> Path:
    exe = Path(sys.executable)
    pw = exe.with_name("pythonw.exe")
    return pw if pw.exists() else exe


def create_desktop_shortcut() -> Path:
    desktop = Path.home() / "Desktop"
    lnk_path = desktop / "NexusDesk 跨端协作工作台.lnk"
    pythonw = find_pythonw()
    icon_loc = f"{str(CUSTOM_ICO)},0" if CUSTOM_ICO.exists() else "shell32.dll,21"
    ps_script = f"""
$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut('{str(lnk_path).replace("'", "''")}')
$Shortcut.TargetPath = '{str(pythonw).replace("'", "''")}'
$Shortcut.Arguments = '"{str(LAUNCHER)}"'
$Shortcut.WorkingDirectory = '{str(PROJECT_ROOT).replace("'", "''")}'
$Shortcut.Description = 'NexusDesk · DSH · Antigravity · Gemini 跨端协作工作台'
$Shortcut.IconLocation = '{icon_loc.replace("'", "''")}'
$Shortcut.Save()
"""
    subprocess.run(["powershell", "-NoProfile", "-Command", ps_script], check=True)
    # Notify Windows Explorer to immediately refresh Desktop shortcut icon cache
    try:
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
    except Exception:
        pass
    return lnk_path


if __name__ == "__main__":
    out = create_desktop_shortcut()
    print(f"[OK] Updated Desktop shortcut: {out} (icon: {CUSTOM_ICO if CUSTOM_ICO.exists() else 'default'})")
