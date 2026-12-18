"""Direct local conversation discovery for DSH, Antigravity, and Gemini.

Reads standard user-space storage files on disk (read-only) so NexusDesk immediately
displays real conversation names from all 3 apps on startup without waiting for plugin
restarts:
  - DSH:         ~/.dsh/storages/workspace.json + session_projcache/sessions/*.json
  - Antigravity: ~/.gemini/antigravity/conversation_summaries.db + annotations/*.pbtxt
  - Gemini:      Default #G1 desktop slot synced with live Gemini.exe window title
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any


def _unescape_pbtxt_string(raw: str) -> str:
    """Decode protobuf text-format octal-escaped UTF-8 bytes like \\346\\250\\241\\350\\214\\203."""
    out = bytearray()
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch == "\\" and i + 1 < n:
            nxt = raw[i + 1]
            # 3-digit octal escape
            if i + 3 < n and all(c in "01234567" for c in raw[i + 1 : i + 4]):
                out.append(int(raw[i + 1 : i + 4], 8))
                i += 4
                continue
            esc_map = {"n": 10, "r": 13, "t": 9, '"': 34, "'": 39, "\\": 92}
            if nxt in esc_map:
                out.append(esc_map[nxt])
                i += 2
                continue
        out.extend(ch.encode("utf-8"))
        i += 1
    return out.decode("utf-8", errors="replace").strip()


def discover_dsh_sessions(limit: int = 35) -> list[dict[str, Any]]:
    """Read active non-archived DSH workspace sessions and their real titles from disk."""
    dsh_home = Path(os.environ.get("DSH_HOME") or (Path.home() / ".dsh"))
    ws_file = dsh_home / "storages" / "workspace.json"
    pc_dir = dsh_home / "storages" / "session_projcache" / "sessions"
    if not ws_file.exists():
        return []

    try:
        ws_data = json.loads(ws_file.read_text(encoding="utf-8"))
    except Exception:
        return []

    archived = set(ws_data.get("global", {}).get("archivedSessionIds") or [])
    workspaces = ws_data.get("tables", {}).get("workspaces") or {}

    active_ids: dict[str, str] = {}  # sid -> workspace path
    for wobj in workspaces.values():
        if not isinstance(wobj, dict):
            continue
        wpath = str(wobj.get("path") or "")
        for sid in wobj.get("sessionIds") or []:
            if isinstance(sid, str) and sid not in archived:
                active_ids[sid] = wpath

    records: list[tuple[float, dict[str, Any]]] = []
    for sid, wpath in active_ids.items():
        pc_file = pc_dir / f"{sid}.json"
        title = ""
        cwd = wpath
        mtime = 0.0
        if pc_file.exists():
            try:
                mtime = pc_file.stat().st_mtime
                obj = json.loads(pc_file.read_text(encoding="utf-8"))
                rec = obj.get("record") or {}
                rows = rec.get("rows") or {}
                ident = rec.get("identity") or {}
                if isinstance(ident.get("cwd"), str) and ident["cwd"]:
                    cwd = ident["cwd"]
                t_row = rows.get("title")
                if isinstance(t_row, dict) and isinstance(t_row.get("val"), str) and t_row["val"].strip():
                    title = t_row["val"].strip()
                if not title:
                    tsnap = rows.get("titleSnapshot")
                    if isinstance(tsnap, dict) and isinstance(tsnap.get("val"), str) and tsnap["val"].strip():
                        title = tsnap["val"].strip()
            except Exception:
                pass
        if not title:
            short = sid[8:16] if sid.startswith("session-") else sid[:8]
            title = f"DSH 会话 {short}"
        records.append(
            (
                mtime,
                {
                    "external_id": sid,
                    "title": title[:80],
                    "workspace": cwd,
                    "running": False,
                },
            )
        )

    records.sort(key=lambda x: x[0], reverse=True)
    return [item for _, item in records[:limit]]


def _load_agy_annotations(ann_dir: Path) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    if not ann_dir.exists():
        return result
    title_re = re.compile(r'title:\s*"((?:\\.|[^"\\])*)"')
    archived_re = re.compile(r"\barchived:\s*true\b")
    for f in ann_dir.glob("*.pbtxt"):
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
            m = title_re.search(text)
            title = _unescape_pbtxt_string(m.group(1)) if m else ""
            archived = bool(archived_re.search(text))
            result[f.stem] = {"title": title, "archived": archived, "mtime": f.stat().st_mtime}
        except Exception:
            continue
    return result


def discover_antigravity_conversations(limit: int = 35) -> list[dict[str, Any]]:
    """Read real non-archived top-level Antigravity conversations & titles from disk."""
    agy_dir = Path.home() / ".gemini" / "antigravity"
    ann_map = _load_agy_annotations(agy_dir / "annotations")
    db_path = agy_dir / "conversation_summaries.db"

    found: dict[str, tuple[float, dict[str, Any]]] = {}

    if db_path.exists():
        conn = None
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0)
            rows = conn.execute(
                """
                SELECT conversation_id, title, preview, project_id, not_fully_idle,
                       strftime('%s', last_modified_time) AS ts
                FROM conversation_summaries
                WHERE (parent_conversation_id IS NULL OR parent_conversation_id = '')
                  AND killed = 0
                ORDER BY last_modified_time DESC
                LIMIT ?
                """,
                (limit * 2,),
            ).fetchall()
            for cid, db_title, preview, project_id, not_idle, ts in rows:
                cid = str(cid or "").strip()
                if not cid:
                    continue
                ann = ann_map.get(cid)
                if ann and ann.get("archived"):
                    continue
                title = (
                    (ann.get("title") if ann else "")
                    or str(db_title or "").strip()
                    or str(preview or "").strip().splitlines()[0][:36]
                    or f"Antigravity {cid[:8]}"
                )
                score = float(ts or 0)
                if ann and ann.get("mtime", 0) > score:
                    score = float(ann["mtime"])
                found[cid] = (
                    score,
                    {
                        "external_id": cid,
                        "title": title[:80],
                        "workspace": str(project_id or ""),
                        "running": bool(not_idle),
                    },
                )
        except Exception:
            pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    # Also include recent non-archived annotations even if not yet flushed into summaries DB
    for cid, ann in ann_map.items():
        if ann.get("archived") or cid in found:
            continue
        if ann.get("title"):
            found[cid] = (
                float(ann.get("mtime", 0)),
                {
                    "external_id": cid,
                    "title": ann["title"][:80],
                    "workspace": "",
                    "running": False,
                },
            )

    ordered = sorted(found.values(), key=lambda x: x[0], reverse=True)
    return [item for _, item in ordered[:limit]]


def discover_gemini_sessions(live_window_title: str = "", window_running: bool = False) -> list[dict[str, Any]]:
    """Ensure the primary local Google Gemini Silent Helper (#G1) is registered."""
    clean_title = (live_window_title or "").strip()
    if clean_title.lower() in ("", "gemini", "google gemini"):
        title = "Gemini 后台小助手（思考完自动回传）"
    else:
        title = f"Gemini 小助手 · {clean_title[:56]}"
    return [
        {
            "external_id": "gemini-desktop-main",
            "title": title,
            "workspace": "Gemini Desktop",
            "running": bool(window_running),
        }
    ]
