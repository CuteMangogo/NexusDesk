"""Autonomous Silent-Helper UI Automation bridge for Google Gemini desktop app (Gemini.exe).

Capabilities:
  1. Persistent fast Windows UI Automation worker (gemini_uia_worker.ps1, ~30-60ms/query, zero console).
  2. Precise prompt focusing via UIA Edit control ("为 Gemini 输入提示" / "Enter a prompt") + fallback.
  3. Supports BOTH continuing the active chat (`new_chat=False`) and opening a new chat (`new_chat=True`).
  4. Triple-Lock Deterministic Completion Watcher (`GeminiAutoReplyWorker`):
       - NEVER misfires during long silent Thinking phases (0 output chars for minutes)!
       - Waits until ALL THREE locks hold for 2 consecutive polls:
           Lock 1: No Stop/停止回答 button visible
           Lock 2: No active 正在思考 / Thinking / Generating indicator
           Lock 3: Response-complete footer toolbar (好评/Good response or response Copy,
                   excluding mid-stream code-block copy buttons) count increased from N -> N+1
       - Invokes the new turn's response Copy button via UIA InvokePattern (zero mouse hijack),
         reads exact formatted Markdown, restores user's previous clipboard, and emits `reply_ready`
         so NexusDesk returns the answer directly to the original requester (#D* / #A* / #0).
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

IS_WINDOWS = os.name == "nt"

VK_CONTROL = 0x11
VK_SHIFT = 0x10
VK_O = 0x4F
VK_V = 0x56
VK_RETURN = 0x0D
KEYEVENTF_KEYUP = 0x0002
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
GA_ROOT = 2
WM_ACTIVATE = 0x0006
WM_NCACTIVATE = 0x0086
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
CREATE_NO_WINDOW = 0x08000000


def _win32_get_clipboard_text() -> str:
    if not IS_WINDOWS:
        return ""
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.OpenClipboard.argtypes = [wt.HWND]
    user32.OpenClipboard.restype = wt.BOOL
    user32.GetClipboardData.argtypes = [wt.UINT]
    user32.GetClipboardData.restype = wt.HANDLE
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wt.BOOL
    kernel32.GlobalLock.argtypes = [wt.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wt.HGLOBAL]
    kernel32.GlobalUnlock.restype = wt.BOOL

    for _ in range(5):
        if user32.OpenClipboard(0):
            try:
                h = user32.GetClipboardData(CF_UNICODETEXT)
                if not h:
                    return ""
                ptr = kernel32.GlobalLock(h)
                if not ptr:
                    return ""
                try:
                    return ctypes.wstring_at(ptr)
                finally:
                    kernel32.GlobalUnlock(h)
            finally:
                user32.CloseClipboard()
        time.sleep(0.03)
    return ""


def _win32_set_clipboard_text(text: str) -> bool:
    if not IS_WINDOWS:
        return False
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.OpenClipboard.argtypes = [wt.HWND]
    user32.OpenClipboard.restype = wt.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wt.BOOL
    user32.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
    user32.SetClipboardData.restype = wt.HANDLE
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wt.BOOL
    kernel32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wt.HGLOBAL
    kernel32.GlobalLock.argtypes = [wt.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wt.HGLOBAL]
    kernel32.GlobalUnlock.restype = wt.BOOL

    data = (text or "").encode("utf-16-le") + b"\x00\x00"
    for _ in range(5):
        if user32.OpenClipboard(0):
            try:
                user32.EmptyClipboard()
                h = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
                if not h:
                    return False
                ptr = kernel32.GlobalLock(h)
                if not ptr:
                    return False
                try:
                    ctypes.memmove(ptr, data, len(data))
                finally:
                    kernel32.GlobalUnlock(h)
                user32.SetClipboardData(CF_UNICODETEXT, h)
                return True
            finally:
                user32.CloseClipboard()
        time.sleep(0.03)
    return False


class GeminiUiaBridge:
    """Thread-safe persistent PowerShell Windows UI Automation bridge for Gemini.exe."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._script = Path(__file__).resolve().parent / "gemini_uia_worker.ps1"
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

    def call(self, cmd: str, hwnd: int = 0, timeout: float = 12.0) -> dict[str, Any]:
        if not IS_WINDOWS:
            return {"ok": False, "error": "windows_only"}
        with self._lock:
            if not self._ensure_started() or self._proc is None or self._proc.stdin is None or self._proc.stdout is None:
                return {"ok": False, "error": "worker_start_failed"}
            proc = self._proc
            try:
                payload = json.dumps({"cmd": cmd, "hwnd": int(hwnd)}, ensure_ascii=False)
                proc.stdin.write(payload + "\n")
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

    def snapshot(self, hwnd: int) -> dict[str, Any]:
        return self.call("snapshot", hwnd)

    def focus_prompt(self, hwnd: int) -> dict[str, Any]:
        return self.call("focus_prompt", hwnd)

    def invoke_send(self, hwnd: int) -> dict[str, Any]:
        return self.call("invoke_send", hwnd)

    def new_chat(self, hwnd: int) -> dict[str, Any]:
        return self.call("new_chat", hwnd)

    def invoke_last_copy(self, hwnd: int) -> dict[str, Any]:
        return self.call("invoke_last_copy", hwnd)

    def extract_last_text(self, hwnd: int) -> dict[str, Any]:
        return self.call("extract_last_text", hwnd)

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


