"""QQ-Inspired Left-Side Group Creation, Selective Recipient Picker & Contact Hub (v4).

Addresses every usability requirement cleanly:
  1. Left-side QQ-style layout with two top tabs: [群聊] & [联系人/昵称].
  2. NO cluttered expanded recipient strip or loud green "全群可见" bars!
     - ALL conversations are UNCHECKED by default (zero accidental wakeups!).
     - Clicking the single compact "选择接收人" button smoothly switches to a full-height,
       scrollable QQ-style Software-Grouped Picker (DSH / Antigravity / Gemini folders,
       ONE conversation per row, with bright green / dim gray status lamps!).
  3. Real software conversation names preserved + QQ-style custom Nicknames (备注) editable
     on every single conversation row!
  4. Guaranteed silky vertical mouse-wheel scrolling across messages, recipient picker,
     and contact list.
  5. Optional "自动发给 Gemini 窗口" bridge callback for #G* recipients.
"""

from __future__ import annotations

import datetime
import re
import uuid
from typing import Any

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeyEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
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
from .theme import chat_qss, dialog_qss, palette

PLATFORM_SECTIONS: tuple[tuple[str, str, str], ...] = (
    ("dsh", "DeepSeek Harness (DSH)", "#2563EB"),
    ("antigravity", "Antigravity (反重力)", "#7C3AED"),
    ("gemini", "Google Gemini", "#0891B2"),
)


def _hsl_to_hex(color_str: str) -> str:
    s = str(color_str or "").strip()
    if s.startswith("#"):
        return s
    m = re.match(r"hsl\(\s*([0-9.]+)\s*,?\s*([0-9.]+)%\s*,?\s*([0-9.]+)%\s*\)", s)
    if not m:
        return "#2563EB"
    qc = QColor.fromHslF(
        (float(m.group(1)) / 360.0) % 1.0,
        min(1.0, max(0.0, float(m.group(2)) / 100.0)),
        min(0.56, max(0.36, float(m.group(3)) / 100.0)),
    )
    return qc.name()


def _platform_badge_style(kind: str, theme_mode: str) -> tuple[str, str, str]:
    dark = theme_mode == "dark"
    if kind == "dsh":
        return ("DSH", "#172B4D" if dark else "#DBEAFE", "#60A5FA" if dark else "#1D4ED8")
    if kind == "antigravity":
        return ("AGY", "#2B1E4A" if dark else "#EDE9FE", "#C084FC" if dark else "#6D28D9")
    if kind == "gemini":
        return ("Gemini", "#103240" if dark else "#CFFAFE", "#22D3EE" if dark else "#0E7490")
    return ("操控者", "#222B3B" if dark else "#E2E8F0", "#94A3B8" if dark else "#475569")


def _member_is_lit(m: dict[str, Any]) -> bool:
    """Whether this conversation's status lamp is LIT (active/running/watching/online)."""
    return bool(m.get("running") or m.get("watching") or m.get("online"))


def _member_display_name(m: dict[str, Any]) -> str:
    nick = str(m.get("nickname") or "").strip()
    return nick if nick else str(m.get("title") or m.get("id") or "")


def _format_time(ts_ms: int) -> str:
    try:
        return datetime.datetime.fromtimestamp(ts_ms / 1000.0).strftime("%H:%M:%S")
    except Exception:
        return ""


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


