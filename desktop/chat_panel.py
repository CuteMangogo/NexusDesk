"""NexusDesk v7 Multi-Agent Group Command Hub, Searchable QQ-Style Picker & Contacts.

Highlights:
  1. Left-side Multi-Agent Command Center with [群聊] & [联系人] tabs + unread group indicators.
  2. Default-OFF Selective Recipient Picker (ZERO accidental wakeups!) now featuring instant
     live search + "仅亮灯" filter across 100+ conversations + removable composer recipient chips.
  3. Rich Markdown-lite MessageCardWidget with code blocks, collapsible long messages, colored
     delivery pills, 1-click Copy, and 1-click Isolated Reply ("仅回TA").
  4. In-chat message search bar + zero-twitching signature-diff rendering + scroll preservation.
  5. Antigravity UIA pasting OFF by default (pure background MCP/watch delivery); Gemini Silent
     Helper ON by default.
"""

from __future__ import annotations

import uuid
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .flow_layout import FlowLayout
from .hub_client import HubEventThread, HubHttpClient
from .icons import make_brand_pixmap, make_icon
from .theme import FONT_MONO, chat_qss, dialog_qss, palette
from .widgets import GroupEditorDialog, MessageCardWidget
from .widgets.dialogs import PLATFORM_SECTIONS
from .widgets.message_card import hsl_to_hex, member_display_name


def _member_is_lit(m: dict[str, Any]) -> bool:
    return bool(m.get("running") or m.get("watching") or m.get("online"))


class _EnterSendEdit(QPlainTextEdit):
    send_requested = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                super().keyPressEvent(event)
                return
            self.send_requested.emit()
            return
        super().keyPressEvent(event)