_SHARED_BRIDGE = GeminiUiaBridge()


def get_shared_uia_bridge() -> GeminiUiaBridge:
    return _SHARED_BRIDGE


def send_text_to_gemini_window(
    hwnd: int,
    text: str,
    new_chat: bool = False,
    bridge: GeminiUiaBridge | None = None,
) -> tuple[bool, str]:
    """Focus Gemini.exe prompt via UIA, optionally open a new chat, paste `text`, send, and restore clipboard."""
    if not IS_WINDOWS:
        return False, "仅支持 Windows 系统"
    user32 = ctypes.windll.user32
    if not hwnd or not user32.IsWindow(hwnd):
        return False, "未绑定运行中的 Gemini 窗口"

    rect = wt.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return False, "无法获取 Gemini 窗口位置"
    w = rect.right - rect.left
    h = rect.bottom - rect.top
    if w < 260 or h < 220:
        return False, "Gemini 窗口尺寸异常"

    uia = bridge or _SHARED_BRIDGE
    prev_text = _win32_get_clipboard_text()
    try:
        # NOTE: Must be safe to execute from a background QThread while Qt's main thread
        # keeps pumping Win32 messages (avoid synchronous cross-thread ShowWindow/SetFocus!).
        user32.PostMessageW(hwnd, WM_NCACTIVATE, 1, 0)
        user32.PostMessageW(hwnd, WM_ACTIVATE, 1, 0)
        time.sleep(0.12)

        if new_chat:
            nc = uia.new_chat(hwnd)
            if not nc.get("ok"):
                # Fallback: Ctrl+Shift+O triggers "New Chat" in Google Gemini
                user32.keybd_event(VK_CONTROL, 0, 0, 0)
                user32.keybd_event(VK_SHIFT, 0, 0, 0)
                user32.keybd_event(VK_O, 0, 0, 0)
                user32.keybd_event(VK_O, 0, KEYEVENTF_KEYUP, 0)
                user32.keybd_event(VK_SHIFT, 0, KEYEVENTF_KEYUP, 0)
                user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)
            time.sleep(0.50)

        # Prefer exact UIA Edit ("为 Gemini 输入提示") bounding rect and click it so Chromium
        # natively takes focus without blocking the host UI thread.
        fp = uia.focus_prompt(hwnd)
        click_rect = fp.get("rect") if isinstance(fp, dict) else None
        if isinstance(click_rect, dict) and click_rect.get("w", 0) > 20 and click_rect.get("h", 0) > 10:
            click_x = int(click_rect["x"] + click_rect["w"] * 0.5)
            click_y = int(click_rect["y"] + click_rect["h"] * 0.5)
        else:
            click_x = rect.left + int(w * 0.50)
            click_y = rect.bottom - min(96, max(54, int(h * 0.11)))

        user32.SetCursorPos(click_x, click_y)
        user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        time.sleep(0.10)

        _win32_set_clipboard_text(text)
        time.sleep(0.06)

        user32.keybd_event(VK_CONTROL, 0, 0, 0)
        user32.keybd_event(VK_V, 0, 0, 0)
        user32.keybd_event(VK_V, 0, KEYEVENTF_KEYUP, 0)
        user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.14)

        sent = uia.invoke_send(hwnd)
        if not sent.get("ok"):
            user32.keybd_event(VK_RETURN, 0, 0, 0)
            user32.keybd_event(VK_RETURN, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.15)
        return True, "已自动发送至 Gemini 桌面窗口"
    except Exception as exc:
        return False, f"自动发送失败：{exc}"
    finally:
        try:
            _win32_set_clipboard_text(prev_text)
        except Exception:
            pass


