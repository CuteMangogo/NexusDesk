"""Autonomous Windows UI Automation bridge for delivering messages to Antigravity (Antigravity.exe).

When a DSH session (#D*), Operator (#0), or Gemini (#G1) sends a message to an Antigravity
conversation (#A*) that is NOT actively running `watch.mjs`, NexusDesk uses this bridge to:
  1. Locate and open the exact target conversation in Antigravity's sidebar (by title via UIA).
  2. Focus Antigravity's chat input (`消息输入框` / `Message input`), paste the formatted message,
     and submit it with Enter / Send button (restoring the user's previous clipboard cleanly).
"""

from __future__ import annotations

import atexit
import ctypes
import ctypes.wintypes as wt
import json
import os
import queue
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import QThread, Signal

from .gemini_uia import (
    CREATE_NO_WINDOW,
    GA_ROOT,
    IS_WINDOWS,
    KEYEVENTF_KEYUP,
    MOUSEEVENTF_LEFTDOWN,
    MOUSEEVENTF_LEFTUP,
    VK_CONTROL,
    VK_RETURN,
    VK_V,
    WM_ACTIVATE,
    WM_NCACTIVATE,
    _win32_get_clipboard_text,
    _win32_set_clipboard_text,
)


class AntigravityUiaBridge:
    """Thread-safe persistent PowerShell Windows UI Automation bridge for Antigravity.exe."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._script = Path(__file__).resolve().parent / "antigravity_uia_worker.ps1"
        atexit.register(self.shutdown)

    def _ensure_started(self) -> bool:
        if not IS_WINDOWS or not self._script.exists():
            return False
        if self._proc is not None and self._proc.poll() is None:
            return True
        try:
            self._proc = subprocess.Popen(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(self._script),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
            )
            return True
        except Exception:
            self._proc = None
            return False

    def call(self, cmd: str, hwnd: int = 0, timeout: float = 12.0, **extra: Any) -> dict[str, Any]:
        if not IS_WINDOWS:
            return {"ok": False, "error": "windows_only"}
        with self._lock:
            if not self._ensure_started() or self._proc is None or self._proc.stdin is None or self._proc.stdout is None:
                return {"ok": False, "error": "worker_start_failed"}
            proc = self._proc
            try:
                payload = {"cmd": cmd, "hwnd": int(hwnd), **extra}
                proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
                proc.stdin.flush()

                out_q: queue.Queue[str | None] = queue.Queue(maxsize=1)

                def _reader() -> None:
                    try:
                        out_q.put(proc.stdout.readline())
                    except Exception:
                        out_q.put(None)

                t = threading.Thread(target=_reader, daemon=True)
                t.start()
                try:
                    line = out_q.get(timeout=max(1.0, float(timeout)))
                except queue.Empty:
                    self._reset_locked()
                    return {"ok": False, "error": "uia_timeout"}

                if not line:
                    self._reset_locked()
                    return {"ok": False, "error": "worker_eof"}
                return json.loads(line.strip())
            except Exception as exc:
                self._reset_locked()
                return {"ok": False, "error": str(exc)}

    def select_conversation(self, hwnd: int, title: str) -> dict[str, Any]:
        return self.call("select_conversation", hwnd, title=title)

    def focus_input(self, hwnd: int) -> dict[str, Any]:
        return self.call("focus_input", hwnd)

    def invoke_send(self, hwnd: int) -> dict[str, Any]:
        return self.call("invoke_send", hwnd)

    def _reset_locked(self) -> None:
        if self._proc is not None:
            try:
                self._proc.terminate()
            except Exception:
                pass
            self._proc = None

    def shutdown(self) -> None:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                try:
                    if self._proc.stdin:
                        self._proc.stdin.write('{"cmd":"quit"}\n')
                        self._proc.stdin.flush()
                    self._proc.wait(timeout=1.0)
                except Exception:
                    pass
            self._reset_locked()


_SHARED_AGY_BRIDGE = AntigravityUiaBridge()


def get_shared_agy_uia_bridge() -> AntigravityUiaBridge:
    return _SHARED_AGY_BRIDGE


def send_text_to_antigravity_window(
    hwnd: int,
    text: str,
    target_title: str = "",
    bridge: AntigravityUiaBridge | None = None,
) -> tuple[bool, str]:
    """Select target Antigravity conversation (if title matches sidebar), paste `text`, submit, restore clipboard."""
    if not IS_WINDOWS:
        return False, "仅支持 Windows 系统"
    user32 = ctypes.windll.user32
    if not hwnd or not user32.IsWindow(hwnd):
        return False, "未绑定运行中的 Antigravity 窗口"

    rect = wt.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return False, "无法获取 Antigravity 窗口位置"
    w = rect.right - rect.left
    h = rect.bottom - rect.top
    if w < 300 or h < 220:
        return False, "Antigravity 窗口尺寸异常"

    uia = bridge or _SHARED_AGY_BRIDGE
    prev_text = _win32_get_clipboard_text()
    try:
        # NOTE: Runs inside a background QThread so Qt's main thread stays 100% free to pump
        # Win32 WM_GETOBJECT messages for the SetParent-embedded Antigravity.exe (ZERO AppHang!).
        user32.PostMessageW(hwnd, WM_NCACTIVATE, 1, 0)
        user32.PostMessageW(hwnd, WM_ACTIVATE, 1, 0)
        time.sleep(0.12)

        if target_title:
            sel = uia.select_conversation(hwnd, target_title)
            if not sel.get("ok"):
                return False, f"在 Antigravity 侧边栏未找到对话「{target_title}」"
            if not sel.get("already_open"):
                if not sel.get("invoked"):
                    sr = sel.get("rect")
                    if isinstance(sr, dict) and sr.get("w", 0) > 20 and sr.get("h", 0) > 10:
                        cx = int(sr["x"] + sr["w"] * 0.35)
                        cy = int(sr["y"] + sr["h"] * 0.5)
                        user32.SetCursorPos(cx, cy)
                        user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
                        user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
                time.sleep(0.45)

        fi = uia.focus_input(hwnd)
        ir = fi.get("rect") if isinstance(fi, dict) else None
        if isinstance(ir, dict) and ir.get("w", 0) > 40 and ir.get("h", 0) > 16:
            cx = int(ir["x"] + ir["w"] * 0.5)
            cy = int(ir["y"] + ir["h"] * 0.5)
        else:
            cx = rect.left + int(w * 0.62)
            cy = rect.bottom - min(120, max(68, int(h * 0.10)))

        # Always click the input box center once so Electron's contenteditable editor holds active caret
        user32.SetCursorPos(cx, cy)
        user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        time.sleep(0.10)

        _win32_set_clipboard_text(text)
        time.sleep(0.06)

        user32.keybd_event(VK_CONTROL, 0, 0, 0)
        user32.keybd_event(VK_V, 0, 0, 0)
        user32.keybd_event(VK_V, 0, KEYEVENTF_KEYUP, 0)
        user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.16)

        sent = uia.invoke_send(hwnd)
        if not sent.get("ok"):
            user32.keybd_event(VK_RETURN, 0, 0, 0)
            user32.keybd_event(VK_RETURN, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.16)
        return True, f"已自动投递至 Antigravity 对话「{target_title or '当前对话'}」"
    except Exception as exc:
        return False, f"Antigravity 自动投递失败：{exc}"
    finally:
        try:
            _win32_set_clipboard_text(prev_text)
        except Exception:
            pass


class AntigravitySendWorker(QThread):
    """Runs Antigravity UIA conversation selection + paste/send OFF the Qt main thread
    so SetParent + UIA WM_GETOBJECT can NEVER deadlock NexusDesk!"""

    send_finished = Signal(bool, str)

    def __init__(
        self,
        hwnd: int,
        text: str,
        *,
        target_title: str = "",
        bridge: AntigravityUiaBridge | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.hwnd = int(hwnd)
        self.text = text
        self.target_title = target_title
        self.bridge = bridge or _SHARED_AGY_BRIDGE

    def run(self) -> None:
        try:
            ok, msg = send_text_to_antigravity_window(
                self.hwnd, self.text, target_title=self.target_title, bridge=self.bridge
            )
            self.send_finished.emit(bool(ok), str(msg))
        except Exception as exc:
            self.send_finished.emit(False, f"Antigravity 投递线程异常：{exc}")
