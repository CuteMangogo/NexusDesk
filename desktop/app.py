"""NexusDesk v2 main desktop entry point.

Enables Windows Per-Monitor DPI Awareness V2 BEFORE Qt initializes so Win32
window coordinates match physical pixels 1:1 with zero scaling drift.
"""

from __future__ import annotations

import argparse
import os
import sys
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# MUST run before QApplication is created!
from desktop.win32_host import enable_per_monitor_dpi_v2

enable_per_monitor_dpi_v2()

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from desktop.icons import make_nexus_logo
from desktop.main_window import NexusMainWindow
from hub import DEFAULT_HOST, DEFAULT_PORT
from hub.server import NexusHubServer


def _load_window_icon() -> QIcon:
    ico = PROJECT_ROOT / "desktop" / "assets" / "nexus_desk.ico"
    if ico.exists():
        return QIcon(str(ico))
    png = PROJECT_ROOT / "desktop" / "assets" / "nexus_desk_icon.png"
    if png.exists():
        return QIcon(str(png))
    return QIcon(make_nexus_logo(32))


def _is_hub_alive(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url.rstrip('/')}/api/health", timeout=0.8) as resp:
            return resp.status == 200
    except Exception:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="NexusDesk Desktop Workbench v2")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-auto-attach", action="store_true", help="Start without binding external windows")
    args = parser.parse_args()

    hub_url = os.environ.get("NEXUS_HUB_URL") or f"http://{args.host}:{args.port}"
    embedded_hub: NexusHubServer | None = None

    if not _is_hub_alive(hub_url):
        embedded_hub = NexusHubServer(host=args.host, port=args.port, enable_local_discovery=True)
        embedded_hub.start_in_thread()
        hub_url = embedded_hub.base_url

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName("NexusDesk")
    app.setOrganizationName("NexusDesk")
    app.setWindowIcon(_load_window_icon())

    win = NexusMainWindow(hub_url=hub_url, auto_attach=not args.no_auto_attach)
    win.show()

    try:
        return int(app.exec())
    finally:
        if embedded_hub is not None:
            embedded_hub.stop()


if __name__ == "__main__":
    raise SystemExit(main())
