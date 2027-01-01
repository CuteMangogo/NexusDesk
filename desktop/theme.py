"""Dual adaptive theme engine for NexusDesk v7: Neutral Titanium Mist + Obsidian Studio.

Designed to match modern multi-agent workbenches (Linear / Raycast / Cursor Agent Studio):
clean layered surface elevation, crisp hairline borders, restrained indigo/violet/cyan brand
accents, and Win11 variable typography.
"""

from __future__ import annotations

PALETTES: dict[str, dict[str, str]] = {
    "neutral": {
        "chrome_bg": "#E1E5EE",
        "chrome_border": "#C5CDDC",
        "tab_active_bg": "#F7F9FC",
        "tab_active_border": "#C4CCDB",
        "tab_hover_bg": "#D5DBE8",
        "stage_bg": "#E7EBF2",
        "card_bg": "#FFFFFF",
        "card_border": "#D4DCE8",
        "op_card_bg": "#EEF3FF",
        "op_card_border": "#C2D3FB",
        "sidebar_bg": "#EAEFF5",
        "sidebar_header_bg": "#E2E7F0",
        "sidebar_sub_bg": "#E6EBF3",
        "surface_bg": "#F9FAFC",
        "surface_alt": "#EFF3F9",
        "border": "#CBD3E1",
        "border_soft": "#D9E0EC",
        "text": "#1E293B",
        "text_strong": "#0F172A",
        "text_muted": "#5E6D82",
        "text_subtle": "#8896AA",
        "hover_bg": "#D8DFEC",
        "accent": "#4F46E5",
        "accent_hover": "#4338CA",
        "pill_active_bg": "#E0E7FF",
        "pill_active_fg": "#3730A3",
        "pill_active_border": "#6366F1",
        "scroll_handle": "#BCC6D7",
        "scroll_hover": "#95A3B9",
        "splitter_bg": "#D5DCE8",
        "splitter_grip": "#98A5BA",
        "icon_color": "#475569",
        "win_ctrl_color": "#334155",
        "code_bg": "#EEF2F8",
        "code_fg": "#1E293B",
        "code_border": "#D5DDE9",
        "status_bg": "#DCE2EC",
        "status_border": "#C4CDDD",
        "warn_bg": "#FEF3C7",
        "warn_fg": "#92400E",
        "warn_border": "#F4D28C",
        "dm_bg": "#E5EAF3",
        "dm_fg": "#475569",
        "gem_btn_bg": "#E0F2FE",
        "gem_btn_fg": "#0E7490",
        "gem_btn_border": "#7DD3FC",
        "ann_bg": "#E0E7FF",
        "ann_fg": "#312E81",
        "ann_border": "#C7D2FE",
        "ok_bg": "#DCFCE7",
        "ok_fg": "#15803D",
        "ok_border": "#86EFAC",
        "err_bg": "#FEE2E2",
        "err_fg": "#B91C1C",
        "err_border": "#FCA5A5",
        "kbd_bg": "#EDF1F8",
        "kbd_fg": "#55647B",
        "kbd_border": "#C7D0E0",
    },
    "dark": {
        "chrome_bg": "#090C12",
        "chrome_border": "#1B2333",
        "tab_active_bg": "#141A27",
        "tab_active_border": "#263147",
        "tab_hover_bg": "#111622",
        "stage_bg": "#0D1119",
        "card_bg": "#151C2A",
        "card_border": "#232D42",
        "op_card_bg": "#162039",
        "op_card_border": "#2B406E",
        "sidebar_bg": "#0E131D",
        "sidebar_header_bg": "#111724",
        "sidebar_sub_bg": "#101622",
        "surface_bg": "#171E2E",
        "surface_alt": "#131926",
        "border": "#232D42",
        "border_soft": "#1B2333",
        "text": "#E2E8F0",
        "text_strong": "#F8FAFC",
        "text_muted": "#94A3B8",
        "text_subtle": "#64748B",
        "hover_bg": "#1D2638",
        "accent": "#6366F1",
        "accent_hover": "#818CF8",
        "pill_active_bg": "#232B4D",
        "pill_active_fg": "#C7D2FE",
        "pill_active_border": "#6366F1",
        "scroll_handle": "#2A354B",
        "scroll_hover": "#3F4E6D",
        "splitter_bg": "#151C2A",
        "splitter_grip": "#3A4863",
        "icon_color": "#94A3B8",
        "win_ctrl_color": "#CBD5E1",
        "code_bg": "#0B0F18",
        "code_fg": "#E2E8F0",
        "code_border": "#212B40",
        "status_bg": "#0A0E16",
        "status_border": "#1A2232",
        "warn_bg": "#271E12",
        "warn_fg": "#FBBF24",
        "warn_border": "#4A3519",
        "dm_bg": "#1B2333",
        "dm_fg": "#94A3B8",
        "gem_btn_bg": "#103240",
        "gem_btn_fg": "#67E8F9",
        "gem_btn_border": "#164E63",
        "ann_bg": "#162038",
        "ann_fg": "#93C5FD",
        "ann_border": "#22345C",
        "ok_bg": "#0E291D",
        "ok_fg": "#4ADE80",
        "ok_border": "#166534",
        "err_bg": "#2D1217",
        "err_fg": "#F87171",
        "err_border": "#7F1D1D",
        "kbd_bg": "#171F30",
        "kbd_fg": "#94A3B8",
        "kbd_border": "#29354D",
    },
}

