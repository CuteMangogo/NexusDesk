"""Unified-Taskbar Win32 Stacked-Tab Host for DSH, Antigravity, and Gemini (v4).

Key guarantees:
  1. Single Taskbar Icon & Single Alt+Tab Entry:
     ALL attached windows (active AND inactive) are owned by NexusDesk (GWLP_HWNDPARENT)
     with WS_EX_APPWINDOW removed; inactive tabs are cleanly SW_HIDE'd so DSH, Antigravity,
     and Gemini merge completely into NexusDesk until torn out by dragging a tab or detaching.
  2. Crash-Safe Recovery Journal (~/.nexus-desk/managed_hwnds.json):
     Every attached HWND's original style/exstyle/owner is persisted on disk. Normal exit,
     atexit, or next-launch recovery guarantees no window is ever left hidden.
  3. Per-Monitor DPI v2 + direct GetWindowRect(stage_hwnd) + DWM shadow margin compensation.
  4. Real window dark/light detection (DWM attribute + safe luminance pixel probe) so
     NexusDesk automatically switches to Dark Studio when hosting an all-dark app window!
"""

from __future__ import annotations

import atexit
import ctypes
import ctypes.wintypes as wt
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from hub.store import default_data_dir

IS_WINDOWS = os.name == "nt"

APP_SLOTS: tuple[str, ...] = ("dsh", "antigravity", "gemini")

APP_META: dict[str, dict[str, str]] = {
    "dsh": {
        "name": "DSH",
        "full_name": "DeepSeek Harness",
        "accent": "#2563EB",
        "shortcut": "Ctrl+1",
    },
    "antigravity": {
        "name": "Antigravity",
        "full_name": "Antigravity (反重力)",
        "accent": "#7C3AED",
        "shortcut": "Ctrl+2",
    },
    "gemini": {
        "name": "Gemini",
        "full_name": "Google Gemini",
        "accent": "#0891B2",
        "shortcut": "Ctrl+3",
    },
}

DEFAULT_APP_EXES: dict[str, list[Path]] = {
    "dsh": [
        Path.home() / "AppData" / "Local" / "Programs" / "DeepSeek Harness" / "DeepSeek Harness.exe",
    ],
    "antigravity": [
        Path.home() / "AppData" / "Local" / "Programs" / "antigravity" / "Antigravity.exe",
    ],
    "gemini": [
        Path.home() / "AppData" / "Local" / "Google" / "Gemini" / "Gemini.exe",
        Path.home() / "AppData" / "Local" / "Google" / "Gemini" / "GeminiAppLauncher.exe",
    ],
}

APP_PROCESS_MATCHERS: dict[str, tuple[str, ...]] = {
    "dsh": ("deepseek harness.exe",),
    "antigravity": ("antigravity.exe",),
    "gemini": ("gemini.exe",),
}

# Win32 constants
GWL_STYLE = -16
GWL_EXSTYLE = -20
GWLP_HWNDPARENT = -8

WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
WS_POPUP = 0x80000000
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_SYSMENU = 0x00080000
WS_BORDER = 0x00800000

WS_EX_DLGMODALFRAME = 0x00000001
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_WINDOWEDGE = 0x00000100
WS_EX_CLIENTEDGE = 0x00000200
WS_EX_STATICEDGE = 0x00020000
WS_EX_APPWINDOW = 0x00040000

WM_ACTIVATE = 0x0006
WM_ACTIVATEAPP = 0x001C
WM_NCACTIVATE = 0x0086
WM_HOTKEY = 0x0312
GA_ROOT = 2

MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000

SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
SW_SHOW = 5
SW_RESTORE = 9

HWND_TOP = 0
HWND_BOTTOM = 1
HWND_NOTOPMOST = -2

VK_LBUTTON = 0x01
VK_RBUTTON = 0x02

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040

DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


