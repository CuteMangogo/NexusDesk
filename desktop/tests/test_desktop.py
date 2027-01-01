"""Automated verification for NexusDesk v4 (Left QQ Sidebar, Default-Off Picker, Nicknames, Adaptive Theme)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from desktop.main_window import NexusMainWindow
from desktop.markdown_lite import needs_collapse, render_markdown_html
from desktop.widgets import CommandPaletteDialog
from desktop.win32_host import classify_luminance_is_dark, find_app_windows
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

    def test_adaptive_theme_hysteresis_and_debounce_prevent_flicker(self) -> None:
        # 1. Schmitt-trigger dead-band [85, 145] holds current theme on mixed/plugin UIs
        self.assertTrue(classify_luminance_is_dark(43.5, current_is_dark=None))
        self.assertTrue(classify_luminance_is_dark(95.6, current_is_dark=True))
        self.assertTrue(classify_luminance_is_dark(140.0, current_is_dark=True))
        self.assertFalse(classify_luminance_is_dark(150.0, current_is_dark=True))
        self.assertFalse(classify_luminance_is_dark(95.6, current_is_dark=False))
        self.assertFalse(classify_luminance_is_dark(86.0, current_is_dark=False))
        self.assertTrue(classify_luminance_is_dark(80.0, current_is_dark=False))

        # 2. Same-tab periodic polling requires 3 consecutive agreeing hits + cooldown
        self.win.theme_pref = "auto"
        self.win.apply_theme("dark", force=True)
        self.win._last_theme_switch_ts = 0.0

        fake_slot = self.win.win_mgr.get_slot(self.win.active_tab)
        fake_slot.hwnd = 123456
        with patch.object(fake_slot, "is_alive", return_value=True):
            with patch("desktop.main_window.detect_window_is_dark", side_effect=[False, False, True, False, True]):
                # 2 light glitches followed by dark -> resets pending counter, MUST NOT flip!
                for _ in range(5):
                    self.win._check_adaptive_theme()
                self.assertEqual(self.win.current_theme, "dark")
                self.assertEqual(self.win._pending_theme_hits, 0)

            # 3 consecutive light polls AFTER cooldown -> smoothly flips once
            with patch("desktop.main_window.detect_window_is_dark", return_value=False):
                with patch("desktop.main_window.time.monotonic", return_value=100.0):
                    self.win._check_adaptive_theme()
                    self.win._check_adaptive_theme()
                    self.assertEqual(self.win.current_theme, "dark")
                    self.win._check_adaptive_theme()
                    self.assertEqual(self.win.current_theme, "neutral")

            # Within 6s cooldown, even 3 dark polls must wait until cooldown expires
            with patch("desktop.main_window.detect_window_is_dark", return_value=True):
                with patch("desktop.main_window.time.monotonic", return_value=102.0):
                    for _ in range(3):
                        self.win._check_adaptive_theme()
                    self.assertEqual(self.win.current_theme, "neutral")
                with patch("desktop.main_window.time.monotonic", return_value=107.0):
                    self.win._check_adaptive_theme()
                    self.assertEqual(self.win.current_theme, "dark")
        fake_slot.hwnd = None

    def test_chat_panel_diff_rendering_and_win32_hotkey_dispatch(self) -> None:
        cp = self.win.chat_panel
        cp.refresh_state()
        self.app.processEvents()
        # Verify repeated refresh_state with unchanged Hub state does NOT destroy & rebuild widgets!
        first_pill = cp.group_pills_flow.itemAt(0).widget()
        first_msg_cnt = cp.msg_layout.count()
        for _ in range(5):
            cp.refresh_state()
            self.app.processEvents()
        self.assertIs(cp.group_pills_flow.itemAt(0).widget(), first_pill)
        self.assertEqual(cp.msg_layout.count(), first_msg_cnt)

        # Verify foreground Win32 hotkey IDs switch tabs & toggle chat panel cleanly
        self.assertTrue(self.win._handle_win32_hotkey(9001))
        self.assertEqual(self.win.active_tab, "dsh")
        self.assertTrue(self.win._handle_win32_hotkey(9002))
        self.assertEqual(self.win.active_tab, "antigravity")
        self.assertTrue(self.win._handle_win32_hotkey(9003))
        self.assertEqual(self.win.active_tab, "gemini")
        was_vis = self.win.chat_visible
        self.assertTrue(self.win._handle_win32_hotkey(9004))
        self.assertEqual(self.win.chat_visible, not was_vis)

    def test_v7_markdown_search_reply_only_and_command_palette(self) -> None:
        # 1. Markdown-lite XSS safety + code block + mention highlighting
        html_out = render_markdown_html("请 <script>alert(1)</script> 看 **重点** `foo()` @#D1\n```py\nx = 1\n```", "dark")
        self.assertNotIn("<script>", html_out)
        self.assertIn("&lt;script&gt;", html_out)
        self.assertIn("foo()", html_out)
        self.assertIn("@#D1", html_out)
        self.assertTrue(needs_collapse("x" * 600))
        self.assertFalse(needs_collapse("短消息"))

        # 2. Picker search auto-expands matching platform folder & finds #D1 out of collapsed folders
        cp = self.win.chat_panel
        cp._open_recipient_picker()
        cp.picker_search_input.setText("前端小王")
        self.app.processEvents()
        self.assertIn("#D1", cp._picker_checkboxes)
        self.assertNotIn("#D2", cp._picker_checkboxes)

        # 3. 1-click isolated reply selects ONLY #D1 and shows removable chip
        cp._switch_main_page(0)
        cp._on_reply_only_sender("#D1")
        self.app.processEvents()
        self.assertEqual(cp._current_selected_set(), {"#D1"})
        self.assertTrue(cp.recip_chips_host.isVisible())

        # 4. Command palette fuzzy-filters agents & dispatches action cleanly
        dlg = CommandPaletteDialog(groups=cp.groups, members=cp.members, theme_mode="dark")
        triggered: list[tuple[str, object]] = []
        dlg.action_triggered.connect(lambda a, p: triggered.append((a, p)))
        dlg.query_edit.setText("前端小王")
        self.app.processEvents()
        self.assertGreaterEqual(dlg.results_list.count(), 1)
        dlg._activate_item(dlg.results_list.currentItem())
        self.assertEqual(triggered, [("open_dm", "#D1")])
        dlg.close()

        # 5. FleetStatusBar updated with live telemetry
        self.assertIn("DSH", self.win.fleet_status_bar.dsh_btn.text())
        self.assertIn("AGY", self.win.fleet_status_bar.agy_btn.text())


if __name__ == "__main__":
    unittest.main()
