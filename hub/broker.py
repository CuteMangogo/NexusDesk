"""Message routing, selective-visibility enforcement, long-poll waiters, and SSE pubsub."""

from __future__ import annotations

import queue
import threading
import time
from typing import Any

from .store import (
    DEFAULT_GROUP_ID,
    MAX_MESSAGE_BYTES,
    OPERATOR_ID,
    HubStore,
    canonical_dm_group_id,
    now_ms,
)


class HubBroker:
    """Coordinates selective routing, DSH/AGY wakeups, and real-time SSE events."""

    def __init__(self, store: HubStore) -> None:
        self.store = store
        self._shutdown = threading.Event()

        # DSH plugin connection & delivery waiter
        self._dsh_cond = threading.Condition()
        self._dsh_last_contact_ms: int = 0
        self._agy_last_contact_ms: int = 0
        self._desktop_cond = threading.Condition()
        self._desktop_last_contact_ms: int = 0

        # Per-Antigravity-member watch waiters (strictly isolated per member_id)
        self._watch_lock = threading.Lock()
        self._member_conds: dict[str, threading.Condition] = {}
        self._watcher_counts: dict[str, int] = {}

        # SSE subscribers for desktop UI
        self._sse_lock = threading.Lock()
        self._sse_queues: set[queue.Queue[dict[str, Any]]] = set()

    def shutdown(self) -> None:
        self._shutdown.set()
        with self._dsh_cond:
            self._dsh_cond.notify_all()
        with self._desktop_cond:
            self._desktop_cond.notify_all()
        with self._watch_lock:
            for cond in self._member_conds.values():
                with cond:
                    cond.notify_all()
        with self._sse_lock:
            for q in list(self._sse_queues):
                try:
                    q.put_nowait({"type": "shutdown", "data": {}})
                except queue.Full:
                    pass

    @property
    def dsh_connected(self) -> bool:
        return (now_ms() - self._dsh_last_contact_ms) < 40_000

    @property
    def agy_connected(self) -> bool:
        return (now_ms() - self._agy_last_contact_ms) < 40_000

    @property
    def desktop_connected(self) -> bool:
        return (now_ms() - self._desktop_last_contact_ms) < 40_000

    # ── SSE PubSub ───────────────────────────────────────────────────────────

    def subscribe_events(self) -> queue.Queue[dict[str, Any]]:
        q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=256)
        with self._sse_lock:
            self._sse_queues.add(q)
        return q

    def unsubscribe_events(self, q: queue.Queue[dict[str, Any]]) -> None:
        with self._sse_lock:
            self._sse_queues.discard(q)

    def publish_event(self, event_type: str, data: dict[str, Any]) -> None:
        payload = {"type": event_type, "data": data, "at_ms": now_ms()}
        with self._sse_lock:
            dead: list[queue.Queue[dict[str, Any]]] = []
            for q in self._sse_queues:
                try:
                    q.put_nowait(payload)
                except queue.Full:
                    dead.append(q)
            for q in dead:
                self._sse_queues.discard(q)

    # ── Member & Group Operations ────────────────────────────────────────────

    def register_member(self, payload: dict[str, Any]) -> dict[str, Any]:
        member, changed = self.store.register_member(
            kind=payload.get("kind", ""),
            external_id=payload.get("external_id", ""),
            title=payload.get("title"),
            workspace=payload.get("workspace"),
            running=payload.get("running"),
            online=bool(payload.get("online", True)),
        )
        if changed:
            self.publish_event("member_updated", {"member": member})
        return member

    def rename_member(self, member_id: str, title: str) -> dict[str, Any]:
        member = self.store.rename_member(member_id, title)
        self.publish_event("member_updated", {"member": member})
        return member

    def set_member_nickname(self, member_id: str, nickname: str) -> dict[str, Any]:
        member = self.store.set_member_nickname(member_id, nickname)
        self.publish_event("member_updated", {"member": member})
        return member

    def sync_dsh_sessions(self, sessions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        was_connected = self.dsh_connected
        self._dsh_last_contact_ms = now_ms()
        members, changed = self.store.sync_dsh_sessions(sessions)
        if changed or not was_connected:
            self.publish_event("member_updated", {"dsh_connected": True})
        return members

    def sync_antigravity_sessions(self, sessions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        self._agy_last_contact_ms = now_ms()
        members, changed = self.store.sync_platform_sessions("antigravity", sessions)
        if changed:
            self.publish_event("member_updated", {"antigravity_synced": True})
        return members

    def sync_gemini_sessions(self, sessions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        members, changed = self.store.sync_platform_sessions("gemini", sessions)
        if changed:
            self.publish_event("member_updated", {"gemini_synced": True})
        return members

    def run_local_discovery(self, gemini_title: str = "", gemini_running: bool = False) -> dict[str, int]:
        """Fallback local disk discovery for platforms whose live plugin isn't currently syncing.

        CRITICAL: Never overwrite live DSH or Antigravity plugin sync states (which previously caused
        a 3s/6s online/offline ping-pong SSE storm that made the Chat UI twitch endlessly!).
        """
        from .discovery import (
            discover_antigravity_conversations,
            discover_dsh_sessions,
            discover_gemini_sessions,
        )

        changed_any = False
        dsh_cnt = 0
        agy_cnt = 0

        if not self.dsh_connected:
            dsh_list = discover_dsh_sessions(limit=80)
            dsh_cnt = len(dsh_list)
            if dsh_list:
                _, ch = self.store.sync_platform_sessions(
                    "dsh", dsh_list, preserve_running=True, mark_missing_offline=False
                )
                changed_any = changed_any or ch

        if not self.agy_connected:
            agy_list = discover_antigravity_conversations(limit=80)
            agy_cnt = len(agy_list)
            if agy_list:
                _, ch = self.store.sync_platform_sessions(
                    "antigravity", agy_list, preserve_running=True, mark_missing_offline=False
                )
                changed_any = changed_any or ch

        gem_list = discover_gemini_sessions(live_window_title=gemini_title, window_running=gemini_running)
        if gem_list:
            _, ch = self.store.sync_platform_sessions("gemini", gem_list, mark_missing_offline=False)
            changed_any = changed_any or ch

        if changed_any:
            self.publish_event("member_updated", {"local_discovery": True})
        return {"dsh": dsh_cnt, "antigravity": agy_cnt, "gemini": len(gem_list)}

    def create_group(self, payload: dict[str, Any]) -> dict[str, Any]:
        group = self.store.create_group(
            name=payload.get("name", ""),
            member_ids=payload.get("member_ids") or payload.get("members") or [],
            announcement=payload.get("announcement", ""),
            created_by=payload.get("created_by", OPERATOR_ID),
        )
        self.publish_event("group_updated", {"action": "create", "group": group})
        return group

    def update_group(self, group_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        group = self.store.update_group(
            group_id,
            name=payload.get("name"),
            member_ids=payload.get("member_ids") if "member_ids" in payload else payload.get("members"),
            announcement=payload.get("announcement"),
        )
        self.publish_event("group_updated", {"action": "update", "group": group})
        return group

    def delete_group(self, group_id: str) -> bool:
        deleted = self.store.delete_group(group_id)
        if deleted:
            self.publish_event("group_updated", {"action": "delete", "group_id": group_id})
        return deleted

    # ── Selective Visibility Message Routing ─────────────────────────────────

    def _resolve_id_list(self, refs: list[str] | None) -> list[str]:
        out: list[str] = []
        if not refs:
            return out
        for ref in refs:
            m = self.store.get_member(ref)
            if m is not None and m["id"] not in out:
                out.append(m["id"])
        return out

    def send_message(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Route a group or direct message with hard selective visibility & zero-wakeup isolation."""
        content = str(payload.get("content") or payload.get("message") or "").strip()
        if not content:
            raise ValueError("消息内容不能为空")
        if len(content.encode("utf-8")) > MAX_MESSAGE_BYTES:
            raise ValueError("消息内容超过 64KB 限制")

        sender_ref = payload.get("sender_id") or OPERATOR_ID
        sender = self.store.get_member(sender_ref)
        if sender is None:
            raise ValueError(f"未知发件人：{sender_ref}")
        sender_id = sender["id"]

        wake = payload.get("wake", True) is not False
        raw_mode = str(payload.get("mode") or "").strip().lower()
        to_ref = payload.get("to")
        group_ref = payload.get("group_id") or payload.get("group")

        # Determine direct vs group mode
        is_direct = (
            raw_mode == "direct"
            or (to_ref is not None and str(to_ref).strip() not in ("", "*") and not group_ref)
        )

        if is_direct:
            target = self.store.get_member(str(to_ref or ""))
            if target is None or target["id"] == OPERATOR_ID:
                raise ValueError(f"私聊目标不存在：{to_ref}")
            if target["id"] == sender_id:
                raise ValueError("不能给自己发私聊")
            group_id = canonical_dm_group_id(sender_id, target["id"])
            mode = "direct"
            visible_to = []
            for mid in (OPERATOR_ID, sender_id, target["id"]):
                if mid not in visible_to:
                    visible_to.append(mid)
            excluded: list[str] = []
            wake_targets = [target["id"]] if wake else []
        else:
            group = self.store.resolve_group(group_ref or DEFAULT_GROUP_ID)
            if group is None:
                raise ValueError(f"找不到群聊：{group_ref}")
            group_id = group["id"]
            mode = "group"
            pool = list(group["member_ids"])

            raw_visible = payload.get("visible_to")
            raw_exclude = payload.get("exclude")

            if isinstance(raw_visible, list) and len(raw_visible) > 0:
                selected = self._resolve_id_list(raw_visible)
                # Ensure all chosen recipients are valid members; if group is custom,
                # allow only members (keep order).
                effective = [m for m in selected if m != OPERATOR_ID]
            else:
                effective = list(pool)

            if isinstance(raw_exclude, list) and len(raw_exclude) > 0:
                excluded_req = set(self._resolve_id_list(raw_exclude))
                effective = [m for m in effective if m not in excluded_req]

            visible_to = [OPERATOR_ID]
            if sender_id not in visible_to:
                visible_to.append(sender_id)
            for m in effective:
                if m not in visible_to:
                    visible_to.append(m)

            visible_set = set(visible_to)
            excluded = [m for m in pool if m not in visible_set]
            wake_targets = (
                [m for m in visible_to if m not in (OPERATOR_ID, sender_id)]
                if wake
                else []
            )

        msg, created_deliveries = self.store.insert_message_and_deliveries(
            group_id=group_id,
            mode=mode,
            sender_id=sender_id,
            content=content,
            visible_to=visible_to,
            excluded=excluded,
            wake_targets=wake_targets,
        )

        # Wake ONLY selected targets — excluded members receive ZERO signals!
        has_dsh = any(d["target_kind"] == "dsh" for d in created_deliveries)
        if has_dsh:
            with self._dsh_cond:
                self._dsh_cond.notify_all()

        new_chat = bool(payload.get("new_chat", False))
        has_desktop_target = False
        group_name = "私聊"
        if mode == "group":
            g_obj = self.store.resolve_group(group_id)
            if g_obj is not None:
                group_name = g_obj["name"]

        for d in created_deliveries:
            if d["target_kind"] in ("antigravity", "gemini"):
                self._notify_member_watcher(d["target_member_id"])
            if d["target_kind"] == "gemini":
                has_desktop_target = True
                # Emit autonomous desktop UIA dispatch event so ANY agent (#D*, #A*, #0)
                # can automatically trigger NexusDesk to send directly into Gemini.exe!
                self.publish_event(
                    "gemini_dispatch",
                    {
                        "delivery_id": d["delivery_id"],
                        "message_id": msg["id"],
                        "target_member_id": d["target_member_id"],
                        "sender_id": sender_id,
                        "sender_title": sender.get("display_name") or sender.get("title") or sender_id,
                        "group_id": group_id,
                        "group_name": group_name,
                        "mode": mode,
                        "content": content,
                        "new_chat": new_chat,
                    },
                )
            elif d["target_kind"] == "antigravity":
                with self._watch_lock:
                    is_watched = self._watcher_counts.get(d["target_member_id"], 0) > 0
                if not is_watched:
                    has_desktop_target = True
                    target_mem = self.store.get_member(d["target_member_id"])
                    self.publish_event(
                        "antigravity_dispatch",
                        {
                            "delivery_id": d["delivery_id"],
                            "message_id": msg["id"],
                            "target_member_id": d["target_member_id"],
                            "target_external_id": d["target_external_id"],
                            "target_title": target_mem["title"] if target_mem else d["target_member_id"],
                            "target_display_name": target_mem["display_name"] if target_mem else d["target_member_id"],
                            "sender_id": sender_id,
                            "sender_title": sender.get("display_name") or sender.get("title") or sender_id,
                            "group_id": group_id,
                            "group_name": group_name,
                            "mode": mode,
                            "visible_to": visible_to,
                            "content": content,
                        },
                    )
        if has_desktop_target:
            with self._desktop_cond:
                self._desktop_cond.notify_all()

        self.publish_event("message_created", {"message": msg})
        return msg

    # ── DSH Delivery Long-Poll ───────────────────────────────────────────────

    def poll_dsh_deliveries(self, timeout: float = 25.0) -> list[dict[str, Any]]:
        self._dsh_last_contact_ms = now_ms()
        deadline = time.monotonic() + max(0.2, min(float(timeout), 60.0))

        while not self._shutdown.is_set():
            items = self.store.claim_queued_deliveries_for_kind("dsh", limit=20)
            if items:
                self._dsh_last_contact_ms = now_ms()
                return items
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._dsh_last_contact_ms = now_ms()
                return []
            with self._dsh_cond:
                # Re-check inside condition lock before waiting
                items = self.store.claim_queued_deliveries_for_kind("dsh", limit=20)
                if items:
                    self._dsh_last_contact_ms = now_ms()
                    return items
                self._dsh_cond.wait(timeout=min(remaining, 1.0))
        return []

    def ack_dsh_delivery(self, delivery_id: str, status: str, error: str = "") -> dict[str, Any] | None:
        self._dsh_last_contact_ms = now_ms()
        res = self.store.ack_delivery(delivery_id, status, error)
        if res is not None:
            self.publish_event("delivery_updated", res)
        return res

    # ── Desktop UIA Delivery Poll (Reliable Queue for Gemini & Unwatched AGY) ─

    def poll_desktop_deliveries(
        self,
        kinds: tuple[str, ...] = ("gemini", "antigravity"),
        timeout: float = 0.5,
    ) -> list[dict[str, Any]]:
        self._desktop_last_contact_ms = now_ms()
        deadline = time.monotonic() + max(0.0, min(float(timeout), 30.0))
        while not self._shutdown.is_set():
            items = self.store.claim_queued_deliveries_for_desktop(
                kinds=kinds, skip_watching_antigravity=True, limit=10
            )
            if items:
                self._desktop_last_contact_ms = now_ms()
                return items
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._desktop_last_contact_ms = now_ms()
                return []
            with self._desktop_cond:
                items = self.store.claim_queued_deliveries_for_desktop(
                    kinds=kinds, skip_watching_antigravity=True, limit=10
                )
                if items:
                    self._desktop_last_contact_ms = now_ms()
                    return items
                self._desktop_cond.wait(timeout=min(remaining, 1.0))
        return []

    def ack_desktop_delivery(self, delivery_id: str, status: str, error: str = "") -> dict[str, Any] | None:
        self._desktop_last_contact_ms = now_ms()
        res = self.store.ack_delivery(delivery_id, status, error)
        if res is not None:
            self.publish_event("delivery_updated", res)
        return res

    # ── Antigravity Per-Member Watcher (Zero-Wakeup Isolated) ────────────────

    def _get_member_cond(self, member_id: str) -> threading.Condition:
        with self._watch_lock:
            cond = self._member_conds.get(member_id)
            if cond is None:
                cond = threading.Condition()
                self._member_conds[member_id] = cond
            return cond

    def _notify_member_watcher(self, member_id: str) -> None:
        with self._watch_lock:
            cond = self._member_conds.get(member_id)
        if cond is not None:
            with cond:
                cond.notify_all()

    def watch_member(self, member_ref: str, timeout: float = 30.0) -> dict[str, Any]:
        """Long-poll for one Antigravity member. Wakes ONLY on deliveries targeting this member."""
        member = self.store.get_member(member_ref)
        if member is None:
            raise KeyError(f"未知成员：{member_ref}")
        member_id = member["id"]
        cond = self._get_member_cond(member_id)

        with self._watch_lock:
            self._watcher_counts[member_id] = self._watcher_counts.get(member_id, 0) + 1
        if self.store.set_member_watching(member_id, True):
            self.publish_event("member_updated", {"member_id": member_id, "watching": True})

        deadline = time.monotonic() + max(0.2, min(float(timeout), 60.0))
        try:
            while not self._shutdown.is_set():
                items = self.store.consume_deliveries_for_member(
                    member_id, new_status="woken", mark_consumed=True
                )
                if items:
                    for it in items:
                        self.publish_event(
                            "delivery_updated",
                            {
                                "delivery_id": it["delivery_id"],
                                "message_id": it["message_id"],
                                "target_member_id": member_id,
                                "status": "woken",
                            },
                        )
                    return {"ok": True, "member_id": member_id, "messages": items}
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return {"ok": True, "member_id": member_id, "messages": []}
                with cond:
                    items = self.store.consume_deliveries_for_member(
                        member_id, new_status="woken", mark_consumed=True
                    )
                    if items:
                        for it in items:
                            self.publish_event(
                                "delivery_updated",
                                {
                                    "delivery_id": it["delivery_id"],
                                    "message_id": it["message_id"],
                                    "target_member_id": member_id,
                                    "status": "woken",
                                },
                            )
                        return {"ok": True, "member_id": member_id, "messages": items}
                    cond.wait(timeout=min(remaining, 1.0))
            return {"ok": True, "member_id": member_id, "messages": []}
        finally:
            still_active = False
            with self._watch_lock:
                cnt = max(0, self._watcher_counts.get(member_id, 1) - 1)
                self._watcher_counts[member_id] = cnt
                still_active = cnt > 0
            if not still_active:
                # Delay marking offline briefly to avoid flicker across seamless reconnects
                def _clear_later(mid: str) -> None:
                    time.sleep(2.0)
                    with self._watch_lock:
                        if self._watcher_counts.get(mid, 0) > 0:
                            return
                    if not self._shutdown.is_set() and self.store.set_member_watching(mid, False):
                        self.publish_event("member_updated", {"member_id": mid, "watching": False})

                threading.Thread(target=_clear_later, args=(member_id,), daemon=True).start()

    def get_inbox(self, member_ref: str, mark_read: bool = True) -> dict[str, Any]:
        member = self.store.get_member(member_ref)
        if member is None:
            raise KeyError(f"未知成员：{member_ref}")
        items = self.store.consume_deliveries_for_member(
            member["id"], new_status="delivered", mark_consumed=mark_read
        )
        if mark_read:
            for it in items:
                self.publish_event(
                    "delivery_updated",
                    {
                        "delivery_id": it["delivery_id"],
                        "message_id": it["message_id"],
                        "target_member_id": member["id"],
                        "status": "delivered",
                    },
                )
        return {"ok": True, "member_id": member["id"], "messages": items}