if IS_WINDOWS:
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    dwmapi = ctypes.windll.dwmapi
    gdi32 = ctypes.windll.gdi32

    _is_64 = ctypes.sizeof(ctypes.c_void_p) == 8
    _GetWindowLongPtr = user32.GetWindowLongPtrW if _is_64 else user32.GetWindowLongW
    _SetWindowLongPtr = user32.SetWindowLongPtrW if _is_64 else user32.SetWindowLongW
    _GetWindowLongPtr.argtypes = [wt.HWND, ctypes.c_int]
    _GetWindowLongPtr.restype = ctypes.c_ssize_t
    _SetWindowLongPtr.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
    _SetWindowLongPtr.restype = ctypes.c_ssize_t

    user32.SetParent.argtypes = [wt.HWND, wt.HWND]
    user32.SetParent.restype = wt.HWND
    user32.IsWindow.argtypes = [wt.HWND]
    user32.IsWindow.restype = wt.BOOL
    user32.IsWindowVisible.argtypes = [wt.HWND]
    user32.IsWindowVisible.restype = wt.BOOL
    user32.IsIconic.argtypes = [wt.HWND]
    user32.IsIconic.restype = wt.BOOL
    user32.IsZoomed.argtypes = [wt.HWND]
    user32.IsZoomed.restype = wt.BOOL
    user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wt.BOOL
    user32.MoveWindow.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.BOOL]
    user32.MoveWindow.restype = wt.BOOL
    user32.SetWindowPos.argtypes = [
        wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT
    ]
    user32.SetWindowPos.restype = wt.BOOL
    user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
    user32.GetWindowRect.restype = wt.BOOL
    user32.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
    user32.GetClientRect.restype = wt.BOOL
    user32.ClientToScreen.argtypes = [wt.HWND, ctypes.POINTER(wt.POINT)]
    user32.ClientToScreen.restype = wt.BOOL
    user32.FindWindowExW.argtypes = [wt.HWND, wt.HWND, wt.LPCWSTR, wt.LPCWSTR]
    user32.FindWindowExW.restype = wt.HWND
    user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
    user32.GetAncestor.restype = wt.HWND
    user32.GetFocus.argtypes = []
    user32.GetFocus.restype = wt.HWND
    user32.SetFocus.argtypes = [wt.HWND]
    user32.SetFocus.restype = wt.HWND
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
    user32.GetCursorPos.restype = wt.BOOL
    user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    user32.PostMessageW.restype = wt.BOOL
    user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    user32.GetWindowThreadProcessId.restype = wt.DWORD
    user32.GetWindowTextLengthW.argtypes = [wt.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wt.HWND
    user32.SetForegroundWindow.argtypes = [wt.HWND]
    user32.SetForegroundWindow.restype = wt.BOOL
    user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
    user32.RegisterHotKey.restype = wt.BOOL
    user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
    user32.UnregisterHotKey.restype = wt.BOOL
    user32.GetDC.argtypes = [wt.HWND]
    user32.GetDC.restype = wt.HDC
    user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
    user32.ReleaseDC.restype = ctypes.c_int
    user32.WindowFromPoint.argtypes = [wt.POINT]
    user32.WindowFromPoint.restype = wt.HWND
    gdi32.GetPixel.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.GetPixel.restype = wt.COLORREF
    gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
    gdi32.CreateCompatibleDC.restype = wt.HDC
    gdi32.DeleteDC.argtypes = [wt.HDC]
    gdi32.DeleteDC.restype = wt.BOOL
    gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
    gdi32.SelectObject.restype = wt.HGDIOBJ
    gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
    gdi32.DeleteObject.restype = wt.BOOL
    gdi32.SetStretchBltMode.argtypes = [wt.HDC, ctypes.c_int]
    gdi32.SetStretchBltMode.restype = ctypes.c_int
    gdi32.StretchBlt.argtypes = [
        wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.DWORD,
    ]
    gdi32.StretchBlt.restype = wt.BOOL
    gdi32.CreateDIBSection.argtypes = [
        wt.HDC, ctypes.c_void_p, wt.UINT, ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD
    ]
    gdi32.CreateDIBSection.restype = wt.HBITMAP

    kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel32.OpenProcess.restype = wt.HANDLE
    kernel32.CloseHandle.argtypes = [wt.HANDLE]
    kernel32.CloseHandle.restype = wt.BOOL
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)
    ]
    kernel32.QueryFullProcessImageNameW.restype = wt.BOOL

    dwmapi.DwmGetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]
    dwmapi.DwmGetWindowAttribute.restype = ctypes.HRESULT

    WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    user32.EnumWindows.argtypes = [WNDENUMPROC, wt.LPARAM]
    user32.EnumWindows.restype = wt.BOOL


def enable_per_monitor_dpi_v2() -> bool:
    if not IS_WINDOWS:
        return False
    try:
        fn = user32.SetProcessDpiAwarenessContext
        fn.argtypes = [ctypes.c_void_p]
        fn.restype = wt.BOOL
        if fn(ctypes.c_void_p(-4)):
            return True
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return True
    except Exception:
        return False


def get_native_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    if not IS_WINDOWS or not hwnd or not user32.IsWindow(hwnd):
        return None
    r = wt.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    return (r.left, r.top, max(0, r.right - r.left), max(0, r.bottom - r.top))


def get_client_size(hwnd: int) -> tuple[int, int] | None:
    """Return exact Win32 physical client area (width, height) of a container HWND."""
    if not IS_WINDOWS or not hwnd or not user32.IsWindow(hwnd):
        return None
    r = wt.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(r)):
        return None
    return (max(0, r.right - r.left), max(0, r.bottom - r.top))


def prepare_host_container(hwnd: int) -> None:
    """Set WS_CLIPCHILDREN | WS_CLIPSIBLINGS on the stage container to prevent Qt overpaint flicker."""
    if not IS_WINDOWS or not hwnd or not user32.IsWindow(hwnd):
        return
    WS_CLIPCHILDREN = 0x02000000
    WS_CLIPSIBLINGS = 0x04000000
    st = int(_GetWindowLongPtr(hwnd, GWL_STYLE))
    if (st & (WS_CLIPCHILDREN | WS_CLIPSIBLINGS)) != (WS_CLIPCHILDREN | WS_CLIPSIBLINGS):
        _SetWindowLongPtr(hwnd, GWL_STYLE, st | WS_CLIPCHILDREN | WS_CLIPSIBLINGS)


