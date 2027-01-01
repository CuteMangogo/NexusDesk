"""Ultra-slim bottom Multi-Agent Fleet Telemetry Bar for NexusDesk v7."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from ..theme import FONT_MONO, palette


class FleetStatusBar(QFrame):
    """26px bottom workbench telemetry strip (Hub / DSH / Antigravity / Gemini / Theme / Ctrl+K)."""

    slot_clicked = Signal(str)
    theme_cycle_clicked = Signal()
    palette_clicked = Signal()

    def __init__(self, theme_mode: str = "neutral", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("FleetStatusBar")
        self.setFixedHeight(26)
        self._theme_mode = theme_mode

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 10, 0)
        lay.setSpacing(6)

        self.hub_lbl = QLabel("● Hub 连接中")
        self.hub_lbl.setStyleSheet("font-size: 11px; font-weight: 600; background: transparent;")
        lay.addWidget(self.hub_lbl)

        self._seps: list[QLabel] = []
        lay.addWidget(self._make_sep())

        self.dsh_btn = QPushButton("DSH: 0")
        self.dsh_btn.setObjectName("StatusChipBtn")
        self.dsh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dsh_btn.setToolTip("切换到 DeepSeek Harness (Ctrl+1)")
        self.dsh_btn.clicked.connect(lambda: self.slot_clicked.emit("dsh"))
        lay.addWidget(self.dsh_btn)

        self.agy_btn = QPushButton("AGY: 0")
        self.agy_btn.setObjectName("StatusChipBtn")
        self.agy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.agy_btn.setToolTip("切换到 Antigravity (Ctrl+2)")
        self.agy_btn.clicked.connect(lambda: self.slot_clicked.emit("antigravity"))
        lay.addWidget(self.agy_btn)

        self.gem_btn = QPushButton("Gemini: 待机")
        self.gem_btn.setObjectName("StatusChipBtn")
        self.gem_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.gem_btn.setToolTip("切换到 Google Gemini 小助手 (Ctrl+3)")
        self.gem_btn.clicked.connect(lambda: self.slot_clicked.emit("gemini"))
        lay.addWidget(self.gem_btn)

        lay.addStretch(1)

        self.theme_btn = QPushButton("主题: 自动")
        self.theme_btn.setObjectName("StatusChipBtn")
        self.theme_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.theme_btn.setToolTip("点击切换主题模式（自动 / 中性钛灰 / 深色工作室）")
        self.theme_btn.clicked.connect(self.theme_cycle_clicked.emit)
        lay.addWidget(self.theme_btn)

        lay.addWidget(self._make_sep())

        self.cmd_btn = QPushButton("Ctrl+K 命令面板")
        self.cmd_btn.setObjectName("StatusChipBtn")
        self.cmd_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cmd_btn.setToolTip("打开快捷命令面板 (Ctrl+K)")
        self.cmd_btn.clicked.connect(self.palette_clicked.emit)
        lay.addWidget(self.cmd_btn)

        self.apply_theme(theme_mode)

    def _make_sep(self) -> QLabel:
        s = QLabel("|")
        s.setStyleSheet("font-size: 10px; background: transparent;")
        self._seps.append(s)
        return s

    def apply_theme(self, mode: str) -> None:
        self._theme_mode = "dark" if mode == "dark" else "neutral"
        p = palette(self._theme_mode)
        for s in self._seps:
            s.setStyleSheet(f"font-size: 10px; color: {p['border']}; background: transparent;")
        self.cmd_btn.setStyleSheet(f"font-family: {FONT_MONO}; font-size: 10.5px;")

    def update_telemetry(
        self,
        *,
        hub_online: bool,
        dsh_connected: bool,
        members: list[dict[str, Any]],
        theme_pref: str,
        current_theme: str,
        gemini_busy: bool = False,
    ) -> None:
        p = palette(self._theme_mode)
        if hub_online:
            self.hub_lbl.setText("● Hub 在线")
            self.hub_lbl.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {p['ok_fg']}; background: transparent;")
        else:
            self.hub_lbl.setText("● Hub 重连中")
            self.hub_lbl.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {p['warn_fg']}; background: transparent;")

        dsh_m = [m for m in members if m.get("kind") == "dsh"]
        dsh_run = sum(1 for m in dsh_m if m.get("running"))
        agy_m = [m for m in members if m.get("kind") == "antigravity"]
        agy_active = sum(1 for m in agy_m if m.get("running") or m.get("watching"))

        dsh_dot = "●" if dsh_connected else "○"
        self.dsh_btn.setText(f"{dsh_dot} DSH {dsh_run}运行/{len(dsh_m)}")
        self.agy_btn.setText(f"● AGY {agy_active}活跃/{len(agy_m)}")
        self.gem_btn.setText("⚡ Gemini 思考中…" if gemini_busy else "● Gemini 小助手")

        pref_map = {
            "auto": f"自动·{'深色' if current_theme == 'dark' else '钛灰'}",
            "neutral": "锁定·钛灰",
            "dark": "锁定·深色",
        }
        self.theme_btn.setText(f"主题: {pref_map.get(theme_pref, theme_pref)}")
