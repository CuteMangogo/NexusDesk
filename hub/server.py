"""Local HTTP + SSE server for NexusDesk Hub.

Can run embedded in a background thread inside the PySide6 desktop app
or standalone via `python -m hub.server`.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import threading
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import DEFAULT_HOST, DEFAULT_PORT, __version__
from .broker import HubBroker
from .store import OPERATOR_ID, HubStore, canonical_dm_group_id, now_ms


class _NexusHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address: tuple[str, int], broker: HubBroker) -> None:
        self.broker = broker
        super().__init__(server_address, _NexusRequestHandler)


class _NexusRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
        # Keep stdout/stderr clean unless NEXUS_DEBUG_HTTP=1
        if os.environ.get("NEXUS_DEBUG_HTTP") == "1":
            super().log_message(format, *args)

    @property
    def broker(self) -> HubBroker:
        return self.server.broker  # type: ignore[attr-defined]

    def _send_json(self, status: int, data: dict[str, Any]) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        raw_len = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_len)
        except ValueError:
            raise ValueError("Invalid Content-Length")
        if length <= 0:
            return {}
        if length > 2 * 1024 * 1024:
            raise ValueError("Request body too large")
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    def _parsed(self) -> tuple[str, dict[str, list[str]]]:
        u = urllib.parse.urlsplit(self.path)
        return u.path.rstrip("/") or "/", urllib.parse.parse_qs(u.query)

    def _q(self, query: dict[str, list[str]], key: str, default: str = "") -> str:
        vals = query.get(key)
        return vals[0] if vals else default

    # ── GET ──────────────────────────────────────────────────────────────────

    def do_GET(self) -> None:  # noqa: N802
        path, query = self._parsed()
        try:
            if path == "/api/health":
                st = self.broker.store.stats()
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "version": __version__,
                        "data_dir": str(self.broker.store.data_dir),
                        "dsh_connected": self.broker.dsh_connected,
                        "agy_connected": self.broker.agy_connected,
                        "desktop_connected": self.broker.desktop_connected,
                        **st,
                    },
                )
                return

            if path == "/api/state":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "members": self.broker.store.list_members(include_operator=True),
                        "groups": self.broker.store.list_groups(),
                        "dsh_connected": self.broker.dsh_connected,
                        "agy_connected": self.broker.agy_connected,
                        "desktop_connected": self.broker.desktop_connected,
                        "server_time_ms": now_ms(),
                    },
                )
                return

            if path == "/api/members":
                self._send_json(
                    HTTPStatus.OK,
                    {"ok": True, "members": self.broker.store.list_members(include_operator=True)},
                )
                return

            if path == "/api/groups":
                self._send_json(
                    HTTPStatus.OK,
                    {"ok": True, "groups": self.broker.store.list_groups()},
                )
                return

            if path == "/api/dsh/deliver-poll":
                timeout = float(self._q(query, "timeout", "25"))
                deliveries = self.broker.poll_dsh_deliveries(timeout=timeout)
                self._send_json(HTTPStatus.OK, {"ok": True, "deliveries": deliveries})
                return

            if path == "/api/desktop/deliver-poll":
                timeout = float(self._q(query, "timeout", "0.2"))
                raw_kinds = self._q(query, "kinds", "gemini,antigravity")
                kinds = tuple(k.strip().lower() for k in raw_kinds.split(",") if k.strip())
                deliveries = self.broker.poll_desktop_deliveries(kinds=kinds, timeout=timeout)
                self._send_json(HTTPStatus.OK, {"ok": True, "deliveries": deliveries})
                return

            if path == "/api/watch":
                member_id = urllib.parse.unquote(self._q(query, "member_id", ""))
                timeout = float(self._q(query, "timeout", "30"))
                result = self.broker.watch_member(member_id, timeout=timeout)
                self._send_json(HTTPStatus.OK, result)
                return

            if path == "/api/inbox":
                member_id = urllib.parse.unquote(self._q(query, "member_id", ""))
                mark_read = self._q(query, "mark_read", "1") not in ("0", "false", "False")
                result = self.broker.get_inbox(member_id, mark_read=mark_read)
                self._send_json(HTTPStatus.OK, result)
                return

            if path == "/api/messages/search":
                q_str = urllib.parse.unquote(self._q(query, "q", ""))
                viewer_id = urllib.parse.unquote(self._q(query, "viewer_id", OPERATOR_ID))
                gid = urllib.parse.unquote(self._q(query, "group_id", "")) or None
                limit = int(self._q(query, "limit", "40"))
                msgs = self.broker.store.search_messages(q_str, viewer_id=viewer_id, group_id=gid, limit=limit)
                self._send_json(HTTPStatus.OK, {"ok": True, "query": q_str, "messages": msgs})
                return

            if path == "/api/events":
                self._handle_sse()
                return

            # /api/groups/<group_id>/messages
            parts = [urllib.parse.unquote(p) for p in path.strip("/").split("/")]
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "groups" and parts[3] == "messages":
                group_ref = parts[2]
                group = self.broker.store.resolve_group(group_ref)
                if group is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"找不到群聊：{group_ref}"})
                    return
                viewer_id = urllib.parse.unquote(self._q(query, "viewer_id", OPERATOR_ID))
                limit = int(self._q(query, "limit", "200"))
                msgs = self.broker.store.list_messages(group["id"], viewer_id=viewer_id, limit=limit)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "group_id": group["id"],
                        "group_name": group["name"],
                        "viewer_id": viewer_id,
                        "messages": msgs,
                    },
                )
                return

            # /api/direct/<member_a>/<member_b>/messages
            if len(parts) == 5 and parts[0] == "api" and parts[1] == "direct" and parts[4] == "messages":
                ma = self.broker.store.get_member(parts[2])
                mb = self.broker.store.get_member(parts[3])
                if ma is None or mb is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "私聊成员不存在"})
                    return
                dm_id = canonical_dm_group_id(ma["id"], mb["id"])
                viewer_id = urllib.parse.unquote(self._q(query, "viewer_id", OPERATOR_ID))
                limit = int(self._q(query, "limit", "200"))
                msgs = self.broker.store.list_messages(dm_id, viewer_id=viewer_id, limit=limit)
                self._send_json(
                    HTTPStatus.OK,
                    {"ok": True, "group_id": dm_id, "viewer_id": viewer_id, "messages": msgs},
                )
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Not found: {path}"})
        except KeyError as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": str(exc).strip("'")})
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
        except Exception as exc:  # pragma: no cover - defensive
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})

    def _handle_sse(self) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        q = self.broker.subscribe_events()
        try:
            hello = json.dumps({"type": "connected", "data": {"server_time_ms": now_ms()}})
            self.wfile.write(f"data: {hello}\n\n".encode("utf-8"))
            self.wfile.flush()
            while True:
                try:
                    ev = q.get(timeout=2.0)
                    if ev.get("type") == "shutdown":
                        break
                    line = json.dumps(ev, ensure_ascii=False)
                    self.wfile.write(f"data: {line}\n\n".encode("utf-8"))
                    self.wfile.flush()
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
        finally:
            self.broker.unsubscribe_events(q)

    # ── POST / PATCH / DELETE ────────────────────────────────────────────────

    def do_POST(self) -> None:  # noqa: N802
        path, _ = self._parsed()
        try:
            body = self._read_json()

            if path == "/api/members/register":
                member = self.broker.register_member(body)
                self._send_json(HTTPStatus.OK, {"ok": True, "member": member})
                return

            if path == "/api/dsh/sync":
                sessions = body.get("sessions", [])
                if not isinstance(sessions, list):
                    raise ValueError("sessions must be a list")
                members = self.broker.sync_dsh_sessions(sessions)
                self._send_json(HTTPStatus.OK, {"ok": True, "members": members})
                return

            if path == "/api/antigravity/sync":
                sessions = body.get("sessions", [])
                if not isinstance(sessions, list):
                    raise ValueError("sessions must be a list")
                members = self.broker.sync_antigravity_sessions(sessions)
                self._send_json(HTTPStatus.OK, {"ok": True, "members": members})
                return

            if path == "/api/gemini/sync":
                sessions = body.get("sessions", [])
                if not isinstance(sessions, list):
                    raise ValueError("sessions must be a list")
                members = self.broker.sync_gemini_sessions(sessions)
                self._send_json(HTTPStatus.OK, {"ok": True, "members": members})
                return

            if path == "/api/discovery/refresh":
                counts = self.broker.run_local_discovery(
                    gemini_title=str(body.get("gemini_title", "")),
                    gemini_running=bool(body.get("gemini_running", False)),
                )
                self._send_json(HTTPStatus.OK, {"ok": True, "counts": counts})
                return

            if path == "/api/dsh/deliver-ack":
                res = self.broker.ack_dsh_delivery(
                    delivery_id=str(body.get("delivery_id", "")),
                    status=str(body.get("status", "delivered")),
                    error=str(body.get("error", "")),
                )
                self._send_json(HTTPStatus.OK, {"ok": True, "result": res})
                return

            if path == "/api/desktop/deliver-ack":
                res = self.broker.ack_desktop_delivery(
                    delivery_id=str(body.get("delivery_id", "")),
                    status=str(body.get("status", "delivered")),
                    error=str(body.get("error", "")),
                )
                self._send_json(HTTPStatus.OK, {"ok": True, "result": res})
                return

            if path == "/api/groups":
                group = self.broker.create_group(body)
                self._send_json(HTTPStatus.OK, {"ok": True, "group": group})
                return

            if path == "/api/messages":
                msg = self.broker.send_message(body)
                self._send_json(HTTPStatus.OK, {"ok": True, "message": msg})
                return

            parts = [urllib.parse.unquote(p) for p in path.strip("/").split("/")]
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "members" and parts[3] == "rename":
                member = self.broker.rename_member(parts[2], body.get("title", ""))
                self._send_json(HTTPStatus.OK, {"ok": True, "member": member})
                return
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "members" and parts[3] == "nickname":
                member = self.broker.set_member_nickname(parts[2], body.get("nickname", ""))
                self._send_json(HTTPStatus.OK, {"ok": True, "member": member})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Not found: {path}"})
        except KeyError as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": str(exc).strip("'")})
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
        except Exception as exc:  # pragma: no cover - defensive
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})

    def do_PATCH(self) -> None:  # noqa: N802
        path, _ = self._parsed()
        try:
            body = self._read_json()
            parts = [urllib.parse.unquote(p) for p in path.strip("/").split("/")]
            if len(parts) == 3 and parts[0] == "api" and parts[1] == "groups":
                group = self.broker.update_group(parts[2], body)
                self._send_json(HTTPStatus.OK, {"ok": True, "group": group})
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Not found: {path}"})
        except KeyError as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": str(exc).strip("'")})
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
        except Exception as exc:  # pragma: no cover - defensive
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})

    def do_DELETE(self) -> None:  # noqa: N802
        path, _ = self._parsed()
        try:
            parts = [urllib.parse.unquote(p) for p in path.strip("/").split("/")]
            if len(parts) == 3 and parts[0] == "api" and parts[1] == "groups":
                deleted = self.broker.delete_group(parts[2])
                if not deleted:
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "群聊不存在"})
                    return
                self._send_json(HTTPStatus.OK, {"ok": True})
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Not found: {path}"})
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
        except Exception as exc:  # pragma: no cover - defensive
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})


class NexusHubServer:
    """Embeddable or standalone NexusDesk Hub HTTP/SSE server."""

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        data_dir: str | Path | None = None,
        enable_local_discovery: bool = False,
    ) -> None:
        self.host = host
        self.port = port
        self.store = HubStore(data_dir=data_dir)
        self.broker = HubBroker(self.store)
        self.enable_local_discovery = enable_local_discovery
        self._httpd: _NexusHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._disc_thread: threading.Thread | None = None

    def _start_discovery_loop(self) -> None:
        if not self.enable_local_discovery or self._disc_thread is not None:
            return
        self.store.purge_legacy_garbage_dsh_members()
        self.broker.run_local_discovery()

        def _loop() -> None:
            import time

            while not self.broker._shutdown.is_set():
                for _ in range(200):
                    if self.broker._shutdown.is_set():
                        return
                    time.sleep(0.1)
                try:
                    self.broker.run_local_discovery()
                except Exception:
                    pass

        self._disc_thread = threading.Thread(target=_loop, name="nexus-local-discovery", daemon=True)
        self._disc_thread.start()

    @property
    def bound_port(self) -> int:
        if self._httpd is None:
            return self.port
        return int(self._httpd.server_address[1])

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.bound_port}"

    def start_in_thread(self) -> int:
        if self._httpd is not None:
            return self.bound_port
        self._start_discovery_loop()
        self._httpd = _NexusHTTPServer((self.host, self.port), self.broker)
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            kwargs={"poll_interval": 0.25},
            name="nexus-hub-http",
            daemon=True,
        )
        self._thread.start()
        return self.bound_port

    def serve_forever(self) -> None:
        self._start_discovery_loop()
        self._httpd = _NexusHTTPServer((self.host, self.port), self.broker)
        try:
            self._httpd.serve_forever(poll_interval=0.25)
        finally:
            self.stop()

    def stop(self) -> None:
        self.broker.shutdown()
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None
        self.store.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="NexusDesk Local Message Hub Server")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--data-dir", default=None)
    args = parser.parse_args()

    srv = NexusHubServer(host=args.host, port=args.port, data_dir=args.data_dir)
    print(f"[NexusDesk Hub] listening on http://{args.host}:{args.port} (data: {srv.store.data_dir})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[NexusDesk Hub] shutting down...", flush=True)
        srv.stop()


if __name__ == "__main__":
    main()