def get_nonclient_insets(hwnd: int) -> tuple[int, int, int, int]:
    """Return exact physical (left, top, right, bottom) non-client frame insets of a window.

    Chromium/Electron frameless windows (DSH, Antigravity, Gemini) reserve a ~7-12px non-client
    resize border on left/right/bottom via WM_NCCALCSIZE. Inside a WS_CHILD host, DWM stops
    compositing that non-client border as transparent shadow, turning it into a solid black edge
    unless we offset the child by (-left, -top) and expand by (+left+right, +top+bottom) so the
    clipped viewport crops the non-client frame cleanly outside the visible stage.
    """
    if not IS_WINDOWS or not hwnd or not user32.IsWindow(hwnd) or user32.IsIconic(hwnd):
        return (0, 0, 0, 0)
    wr = wt.RECT()
    cr = wt.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(wr)):
        return (0, 0, 0, 0)
    if not user32.GetClientRect(hwnd, ctypes.byref(cr)):
        return (0, 0, 0, 0)
    pt = wt.POINT(0, 0)
    if not user32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return (0, 0, 0, 0)

    ins_l = pt.x - wr.left
    ins_t = pt.y - wr.top
    ins_r = wr.right - (pt.x + cr.right)
    ins_b = wr.bottom - (pt.y + cr.bottom)

    # Also cross-check Chromium's direct rendering child ("Intermediate D3D Window") in case
    # its client origin sits slightly inside Chrome_WidgetWin_1's window rect.
    d3d = user32.FindWindowExW(hwnd, 0, "Intermediate D3D Window", None)
    if d3d and user32.IsWindow(d3d):
        dr = wt.RECT()
        if user32.GetWindowRect(d3d, ctypes.byref(dr)):
            dl = dr.left - wr.left
            dt = dr.top - wr.top
            dr_r = wr.right - dr.right
            db = wr.bottom - dr.bottom
            if 0 <= dl <= 28:
                ins_l = max(ins_l, dl)
            if 0 <= dt <= 28:
                ins_t = max(ins_t, dt)
            if 0 <= dr_r <= 28:
                ins_r = max(ins_r, dr_r)
            if 0 <= db <= 28:
                ins_b = max(ins_b, db)

    if min(ins_l, ins_t, ins_r, ins_b) < 0 or max(ins_l, ins_t, ins_r, ins_b) > 28:
        return (0, 0, 0, 0)
    return (ins_l, ins_t, ins_r, ins_b)


def reclaim_win32_focus(target_hwnd: int) -> None:
    """Pull Win32 keyboard & IME focus back to a Qt host/dialog HWND from an embedded WS_CHILD.

    When a cross-process WS_CHILD (Electron) receives focus, clicking back into a Qt alien widget
    inside the same top-level QMainWindow does NOT cause Qt to call Win32 SetFocus(main_hwnd)
    because QMainWindow is already the foreground window. Calling SetFocus(target_hwnd) directly
    immediately restores keyboard and Chinese IME typing to NexusDesk.
    """
    if not IS_WINDOWS or not target_hwnd or not user32.IsWindow(target_hwnd):
        return
    if user32.GetFocus() == target_hwnd:
        return
    if user32.GetForegroundWindow() != target_hwnd:
        user32.SetForegroundWindow(target_hwnd)
    user32.SetFocus(target_hwnd)


def focus_embedded_child(owner_hwnd: int, child_hwnd: int, *, bounce_ime: bool = False) -> None:
    """Properly activate and focus a WS_CHILD embedded window and wake up its Windows TSF/IME context.

    When switching back to NexusDesk from another top-level app, Windows activates `owner_hwnd` (Qt6,
    which disables Chinese IME on non-text widgets) while `GetFocus()` can remain stale on `child_hwnd`.
    Calling `SetFocus(child_hwnd)` alone is a no-op if `GetFocus() == child_hwnd`, leaving TSF stuck in
    English mode! Passing `bounce_ime=True` sends WM_ACTIVATEAPP(1) and performs a sub-millisecond
    `SetFocus(owner_hwnd) -> SetFocus(child_hwnd)` transition so Chromium's TSFBridgeImpl receives a
    genuine WM_SETFOCUS and immediately restores Chinese IME input on the first keystroke.
    """
    if not IS_WINDOWS or not owner_hwnd or not child_hwnd:
        return
    if not user32.IsWindow(owner_hwnd) or not user32.IsWindow(child_hwnd):
        return
    if user32.GetForegroundWindow() != owner_hwnd:
        user32.SetForegroundWindow(owner_hwnd)
    user32.PostMessageW(child_hwnd, WM_ACTIVATEAPP, 1, 0)
    user32.PostMessageW(child_hwnd, WM_NCACTIVATE, 1, 0)
    user32.PostMessageW(child_hwnd, WM_ACTIVATE, 1, 0)
    if bounce_ime and user32.GetFocus() == child_hwnd:
        user32.SetFocus(owner_hwnd)
    user32.SetFocus(child_hwnd)


def notify_embedded_child_app_active(child_hwnd: int, active: bool) -> None:
    """Inform an embedded Electron WS_CHILD that its host application activated or deactivated."""
    if not IS_WINDOWS or not child_hwnd or not user32.IsWindow(child_hwnd):
        return
    flag = 1 if active else 0
    user32.PostMessageW(child_hwnd, WM_ACTIVATEAPP, flag, 0)
    user32.PostMessageW(child_hwnd, WM_NCACTIVATE, flag, 0)
    user32.PostMessageW(child_hwnd, WM_ACTIVATE, flag, 0)


# Schmitt-trigger hysteresis thresholds for robust dark/light classification:
#   - Switch light -> dark ONLY when luminance < 85.0
#   - Switch dark -> light ONLY when luminance > 145.0
#   - Hold current theme in the [85.0, 145.0] dead-band (mixed/wallpaper/plugin themes never flicker!)
DARK_ENTER_LUMINANCE = 85.0
LIGHT_ENTER_LUMINANCE = 145.0
INITIAL_DARK_LUMINANCE = 115.0