FONT_UI = '"Segoe UI Variable Text", "Microsoft YaHei UI", "Segoe UI", sans-serif'
FONT_MONO = '"Cascadia Code", "JetBrains Mono", "Consolas", monospace'


def palette(mode: str) -> dict[str, str]:
    return PALETTES["dark" if mode == "dark" else "neutral"]


def main_qss(mode: str) -> str:
    p = palette(mode)
    return f"""
QMainWindow {{
    background: {p['chrome_bg']};
    font-family: {FONT_UI};
    color: {p['text']};
}}
QFrame#TopTabStrip {{
    background: {p['chrome_bg']};
    border-bottom: 1px solid {p['chrome_border']};
}}
QLabel#Wordmark {{
    color: {p['text_strong']};
    font-size: 13px;
    font-weight: 700;
    letter-spacing: 0.2px;
    background: transparent;
}}
QPushButton#CmdPalettePill {{
    background: {p['surface_alt']};
    color: {p['text_muted']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    padding: 3px 10px;
    font-size: 11.5px;
    font-weight: 500;
    text-align: left;
}}
QPushButton#CmdPalettePill:hover {{
    background: {p['surface_bg']};
    border-color: {p['accent']};
    color: {p['text_strong']};
}}
QPushButton#ChromeIconBtn {{
    background: transparent;
    color: {p['text_muted']};
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 4px 8px;
    font-size: 11.5px;
    font-weight: 500;
}}
QPushButton#ChromeIconBtn:hover {{
    background: {p['hover_bg']};
    color: {p['text_strong']};
}}
QPushButton#ChatTogglePill {{
    background: {p['surface_alt']};
    color: {p['text_muted']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    padding: 4px 10px;
    font-size: 11.5px;
    font-weight: 600;
}}
QPushButton#ChatTogglePill:hover {{
    border-color: {p['accent']};
    color: {p['text_strong']};
}}
QPushButton#ChatTogglePill:checked {{
    background: {p['pill_active_bg']};
    color: {p['pill_active_fg']};
    border-color: {p['pill_active_border']};
}}
QPushButton#WinCtrlBtn {{
    background: transparent;
    border: none;
    border-radius: 6px;
}}
QPushButton#WinCtrlBtn:hover {{
    background: {p['hover_bg']};
}}
QPushButton#WinCloseBtn {{
    background: transparent;
    border: none;
    border-radius: 6px;
}}
QPushButton#WinCloseBtn:hover {{
    background: #E11D48;
}}
QWidget#WorkspaceStage {{
    background: {p['stage_bg']};
}}
QFrame#EmptyStageCard {{
    background: {p['card_bg']};
    border: 1px solid {p['card_border']};
    border-radius: 18px;
}}
QPushButton#StageSecondaryBtn {{
    background: {p['surface_alt']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 9px;
    padding: 7px 16px;
    font-size: 12.5px;
}}
QPushButton#StageSecondaryBtn:hover {{
    background: {p['hover_bg']};
    color: {p['text_strong']};
}}
QFrame#FleetStatusBar {{
    background: {p['status_bg']};
    border-top: 1px solid {p['status_border']};
}}
QPushButton#StatusChipBtn {{
    background: transparent;
    color: {p['text_muted']};
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 1px 7px;
    font-size: 11px;
    font-weight: 500;
}}
QPushButton#StatusChipBtn:hover {{
    background: {p['hover_bg']};
    color: {p['text_strong']};
}}
QMenu {{
    background: {p['card_bg']};
    border: 1px solid {p['border']};
    border-radius: 10px;
    padding: 5px;
    color: {p['text']};
    font-size: 12.5px;
}}
QMenu::item {{
    padding: 7px 14px;
    border-radius: 6px;
}}
QMenu::item:selected {{
    background: {p['pill_active_bg']};
    color: {p['pill_active_fg']};
}}
QMenu::separator {{
    height: 1px;
    background: {p['border_soft']};
    margin: 4px 8px;
}}
"""


