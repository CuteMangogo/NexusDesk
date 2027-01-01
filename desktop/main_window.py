"""NexusDesk v5 Truly-Embedded, Header-Aligned, Adaptive-Theme Native Workbench.

Upgrades over v4:
  1. True Child-Locked Embedding (SetParent WS_CHILD) as DEFAULT:
     DSH, Antigravity, and Gemini are locked cleanly inside the right stage — they CANNOT be
     dragged loose inside the app, merge natively into 1 Taskbar icon & 1 Alt+Tab entry, and
     resize instantaneously via StageViewport.resizeEvent!
  2. Exact Outer Resize Borders (4px frame margin when normal):
     Prevents embedded Chromium child windows from swallowing WM_NCHITTEST on the left/right/bottom
     edges, making window edge dragging 100% reliable.
  3. Pixel-Exact Vertical Header Alignment:
     The top bar splits into [Left Zone (synced to sidebar width)] | [6px vertical divider aligned
     with the splitter below] | [DSH | Antigravity | Gemini tabs flush with the right stage's left edge!].
  4. Default-ON Autonomous Gemini Window Dispatch:
     When ANY conversation (#D*, #A*, #0) sends to #G*, NexusDesk automatically opens Gemini if needed,
     focuses it, optionally opens a new chat or uses the current chat, pastes & sends, and acks delivery.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import os
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import QAbstractNativeEventFilter, QEvent, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QColor, QKeySequence, QMouseEvent, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QSplitterHandle,
    QVBoxLayout,
    QWidget,
)

from hub.store import default_data_dir

from .antigravity_uia import (
    AntigravitySendWorker,
    get_shared_agy_uia_bridge,
)
from .chat_panel import ChatPanel
from .gemini_uia import (
    GeminiAutoReplyWorker,
    GeminiSendWorker,
    get_shared_uia_bridge,
)
from .icons import make_brand_pixmap, make_icon, make_nexus_logo
from .theme import main_qss, palette
from .widgets import CommandPaletteDialog, FleetStatusBar
from .win32_host import (
    APP_META,
    APP_SLOTS,
    IS_WINDOWS,
    MOD_CONTROL,
    MOD_NOREPEAT,
    VK_LBUTTON,
    VK_RBUTTON,
    WM_ACTIVATEAPP,
    WM_HOTKEY,
    StackedWindowManager,
    WindowCandidate,
    detect_window_is_dark,
    find_app_windows,
    focus_embedded_child,
    get_native_rect,
    launch_app,
    notify_embedded_child_app_active,
    prepare_host_container,
    reclaim_win32_focus,
)

WM_MOUSEACTIVATE = 0x0021
WM_LBUTTONDOWN = 0x0201
WM_RBUTTONDOWN = 0x0204
WM_PARENTNOTIFY = 0x0210
WM_NCCALCSIZE = 0x0083
WM_NCHITTEST = 0x0084
WM_SIZING = 0x0214
WM_MOVING = 0x0216
WM_EXITSIZEMOVE = 0x0232
WM_WINDOWPOSCHANGED = 0x0047

HTTRANSPARENT = -1
HTCAPTION = 2
HTLEFT = 10
HTRIGHT = 11
HTTOP = 12
HTTOPLEFT = 13
HTTOPRIGHT = 14
HTBOTTOM = 15
HTBOTTOMLEFT = 16
HTBOTTOMRIGHT = 17

GA_ROOT = 2
SM_CXFRAME = 32
SM_CYFRAME = 33
SM_CXPADDEDBORDER = 92


class _MARGINS(ctypes.Structure):
    _fields_ = [
        ("cxLeftWidth", ctypes.c_int),
        ("cxRightWidth", ctypes.c_int),
        ("cyTopHeight", ctypes.c_int),
        ("cyBottomHeight", ctypes.c_int),
    ]


class _NCCALCSIZE_PARAMS(ctypes.Structure):
    _fields_ = [("rgrc", wt.RECT * 3), ("lppos", ctypes.c_void_p)]


def _load_app_logo_pixmap(size: int = 22) -> QPixmap:
    assets_png = Path(__file__).resolve().parent / "assets" / "nexus_desk_icon.png"
    if assets_png.exists():
        pm = QPixmap(str(assets_png))
        if not pm.isNull():
            return pm.scaled(
                size * 2,
                size * 2,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
    return make_nexus_logo(size)


class _StageViewport(QWidget):
    """Native Win32 host canvas that synchronously resizes its embedded child on every pixel change."""

    resized = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("WorkspaceStage")
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if IS_WINDOWS:
            prepare_host_container(int(self.winId()))
        self.resized.emit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.resized.emit()


class _GripSplitterHandle(QSplitterHandle):
    """Generous 6px splitter handle with visual grip pill & real-time drag callback."""

    def __init__(self, orientation: Qt.Orientation, parent: QSplitter, on_drag) -> None:
        super().__init__(orientation, parent)
        self._on_drag = on_drag
        self._bg = "#D5DBE7"
        self._grip = "#9AA6BA"
        self._hovered = False
        self.setCursor(Qt.CursorShape.SizeHorCursor)

    def set_colors(self, bg: str, grip: str) -> None:
        self._bg = bg
        self._grip = grip
        self.update()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mouseMoveEvent(self, event) -> None:
        super().mouseMoveEvent(event)
        self._on_drag()

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        self._on_drag()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#6366F1" if self._hovered else self._bg))
        gh = 36
        gy = (self.height() - gh) // 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF" if self._hovered else self._grip))
        p.drawRoundedRect(2, gy, max(2, self.width() - 4), gh, 1, 1)
        p.end()


class _SyncSplitter(QSplitter):
    def __init__(self, orientation: Qt.Orientation, on_drag, parent: QWidget | None = None) -> None:
        super().__init__(orientation, parent)
        self._on_drag = on_drag
        self._handles: list[_GripSplitterHandle] = []
        self.setHandleWidth(6)

    def createHandle(self) -> QSplitterHandle:  # noqa: N802
        h = _GripSplitterHandle(self.orientation(), self, self._on_drag)
        self._handles.append(h)
        return h

    def set_theme_colors(self, bg: str, grip: str) -> None:
        for h in self._handles:
            h.set_colors(bg, grip)


class _TopAlignDivider(QWidget):
    """6px top-bar divider whose vertical hairline aligns 1:1 with the splitter directly below."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedWidth(6)
        self._line_color = "#BFC8D8"

    def set_line_color(self, color: str) -> None:
        self._line_color = color
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self._line_color))
        p.drawRect(2, 6, 2, max(8, self.height() - 12))
        p.end()


class _FramelessHitTestFilter(QAbstractNativeEventFilter):
    """Forwards WM_NCHITTEST on Qt's promoted native child HWNDs (top_bar, central, chat_panel)
    back to NexusMainWindow via HTTRANSPARENT so native Win11 window drag, double-click maximize,
    Aero Snap, and 8-direction outer border resizing work 100% reliably alongside WA_NativeWindow."""

    def __init__(self, win: "NexusMainWindow") -> None:
        super().__init__()
        self._win = win
        self._our_pid = os.getpid()

    def nativeEventFilter(self, eventType, message):  # noqa: N802
        if not IS_WINDOWS or eventType not in (b"windows_generic_MSG", "windows_generic_MSG"):
            return False, 0
        try:
            msg = wt.MSG.from_address(int(message))
            if msg.message not in (WM_NCHITTEST, WM_PARENTNOTIFY):
                return False, 0
            if not self._win.isVisible():
                return False, 0
            main_hwnd = int(self._win.winId())
            stage_hwnd = int(self._win.stage.winId())

            # Instant 0ms focus handover whenever a mouse click occurs inside the embedded app stage!
            if msg.message == WM_PARENTNOTIFY and msg.hWnd == stage_hwnd:
                sub = msg.wParam & 0xFFFF
                if sub in (WM_LBUTTONDOWN, WM_RBUTTONDOWN):
                    self._win._handover_focus_to_stage()
                return False, 0

            if msg.message != WM_NCHITTEST:
                return False, 0
            if msg.hWnd == main_hwnd or msg.hWnd == stage_hwnd:
                return False, 0
            user32 = ctypes.windll.user32
            if user32.GetAncestor(msg.hWnd, GA_ROOT) != main_hwnd:
                return False, 0
            pid = wt.DWORD(0)
            user32.GetWindowThreadProcessId(msg.hWnd, ctypes.byref(pid))
            if int(pid.value) != self._our_pid:
                return False, 0

            sx = ctypes.c_short(msg.lParam & 0xFFFF).value
            sy = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
            rect = get_native_rect(main_hwnd)
            if rect is None:
                return False, 0
            wx, wy, ww, wh = rect
            if not user32.IsZoomed(main_hwnd):
                border = 8
                if sx < wx + border or sx >= wx + ww - border or sy < wy + border or sy >= wy + wh - border:
                    return True, HTTRANSPARENT
            dpr = self._win.windowHandle().devicePixelRatio() if self._win.windowHandle() else self._win.devicePixelRatioF()
            bar_h = int(round(self._win.top_bar.height() * dpr))
            if wy <= sy <= wy + bar_h and not self._win._point_in_topbar_control(sx, sy):
                return True, HTTRANSPARENT
        except Exception:
            pass
        return False, 0