class ChatPanel(QWidget):
    """Multi-Agent Group Hub with Default-OFF Searchable Picker, Unread Dots, and v7 Cards."""

    close_requested = Signal()
    gemini_dispatch_requested = Signal(dict)
    antigravity_dispatch_requested = Signal(dict)
    state_synced = Signal(dict)

    def __init__(
        self,
        hub_url: str = "http://127.0.0.1:19840",
        theme_mode: str = "neutral",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ChatDrawerRoot")
        self.setMinimumWidth(330)

        self.hub_url = hub_url
        self.theme_mode = theme_mode
        self.client = HubHttpClient(hub_url)
        self.members: list[dict[str, Any]] = []
        self.member_map: dict[str, dict[str, Any]] = {}
        self.groups: list[dict[str, Any]] = []
        self._hub_online: bool = False
        self._dsh_connected: bool = False

        self.active_kind: str = "group"
        self.active_id: str = "all"
        self.viewer_id: str = "#0"
        self.wake_selected: bool = True
        self.auto_send_gemini: bool = True
        self.auto_send_antigravity: bool = False
        self.gemini_new_chat: bool = False

        # CRITICAL UX RULE: Every conversation starts UNSELECTED by default (zero accidental wakeups!)
        self._selected_by_group: dict[str, set[str]] = {}
        self._folder_expanded: dict[str, bool] = {"dsh": False, "antigravity": False, "gemini": False}
        self._picker_checkboxes: dict[str, QCheckBox] = {}
        self._seen_group_ts: dict[str, int] = {}

        # Diff-rendering signatures (ZERO UI twitching or scroll resets!)
        self._last_groups_sig: Any = None
        self._last_picker_sig: Any = None
        self._last_contacts_sig: Any = None
        self._last_msgs_sig: Any = None
        self._last_msg_tail_id: str | None = None
        self._last_msg_scope: tuple[str, str, str, str] | None = None

        self._build_ui()
        self.apply_theme(theme_mode)

        self._state_debounce = QTimer(self)
        self._state_debounce.setSingleShot(True)
        self._state_debounce.setInterval(260)
        self._state_debounce.timeout.connect(self.refresh_state)

        self._msg_debounce = QTimer(self)
        self._msg_debounce.setSingleShot(True)
        self._msg_debounce.setInterval(120)
        self._msg_debounce.timeout.connect(self.refresh_messages)

        self._sse = HubEventThread(hub_url, self)
        self._sse.event_received.connect(self._on_hub_event)
        self._sse.connection_changed.connect(self._on_conn_changed)
        self._sse.start()

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(30_000)
        self._poll_timer.timeout.connect(self.refresh_state)
        self._poll_timer.start()

        QTimer.singleShot(100, self.refresh_state)

    def shutdown(self) -> None:
        self._state_debounce.stop()
        self._msg_debounce.stop()
        self._poll_timer.stop()
        self._sse.stop()
        self._sse.wait(1200)

    def apply_theme(self, theme_mode: str) -> None:
        self.theme_mode = "dark" if theme_mode == "dark" else "neutral"
        p = palette(self.theme_mode)
        self.setStyleSheet(chat_qss(self.theme_mode))
        self.msg_container.setStyleSheet(f"QWidget#MsgContainer {{ background: {p['sidebar_bg']}; }}")
        self.picker_container.setStyleSheet(f"QWidget#PickerContainer {{ background: {p['sidebar_bg']}; }}")
        self.contacts_container.setStyleSheet(f"QWidget#ContactsContainer {{ background: {p['sidebar_bg']}; }}")
        self.ann_banner.setStyleSheet(
            f"background: {p['ann_bg']}; color: {p['ann_fg']}; border-bottom: 1px solid {p['ann_border']}; "
            "padding: 6px 12px; font-size: 11.5px;"
        )
        self.gemini_status_banner.setStyleSheet(
            f"background: {p['gem_btn_bg']}; color: {p['gem_btn_fg']}; "
            f"border-bottom: 1px solid {p['gem_btn_border']}; padding: 5px 12px; font-size: 11.5px; font-weight: 600;"
        )
        self.view_pill_btn.setIcon(make_icon("eye", p["icon_color"], 13))
        self.msg_search_toggle_btn.setIcon(make_icon("search", p["icon_color"], 13))
        self.close_btn.setIcon(make_icon("close", p["icon_color"], 13))
        self.back_dm_btn.setIcon(make_icon("back", p["icon_color"], 14))
        self.picker_back_btn.setIcon(make_icon("back", p["icon_color"], 14))
        self.contacts_sub_lbl.setStyleSheet(
            f"font-size: 11px; font-weight: 600; color: {p['text_muted']}; background: transparent;"
        )
        self.active_chat_lbl.setStyleSheet(
            f"font-size: 12.5px; font-weight: 700; color: {p['text_strong']}; background: transparent;"
        )
        self._last_groups_sig = None
        self._last_picker_sig = None
        self._last_contacts_sig = None
        self._last_msgs_sig = None
        if self.members:
            self._render_group_pills()
            self._update_recipient_trigger_label()
            if self.stack.currentIndex() == 1:
                self._render_picker_list()
            elif self.stack.currentIndex() == 2:
                self._render_contacts_page()
            self.refresh_messages()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Top Navigation Bar ([群聊] | [联系人] + 新建群) ──────────────────
        top = QFrame()
        top.setObjectName("QQTopBar")
        top.setFixedHeight(44)
        th = QHBoxLayout(top)
        th.setContentsMargins(10, 0, 8, 0)
        th.setSpacing(5)

        self.hub_dot = QLabel("●")
        self.hub_dot.setStyleSheet("color: #2563EB; font-size: 9px; background: transparent;")
        self.hub_dot.setToolTip("NexusDesk Hub 连接状态")
        th.addWidget(self.hub_dot)

        self.tab_chat_btn = QPushButton("群聊")
        self.tab_chat_btn.setObjectName("SegTabBtn")
        self.tab_chat_btn.setCheckable(True)
        self.tab_chat_btn.setChecked(True)
        self.tab_chat_btn.clicked.connect(lambda: self._switch_main_page(0))
        th.addWidget(self.tab_chat_btn)

        self.tab_contacts_btn = QPushButton("联系人")
        self.tab_contacts_btn.setObjectName("SegTabBtn")
        self.tab_contacts_btn.setCheckable(True)
        self.tab_contacts_btn.clicked.connect(lambda: self._switch_main_page(2))
        th.addWidget(self.tab_contacts_btn)

        th.addStretch(1)

        self.new_grp_btn = QPushButton(" 新建群")
        self.new_grp_btn.setObjectName("NewGroupPrimaryBtn")
        self.new_grp_btn.setIcon(make_icon("plus", "#FFFFFF", 12))
        self.new_grp_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.new_grp_btn.setToolTip("新建持久化跨端群聊（会话也可调用 nexus_group_create 自建）")
        self.new_grp_btn.clicked.connect(self._on_create_group)
        th.addWidget(self.new_grp_btn)

        self.close_btn = QPushButton()
        self.close_btn.setObjectName("IconGhostBtn")
        self.close_btn.setFixedSize(26, 26)
        self.close_btn.setToolTip("收起左侧群聊中心 (Ctrl+B)")
        self.close_btn.clicked.connect(self.close_requested.emit)
        th.addWidget(self.close_btn)
        root.addWidget(top)

        # ── 3-Page Stack: 0 = Group Chat, 1 = Recipient Picker, 2 = Contacts ─
        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)

        self._build_chat_page()
        self._build_recipient_picker_page()
        self._build_contacts_page()

    # ── Page 0: Group Chat Timeline + Compact Trigger Composer ───────────────

    def _build_chat_page(self) -> None:
        page = QWidget()
        pv = QVBoxLayout(page)
        pv.setContentsMargins(0, 0, 0, 0)
        pv.setSpacing(0)

        grp_strip = QFrame()
        grp_strip.setObjectName("GroupStripFrame")
        gv = QVBoxLayout(grp_strip)
        gv.setContentsMargins(10, 7, 10, 7)
        gv.setSpacing(6)

        g_row = QHBoxLayout()
        g_row.setSpacing(5)
        self.back_dm_btn = QPushButton()
        self.back_dm_btn.setObjectName("IconGhostBtn")
        self.back_dm_btn.setFixedSize(24, 24)
        self.back_dm_btn.setToolTip("返回群聊")
        self.back_dm_btn.clicked.connect(self._exit_dm_to_group)
        self.back_dm_btn.hide()
        g_row.addWidget(self.back_dm_btn)

        self.active_chat_lbl = QLabel("全体")
        self.active_chat_lbl.setStyleSheet("font-size: 12.5px; font-weight: 700; background: transparent;")
        g_row.addWidget(self.active_chat_lbl)
        g_row.addStretch(1)

        self.msg_search_toggle_btn = QPushButton()
        self.msg_search_toggle_btn.setObjectName("IconGhostBtn")
        self.msg_search_toggle_btn.setCheckable(True)
        self.msg_search_toggle_btn.setFixedSize(24, 24)
        self.msg_search_toggle_btn.setToolTip("搜索当前聊天记录")
        self.msg_search_toggle_btn.toggled.connect(self._toggle_msg_search_bar)
        g_row.addWidget(self.msg_search_toggle_btn)

        self.manage_grp_btn = QPushButton("管理群")
        self.manage_grp_btn.setObjectName("MicroLinkBtn")
        self.manage_grp_btn.clicked.connect(self._open_current_group_actions)
        g_row.addWidget(self.manage_grp_btn)

        self.view_pill_btn = QPushButton(" 上帝视角")
        self.view_pill_btn.setObjectName("ViewPillBtn")
        self.view_pill_btn.setToolTip("切换成员视角验证隔离效果")
        self.view_pill_btn.clicked.connect(self._open_viewer_menu)
        g_row.addWidget(self.view_pill_btn)
        gv.addLayout(g_row)

        self.group_pills_host = QWidget()
        self.group_pills_host.setObjectName("GroupPillsHost")
        self.group_pills_host.setStyleSheet("QWidget#GroupPillsHost { background: transparent; }")
        self.group_pills_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.group_pills_flow = FlowLayout(self.group_pills_host, margin=0, h_spacing=5, v_spacing=5)
        gv.addWidget(self.group_pills_host)
        pv.addWidget(grp_strip)

        # Collapsible in-chat search strip
        self.msg_search_bar = QFrame()
        self.msg_search_bar.setObjectName("SearchStrip")
        ms_lay = QHBoxLayout(self.msg_search_bar)
        ms_lay.setContentsMargins(10, 5, 10, 5)
        ms_lay.setSpacing(6)
        self.msg_search_input = QLineEdit()
        self.msg_search_input.setObjectName("SearchInput")
        self.msg_search_input.setPlaceholderText("筛选当前对话消息关键词或 #编号…")
        self.msg_search_input.setClearButtonEnabled(True)
        self.msg_search_input.textChanged.connect(lambda _: self.refresh_messages())
        ms_lay.addWidget(self.msg_search_input, 1)
        self.msg_search_bar.hide()
        pv.addWidget(self.msg_search_bar)

        self.ann_banner = QLabel("")
        self.ann_banner.setWordWrap(True)
        self.ann_banner.hide()
        pv.addWidget(self.ann_banner)

        self.gemini_status_banner = QLabel("")
        self.gemini_status_banner.setWordWrap(True)
        self.gemini_status_banner.hide()
        pv.addWidget(self.gemini_status_banner)

        # Scrollable Message Timeline
        self.msg_scroll = QScrollArea()
        self.msg_scroll.setWidgetResizable(True)
        self.msg_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.msg_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.msg_container = QWidget()
        self.msg_container.setObjectName("MsgContainer")
        self.msg_container.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.msg_layout = QVBoxLayout(self.msg_container)
        self.msg_layout.setContentsMargins(10, 10, 10, 10)
        self.msg_layout.setSpacing(9)
        self.msg_layout.addStretch(1)
        self.msg_scroll.setWidget(self.msg_container)
        pv.addWidget(self.msg_scroll, 1)

        # Compact Composer + Removable Selected Chips
        comp = QFrame()
        comp.setObjectName("ComposerShell")
        cv = QVBoxLayout(comp)
        cv.setContentsMargins(10, 8, 10, 10)
        cv.setSpacing(6)

        trigger_row = QHBoxLayout()
        trigger_row.setSpacing(6)
        self.recip_trigger_btn = QPushButton("选择接收人（默认全不接收 · 点此勾选） ▸")
        self.recip_trigger_btn.setObjectName("RecipTriggerBtn")
        self.recip_trigger_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.recip_trigger_btn.setProperty("hasSelection", False)
        self.recip_trigger_btn.clicked.connect(self._open_recipient_picker)
        trigger_row.addWidget(self.recip_trigger_btn, 1)
        cv.addLayout(trigger_row)

        self.recip_chips_host = QWidget()
        self.recip_chips_host.setStyleSheet("background: transparent;")
        self.recip_chips_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.recip_chips_flow = FlowLayout(self.recip_chips_host, margin=0, h_spacing=4, v_spacing=4)
        self.recip_chips_host.hide()
        cv.addWidget(self.recip_chips_host)

        input_card = QFrame()
        input_card.setObjectName("InputCard")
        ih = QHBoxLayout(input_card)
        ih.setContentsMargins(10, 6, 8, 6)
        ih.setSpacing(8)

        self.input_edit = _EnterSendEdit()
        self.input_edit.setObjectName("StudioInput")
        self.input_edit.setPlaceholderText("输入消息…  先点上方选接收人，Enter 发送 / Shift+Enter 换行")
        self.input_edit.setFixedHeight(54)
        self.input_edit.send_requested.connect(self._on_send)
        ih.addWidget(self.input_edit, 1)

        self.send_btn = QPushButton()
        self.send_btn.setObjectName("SendCircleBtn")
        self.send_btn.setFixedSize(32, 32)
        self.send_btn.setIcon(make_icon("send", "#FFFFFF", 16))
        self.send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send_btn.setToolTip("发送消息 (Enter)")
        self.send_btn.clicked.connect(self._on_send)
        ih.addWidget(self.send_btn, alignment=Qt.AlignmentFlag.AlignBottom)

        cv.addWidget(input_card)
        pv.addWidget(comp)

        self.stack.addWidget(page)

    # ── Page 1: Searchable On-Demand Software-Grouped Recipient Picker ───────

    def _build_recipient_picker_page(self) -> None:
        page = QWidget()
        pv = QVBoxLayout(page)
        pv.setContentsMargins(0, 0, 0, 0)
        pv.setSpacing(0)

        hdr = QFrame()
        hdr.setObjectName("PickerHeader")
        hdr.setFixedHeight(44)
        hh = QHBoxLayout(hdr)
        hh.setContentsMargins(8, 0, 10, 0)
        hh.setSpacing(6)

        self.picker_back_btn = QPushButton(" 返回")
        self.picker_back_btn.setObjectName("IconGhostBtn")
        self.picker_back_btn.clicked.connect(lambda: self._switch_main_page(0))
        hh.addWidget(self.picker_back_btn)

        title = QLabel("选择发给谁看（默认全不接收）")
        title.setStyleSheet("font-size: 12.5px; font-weight: 700; background: transparent;")
        hh.addWidget(title)
        hh.addStretch(1)

        clear_btn = QPushButton("全不选")
        clear_btn.setObjectName("MicroLinkBtn")
        clear_btn.clicked.connect(self._clear_selected_recipients)
        hh.addWidget(clear_btn)
        pv.addWidget(hdr)

        # Live search + Lit-only filter bar
        sbar = QFrame()
        sbar.setObjectName("SearchStrip")
        sh = QHBoxLayout(sbar)
        sh.setContentsMargins(10, 6, 10, 6)
        sh.setSpacing(6)
        self.picker_search_input = QLineEdit()
        self.picker_search_input.setObjectName("SearchInput")
        self.picker_search_input.setPlaceholderText("搜索 #编号 / 对话标题 / 备注…")
        self.picker_search_input.setClearButtonEnabled(True)
        self.picker_search_input.textChanged.connect(lambda _: self._render_picker_list())
        sh.addWidget(self.picker_search_input, 1)

        self.picker_lit_btn = QPushButton("仅亮灯")
        self.picker_lit_btn.setObjectName("FilterChipBtn")
        self.picker_lit_btn.setCheckable(True)
        self.picker_lit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.picker_lit_btn.toggled.connect(lambda _: self._render_picker_list())
        sh.addWidget(self.picker_lit_btn)
        pv.addWidget(sbar)

        self.picker_scroll = QScrollArea()
        self.picker_scroll.setWidgetResizable(True)
        self.picker_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.picker_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.picker_container = QWidget()
        self.picker_container.setObjectName("PickerContainer")
        self.picker_layout = QVBoxLayout(self.picker_container)
        self.picker_layout.setContentsMargins(10, 10, 10, 10)
        self.picker_layout.setSpacing(8)
        self.picker_layout.addStretch(1)
        self.picker_scroll.setWidget(self.picker_container)
        pv.addWidget(self.picker_scroll, 1)

        foot = QFrame()
        foot.setObjectName("PickerFooter")
        fv = QVBoxLayout(foot)
        fv.setContentsMargins(12, 8, 12, 10)
        fv.setSpacing(7)

        opt_row = QHBoxLayout()
        opt_row.setSpacing(6)
        self.wake_btn = QPushButton("唤醒所选对话")
        self.wake_btn.setObjectName("WakePillBtn")
        self.wake_btn.setCheckable(True)
        self.wake_btn.setChecked(True)
        self.wake_btn.toggled.connect(lambda c: setattr(self, "wake_selected", bool(c)))
        opt_row.addWidget(self.wake_btn)

        self.gemini_auto_btn = QPushButton("Gemini 自动回传")
        self.gemini_auto_btn.setObjectName("WakePillBtn")
        self.gemini_auto_btn.setCheckable(True)
        self.gemini_auto_btn.setChecked(True)
        self.gemini_auto_btn.setToolTip(
            "默认开启：发给 #G1 时自动送入 Gemini 窗口，思考完成后自动回传给原发出者"
        )
        self.gemini_auto_btn.toggled.connect(lambda c: setattr(self, "auto_send_gemini", bool(c)))
        opt_row.addWidget(self.gemini_auto_btn)

        self.gemini_newchat_btn = QPushButton("Gemini 新对话")
        self.gemini_newchat_btn.setObjectName("WakePillBtn")
        self.gemini_newchat_btn.setCheckable(True)
        self.gemini_newchat_btn.setChecked(False)
        self.gemini_newchat_btn.setToolTip("关闭=沿用当前对话；开启=先在 Gemini 中新开对话再发")
        self.gemini_newchat_btn.toggled.connect(lambda c: setattr(self, "gemini_new_chat", bool(c)))
        opt_row.addWidget(self.gemini_newchat_btn)
        opt_row.addStretch(1)
        fv.addLayout(opt_row)

        self.picker_confirm_btn = QPushButton("确认接收名单 (已选 0 个对话)")
        self.picker_confirm_btn.setObjectName("NewGroupPrimaryBtn")
        self.picker_confirm_btn.setFixedHeight(34)
        self.picker_confirm_btn.clicked.connect(lambda: self._switch_main_page(0))
        fv.addWidget(self.picker_confirm_btn)
        pv.addWidget(foot)

        self.stack.addWidget(page)

    # ── Page 2: Searchable QQ-Style Contacts & Nicknames ─────────────────────

    def _build_contacts_page(self) -> None:
        page = QWidget()
        pv = QVBoxLayout(page)
        pv.setContentsMargins(0, 0, 0, 0)
        pv.setSpacing(0)

        hdr = QFrame()
        hdr.setObjectName("GroupStripFrame")
        hdr.setFixedHeight(40)
        hh = QHBoxLayout(hdr)
        hh.setContentsMargins(12, 0, 10, 0)
        hh.setSpacing(6)
        self.contacts_sub_lbl = QLabel("按软件分组 · 点「昵称」改备注")
        self.contacts_sub_lbl.setStyleSheet("font-size: 11px; font-weight: 600; background: transparent;")
        hh.addWidget(self.contacts_sub_lbl)
        hh.addStretch(1)
        reg_btn = QPushButton(" 登记对话")
        reg_btn.setObjectName("ViewPillBtn")
        reg_btn.clicked.connect(self._on_quick_register_member)
        hh.addWidget(reg_btn)
        pv.addWidget(hdr)

        # Live search + Lit-only filter bar
        cbar = QFrame()
        cbar.setObjectName("SearchStrip")
        ch = QHBoxLayout(cbar)
        ch.setContentsMargins(10, 6, 10, 6)
        ch.setSpacing(6)
        self.contacts_search_input = QLineEdit()
        self.contacts_search_input.setObjectName("SearchInput")
        self.contacts_search_input.setPlaceholderText("搜索全部对话（#编号 / 标题 / 备注）…")
        self.contacts_search_input.setClearButtonEnabled(True)
        self.contacts_search_input.textChanged.connect(lambda _: self._render_contacts_page())
        ch.addWidget(self.contacts_search_input, 1)

        self.contacts_lit_btn = QPushButton("仅亮灯")
        self.contacts_lit_btn.setObjectName("FilterChipBtn")
        self.contacts_lit_btn.setCheckable(True)
        self.contacts_lit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.contacts_lit_btn.toggled.connect(lambda _: self._render_contacts_page())
        ch.addWidget(self.contacts_lit_btn)
        pv.addWidget(cbar)

        self.contacts_scroll = QScrollArea()
        self.contacts_scroll.setWidgetResizable(True)
        self.contacts_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.contacts_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.contacts_container = QWidget()
        self.contacts_container.setObjectName("ContactsContainer")
        self.contacts_layout = QVBoxLayout(self.contacts_container)
        self.contacts_layout.setContentsMargins(10, 10, 10, 10)
        self.contacts_layout.setSpacing(8)
        self.contacts_layout.addStretch(1)
        self.contacts_scroll.setWidget(self.contacts_container)
        pv.addWidget(self.contacts_scroll, 1)

        self.stack.addWidget(page)

    # ── Navigation ───────────────────────────────────────────────────────────

    def _switch_main_page(self, idx: int) -> None:
        self.stack.setCurrentIndex(idx)
        self.tab_chat_btn.setChecked(idx in (0, 1))
        self.tab_contacts_btn.setChecked(idx == 2)
        if idx == 0:
            self._update_recipient_trigger_label()
        elif idx == 1:
            self._render_picker_list()
        elif idx == 2:
            self._render_contacts_page()

    def _open_recipient_picker(self) -> None:
        self._switch_main_page(1)

    def _toggle_msg_search_bar(self, checked: bool) -> None:
        self.msg_search_bar.setVisible(checked)
        if checked:
            self.msg_search_input.setFocus()
        else:
            self.msg_search_input.clear()

    # ── Hub Sync & Diff Rendering ────────────────────────────────────────────

    def set_gemini_helper_status(self, text: str) -> None:
        clean = (text or "").strip()
        if clean:
            self.gemini_status_banner.setText(clean)
            self.gemini_status_banner.show()
        else:
            self.gemini_status_banner.hide()

    def _on_conn_changed(self, connected: bool) -> None:
        self._hub_online = connected
        if connected:
            self._state_debounce.start()
        else:
            self.hub_dot.setStyleSheet("color: #D97706; font-size: 9px; background: transparent;")
            self._emit_telemetry()

    def _on_hub_event(self, ev_type: str, data: dict[str, Any]) -> None:
        if ev_type in ("connected", "member_updated", "group_updated"):
            self._state_debounce.start()
        elif ev_type in ("message_created", "delivery_updated"):
            self._msg_debounce.start()
            if ev_type == "message_created":
                self._state_debounce.start()
        elif ev_type == "gemini_dispatch" and self.auto_send_gemini:
            self.gemini_dispatch_requested.emit(dict(data))
        elif ev_type == "antigravity_dispatch" and self.auto_send_antigravity:
            self.antigravity_dispatch_requested.emit(dict(data))

    def _emit_telemetry(self) -> None:
        self.state_synced.emit(
            {
                "hub_online": self._hub_online,
                "dsh_connected": self._dsh_connected,
                "members": self.members,
                "groups": self.groups,
            }
        )

    def refresh_state(self) -> None:
        try:
            state = self.client.get_state()
        except Exception:
            self._hub_online = False
            self.hub_dot.setStyleSheet("color: #DC2626; font-size: 9px; background: transparent;")
            self._emit_telemetry()
            return

        self._hub_online = True
        self.members = state.get("members", [])
        self.member_map = {m["id"]: m for m in self.members}
        self.groups = state.get("groups", [])
        self._dsh_connected = bool(state.get("dsh_connected", False))
        self.hub_dot.setStyleSheet(
            f"color: {'#16A34A' if self._dsh_connected else '#2563EB'}; font-size: 9px; background: transparent;"
        )

        # Initialize seen timestamps on first load so historical messages don't show fake unreads
        for g in self.groups:
            gid = g["id"]
            last_ms = int(g.get("last_message_at_ms") or 0)
            if gid not in self._seen_group_ts:
                self._seen_group_ts[gid] = last_ms
            elif self.active_kind == "group" and self.active_id == gid:
                self._seen_group_ts[gid] = max(self._seen_group_ts[gid], last_ms)

        self._render_group_pills()
        self._render_active_header()
        self._update_recipient_trigger_label()
        if self.stack.currentIndex() == 1:
            self._render_picker_list()
        elif self.stack.currentIndex() == 2:
            self._render_contacts_page()
        self.refresh_messages()
        self._emit_telemetry()

    def _clear_layout_widgets(self, layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget() if item else None
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _current_group(self) -> dict[str, Any] | None:
        if self.active_kind != "group":
            return None
        for g in self.groups:
            if g["id"] == self.active_id:
                return g
        return self.groups[0] if self.groups else None

    def _current_selected_set(self) -> set[str]:
        grp = self._current_group()
        if grp is None:
            return set()
        pool = set(grp.get("member_ids", []))
        sel = self._selected_by_group.setdefault(grp["id"], set())
        sel &= pool
        return sel

    def _group_has_unread(self, g: dict[str, Any]) -> bool:
        gid = g["id"]
        if self.active_kind == "group" and self.active_id == gid:
            return False
        last_ms = int(g.get("last_message_at_ms") or 0)
        return last_ms > self._seen_group_ts.get(gid, last_ms)

    def _render_group_pills(self) -> None:
        sig = (
            self.active_kind,
            self.active_id,
            self.theme_mode,
            tuple(
                (
                    g["id"],
                    g["name"],
                    len(g.get("member_ids", [])),
                    g.get("created_by", "#0"),
                    bool(g.get("is_default")),
                    self._group_has_unread(g),
                )
                for g in self.groups
            ),
        )
        if sig == self._last_groups_sig:
            return
        self._last_groups_sig = sig
        self.group_pills_host.setUpdatesEnabled(False)
        try:
            self._clear_layout_widgets(self.group_pills_flow)
            for g in self.groups:
                cnt = len(g.get("member_ids", []))
                creator = g.get("created_by", "#0")
                ai_tag = f" · {creator}自建" if (not g.get("is_default") and creator and creator != "#0") else ""
                unread_dot = "● " if self._group_has_unread(g) else ""
                btn = QPushButton(f"{unread_dot}{g['name']} ({cnt}){ai_tag}")
                btn.setObjectName("GroupCardPill")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setProperty("active", self.active_kind == "group" and self.active_id == g["id"])
                btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                btn.customContextMenuRequested.connect(
                    lambda pos, grp=g, b=btn: self._show_group_context_menu(grp, b.mapToGlobal(pos))
                )
                btn.clicked.connect(lambda _c=False, gid=g["id"]: self._select_group(gid))
                self.group_pills_flow.addWidget(btn)
            self.group_pills_host.updateGeometry()
        finally:
            self.group_pills_host.setUpdatesEnabled(True)

    def _render_active_header(self) -> None:
        if self.viewer_id == "#0" or self.viewer_id not in self.member_map:
            self.viewer_id = "#0"
            self.view_pill_btn.setText(" 上帝视角")
        else:
            self.view_pill_btn.setText(f" {self.viewer_id} 视角")

        if self.active_kind == "direct":
            target = self.member_map.get(self.active_id)
            if target is None:
                self.active_kind = "group"
                self.active_id = "all"
            else:
                self.back_dm_btn.show()
                self.active_chat_lbl.setText(f"私聊 · {member_display_name(target)} ({target['id']})")
                self.manage_grp_btn.hide()
                self.ann_banner.hide()
                self.recip_trigger_btn.hide()
                self.recip_chips_host.hide()
                return

        self.back_dm_btn.hide()
        self.manage_grp_btn.show()
        self.recip_trigger_btn.show()
        grp = self._current_group()
        if grp is None:
            return
        self.active_id = grp["id"]
        gname = str(grp["name"])
        short_g = gname if len(gname) <= 10 else f"{gname[:9]}…"
        cnt = len(grp.get("member_ids", []))
        self.active_chat_lbl.setText(f"{short_g} ({cnt})")
        self.active_chat_lbl.setToolTip(f"{gname}（共 {cnt} 个对话）")
        ann = (grp.get("announcement") or "").strip()
        if ann:
            self.ann_banner.setText(f"群公告：{ann}")
            self.ann_banner.show()
        else:
            self.ann_banner.hide()

    def _update_recipient_trigger_label(self) -> None:
        sel = sorted(self._current_selected_set())
        if not sel:
            self.recip_trigger_btn.setText("选择接收人（默认全不接收 · 点此勾选） ▸")
            self.recip_trigger_btn.setProperty("hasSelection", False)
            self.picker_confirm_btn.setText("确认接收名单 (已选 0 个对话)")
            self.recip_chips_host.hide()
        else:
            names = [
                member_display_name(self.member_map[m])[:7] if m in self.member_map else m
                for m in sel[:3]
            ]
            more = f" 等{len(sel)}人" if len(sel) > 3 else f" ({len(sel)}人)"
            self.recip_trigger_btn.setText(f"发给: {', '.join(names)}{more} · 点击修改 ▸")
            self.recip_trigger_btn.setProperty("hasSelection", True)
            self.picker_confirm_btn.setText(f"确认发送给这 {len(sel)} 个对话")
            self._render_selected_chips(sel)
            if self.active_kind == "group":
                self.recip_chips_host.show()
        self.recip_trigger_btn.style().unpolish(self.recip_trigger_btn)
        self.recip_trigger_btn.style().polish(self.recip_trigger_btn)

    def _render_selected_chips(self, selected_ids: list[str]) -> None:
        self._clear_layout_widgets(self.recip_chips_flow)
        for mid in selected_ids[:6]:
            disp = member_display_name(self.member_map[mid])[:8] if mid in self.member_map else mid
            chip = QPushButton(f"{mid} {disp}  ×")
            chip.setObjectName("RecipChip")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setToolTip(f"点击移出接收人：{mid}")
            chip.clicked.connect(lambda _c=False, m=mid: self._remove_selected_recipient(m))
            self.recip_chips_flow.addWidget(chip)
        if len(selected_ids) > 6:
            more = QPushButton(f"+{len(selected_ids) - 6} 清空")
            more.setObjectName("RecipChip")
            more.setCursor(Qt.CursorShape.PointingHandCursor)
            more.clicked.connect(self._clear_selected_recipients)
            self.recip_chips_flow.addWidget(more)
        self.recip_chips_host.updateGeometry()

    def _remove_selected_recipient(self, mid: str) -> None:
        grp = self._current_group()
        if grp is not None:
            self._selected_by_group.setdefault(grp["id"], set()).discard(mid)
        if mid in self._picker_checkboxes:
            self._picker_checkboxes[mid].setChecked(False)
        self._update_recipient_trigger_label()

    # ── QQ-Style Software-Grouped Row Builders (ONE conversation per row!) ───

    def _build_folder_header(
        self, kind: str, title: str, members_in_kind: list[dict[str, Any]], *, force_expanded: bool = False
    ) -> QPushButton:
        lit_cnt = sum(1 for m in members_in_kind if _member_is_lit(m))
        expanded = True if force_expanded else self._folder_expanded.get(kind, True)
        arrow = "▾" if expanded else "▸"
        btn = QPushButton(f"  {arrow}  {title}    {lit_cnt}/{len(members_in_kind)} 亮灯")
        btn.setObjectName("FolderHeaderBtn")
        btn.setIcon(make_brand_pixmap(kind, 15))
        btn.setCursor(Qt.CursorShape.PointingHandCursor)

        def _toggle() -> None:
            self._folder_expanded[kind] = not self._folder_expanded.get(kind, True)
            self._last_picker_sig = None
            self._last_contacts_sig = None
            if self.stack.currentIndex() == 1:
                self._render_picker_list()
            elif self.stack.currentIndex() == 2:
                self._render_contacts_page()

        btn.clicked.connect(_toggle)
        return btn

    def _build_qq_member_row(
        self,
        m: dict[str, Any],
        *,
        selectable: bool = False,
        checked: bool = False,
    ) -> QFrame:
        p = palette(self.theme_mode)
        row = QFrame()
        row.setObjectName("QQContactRow")
        row.setMinimumHeight(52)
        hl = QHBoxLayout(row)
        hl.setContentsMargins(10, 6, 10, 6)
        hl.setSpacing(9)

        cb: QCheckBox | None = None
        if selectable:
            cb = QCheckBox()
            cb.setChecked(checked)
            cb.setCursor(Qt.CursorShape.PointingHandCursor)
            cb.toggled.connect(lambda state, mid=m["id"]: self._on_picker_checkbox_toggled(mid, state))
            hl.addWidget(cb)
            self._picker_checkboxes[m["id"]] = cb

        lit = _member_is_lit(m)
        lamp = QLabel("●")
        lamp.setFixedWidth(12)
        lamp.setStyleSheet(
            f"font-size: 11px; color: {'#22C55E' if lit else '#94A3B8'}; background: transparent;"
        )
        lamp.setToolTip("亮灯：运行中 / 在线可唤醒" if lit else "灭灯：当前空闲或离线")
        hl.addWidget(lamp)

        disp = member_display_name(m)
        ava = QLabel((disp or m["id"])[:1].upper())
        ava.setFixedSize(32, 32)
        ava.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ava.setStyleSheet(
            f"background: {hsl_to_hex(m.get('color', '#2563EB'))}; color: #FFFFFF; "
            "font-weight: 700; font-size: 13px; border-radius: 16px;"
        )
        hl.addWidget(ava)

        info = QVBoxLayout()
        info.setContentsMargins(0, 0, 0, 0)
        info.setSpacing(1)
        short_disp = disp if len(disp) <= 14 else f"{disp[:13]}…"
        top_line = QLabel(
            f"<b>{short_disp}</b>  <span style='font-family:{FONT_MONO};color:{p['accent']};font-size:11px;'>{m['id']}</span>"
        )
        top_line.setStyleSheet(f"font-size: 12.5px; color: {p['text_strong']}; background: transparent;")
        row.setToolTip(f"{disp} ({m['id']})\n原软件对话名：{m.get('title', '')}")
        info.addWidget(top_line)

        orig = str(m.get("title") or "")
        short_orig = orig if len(orig) <= 10 else f"{orig[:9]}…"
        status_txt = "运行中" if m.get("running") else ("可唤醒" if lit else "离线")
        sub_txt = f"原: {short_orig} · {status_txt}" if (m.get("nickname") and orig and orig != disp) else status_txt
        sub_line = QLabel(sub_txt)
        sub_line.setStyleSheet(f"font-size: 10.5px; color: {p['text_muted']}; background: transparent;")
        info.addWidget(sub_line)
        hl.addLayout(info, 1)

        if not selectable:
            nick_btn = QPushButton("昵称")
            nick_btn.setObjectName("ViewPillBtn")
            nick_btn.setFixedWidth(44)
            nick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            nick_btn.setToolTip("给这个对话设置 QQ 风格的自定义备注昵称")
            nick_btn.clicked.connect(lambda _c=False, mem=m: self._on_edit_nickname(mem))
            hl.addWidget(nick_btn)

            dm_btn = QPushButton("私聊")
            dm_btn.setObjectName("ViewPillBtn")
            dm_btn.setFixedWidth(44)
            dm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            dm_btn.clicked.connect(lambda _c=False, mid=m["id"]: self._open_dm(mid))
            hl.addWidget(dm_btn)
        else:
            def _row_click(event, checkbox=cb):
                if checkbox is not None:
                    checkbox.setChecked(not checkbox.isChecked())
                QFrame.mousePressEvent(row, event)

            row.mousePressEvent = _row_click  # type: ignore[method-assign]
            row.setCursor(Qt.CursorShape.PointingHandCursor)

        return row

    @staticmethod
    def _filter_members(members: list[dict[str, Any]], query: str, lit_only: bool) -> list[dict[str, Any]]:
        q = query.strip().lower()
        out = []
        for m in members:
            if lit_only and not _member_is_lit(m):
                continue
            if q:
                hay = f"{m.get('id', '')} {m.get('title', '')} {m.get('nickname', '')} {m.get('kind', '')}".lower()
                if q not in hay:
                    continue
            out.append(m)
        return out

    def _render_picker_list(self) -> None:
        grp = self._current_group()
        pool = list(grp.get("member_ids", [])) if grp else []
        pool_members = [self.member_map[mid] for mid in pool if mid in self.member_map]
        selected = self._current_selected_set()
        q = self.picker_search_input.text().strip()
        lit_only = self.picker_lit_btn.isChecked()
        filtered = self._filter_members(pool_members, q, lit_only)
        force_expand = bool(q or lit_only)

        sig = (
            grp["id"] if grp else "",
            self.theme_mode,
            q,
            lit_only,
            tuple(sorted(self._folder_expanded.items())),
            tuple(sorted(selected)),
            tuple(
                (m["id"], m["kind"], m.get("title", ""), m.get("nickname", ""), _member_is_lit(m), bool(m.get("running")))
                for m in filtered
            ),
        )
        if sig == self._last_picker_sig:
            return
        self._last_picker_sig = sig

        sb = self.picker_scroll.verticalScrollBar()
        prev_scroll = sb.value()
        self.picker_container.setUpdatesEnabled(False)
        try:
            self._clear_layout_widgets(self.picker_layout)
            self._picker_checkboxes.clear()

            if not filtered:
                msg = (
                    "没有匹配的对话，可清空搜索词或取消「仅亮灯」。"
                    if pool_members
                    else "当前群内暂无成员。\n请等待 DSH / Antigravity 自动同步，或在「联系人」中登记对话。"
                )
                lbl = QLabel(msg)
                lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                lbl.setWordWrap(True)
                lbl.setStyleSheet("color: #64748B; font-size: 12px; padding: 36px 14px; background: transparent;")
                self.picker_layout.addWidget(lbl)
            else:
                for kind, sec_title, _ in PLATFORM_SECTIONS:
                    subset = [m for m in filtered if m["kind"] == kind]
                    if not subset:
                        continue
                    self.picker_layout.addWidget(
                        self._build_folder_header(kind, sec_title, subset, force_expanded=force_expand)
                    )
                    if force_expand or self._folder_expanded.get(kind, True):
                        for m in subset:
                            self.picker_layout.addWidget(
                                self._build_qq_member_row(m, selectable=True, checked=(m["id"] in selected))
                            )
            self.picker_layout.addStretch(1)
        finally:
            self.picker_container.setUpdatesEnabled(True)
        QTimer.singleShot(0, lambda v=prev_scroll: sb.setValue(min(v, sb.maximum())))

    def _render_contacts_page(self) -> None:
        agents = [m for m in self.members if m["id"] != "#0"]
        q = self.contacts_search_input.text().strip()
        lit_only = self.contacts_lit_btn.isChecked()
        filtered = self._filter_members(agents, q, lit_only)
        force_expand = bool(q or lit_only)

        sig = (
            self.theme_mode,
            q,
            lit_only,
            tuple(sorted(self._folder_expanded.items())),
            tuple(
                (m["id"], m["kind"], m.get("title", ""), m.get("nickname", ""), _member_is_lit(m), bool(m.get("running")))
                for m in filtered
            ),
        )
        if sig == self._last_contacts_sig:
            return
        self._last_contacts_sig = sig

        sb = self.contacts_scroll.verticalScrollBar()
        prev_scroll = sb.value()
        self.contacts_container.setUpdatesEnabled(False)
        try:
            self._clear_layout_widgets(self.contacts_layout)
            if not filtered:
                msg = (
                    "没有匹配的对话，请尝试其他关键词。"
                    if agents
                    else "暂无已发现的对话。\n打开 DSH / Antigravity 后将自动同步其真实对话名，或点右上角「登记对话」。"
                )
                lbl = QLabel(msg)
                lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                lbl.setWordWrap(True)
                lbl.setStyleSheet("color: #64748B; font-size: 12px; padding: 40px 16px; background: transparent;")
                self.contacts_layout.addWidget(lbl)
            else:
                for kind, sec_title, _ in PLATFORM_SECTIONS:
                    subset = [m for m in filtered if m["kind"] == kind]
                    if q and not subset:
                        continue
                    self.contacts_layout.addWidget(
                        self._build_folder_header(kind, sec_title, subset, force_expanded=force_expand)
                    )
                    if force_expand or self._folder_expanded.get(kind, True):
                        if not subset:
                            empty = QLabel("   暂无已同步对话")
                            empty.setStyleSheet("font-size: 11px; color: #8895A7; padding: 4px 8px; background: transparent;")
                            self.contacts_layout.addWidget(empty)
                        else:
                            for m in subset:
                                self.contacts_layout.addWidget(self._build_qq_member_row(m, selectable=False))
            self.contacts_layout.addStretch(1)
        finally:
            self.contacts_container.setUpdatesEnabled(True)
        QTimer.singleShot(0, lambda v=prev_scroll: sb.setValue(min(v, sb.maximum())))

    def _on_picker_checkbox_toggled(self, mid: str, checked: bool) -> None:
        grp = self._current_group()
        if grp is None:
            return
        sel = self._selected_by_group.setdefault(grp["id"], set())
        if checked:
            sel.add(mid)
        else:
            sel.discard(mid)
        self._update_recipient_trigger_label()

    def _clear_selected_recipients(self) -> None:
        grp = self._current_group()
        if grp is not None:
            self._selected_by_group[grp["id"]] = set()
        for cb in self._picker_checkboxes.values():
            cb.setChecked(False)
        self._update_recipient_trigger_label()

    def _on_reply_only_sender(self, sender_id: str) -> None:
        """1-click isolated reply: select ONLY `sender_id` in the active group and focus composer."""
        if not sender_id or sender_id == "#0":
            return
        if self.active_kind == "group":
            grp = self._current_group()
            if grp is not None and sender_id in grp.get("member_ids", []):
                self._selected_by_group[grp["id"]] = {sender_id}
                self._update_recipient_trigger_label()
            else:
                self._open_dm(sender_id)
        self.input_edit.setFocus()

    # ── Messages Timeline ────────────────────────────────────────────────────

    def refresh_messages(self) -> None:
        try:
            if self.active_kind == "direct":
                msgs = self.client.get_direct_messages("#0", self.active_id, viewer_id=self.viewer_id)
            else:
                msgs = self.client.get_group_messages(self.active_id, viewer_id=self.viewer_id)
        except Exception:
            return

        filter_q = self.msg_search_input.text().strip().lower() if self.msg_search_bar.isVisible() else ""
        if filter_q:
            msgs = [
                m
                for m in msgs
                if filter_q in str(m.get("content", "")).lower()
                or filter_q in str(m.get("sender_id", "")).lower()
            ]

        scope = (self.active_kind, self.active_id, self.viewer_id, filter_q)
        tail_id = msgs[-1]["id"] if msgs else None
        sig = (
            scope,
            self.theme_mode,
            tuple(
                (
                    m["id"],
                    m.get("content", ""),
                    tuple(m.get("visible_to", [])),
                    tuple(m.get("excluded", [])),
                    tuple(sorted((m.get("delivery_status") or {}).items())),
                )
                for m in msgs
            ),
        )
        if sig == self._last_msgs_sig:
            return

        sb = self.msg_scroll.verticalScrollBar()
        was_at_bottom = sb.maximum() <= 0 or sb.value() >= sb.maximum() - 40
        scope_changed = scope != self._last_msg_scope
        has_new_tail = tail_id != self._last_msg_tail_id
        prev_scroll = sb.value()

        self._last_msgs_sig = sig
        self._last_msg_scope = scope
        self._last_msg_tail_id = tail_id

        self.msg_container.setUpdatesEnabled(False)
        try:
            self._clear_layout_widgets(self.msg_layout)

            if not msgs:
                if filter_q:
                    hint = f"未找到包含「{filter_q}」的消息"
                elif self.viewer_id != "#0":
                    hint = f"当前处于 {self.viewer_id} 视角：暂无对该成员可见的消息"
                else:
                    hint = "暂无消息\n点下方「选择接收人」勾选想发给哪些对话即可定向发送\n或按 Ctrl+K 快速切换群聊与对话"
                lbl = QLabel(hint)
                lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                lbl.setWordWrap(True)
                lbl.setStyleSheet("color: #64748B; font-size: 12px; padding: 44px 16px; background: transparent;")
                self.msg_layout.addWidget(lbl)
            else:
                for m in msgs:
                    card = MessageCardWidget(m, self.member_map, theme_mode=self.theme_mode)
                    card.reply_only_requested.connect(self._on_reply_only_sender)
                    card.gemini_auto_send_requested.connect(
                        lambda txt, msg=m: self.gemini_dispatch_requested.emit(
                            {
                                "content": txt,
                                "sender_id": msg.get("sender_id", "#0"),
                                "group_id": msg.get("group_id", self.active_id),
                                "mode": msg.get("mode", self.active_kind),
                                "target_member_id": "#G1",
                                "new_chat": self.gemini_new_chat,
                            }
                        )
                    )
                    self.msg_layout.addWidget(card)

            self.msg_layout.addStretch(1)
        finally:
            self.msg_container.setUpdatesEnabled(True)

        if scope_changed or (has_new_tail and was_at_bottom):
            QTimer.singleShot(25, lambda: sb.setValue(sb.maximum()))
        else:
            QTimer.singleShot(0, lambda v=prev_scroll: sb.setValue(min(v, sb.maximum())))

    # ── Actions ──────────────────────────────────────────────────────────────

    def _open_current_group_actions(self) -> None:
        cur = self._current_group()
        if cur is not None:
            self._show_group_context_menu(
                cur, self.manage_grp_btn.mapToGlobal(self.manage_grp_btn.rect().bottomLeft())
            )

    def _show_group_context_menu(self, grp: dict[str, Any], global_pos) -> None:
        menu = QMenu(self)
        act_edit = menu.addAction(f"编辑「{grp['name']}」成员 / 公告")
        act_edit.triggered.connect(lambda: self._open_edit_group(grp))
        if not grp.get("is_default"):
            act_del = menu.addAction(f"解散群聊「{grp['name']}」")
            act_del.triggered.connect(lambda: self._delete_group(grp))
        menu.exec(global_pos)

    def _open_viewer_menu(self) -> None:
        menu = QMenu(self)
        act_god = menu.addAction(("● " if self.viewer_id == "#0" else "   ") + "上帝视角（全部消息）")
        act_god.triggered.connect(lambda: self._set_viewer("#0"))
        menu.addSeparator()
        for m in self.members[:40]:
            if m["id"] == "#0":
                continue
            mark = "● " if self.viewer_id == m["id"] else "   "
            act = menu.addAction(f"{mark}以 {m['id']} {member_display_name(m)[:12]} 视角看")
            act.triggered.connect(lambda _c=False, mid=m["id"]: self._set_viewer(mid))
        menu.exec(self.view_pill_btn.mapToGlobal(self.view_pill_btn.rect().bottomLeft()))

    def _set_viewer(self, mid: str) -> None:
        self.viewer_id = mid
        self._render_active_header()
        self.refresh_messages()

    def _select_group(self, gid: str) -> None:
        self.active_kind = "group"
        self.active_id = gid
        for g in self.groups:
            if g["id"] == gid:
                self._seen_group_ts[gid] = max(
                    self._seen_group_ts.get(gid, 0), int(g.get("last_message_at_ms") or 0)
                )
        self._switch_main_page(0)
        self._render_group_pills()
        self._render_active_header()
        self._update_recipient_trigger_label()
        self.refresh_messages()

    def _open_dm(self, mid: str) -> None:
        self.active_kind = "direct"
        self.active_id = mid
        self._switch_main_page(0)
        self._render_group_pills()
        self._render_active_header()
        self.refresh_messages()

    def _exit_dm_to_group(self) -> None:
        self._select_group("all")

    def _on_edit_nickname(self, m: dict[str, Any]) -> None:
        current = str(m.get("nickname") or "")
        orig = str(m.get("title") or "")
        new_nick, ok = QInputDialog.getText(
            self,
            f"修改 {m['id']} 备注昵称",
            f"原软件对话名：{orig}\n\n请输入自定义昵称（留空恢复显示原名）：",
            text=current,
        )
        if not ok:
            return
        try:
            self.client.set_member_nickname(m["id"], new_nick.strip())
            self.refresh_state()
        except Exception as exc:
            QMessageBox.warning(self, "修改昵称失败", str(exc))

    def _on_send(self) -> None:
        text = self.input_edit.toPlainText().strip()
        if not text:
            return
        try:
            if self.active_kind == "direct":
                self.client.send_message(
                    sender_id="#0",
                    to=self.active_id,
                    content=text,
                    wake=True,
                    new_chat=self.gemini_new_chat,
                )
            else:
                chosen = sorted(self._current_selected_set())
                if not chosen:
                    self._open_recipient_picker()
                    return
                grp = self._current_group()
                pool = list(grp.get("member_ids", [])) if grp else []
                excluded = [mid for mid in pool if mid not in chosen]
                self.client.send_message(
                    sender_id="#0",
                    group_id=self.active_id,
                    content=text,
                    visible_to=chosen,
                    exclude=excluded,
                    wake=self.wake_selected,
                    new_chat=self.gemini_new_chat,
                )
            self.input_edit.clear()
            self.refresh_messages()
        except Exception as exc:
            QMessageBox.warning(self, "发送失败", str(exc))

    def _on_create_group(self) -> None:
        dlg = GroupEditorDialog(self.members, existing_group=None, theme_mode=self.theme_mode, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        name, selected, ann = dlg.get_values()
        if not name:
            QMessageBox.warning(self, "提示", "群名不能为空")
            return
        try:
            res = self.client.create_group(name, selected, ann)
            new_g = res.get("group")
            if new_g:
                self.active_kind = "group"
                self.active_id = new_g["id"]
                self._switch_main_page(0)
            self.refresh_state()
        except Exception as exc:
            QMessageBox.warning(self, "新建群聊失败", str(exc))

    def _open_edit_group(self, grp: dict[str, Any]) -> None:
        dlg = GroupEditorDialog(self.members, existing_group=grp, theme_mode=self.theme_mode, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        name, selected, ann = dlg.get_values()
        try:
            if grp.get("is_default"):
                self.client.update_group(grp["id"], announcement=ann)
            else:
                self.client.update_group(grp["id"], name=name, member_ids=selected, announcement=ann)
            self.refresh_state()
        except Exception as exc:
            QMessageBox.warning(self, "更新群聊失败", str(exc))

    def _delete_group(self, grp: dict[str, Any]) -> None:
        ans = QMessageBox.question(self, "确认解散", f"确定解散持久化群聊「{grp['name']}」吗？")
        if ans != QMessageBox.StandardButton.Yes:
            return
        try:
            self.client.delete_group(grp["id"])
            if self.active_id == grp["id"]:
                self.active_id = "all"
            self.refresh_state()
        except Exception as exc:
            QMessageBox.warning(self, "解散失败", str(exc))

    def _on_quick_register_member(self) -> None:
        dlg = QDialog(self)
        dlg.setStyleSheet(dialog_qss(self.theme_mode))
        dlg.setWindowTitle("登记对话进入联系人名册")
        dlg.setMinimumWidth(380)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        lay.addWidget(QLabel("对话所属软件："))
        kind_cb = QComboBox()
        kind_cb.addItem("Google Gemini (#G*)", "gemini")
        kind_cb.addItem("Antigravity 反重力 (#A*)", "antigravity")
        kind_cb.addItem("DeepSeek Harness (#D*)", "dsh")
        lay.addWidget(kind_cb)

        lay.addWidget(QLabel("软件里的对话名称："))
        title_ed = QLineEdit()
        title_ed.setPlaceholderText("例如：Gemini 架构评审")
        lay.addWidget(title_ed)

        lay.addWidget(QLabel("自定义备注昵称（可选）："))
        nick_ed = QLineEdit()
        nick_ed.setPlaceholderText("例如：老G评审官")
        lay.addWidget(nick_ed)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.button(QDialogButtonBox.StandardButton.Ok).setText("登记")
        btns.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        lay.addWidget(btns)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        kind = kind_cb.currentData() or "gemini"
        title = title_ed.text().strip() or f"{kind.upper()} 对话"
        ext = f"{kind}-{uuid.uuid4().hex[:8]}"
        try:
            res = self.client.register_member(kind, ext, title)
            nick = nick_ed.text().strip()
            if nick and res.get("member", {}).get("id"):
                self.client.set_member_nickname(res["member"]["id"], nick)
            self.refresh_state()
        except Exception as exc:
            QMessageBox.warning(self, "登记失败", str(exc))
