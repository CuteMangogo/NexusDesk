"""Modern v7 Multi-Agent Message Card with Markdown-lite rendering, collapse toggle,
colored delivery status pills, 1-click copy, and 1-click isolated reply."""

from __future__ import annotations

import datetime
import html
import re
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..icons import make_icon
from ..markdown_lite import make_preview_text, needs_collapse, render_markdown_html
from ..theme import FONT_MONO, palette


def hsl_to_hex(color_str: str) -> str:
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


def platform_badge_style(kind: str, theme_mode: str) -> tuple[str, str, str, str]:
    """Return (label, badge_bg, badge_fg, stripe_accent)."""
    dark = theme_mode == "dark"
    if kind == "dsh":
        return ("DSH", "#172B4D" if dark else "#DBEAFE", "#60A5FA" if dark else "#1D4ED8", "#2563EB")
    if kind == "antigravity":
        return ("AGY", "#2B1E4A" if dark else "#EDE9FE", "#C084FC" if dark else "#6D28D9", "#7C3AED")
    if kind == "gemini":
        return ("Gemini", "#103240" if dark else "#CFFAFE", "#22D3EE" if dark else "#0E7490", "#0891B2")
    return ("操控者", "#1E2942" if dark else "#E0E7FF", "#A5B4FC" if dark else "#3730A3", "#4F46E5")


def member_display_name(m: dict[str, Any]) -> str:
    nick = str(m.get("nickname") or "").strip()
    return nick if nick else str(m.get("title") or m.get("id") or "")


def format_time(ts_ms: int) -> str:
    try:
        return datetime.datetime.fromtimestamp(ts_ms / 1000.0).strftime("%H:%M:%S")
    except Exception:
        return ""