class BrowserAppTab(QFrame):
    """Clean overlapping browser tab for switching between DSH, Antigravity, and Gemini."""

    activated = Signal(str)
    menu_requested = Signal(str, QPoint)

    def __init__(self, slot_key: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.slot_key = slot_key
        meta = APP_META[slot_key]
        self.accent = meta["accent"]
        self._active = False
        self._attached = False
        self._theme_mode = "neutral"

        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(36)
        self.setMinimumWidth(118)
        self.setMaximumWidth(210)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(11, 0, 7, 0)
        lay.setSpacing(7)

        self.icon_lbl = QLabel()
        self.icon_lbl.setPixmap(make_brand_pixmap(slot_key, 16))
        self.icon_lbl.setFixedSize(17, 17)
        self.icon_lbl.setStyleSheet("background: transparent;")
        lay.addWidget(self.icon_lbl)

        self.name_lbl = QLabel(meta["name"])
        lay.addWidget(self.name_lbl)

        self.status_dot = QLabel("●")
        self.status_dot.setStyleSheet("font-size: 8px; color: #94A3B8; background: transparent;")
        lay.addWidget(self.status_dot)

        lay.addStretch(1)

        self.shortcut_lbl = QLabel(meta["shortcut"])
        lay.addWidget(self.shortcut_lbl)

        self.drop_btn = QPushButton()
        self.drop_btn.setFixedSize(20, 20)
        self.drop_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; border-radius: 5px; }"
            "QPushButton:hover { background: rgba(128,128,128,0.16); }"
        )
        self.drop_btn.setToolTip(f"选择 {meta['full_name']} 窗口")
        self.drop_btn.clicked.connect(self._emit_menu)
        lay.addWidget(self.drop_btn)

        self._refresh_style()

    def _emit_menu(self) -> None:
        self.menu_requested.emit(self.slot_key, self.mapToGlobal(self.rect().bottomLeft()))

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.activated.emit(self.slot_key)
        elif event.button() == Qt.MouseButton.RightButton:
            self._emit_menu()
        super().mousePressEvent(event)

    def set_theme(self, mode: str) -> None:
        self._theme_mode = "dark" if mode == "dark" else "neutral"
        self._refresh_style()

    def set_active(self, active: bool) -> None:
        self._active = bool(active)
        self._refresh_style()

    def set_attached(self, attached: bool, win_title: str = "") -> None:
        self._attached = bool(attached)
        if attached:
            self.status_dot.setStyleSheet("font-size: 8px; color: #16A34A; background: transparent;")
            self.status_dot.setToolTip(f"已内嵌：{win_title}")
        else:
            self.status_dot.setStyleSheet("font-size: 8px; color: #94A3B8; background: transparent;")
            self.status_dot.setToolTip("未检测到运行窗口")

    def _refresh_style(self) -> None:
        p = palette(self._theme_mode)
        self.drop_btn.setIcon(make_icon("chevron_down", p["icon_color"], 12))
        if self._active:
            self.setStyleSheet(
                f"BrowserAppTab {{ "
                f"  background: {p['tab_active_bg']};"
                f"  border-top: 2.5px solid {self.accent};"
                f"  border-left: 1px solid {p['tab_active_border']};"
                f"  border-right: 1px solid {p['tab_active_border']};"
                f"  border-bottom: none;"
                f"  border-top-left-radius: 10px;"
                f"  border-top-right-radius: 10px;"
                f"}}"
            )
            self.name_lbl.setStyleSheet(
                f"font-size: 12.5px; font-weight: 700; color: {p['text_strong']}; background: transparent;"
            )
            self.shortcut_lbl.setStyleSheet(f"font-size: 10px; color: {p['text_muted']}; background: transparent;")
        else:
            self.setStyleSheet(
                "BrowserAppTab {"
                "  background: transparent; border: 1px solid transparent;"
                "  border-top-left-radius: 9px; border-top-right-radius: 9px;"
                "}"
                f"BrowserAppTab:hover {{ background: {p['tab_hover_bg']}; border-color: {p['border_soft']}; }}"
            )
            self.name_lbl.setStyleSheet(
                f"font-size: 12.5px; font-weight: 500; color: {p['text_muted']}; background: transparent;"
            )
            self.shortcut_lbl.setStyleSheet(f"font-size: 10px; color: {p['text_subtle']}; background: transparent;")