class GroupEditorDialog(QDialog):
    """Create or edit a persistent cross-platform group (grouped by software, one row per conversation)."""

    def __init__(
        self,
        members: list[dict[str, Any]],
        existing_group: dict[str, Any] | None = None,
        theme_mode: str = "neutral",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setStyleSheet(dialog_qss(theme_mode))
        self.setWindowTitle("编辑持久化群聊" if existing_group else "新建持久化跨端群聊")
        self.setMinimumSize(440, 490)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        lay.addWidget(QLabel("群聊名称（这些对话将永久固定在一起）："))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("例如：三端核心联调群 / 前端攻坚小组")
        if existing_group:
            self.name_edit.setText(existing_group.get("name", ""))
            if existing_group.get("is_default"):
                self.name_edit.setEnabled(False)
        lay.addWidget(self.name_edit)

        lay.addWidget(QLabel("群公告（可选）："))
        self.ann_edit = QLineEdit()
        self.ann_edit.setPlaceholderText("群内协作目标或准则")
        if existing_group:
            self.ann_edit.setText(existing_group.get("announcement", ""))
        lay.addWidget(self.ann_edit)

        lay.addWidget(QLabel("按软件勾选要加入本群的对话（默认不选）："))
        self.member_list = QListWidget()
        selected = set(existing_group.get("member_ids", [])) if existing_group else set()
        self._cbs: dict[str, QCheckBox] = {}
        agents = [m for m in members if m["id"] != "#0"]
        if not agents:
            it = QListWidgetItem("暂无已登记对话（DSH / AGY 会自动同步，也可在「联系人」手动登记）")
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.member_list.addItem(it)
        else:
            for kind, sec_title, _ in PLATFORM_SECTIONS:
                group_mems = [m for m in agents if m["kind"] == kind]
                if not group_mems:
                    continue
                hdr = QListWidgetItem(f"— {sec_title} ({len(group_mems)}) —")
                hdr.setFlags(Qt.ItemFlag.NoItemFlags)
                self.member_list.addItem(hdr)
                for m in group_mems:
                    lamp = "●" if _member_is_lit(m) else "○"
                    disp = _member_display_name(m)
                    orig = m.get("title", "")
                    suffix = f" ({orig})" if (m.get("nickname") and orig and orig != disp) else ""
                    cb = QCheckBox(f"{lamp} {m['id']}  {disp}{suffix}")
                    cb.setChecked(m["id"] in selected)
                    if existing_group and existing_group.get("is_default"):
                        cb.setEnabled(False)
                    item = QListWidgetItem(self.member_list)
                    item.setSizeHint(QSize(cb.sizeHint().width(), max(30, cb.sizeHint().height())))
                    self.member_list.addItem(item)
                    self.member_list.setItemWidget(item, cb)
                    self._cbs[m["id"]] = cb
        lay.addWidget(self.member_list, 1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.button(QDialogButtonBox.StandardButton.Ok).setText("保存" if existing_group else "创建群聊")
        btns.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def get_values(self) -> tuple[str, list[str], str]:
        return (
            self.name_edit.text().strip(),
            [mid for mid, cb in self._cbs.items() if cb.isChecked()],
            self.ann_edit.text().strip(),
        )


class MessageCardWidget(QFrame):
    """Clean QQ-inspired message bubble with compact visibility pill (no loud green bar)."""

    gemini_auto_send_requested = Signal(str)

    def __init__(
        self,
        msg: dict[str, Any],
        member_map: dict[str, dict[str, Any]],
        theme_mode: str = "neutral",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        p = palette(theme_mode)
        sender_id = msg.get("sender_id", "#0")
        sender = member_map.get(
            sender_id,
            {"id": sender_id, "title": sender_id, "nickname": "", "kind": "operator", "color": "#64748B"},
        )
        is_op = sender_id == "#0"
        bg = p["op_card_bg"] if is_op else p["card_bg"]
        brd = p["op_card_border"] if is_op else p["card_border"]

        self.setObjectName("StudioMsgCard")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.setStyleSheet(
            f"QFrame#StudioMsgCard {{ background: {bg}; border: 1px solid {brd}; border-radius: 12px; }}"
            "QFrame#StudioMsgCard QLabel { background: transparent; border: none; }"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 9, 12, 9)
        root.setSpacing(6)

        # Header
        head = QHBoxLayout()
        head.setSpacing(8)
        disp = _member_display_name(sender)

        ava_hex = _hsl_to_hex(sender.get("color", "#2563EB"))
        ava = QLabel((disp or sender_id)[:1].upper())
        ava.setFixedSize(26, 26)
        ava.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ava.setStyleSheet(
            f"background: {ava_hex}; color: #FFFFFF; font-weight: 700; font-size: 11.5px; border-radius: 13px;"
        )
        head.addWidget(ava)

        name_lbl = QLabel(f"<span style='color:#4F46E5;font-weight:700;'>{sender_id}</span>  {disp}")
        name_lbl.setStyleSheet(f"font-size: 12.5px; color: {p['text_strong']}; background: transparent;")
        head.addWidget(name_lbl)

        b_txt, b_bg, b_fg = _platform_badge_style(sender.get("kind", "operator"), theme_mode)
        badge = QLabel(b_txt)
        badge.setFixedHeight(18)
        badge.setStyleSheet(
            f"background: {b_bg}; color: {b_fg}; font-size: 10px; font-weight: 600; "
            "padding: 1px 6px; border-radius: 5px;"
        )
        head.addWidget(badge)
        head.addStretch(1)

        ts_lbl = QLabel(_format_time(msg.get("created_at_ms", 0)))
        ts_lbl.setStyleSheet(f"font-size: 10.5px; color: {p['text_subtle']}; background: transparent;")
        head.addWidget(ts_lbl)
        root.addLayout(head)

        # Message text
        body = QLabel(msg.get("content", ""))
        body.setWordWrap(True)
        body.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        body.setStyleSheet(f"font-size: 13px; color: {p['text']}; background: transparent; padding: 1px 0;")
        root.addWidget(body)

        # Clean compact footer (only highlight selective visibility or delivery status)
        visible_agents = [m for m in msg.get("visible_to", []) if m != "#0"]
        excluded = msg.get("excluded", [])
        delivery = msg.get("delivery_status", {})

        foot = QHBoxLayout()
        foot.setSpacing(6)
        if msg.get("mode") == "direct":
            v_lbl = QLabel(f"私聊 · {', '.join(visible_agents)}")
            v_lbl.setStyleSheet(
                f"background: {p['dm_bg']}; color: {p['dm_fg']}; font-size: 10.5px; "
                "padding: 2px 7px; border-radius: 5px;"
            )
            foot.addWidget(v_lbl)
        elif excluded:
            names = [
                f"{mid}({_member_display_name(member_map[mid])[:6]})" if mid in member_map else mid
                for mid in visible_agents
            ]
            v_lbl = QLabel(f"仅 {', '.join(names) or '仅自己'} 可见 · 已静默 {len(excluded)} 个对话")
            v_lbl.setWordWrap(True)
            v_lbl.setStyleSheet(
                f"background: {p['warn_bg']}; color: {p['warn_fg']}; border: 1px solid {p['warn_border']}; "
                "font-size: 10.5px; padding: 2px 7px; border-radius: 5px;"
            )
            foot.addWidget(v_lbl, 1)
        elif visible_agents:
            v_lbl = QLabel(f"接收人: {', '.join(visible_agents)}")
            v_lbl.setStyleSheet(f"font-size: 10.5px; color: {p['text_muted']}; background: transparent;")
            foot.addWidget(v_lbl)

        foot.addStretch(1)

        if any(str(mid).startswith("#G") for mid in visible_agents):
            send_gem = QPushButton(" 发到 Gemini")
            send_gem.setIcon(make_icon("send", p["gem_btn_fg"], 11))
            send_gem.setCursor(Qt.CursorShape.PointingHandCursor)
            send_gem.setStyleSheet(
                f"QPushButton {{ background: {p['gem_btn_bg']}; color: {p['gem_btn_fg']}; "
                f"border: 1px solid {p['gem_btn_border']}; border-radius: 6px; padding: 2px 8px; "
                "font-size: 10.5px; font-weight: 600; }"
            )
            snippet = f"[来自 NexusDesk {sender_id} {disp}]\n{msg.get('content', '')}"
            send_gem.clicked.connect(lambda _c=False, s=snippet: self.gemini_auto_send_requested.emit(s))
            foot.addWidget(send_gem)

        root.addLayout(foot)

        if delivery:
            st_map = {"delivered": "已送达", "woken": "已唤醒", "queued": "待投递", "failed": "失败"}
            parts = [f"{tid} {st_map.get(st, st)}" for tid, st in delivery.items()]
            d_lbl = QLabel(" · ".join(parts))
            d_lbl.setStyleSheet(f"font-size: 10px; color: {p['text_subtle']}; background: transparent;")
            root.addWidget(d_lbl)


class ChatPanel(QWidget):
    """QQ-Inspired Left-Side Group Hub, On-Demand Software-Grouped Recipient Picker & Contacts."""

    close_requested = Signal()
    gemini_dispatch_requested = Signal(dict)
    antigravity_dispatch_requested = Signal(dict)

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

        self.active_kind: str = "group"
        self.active_id: str = "all"
        self.viewer_id: str = "#0"
        self.wake_selected: bool = True
        # DEFAULT ON for Gemini Silent Helper (no MCP/plugin);
        # DEFAULT OFF for Antigravity UIA pasting — Antigravity receives messages cleanly via
        # native MCP (`watch.mjs` / `nexus_read` / `nexus_inbox`) without hijacking the user's input box!
        self.auto_send_gemini: bool = True
        self.auto_send_antigravity: bool = False
        self.gemini_new_chat: bool = False

        # CRITICAL UX RULE: Every conversation starts UNSELECTED by default (zero accidental wakeups!)
        self._selected_by_group: dict[str, set[str]] = {}
        # QQ-style default: software folders start collapsed so DSH / Antigravity / Gemini are all visible at once!
        self._folder_expanded: dict[str, bool] = {"dsh": False, "antigravity": False, "gemini": False}
        self._picker_checkboxes: dict[str, QCheckBox] = {}

        # Diff-rendering signatures to guarantee ZERO UI twitching or scroll resets!
        self._last_groups_sig: Any = None
        self._last_picker_sig: Any = None
        self._last_contacts_sig: Any = None
        self._last_msgs_sig: Any = None
        self._last_msg_tail_id: str | None = None
        self._last_msg_scope: tuple[str, str, str] | None = None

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
        self.close_btn.setIcon(make_icon("close", p["icon_color"], 13))
        self.back_dm_btn.setIcon(make_icon("back", p["icon_color"], 14))
        self.picker_back_btn.setIcon(make_icon("back", p["icon_color"], 14))
        self.contacts_sub_lbl.setStyleSheet(
            f"font-size: 11px; font-weight: 600; color: {p['text_muted']}; background: transparent;"
        )
        self._last_groups_sig = None
        self._last_picker_sig = None
        self._last_contacts_sig = None
        self._last_msgs_sig = None
        if self.members:
            if self.stack.currentIndex() == 1:
                self._render_picker_list()
            elif self.stack.currentIndex() == 2:
                self._render_contacts_page()
            self.refresh_messages()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Top QQ-Style Navigation Bar ([群聊] | [联系人] + 新建群) ─────────
        top = QFrame()
        top.setObjectName("QQTopBar")
        top.setFixedHeight(46)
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
        self.close_btn.setToolTip("收起左侧群聊中心（右侧软件视口自动 100% 全宽）")
        self.close_btn.clicked.connect(self.close_requested.emit)
        th.addWidget(self.close_btn)
        root.addWidget(top)

        # ── 3-Page Stack: 0 = Group Chat, 1 = On-Demand Recipient Picker, 2 = QQ Contacts ─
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

        # Group strip (manual + AI self-created persistent groups)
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
        self.active_chat_lbl.setStyleSheet("font-size: 12px; font-weight: 700; background: transparent;")
        g_row.addWidget(self.active_chat_lbl)
        g_row.addStretch(1)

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

        self.ann_banner = QLabel("")
        self.ann_banner.setWordWrap(True)
        self.ann_banner.hide()
        pv.addWidget(self.ann_banner)

        self.gemini_status_banner = QLabel("")
        self.gemini_status_banner.setWordWrap(True)
        self.gemini_status_banner.hide()
        pv.addWidget(self.gemini_status_banner)

        # Scrollable Message Timeline (guaranteed smooth vertical scrolling!)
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

        # Clean Compact Composer (Recipient picker is HIDDEN behind ONE button!)
        comp = QFrame()
        comp.setObjectName("ComposerShell")
        cv = QVBoxLayout(comp)
        cv.setContentsMargins(10, 8, 10, 10)
        cv.setSpacing(7)

        trigger_row = QHBoxLayout()
        trigger_row.setSpacing(6)
        self.recip_trigger_btn = QPushButton("选择接收人（默认全不接收 · 点此勾选） ▸")
        self.recip_trigger_btn.setObjectName("RecipTriggerBtn")
        self.recip_trigger_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.recip_trigger_btn.setProperty("hasSelection", False)
        self.recip_trigger_btn.clicked.connect(self._open_recipient_picker)
        trigger_row.addWidget(self.recip_trigger_btn, 1)
        cv.addLayout(trigger_row)

        input_card = QFrame()
        input_card.setObjectName("InputCard")
        ih = QHBoxLayout(input_card)
        ih.setContentsMargins(10, 6, 8, 6)
        ih.setSpacing(8)

        self.input_edit = _EnterSendEdit()
        self.input_edit.setObjectName("StudioInput")
        self.input_edit.setPlaceholderText("输入消息…  先点上方按钮选接收人，Enter 发送")
        self.input_edit.setFixedHeight(52)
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

    # ── Page 1: On-Demand QQ-Style Software-Grouped Recipient Picker ─────────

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

        # Scrollable QQ-style software folders (ONE conversation per row!)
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

        # Footer options + Confirm
        foot = QFrame()
        foot.setObjectName("PickerFooter")
        fv = QVBoxLayout(foot)
        fv.setContentsMargins(12, 8, 12, 10)
        fv.setSpacing(7)

        opt_row = QHBoxLayout()
        opt_row.setSpacing(8)
        self.wake_btn = QPushButton("唤醒所选对话")
        self.wake_btn.setObjectName("WakePillBtn")
        self.wake_btn.setCheckable(True)
        self.wake_btn.setChecked(True)
        self.wake_btn.toggled.connect(lambda c: setattr(self, "wake_selected", bool(c)))
        opt_row.addWidget(self.wake_btn)

        self.gemini_auto_btn = QPushButton("Gemini 小助手自动接单并回传")
        self.gemini_auto_btn.setObjectName("WakePillBtn")
        self.gemini_auto_btn.setCheckable(True)
        self.gemini_auto_btn.setChecked(True)
        self.gemini_auto_btn.setToolTip(
            "默认开启：当任何对话（DSH/Antigravity/你）发消息给 #G1 时，自动发进 Gemini 窗口并在思考完成后全自动回传给原发出者"
        )
        self.gemini_auto_btn.toggled.connect(lambda c: setattr(self, "auto_send_gemini", bool(c)))
        opt_row.addWidget(self.gemini_auto_btn)

        self.gemini_newchat_btn = QPushButton("Gemini 新开对话")
        self.gemini_newchat_btn.setObjectName("WakePillBtn")
        self.gemini_newchat_btn.setCheckable(True)
        self.gemini_newchat_btn.setChecked(False)
        self.gemini_newchat_btn.setToolTip("关闭=继续发在当前旧对话里；开启=先在 Gemini 中新开一条对话再发送")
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

    # ── Page 2: QQ-Style Contacts & Nicknames by Software (One Per Row!) ─────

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

    # ── Hub Sync & Rendering ─────────────────────────────────────────────────

    def set_gemini_helper_status(self, text: str) -> None:
        clean = (text or "").strip()
        if clean:
            self.gemini_status_banner.setText(clean)
            self.gemini_status_banner.show()
        else:
            self.gemini_status_banner.hide()

    def _on_conn_changed(self, connected: bool) -> None:
        if connected:
            self._state_debounce.start()
        else:
            self.hub_dot.setStyleSheet("color: #D97706; font-size: 9px; background: transparent;")

    def _on_hub_event(self, ev_type: str, data: dict[str, Any]) -> None:
        if ev_type in ("connected", "member_updated", "group_updated"):
            self._state_debounce.start()
        elif ev_type in ("message_created", "delivery_updated"):
            self._msg_debounce.start()
        elif ev_type == "gemini_dispatch" and self.auto_send_gemini:
            self.gemini_dispatch_requested.emit(dict(data))
        elif ev_type == "antigravity_dispatch" and self.auto_send_antigravity:
            self.antigravity_dispatch_requested.emit(dict(data))

    def refresh_state(self) -> None:
        try:
            state = self.client.get_state()
        except Exception:
            self.hub_dot.setStyleSheet("color: #DC2626; font-size: 9px; background: transparent;")
            return

        self.members = state.get("members", [])
        self.member_map = {m["id"]: m for m in self.members}
        self.groups = state.get("groups", [])
        dsh_ok = bool(state.get("dsh_connected", False))
        self.hub_dot.setStyleSheet(
            f"color: {'#16A34A' if dsh_ok else '#2563EB'}; font-size: 9px; background: transparent;"
        )

        self._render_group_pills()
        self._render_active_header()
        self._update_recipient_trigger_label()
        if self.stack.currentIndex() == 1:
            self._render_picker_list()
        elif self.stack.currentIndex() == 2:
            self._render_contacts_page()
        self.refresh_messages()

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
        """Selected recipients for the active group — ALWAYS defaults to EMPTY SET (zero wakeups!)."""
        grp = self._current_group()
        if grp is None:
            return set()
        pool = set(grp.get("member_ids", []))
        sel = self._selected_by_group.setdefault(grp["id"], set())
        sel &= pool
        return sel

    def _render_group_pills(self) -> None:
        sig = (
            self.active_kind,
            self.active_id,
            self.theme_mode,
            tuple(
                (g["id"], g["name"], len(g.get("member_ids", [])), g.get("created_by", "#0"), bool(g.get("is_default")))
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
                btn = QPushButton(f"{g['name']} ({cnt}){ai_tag}")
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
                self.active_chat_lbl.setText(f"私聊 · {_member_display_name(target)} ({target['id']})")
                self.manage_grp_btn.hide()
                self.ann_banner.hide()
                self.recip_trigger_btn.hide()
                return

        self.back_dm_btn.hide()
        self.manage_grp_btn.show()
        self.recip_trigger_btn.show()
        grp = self._current_group()
        if grp is None:
            return
        self.active_id = grp["id"]
        self.active_chat_lbl.setText(f"{grp['name']}  ({len(grp.get('member_ids', []))} 个对话)")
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
        else:
            names = [
                _member_display_name(self.member_map[m])[:7] if m in self.member_map else m
                for m in sel[:3]
            ]
            more = f" 等{len(sel)}人" if len(sel) > 3 else f" ({len(sel)}人)"
            self.recip_trigger_btn.setText(f"发给: {', '.join(names)}{more} · 点击修改 ▸")
            self.recip_trigger_btn.setProperty("hasSelection", True)
            self.picker_confirm_btn.setText(f"确认发送给这 {len(sel)} 个对话")
        self.recip_trigger_btn.style().unpolish(self.recip_trigger_btn)
        self.recip_trigger_btn.style().polish(self.recip_trigger_btn)

    # ── QQ-Style Software-Grouped Row Builders (ONE conversation per row!) ───

    def _build_folder_header(self, kind: str, title: str, members_in_kind: list[dict[str, Any]]) -> QPushButton:
        lit_cnt = sum(1 for m in members_in_kind if _member_is_lit(m))
        expanded = self._folder_expanded.get(kind, True)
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
        """One clean QQ-style contact row: [Checkbox?] [Lamp] [Avatar] [Nickname + OrigTitle] [Actions]."""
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

        # Status Lamp (bright glowing green vs dim gray!)
        lit = _member_is_lit(m)
        lamp = QLabel("●")
        lamp.setFixedWidth(12)
        lamp.setStyleSheet(
            f"font-size: 11px; color: {'#22C55E' if lit else '#94A3B8'}; background: transparent;"
        )
        lamp.setToolTip("亮灯：运行中 / 在线可唤醒" if lit else "灭灯：当前空闲或离线")
        hl.addWidget(lamp)

        # QQ circular avatar
        disp = _member_display_name(m)
        ava = QLabel((disp or m["id"])[:1].upper())
        ava.setFixedSize(32, 32)
        ava.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ava.setStyleSheet(
            f"background: {_hsl_to_hex(m.get('color', '#2563EB'))}; color: #FFFFFF; "
            "font-weight: 700; font-size: 13px; border-radius: 16px;"
        )
        hl.addWidget(ava)

        # Name + original software title (two clean lines, elided so never clipped)
        info = QVBoxLayout()
        info.setContentsMargins(0, 0, 0, 0)
        info.setSpacing(1)
        short_disp = disp if len(disp) <= 14 else f"{disp[:13]}…"
        top_line = QLabel(f"<b>{short_disp}</b>  <span style='color:#6366F1;font-size:11px;'>{m['id']}</span>")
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
            # Make clicking anywhere on the row toggle the checkbox
            def _row_click(event, checkbox=cb):
                if checkbox is not None:
                    checkbox.setChecked(not checkbox.isChecked())
                QFrame.mousePressEvent(row, event)

            row.mousePressEvent = _row_click  # type: ignore[method-assign]
            row.setCursor(Qt.CursorShape.PointingHandCursor)

        return row

    def _render_picker_list(self) -> None:
        grp = self._current_group()
        pool = list(grp.get("member_ids", [])) if grp else []
        pool_members = [self.member_map[mid] for mid in pool if mid in self.member_map]
        selected = self._current_selected_set()

        sig = (
            grp["id"] if grp else "",
            self.theme_mode,
            tuple(sorted(self._folder_expanded.items())),
            tuple(sorted(selected)),
            tuple(
                (m["id"], m["kind"], m.get("title", ""), m.get("nickname", ""), _member_is_lit(m), bool(m.get("running")))
                for m in pool_members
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

            if not pool_members:
                lbl = QLabel("当前群内暂无成员。\n请等待 DSH / Antigravity 自动同步，或在「联系人」中登记对话。")
                lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                lbl.setWordWrap(True)
                lbl.setStyleSheet("color: #64748B; font-size: 12px; padding: 36px 14px; background: transparent;")
                self.picker_layout.addWidget(lbl)
            else:
                for kind, sec_title, _ in PLATFORM_SECTIONS:
                    subset = [m for m in pool_members if m["kind"] == kind]
                    if not subset:
                        continue
                    self.picker_layout.addWidget(self._build_folder_header(kind, sec_title, subset))
                    if self._folder_expanded.get(kind, True):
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
        sig = (
            self.theme_mode,
            tuple(sorted(self._folder_expanded.items())),
            tuple(
                (m["id"], m["kind"], m.get("title", ""), m.get("nickname", ""), _member_is_lit(m), bool(m.get("running")))
                for m in agents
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
            if not agents:
                lbl = QLabel("暂无已发现的对话。\n打开 DSH / Antigravity 后将自动同步其真实对话名，或点右上角「登记对话」。")
                lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                lbl.setWordWrap(True)
                lbl.setStyleSheet("color: #64748B; font-size: 12px; padding: 40px 16px; background: transparent;")
                self.contacts_layout.addWidget(lbl)
            else:
                for kind, sec_title, _ in PLATFORM_SECTIONS:
                    subset = [m for m in agents if m["kind"] == kind]
                    self.contacts_layout.addWidget(self._build_folder_header(kind, sec_title, subset))
                    if self._folder_expanded.get(kind, True):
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

    # ── Messages Timeline ────────────────────────────────────────────────────

    def refresh_messages(self) -> None:
        try:
            if self.active_kind == "direct":
                msgs = self.client.get_direct_messages("#0", self.active_id, viewer_id=self.viewer_id)
            else:
                msgs = self.client.get_group_messages(self.active_id, viewer_id=self.viewer_id)
        except Exception:
            return

        scope = (self.active_kind, self.active_id, self.viewer_id)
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
                hint = (
                    f"当前处于 {self.viewer_id} 视角：暂无对该成员可见的消息"
                    if self.viewer_id != "#0"
                    else "暂无消息\n点下方「选择接收人」勾选想发给哪些对话即可定向发送"
                )
                lbl = QLabel(hint)
                lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                lbl.setWordWrap(True)
                lbl.setStyleSheet("color: #64748B; font-size: 12px; padding: 44px 16px; background: transparent;")
                self.msg_layout.addWidget(lbl)
            else:
                for m in msgs:
                    card = MessageCardWidget(m, self.member_map, theme_mode=self.theme_mode)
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
        for m in self.members:
            if m["id"] == "#0":
                continue
            mark = "● " if self.viewer_id == m["id"] else "   "
            act = menu.addAction(f"{mark}以 {m['id']} {_member_display_name(m)[:12]} 视角看")
            act.triggered.connect(lambda _c=False, mid=m["id"]: self._set_viewer(mid))
        menu.exec(self.view_pill_btn.mapToGlobal(self.view_pill_btn.rect().bottomLeft()))

    def _set_viewer(self, mid: str) -> None:
        self.viewer_id = mid
        self._render_active_header()
        self.refresh_messages()

    def _select_group(self, gid: str) -> None:
        self.active_kind = "group"
        self.active_id = gid
        self._render_group_pills()
        self._render_active_header()
        self._update_recipient_trigger_label()
        self._render_picker_list()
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
                    # Enforce default-off safety: prompt user to pick recipients before sending!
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