def chat_qss(mode: str) -> str:
    p = palette(mode)
    return f"""
QWidget#ChatDrawerRoot {{
    background: {p['sidebar_bg']};
    border-right: 1px solid {p['border']};
    font-family: {FONT_UI};
    color: {p['text']};
}}
QFrame#QQTopBar {{
    background: {p['sidebar_header_bg']};
    border-bottom: 1px solid {p['border']};
}}
QFrame#GroupStripFrame {{
    background: {p['sidebar_sub_bg']};
    border-bottom: 1px solid {p['border_soft']};
}}
QFrame#PickerHeader, QFrame#SearchStrip {{
    background: {p['sidebar_header_bg']};
    border-bottom: 1px solid {p['border']};
}}
QFrame#PickerFooter {{
    background: {p['sidebar_header_bg']};
    border-top: 1px solid {p['border']};
}}
QLineEdit#SearchInput {{
    background: {p['surface_bg']};
    color: {p['text_strong']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    padding: 5px 10px;
    font-size: 12px;
}}
QLineEdit#SearchInput:focus {{
    border-color: {p['accent']};
}}
QPushButton#SegTabBtn {{
    background: transparent;
    color: {p['text_muted']};
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 4px 11px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#SegTabBtn:hover {{
    background: {p['hover_bg']};
    color: {p['text_strong']};
}}
QPushButton#SegTabBtn:checked {{
    background: {p['surface_bg']};
    color: {p['accent']};
    border: 1px solid {p['border']};
}}
QPushButton#NewGroupPrimaryBtn {{
    background: {p['accent']};
    color: #FFFFFF;
    border: none;
    border-radius: 7px;
    padding: 4px 11px;
    font-size: 11.5px;
    font-weight: 600;
}}
QPushButton#NewGroupPrimaryBtn:hover {{ background: {p['accent_hover']}; }}

QPushButton#IconGhostBtn {{
    background: transparent;
    color: {p['text_muted']};
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 4px;
}}
QPushButton#IconGhostBtn:hover {{
    background: {p['hover_bg']};
    color: {p['text_strong']};
}}
QPushButton#ViewPillBtn {{
    background: {p['surface_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 7px;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 500;
}}
QPushButton#ViewPillBtn:hover {{
    border-color: {p['accent']};
    color: {p['text_strong']};
}}
QPushButton#FilterChipBtn {{
    background: {p['surface_alt']};
    color: {p['text_muted']};
    border: 1px solid {p['border']};
    border-radius: 7px;
    padding: 3px 9px;
    font-size: 11px;
    font-weight: 500;
}}
QPushButton#FilterChipBtn:checked {{
    background: {p['pill_active_bg']};
    color: {p['pill_active_fg']};
    border-color: {p['pill_active_border']};
    font-weight: 600;
}}
QPushButton#GroupCardPill {{
    background: {p['surface_alt']};
    color: {p['text_muted']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    padding: 4px 10px;
    font-size: 11.5px;
    font-weight: 500;
}}
QPushButton#GroupCardPill:hover {{
    background: {p['surface_bg']};
    color: {p['text_strong']};
}}
QPushButton#GroupCardPill[active="true"] {{
    background: {p['surface_bg']};
    color: {p['text_strong']};
    border: 1.5px solid {p['accent']};
    font-weight: 700;
}}
QPushButton#RecipTriggerBtn {{
    background: {p['surface_bg']};
    color: {p['text_muted']};
    border: 1px dashed {p['border']};
    border-radius: 8px;
    padding: 6px 10px;
    font-size: 11.5px;
    text-align: left;
}}
QPushButton#RecipTriggerBtn:hover {{
    border-color: {p['accent']};
    color: {p['text_strong']};
}}
QPushButton#RecipTriggerBtn[hasSelection="true"] {{
    background: {p['pill_active_bg']};
    color: {p['pill_active_fg']};
    border: 1px solid {p['pill_active_border']};
    font-weight: 600;
}}
QPushButton#RecipChip {{
    background: {p['pill_active_bg']};
    color: {p['pill_active_fg']};
    border: 1px solid {p['pill_active_border']};
    border-radius: 6px;
    padding: 2px 7px;
    font-size: 10.5px;
    font-weight: 600;
}}
QPushButton#RecipChip:hover {{
    background: {p['err_bg']};
    color: {p['err_fg']};
    border-color: {p['err_border']};
}}
QPushButton#FolderHeaderBtn {{
    background: {p['sidebar_sub_bg']};
    color: {p['text_strong']};
    border: 1px solid {p['border_soft']};
    border-radius: 8px;
    padding: 7px 10px;
    font-size: 12px;
    font-weight: 700;
    text-align: left;
}}
QPushButton#FolderHeaderBtn:hover {{
    background: {p['hover_bg']};
}}
QFrame#QQContactRow {{
    background: {p['surface_bg']};
    border: 1px solid {p['border_soft']};
    border-radius: 10px;
}}
QFrame#QQContactRow:hover {{
    border-color: {p['accent']};
}}
QPushButton#CardActionBtn {{
    background: transparent;
    color: {p['text_muted']};
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 2px 7px;
    font-size: 10.5px;
    font-weight: 500;
}}
QPushButton#CardActionBtn:hover {{
    background: {p['hover_bg']};
    color: {p['text_strong']};
    border-color: {p['border_soft']};
}}
QFrame#ComposerShell {{
    background: {p['sidebar_header_bg']};
    border-top: 1px solid {p['border']};
}}
QFrame#InputCard {{
    background: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 11px;
}}
QFrame#InputCard:focus-within {{
    border-color: {p['accent']};
}}
QPlainTextEdit#StudioInput {{
    background: transparent;
    border: none;
    color: {p['text_strong']};
    font-size: 13px;
    padding: 4px 4px;
    selection-background-color: #6366F1;
}}
QPushButton#SendCircleBtn {{
    background: {p['accent']};
    border: none;
    border-radius: 16px;
}}
QPushButton#SendCircleBtn:hover {{ background: {p['accent_hover']}; }}

QPushButton#MicroLinkBtn {{
    background: transparent;
    color: {p['text_muted']};
    border: none;
    font-size: 11px;
    padding: 2px 5px;
}}
QPushButton#MicroLinkBtn:hover {{ color: {p['text_strong']}; }}

QPushButton#WakePillBtn {{
    background: {p['surface_alt']};
    color: {p['text_muted']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    padding: 3px 9px;
    font-size: 11px;
}}
QPushButton#WakePillBtn:checked {{
    background: {p['pill_active_bg']};
    color: {p['pill_active_fg']};
    border-color: {p['pill_active_border']};
    font-weight: 600;
}}

QScrollArea {{ background: transparent; border: none; }}
QScrollBar:vertical {{
    background: transparent;
    width: 6px;
    margin: 2px 0;
}}
QScrollBar::handle:vertical {{
    background: {p['scroll_handle']};
    border-radius: 3px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{ background: {p['scroll_hover']}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}

QMenu {{
    background: {p['card_bg']};
    border: 1px solid {p['border']};
    border-radius: 10px;
    padding: 5px;
    color: {p['text']};
    font-size: 12.5px;
}}
QMenu::item {{ padding: 6px 14px; border-radius: 6px; }}
QMenu::item:selected {{ background: {p['pill_active_bg']}; color: {p['pill_active_fg']}; }}
QMenu::separator {{ height: 1px; background: {p['border_soft']}; margin: 4px 8px; }}
"""