class NexusMainWindow(QMainWindow):
    """Frameless truly-embedded workbench with pixel-aligned top bar divider."""

    def __init__(self, hub_url: str = "http://127.0.0.1:19840", auto_attach: bool = True) -> None:
        super().__init__()
        self.hub_url = hub_url
        self.auto_attach = auto_attach
        self.setWindowTitle("NexusDesk · DSH · Antigravity · Gemini")
        self.setMinimumSize(980, 640)
        self.resize(1280, 780)

        self.win_mgr = StackedWindowManager(recover_orphans=auto_attach)
        self.active_tab: str = "antigravity"
        self.chat_visible: bool = True
        self.host_mode: str = "embed"  # True WS_CHILD locked embedding by default!
        self.theme_pref: str = "auto"
        self.current_theme: str = "neutral"
        self._theme_applied: bool = False
        self._slot_themes: dict[str, str] = {}
        self._pending_theme: str | None = None
        self._pending_theme_hits: int = 0
        self._last_theme_switch_ts: float = 0.0
        self._frameless_initialized = False
        self._topbar_interactive_widgets: list[QWidget] = []
        self._state_file = default_data_dir() / "ui_state_v5.json"
        self._native_hit_filter: _FramelessHitTestFilter | None = None
        self._gemini_reply_worker: GeminiAutoReplyWorker | None = None
        self._gemini_send_worker: GeminiSendWorker | None = None
        self._agy_send_worker: AntigravitySendWorker | None = None
        self._hotkeys_registered: bool = False
        self._was_foreground: bool = False
        self._last_focus_zone: str = "stage"  # "stage" | "chat"
        self._last_telemetry: dict[str, Any] = {
            "hub_online": False,
            "dsh_connected": False,
            "members": [],
            "groups": [],
        }
        self._dispatch_queue: list[dict[str, Any]] = []
        self._dispatched_delivery_ids: set[str] = set()
        self._dispatch_busy: bool = False

        self._build_ui()
        self._install_shortcuts()
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
            self._native_hit_filter = _FramelessHitTestFilter(self)
            app.installNativeEventFilter(self._native_hit_filter)
        self._load_ui_state()
        self._center_on_screen_if_oversized()
        self.apply_theme(self.current_theme)
        self._refresh_tab_ui()
        QTimer.singleShot(20, self._align_top_bar_to_splitter)

        self._sync_timer = QTimer(self)
        self._sync_timer.setInterval(220)
        self._sync_timer.timeout.connect(self._tick_sync)

        # 30ms focus-handover watchdog: immediately transfers Win32 keyboard & IME focus
        # back to the embedded Electron app the instant the user clicks inside the right stage!
        self._focus_timer = QTimer(self)
        self._focus_timer.setInterval(30)
        self._focus_timer.timeout.connect(self._tick_focus_handover)

        # Coalesced post-activation IME wake timer: runs 55ms after returning from another app
        # (after Qt finishes WM_ACTIVATE) so Windows TSF Chinese IME never gets stuck in English!
        self._ime_restore_timer = QTimer(self)
        self._ime_restore_timer.setSingleShot(True)
        self._ime_restore_timer.setInterval(55)
        self._ime_restore_timer.timeout.connect(self._on_app_returned_to_foreground)

        self._theme_timer = QTimer(self)
        self._theme_timer.setInterval(2500)
        self._theme_timer.timeout.connect(self._check_adaptive_theme)

        self._gem_meta_timer = QTimer(self)
        self._gem_meta_timer.setInterval(15000)
        self._gem_meta_timer.timeout.connect(self._sync_live_gemini_meta)

        # Reliable persistent delivery queue poller for Gemini & unwatched Antigravity conversations
        self._deliver_poll_timer = QTimer(self)
        self._deliver_poll_timer.setInterval(1800)
        self._deliver_poll_timer.timeout.connect(self._poll_pending_desktop_deliveries)

        if auto_attach:
            self._sync_timer.start()
            self._focus_timer.start()
            self._theme_timer.start()
            self._gem_meta_timer.start()
            self._deliver_poll_timer.start()
            QTimer.singleShot(280, self.rebind_all_windows)
            QTimer.singleShot(1400, self._poll_pending_desktop_deliveries)

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        self._root_layout = QVBoxLayout(central)
        # 4px outer frame inset keeps left/right/bottom resize edges reachable above embedded child windows!
        self._root_layout.setContentsMargins(4, 0, 4, 4)
        self._root_layout.setSpacing(0)

        # ── Integrated Frameless Top Bar (Aligned 1:1 with Splitter Below!) ──
        self.top_bar = QFrame()
        self.top_bar.setObjectName("TopTabStrip")
        self.top_bar.setFixedHeight(44)
        bh = QHBoxLayout(self.top_bar)
        bh.setContentsMargins(0, 0, 0, 0)
        bh.setSpacing(0)

        # Zone 1: Left Header (exact width == chat_panel.width() when visible!)
        self.top_left_zone = QWidget()
        self.top_left_zone.setStyleSheet("background: transparent;")
        tlh = QHBoxLayout(self.top_left_zone)
        tlh.setContentsMargins(10, 0, 8, 0)
        tlh.setSpacing(7)

        self.logo_lbl = QLabel()
        pm = _load_app_logo_pixmap(22)
        pm.setDevicePixelRatio(2)
        self.logo_lbl.setPixmap(pm)
        self.logo_lbl.setFixedSize(22, 22)
        self.logo_lbl.setStyleSheet("background: transparent;")
        tlh.addWidget(self.logo_lbl)

        wordmark = QLabel("NexusDesk")
        wordmark.setObjectName("Wordmark")
        tlh.addWidget(wordmark)
        tlh.addStretch(1)

        self.btn_chat = QPushButton(" 群聊中心")
        self.btn_chat.setObjectName("ChatTogglePill")
        self.btn_chat.setCheckable(True)
        self.btn_chat.setChecked(True)
        self.btn_chat.setToolTip("显示/隐藏左侧群聊中心 (Ctrl+B)")
        self.btn_chat.clicked.connect(self.set_chat_visible)
        tlh.addWidget(self.btn_chat)
        bh.addWidget(self.top_left_zone)

        # Zone 2: 6px Vertical Alignment Bar (lines up pixel-for-pixel with splitter handle below!)
        self.top_align_divider = _TopAlignDivider()
        bh.addWidget(self.top_align_divider)

        # Zone 3: Right Header (starts flush with the right software stage's left edge!)
        self.top_right_zone = QWidget()
        self.top_right_zone.setStyleSheet("background: transparent;")
        trh = QHBoxLayout(self.top_right_zone)
        trh.setContentsMargins(0, 6, 4, 0)
        trh.setSpacing(5)

        self.tabs: dict[str, BrowserAppTab] = {}
        for key in APP_SLOTS:
            tab = BrowserAppTab(key)
            tab.activated.connect(self.switch_tab)
            tab.menu_requested.connect(self._open_tab_window_menu)
            self.tabs[key] = tab
            self._topbar_interactive_widgets.append(tab)
            trh.addWidget(tab, alignment=Qt.AlignmentFlag.AlignBottom)

        trh.addStretch(1)

        util_row = QHBoxLayout()
        util_row.setContentsMargins(0, 0, 0, 6)
        util_row.setSpacing(4)

        self.btn_cmd_palette = QPushButton(" Ctrl+K")
        self.btn_cmd_palette.setObjectName("CmdPalettePill")
        self.btn_cmd_palette.setFixedHeight(27)
        self.btn_cmd_palette.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cmd_palette.setToolTip("打开快捷命令与对话搜索面板 (Ctrl+K)")
        self.btn_cmd_palette.clicked.connect(self._open_command_palette)
        util_row.addWidget(self.btn_cmd_palette)

        self.btn_sync = QPushButton(" 对齐")
        self.btn_sync.setObjectName("ChromeIconBtn")
        self.btn_sync.setToolTip("立即重新检测并内嵌对齐当前标签窗口")
        self.btn_sync.clicked.connect(self.rebind_all_windows)
        util_row.addWidget(self.btn_sync)

        self.btn_detach = QPushButton(" 全部弹出")
        self.btn_detach.setObjectName("ChromeIconBtn")
        self.btn_detach.setToolTip("释放所有内嵌应用恢复独立窗口（关闭 NexusDesk 时也会自动释放）")
        self.btn_detach.clicked.connect(self.detach_all_windows)
        util_row.addWidget(self.btn_detach)

        self.btn_settings = QPushButton()
        self.btn_settings.setObjectName("ChromeIconBtn")
        self.btn_settings.setFixedSize(30, 28)
        self.btn_settings.setToolTip("主题自适应 / 窗口内嵌模式 / 启动应用")
        self.btn_settings.clicked.connect(self._open_settings_menu)
        util_row.addWidget(self.btn_settings)

        self.top_div = QFrame()
        self.top_div.setFixedSize(1, 16)
        util_row.addWidget(self.top_div)

        self.btn_min = QPushButton()
        self.btn_min.setObjectName("WinCtrlBtn")
        self.btn_min.setFixedSize(32, 28)
        self.btn_min.clicked.connect(self.showMinimized)
        util_row.addWidget(self.btn_min)

        self.btn_max = QPushButton()
        self.btn_max.setObjectName("WinCtrlBtn")
        self.btn_max.setFixedSize(32, 28)
        self.btn_max.clicked.connect(self._toggle_maximize)
        util_row.addWidget(self.btn_max)

        self.btn_win_close = QPushButton()
        self.btn_win_close.setObjectName("WinCloseBtn")
        self.btn_win_close.setFixedSize(32, 28)
        self.btn_win_close.setToolTip("关闭 NexusDesk（自动安全释放所有内嵌软件）")
        self.btn_win_close.clicked.connect(self.close)
        util_row.addWidget(self.btn_win_close)

        for w in (
            self.btn_chat,
            self.btn_cmd_palette,
            self.btn_sync,
            self.btn_detach,
            self.btn_settings,
            self.btn_min,
            self.btn_max,
            self.btn_win_close,
        ):
            self._topbar_interactive_widgets.append(w)

        trh.addLayout(util_row)
        bh.addWidget(self.top_right_zone, 1)
        self._root_layout.addWidget(self.top_bar)

        # ── Main Body: LEFT = QQ Group Center, RIGHT = Truly-Embedded App Stage ─
        self.main_splitter = _SyncSplitter(
            Qt.Orientation.Horizontal,
            on_drag=self._on_splitter_changed,
        )
        self.main_splitter.splitterMoved.connect(lambda _p, _i: self._on_splitter_changed())

        self.chat_panel = ChatPanel(hub_url=self.hub_url, theme_mode=self.current_theme)
        self.chat_panel.close_requested.connect(lambda: self.set_chat_visible(False))
        self.chat_panel.gemini_dispatch_requested.connect(self._on_gemini_dispatch)
        self.chat_panel.antigravity_dispatch_requested.connect(self._on_antigravity_dispatch)
        self.chat_panel.state_synced.connect(self._on_chat_telemetry_synced)

        self.stage = _StageViewport()
        self.stage.setMinimumWidth(560)
        self.stage.resized.connect(self._on_stage_resized)

        stage_lay = QVBoxLayout(self.stage)
        stage_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        stage_lay.setContentsMargins(32, 32, 32, 32)

        self.empty_card = QFrame()
        self.empty_card.setObjectName("EmptyStageCard")
        self.empty_card.setFixedWidth(400)
        ec_lay = QVBoxLayout(self.empty_card)
        ec_lay.setContentsMargins(28, 30, 28, 28)
        ec_lay.setSpacing(14)
        ec_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.empty_icon = QLabel()
        self.empty_icon.setFixedSize(56, 56)
        self.empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_icon.setStyleSheet("background: transparent;")
        ec_lay.addWidget(self.empty_icon, alignment=Qt.AlignmentFlag.AlignCenter)

        self.empty_title = QLabel("Google Gemini")
        self.empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ec_lay.addWidget(self.empty_title)

        self.empty_desc = QLabel("")
        self.empty_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_desc.setWordWrap(True)
        self.empty_desc.setMinimumHeight(64)
        self.empty_desc.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        ec_lay.addWidget(self.empty_desc)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self.empty_launch_btn = QPushButton("立即启动")
        self.empty_launch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.empty_launch_btn.clicked.connect(lambda: self.launch_app_for_slot(self.active_tab))
        btn_row.addWidget(self.empty_launch_btn)

        self.empty_pick_btn = QPushButton("手动选择窗口")
        self.empty_pick_btn.setObjectName("StageSecondaryBtn")
        self.empty_pick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.empty_pick_btn.clicked.connect(
            lambda: self._open_tab_window_menu(
                self.active_tab, self.empty_pick_btn.mapToGlobal(self.empty_pick_btn.rect().bottomLeft())
            )
        )
        btn_row.addWidget(self.empty_pick_btn)
        ec_lay.addLayout(btn_row)
        stage_lay.addWidget(self.empty_card, alignment=Qt.AlignmentFlag.AlignCenter)

        self.main_splitter.addWidget(self.chat_panel)
        self.main_splitter.addWidget(self.stage)
        self.main_splitter.setStretchFactor(0, 1)
        self.main_splitter.setStretchFactor(1, 3)
        self.main_splitter.setSizes([400, 1106])

        self._root_layout.addWidget(self.main_splitter, 1)

        # ── Bottom Multi-Agent Fleet Telemetry Bar ───────────────────────────
        self.fleet_status_bar = FleetStatusBar(theme_mode=self.current_theme)
        self.fleet_status_bar.slot_clicked.connect(self.switch_tab)
        self.fleet_status_bar.theme_cycle_clicked.connect(self._cycle_theme_pref)
        self.fleet_status_bar.palette_clicked.connect(self._open_command_palette)
        self._root_layout.addWidget(self.fleet_status_bar)

    def _align_top_bar_to_splitter(self) -> None:
        """Keep [top_align_divider] and [DSH tab left edge] 100% flush with the right stage's left edge."""
        if self.chat_visible and self.chat_panel.isVisible():
            w = max(220, self.chat_panel.width())
            self.top_left_zone.setFixedWidth(w)
            self.top_align_divider.setVisible(True)
        else:
            self.top_left_zone.setFixedWidth(215)
            self.top_align_divider.setVisible(True)

    def _on_splitter_changed(self) -> None:
        self._align_top_bar_to_splitter()
        self.sync_active_window(force=True)

    def _on_stage_resized(self) -> None:
        self._align_top_bar_to_splitter()
        self.sync_active_window(force=True)

    def _install_shortcuts(self) -> None:
        for idx, key in enumerate(APP_SLOTS, start=1):
            sc = QShortcut(QKeySequence(f"Ctrl+{idx}"), self)
            sc.activated.connect(lambda k=key: self.switch_tab(k))
        sc_chat = QShortcut(QKeySequence("Ctrl+B"), self)
        sc_chat.activated.connect(lambda: self.set_chat_visible(not self.chat_visible))
        sc_cmd = QShortcut(QKeySequence("Ctrl+K"), self)
        sc_cmd.activated.connect(self._open_command_palette)

    # ── Foreground-Scoped Win32 Hotkeys (Work Even Inside Embedded Electron!) ─

    _WIN32_HOTKEYS: tuple[tuple[int, int, int, str], ...] = (
        (9001, MOD_CONTROL | MOD_NOREPEAT, 0x31, "dsh"),              # Ctrl+1
        (9002, MOD_CONTROL | MOD_NOREPEAT, 0x32, "antigravity"),      # Ctrl+2
        (9003, MOD_CONTROL | MOD_NOREPEAT, 0x33, "gemini"),           # Ctrl+3
        (9004, MOD_CONTROL | MOD_NOREPEAT, 0x42, "toggle_chat"),      # Ctrl+B
        (9005, MOD_CONTROL | MOD_NOREPEAT, 0x4B, "command_palette"),  # Ctrl+K
    )

    def _register_win32_hotkeys(self) -> None:
        if not IS_WINDOWS or self._hotkeys_registered or not self.isVisible():
            return
        hwnd = self._owner_hwnd()
        user32 = ctypes.windll.user32
        ok_any = False
        for hk_id, mods, vk, _ in self._WIN32_HOTKEYS:
            if user32.RegisterHotKey(hwnd, hk_id, mods, vk):
                ok_any = True
        self._hotkeys_registered = ok_any

    def _unregister_win32_hotkeys(self) -> None:
        if not IS_WINDOWS or not self._hotkeys_registered:
            return
        try:
            hwnd = self._owner_hwnd()
            user32 = ctypes.windll.user32
            for hk_id, _, _, _ in self._WIN32_HOTKEYS:
                user32.UnregisterHotKey(hwnd, hk_id)
        except Exception:
            pass
        self._hotkeys_registered = False

    def _sync_win32_hotkeys(self) -> None:
        """Keep Ctrl+1/2/3/B active ONLY while NexusDesk is the foreground window.

        Because embedded WS_CHILD Electron apps own Win32 keyboard focus in another process,
        Qt's QShortcut never receives Ctrl+1/2/3 while typing inside DSH/Antigravity/Gemini.
        Foreground-scoped RegisterHotKey solves this cleanly with ZERO interference in other apps.
        """
        if not IS_WINDOWS or not self.isVisible() or self.isMinimized():
            self._unregister_win32_hotkeys()
            return
        fg = ctypes.windll.user32.GetForegroundWindow()
        if fg == self._owner_hwnd():
            self._register_win32_hotkeys()
        else:
            self._unregister_win32_hotkeys()

    def _handle_win32_hotkey(self, hk_id: int) -> bool:
        for hid, _, _, action in self._WIN32_HOTKEYS:
            if hid == hk_id:
                if action == "toggle_chat":
                    self.set_chat_visible(not self.chat_visible)
                elif action == "command_palette":
                    self._open_command_palette()
                else:
                    self.switch_tab(action)
                return True
        return False

    # ── Command Palette (Ctrl+K) & Fleet Telemetry ───────────────────────────

    def _open_command_palette(self) -> None:
        dlg = CommandPaletteDialog(
            groups=self.chat_panel.groups,
            members=self.chat_panel.members,
            theme_mode=self.current_theme,
            parent=self,
        )
        dlg.action_triggered.connect(self._execute_palette_action)
        center = self.geometry().center()
        dlg.move(center.x() - dlg.width() // 2, self.geometry().top() + 72)
        if IS_WINDOWS:
            QTimer.singleShot(25, lambda: reclaim_win32_focus(int(dlg.winId())))
        dlg.exec()

    def _execute_palette_action(self, action: str, payload: Any) -> None:
        if action == "switch_tab" and isinstance(payload, str):
            self.switch_tab(payload)
        elif action == "toggle_chat":
            self.set_chat_visible(not self.chat_visible)
        elif action == "create_group":
            self.set_chat_visible(True)
            self.chat_panel._on_create_group()
        elif action == "open_picker":
            self.set_chat_visible(True)
            self.chat_panel._open_recipient_picker()
        elif action == "rebind":
            self.rebind_all_windows()
        elif action == "theme" and isinstance(payload, str):
            self._set_theme_pref(payload)
        elif action == "select_group" and isinstance(payload, str):
            self.set_chat_visible(True)
            self.chat_panel._select_group(payload)
        elif action == "open_dm" and isinstance(payload, str):
            self.set_chat_visible(True)
            self.chat_panel._open_dm(payload)

    def _cycle_theme_pref(self) -> None:
        order = ("auto", "neutral", "dark")
        nxt = order[(order.index(self.theme_pref) + 1) % len(order)] if self.theme_pref in order else "auto"
        self._set_theme_pref(nxt)

    def _on_chat_telemetry_synced(self, data: dict[str, Any]) -> None:
        self._last_telemetry = dict(data)
        self._refresh_fleet_status_bar()

    def _refresh_fleet_status_bar(self) -> None:
        if not hasattr(self, "fleet_status_bar"):
            return
        gem_busy = bool(self._gemini_reply_worker is not None and self._gemini_reply_worker.isRunning())
        self.fleet_status_bar.update_telemetry(
            hub_online=bool(self._last_telemetry.get("hub_online")),
            dsh_connected=bool(self._last_telemetry.get("dsh_connected")),
            members=self._last_telemetry.get("members") or [],
            theme_pref=self.theme_pref,
            current_theme=self.current_theme,
            gemini_busy=gem_busy,
        )

    # ── Adaptive Theme Engine ────────────────────────────────────────────────

    def apply_theme(self, mode: str, *, force: bool = False) -> None:
        clean = "dark" if mode == "dark" else "neutral"
        if not force and self._theme_applied and clean == self.current_theme:
            return
        self.current_theme = clean
        self._theme_applied = True
        p = palette(clean)
        self.setStyleSheet(main_qss(clean))
        self.main_splitter.set_theme_colors(p["splitter_bg"], p["splitter_grip"])
        self.top_align_divider.set_line_color(p["splitter_grip"])
        self.top_div.setStyleSheet(f"background: {p['border']}; margin: 0 4px;")
        self.btn_chat.setIcon(make_icon("chat", p["pill_active_fg"] if self.chat_visible else p["icon_color"], 14))
        self.btn_cmd_palette.setIcon(make_icon("search", p["icon_color"], 13))
        self.btn_sync.setIcon(make_icon("refresh", p["icon_color"], 14))
        self.btn_detach.setIcon(make_icon("detach", p["icon_color"], 14))
        self.btn_settings.setIcon(make_icon("settings", p["icon_color"], 15))
        self.btn_min.setIcon(make_icon("minimize", p["win_ctrl_color"], 13))
        self.btn_max.setIcon(make_icon("restore" if self.isMaximized() else "maximize", p["win_ctrl_color"], 13))
        self.btn_win_close.setIcon(make_icon("close", p["win_ctrl_color"], 13))
        self.empty_title.setStyleSheet(
            f"font-size: 18px; font-weight: 700; color: {p['text_strong']}; background: transparent;"
        )
        self.empty_desc.setStyleSheet(
            f"font-size: 12.5px; color: {p['text_muted']}; background: transparent;"
        )
        for tab in self.tabs.values():
            tab.set_theme(clean)
        self.chat_panel.apply_theme(clean)
        if hasattr(self, "fleet_status_bar"):
            self.fleet_status_bar.apply_theme(clean)
            self._refresh_fleet_status_bar()

    def _set_theme_pref(self, pref: str) -> None:
        self.theme_pref = pref
        self._pending_theme = None
        self._pending_theme_hits = 0
        if pref == "neutral":
            self.apply_theme("neutral")
        elif pref == "dark":
            self.apply_theme("dark")
        else:
            self._check_adaptive_theme(force=True)
        self._refresh_fleet_status_bar()

    def _on_tab_theme_probe(self, expected_tab: str) -> None:
        if self.active_tab != expected_tab:
            return
        self._check_adaptive_theme(on_tab_switch=True)

    def _check_adaptive_theme(self, force: bool = False, *, on_tab_switch: bool = False) -> None:
        """Flicker-proof adaptive theme monitor.

        Uses chrome-weighted 16x16 median luminance + wide [85, 145] Schmitt-trigger hysteresis +
        foreground/occlusion guard + 3-poll consecutive confirmation & 6s cooldown on the same tab.
        """
        if self.theme_pref != "auto" or self.isMinimized() or not self.isVisible():
            return
        if not force and (QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None):
            return
        slot = self.win_mgr.get_slot(self.active_tab)
        if not slot.is_alive() or not slot.hwnd:
            return

        # When staying on the same tab, apply hysteresis relative to current_theme.
        # On first probe / explicit switch, classify cleanly against the midpoint unless already remembered.
        current_is_dark: bool | None
        if force:
            current_is_dark = None
        elif on_tab_switch:
            remembered = self._slot_themes.get(self.active_tab)
            current_is_dark = (remembered == "dark") if remembered in ("dark", "neutral") else None
        else:
            current_is_dark = self.current_theme == "dark"

        is_dark = detect_window_is_dark(
            slot.hwnd,
            current_is_dark=current_is_dark,
            owner_hwnd=0 if force else self._owner_hwnd(),
        )
        if is_dark is None:
            return

        target = "dark" if is_dark else "neutral"
        if target == self.current_theme:
            self._pending_theme = None
            self._pending_theme_hits = 0
            self._slot_themes[self.active_tab] = target
            if force:
                self.apply_theme(target, force=True)
            return

        now = time.monotonic()
        if force or on_tab_switch:
            self._pending_theme = None
            self._pending_theme_hits = 0
            self._slot_themes[self.active_tab] = target
            self._last_theme_switch_ts = now
            self.apply_theme(target)
            return

        # Staying on the same tab: require 3 consecutive agreeing polls (~7.5s) + 6s cooldown
        if target == self._pending_theme:
            self._pending_theme_hits += 1
        else:
            self._pending_theme = target
            self._pending_theme_hits = 1

        if self._pending_theme_hits >= 3 and (now - self._last_theme_switch_ts) >= 6.0:
            self._pending_theme = None
            self._pending_theme_hits = 0
            self._slot_themes[self.active_tab] = target
            self._last_theme_switch_ts = now
            self.apply_theme(target)

    # ── Win11 Frameless Setup ────────────────────────────────────────────────

    def _enable_win11_frameless_frame(self) -> None:
        if not IS_WINDOWS or self._frameless_initialized:
            return
        try:
            hwnd = int(self.winId())
            dwmapi = ctypes.windll.dwmapi
            margins = _MARGINS(0, 0, 1, 0)
            dwmapi.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(margins))
            ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0027)
            self._frameless_initialized = True
        except Exception:
            pass

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._enable_win11_frameless_frame()
        QTimer.singleShot(20, self._align_top_bar_to_splitter)
        QTimer.singleShot(40, self._sync_win32_hotkeys)

    def _toggle_maximize(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    # ── Tab Switching, Tear-Off Popout & Autonomous Gemini Dispatch ──────────

    def switch_tab(self, slot_key: str) -> None:
        if slot_key not in APP_SLOTS:
            return
        self.active_tab = slot_key
        self._pending_theme = None
        self._pending_theme_hits = 0
        self._refresh_tab_ui()
        if self.theme_pref == "auto" and slot_key in self._slot_themes:
            self.apply_theme(self._slot_themes[slot_key])
        if self.auto_attach:
            self._auto_attach_slot(slot_key)
            self.sync_active_window(activate=True, force=True)
            QTimer.singleShot(280, lambda k=slot_key: self._on_tab_theme_probe(k))

    # ── Reliable Desktop Delivery Queue (Gemini & Unwatched Antigravity) ─────

    def _poll_pending_desktop_deliveries(self) -> None:
        if not self.auto_attach or not self.isVisible():
            return
        kinds: list[str] = []
        if self.chat_panel.auto_send_gemini:
            kinds.append("gemini")
        if self.chat_panel.auto_send_antigravity:
            kinds.append("antigravity")
        if not kinds:
            return
        try:
            items = self.chat_panel.client.poll_desktop_deliveries(kinds=",".join(kinds), timeout=0.0)
        except Exception:
            return
        for item in items:
            self._enqueue_desktop_delivery(item)

    def _enqueue_desktop_delivery(self, payload: dict[str, Any]) -> None:
        did = str(payload.get("delivery_id") or "")
        if did:
            if did in self._dispatched_delivery_ids:
                return
            self._dispatched_delivery_ids.add(did)
            if len(self._dispatched_delivery_ids) > 500:
                self._dispatched_delivery_ids = set(list(self._dispatched_delivery_ids)[-250:])
        self._dispatch_queue.append(dict(payload))
        self._drain_dispatch_queue()

    def _drain_dispatch_queue(self) -> None:
        if self._dispatch_busy or not self._dispatch_queue:
            return
        job = self._dispatch_queue.pop(0)
        kind = str(job.get("target_kind") or "").lower()
        if not kind:
            tid = str(job.get("target_member_id") or "")
            kind = "antigravity" if tid.startswith("#A") else "gemini"
        self._dispatch_busy = True
        if kind == "antigravity":
            self._dispatch_to_antigravity(job)
        else:
            self._dispatch_to_gemini(job)

    def _finish_current_dispatch(self) -> None:
        self._dispatch_busy = False
        if self._dispatch_queue:
            QTimer.singleShot(350, self._drain_dispatch_queue)

    def _on_antigravity_dispatch(self, payload: dict[str, Any]) -> None:
        if not self.chat_panel.auto_send_antigravity:
            return
        item = dict(payload)
        item.setdefault("target_kind", "antigravity")
        self._enqueue_desktop_delivery(item)

    def _dispatch_to_antigravity(self, payload: dict[str, Any]) -> None:
        raw_content = str(payload.get("content") or "").strip()
        delivery_id = str(payload.get("delivery_id") or "")
        if not raw_content:
            self._finish_current_dispatch()
            return
        sender_id = str(payload.get("sender_id") or "#0")
        sender_title = str(payload.get("sender_title") or "")
        target_id = str(payload.get("target_member_id") or "#A1")
        target_title = str(payload.get("target_title") or "")
        group_name = str(payload.get("group_name") or payload.get("group_id") or "全体")
        mode = str(payload.get("mode") or "group")
        vis = [m for m in (payload.get("visible_to") or []) if m != "#0"]
        who = f"{sender_id} {sender_title}".strip()
        if mode == "direct":
            header = f"[NexusDesk 私聊 · 来自 {who}]"
            reply_hint = f'（请使用 nexus_send 工具直接回复，例：nexus_send(sender_id="{target_id}", to="{sender_id}", message="...")）'
        else:
            vis_str = f" · 仅 {', '.join(vis)} 可见" if vis else ""
            header = f"[NexusDesk 群聊「{group_name}」 · 来自 {who}{vis_str}]"
            reply_hint = f'（请使用 nexus_send 工具回复，例：nexus_send(sender_id="{target_id}", group="{group_name}", visible_to=["{sender_id}"], message="...")）'
        text = f"{header}\n{raw_content}\n\n{reply_hint}"

        prev_tab = self.active_tab
        slot = self.win_mgr.get_slot("antigravity")
        if not slot.is_alive():
            self._auto_attach_slot("antigravity")

        if slot.is_alive() and slot.hwnd:
            self.chat_panel.set_gemini_helper_status(f"正在投递消息给 Antigravity {target_id}（{target_title[:16]}）…")
            if self.active_tab != "antigravity":
                self.switch_tab("antigravity")
                delay = 280
            else:
                delay = 60
            QTimer.singleShot(
                delay,
                lambda: self._execute_antigravity_send(slot.hwnd, text, target_title, target_id, delivery_id, prev_tab),
            )
            return

        # Antigravity isn't running: fail gracefully with clear error
        self.chat_panel.set_gemini_helper_status("Antigravity 窗口未运行，无法自动投递")
        QTimer.singleShot(4000, lambda: self.chat_panel.set_gemini_helper_status(""))
        if delivery_id:
            try:
                self.chat_panel.client.ack_delivery(delivery_id, "failed", "Antigravity 窗口未运行")
            except Exception:
                pass
        self._finish_current_dispatch()

    def _execute_antigravity_send(
        self,
        hwnd: int | None,
        text: str,
        target_title: str,
        target_id: str,
        delivery_id: str,
        prev_tab: str,
    ) -> None:
        if not hwnd:
            if delivery_id:
                try:
                    self.chat_panel.client.ack_delivery(delivery_id, "failed", "Antigravity 窗口无效")
                except Exception:
                    pass
            self._finish_current_dispatch()
            return

        # Bring NexusDesk & embedded Antigravity to foreground ON the Qt main thread BEFORE
        # starting the background QThread UIA worker (prevents SetParent+UIA deadlock!).
        if IS_WINDOWS:
            try:
                focus_embedded_child(self._owner_hwnd(), hwnd)
            except Exception:
                pass

        worker = AntigravitySendWorker(
            hwnd=hwnd,
            text=text,
            target_title=target_title,
            bridge=get_shared_agy_uia_bridge(),
            parent=self,
        )
        worker.send_finished.connect(
            lambda ok, msg, tid=target_id, tt=target_title, did=delivery_id, pt=prev_tab: self._on_antigravity_send_done(
                ok, msg, tid, tt, did, pt
            )
        )
        self._agy_send_worker = worker
        worker.start()

    def _on_antigravity_send_done(
        self,
        ok: bool,
        msg: str,
        target_id: str,
        target_title: str,
        delivery_id: str,
        prev_tab: str,
    ) -> None:
        if delivery_id:
            try:
                self.chat_panel.client.ack_delivery(delivery_id, "delivered" if ok else "failed", "" if ok else msg)
            except Exception:
                pass
        if ok:
            self.chat_panel.set_gemini_helper_status(f"已投递给 {target_id}（{target_title[:16]}）")
            QTimer.singleShot(3000, lambda: self.chat_panel.set_gemini_helper_status(""))
            if prev_tab in APP_SLOTS and prev_tab != "antigravity":
                QTimer.singleShot(450, lambda: self.switch_tab(prev_tab))
        else:
            self.chat_panel.set_gemini_helper_status(f"投递 {target_id} 失败：{msg}")
            QTimer.singleShot(4500, lambda: self.chat_panel.set_gemini_helper_status(""))
        self._finish_current_dispatch()

    def _on_gemini_dispatch(self, payload: dict[str, Any]) -> None:
        item = dict(payload)
        item.setdefault("target_kind", "gemini")
        self._enqueue_desktop_delivery(item)

    def _dispatch_to_gemini(self, payload: dict[str, Any]) -> None:
        """Silent-Helper Auto-Dispatch: submit to Gemini.exe, watch Triple-Lock completion,
        and auto-return full Markdown answer directly back to the original requester!"""
        raw_content = str(payload.get("content") or "").strip()
        if not raw_content:
            self._finish_current_dispatch()
            return
        sender_id = str(payload.get("sender_id") or "#0")
        sender_title = str(payload.get("sender_title") or "")
        if sender_id and not raw_content.startswith("[来自 NexusDesk"):
            text = f"[来自 NexusDesk {sender_id} {sender_title}]\n{raw_content}"
        else:
            text = raw_content
        delivery_id = str(payload.get("delivery_id") or "")
        new_chat = bool(payload.get("new_chat", self.chat_panel.gemini_new_chat))
        prev_tab = self.active_tab

        slot = self.win_mgr.get_slot("gemini")
        if not slot.is_alive():
            self._auto_attach_slot("gemini")

        if slot.is_alive() and slot.hwnd:
            self.win_mgr.set_slot_keep_alive("gemini", True)
            self.switch_tab("gemini")
            QTimer.singleShot(
                240,
                lambda: self._execute_gemini_send(slot.hwnd, text, new_chat, delivery_id, payload, prev_tab),
            )
            return

        # Gemini isn't open yet: launch it automatically and retry sending once window appears!
        self.chat_panel.set_gemini_helper_status("正在后台启动 Gemini 小助手…")
        ok, _ = launch_app("gemini")
        if ok:
            self._wait_and_send_gemini(text, new_chat, delivery_id, payload, prev_tab, attempts_left=24)
        else:
            self.chat_panel.set_gemini_helper_status("")
            if delivery_id:
                try:
                    self.chat_panel.client.ack_delivery(delivery_id, "failed", "无法启动 Gemini.exe")
                except Exception:
                    pass
            self._finish_current_dispatch()

    def _wait_and_send_gemini(
        self,
        text: str,
        new_chat: bool,
        delivery_id: str,
        payload: dict[str, Any],
        prev_tab: str,
        attempts_left: int,
    ) -> None:
        self._auto_attach_slot("gemini")
        slot = self.win_mgr.get_slot("gemini")
        if slot.is_alive() and slot.hwnd:
            self.win_mgr.set_slot_keep_alive("gemini", True)
            self.switch_tab("gemini")
            QTimer.singleShot(
                700,
                lambda: self._execute_gemini_send(slot.hwnd, text, new_chat, delivery_id, payload, prev_tab),
            )
            return
        if attempts_left <= 0:
            self.chat_panel.set_gemini_helper_status("")
            if delivery_id:
                try:
                    self.chat_panel.client.ack_delivery(delivery_id, "failed", "等待 Gemini 窗口启动超时")
                except Exception:
                    pass
            self._finish_current_dispatch()
            return
        QTimer.singleShot(
            700,
            lambda: self._wait_and_send_gemini(text, new_chat, delivery_id, payload, prev_tab, attempts_left - 1),
        )

    def _execute_gemini_send(
        self,
        hwnd: int | None,
        text: str,
        new_chat: bool,
        delivery_id: str,
        payload: dict[str, Any],
        prev_tab: str,
    ) -> None:
        if not hwnd:
            self.win_mgr.set_slot_keep_alive("gemini", False)
            self.chat_panel.set_gemini_helper_status("")
            self._finish_current_dispatch()
            return

        # Focus embedded Gemini on Qt main thread BEFORE starting the off-thread UIA send worker
        if IS_WINDOWS:
            try:
                focus_embedded_child(self._owner_hwnd(), hwnd)
            except Exception:
                pass

        bridge = get_shared_uia_bridge()
        worker = GeminiSendWorker(
            hwnd=hwnd,
            text=text,
            new_chat=new_chat,
            bridge=bridge,
            parent=self,
        )
        worker.send_finished.connect(
            lambda ok, err_msg, baseline, h=hwnd, nc=new_chat, did=delivery_id, pl=dict(payload), pt=prev_tab: self._on_gemini_send_done(
                ok, err_msg, baseline, h, nc, did, pl, pt
            )
        )
        self._gemini_send_worker = worker
        worker.start()

    def _on_gemini_send_done(
        self,
        ok: bool,
        err_msg: str,
        baseline: dict[str, Any],
        hwnd: int,
        new_chat: bool,
        delivery_id: str,
        payload: dict[str, Any],
        prev_tab: str,
    ) -> None:
        if delivery_id:
            try:
                self.chat_panel.client.ack_delivery(delivery_id, "delivered" if ok else "failed", "" if ok else err_msg)
            except Exception:
                pass

        if not ok:
            self.win_mgr.set_slot_keep_alive("gemini", False)
            self.chat_panel.set_gemini_helper_status(f"Gemini 发送失败：{err_msg}")
            QTimer.singleShot(4000, lambda: self.chat_panel.set_gemini_helper_status(""))
            self._finish_current_dispatch()
            return

        # Cancel any prior watcher safely before launching the new Triple-Lock watcher
        if self._gemini_reply_worker is not None and self._gemini_reply_worker.isRunning():
            self._gemini_reply_worker.cancel()
            self._gemini_reply_worker.wait(500)

        worker = GeminiAutoReplyWorker(
            hwnd=hwnd,
            job=payload,
            baseline=baseline if isinstance(baseline, dict) else {},
            new_chat=new_chat,
            bridge=get_shared_uia_bridge(),
            parent=self,
        )
        worker.status_changed.connect(self.chat_panel.set_gemini_helper_status)
        worker.reply_ready.connect(self._on_gemini_reply_ready)
        worker.failed.connect(self._on_gemini_reply_failed)
        self._gemini_reply_worker = worker
        worker.start()

        # If user was working in DSH or Antigravity, silently switch right back while Gemini
        # keeps rendering & thinking behind the active tab (keep_render_alive=True)!
        if prev_tab in APP_SLOTS and prev_tab != "gemini":
            QTimer.singleShot(450, lambda: self.switch_tab(prev_tab))
        # Release UI send slot so Antigravity deliveries don't stall while Gemini thinks in background
        QTimer.singleShot(600, self._finish_current_dispatch)

    def _on_gemini_reply_ready(self, data: dict[str, Any]) -> None:
        self.win_mgr.set_slot_keep_alive("gemini", False)
        self.sync_active_window(activate=False, force=False)
        self.chat_panel.set_gemini_helper_status("")

        reply_text = str(data.get("reply_text") or "").strip()
        if not reply_text:
            return
        target_id = str(data.get("target_member_id") or "#G1")
        orig_sender = str(data.get("sender_id") or "#0")
        orig_group = str(data.get("group_id") or "all")
        orig_mode = str(data.get("mode") or "group")

        try:
            if orig_sender != "#0":
                if orig_mode == "direct":
                    self.chat_panel.client.send_message(
                        sender_id=target_id,
                        to=orig_sender,
                        content=reply_text,
                        wake=True,
                    )
                else:
                    # Silent Helper return: ONLY visible to original requester (+ Operator God View),
                    # wakes ONLY the original requester and NEVER spams or wakes other conversations!
                    self.chat_panel.client.send_message(
                        sender_id=target_id,
                        group_id=orig_group,
                        visible_to=[orig_sender],
                        content=reply_text,
                        wake=True,
                    )
            else:
                self.chat_panel.client.send_message(
                    sender_id=target_id,
                    group_id=orig_group,
                    visible_to=["#0"],
                    content=reply_text,
                    wake=False,
                )
            self.chat_panel.refresh_messages()
        except Exception as exc:
            self.chat_panel.set_gemini_helper_status(f"Gemini 回传写入失败：{exc}")
            QTimer.singleShot(4500, lambda: self.chat_panel.set_gemini_helper_status(""))

    def _on_gemini_reply_failed(self, reason: str) -> None:
        self.win_mgr.set_slot_keep_alive("gemini", False)
        self.sync_active_window(activate=False, force=False)
        self.chat_panel.set_gemini_helper_status(f"Gemini 小助手：{reason}")
        QTimer.singleShot(5000, lambda: self.chat_panel.set_gemini_helper_status(""))

    def set_chat_visible(self, visible: bool) -> None:
        self.chat_visible = bool(visible)
        self.chat_panel.setVisible(self.chat_visible)
        self.btn_chat.setChecked(self.chat_visible)
        self._align_top_bar_to_splitter()
        QTimer.singleShot(25, lambda: self.sync_active_window(force=True))

    def _refresh_tab_ui(self) -> None:
        for key, tab in self.tabs.items():
            tab.set_active(key == self.active_tab)
            slot = self.win_mgr.get_slot(key)
            tab.set_attached(slot.is_alive(), slot.title)

        meta = APP_META[self.active_tab]
        active_slot = self.win_mgr.get_slot(self.active_tab)
        if active_slot.is_alive():
            self.empty_card.hide()
        else:
            self.empty_icon.setPixmap(make_brand_pixmap(self.active_tab, 52))
            self.empty_title.setText(meta["full_name"])
            self.empty_desc.setText(
                f"当前未检测到运行中的 {meta['name']} 窗口。\n"
                "启动后将真正锁入右侧视口（不可被单独拖走）；关闭 NexusDesk 时会自动安全释放独立窗口。"
            )
            self.empty_launch_btn.setText(f"启动 {meta['name']}")
            self.empty_launch_btn.setStyleSheet(
                f"QPushButton {{ background: {meta['accent']}; color: #FFFFFF; border: none; "
                "border-radius: 9px; padding: 8px 20px; font-weight: 700; font-size: 12.5px; }"
            )
            self.empty_card.show()

    # ── Win32 Window Discovery & Locked Child Sync ───────────────────────────

    def _owner_hwnd(self) -> int:
        return int(self.winId())

    def _stage_hwnd(self) -> int:
        return int(self.stage.winId())

    def rebind_all_windows(self) -> None:
        for key in APP_SLOTS:
            self._auto_attach_slot(key)
        self._refresh_tab_ui()
        self.sync_active_window(activate=False, force=True)
        self._sync_live_gemini_meta()
        QTimer.singleShot(300, lambda: self._check_adaptive_theme(on_tab_switch=True))

    def _sync_live_gemini_meta(self) -> None:
        slot = self.win_mgr.get_slot("gemini")
        try:
            self.chat_panel.client.refresh_discovery(
                gemini_title=slot.title if slot.is_alive() else "",
                gemini_running=slot.is_alive(),
            )
        except Exception:
            pass

    def _auto_attach_slot(self, key: str) -> None:
        slot = self.win_mgr.get_slot(key)
        if slot.is_alive():
            self.tabs[key].set_attached(True, slot.title)
            return
        candidates = find_app_windows(key, include_hidden_hwnds=self.win_mgr.managed_hwnds())
        if candidates:
            ok = self.win_mgr.attach_slot(key, candidates[0].hwnd, self._owner_hwnd())
            self.tabs[key].set_attached(ok, candidates[0].title if ok else "")
        else:
            self.tabs[key].set_attached(False)

    def sync_active_window(self, activate: bool = False, force: bool = False) -> None:
        if not self.auto_attach or self.isMinimized() or not self.isVisible():
            return
        self.win_mgr.sync_stack(
            self.active_tab,
            self._owner_hwnd(),
            self._stage_hwnd(),
            activate=activate,
            force=force,
        )
        self._refresh_tab_ui()

    def _tick_sync(self) -> None:
        if self.isMinimized() or not self.isVisible():
            return
        for key in APP_SLOTS:
            slot = self.win_mgr.get_slot(key)
            if not slot.is_alive():
                cands = find_app_windows(key)
                if cands:
                    self.win_mgr.attach_slot(key, cands[0].hwnd, self._owner_hwnd())
                    self._refresh_tab_ui()
                    self.sync_active_window(activate=False, force=True)
            else:
                self.tabs[key].set_attached(True, slot.title)

        active = self.win_mgr.get_slot(self.active_tab)
        if active.is_alive():
            active.show_active_in_stage(self._owner_hwnd(), self._stage_hwnd(), activate=False, force=False)

    def _open_tab_window_menu(self, slot_key: str, global_pos: QPoint) -> None:
        meta = APP_META[slot_key]
        cands = find_app_windows(slot_key, include_hidden_hwnds=self.win_mgr.managed_hwnds())
        menu = QMenu(self)
        if not cands:
            a_launch = menu.addAction(f"启动 {meta['full_name']}")
            a_launch.triggered.connect(lambda: self.launch_app_for_slot(slot_key))
        else:
            for c in cands:
                act = menu.addAction(c.label)
                act.triggered.connect(lambda _ch=False, cand=c: self._attach_specific(slot_key, cand))
            menu.addSeparator()
            a_det = menu.addAction(f"独立弹出 {meta['name']} 到桌面与任务栏")
            a_det.triggered.connect(lambda: self._detach_slot(slot_key))
        menu.exec(global_pos)

    def _attach_specific(self, slot_key: str, cand: WindowCandidate) -> None:
        self.win_mgr.attach_slot(slot_key, cand.hwnd, self._owner_hwnd())
        self.active_tab = slot_key
        self._refresh_tab_ui()
        self.sync_active_window(activate=True, force=True)

    def _detach_slot(self, slot_key: str) -> None:
        self.win_mgr.detach_slot(slot_key)
        self._refresh_tab_ui()

    def detach_all_windows(self) -> None:
        self.win_mgr.detach_all()
        self._refresh_tab_ui()

    def launch_app_for_slot(self, slot_key: str) -> None:
        ok, msg = launch_app(slot_key)
        if not ok:
            QMessageBox.warning(self, "启动失败", msg)
            return
        QTimer.singleShot(2500, self.rebind_all_windows)
        QTimer.singleShot(5500, self.rebind_all_windows)

    def _open_settings_menu(self) -> None:
        menu = QMenu(self)
        t_auto = menu.addAction(("● " if self.theme_pref == "auto" else "   ") + "主题：自动跟随当前软件明暗（推荐）")
        t_neu = menu.addAction(("● " if self.theme_pref == "neutral" else "   ") + "主题：锁定中性钛灰")
        t_dark = menu.addAction(("● " if self.theme_pref == "dark" else "   ") + "主题：锁定深色工作室")
        t_auto.triggered.connect(lambda: self._set_theme_pref("auto"))
        t_neu.triggered.connect(lambda: self._set_theme_pref("neutral"))
        t_dark.triggered.connect(lambda: self._set_theme_pref("dark"))
        menu.addSeparator()
        a_embed = menu.addAction(("● " if self.host_mode == "embed" else "   ") + "真子窗口锁死内嵌模式（推荐 · 不可拖离）")
        a_sync = menu.addAction(("● " if self.host_mode == "sync" else "   ") + "重叠贴合兼容模式（备选）")
        a_embed.triggered.connect(lambda: self._set_host_mode("embed"))
        a_sync.triggered.connect(lambda: self._set_host_mode("sync"))
        menu.addSeparator()
        for key in APP_SLOTS:
            act = menu.addAction(f"启动 {APP_META[key]['full_name']}")
            act.triggered.connect(lambda _c=False, k=key: self.launch_app_for_slot(k))
        menu.exec(self.btn_settings.mapToGlobal(self.btn_settings.rect().bottomRight()))

    def _set_host_mode(self, mode: str) -> None:
        self.host_mode = mode
        self.win_mgr.set_mode(mode)
        QTimer.singleShot(40, lambda: self.sync_active_window(force=True))

    # ── Win32 Frameless Hit-Testing & Lockstep Sync ──────────────────────────

    def _point_in_topbar_control(self, sx: int, sy: int) -> bool:
        dpr = self.windowHandle().devicePixelRatio() if self.windowHandle() else self.devicePixelRatioF()
        pt = QPoint(int(round(sx / dpr)), int(round(sy / dpr)))
        for w in self._topbar_interactive_widgets:
            if not w.isVisible():
                continue
            tl = w.mapToGlobal(QPoint(0, 0))
            if tl.x() <= pt.x() <= tl.x() + w.width() and tl.y() <= pt.y() <= tl.y() + w.height():
                return True
        return False

    def _is_topbar_control_widget(self, w: QWidget) -> bool:
        for ctrl in self._topbar_interactive_widgets:
            if w is ctrl or ctrl.isAncestorOf(w):
                return True
        return False

    def _is_in_app_tab(self, w: QWidget) -> bool:
        for tab in self.tabs.values():
            if w is tab or tab.isAncestorOf(w):
                return True
        return False

    def _cursor_in_stage(self) -> bool:
        if not IS_WINDOWS:
            return False
        rect = get_native_rect(self._stage_hwnd())
        if rect is None:
            return False
        pt = wt.POINT()
        if not ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            return False
        sx, sy, sw, sh = rect
        return sx <= pt.x < sx + sw and sy <= pt.y < sy + sh

    def _handover_focus_to_stage(self, *, force_ime_bounce: bool = False) -> None:
        """Immediately release Qt left-panel focus and hand Win32 keyboard/IME focus to the active embedded app."""
        if not IS_WINDOWS or self.isMinimized() or not self.isVisible():
            return
        active = self.win_mgr.get_slot(self.active_tab)
        if not active.is_alive() or not active.hwnd:
            return
        self._last_focus_zone = "stage"
        fw = QApplication.focusWidget()
        if fw is not None and fw is not self.stage and not self.stage.isAncestorOf(fw):
            fw.clearFocus()
        user32 = ctypes.windll.user32
        cur = user32.GetFocus()
        cur_is_ours = False
        if cur:
            pid = wt.DWORD(0)
            user32.GetWindowThreadProcessId(cur, ctypes.byref(pid))
            cur_is_ours = int(pid.value) == os.getpid()
        if force_ime_bounce or not cur or cur_is_ours:
            focus_embedded_child(self._owner_hwnd(), active.hwnd, bounce_ime=force_ime_bounce)

    def _on_app_returned_to_foreground(self) -> None:
        """Restore Chinese IME / TSF focus cleanly after returning to NexusDesk from another app."""
        if not IS_WINDOWS or not self.auto_attach or self.isMinimized() or not self.isVisible():
            return
        if QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None:
            return
        if ctypes.windll.user32.GetForegroundWindow() != self._owner_hwnd():
            return

        # If the user clicked into or was typing in a Qt text input on the left chat panel,
        # keep focus on Qt and refresh Qt's input method context.
        fw = QApplication.focusWidget()
        in_qt_text = isinstance(fw, (QPlainTextEdit, QLineEdit, QComboBox)) and not self.stage.isAncestorOf(fw)
        if in_qt_text and not self._cursor_in_stage():
            try:
                reclaim_win32_focus(int(fw.window().winId()))
                im = QApplication.inputMethod()
                if im is not None:
                    im.update(Qt.InputMethodQuery.ImEnabled)
            except Exception:
                pass
            return

        # Otherwise wake up the embedded Electron app's TSF Chinese IME context via focus bounce!
        self._handover_focus_to_stage(force_ime_bounce=True)

    def _tick_focus_handover(self) -> None:
        """30ms watchdog: catches clicks inside embedded Chromium/D3D child windows (even when
        WS_EX_NOPARENTNOTIFY suppresses WM_PARENTNOTIFY and main_hwnd is already foreground)."""
        if not IS_WINDOWS or not self.auto_attach or self.isMinimized() or not self.isVisible():
            self._was_foreground = False
            return
        if QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None:
            return
        user32 = ctypes.windll.user32
        main_hwnd = self._owner_hwnd()
        is_fg = user32.GetForegroundWindow() == main_hwnd
        if is_fg:
            self._register_win32_hotkeys()
            if not self._was_foreground:
                self._was_foreground = True
                self._ime_restore_timer.start()
        else:
            if self._was_foreground:
                self._was_foreground = False
                active = self.win_mgr.get_slot(self.active_tab)
                if active.is_alive() and active.hwnd:
                    notify_embedded_child_app_active(active.hwnd, False)
            self._unregister_win32_hotkeys()
            return
        # 0x8001 catches both currently-held clicks AND super-fast <20ms clicks since last tick!
        clicked = bool((user32.GetAsyncKeyState(VK_LBUTTON) | user32.GetAsyncKeyState(VK_RBUTTON)) & 0x8001)
        if not clicked:
            return
        if self._cursor_in_stage():
            self._handover_focus_to_stage()

    def _ensure_active_child_focus(self) -> None:
        self._handover_focus_to_stage(force_ime_bounce=True)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        """Handle reliable empty-topbar window drag/double-click AND Win32 focus reclaim for Qt inputs."""
        if event is not None and isinstance(watched, QWidget):
            et = event.type()

            # 1. Reliable fallback for dragging & double-clicking empty areas of the top bar
            if watched is self.top_bar or self.top_bar.isAncestorOf(watched):
                if not self._is_topbar_control_widget(watched):
                    if et == QEvent.Type.MouseButtonDblClick and event.button() == Qt.MouseButton.LeftButton:
                        self._toggle_maximize()
                        return True
                    if et == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                        wh = self.windowHandle()
                        if wh is not None and wh.startSystemMove():
                            return True

            # 2. Reclaim Win32 keyboard & Chinese IME focus ONLY on explicit user click or explicit
            #    user focus into a Qt text input/dialog (NEVER on background timer widget rebuilds!)
            if IS_WINDOWS and watched is not self.stage and not self.stage.isAncestorOf(watched) and not self._is_in_app_tab(watched):
                should_reclaim = False
                if et == QEvent.Type.MouseButtonPress:
                    should_reclaim = True
                elif et == QEvent.Type.FocusIn and isinstance(watched, (QPlainTextEdit, QLineEdit, QComboBox)):
                    if event.reason() in (
                        Qt.FocusReason.MouseFocusReason,
                        Qt.FocusReason.TabFocusReason,
                        Qt.FocusReason.BacktabFocusReason,
                    ):
                        should_reclaim = True
                if should_reclaim:
                    top_win = watched.window()
                    if top_win is not None and (top_win is self or top_win.parent() is self or self.isAncestorOf(top_win)):
                        self._last_focus_zone = "chat"
                        try:
                            reclaim_win32_focus(int(top_win.winId()))
                        except Exception:
                            pass
        return super().eventFilter(watched, event)

    def nativeEvent(self, eventType, message):  # noqa: N802
        if IS_WINDOWS and eventType in (b"windows_generic_MSG", "windows_generic_MSG"):
            try:
                msg = wt.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and msg.hWnd == int(self.winId()):
                    if self._handle_win32_hotkey(int(msg.wParam)):
                        return True, 0
                if msg.message == WM_ACTIVATEAPP and msg.hWnd == int(self.winId()):
                    if msg.wParam:
                        self._was_foreground = True
                        if self.auto_attach:
                            self._ime_restore_timer.start()
                    else:
                        self._was_foreground = False
                        active = self.win_mgr.get_slot(self.active_tab)
                        if active.is_alive() and active.hwnd:
                            notify_embedded_child_app_active(active.hwnd, False)
                if msg.message == WM_MOUSEACTIVATE and msg.hWnd == int(self.winId()):
                    # Clicking inside an embedded Electron app bubbles WM_MOUSEACTIVATE here:
                    # NEVER steal focus back to NexusMainWindow; instead bounce TSF/IME focus cleanly!
                    if self._cursor_in_stage():
                        self._ime_restore_timer.start()
                if msg.message == WM_NCCALCSIZE and msg.wParam:
                    user32 = ctypes.windll.user32
                    if user32.IsZoomed(msg.hWnd):
                        params = _NCCALCSIZE_PARAMS.from_address(msg.lParam)
                        pad = user32.GetSystemMetrics(SM_CXPADDEDBORDER)
                        fx = user32.GetSystemMetrics(SM_CXFRAME) + pad
                        fy = user32.GetSystemMetrics(SM_CYFRAME) + pad
                        params.rgrc[0].left += fx
                        params.rgrc[0].top += fy
                        params.rgrc[0].right -= fx
                        params.rgrc[0].bottom -= fy
                    return True, 0

                if msg.message == WM_NCHITTEST:
                    sx = ctypes.c_short(msg.lParam & 0xFFFF).value
                    sy = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
                    rect = get_native_rect(msg.hWnd)
                    if rect is not None:
                        wx, wy, ww, wh = rect
                        wr = wx + ww
                        wb = wy + wh
                        border = 8
                        if not ctypes.windll.user32.IsZoomed(msg.hWnd):
                            left = sx < wx + border
                            right = sx >= wr - border
                            top = sy < wy + border
                            bottom = sy >= wb - border
                            if top and left:
                                return True, HTTOPLEFT
                            if top and right:
                                return True, HTTOPRIGHT
                            if bottom and left:
                                return True, HTBOTTOMLEFT
                            if bottom and right:
                                return True, HTBOTTOMRIGHT
                            if left:
                                return True, HTLEFT
                            if right:
                                return True, HTRIGHT
                            if top:
                                return True, HTTOP
                            if bottom:
                                return True, HTBOTTOM

                        dpr = self.windowHandle().devicePixelRatio() if self.windowHandle() else self.devicePixelRatioF()
                        bar_h = int(round(self.top_bar.height() * dpr))
                        if wy <= sy <= wy + bar_h and not self._point_in_topbar_control(sx, sy):
                            return True, HTCAPTION

                if self.auto_attach and msg.message in (WM_WINDOWPOSCHANGED, WM_MOVING, WM_SIZING, WM_EXITSIZEMOVE):
                    active = self.win_mgr.get_slot(self.active_tab)
                    if active.is_alive() and not self.isMinimized():
                        active.show_active_in_stage(
                            self._owner_hwnd(), self._stage_hwnd(), activate=False, force=False
                        )
            except Exception:
                pass
        return super().nativeEvent(eventType, message)

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        self.sync_active_window(force=False)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._align_top_bar_to_splitter()
        self.sync_active_window(force=False)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange:
            self._sync_win32_hotkeys()
            if self.isActiveWindow() and self.auto_attach:
                self._ime_restore_timer.start()
        if event.type() == QEvent.Type.WindowStateChange:
            p = palette(self.current_theme)
            self.btn_max.setIcon(make_icon("restore" if self.isMaximized() else "maximize", p["win_ctrl_color"], 13))
            if self.isMaximized():
                self._root_layout.setContentsMargins(0, 0, 0, 0)
            else:
                self._root_layout.setContentsMargins(4, 0, 4, 4)
            self._align_top_bar_to_splitter()
            if self.isMinimized():
                self.win_mgr.hide_all_on_minimize(self._owner_hwnd())
            else:
                QTimer.singleShot(50, lambda: self.sync_active_window(force=True))

    def _center_on_screen_if_oversized(self) -> None:
        """Keep NexusDesk a clean draggable desktop window on startup (never accidentally fullscreen)."""
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        max_w = max(980, int(avail.width() * 0.82))
        max_h = max(640, int(avail.height() * 0.82))
        w = min(self.width(), max_w)
        h = min(self.height(), max_h)
        if w != self.width() or h != self.height():
            self.resize(w, h)
        self.move(
            avail.x() + max(0, (avail.width() - self.width()) // 2),
            avail.y() + max(0, (avail.height() - self.height()) // 2),
        )

    def _save_ui_state(self) -> None:
        try:
            self._state_file.parent.mkdir(parents=True, exist_ok=True)
            geom = self.normalGeometry() if self.isMaximized() else self.geometry()
            data = {
                "width": geom.width(),
                "height": geom.height(),
                "active_tab": self.active_tab,
                "chat_visible": self.chat_visible,
                "host_mode": self.host_mode,
                "theme_pref": self.theme_pref,
                "splitter_sizes": self.main_splitter.sizes(),
            }
            self._state_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _load_ui_state(self) -> None:
        if not self._state_file.exists():
            return
        try:
            data = json.loads(self._state_file.read_text(encoding="utf-8"))
            w = int(data.get("width", 1280))
            h = int(data.get("height", 780))
            if w >= 980 and h >= 640:
                self.resize(w, h)
            if data.get("active_tab") in APP_SLOTS:
                self.active_tab = data["active_tab"]
            if "chat_visible" in data:
                self.chat_visible = bool(data["chat_visible"])
                self.chat_panel.setVisible(self.chat_visible)
                self.btn_chat.setChecked(self.chat_visible)
            if data.get("host_mode") in ("embed", "sync"):
                self.host_mode = data["host_mode"]
                self.win_mgr.set_mode(self.host_mode)
            if data.get("theme_pref") in ("auto", "neutral", "dark"):
                self.theme_pref = data["theme_pref"]
                if self.theme_pref in ("neutral", "dark"):
                    self.current_theme = self.theme_pref
            if isinstance(data.get("splitter_sizes"), list) and len(data["splitter_sizes"]) == 2:
                self.main_splitter.setSizes([int(x) for x in data["splitter_sizes"]])
        except Exception:
            pass

    def closeEvent(self, event: QCloseEvent) -> None:
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
            if self._native_hit_filter is not None:
                app.removeNativeEventFilter(self._native_hit_filter)
                self._native_hit_filter = None
        self._sync_timer.stop()
        self._focus_timer.stop()
        self._ime_restore_timer.stop()
        self._theme_timer.stop()
        self._gem_meta_timer.stop()
        self._deliver_poll_timer.stop()
        self._unregister_win32_hotkeys()
        for w in (self._gemini_send_worker, self._agy_send_worker):
            if w is not None and w.isRunning():
                w.wait(1000)
        if self._gemini_reply_worker is not None and self._gemini_reply_worker.isRunning():
            self._gemini_reply_worker.cancel()
            self._gemini_reply_worker.wait(1000)
        get_shared_uia_bridge().shutdown()
        get_shared_agy_uia_bridge().shutdown()
        self._save_ui_state()
        self.detach_all_windows()
        self.chat_panel.shutdown()
        super().closeEvent(event)