_SRCCOPY = 0x00CC0020
_COLORONCOLOR = 3
_DIB_RGB_COLORS = 0


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD),
        ("biWidth", wt.LONG),
        ("biHeight", wt.LONG),
        ("biPlanes", wt.WORD),
        ("biBitCount", wt.WORD),
        ("biCompression", wt.DWORD),
        ("biSizeImage", wt.DWORD),
        ("biXPelsPerMeter", wt.LONG),
        ("biYPelsPerMeter", wt.LONG),
        ("biClrUsed", wt.DWORD),
        ("biClrImportant", wt.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", _BITMAPINFOHEADER),
        ("bmiColors", wt.DWORD * 3),
    ]


def classify_luminance_is_dark(luminance: float, current_is_dark: bool | None = None) -> bool:
    """Classify luminance (0..255) with wide Schmitt-trigger hysteresis to prevent light/dark flicker."""
    if current_is_dark is True:
        return False if luminance > LIGHT_ENTER_LUMINANCE else True
    if current_is_dark is False:
        return True if luminance < DARK_ENTER_LUMINANCE else False
    return luminance < INITIAL_DARK_LUMINANCE


def _point_belongs_to_window(px: int, py: int, target_hwnd: int, target_pid: int, root_hwnd: int) -> bool:
    hit = user32.WindowFromPoint(wt.POINT(px, py))
    if not hit:
        return False
    if int(hit) == int(target_hwnd):
        return True
    hit_root = user32.GetAncestor(hit, GA_ROOT)
    if root_hwnd and int(hit_root) != int(root_hwnd):
        return False
    pid = wt.DWORD(0)
    user32.GetWindowThreadProcessId(hit, ctypes.byref(pid))
    return int(pid.value) == target_pid


