"""Modular v7 UI widgets for NexusDesk Multi-Agent Workbench."""

from .dialogs import CommandPaletteDialog, GroupEditorDialog
from .message_card import MessageCardWidget
from .status_strip import FleetStatusBar

__all__ = [
    "CommandPaletteDialog",
    "FleetStatusBar",
    "GroupEditorDialog",
    "MessageCardWidget",
]