class GeminiSendWorker(QThread):
    """Runs Gemini baseline snapshot + UIA paste/send OFF the Qt main thread to prevent
    cross-process SetParent + UIA WM_GETOBJECT deadlocks (AppHang)."""

    send_finished = Signal(bool, str, dict)

    def __init__(
        self,
        hwnd: int,
        text: str,
        *,
        new_chat: bool = False,
        bridge: GeminiUiaBridge | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.hwnd = int(hwnd)
        self.text = text
        self.new_chat = bool(new_chat)
        self.bridge = bridge or _SHARED_BRIDGE

    def run(self) -> None:
        try:
            baseline = self.bridge.snapshot(self.hwnd)
            ok, msg = send_text_to_gemini_window(
                self.hwnd, self.text, new_chat=self.new_chat, bridge=self.bridge
            )
            self.send_finished.emit(bool(ok), str(msg), baseline if isinstance(baseline, dict) else {})
        except Exception as exc:
            self.send_finished.emit(False, f"Gemini 发送线程异常：{exc}", {})


class GeminiAutoReplyWorker(QThread):
    """Triple-Lock Deterministic Watcher: waits for Gemini to finish thinking & generating,
    then extracts full Markdown via UIA InvokePattern Copy and emits `reply_ready`."""

    status_changed = Signal(str)
    reply_ready = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        hwnd: int,
        job: dict[str, Any],
        baseline: dict[str, Any],
        *,
        new_chat: bool = False,
        timeout_sec: float = 600.0,
        poll_interval_sec: float = 1.2,
        bridge: GeminiUiaBridge | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.hwnd = int(hwnd)
        self.job = dict(job)
        self.baseline = dict(baseline)
        self.new_chat = bool(new_chat)
        self.timeout_sec = float(timeout_sec)
        self.poll_interval_sec = float(poll_interval_sec)
        self.bridge = bridge or _SHARED_BRIDGE
        self._stop = False

    def cancel(self) -> None:
        self._stop = True

    def _extract_reply_markdown(self) -> str:
        prev_cb = _win32_get_clipboard_text()
        sentinel = f"__NEXUS_GEM_SENTINEL_{time.time_ns()}__"
        try:
            _win32_set_clipboard_text(sentinel)
            res = self.bridge.invoke_last_copy(self.hwnd)
            if res.get("ok"):
                for _ in range(10):
                    time.sleep(0.08)
                    val = _win32_get_clipboard_text()
                    if val and val != sentinel:
                        return val.strip()
        finally:
            try:
                _win32_set_clipboard_text(prev_cb)
            except Exception:
                pass

        # Fallback: direct UIA text read
        fb = self.bridge.extract_last_text(self.hwnd)
        if fb.get("ok") and fb.get("text"):
            return str(fb["text"]).strip()
        return ""

    def run(self) -> None:
        if not IS_WINDOWS:
            self.failed.emit("仅支持 Windows 平台自动回传")
            return

        orig_sender = str(self.job.get("sender_id") or "#0")
        base_fb = 0 if self.new_chat else int(self.baseline.get("feedback_count") or 0)
        base_cp = 0 if self.new_chat else int(self.baseline.get("copy_response_count") or 0)

        self.status_changed.emit(f"Gemini 小助手处理中… 完成后自动回传给 {orig_sender}")
        start_ts = time.monotonic()
        saw_busy = False
        consecutive_done = 0

        while not self._stop:
            elapsed = time.monotonic() - start_ts
            if elapsed > self.timeout_sec:
                self.failed.emit("等待 Gemini 回答超时（10 分钟）")
                return

            if not ctypes.windll.user32.IsWindow(self.hwnd):
                self.failed.emit("Gemini 窗口已关闭")
                return

            snap = self.bridge.snapshot(self.hwnd)
            if not snap.get("ok"):
                time.sleep(self.poll_interval_sec)
                continue

            has_stop = bool(snap.get("has_stop_button"))
            has_think = bool(snap.get("has_thinking_indicator"))
            cur_fb = int(snap.get("feedback_count") or 0)
            cur_cp = int(snap.get("copy_response_count") or 0)

            if has_stop or has_think:
                saw_busy = True
                consecutive_done = 0
                phase = "思考中" if has_think else "输出中"
                self.status_changed.emit(
                    f"Gemini 小助手{phase}（{int(elapsed)}s）… 完成后自动回传给 {orig_sender}"
                )
                time.sleep(self.poll_interval_sec)
                continue

            # Triple-Lock completion check:
            # Lock 1: No Stop button; Lock 2: No Thinking/Generating indicator;
            # Lock 3: New turn's post-completion toolbar (Good response / response Copy) appeared!
            toolbar_appeared = (
                (cur_fb >= 1 or cur_cp >= 1) if self.new_chat else (cur_fb > base_fb or cur_cp > base_cp)
            )
            ready_window = saw_busy or elapsed >= 3.0

            if ready_window and toolbar_appeared:
                consecutive_done += 1
                if consecutive_done >= 2:
                    self.status_changed.emit(f"Gemini 已完成，正在回传结果给 {orig_sender}…")
                    reply_text = self._extract_reply_markdown()
                    if not reply_text:
                        self.failed.emit("Gemini 已完成，但未能提取到回复正文")
                        return
                    out = dict(self.job)
                    out["reply_text"] = reply_text
                    self.reply_ready.emit(out)
                    return
            else:
                consecutive_done = 0

            time.sleep(self.poll_interval_sec)
