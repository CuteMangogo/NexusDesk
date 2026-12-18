"""Automated verification for NexusDesk v4 (Left QQ Sidebar, Default-Off Picker, Nicknames, Adaptive Theme)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from desktop.main_window import NexusMainWindow
from desktop.win32_host import find_app_windows
from hub.server import NexusHubServer


class TestNexusDesktopV4(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(sys.argv)

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.srv = NexusHubServer(host="127.0.0.1", port=0, data_dir=Path(self._tmp.name))
        self.srv.start_in_thread()
        self.srv.broker.register_member({"kind": "dsh", "external_id": "s-d1", "title": "前端页面重构与动画", "running": True})
        self.srv.broker.register_member({"kind": "dsh", "external_id": "s-d2", "title": "数据库迁移脚本", "running": False})
        self.srv.broker.register_member({"kind": "antigravity", "external_id": "c-a1", "title": "跨端架构总控", "running": True})
        self.srv.broker.register_member({"kind": "gemini", "external_id": "g-g1", "title": "Gemini 深度评审", "running": True})
        self.srv.broker.set_member_nickname("#D1", "前端小王")
        self.srv.broker.create_group(
            {
                "name": "三端核心联调群",
                "member_ids": ["#D1", "#D2", "#A1", "#G1"],
                "announcement": "按需选人，绝不惊醒未选对话。",
            }
        )

        self.win = NexusMainWindow(hub_url=self.srv.base_url, auto_attach=False)
        self.win.chat_panel.auto_send_gemini = False
        self.win._state_file = Path(self._tmp.name) / "ui_v4.json"
        self.win.show()
        self.app.processEvents()
        self.win.chat_panel.refresh_state()
        self.app.processEvents()

    def tearDown(self) -> None:
        self.win.close()
        self.app.processEvents()
        self.srv.stop()
        self._tmp.cleanup()

    def test_left_sidebar_right_stage_and_adaptive_themes(self) -> None:
        # Left widget = chat_panel (index 0), Right widget = stage (index 1)
        self.assertIs(self.win.main_splitter.widget(0), self.win.chat_panel)
        self.assertIs(self.win.main_splitter.widget(1), self.win.stage)

        # Switch themes smoothly between neutral and dark
        self.win.apply_theme("dark")
        self.app.processEvents()
        self.assertEqual(self.win.current_theme, "dark")
        self.assertEqual(self.win.chat_panel.theme_mode, "dark")

        self.win.apply_theme("neutral")
        self.app.processEvents()
        self.assertEqual(self.win.current_theme, "neutral")

    def test_default_off_qq_grouped_picker_and_nicknames(self) -> None:
        cp = self.win.chat_panel
        grp = [g for g in cp.groups if g["name"] == "三端核心联调群"][0]
        cp._select_group(grp["id"])
        self.app.processEvents()

        # Verify ALL recipients are UNCHECKED by default (zero accidental wakeups!)
        self.assertEqual(len(cp._current_selected_set()), 0)
        self.assertIn("默认全不接收", cp.recip_trigger_btn.text())

        # Sending with 0 recipients opens the QQ picker instead of broadcasting!
        cp.input_edit.setPlainText("测试消息")
        cp._on_send()
        self.app.processEvents()
        self.assertEqual(cp.stack.currentIndex(), 1)
        self.assertEqual(len(cp.client.get_group_messages(grp["id"], viewer_id="#0")), 0)

        # Expand DSH & Gemini folders in QQ picker, then check ONLY #D1 and #G1
        cp._folder_expanded["dsh"] = True
        cp._folder_expanded["gemini"] = True
        cp._render_picker_list()
        self.app.processEvents()
        self.assertIn("#D1", cp._picker_checkboxes)
        self.assertIn("#G1", cp._picker_checkboxes)
        cp._picker_checkboxes["#D1"].setChecked(True)
        cp._picker_checkboxes["#G1"].setChecked(True)
        cp._switch_main_page(0)
        self.app.processEvents()

        # Nickname should appear on trigger label!
        self.assertIn("前端小王", cp.recip_trigger_btn.text())

        # Send now -> ONLY #D1 and #G1 see it; #D2 and #A1 see 0 messages
        cp._on_send()
        self.app.processEvents()
        self.assertEqual(len(cp.client.get_group_messages(grp["id"], viewer_id="#D1")), 1)
        self.assertEqual(len(cp.client.get_group_messages(grp["id"], viewer_id="#G1")), 1)
        self.assertEqual(len(cp.client.get_group_messages(grp["id"], viewer_id="#D2")), 0)
        self.assertEqual(len(cp.client.get_group_messages(grp["id"], viewer_id="#A1")), 0)

    def test_win32_discovery_all_three_apps(self) -> None:
        for slot in ("dsh", "antigravity", "gemini"):
            self.assertIsInstance(find_app_windows(slot), list)


if __name__ == "__main__":
    unittest.main()