class _RichBodyView(QTextBrowser):
    """Frameless auto-height RichText viewer that never clips code blocks or wrapped Markdown."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setReadOnly(True)
        self.setOpenLinks(False)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.document().setDocumentMargin(1)
        self.viewport().setAutoFillBackground(False)
        self.document().documentLayout().documentSizeChanged.connect(lambda _sz: self._sync_height())

    def set_rich_html(self, html_str: str) -> None:
        self.setHtml(html_str)
        self._sync_height()
        QTimer.singleShot(0, self._sync_height)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_height()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_height()

    def _sync_height(self) -> None:
        w = max(200, self.viewport().width() or self.width())
        self.document().setTextWidth(float(w))
        h = int(self.document().documentLayout().documentSize().height() + 0.999) + 6
        if h != self.minimumHeight() or h != self.maximumHeight():
            self.setFixedHeight(max(22, h))
            self.updateGeometry()


class MessageCardWidget(QFrame):
    """Linear/Cursor-inspired multi-agent message card with Markdown, copy, and isolated reply."""

    gemini_auto_send_requested = Signal(str)
    reply_only_requested = Signal(str)

    def __init__(
        self,
        msg: dict[str, Any],
        member_map: dict[str, dict[str, Any]],
        theme_mode: str = "neutral",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._raw_content = str(msg.get("content") or "")
        self._theme_mode = theme_mode
        self._collapsible = needs_collapse(self._raw_content)
        self._expanded = not self._collapsible

        p = palette(theme_mode)
        sender_id = str(msg.get("sender_id") or "#0")
        sender = member_map.get(
            sender_id,
            {"id": sender_id, "title": sender_id, "nickname": "", "kind": "operator", "color": "#64748B"},
        )
        kind = str(sender.get("kind") or "operator")
        b_txt, b_bg, b_fg, stripe = platform_badge_style(kind, theme_mode)
        is_op = sender_id == "#0"
        bg = p["op_card_bg"] if is_op else p["card_bg"]
        brd = p["op_card_border"] if is_op else p["card_border"]

        self.setObjectName("StudioMsgCard")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.setStyleSheet(
            f"QFrame#StudioMsgCard {{ "
            f"  background: {bg};"
            f"  border: 1px solid {brd};"
            f"  border-left: 3px solid {stripe};"
            f"  border-radius: 11px;"
            f"}}"
            "QFrame#StudioMsgCard QLabel { background: transparent; border: none; }"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 9, 12, 8)
        root.setSpacing(6)

        # ── Header Row ───────────────────────────────────────────────────────
        head = QHBoxLayout()
        head.setSpacing(7)
        disp = member_display_name(sender)

        ava_hex = hsl_to_hex(sender.get("color", stripe))
        ava = QLabel((disp or sender_id)[:1].upper())
        ava.setFixedSize(24, 24)
        ava.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ava.setStyleSheet(
            f"background: {ava_hex}; color: #FFFFFF; font-weight: 700; font-size: 11px; border-radius: 12px;"
        )
        head.addWidget(ava)

        safe_disp = html.escape(disp if len(disp) <= 22 else f"{disp[:21]}…")
        name_lbl = QLabel(
            f"<span style='font-family:{FONT_MONO};color:{p['accent']};font-weight:700;'>{html.escape(sender_id)}</span>"
            f"  <b>{safe_disp}</b>"
        )
        name_lbl.setStyleSheet(f"font-size: 12.5px; color: {p['text_strong']}; background: transparent;")
        name_lbl.setToolTip(f"{sender_id} · {disp}")
        head.addWidget(name_lbl)

        badge = QLabel(b_txt)
        badge.setFixedHeight(18)
        badge.setStyleSheet(
            f"background: {b_bg}; color: {b_fg}; font-size: 10px; font-weight: 700; "
            "padding: 1px 6px; border-radius: 5px;"
        )
        head.addWidget(badge)
        head.addStretch(1)

        ts_lbl = QLabel(format_time(int(msg.get("created_at_ms") or 0)))
        ts_lbl.setStyleSheet(
            f"font-family: {FONT_MONO}; font-size: 10px; color: {p['text_subtle']}; background: transparent;"
        )
        head.addWidget(ts_lbl)
        root.addLayout(head)

        # ── Rich Markdown Body ───────────────────────────────────────────────
        self.body_lbl = _RichBodyView()
        self.body_lbl.setStyleSheet(
            f"QTextBrowser {{ font-size: 12.8px; color: {p['text']}; background: transparent; border: none; }}"
        )
        root.addWidget(self.body_lbl)

        self.expand_btn: QPushButton | None = None
        if self._collapsible:
            self.expand_btn = QPushButton("展开全文 ▾")
            self.expand_btn.setObjectName("MicroLinkBtn")
            self.expand_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.expand_btn.setStyleSheet(
                f"QPushButton {{ color: {p['accent']}; font-size: 11px; font-weight: 600; "
                "background: transparent; border: none; text-align: left; padding: 1px 0; }}"
            )
            self.expand_btn.clicked.connect(self._toggle_expand)
            root.addWidget(self.expand_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        self._render_body()

        # ── Visibility Scope Pill (full-width clean row, never squished!) ────
        visible_agents = [m for m in msg.get("visible_to", []) if m != "#0"]
        excluded = msg.get("excluded", [])
        delivery = msg.get("delivery_status", {})

        if msg.get("mode") == "direct":
            v_lbl = QLabel(f"私聊 · {', '.join(visible_agents)}")
            v_lbl.setStyleSheet(
                f"background: {p['dm_bg']}; color: {p['dm_fg']}; font-size: 10.5px; "
                "padding: 2px 8px; border-radius: 5px;"
            )
            root.addWidget(v_lbl, alignment=Qt.AlignmentFlag.AlignLeft)
        elif excluded:
            names = [
                f"{mid}({member_display_name(member_map[mid])[:6]})" if mid in member_map else mid
                for mid in visible_agents
            ]
            v_lbl = QLabel(f"仅 {', '.join(names) or '仅自己'} 可见 · 已静默 {len(excluded)} 个对话")
            v_lbl.setWordWrap(True)
            v_lbl.setStyleSheet(
                f"background: {p['warn_bg']}; color: {p['warn_fg']}; border: 1px solid {p['warn_border']}; "
                "font-size: 10.5px; padding: 3px 8px; border-radius: 6px;"
            )
            root.addWidget(v_lbl)
        elif visible_agents:
            v_lbl = QLabel(f"接收人: {', '.join(visible_agents[:5])}{'…' if len(visible_agents) > 5 else ''}")
            v_lbl.setStyleSheet(f"font-size: 10.5px; color: {p['text_muted']}; background: transparent;")
            root.addWidget(v_lbl)

        # ── Bottom Action & Delivery Status Row ──────────────────────────────
        foot = QHBoxLayout()
        foot.setSpacing(5)
        if delivery:
            status_styles = {
                "delivered": ("●", "已送达", p["ok_bg"], p["ok_fg"], p["ok_border"]),
                "woken": ("⚡", "已唤醒", p["pill_active_bg"], p["pill_active_fg"], p["pill_active_border"]),
                "queued": ("◌", "待投递", p["warn_bg"], p["warn_fg"], p["warn_border"]),
                "dispatching": ("◌", "投递中", p["warn_bg"], p["warn_fg"], p["warn_border"]),
                "failed": ("✕", "失败", p["err_bg"], p["err_fg"], p["err_border"]),
            }
            for tid, st in list(delivery.items())[:3]:
                sym, label, sbg, sfg, sbrd = status_styles.get(
                    st, ("·", str(st), p["dm_bg"], p["dm_fg"], p["border_soft"])
                )
                chip = QLabel(f"{sym} {tid} {label}")
                chip.setStyleSheet(
                    f"background: {sbg}; color: {sfg}; border: 1px solid {sbrd}; "
                    "font-size: 10px; font-weight: 600; padding: 1px 6px; border-radius: 5px;"
                )
                foot.addWidget(chip)
            if len(delivery) > 3:
                more = QLabel(f"+{len(delivery) - 3}")
                more.setStyleSheet(f"font-size: 10px; color: {p['text_subtle']};")
                foot.addWidget(more)

        foot.addStretch(1)

        # 1-Click Copy Button
        self.copy_btn = QPushButton(" 复制")
        self.copy_btn.setObjectName("CardActionBtn")
        self.copy_btn.setIcon(make_icon("copy", p["icon_color"], 11))
        self.copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_btn.setToolTip("复制此条消息全文")
        self.copy_btn.clicked.connect(self._on_copy)
        foot.addWidget(self.copy_btn)

        # 1-Click Isolated Reply ("仅回TA") for non-operator senders
        if sender_id != "#0":
            reply_btn = QPushButton(" 仅回TA")
            reply_btn.setObjectName("CardActionBtn")
            reply_btn.setIcon(make_icon("reply", p["icon_color"], 11))
            reply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            reply_btn.setToolTip(f"只勾选 {sender_id} 作为接收人，不惊醒其他对话")
            reply_btn.clicked.connect(lambda _c=False, sid=sender_id: self.reply_only_requested.emit(sid))
            foot.addWidget(reply_btn)

        if any(str(mid).startswith("#G") for mid in visible_agents):
            send_gem = QPushButton(" 发到 Gemini")
            send_gem.setIcon(make_icon("send", p["gem_btn_fg"], 11))
            send_gem.setCursor(Qt.CursorShape.PointingHandCursor)
            send_gem.setStyleSheet(
                f"QPushButton {{ background: {p['gem_btn_bg']}; color: {p['gem_btn_fg']}; "
                f"border: 1px solid {p['gem_btn_border']}; border-radius: 6px; padding: 2px 8px; "
                "font-size: 10.5px; font-weight: 600; }"
            )
            snippet = f"[来自 NexusDesk {sender_id} {disp}]\n{self._raw_content}"
            send_gem.clicked.connect(lambda _c=False, s=snippet: self.gemini_auto_send_requested.emit(s))
            foot.addWidget(send_gem)

        root.addLayout(foot)

    def _render_body(self) -> None:
        text = self._raw_content if self._expanded else make_preview_text(self._raw_content)
        self.body_lbl.set_rich_html(render_markdown_html(text, self._theme_mode))
        if self.expand_btn is not None:
            self.expand_btn.setText("收起全文 ▴" if self._expanded else f"展开全文 ({len(self._raw_content)} 字) ▾")

    def _toggle_expand(self) -> None:
        self._expanded = not self._expanded
        self._render_body()

    def _on_copy(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self._raw_content)
        p = palette(self._theme_mode)
        self.copy_btn.setText(" 已复制")
        self.copy_btn.setIcon(make_icon("check", p["ok_fg"], 11))
        QTimer.singleShot(1400, self._restore_copy_btn)

    def _restore_copy_btn(self) -> None:
        try:
            p = palette(self._theme_mode)
            self.copy_btn.setText(" 复制")
            self.copy_btn.setIcon(make_icon("copy", p["icon_color"], 11))
        except RuntimeError:
            pass