def sample_window_luminance(hwnd: int, owner_hwnd: int = 0) -> float | None:
    """Sample a 16x16 (256-point) chrome-weighted median luminance of a visible hosted window.

    Guards against occlusion (returns None if NexusDesk is not foreground or another popup/window
    covers the stage) and uses median-of-chrome + median-of-all via a single StretchBlt DIB readback
    so scrolling chat cards, code blocks, or custom theme plugins never cause false readings.
    """
    if not IS_WINDOWS or not hwnd or not user32.IsWindow(hwnd) or not user32.IsWindowVisible(hwnd):
        return None
    if user32.IsIconic(hwnd):
        return None
    if owner_hwnd and user32.GetForegroundWindow() != owner_hwnd:
        return None

    rect = get_native_rect(hwnd)
    if rect is None:
        return None
    x, y, w, h = rect
    if w < 260 or h < 200:
        return None

    # Verify the embedded app is actually visible on screen (not covered by a menu/popup/other app)
    pid_val = wt.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_val))
    target_pid = int(pid_val.value)
    root_hwnd = int(owner_hwnd) if owner_hwnd else int(user32.GetAncestor(hwnd, GA_ROOT) or hwnd)
    anchors = (
        (x + int(w * 0.20), y + int(h * 0.12)),
        (x + int(w * 0.50), y + int(h * 0.50)),
        (x + int(w * 0.80), y + int(h * 0.85)),
    )
    visible_hits = sum(
        1 for ax, ay in anchors if _point_belongs_to_window(ax, ay, hwnd, target_pid, root_hwnd)
    )
    if visible_hits < 2:
        return None

    # Inset 3% on each side to skip borders/scrollbars, capture 16x16 = 256 samples in one blit
    sx = x + int(w * 0.03)
    sy = y + int(h * 0.03)
    sw = max(16, int(w * 0.94))
    sh = max(16, int(h * 0.94))
    grid_w, grid_h = 16, 16

    hdc_scr = user32.GetDC(0)
    if not hdc_scr:
        return None
    hdc_mem = 0
    hbmp = 0
    old_obj = 0
    try:
        hdc_mem = gdi32.CreateCompatibleDC(hdc_scr)
        if not hdc_mem:
            return None
        bmi = _BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = grid_w
        bmi.bmiHeader.biHeight = -grid_h  # top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bits = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(hdc_mem, ctypes.byref(bmi), _DIB_RGB_COLORS, ctypes.byref(bits), None, 0)
        if not hbmp or not bits.value:
            return None
        old_obj = gdi32.SelectObject(hdc_mem, hbmp)
        gdi32.SetStretchBltMode(hdc_mem, _COLORONCOLOR)
        if not gdi32.StretchBlt(hdc_mem, 0, 0, grid_w, grid_h, hdc_scr, sx, sy, sw, sh, _SRCCOPY):
            return None

        byte_count = grid_w * grid_h * 4
        buf = (ctypes.c_ubyte * byte_count)()
        ctypes.memmove(buf, bits, byte_count)
    except Exception:
        return None
    finally:
        if hdc_mem and old_obj:
            gdi32.SelectObject(hdc_mem, old_obj)
        if hbmp:
            gdi32.DeleteObject(hbmp)
        if hdc_mem:
            gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(0, hdc_scr)

    all_lums: list[float] = []
    chrome_lums: list[float] = []
    for row in range(grid_h):
        for col in range(grid_w):
            idx = (row * grid_w + col) * 4
            b = buf[idx]
            g = buf[idx + 1]
            r = buf[idx + 2]
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            all_lums.append(lum)
            # App chrome perimeter (top header, left sidebar, bottom status/input bar):
            # far more stable than center content cards / images / code blocks
            if row < 2 or row >= grid_h - 2 or col < 3:
                chrome_lums.append(lum)

    if not all_lums or not chrome_lums:
        return None
    all_lums.sort()
    chrome_lums.sort()
    med_all = all_lums[len(all_lums) // 2]
    med_chrome = chrome_lums[len(chrome_lums) // 2]
    return 0.6 * med_chrome + 0.4 * med_all


def detect_window_is_dark(
    hwnd: int,
    *,
    current_is_dark: bool | None = None,
    owner_hwnd: int = 0,
) -> bool | None:
    """Detect whether a visible hosted window is dark-themed with anti-flicker hysteresis."""
    if not IS_WINDOWS or not hwnd or not user32.IsWindow(hwnd) or not user32.IsWindowVisible(hwnd):
        return None
    if user32.IsIconic(hwnd):
        return None

    lum = sample_window_luminance(hwnd, owner_hwnd=owner_hwnd)
    if lum is not None:
        return classify_luminance_is_dark(lum, current_is_dark=current_is_dark)

    # If owner_hwnd was supplied and sampling returned None (background/occluded), hold current theme!
    if owner_hwnd:
        return None

    # Fallback to DWM dark mode attribute for non-embedded top-level windows
    try:
        val = ctypes.c_int(0)
        hr = dwmapi.DwmGetWindowAttribute(
            hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(val), ctypes.sizeof(val)
        )
        if hr == 0:
            return bool(val.value)
    except Exception:
        pass
    return None


@dataclass
class WindowCandidate:
    hwnd: int
    pid: int
    exe_name: str
    exe_path: str
    title: str
    width: int
    height: int

    @property
    def label(self) -> str:
        short = self.title if len(self.title) <= 46 else f"{self.title[:43]}..."
        return f"{short}  (PID {self.pid})"


def _get_process_path(pid: int) -> str:
    if not IS_WINDOWS or pid <= 0:
        return ""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        kernel32.CloseHandle(handle)


def _get_window_title(hwnd: int) -> str:
    if not IS_WINDOWS or not hwnd:
        return ""
    n = user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value.strip()


def _get_dwm_invisible_margins(hwnd: int) -> tuple[int, int, int, int]:
    if not IS_WINDOWS or not hwnd or user32.IsIconic(hwnd):
        return (0, 0, 0, 0)
    wr = wt.RECT()
    er = wt.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(wr)):
        return (0, 0, 0, 0)
    hr = dwmapi.DwmGetWindowAttribute(
        hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(er), ctypes.sizeof(er)
    )
    if hr != 0:
        return (0, 0, 0, 0)
    ml = er.left - wr.left
    mt = er.top - wr.top
    mr = wr.right - er.right
    mb = wr.bottom - er.bottom
    if min(ml, mt, mr, mb) < 0 or max(ml, mt, mr, mb) > 24:
        return (0, 0, 0, 0)
    return (ml, mt, mr, mb)


def find_app_windows(
    slot_key: str,
    exclude_pids: set[int] | None = None,
    include_hidden_hwnds: set[int] | None = None,
) -> list[WindowCandidate]:
    """Discover top-level windows belonging to 'dsh', 'antigravity', or 'gemini'."""
    if not IS_WINDOWS:
        return []
    matchers = APP_PROCESS_MATCHERS.get(slot_key, ())
    skip = set(exclude_pids or ())
    skip.add(os.getpid())
    allowed_hidden = include_hidden_hwnds or set()
    found: list[WindowCandidate] = []

    def _cb(hwnd: int, _lp: int) -> bool:
        if not user32.IsWindowVisible(hwnd) and int(hwnd) not in allowed_hidden:
            return True
        pid_val = wt.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_val))
        pid = int(pid_val.value)
        if pid in skip or pid <= 0:
            return True
        title = _get_window_title(hwnd)
        if not title:
            return True
        exe_path = _get_process_path(pid)
        exe_name = Path(exe_path).name.lower() if exe_path else ""
        if matchers and exe_name not in matchers:
            return True
        rect = get_native_rect(hwnd)
        if rect is None:
            return True
        _, _, w, h = rect
        if w < 200 or h < 140:
            return True
        found.append(
            WindowCandidate(
                hwnd=int(hwnd),
                pid=pid,
                exe_name=exe_name,
                exe_path=exe_path,
                title=title,
                width=w,
                height=h,
            )
        )
        return True

    user32.EnumWindows(WNDENUMPROC(_cb), 0)
    found.sort(key=lambda c: c.width * c.height, reverse=True)
    return found


def launch_app(slot_key: str) -> tuple[bool, str]:
    for exe in DEFAULT_APP_EXES.get(slot_key, []):
        if exe.exists():
            try:
                # Use CREATE_NEW_PROCESS_GROUP (not DETACHED_PROCESS) so Electron GUI apps
                # like Gemini.exe always initialize their visible Chromium window reliably.
                flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                subprocess.Popen(
                    [str(exe)],
                    cwd=str(exe.parent),
                    creationflags=flags,
                )
                return True, f"正在启动 {APP_META[slot_key]['full_name']}…"
            except Exception as exc:
                return False, f"启动失败：{exc}"
    return False, f"未在本机默认路径找到 {APP_META[slot_key]['full_name']} 安装文件"


