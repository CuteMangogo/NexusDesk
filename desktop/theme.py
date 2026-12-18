"""Dual adaptive theme engine for NexusDesk v4: Neutral Titanium Mist + Dark Obsidian."""

from __future__ import annotations

PALETTES: dict[str, dict[str, str]] = {
    "neutral": {
        "chrome_bg": "#DDE1EA",
        "chrome_border": "#C4CCDA",
        "tab_active_bg": "#F4F6FA",
        "tab_active_border": "#C3CBDA",
        "tab_hover_bg": "#D1D6E3",
        "stage_bg": "#E6E9F0",
        "card_bg": "#F6F7FA",
        "card_border": "#D1D8E5",
        "op_card_bg": "#ECF1FC",
        "op_card_border": "#C0D2F5",
        "sidebar_bg": "#E8EBF1",
        "sidebar_header_bg": "#E0E4ED",
        "sidebar_sub_bg": "#E4E7F0",
        "surface_bg": "#F7F8FB",
        "surface_alt": "#EEF1F6",
        "border": "#CBD2DF",
        "border_soft": "#D6DCE7",
        "text": "#1E293B",
        "text_strong": "#0F172A",
        "text_muted": "#64748B",
        "text_subtle": "#8895A7",
        "hover_bg": "#D4DAE6",
        "pill_active_bg": "#E0E7FF",
        "pill_active_fg": "#3730A3",
        "pill_active_border": "#6366F1",
        "scroll_handle": "#BFC8D8",
        "scroll_hover": "#98A4B8",
        "splitter_bg": "#D5DBE7",
        "splitter_grip": "#9AA6BA",
        "icon_color": "#475569",
        "win_ctrl_color": "#334155",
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
    },
    "dark": {
        "chrome_bg": "#0B0E15",
        "chrome_border": "#1C2434",
        "tab_active_bg": "#151B28",
        "tab_active_border": "#273248",
        "tab_hover_bg": "#121723",
        "stage_bg": "#0F131C",
        "card_bg": "#161C29",
        "card_border": "#242E42",
        "op_card_bg": "#18233C",
        "op_card_border": "#2B406D",
        "sidebar_bg": "#10151F",
        "sidebar_header_bg": "#131926",
        "sidebar_sub_bg": "#121723",
        "surface_bg": "#181F2E",
        "surface_alt": "#141A27",
        "border": "#242E42",
        "border_soft": "#1C2434",
        "text": "#E2E8F0",
        "text_strong": "#F8FAFC",
        "text_muted": "#94A3B8",
        "text_subtle": "#64748B",
        "hover_bg": "#1E2738",
        "pill_active_bg": "#242B4D",
        "pill_active_fg": "#C7D2FE",
        "pill_active_border": "#6366F1",
        "scroll_handle": "#2B364C",
        "scroll_hover": "#404F6E",
        "splitter_bg": "#161D2B",
        "splitter_grip": "#3A4761",
        "icon_color": "#94A3B8",
        "win_ctrl_color": "#CBD5E1",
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
    },
}


def palette(mode: str) -> dict[str, str]:
    return PALETTES["dark" if mode == "dark" else "neutral"]


def main_qss(mode: str) -> str:
    p = palette(mode)
    return f"""
QMainWindow {{
    background: {p['chrome_bg']};
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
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
    background: transparent;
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
    border-radius: 7px;
    padding: 4px 10px;
    font-size: 11.5px;
    font-weight: 600;
}}
QPushButton#ChatTogglePill:hover {{
    border-color: #4F46E5;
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
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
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
QFrame#PickerHeader {{
    background: {p['sidebar_header_bg']};
    border-bottom: 1px solid {p['border']};
}}
QFrame#PickerFooter {{
    background: {p['sidebar_header_bg']};
    border-top: 1px solid {p['border']};
}}
QPushButton#SegTabBtn {{
    background: transparent;
    color: {p['text_muted']};
    border: none;
    border-radius: 7px;
    padding: 5px 11px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#SegTabBtn:hover {{
    background: {p['hover_bg']};
    color: {p['text_strong']};
}}
QPushButton#SegTabBtn:checked {{
    background: {p['surface_bg']};
    color: #4F46E5;
    border: 1px solid {p['border']};
}}
QPushButton#NewGroupPrimaryBtn {{
    background: #4F46E5;
    color: #FFFFFF;
    border: none;
    border-radius: 7px;
    padding: 4px 10px;
    font-size: 11.5px;
    font-weight: 600;
}}
QPushButton#NewGroupPrimaryBtn:hover {{ background: #4338CA; }}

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
}}
QPushButton#ViewPillBtn:hover {{
    border-color: #4F46E5;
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
    border: 1.5px solid #4F46E5;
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
    border-color: #4F46E5;
    color: {p['text_strong']};
}}
QPushButton#RecipTriggerBtn[hasSelection="true"] {{
    background: {p['pill_active_bg']};
    color: {p['pill_active_fg']};
    border: 1px solid {p['pill_active_border']};
    font-weight: 600;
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
    border-color: #6366F1;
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
QPlainTextEdit#StudioInput {{
    background: transparent;
    border: none;
    color: {p['text_strong']};
    font-size: 13px;
    padding: 4px 4px;
    selection-background-color: #6366F1;
}}
QPushButton#SendCircleBtn {{
    background: #4F46E5;
    border: none;
    border-radius: 16px;
}}
QPushButton#SendCircleBtn:hover {{ background: #4338CA; }}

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
    border-radius: 9px;
    padding: 2px 9px;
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
    width: 7px;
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
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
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
QLineEdit:focus, QComboBox:focus {{ border-color: #4F46E5; }}
QListWidget {{
    background: {p['surface_bg']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    padding: 4px;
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
QPushButton:hover {{ background: {p['hover_bg']}; border-color: #4F46E5; }}
"""
