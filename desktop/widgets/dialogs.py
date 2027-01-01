"""Modern searchable dialogs for NexusDesk v7:
  1. GroupEditorDialog: Live search + lit-only filter across 100+ agents.
  2. CommandPaletteDialog (Ctrl+K): Linear/Raycast-grade instant fuzzy switcher across
     apps, persistent groups, agents, and workbench commands.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..theme import dialog_qss, palette
from .message_card import member_display_name

PLATFORM_SECTIONS: tuple[tuple[str, str, str], ...] = (
    ("dsh", "DeepSeek Harness (DSH)", "#2563EB"),
    ("antigravity", "Antigravity (反重力)", "#7C3AED"),
    ("gemini", "Google Gemini", "#0891B2"),
)


def _member_is_lit(m: dict[str, Any]) -> bool:
    return bool(m.get("running") or m.get("watching") or m.get("online"))


class GroupEditorDialog(QDialog):
    """Create or edit a persistent cross-platform group with instant member search."""

    def __init__(
        self,
        members: list[dict[str, Any]],
        existing_group: dict[str, Any] | None = None,
        theme_mode: str = "neutral",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._members = [m for m in members if m.get("id") != "#0"]
        self._existing = existing_group
        self._selected: set[str] = set(existing_group.get("member_ids", [])) if existing_group else set()
        self._is_default = bool(existing_group and existing_group.get("is_default"))

        self.setStyleSheet(dialog_qss(theme_mode))
        self.setWindowTitle("编辑持久化群聊" if existing_group else "新建持久化跨端群聊")
        self.setMinimumSize(460, 540)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        lay.addWidget(QLabel("群聊名称（这些对话将永久固定在一起）："))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("例如：三端核心联调群 / 前端攻坚小组")
        if existing_group:
            self.name_edit.setText(existing_group.get("name", ""))
            if self._is_default:
                self.name_edit.setEnabled(False)
        lay.addWidget(self.name_edit)

        lay.addWidget(QLabel("群公告（可选）："))
        self.ann_edit = QLineEdit()
        self.ann_edit.setPlaceholderText("群内协作目标或准则")
        if existing_group:
            self.ann_edit.setText(existing_group.get("announcement", ""))
        lay.addWidget(self.ann_edit)

        # Search + Lit-only Filter Row
        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索编号 / 对话标题 / 备注昵称…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._render_member_list)
        filter_row.addWidget(self.search_edit, 1)

        self.lit_only_btn = QPushButton("仅看亮灯")
        self.lit_only_btn.setCheckable(True)
        self.lit_only_btn.setChecked(False)
        self.lit_only_btn.toggled.connect(self._render_member_list)
        filter_row.addWidget(self.lit_only_btn)
        lay.addLayout(filter_row)

        self.sel_count_lbl = QLabel("")
        self.sel_count_lbl.setStyleSheet(f"font-size: 11.5px; color: {palette(theme_mode)['text_muted']};")
        lay.addWidget(self.sel_count_lbl)

        self.member_list = QListWidget()
        self._cbs: dict[str, QCheckBox] = {}
        lay.addWidget(self.member_list, 1)
        self._render_member_list()

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.button(QDialogButtonBox.StandardButton.Ok).setText("保存" if existing_group else "创建群聊")
        btns.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _on_cb_toggled(self, mid: str, checked: bool) -> None:
        if checked:
            self._selected.add(mid)
        else:
            self._selected.discard(mid)
        self._update_count_label()

    def _update_count_label(self) -> None:
        self.sel_count_lbl.setText(f"按软件勾选要加入本群的对话（已选 {len(self._selected)} 个，默认不选）：")

    def _render_member_list(self) -> None:
        self.member_list.clear()
        self._cbs.clear()
        q = self.search_edit.text().strip().lower()
        lit_only = self.lit_only_btn.isChecked()

        filtered = []
        for m in self._members:
            if lit_only and not _member_is_lit(m) and m["id"] not in self._selected:
                continue
            if q:
                hay = f"{m.get('id', '')} {m.get('title', '')} {m.get('nickname', '')} {m.get('kind', '')}".lower()
                if q not in hay:
                    continue
            filtered.append(m)

        if not filtered:
            it = QListWidgetItem("没有匹配的对话（可清空搜索框或取消「仅看亮灯」）")
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.member_list.addItem(it)
        else:
            for kind, sec_title, _ in PLATFORM_SECTIONS:
                group_mems = [m for m in filtered if m["kind"] == kind]
                if not group_mems:
                    continue
                hdr = QListWidgetItem(f"— {sec_title} ({len(group_mems)}) —")
                hdr.setFlags(Qt.ItemFlag.NoItemFlags)
                self.member_list.addItem(hdr)
                for m in group_mems:
                    lamp = "●" if _member_is_lit(m) else "○"
                    disp = member_display_name(m)
                    orig = m.get("title", "")
                    suffix = f" ({orig})" if (m.get("nickname") and orig and orig != disp) else ""
                    cb = QCheckBox(f"{lamp} {m['id']}  {disp}{suffix}")
                    cb.setChecked(m["id"] in self._selected)
                    cb.toggled.connect(lambda state, mid=m["id"]: self._on_cb_toggled(mid, state))
                    if self._is_default:
                        cb.setEnabled(False)
                    item = QListWidgetItem(self.member_list)
                    item.setSizeHint(QSize(cb.sizeHint().width(), max(30, cb.sizeHint().height())))
                    self.member_list.addItem(item)
                    self.member_list.setItemWidget(item, cb)
                    self._cbs[m["id"]] = cb
        self._update_count_label()

    def get_values(self) -> tuple[str, list[str], str]:
        return (
            self.name_edit.text().strip(),
            sorted(self._selected),
            self.ann_edit.text().strip(),
        )


class CommandPaletteDialog(QDialog):
    """Linear/Raycast-style Ctrl+K Command Palette for instant keyboard navigation."""

    action_triggered = Signal(str, object)

    def __init__(
        self,
        *,
        groups: list[dict[str, Any]],
        members: list[dict[str, Any]],
        theme_mode: str = "neutral",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme_mode = theme_mode
        self._entries: list[dict[str, Any]] = []
        self._build_entries(groups, members)

        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setFixedSize(560, 420)
        self.setStyleSheet(dialog_qss(theme_mode))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)

        shell = QFrame()
        shell.setObjectName("CommandPaletteShell")
        sv = QVBoxLayout(shell)
        sv.setContentsMargins(0, 0, 0, 6)
        sv.setSpacing(0)

        self.query_edit = QLineEdit()
        self.query_edit.setObjectName("PaletteInput")
        self.query_edit.setPlaceholderText("搜索命令、群聊、#D* / #A* / #G* 对话…   (↑↓ 选择 · Enter 执行 · Esc 关闭)")
        self.query_edit.textChanged.connect(self._refresh_list)
        self.query_edit.installEventFilter(self)
        sv.addWidget(self.query_edit)

        self.results_list = QListWidget()
        self.results_list.setObjectName("PaletteList")
        self.results_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.results_list.itemActivated.connect(self._activate_item)
        self.results_list.itemClicked.connect(self._activate_item)
        sv.addWidget(self.results_list, 1)

        p = palette(theme_mode)
        footer = QLabel("  Ctrl+1 DSH · Ctrl+2 Antigravity · Ctrl+3 Gemini · Ctrl+B 群聊栏 · Ctrl+K 命令面板")
        footer.setStyleSheet(
            f"font-size: 10.5px; color: {p['text_subtle']}; padding: 6px 12px 2px 12px; "
            f"border-top: 1px solid {p['border_soft']}; background: transparent;"
        )
        sv.addWidget(footer)

        outer.addWidget(shell)
        self._refresh_list("")

    def _build_entries(self, groups: list[dict[str, Any]], members: list[dict[str, Any]]) -> None:
        self._entries = [
            {"cat": "应用", "label": "切换到 DeepSeek Harness (DSH)", "hint": "Ctrl+1", "action": "switch_tab", "payload": "dsh", "keys": "dsh deepseek 1"},
            {"cat": "应用", "label": "切换到 Antigravity (反重力)", "hint": "Ctrl+2", "action": "switch_tab", "payload": "antigravity", "keys": "antigravity agy 反重力 2"},
            {"cat": "应用", "label": "切换到 Google Gemini 小助手", "hint": "Ctrl+3", "action": "switch_tab", "payload": "gemini", "keys": "gemini 3 小助手"},
            {"cat": "操作", "label": "新建持久化跨端群聊", "hint": "群聊", "action": "create_group", "payload": None, "keys": "new create group 建群 新建群"},
            {"cat": "操作", "label": "显示 / 隐藏左侧群聊中心", "hint": "Ctrl+B", "action": "toggle_chat", "payload": None, "keys": "sidebar chat 群聊 侧边栏"},
            {"cat": "操作", "label": "打开选择接收人面板", "hint": "选人", "action": "open_picker", "payload": None, "keys": "picker recipient 选人 接收人"},
            {"cat": "操作", "label": "立即重新检测并对齐内嵌窗口", "hint": "对齐", "action": "rebind", "payload": None, "keys": "sync rebind 对齐 重连"},
            {"cat": "主题", "label": "主题：自动跟随当前软件明暗", "hint": "Auto", "action": "theme", "payload": "auto", "keys": "theme auto 自动 主题"},
            {"cat": "主题", "label": "主题：锁定中性钛灰（浅色）", "hint": "Light", "action": "theme", "payload": "neutral", "keys": "theme light neutral 浅色 钛灰"},
            {"cat": "主题", "label": "主题：锁定深色工作室（暗色）", "hint": "Dark", "action": "theme", "payload": "dark", "keys": "theme dark 深色 暗黑"},
        ]
        for g in groups:
            cnt = len(g.get("member_ids", []))
            msg_cnt = int(g.get("message_count", 0))
            self._entries.append(
                {
                    "cat": "群聊",
                    "label": f"进入群聊「{g['name']}」 ({cnt} 人 · {msg_cnt} 条消息)",
                    "hint": g["id"],
                    "action": "select_group",
                    "payload": g["id"],
                    "keys": f"{g['name']} {g['id']} group 群",
                }
            )
        for m in members:
            if m.get("id") == "#0":
                continue
            disp = member_display_name(m)
            lamp = "●" if _member_is_lit(m) else "○"
            tag = str(m.get("kind") or "").upper()
            self._entries.append(
                {
                    "cat": tag,
                    "label": f"{lamp} {m['id']}  {disp}",
                    "hint": "私聊",
                    "action": "open_dm",
                    "payload": m["id"],
                    "keys": f"{m['id']} {disp} {m.get('title', '')} {m.get('nickname', '')} {tag}",
                }
            )

    def _refresh_list(self, text: str) -> None:
        q = text.strip().lower()
        tokens = [t for t in q.split() if t]
        self.results_list.clear()
        matched = []
        for entry in self._entries:
            hay = f"{entry['cat']} {entry['label']} {entry['keys']}".lower()
            if all(tok in hay for tok in tokens):
                matched.append(entry)
            if len(matched) >= 40:
                break
        for entry in matched:
            it = QListWidgetItem(f"[{entry['cat']}]  {entry['label']}    ·  {entry['hint']}")
            it.setData(Qt.ItemDataRole.UserRole, entry)
            self.results_list.addItem(it)
        if self.results_list.count() > 0:
            self.results_list.setCurrentRow(0)

    def _activate_item(self, item: QListWidgetItem | None) -> None:
        if item is None:
            return
        entry = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(entry, dict):
            self.action_triggered.emit(str(entry["action"]), entry.get("payload"))
        self.accept()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if watched is self.query_edit and isinstance(event, QKeyEvent) and event.type() == event.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Down:
                row = min(self.results_list.count() - 1, self.results_list.currentRow() + 1)
                if row >= 0:
                    self.results_list.setCurrentRow(row)
                return True
            if key == Qt.Key.Key_Up:
                row = max(0, self.results_list.currentRow() - 1)
                if row >= 0:
                    self.results_list.setCurrentRow(row)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._activate_item(self.results_list.currentItem())
                return True
            if key == Qt.Key.Key_Escape:
                self.reject()
                return True
        return super().eventFilter(watched, event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.query_edit.setFocus()
        self.query_edit.selectAll()
