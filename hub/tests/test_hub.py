"""Comprehensive tests for NexusDesk Hub selective visibility & zero-wakeup isolation."""

from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from hub.server import NexusHubServer


def _http_json(url: str, method: str = "GET", body: dict | None = None, timeout: float = 10.0) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


class TestNexusHub(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        self.srv = NexusHubServer(host="127.0.0.1", port=0, data_dir=self.data_dir)
        self.srv.start_in_thread()
        self.base = self.srv.base_url

    def tearDown(self) -> None:
        self.srv.stop()
        self._tmp.cleanup()

    def test_permanent_member_ids_and_groups_persist_across_restart(self) -> None:
        st, r1 = _http_json(
            f"{self.base}/api/members/register",
            "POST",
            {"kind": "dsh", "external_id": "session-d1", "title": "前端开发"},
        )
        self.assertEqual(st, 200)
        self.assertEqual(r1["member"]["id"], "#D1")

        st, r2 = _http_json(
            f"{self.base}/api/members/register",
            "POST",
            {"kind": "antigravity", "external_id": "conv-a1", "title": "架构主控"},
        )
        self.assertEqual(st, 200)
        self.assertEqual(r2["member"]["id"], "#A1")

        st, r3 = _http_json(
            f"{self.base}/api/members/register",
            "POST",
            {"kind": "gemini", "external_id": "gem-g1", "title": "Gemini 深度分析"},
        )
        self.assertEqual(st, 200)
        self.assertEqual(r3["member"]["id"], "#G1")

        st, g = _http_json(
            f"{self.base}/api/groups",
            "POST",
            {"name": "三端核心联调群", "member_ids": ["#D1", "#A1", "#G1"], "announcement": "保持同步"},
        )
        self.assertEqual(st, 200)
        gid = g["group"]["id"]
        self.assertTrue(gid.startswith("g_"))

        # Restart server on same data_dir and verify persistence
        self.srv.stop()
        self.srv = NexusHubServer(host="127.0.0.1", port=0, data_dir=self.data_dir)
        self.srv.start_in_thread()
        self.base = self.srv.base_url

        st, state = _http_json(f"{self.base}/api/state")
        self.assertEqual(st, 200)
        ids = [m["id"] for m in state["members"]]
        self.assertIn("#0", ids)
        self.assertIn("#D1", ids)
        self.assertIn("#A1", ids)
        group_ids = [grp["id"] for grp in state["groups"]]
        self.assertIn("all", group_ids)
        self.assertIn(gid, group_ids)

        # Cannot delete built-in 'all' group
        st, err = _http_json(f"{self.base}/api/groups/all", "DELETE")
        self.assertEqual(st, 400)
        self.assertFalse(err["ok"])

    def test_selective_visibility_hard_read_isolation(self) -> None:
        _http_json(f"{self.base}/api/members/register", "POST", {"kind": "dsh", "external_id": "d1", "title": "D1"})
        _http_json(f"{self.base}/api/members/register", "POST", {"kind": "dsh", "external_id": "d2", "title": "D2"})
        _http_json(f"{self.base}/api/members/register", "POST", {"kind": "antigravity", "external_id": "a1", "title": "A1"})
        _http_json(f"{self.base}/api/members/register", "POST", {"kind": "antigravity", "external_id": "a2", "title": "A2"})

        _, g = _http_json(
            f"{self.base}/api/groups",
            "POST",
            {"name": "四人项目群", "member_ids": ["#D1", "#D2", "#A1", "#A2"]},
        )
        gid = g["group"]["id"]

        # Operator sends a selective message ONLY to #D1 and #A1 (excluding #D2 and #A2)
        st, sent = _http_json(
            f"{self.base}/api/messages",
            "POST",
            {
                "group_id": gid,
                "sender_id": "#0",
                "content": "秘密指令：只给 D1 和 A1 看",
                "visible_to": ["#D1", "#A1"],
            },
        )
        self.assertEqual(st, 200)
        msg = sent["message"]
        self.assertEqual(set(msg["visible_to"]), {"#0", "#D1", "#A1"})
        self.assertEqual(set(msg["excluded"]), {"#D2", "#A2"})
        self.assertEqual(set(msg["wake_targets"]), {"#D1", "#A1"})

        # #D1 and #A1 CAN read it
        for viewer in ("#D1", "#A1", "#0"):
            q = urllib.parse.urlencode({"viewer_id": viewer})
            st, res = _http_json(f"{self.base}/api/groups/{gid}/messages?{q}")
            self.assertEqual(st, 200)
            self.assertEqual(len(res["messages"]), 1, f"{viewer} should see message")

        # #D2 and #A2 CANNOT read it at all!
        for hidden in ("#D2", "#A2"):
            q = urllib.parse.urlencode({"viewer_id": hidden})
            st, res = _http_json(f"{self.base}/api/groups/{gid}/messages?{q}")
            self.assertEqual(st, 200)
            self.assertEqual(len(res["messages"]), 0, f"{hidden} MUST NOT see excluded message")

    def test_zero_wakeup_isolation_between_antigravity_watchers(self) -> None:
        _http_json(f"{self.base}/api/members/register", "POST", {"kind": "antigravity", "external_id": "a1", "title": "A1"})
        _http_json(f"{self.base}/api/members/register", "POST", {"kind": "antigravity", "external_id": "a2", "title": "A2"})
        _http_json(f"{self.base}/api/members/register", "POST", {"kind": "dsh", "external_id": "d1", "title": "D1"})

        results: dict[str, dict] = {}
        elapsed: dict[str, float] = {}

        def watch(mid: str, timeout: float) -> None:
            t0 = time.monotonic()
            q = urllib.parse.urlencode({"member_id": mid, "timeout": str(timeout)})
            _, res = _http_json(f"{self.base}/api/watch?{q}", timeout=timeout + 3.0)
            elapsed[mid] = time.monotonic() - t0
            results[mid] = res

        t1 = threading.Thread(target=watch, args=("#A1", 4.0))
        t2 = threading.Thread(target=watch, args=("#A2", 1.5))
        t1.start()
        t2.start()
        time.sleep(0.25)

        # DSH #D1 sends a group message ONLY to #A1 (explicitly NOT waking #A2)
        _http_json(
            f"{self.base}/api/messages",
            "POST",
            {
                "group_id": "all",
                "sender_id": "#D1",
                "content": "A1 请查收，不要惊醒 A2",
                "visible_to": ["#A1"],
            },
        )

        t1.join(timeout=5.0)
        t2.join(timeout=5.0)

        # #A1 woke up almost instantly with the message
        self.assertEqual(len(results["#A1"]["messages"]), 1)
        self.assertIn("不要惊醒 A2", results["#A1"]["messages"][0]["content"])
        self.assertLess(elapsed["#A1"], 1.5)

        # #A2 slept until timeout and got ZERO messages!
        self.assertEqual(len(results["#A2"]["messages"]), 0)
        self.assertGreaterEqual(elapsed["#A2"], 1.2)

    def test_dsh_sync_deliver_poll_and_ack(self) -> None:
        _http_json(
            f"{self.base}/api/dsh/sync",
            "POST",
            {
                "sessions": [
                    {"external_id": "session-111", "title": "后端重构", "workspace": "C:/proj", "running": True},
                    {"external_id": "session-222", "title": "测试脚本", "workspace": "C:/proj", "running": False},
                ]
            },
        )
        _http_json(f"{self.base}/api/members/register", "POST", {"kind": "antigravity", "external_id": "conv-ag1", "title": "AG主控"})

        # Antigravity sends a message excluding #D2 so ONLY #D1 is delivered to DSH
        _, sent = _http_json(
            f"{self.base}/api/messages",
            "POST",
            {
                "group_id": "all",
                "sender_id": "#A1",
                "content": "只通知 D1，排除 D2",
                "exclude": ["#D2"],
            },
        )
        msg_id = sent["message"]["id"]

        st, polled = _http_json(f"{self.base}/api/dsh/deliver-poll?timeout=1")
        self.assertEqual(st, 200)
        self.assertEqual(len(polled["deliveries"]), 1)
        item = polled["deliveries"][0]
        self.assertEqual(item["target_member_id"], "#D1")
        self.assertEqual(item["target_external_id"], "session-111")

        st, ack = _http_json(
            f"{self.base}/api/dsh/deliver-ack",
            "POST",
            {"delivery_id": item["delivery_id"], "status": "delivered"},
        )
        self.assertEqual(st, 200)
        self.assertEqual(ack["result"]["status"], "delivered")

        # Verify message delivery_status updated
        _, msgs = _http_json(f"{self.base}/api/groups/all/messages?viewer_id=%230")
        target_msg = [m for m in msgs["messages"] if m["id"] == msg_id][0]
        self.assertEqual(target_msg["delivery_status"]["#D1"], "delivered")
        self.assertNotIn("#D2", target_msg["delivery_status"])

    def test_direct_message_and_sse_stream(self) -> None:
        _http_json(f"{self.base}/api/members/register", "POST", {"kind": "dsh", "external_id": "d1", "title": "D1"})
        _http_json(f"{self.base}/api/members/register", "POST", {"kind": "antigravity", "external_id": "a1", "title": "A1"})

        received_events: list[dict] = []

        def read_sse() -> None:
            req = urllib.request.Request(f"{self.base}/api/events")
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8").strip()
                    if line.startswith("data: "):
                        ev = json.loads(line[6:])
                        received_events.append(ev)
                        if ev.get("type") == "message_created":
                            break

        t = threading.Thread(target=read_sse, daemon=True)
        t.start()
        time.sleep(0.2)

        st, sent = _http_json(
            f"{self.base}/api/messages",
            "POST",
            {"sender_id": "#A1", "to": "#D1", "content": "私聊测试"},
        )
        self.assertEqual(st, 200)
        self.assertEqual(sent["message"]["mode"], "direct")
        self.assertEqual(sent["message"]["group_id"], "dm:#A1:#D1")

        t.join(timeout=4.0)
        types = [e.get("type") for e in received_events]
        self.assertIn("connected", types)
        self.assertIn("message_created", types)

    def test_flexible_member_resolution_and_desktop_delivery_queue(self) -> None:
        _http_json(f"{self.base}/api/members/register", "POST", {"kind": "dsh", "external_id": "d1", "title": "作业助手"})
        _http_json(
            f"{self.base}/api/members/register",
            "POST",
            {"kind": "antigravity", "external_id": "a1", "title": "DSH Assistant Setup"},
        )
        _http_json(f"{self.base}/api/members/register", "POST", {"kind": "gemini", "external_id": "g1", "title": "Gemini"})

        # Create group using @-prefixed ID and conversation title!
        st, grp_res = _http_json(
            f"{self.base}/api/groups",
            "POST",
            {
                "name": "自建联调群",
                "member_ids": ["@#D1", "DSH Assistant Setup", "#G1"],
                "created_by": "#D1",
            },
        )
        self.assertEqual(st, 200)
        self.assertEqual(set(grp_res["group"]["member_ids"]), {"#D1", "#A1", "#G1"})
        self.assertEqual(grp_res["group"]["created_by"], "#D1")

        # Send message from #D1 to unwatched #A1 & #G1 -> both claimable via /api/desktop/deliver-poll
        _http_json(
            f"{self.base}/api/messages",
            "POST",
            {
                "group_id": "自建联调群",
                "sender_id": "#D1",
                "content": "请帮忙核对答案",
                "visible_to": ["#A1", "#G1"],
            },
        )
        st, polled = _http_json(f"{self.base}/api/desktop/deliver-poll?timeout=0.1")
        self.assertEqual(st, 200)
        targets = {d["target_member_id"]: d for d in polled["deliveries"]}
        self.assertEqual(set(targets.keys()), {"#A1", "#G1"})
        self.assertEqual(targets["#A1"]["target_title"], "DSH Assistant Setup")

        for d in polled["deliveries"]:
            st_ack, ack = _http_json(
                f"{self.base}/api/desktop/deliver-ack",
                "POST",
                {"delivery_id": d["delivery_id"], "status": "delivered"},
            )
            self.assertEqual(st_ack, 200)
            self.assertEqual(ack["result"]["status"], "delivered")

        # Verify message search respects hard visibility isolation + group stats updated
        q_ok = urllib.parse.urlencode({"q": "核对答案", "viewer_id": "#A1"})
        st_s1, res_s1 = _http_json(f"{self.base}/api/messages/search?{q_ok}")
        self.assertEqual(st_s1, 200)
        self.assertEqual(len(res_s1["messages"]), 1)

        _http_json(f"{self.base}/api/members/register", "POST", {"kind": "antigravity", "external_id": "a2", "title": "旁听者"})
        q_iso = urllib.parse.urlencode({"q": "核对答案", "viewer_id": "#A2"})
        _, res_s2 = _http_json(f"{self.base}/api/messages/search?{q_iso}")
        self.assertEqual(len(res_s2["messages"]), 0, "#A2 must not discover excluded messages via search")

        _, grp_list = _http_json(f"{self.base}/api/groups")
        custom = [g for g in grp_list["groups"] if g["name"] == "自建联调群"][0]
        self.assertEqual(custom["message_count"], 1)
        self.assertGreater(custom["last_message_at_ms"], 0)


if __name__ == "__main__":
    unittest.main()
