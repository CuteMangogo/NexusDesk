"""Background Qt HTTP + SSE client for NexusDesk Desktop UI."""

from __future__ import annotations

import http.client
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from PySide6.QtCore import QObject, QThread, Signal


class HubHttpClient:
    """Thread-safe HTTP/1.1 Keep-Alive JSON client targeting the local NexusDesk Hub.

    Reuses a persistent localhost socket per thread (eliminating TCP TIME_WAIT churn and
    dropping typical local RPC latency below 0.5ms) with transparent reconnect on reset.
    """

    def __init__(self, base_url: str = "http://127.0.0.1:19840") -> None:
        self.base_url = base_url.rstrip("/")
        parsed = urllib.parse.urlsplit(self.base_url)
        self._host = parsed.hostname or "127.0.0.1"
        self._port = parsed.port or (443 if parsed.scheme == "https" else 80)
        self._tls = parsed.scheme == "https"
        self._local = threading.local()

    def _get_conn(self, timeout: float) -> http.client.HTTPConnection:
        conn: http.client.HTTPConnection | None = getattr(self._local, "conn", None)
        if conn is not None:
            conn.timeout = timeout
            if conn.sock is not None:
                try:
                    conn.sock.settimeout(timeout)
                except OSError:
                    self._close_conn()
                    conn = None
        if conn is None:
            cls = http.client.HTTPSConnection if self._tls else http.client.HTTPConnection
            conn = cls(self._host, self._port, timeout=timeout)
            self._local.conn = conn
        return conn

    def _close_conn(self) -> None:
        conn: http.client.HTTPConnection | None = getattr(self._local, "conn", None)
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
            self._local.conn = None

    def _req(self, method: str, path: str, body: dict[str, Any] | None = None, timeout: float = 6.0) -> dict[str, Any]:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        headers = {"Connection": "keep-alive"}
        if data is not None:
            headers["Content-Type"] = "application/json"
            headers["Content-Length"] = str(len(data))

        last_err: Exception | None = None
        for attempt in range(2):
            conn = self._get_conn(timeout)
            try:
                conn.request(method, path, body=data, headers=headers)
                resp = conn.getresponse()
                raw = resp.read().decode("utf-8", errors="replace")
                if resp.status >= 400:
                    try:
                        parsed = json.loads(raw)
                        raise RuntimeError(parsed.get("error") or f"HTTP {resp.status}")
                    except json.JSONDecodeError:
                        raise RuntimeError(f"HTTP {resp.status}: {raw[:200]}")
                return json.loads(raw) if raw else {}
            except (
                http.client.RemoteDisconnected,
                http.client.CannotSendRequest,
                http.client.ResponseNotReady,
                http.client.BadStatusLine,
                ConnectionResetError,
                ConnectionAbortedError,
                BrokenPipeError,
                OSError,
            ) as exc:
                self._close_conn()
                last_err = exc
                if attempt == 0:
                    continue
                raise
        raise last_err or RuntimeError("HTTP request failed")

    def health(self) -> dict[str, Any]:
        return self._req("GET", "/api/health", timeout=2.0)

    def get_state(self) -> dict[str, Any]:
        return self._req("GET", "/api/state")

    def get_group_messages(self, group_id: str, viewer_id: str = "#0", limit: int = 200) -> list[dict[str, Any]]:
        q = urllib.parse.urlencode({"viewer_id": viewer_id, "limit": str(limit)})
        res = self._req("GET", f"/api/groups/{urllib.parse.quote(group_id, safe='')}/messages?{q}")
        return res.get("messages", [])

    def get_direct_messages(self, member_a: str, member_b: str, viewer_id: str = "#0", limit: int = 200) -> list[dict[str, Any]]:
        q = urllib.parse.urlencode({"viewer_id": viewer_id, "limit": str(limit)})
        a = urllib.parse.quote(member_a, safe="")
        b = urllib.parse.quote(member_b, safe="")
        res = self._req("GET", f"/api/direct/{a}/{b}/messages?{q}")
        return res.get("messages", [])

    def send_message(
        self,
        *,
        sender_id: str = "#0",
        content: str,
        group_id: str | None = None,
        to: str | None = None,
        visible_to: list[str] | None = None,
        exclude: list[str] | None = None,
        wake: bool = True,
        new_chat: bool = False,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "sender_id": sender_id,
            "content": content,
            "wake": wake,
            "new_chat": new_chat,
        }
        if group_id is not None:
            payload["group_id"] = group_id
        if to is not None:
            payload["to"] = to
        if visible_to is not None:
            payload["visible_to"] = visible_to
        if exclude is not None:
            payload["exclude"] = exclude
        return self._req("POST", "/api/messages", payload)

    def create_group(self, name: str, member_ids: list[str], announcement: str = "") -> dict[str, Any]:
        return self._req(
            "POST",
            "/api/groups",
            {"name": name, "member_ids": member_ids, "announcement": announcement, "created_by": "#0"},
        )

    def update_group(
        self,
        group_id: str,
        *,
        name: str | None = None,
        member_ids: list[str] | None = None,
        announcement: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {}
        if name is not None:
            body["name"] = name
        if member_ids is not None:
            body["member_ids"] = member_ids
        if announcement is not None:
            body["announcement"] = announcement
        return self._req("PATCH", f"/api/groups/{urllib.parse.quote(group_id, safe='')}", body)

    def delete_group(self, group_id: str) -> dict[str, Any]:
        return self._req("DELETE", f"/api/groups/{urllib.parse.quote(group_id, safe='')}")

    def register_member(
        self,
        kind: str,
        external_id: str,
        title: str,
        workspace: str = "",
    ) -> dict[str, Any]:
        return self._req(
            "POST",
            "/api/members/register",
            {"kind": kind, "external_id": external_id, "title": title, "workspace": workspace},
        )

    def set_member_nickname(self, member_id: str, nickname: str) -> dict[str, Any]:
        return self._req(
            "POST",
            f"/api/members/{urllib.parse.quote(member_id, safe='')}/nickname",
            {"nickname": nickname},
        )

    def ack_delivery(self, delivery_id: str, status: str, error: str = "") -> dict[str, Any]:
        return self._req(
            "POST",
            "/api/desktop/deliver-ack",
            {"delivery_id": delivery_id, "status": status, "error": error},
        )

    def poll_desktop_deliveries(
        self, kinds: str = "gemini,antigravity", timeout: float = 0.1
    ) -> list[dict[str, Any]]:
        q = urllib.parse.urlencode({"kinds": kinds, "timeout": str(timeout)})
        res = self._req("GET", f"/api/desktop/deliver-poll?{q}", timeout=max(3.0, timeout + 2.0))
        return res.get("deliveries", [])

    def search_messages(
        self, query: str, *, viewer_id: str = "#0", group_id: str | None = None, limit: int = 40
    ) -> list[dict[str, Any]]:
        params: dict[str, str] = {"q": query, "viewer_id": viewer_id, "limit": str(limit)}
        if group_id:
            params["group_id"] = group_id
        q = urllib.parse.urlencode(params)
        res = self._req("GET", f"/api/messages/search?{q}")
        return res.get("messages", [])

    def refresh_discovery(self, gemini_title: str = "", gemini_running: bool = False) -> dict[str, Any]:
        return self._req(
            "POST",
            "/api/discovery/refresh",
            {"gemini_title": gemini_title, "gemini_running": gemini_running},
        )


class HubEventThread(QThread):
    """Subscribes to Hub SSE `/api/events` and forwards events onto Qt's main thread."""

    event_received = Signal(str, dict)
    connection_changed = Signal(bool)

    def __init__(self, base_url: str = "http://127.0.0.1:19840", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.base_url = base_url.rstrip("/")
        self._stop_flag = False
        self._active_resp: Any = None

    def stop(self) -> None:
        self._stop_flag = True
        try:
            resp = self._active_resp
            if resp is not None:
                raw_sock = getattr(getattr(resp, "fp", None), "raw", None)
                sock = getattr(raw_sock, "_sock", None)
                if sock is not None:
                    sock.close()
                resp.close()
        except Exception:
            pass

    def run(self) -> None:
        while not self._stop_flag:
            try:
                req = urllib.request.Request(f"{self.base_url}/api/events")
                with urllib.request.urlopen(req, timeout=25.0) as resp:
                    self._active_resp = resp
                    self.connection_changed.emit(True)
                    while not self._stop_flag:
                        raw = resp.readline()
                        if not raw:
                            break
                        line = raw.decode("utf-8", errors="replace").strip()
                        if not line or line.startswith(":"):
                            continue
                        if line.startswith("data: "):
                            try:
                                ev = json.loads(line[6:])
                                self.event_received.emit(
                                    str(ev.get("type", "")),
                                    ev.get("data", {}) if isinstance(ev.get("data"), dict) else {},
                                )
                            except json.JSONDecodeError:
                                pass
            except Exception:
                self.connection_changed.emit(False)
                if not self._stop_flag:
                    for _ in range(15):
                        if self._stop_flag:
                            break
                        time.sleep(0.1)
            finally:
                self._active_resp = None