class ManagedWindowSlot:
    """Hosts ONE external window merged completely into NexusDesk's single Taskbar/Alt+Tab identity."""

    def __init__(self, slot_key: str) -> None:
        self.slot_key = slot_key
        self.hwnd: int | None = None
        self.mode: str = "embed"  # "embed" (locked WS_CHILD default) | "sync"
        self.orig_style: int | None = None
        self.orig_exstyle: int | None = None
        self.orig_owner: int | None = None
        self.orig_rect: tuple[int, int, int, int] | None = None
        self._embedded: bool = False
        self._merged_owner: int = 0
        self._last_geom: tuple[int, int, int, int] | None = None

    def is_alive(self) -> bool:
        return bool(IS_WINDOWS and self.hwnd and user32.IsWindow(self.hwnd))

    @property
    def title(self) -> str:
        return _get_window_title(self.hwnd) if self.is_alive() else ""

    def to_recovery_record(self) -> dict | None:
        if not self.is_alive():
            return None
        return {
            "slot": self.slot_key,
            "hwnd": self.hwnd,
            "orig_style": self.orig_style,
            "orig_exstyle": self.orig_exstyle,
            "orig_owner": self.orig_owner,
            "orig_rect": list(self.orig_rect) if self.orig_rect else None,
        }

    def attach(self, hwnd: int, owner_hwnd: int, mode: str = "embed") -> bool:
        if not IS_WINDOWS or not hwnd or not user32.IsWindow(hwnd):
            return False
        if self.hwnd == hwnd:
            self.mode = mode
            if mode == "sync":
                self._apply_taskbar_merge(owner_hwnd)
            return True
        if self.hwnd is not None:
            self.detach(restore_rect=True)

        self.hwnd = int(hwnd)
        self.mode = mode
        self.orig_style = int(_GetWindowLongPtr(self.hwnd, GWL_STYLE))
        self.orig_exstyle = int(_GetWindowLongPtr(self.hwnd, GWL_EXSTYLE))
        self.orig_owner = int(_GetWindowLongPtr(self.hwnd, GWLP_HWNDPARENT))
        self.orig_rect = get_native_rect(self.hwnd)
        self._last_geom = None
        if mode == "sync":
            self._apply_taskbar_merge(owner_hwnd)
        return True

    def _apply_taskbar_merge(self, owner_hwnd: int) -> None:
        """Hide this window's separate Taskbar & Alt+Tab entry by owning it under NexusDesk."""
        if not self.is_alive() or self._embedded or not owner_hwnd:
            return
        if self._merged_owner == owner_hwnd:
            return
        was_visible = bool(user32.IsWindowVisible(self.hwnd))
        # Windows Taskbar refreshes removal cleanly when toggled via SW_HIDE -> style/owner -> SW_SHOW
        if was_visible:
            user32.ShowWindow(self.hwnd, SW_HIDE)
        ex = int(_GetWindowLongPtr(self.hwnd, GWL_EXSTYLE))
        new_ex = (ex & ~WS_EX_APPWINDOW) | WS_EX_TOOLWINDOW
        _SetWindowLongPtr(self.hwnd, GWL_EXSTYLE, new_ex)
        _SetWindowLongPtr(self.hwnd, GWLP_HWNDPARENT, int(owner_hwnd))
        self._merged_owner = int(owner_hwnd)
        self._last_geom = None

    def _enter_embed(self, viewport_hwnd: int) -> None:
        if not self.is_alive() or not viewport_hwnd or self._embedded:
            return
        prepare_host_container(viewport_hwnd)
        if user32.IsIconic(self.hwnd) or user32.IsZoomed(self.hwnd):
            user32.ShowWindow(self.hwnd, SW_RESTORE)
        user32.ShowWindow(self.hwnd, SW_HIDE)
        style = int(_GetWindowLongPtr(self.hwnd, GWL_STYLE))
        new_style = (
            style
            & ~(WS_POPUP | WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_SYSMENU | WS_BORDER)
        ) | WS_CHILD | WS_VISIBLE
        ex = int(_GetWindowLongPtr(self.hwnd, GWL_EXSTYLE))
        # WS_CHILD windows never appear in Taskbar/Alt+Tab; strip window-edge/client-edge frames
        # and avoid WS_EX_TOOLWINDOW (which interferes with Chromium child focus & IME).
        new_ex = ex & ~(
            WS_EX_APPWINDOW
            | WS_EX_TOOLWINDOW
            | WS_EX_WINDOWEDGE
            | WS_EX_CLIENTEDGE
            | WS_EX_DLGMODALFRAME
            | WS_EX_STATICEDGE
        )
        _SetWindowLongPtr(self.hwnd, GWL_EXSTYLE, new_ex)
        _SetWindowLongPtr(self.hwnd, GWL_STYLE, new_style)
        user32.SetParent(self.hwnd, int(viewport_hwnd))
        user32.SetWindowPos(
            self.hwnd, 0, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED | SWP_SHOWWINDOW
        )
        self._embedded = True
        self._merged_owner = 0
        self._last_geom = None

    def _exit_embed(self) -> None:
        if not self._embedded:
            return
        if self.is_alive():
            user32.SetParent(self.hwnd, 0)
            if self.orig_style is not None:
                _SetWindowLongPtr(self.hwnd, GWL_STYLE, self.orig_style)
            if self.orig_exstyle is not None:
                _SetWindowLongPtr(self.hwnd, GWL_EXSTYLE, self.orig_exstyle)
            user32.SetWindowPos(
                self.hwnd, 0, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED | SWP_SHOWWINDOW
            )
        self._embedded = False
        self._merged_owner = 0
        self._last_geom = None

    def show_active_in_stage(
        self,
        owner_hwnd: int,
        viewport_hwnd: int,
        *,
        activate: bool = False,
        force: bool = False,
    ) -> None:
        if not self.is_alive():
            return
        rect = get_native_rect(viewport_hwnd)
        if rect is None:
            return
        vx, vy, vw, vh = rect
        if vw < 120 or vh < 100:
            return

        if self.mode == "embed":
            first_embed = not self._embedded
            self._enter_embed(viewport_hwnd)
            cs = get_client_size(viewport_hwnd)
            cw, ch = cs if cs is not None else (vw, vh)
            if cw < 100 or ch < 80:
                return
            ins_l, ins_t, ins_r, ins_b = get_nonclient_insets(self.hwnd)
            geom = (-ins_l, -ins_t, cw + ins_l + ins_r, ch + ins_t + ins_b)
            is_vis = bool(user32.IsWindowVisible(self.hwnd))
            if force or first_embed or not is_vis or geom != self._last_geom:
                user32.SetWindowPos(
                    self.hwnd,
                    HWND_TOP,
                    geom[0],
                    geom[1],
                    geom[2],
                    geom[3],
                    SWP_SHOWWINDOW | (0 if activate else SWP_NOACTIVATE),
                )
                # Re-probe once right after first resize/embed in case Chromium updated WM_NCCALCSIZE insets
                if first_embed or force:
                    ins2 = get_nonclient_insets(self.hwnd)
                    geom2 = (-ins2[0], -ins2[1], cw + ins2[0] + ins2[2], ch + ins2[1] + ins2[3])
                    if geom2 != geom:
                        geom = geom2
                        user32.SetWindowPos(
                            self.hwnd,
                            HWND_TOP,
                            geom[0],
                            geom[1],
                            geom[2],
                            geom[3],
                            SWP_SHOWWINDOW | (0 if activate else SWP_NOACTIVATE),
                        )
                self._last_geom = geom
            if activate:
                focus_embedded_child(owner_hwnd, self.hwnd, bounce_ime=True)
            return

        self._exit_embed()
        self._apply_taskbar_merge(owner_hwnd)
        if user32.IsIconic(self.hwnd) or user32.IsZoomed(self.hwnd):
            user32.ShowWindow(self.hwnd, SW_RESTORE)
            self._last_geom = None

        ml, mt, mr, mb = _get_dwm_invisible_margins(self.hwnd)
        il, it, ir, ib = get_nonclient_insets(self.hwnd)
        ml, mt, mr, mb = max(ml, il), max(mt, it), max(mr, ir), max(mb, ib)
        ax = vx - ml
        ay = vy - mt
        aw = vw + ml + mr
        ah = vh + mt + mb
        geom = (ax, ay, aw, ah)
        is_vis = bool(user32.IsWindowVisible(self.hwnd))

        if force or activate or not is_vis or geom != self._last_geom:
            flags = SWP_SHOWWINDOW | (0 if activate else SWP_NOACTIVATE)
            user32.SetWindowPos(self.hwnd, HWND_TOP, ax, ay, aw, ah, flags)
            self._last_geom = geom
        if activate:
            user32.SetForegroundWindow(self.hwnd)

    def hide_inactive(
        self,
        owner_hwnd: int,
        viewport_hwnd: int = 0,
        *,
        keep_render_alive: bool = False,
    ) -> None:
        """Hide inactive tab from screen, Taskbar, and Alt+Tab.

        When keep_render_alive=True (used while Gemini Silent Helper is thinking in background),
        keep the embedded WS_CHILD visible at HWND_BOTTOM behind the active tab so Chromium's
        renderer & UIA accessibility tree stay live without obstructing the user's active app.
        """
        if not self.is_alive():
            return
        if self.mode == "embed" and viewport_hwnd and not self._embedded:
            self._enter_embed(viewport_hwnd)
        elif self.mode == "sync" and not self._embedded:
            self._apply_taskbar_merge(owner_hwnd)
        if keep_render_alive and self._embedded:
            if not user32.IsWindowVisible(self.hwnd):
                user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)
            user32.SetWindowPos(
                self.hwnd,
                HWND_BOTTOM,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
            )
            return
        if user32.IsWindowVisible(self.hwnd):
            user32.ShowWindow(self.hwnd, SW_HIDE)
        self._last_geom = None

    def set_mode(self, mode: str) -> None:
        if mode == self.mode:
            return
        self.mode = mode
        if mode != "embed":
            self._exit_embed()
        self._last_geom = None

    def detach(self, restore_rect: bool = True, drop_pos: tuple[int, int] | None = None) -> None:
        """Pop this window cleanly back out onto the Windows Taskbar & Alt+Tab."""
        if self.hwnd is None:
            return
        if self.is_alive():
            self._exit_embed()
            user32.ShowWindow(self.hwnd, SW_HIDE)
            _SetWindowLongPtr(self.hwnd, GWLP_HWNDPARENT, self.orig_owner or 0)
            if self.orig_exstyle is not None:
                # Ensure WS_EX_APPWINDOW restored and WS_EX_TOOLWINDOW cleared
                restored_ex = (self.orig_exstyle | WS_EX_APPWINDOW) & ~WS_EX_TOOLWINDOW
                _SetWindowLongPtr(self.hwnd, GWL_EXSTYLE, restored_ex)
            if self.orig_style is not None:
                _SetWindowLongPtr(self.hwnd, GWL_STYLE, self.orig_style)
            user32.SetWindowPos(
                self.hwnd, 0, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED
            )
            if drop_pos is not None:
                dx, dy = drop_pos
                w = self.orig_rect[2] if self.orig_rect and self.orig_rect[2] >= 600 else 1100
                h = self.orig_rect[3] if self.orig_rect and self.orig_rect[3] >= 450 else 760
                user32.SetWindowPos(
                    self.hwnd, HWND_NOTOPMOST, max(20, dx - w // 2), max(20, dy - 24), w, h, SWP_SHOWWINDOW
                )
            elif restore_rect and self.orig_rect is not None:
                ox, oy, ow, oh = self.orig_rect
                if ow >= 240 and oh >= 180:
                    user32.SetWindowPos(self.hwnd, HWND_NOTOPMOST, ox, oy, ow, oh, SWP_SHOWWINDOW)
                else:
                    user32.ShowWindow(self.hwnd, SW_SHOW)
            else:
                user32.ShowWindow(self.hwnd, SW_SHOW)
            user32.SetForegroundWindow(self.hwnd)

        self.hwnd = None
        self.orig_style = None
        self.orig_exstyle = None
        self.orig_owner = None
        self.orig_rect = None
        self._embedded = False
        self._merged_owner = 0
        self._last_geom = None


class StackedWindowManager:
    """Manages DSH, Antigravity, and Gemini merged into ONE Taskbar/Alt+Tab window."""

    def __init__(self, *, recover_orphans: bool = True) -> None:
        self.slots: dict[str, ManagedWindowSlot] = {k: ManagedWindowSlot(k) for k in APP_SLOTS}
        self.mode: str = "embed"
        self.keep_alive_slots: set[str] = set()
        self._persist_journal: bool = bool(recover_orphans)
        self._journal_path = default_data_dir() / "managed_hwnds.json"
        if recover_orphans:
            self.recover_orphaned_windows()
        atexit.register(self.detach_all)

    def set_slot_keep_alive(self, key: str, alive: bool) -> None:
        if alive:
            self.keep_alive_slots.add(key)
        else:
            self.keep_alive_slots.discard(key)

    def _save_journal(self) -> None:
        if not self._persist_journal:
            return
        try:
            records = [r for s in self.slots.values() if (r := s.to_recovery_record()) is not None]
            self._journal_path.parent.mkdir(parents=True, exist_ok=True)
            if records:
                self._journal_path.write_text(json.dumps(records, indent=2), encoding="utf-8")
            elif self._journal_path.exists():
                self._journal_path.unlink(missing_ok=True)
        except Exception:
            pass

    def recover_orphaned_windows(self) -> None:
        """If a prior NexusDesk process crashed abnormally, restore any hidden windows immediately."""
        if not IS_WINDOWS or not self._journal_path.exists():
            return
        try:
            records = json.loads(self._journal_path.read_text(encoding="utf-8"))
            for rec in records if isinstance(records, list) else []:
                hwnd = int(rec.get("hwnd") or 0)
                if not hwnd or not user32.IsWindow(hwnd):
                    continue
                user32.SetParent(hwnd, 0)
                _SetWindowLongPtr(hwnd, GWLP_HWNDPARENT, int(rec.get("orig_owner") or 0))
                if rec.get("orig_exstyle") is not None:
                    ex = (int(rec["orig_exstyle"]) | WS_EX_APPWINDOW) & ~WS_EX_TOOLWINDOW
                    _SetWindowLongPtr(hwnd, GWL_EXSTYLE, ex)
                if rec.get("orig_style") is not None:
                    _SetWindowLongPtr(hwnd, GWL_STYLE, int(rec["orig_style"]))
                user32.ShowWindow(hwnd, SW_SHOW)
            self._journal_path.unlink(missing_ok=True)
        except Exception:
            pass

    def get_slot(self, key: str) -> ManagedWindowSlot:
        return self.slots[key]

    def managed_hwnds(self) -> set[int]:
        return {s.hwnd for s in self.slots.values() if s.is_alive() and s.hwnd}

    def attach_slot(self, key: str, hwnd: int, owner_hwnd: int) -> bool:
        ok = self.slots[key].attach(hwnd, owner_hwnd, mode=self.mode)
        self._save_journal()
        return ok

    def detach_slot(self, key: str, drop_pos: tuple[int, int] | None = None) -> None:
        self.slots[key].detach(restore_rect=(drop_pos is None), drop_pos=drop_pos)
        self._save_journal()

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        for s in self.slots.values():
            s.set_mode(mode)

    def sync_stack(
        self,
        active_key: str,
        owner_hwnd: int,
        viewport_hwnd: int,
        *,
        activate: bool = False,
        force: bool = False,
    ) -> None:
        for key, slot in self.slots.items():
            if key != active_key and slot.is_alive():
                slot.hide_inactive(
                    owner_hwnd,
                    viewport_hwnd,
                    keep_render_alive=(key in self.keep_alive_slots),
                )
        active = self.slots.get(active_key)
        if active is not None and active.is_alive():
            active.show_active_in_stage(owner_hwnd, viewport_hwnd, activate=activate, force=force)

    def hide_all_on_minimize(self, owner_hwnd: int) -> None:
        for slot in self.slots.values():
            if slot.is_alive():
                slot.hide_inactive(owner_hwnd)

    def detach_all(self) -> None:
        for slot in self.slots.values():
            try:
                slot.detach(restore_rect=True)
            except Exception:
                pass
        self._save_journal()