def dialog_qss(mode: str) -> str:
    p = palette(mode)
    return f"""
QDialog {{
    background: {p['sidebar_bg']};
    color: {p['text']};
    font-family: {FONT_UI};
}}
QFrame#CommandPaletteShell {{
    background: {p['card_bg']};
    border: 1px solid {p['border']};
    border-radius: 14px;
}}
QLabel {{ color: {p['text']}; font-size: 12.5px; }}
QLineEdit, QComboBox {{
    background: {p['surface_bg']};
    color: {p['text_strong']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    padding: 6px 10px;
    font-size: 12.5px;
}}
QLineEdit:focus, QComboBox:focus {{ border-color: {p['accent']}; }}
QLineEdit#PaletteInput {{
    background: transparent;
    border: none;
    border-bottom: 1px solid {p['border']};
    border-radius: 0px;
    padding: 12px 14px;
    font-size: 14px;
    color: {p['text_strong']};
}}
QListWidget {{
    background: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    padding: 4px;
    color: {p['text']};
    outline: none;
}}
QListWidget#PaletteList {{
    background: transparent;
    border: none;
    padding: 6px;
}}
QListWidget#PaletteList::item {{
    padding: 8px 12px;
    border-radius: 8px;
    color: {p['text']};
}}
QListWidget#PaletteList::item:selected {{
    background: {p['pill_active_bg']};
    color: {p['pill_active_fg']};
    font-weight: 600;
}}
QListWidget#PaletteList::item:hover:!selected {{
    background: {p['hover_bg']};
}}
QCheckBox {{ color: {p['text']}; font-size: 12.5px; spacing: 8px; padding: 3px 4px; }}
QPushButton {{
    background: {p['surface_bg']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 7px;
    padding: 5px 14px;
    font-size: 12px;
}}
QPushButton:hover {{ background: {p['hover_bg']}; border-color: {p['accent']}; }}
"""
