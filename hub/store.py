"""Thread-safe SQLite persistence for NexusDesk Hub.

Enforces permanent member IDs (#0 operator, #D1.. DSH, #A1.. Antigravity),
persistent cross-platform groups, and strict server-side selective visibility.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Iterable

OPERATOR_ID = "#0"
OPERATOR_EXTERNAL_ID = "@operator"
DEFAULT_GROUP_ID = "all"
DEFAULT_GROUP_NAME = "全体"
MAX_MESSAGE_BYTES = 64 * 1024

GOLDEN_ANGLE = 137.508


def now_ms() -> int:
    return int(time.time() * 1000)


def default_data_dir() -> Path:
    env = os.environ.get("NEXUS_DATA_DIR", "").strip()
    if env:
        return Path(env)
    return Path.home() / ".nexus-desk"


def color_for_member(kind: str, seq: int) -> str:
    """Stable golden-angle HSL color per platform (DSH blue, AGY violet, Gemini cyan)."""
    if kind == "operator":
        return "#64748B"
    if kind == "dsh":
        base = 212.0
    elif kind == "antigravity":
        base = 262.0
    else:  # gemini
        base = 188.0
    n = max(1, int(seq))
    hue = (base + (n - 1) * 29.0) % 360.0
    light = [54, 60, 48][n % 3]
    sat = [76, 70, 82][(n // 3) % 3]
    return f"hsl({hue:.1f}, {sat}%, {light}%)"


def canonical_dm_group_id(member_a: str, member_b: str) -> str:
    lo, hi = sorted([str(member_a), str(member_b)])
    return f"dm:{lo}:{hi}"


class HubStore:
    """SQLite WAL-backed store for members, groups, messages, and deliveries."""

    def __init__(self, data_dir: str | Path | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir is not None else default_data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "nexus.db"
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,
            timeout=30.0,
        )
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL;")
            cur.execute("PRAGMA synchronous=NORMAL;")
            cur.execute("PRAGMA temp_store=MEMORY;")
            cur.execute("PRAGMA cache_size=-8000;")
            cur.execute("PRAGMA foreign_keys=ON;")
            cur.executescript(
                """
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS members (
                    id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    external_id TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL,
                    nickname TEXT NOT NULL DEFAULT '',
                    workspace TEXT NOT NULL DEFAULT '',
                    running INTEGER NOT NULL DEFAULT 0,
                    watching INTEGER NOT NULL DEFAULT 0,
                    online INTEGER NOT NULL DEFAULT 1,
                    color TEXT NOT NULL DEFAULT '#3370ff',
                    created_at_ms INTEGER NOT NULL,
                    last_seen_ms INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS groups (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL UNIQUE,
                    announcement TEXT NOT NULL DEFAULT '',
                    member_ids_json TEXT NOT NULL DEFAULT '[]',
                    created_by TEXT NOT NULL DEFAULT '#0',
                    created_at_ms INTEGER NOT NULL,
                    is_default INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    group_id TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    sender_id TEXT NOT NULL,
                    content TEXT NOT NULL,
                    visible_to_json TEXT NOT NULL,
                    excluded_json TEXT NOT NULL DEFAULT '[]',
                    wake_targets_json TEXT NOT NULL DEFAULT '[]',
                    delivery_status_json TEXT NOT NULL DEFAULT '{}',
                    created_at_ms INTEGER NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_messages_group_time
                    ON messages(group_id, created_at_ms);

                CREATE TABLE IF NOT EXISTS deliveries (
                    id TEXT PRIMARY KEY,
                    message_id TEXT NOT NULL,
                    target_member_id TEXT NOT NULL,
                    target_kind TEXT NOT NULL,
                    target_external_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued',
                    error TEXT NOT NULL DEFAULT '',
                    created_at_ms INTEGER NOT NULL,
                    updated_at_ms INTEGER NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_deliveries_target_status
                    ON deliveries(target_member_id, status, created_at_ms);
                CREATE INDEX IF NOT EXISTS idx_deliveries_kind_status
                    ON deliveries(target_kind, status, created_at_ms);
                """
            )
            ts = now_ms()
            cur.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES ('next_dsh_no', '1')"
            )
            cur.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES ('next_ag_no', '1')"
            )
            cur.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES ('next_gemini_no', '1')"
            )
            cur.execute(
                """
                INSERT OR IGNORE INTO members(
                    id, kind, external_id, title, workspace,
                    running, watching, online, color, created_at_ms, last_seen_ms
                ) VALUES (?, 'operator', ?, '操控者', '', 0, 0, 1, ?, ?, ?)
                """,
                (OPERATOR_ID, OPERATOR_EXTERNAL_ID, color_for_member("operator", 0), ts, ts),
            )
            cur.execute(
                """
                INSERT OR IGNORE INTO groups(
                    id, name, announcement, member_ids_json, created_by, created_at_ms, is_default
                ) VALUES (?, ?, '', '[]', ?, ?, 1)
                """,
                (DEFAULT_GROUP_ID, DEFAULT_GROUP_NAME, OPERATOR_ID, ts),
            )
            # Migrate existing DBs to add `nickname` column safely if missing
            cols = {r[1] for r in cur.execute("PRAGMA table_info(members)").fetchall()}
            if "nickname" not in cols:
                cur.execute("ALTER TABLE members ADD COLUMN nickname TEXT NOT NULL DEFAULT ''")
            # On fresh server startup, reset ephemeral live watching flag until watchers reconnect.
            cur.execute("UPDATE members SET watching = 0 WHERE kind != 'operator'")
            self._conn.commit()

    def _next_seq(self, meta_key: str) -> int:
        row = self._conn.execute(
            "SELECT value FROM meta WHERE key = ?", (meta_key,)
        ).fetchone()
        val = int(row["value"]) if row is not None else 1
        self._conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)",
            (meta_key, str(val + 1)),
        )
        return val

    # ── Members ──────────────────────────────────────────────────────────────

    def _row_to_member(self, row: sqlite3.Row) -> dict[str, Any]:
        nickname = row["nickname"] if "nickname" in row.keys() else ""
        title = row["title"]
        return {
            "id": row["id"],
            "kind": row["kind"],
            "external_id": row["external_id"],
            "title": title,
            "nickname": nickname,
            "display_name": nickname or title,
            "workspace": row["workspace"],
            "running": bool(row["running"]),
            "watching": bool(row["watching"]),
            "online": bool(row["online"]),
            "color": row["color"],
            "created_at_ms": row["created_at_ms"],
            "last_seen_ms": row["last_seen_ms"],
        }

    def register_member(
        self,
        kind: str,
        external_id: str,
        title: str | None = None,
        workspace: str | None = None,
        running: bool | None = None,
        online: bool = True,
    ) -> tuple[dict[str, Any], bool]:
        """Register or update a member. Returns (member_dict, changed)."""
        clean_kind = str(kind).strip().lower()
        if clean_kind not in ("dsh", "antigravity", "gemini"):
            raise ValueError(f"Unsupported member kind: {kind}")
        ext = str(external_id).strip()
        if not ext:
            raise ValueError("external_id must not be empty")

        ts = now_ms()
        with self._lock:
            existing = self._conn.execute(
                "SELECT * FROM members WHERE external_id = ?", (ext,)
            ).fetchone()
            if existing is not None:
                new_title = (title.strip() if isinstance(title, str) and title.strip() else existing["title"])
                new_ws = (workspace.strip() if isinstance(workspace, str) and workspace.strip() else existing["workspace"])
                new_running = int(bool(running)) if running is not None else existing["running"]
                new_online = int(bool(online))
                changed = (
                    new_title != existing["title"]
                    or new_ws != existing["workspace"]
                    or new_running != existing["running"]
                    or new_online != existing["online"]
                )
                self._conn.execute(
                    """
                    UPDATE members
                    SET title = ?, workspace = ?, running = ?, online = ?, last_seen_ms = ?
                    WHERE id = ?
                    """,
                    (new_title, new_ws, new_running, new_online, ts, existing["id"]),
                )
                self._conn.commit()
                updated = self._conn.execute(
                    "SELECT * FROM members WHERE id = ?", (existing["id"],)
                ).fetchone()
                return self._row_to_member(updated), changed

            meta_key = (
                "next_dsh_no"
                if clean_kind == "dsh"
                else ("next_ag_no" if clean_kind == "antigravity" else "next_gemini_no")
            )
            seq = self._next_seq(meta_key)
            prefix = "#D" if clean_kind == "dsh" else ("#A" if clean_kind == "antigravity" else "#G")
            member_id = f"{prefix}{seq}"
            label_map = {"dsh": "DSH 会话", "antigravity": "Antigravity 对话", "gemini": "Gemini 对话"}
            default_title = f"{label_map[clean_kind]} {member_id}"
            clean_title = title.strip() if isinstance(title, str) and title.strip() else default_title
            clean_ws = workspace.strip() if isinstance(workspace, str) else ""
            color = color_for_member(clean_kind, seq)
            self._conn.execute(
                """
                INSERT INTO members(
                    id, kind, external_id, title, workspace,
                    running, watching, online, color, created_at_ms, last_seen_ms
                ) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?)
                """,
                (
                    member_id,
                    clean_kind,
                    ext,
                    clean_title,
                    clean_ws,
                    int(bool(running)),
                    int(bool(online)),
                    color,
                    ts,
                    ts,
                ),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM members WHERE id = ?", (member_id,)
            ).fetchone()
            return self._row_to_member(row), True

    def purge_legacy_garbage_dsh_members(self) -> int:
        """Remove old buggy '会话 session-' rows not referenced by custom groups or messages."""
        with self._lock:
            msg_senders = {
                r[0] for r in self._conn.execute("SELECT DISTINCT sender_id FROM messages").fetchall()
            }
            group_members: set[str] = set()
            for (raw,) in self._conn.execute(
                "SELECT member_ids_json FROM groups WHERE is_default = 0"
            ).fetchall():
                try:
                    group_members.update(json.loads(raw))
                except Exception:
                    pass
            protected = msg_senders | group_members | {OPERATOR_ID}
            rows = self._conn.execute(
                "SELECT id, title, nickname FROM members WHERE kind = 'dsh'"
            ).fetchall()
            removed = 0
            for r in rows:
                mid = r["id"]
                t = str(r["title"] or "")
                nick = str(r["nickname"] or "")
                if mid in protected or nick:
                    continue
                if t == "会话 session-" or re.match(r"^会话 [0-9a-f]{8}$", t):
                    self._conn.execute("DELETE FROM members WHERE id = ?", (mid,))
                    removed += 1
            if removed:
                # Re-sync next_dsh_no cleanly if no #D* rows remain
                rem = self._conn.execute("SELECT COUNT(*) FROM members WHERE kind = 'dsh'").fetchone()[0]
                if rem == 0:
                    self._conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('next_dsh_no', '1')")
                self._conn.commit()
            return removed

    def sync_platform_sessions(
        self,
        kind: str,
        sessions: list[dict[str, Any]],
        *,
        preserve_running: bool = False,
        mark_missing_offline: bool = True,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Bulk upsert DSH, Antigravity, or Gemini sessions with real software titles."""
        clean_kind = str(kind).strip().lower()
        if clean_kind not in ("dsh", "antigravity", "gemini"):
            raise ValueError(f"Unsupported sync kind: {kind}")
        changed_any = False
        seen_ext: set[str] = set()
        ts = now_ms()
        with self._lock:
            for item in sessions:
                ext = str(item.get("external_id") or item.get("sessionId") or item.get("id") or "").strip()
                if not ext:
                    continue
                seen_ext.add(ext)
                running_arg = None if preserve_running else bool(item.get("running", False))
                _, changed = self.register_member(
                    kind=clean_kind,
                    external_id=ext,
                    title=item.get("title"),
                    workspace=item.get("workspace") or item.get("cwd"),
                    running=running_arg,
                    online=True,
                )
                if changed:
                    changed_any = True

            if mark_missing_offline:
                rows = self._conn.execute(
                    "SELECT id, external_id, online, running FROM members WHERE kind = ?",
                    (clean_kind,),
                ).fetchall()
                for r in rows:
                    if r["external_id"] not in seen_ext and (r["online"] or r["running"]):
                        self._conn.execute(
                            "UPDATE members SET online = 0, running = 0, last_seen_ms = ? WHERE id = ?",
                            (ts, r["id"]),
                        )
                        changed_any = True
            self._conn.commit()
            return self.list_members(), changed_any

    def sync_dsh_sessions(self, sessions: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
        return self.sync_platform_sessions("dsh", sessions)

    def set_member_nickname(self, member_id: str, nickname: str) -> dict[str, Any]:
        """Set or clear a QQ-style custom nickname while preserving original software title."""
        clean = str(nickname or "").strip()[:48]
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM members WHERE id = ?", (member_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"Unknown member: {member_id}")
            self._conn.execute(
                "UPDATE members SET nickname = ?, last_seen_ms = ? WHERE id = ?",
                (clean, now_ms(), member_id),
            )
            self._conn.commit()
            updated = self._conn.execute(
                "SELECT * FROM members WHERE id = ?", (member_id,)
            ).fetchone()
            return self._row_to_member(updated)

    def set_member_watching(self, member_id: str, watching: bool) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT watching FROM members WHERE id = ?", (member_id,)
            ).fetchone()
            if row is None:
                return False
            new_val = int(bool(watching))
            if row["watching"] == new_val:
                self._conn.execute(
                    "UPDATE members SET last_seen_ms = ?, online = 1 WHERE id = ?",
                    (now_ms(), member_id),
                )
                self._conn.commit()
                return False
            self._conn.execute(
                "UPDATE members SET watching = ?, online = 1, last_seen_ms = ? WHERE id = ?",
                (new_val, now_ms(), member_id),
            )
            self._conn.commit()
            return True

    def rename_member(self, member_id: str, title: str) -> dict[str, Any]:
        clean = str(title).strip()[:80]
        if not clean:
            raise ValueError("title must not be empty")
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM members WHERE id = ?", (member_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"Unknown member: {member_id}")
            self._conn.execute(
                "UPDATE members SET title = ?, last_seen_ms = ? WHERE id = ?",
                (clean, now_ms(), member_id),
            )
            self._conn.commit()
            updated = self._conn.execute(
                "SELECT * FROM members WHERE id = ?", (member_id,)
            ).fetchone()
            return self._row_to_member(updated)

    def get_member(self, ref: str) -> dict[str, Any] | None:
        """Resolve member by #D1 / D1 / @#D1 / #A1 / A1 / #G1 / #0 / external_id / nickname / title."""
        raw = str(ref or "").strip()
        if not raw:
            return None
        # Strip leading '@' that agents frequently include (e.g. "@#A41" or "@A41")
        cleaned = raw.lstrip("@").strip()
        if not cleaned:
            return None
        candidates = [cleaned]
        if cleaned != raw:
            candidates.append(raw)
        upper = cleaned.upper()
        if not cleaned.startswith("#") and (
            upper.startswith("D") or upper.startswith("A") or upper.startswith("G") or cleaned == "0"
        ):
            candidates.append(f"#{upper}")
        elif cleaned.startswith("#"):
            candidates.append(f"#{cleaned[1:].upper()}")

        with self._lock:
            for cand in candidates:
                row = self._conn.execute(
                    "SELECT * FROM members WHERE id = ? OR external_id = ?",
                    (cand, cleaned),
                ).fetchone()
                if row is not None:
                    return self._row_to_member(row)
            # Fallback: exact case-insensitive nickname or title match
            row = self._conn.execute(
                """
                SELECT * FROM members
                WHERE (nickname != '' AND LOWER(nickname) = LOWER(?))
                   OR LOWER(title) = LOWER(?)
                ORDER BY online DESC, last_seen_ms DESC
                LIMIT 1
                """,
                (cleaned, cleaned),
            ).fetchone()
            if row is not None:
                return self._row_to_member(row)
        return None

    def list_members(self, include_operator: bool = True) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM members
                ORDER BY
                    CASE kind WHEN 'operator' THEN 0 WHEN 'dsh' THEN 1 WHEN 'antigravity' THEN 2 ELSE 3 END,
                    online DESC,
                    running DESC,
                    watching DESC,
                    created_at_ms ASC
                """
            ).fetchall()
            out = [self._row_to_member(r) for r in rows]
            if not include_operator:
                out = [m for m in out if m["id"] != OPERATOR_ID]
            return out

    # ── Groups ───────────────────────────────────────────────────────────────

    def _row_to_group(self, row: sqlite3.Row, all_agent_ids: list[str] | None = None) -> dict[str, Any]:
        is_default = bool(row["is_default"])
        if is_default:
            if all_agent_ids is None:
                all_agent_ids = [m["id"] for m in self.list_members(include_operator=False)]
            member_ids = all_agent_ids
        else:
            try:
                member_ids = json.loads(row["member_ids_json"])
            except json.JSONDecodeError:
                member_ids = []
        return {
            "id": row["id"],
            "name": row["name"],
            "announcement": row["announcement"],
            "member_ids": member_ids,
            "created_by": row["created_by"],
            "created_at_ms": row["created_at_ms"],
            "is_default": is_default,
        }

    def list_groups(self) -> list[dict[str, Any]]:
        with self._lock:
            all_agent_ids = [m["id"] for m in self.list_members(include_operator=False)]
            rows = self._conn.execute(
                "SELECT * FROM groups ORDER BY is_default DESC, created_at_ms ASC"
            ).fetchall()
            stat_rows = self._conn.execute(
                """
                SELECT group_id, COUNT(*) AS cnt, MAX(created_at_ms) AS last_ms
                FROM messages
                WHERE group_id NOT LIKE 'dm:%'
                GROUP BY group_id
                """
            ).fetchall()
            stats_by_gid = {r["group_id"]: (int(r["cnt"]), int(r["last_ms"] or 0)) for r in stat_rows}
            out: list[dict[str, Any]] = []
            for r in rows:
                g = self._row_to_group(r, all_agent_ids)
                cnt, last_ms = stats_by_gid.get(g["id"], (0, 0))
                g["message_count"] = cnt
                g["last_message_at_ms"] = last_ms
                out.append(g)
            return out

    def resolve_group(self, ref: str | None) -> dict[str, Any] | None:
        raw = str(ref or "").strip()
        if raw in ("", "*", DEFAULT_GROUP_ID, DEFAULT_GROUP_NAME):
            raw = DEFAULT_GROUP_ID
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM groups WHERE id = ? OR name = ?", (raw, raw)
            ).fetchone()
            if row is None:
                return None
            return self._row_to_group(row)

    def create_group(
        self,
        name: str,
        member_ids: Iterable[str],
        announcement: str = "",
        created_by: str = OPERATOR_ID,
    ) -> dict[str, Any]:
        clean_name = str(name or "").strip()[:48]
        if not clean_name:
            raise ValueError("群名不能为空")
        if clean_name in (DEFAULT_GROUP_NAME, DEFAULT_GROUP_ID, "*"):
            raise ValueError(f"「{clean_name}」是系统保留群名")

        resolved_ids: list[str] = []
        unknown: list[str] = []
        with self._lock:
            for ref in member_ids:
                m = self.get_member(ref)
                if m is None:
                    unknown.append(str(ref))
                elif m["id"] != OPERATOR_ID and m["id"] not in resolved_ids:
                    resolved_ids.append(m["id"])
            if unknown:
                raise ValueError(f"找不到成员：{', '.join(unknown)}")

            creator = self.get_member(created_by)
            creator_id = creator["id"] if creator is not None else OPERATOR_ID
            if creator_id != OPERATOR_ID and creator_id not in resolved_ids:
                resolved_ids.append(creator_id)

            if not resolved_ids:
                raise ValueError("新建群聊至少需要包含 1 个对话成员")

            dup = self._conn.execute(
                "SELECT id FROM groups WHERE name = ?", (clean_name,)
            ).fetchone()
            if dup is not None:
                raise ValueError(f"已存在同名群聊「{clean_name}」")

            gid = f"g_{uuid.uuid4().hex[:8]}"
            ts = now_ms()
            self._conn.execute(
                """
                INSERT INTO groups(id, name, announcement, member_ids_json, created_by, created_at_ms, is_default)
                VALUES (?, ?, ?, ?, ?, ?, 0)
                """,
                (gid, clean_name, str(announcement or "").strip(), json.dumps(resolved_ids), creator_id, ts),
            )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM groups WHERE id = ?", (gid,)).fetchone()
            return self._row_to_group(row)

    def update_group(
        self,
        group_id: str,
        name: str | None = None,
        member_ids: Iterable[str] | None = None,
        announcement: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM groups WHERE id = ?", (group_id,)).fetchone()
            if row is None:
                raise KeyError(f"找不到群聊：{group_id}")
            is_default = bool(row["is_default"])

            new_name = row["name"]
            if name is not None:
                if is_default:
                    raise ValueError("不能重命名系统默认「全体」群")
                clean = str(name).strip()[:48]
                if not clean:
                    raise ValueError("群名不能为空")
                if clean != row["name"]:
                    dup = self._conn.execute(
                        "SELECT id FROM groups WHERE name = ? AND id != ?", (clean, group_id)
                    ).fetchone()
                    if dup is not None:
                        raise ValueError(f"已存在同名群聊「{clean}」")
                new_name = clean

            new_members_json = row["member_ids_json"]
            if member_ids is not None:
                if is_default:
                    raise ValueError("「全体」群成员由系统自动同步，不能手工修改")
                resolved: list[str] = []
                for ref in member_ids:
                    m = self.get_member(ref)
                    if m is None:
                        raise ValueError(f"找不到成员：{ref}")
                    if m["id"] != OPERATOR_ID and m["id"] not in resolved:
                        resolved.append(m["id"])
                if not resolved:
                    raise ValueError("群聊至少需要包含 1 个对话成员")
                new_members_json = json.dumps(resolved)

            new_ann = row["announcement"] if announcement is None else str(announcement).strip()
            self._conn.execute(
                "UPDATE groups SET name = ?, member_ids_json = ?, announcement = ? WHERE id = ?",
                (new_name, new_members_json, new_ann, group_id),
            )
            self._conn.commit()
            updated = self._conn.execute("SELECT * FROM groups WHERE id = ?", (group_id,)).fetchone()
            return self._row_to_group(updated)

    def delete_group(self, group_id: str) -> bool:
        with self._lock:
            row = self._conn.execute("SELECT is_default FROM groups WHERE id = ?", (group_id,)).fetchone()
            if row is None:
                return False
            if row["is_default"]:
                raise ValueError("不能删除系统默认「全体」群")
            self._conn.execute("DELETE FROM groups WHERE id = ?", (group_id,))
            self._conn.commit()
            return True

    # ── Messages & Deliveries ────────────────────────────────────────────────

    def _row_to_message(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "group_id": row["group_id"],
            "mode": row["mode"],
            "sender_id": row["sender_id"],
            "content": row["content"],
            "visible_to": json.loads(row["visible_to_json"]),
            "excluded": json.loads(row["excluded_json"]),
            "wake_targets": json.loads(row["wake_targets_json"]),
            "delivery_status": json.loads(row["delivery_status_json"]),
            "created_at_ms": row["created_at_ms"],
        }

    def insert_message_and_deliveries(
        self,
        *,
        group_id: str,
        mode: str,
        sender_id: str,
        content: str,
        visible_to: list[str],
        excluded: list[str],
        wake_targets: list[str],
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Persist one message and enqueue deliveries strictly for wake_targets ONLY."""
        msg_id = f"m_{uuid.uuid4().hex[:12]}"
        ts = now_ms()
        delivery_status = {tid: "queued" for tid in wake_targets}
        created_deliveries: list[dict[str, Any]] = []

        with self._lock:
            self._conn.execute(
                """
                INSERT INTO messages(
                    id, group_id, mode, sender_id, content,
                    visible_to_json, excluded_json, wake_targets_json,
                    delivery_status_json, created_at_ms
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    msg_id,
                    group_id,
                    mode,
                    sender_id,
                    content,
                    json.dumps(visible_to),
                    json.dumps(excluded),
                    json.dumps(wake_targets),
                    json.dumps(delivery_status),
                    ts,
                ),
            )
            for target_id in wake_targets:
                target = self.get_member(target_id)
                if target is None or target["id"] == OPERATOR_ID:
                    continue
                did = f"del_{uuid.uuid4().hex[:12]}"
                self._conn.execute(
                    """
                    INSERT INTO deliveries(
                        id, message_id, target_member_id, target_kind,
                        target_external_id, status, error, created_at_ms, updated_at_ms
                    ) VALUES (?, ?, ?, ?, ?, 'queued', '', ?, ?)
                    """,
                    (
                        did,
                        msg_id,
                        target["id"],
                        target["kind"],
                        target["external_id"],
                        ts,
                        ts,
                    ),
                )
                created_deliveries.append(
                    {
                        "delivery_id": did,
                        "message_id": msg_id,
                        "target_member_id": target["id"],
                        "target_kind": target["kind"],
                        "target_external_id": target["external_id"],
                    }
                )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM messages WHERE id = ?", (msg_id,)).fetchone()
            return self._row_to_message(row), created_deliveries

    def list_messages(
        self,
        group_id: str,
        viewer_id: str = OPERATOR_ID,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Hard server-side visibility filtering.

        Only #0 (operator) has God-View; every other member ONLY receives
        messages whose `visible_to` explicitly contains `viewer_id`.
        """
        cap = max(1, min(int(limit), 500))
        resolved_viewer = OPERATOR_ID
        if viewer_id and viewer_id != OPERATOR_ID:
            m = self.get_member(viewer_id)
            resolved_viewer = m["id"] if m is not None else str(viewer_id)

        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM messages
                WHERE group_id = ?
                ORDER BY created_at_ms DESC
                LIMIT ?
                """,
                (group_id, cap * 3 if resolved_viewer != OPERATOR_ID else cap),
            ).fetchall()

        msgs = [self._row_to_message(r) for r in rows]
        if resolved_viewer != OPERATOR_ID:
            msgs = [m for m in msgs if resolved_viewer in m["visible_to"]]
        msgs = msgs[:cap]
        msgs.reverse()
        return msgs

    def get_message(self, message_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM messages WHERE id = ?", (message_id,)
            ).fetchone()
            return self._row_to_message(row) if row is not None else None

    def search_messages(
        self,
        query: str,
        *,
        viewer_id: str = OPERATOR_ID,
        group_id: str | None = None,
        limit: int = 40,
    ) -> list[dict[str, Any]]:
        """Case-insensitive substring search across messages respecting hard visibility isolation."""
        clean_q = str(query or "").strip()
        if not clean_q:
            return []
        cap = max(1, min(int(limit), 100))
        resolved_viewer = OPERATOR_ID
        if viewer_id and viewer_id != OPERATOR_ID:
            m = self.get_member(viewer_id)
            resolved_viewer = m["id"] if m is not None else str(viewer_id)

        like_pat = f"%{clean_q}%"
        with self._lock:
            if group_id:
                grp = self.resolve_group(group_id)
                gid = grp["id"] if grp is not None else group_id
                rows = self._conn.execute(
                    """
                    SELECT * FROM messages
                    WHERE group_id = ? AND LOWER(content) LIKE LOWER(?)
                    ORDER BY created_at_ms DESC
                    LIMIT ?
                    """,
                    (gid, like_pat, cap * 3 if resolved_viewer != OPERATOR_ID else cap),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT * FROM messages
                    WHERE LOWER(content) LIKE LOWER(?)
                    ORDER BY created_at_ms DESC
                    LIMIT ?
                    """,
                    (like_pat, cap * 3 if resolved_viewer != OPERATOR_ID else cap),
                ).fetchall()
        msgs = [self._row_to_message(r) for r in rows]
        if resolved_viewer != OPERATOR_ID:
            msgs = [m for m in msgs if resolved_viewer in m["visible_to"]]
        return msgs[:cap]

    def claim_queued_deliveries_for_kind(self, target_kind: str, limit: int = 20) -> list[dict[str, Any]]:
        """Fetch queued deliveries for DSH plugin dispatch and mark them 'dispatching'."""
        ts = now_ms()
        with self._lock:
            # Recover any stale 'dispatching' rows older than 30s (e.g. plugin crashed mid-delivery).
            self._conn.execute(
                """
                UPDATE deliveries SET status = 'queued', updated_at_ms = ?
                WHERE target_kind = ? AND status = 'dispatching' AND updated_at_ms < ?
                """,
                (ts, target_kind, ts - 30_000),
            )
            rows = self._conn.execute(
                """
                SELECT d.id AS delivery_id, d.message_id, d.target_member_id,
                       d.target_kind, d.target_external_id, d.created_at_ms,
                       m.group_id, m.mode, m.sender_id, m.content,
                       m.visible_to_json, m.excluded_json
                FROM deliveries d
                JOIN messages m ON m.id = d.message_id
                WHERE d.target_kind = ? AND d.status = 'queued'
                ORDER BY d.created_at_ms ASC
                LIMIT ?
                """,
                (target_kind, limit),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                self._conn.execute(
                    "UPDATE deliveries SET status = 'dispatching', updated_at_ms = ? WHERE id = ?",
                    (ts, r["delivery_id"]),
                )
                out.append(self._enrich_delivery_row(r))
            self._conn.commit()
            return out

    def consume_deliveries_for_member(
        self,
        member_id: str,
        new_status: str = "woken",
        mark_consumed: bool = True,
    ) -> list[dict[str, Any]]:
        """Consume queued deliveries for ONE specific member (Antigravity watch/inbox)."""
        ts = now_ms()
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT d.id AS delivery_id, d.message_id, d.target_member_id,
                       d.target_kind, d.target_external_id, d.created_at_ms,
                       m.group_id, m.mode, m.sender_id, m.content,
                       m.visible_to_json, m.excluded_json
                FROM deliveries d
                JOIN messages m ON m.id = d.message_id
                WHERE d.target_member_id = ? AND d.status = 'queued'
                ORDER BY d.created_at_ms ASC
                """,
                (member_id,),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                item = self._enrich_delivery_row(r)
                out.append(item)
                if mark_consumed:
                    self._conn.execute(
                        "UPDATE deliveries SET status = ?, updated_at_ms = ? WHERE id = ?",
                        (new_status, ts, r["delivery_id"]),
                    )
                    self._update_message_delivery_status_unlocked(
                        r["message_id"], r["target_member_id"], new_status
                    )
            if mark_consumed and rows:
                self._conn.commit()
            return out

    def ack_delivery(self, delivery_id: str, status: str, error: str = "") -> dict[str, Any] | None:
        clean_status = status if status in ("delivered", "woken", "failed", "queued") else "delivered"
        ts = now_ms()
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM deliveries WHERE id = ?", (delivery_id,)
            ).fetchone()
            if row is None:
                return None
            self._conn.execute(
                "UPDATE deliveries SET status = ?, error = ?, updated_at_ms = ? WHERE id = ?",
                (clean_status, str(error or "")[:400], ts, delivery_id),
            )
            self._update_message_delivery_status_unlocked(
                row["message_id"], row["target_member_id"], clean_status
            )
            self._conn.commit()
            return {
                "delivery_id": delivery_id,
                "message_id": row["message_id"],
                "target_member_id": row["target_member_id"],
                "status": clean_status,
                "error": str(error or "")[:400],
            }

    def _update_message_delivery_status_unlocked(
        self, message_id: str, target_member_id: str, status: str
    ) -> None:
        row = self._conn.execute(
            "SELECT delivery_status_json FROM messages WHERE id = ?", (message_id,)
        ).fetchone()
        if row is None:
            return
        ds = json.loads(row["delivery_status_json"])
        ds[target_member_id] = status
        self._conn.execute(
            "UPDATE messages SET delivery_status_json = ? WHERE id = ?",
            (json.dumps(ds), message_id),
        )

    def claim_queued_deliveries_for_desktop(
        self,
        kinds: Iterable[str] = ("gemini", "antigravity"),
        *,
        skip_watching_antigravity: bool = True,
        max_age_ms: int = 180_000,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Claim queued deliveries for NexusDesk Desktop UIA dispatch (Gemini & unwatched Antigravity)."""
        clean_kinds = [str(k).strip().lower() for k in kinds if str(k).strip().lower() in ("gemini", "antigravity")]
        if not clean_kinds:
            return []
        ts = now_ms()
        cutoff_ms = ts - max(10_000, int(max_age_ms))
        placeholders = ",".join("?" for _ in clean_kinds)
        with self._lock:
            # Recover stale 'dispatching' rows older than 45s (e.g. desktop restarted mid-dispatch)
            self._conn.execute(
                f"""
                UPDATE deliveries SET status = 'queued', updated_at_ms = ?
                WHERE target_kind IN ({placeholders}) AND status = 'dispatching' AND updated_at_ms < ?
                """,
                (ts, *clean_kinds, ts - 45_000),
            )
            watch_clause = "AND (d.target_kind != 'antigravity' OR COALESCE(mem.watching, 0) = 0)" if skip_watching_antigravity else ""
            rows = self._conn.execute(
                f"""
                SELECT d.id AS delivery_id, d.message_id, d.target_member_id,
                       d.target_kind, d.target_external_id, d.created_at_ms,
                       m.group_id, m.mode, m.sender_id, m.content,
                       m.visible_to_json, m.excluded_json
                FROM deliveries d
                JOIN messages m ON m.id = d.message_id
                LEFT JOIN members mem ON mem.id = d.target_member_id
                WHERE d.target_kind IN ({placeholders}) AND d.status = 'queued'
                  AND d.created_at_ms >= ?
                {watch_clause}
                ORDER BY d.created_at_ms ASC
                LIMIT ?
                """,
                (*clean_kinds, cutoff_ms, int(limit)),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                self._conn.execute(
                    "UPDATE deliveries SET status = 'dispatching', updated_at_ms = ? WHERE id = ?",
                    (ts, r["delivery_id"]),
                )
                out.append(self._enrich_delivery_row(r))
            self._conn.commit()
            return out

    def _enrich_delivery_row(self, row: sqlite3.Row) -> dict[str, Any]:
        sender = self.get_member(row["sender_id"])
        target = self.get_member(row["target_member_id"])
        group = self.resolve_group(row["group_id"]) if not str(row["group_id"]).startswith("dm:") else None
        group_name = group["name"] if group is not None else "私聊"
        visible_to = json.loads(row["visible_to_json"])
        excluded = json.loads(row["excluded_json"])
        return {
            "delivery_id": row["delivery_id"],
            "message_id": row["message_id"],
            "target_member_id": row["target_member_id"],
            "target_kind": row["target_kind"],
            "target_external_id": row["target_external_id"],
            "target_title": target["title"] if target is not None else row["target_member_id"],
            "target_display_name": target["display_name"] if target is not None else row["target_member_id"],
            "group_id": row["group_id"],
            "group_name": group_name,
            "mode": row["mode"],
            "sender_id": row["sender_id"],
            "sender_title": sender["display_name"] if sender is not None else row["sender_id"],
            "content": row["content"],
            "visible_to": visible_to,
            "excluded": excluded,
            "created_at_ms": row["created_at_ms"],
        }

    def stats(self) -> dict[str, int]:
        with self._lock:
            m_cnt = self._conn.execute("SELECT COUNT(*) FROM members").fetchone()[0]
            g_cnt = self._conn.execute("SELECT COUNT(*) FROM groups").fetchone()[0]
            msg_cnt = self._conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
            return {
                "members_count": int(m_cnt),
                "groups_count": int(g_cnt),
                "messages_count": int(msg_cnt),
            }
