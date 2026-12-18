# NexusDesk Architecture & API Contract (v1.0)

Project root: `<repo-root>` (e.g. `nexus-desk/`)
Data directory (default): `%USERPROFILE%\.nexus-desk` (overridable via `NEXUS_DATA_DIR`)
Hub URL (default): `http://127.0.0.1:19840` (overridable via `NEXUS_HUB_URL`)
Node.js runtime: system `node` (v20+) or DeepSeek Harness bundled Node (`%LOCALAPPDATA%\Programs\DeepSeek Harness\resources\runtime\primary-runtime\dependencies\node\bin\node.exe`)

## 1. Directory Layout

```text
nexus-desk/
├── CONTRACT.md
├── hub/
│   ├── __init__.py
│   ├── store.py          # SQLite WAL persistence (members, groups, messages, deliveries)
│   ├── broker.py         # Selective visibility router + SSE pubsub + DSH/AGY long-poll waiters
│   ├── server.py         # ThreadingHTTPServer (runnable standalone OR embedded in desktop thread)
│   └── tests/
│       └── test_hub.py   # Comprehensive pytest/unittest suite for isolation & routing
├── plugins/
│   ├── dsh-nexus-hub/    # DSH Cordis plugin (zero external deps, ESM Node 24)
│   │   ├── package.json
│   │   ├── cordis.patch.yml
│   │   └── lib/
│   │       └── index.js
│   └── agy-nexus-hub/    # Antigravity plugin (MCP stdio server + watch sentinel + skill/rules)
│       ├── plugin.json
│       ├── mcp_config.json
│       ├── src/
│       │   ├── server.mjs
│       │   └── watch.mjs
│       └── skills/
│           └── nexus-hub/
│               └── SKILL.md
├── desktop/
│   ├── __init__.py
│   ├── win32_host.py     # Win32 HWND discovery, DWM border compensation, Sync-Dock + SetParent modes
│   ├── hub_client.py     # Background Qt HTTP/SSE client talking to Hub
│   ├── chat_panel.py     # Native PySide6 Group Chat UI (groups, create/edit, selective chips, god/member view)
│   ├── main_window.py    # Multi-pane split-tree workbench (Top DSH / Bottom AGY / Right Chat, close->fullscreen)
│   ├── app.py            # Main entry point (auto-starts Hub in-process if not already running)
│   └── tests/
│       └── test_layout_and_host.py
├── scripts/
│   ├── install_plugins.py # Safely installs dsh-nexus-hub into DSH & agy-nexus-hub into Antigravity (with backups)
│   └── launch_nexus.pyw   # Windowless Windows launcher + desktop shortcut creator
└── README.md
```

## 2. Core Data Model & Invariants

### 2.1 Members
- `#0`: Built-in Operator (`kind="operator"`, `external_id="@operator"`, `title="操控者"`). Always exists.
- `#D1`, `#D2`, ...: DSH sessions (`kind="dsh"`, `external_id=<dsh sessionId>`). Permanent monotonically increasing numbers, never recycled.
- `#A1`, `#A2`, ...: Antigravity conversations (`kind="antigravity"`, `external_id=<ag conversationId>`). Permanent monotonically increasing numbers, never recycled.
- Fields: `id`, `kind`, `external_id`, `title`, `workspace`, `running` (bool), `watching` (bool), `online` (bool), `color` (golden-angle HSL), `created_at_ms`, `last_seen_ms`.

### 2.2 Groups
- `all`: Built-in default group (`name="全体"`, `is_default=true`). Dynamically covers all non-archived `#D*` and `#A*` members.
- `g_<8hex>`: Persistent custom groups (`name` unique, `member_ids: string[]`, `announcement: string`, `created_by: string`, `created_at_ms: int`, `is_default=false`).

### 2.3 Messages & Hard Selective Visibility
Every message record has:
- `id`: `"m_<12hex>"`
- `group_id`: `"all"` | `"g_<8hex>"` | `"dm:<lo>:<hi>"`
- `mode`: `"group"` | `"direct"`
- `sender_id`: `"#0"` | `"#D1"` | `"#A1"` ...
- `content`: string (max 64KB)
- `visible_to`: JSON string[] — exact allowlist of member IDs allowed to see the message (always includes `#0` and `sender_id`).
- `excluded`: JSON string[] — group members excluded from seeing this message.
- `wake_targets`: JSON string[] — members to actively deliver/wake (`[m for m in visible_to if m not in ("#0", sender_id)]` when `wake=true`, else `[]`).
- `delivery_status`: JSON dict `{ "<member_id>": "queued"|"delivered"|"woken"|"failed" }`.
- `created_at_ms`: int

**Invariants**:
1. **Hard Read Isolation**: `GET /api/groups/<group_id>/messages?viewer_id=<id>` MUST ONLY return messages where `<id>` is in `visible_to` (unless `viewer_id == "#0"`).
2. **Hard Zero-Wakeup Isolation**: Only members in `wake_targets` get queued for DSH delivery or wake up an Antigravity `/api/watch` listener. Excluded members receive ZERO events and ZERO wakeups.

## 3. REST & SSE Endpoints (`http://127.0.0.1:19840`)

- `GET /api/health` -> `{ ok, version, data_dir, members_count, groups_count, dsh_connected }`
- `GET /api/state?viewer_id=#0` -> `{ members, groups, dsh_connected, server_time_ms }`
- `POST /api/members/register` -> body `{ kind, external_id, title?, workspace?, running? }` -> `{ ok, member }`
- `POST /api/members/<member_id>/rename` -> body `{ title }` -> `{ ok, member }`
- `POST /api/dsh/sync` -> body `{ sessions: [{ external_id, title, workspace, running }] }` -> `{ ok, members }`
- `GET /api/dsh/deliver-poll?timeout=25` -> long-poll returning `{ deliveries: [{ delivery_id, target_member_id, target_external_id, message, group_id, group_name, sender_id, sender_title, visible_to, excluded }] }`
- `POST /api/dsh/deliver-ack` -> body `{ delivery_id, status: "delivered"|"failed", error? }` -> `{ ok }`
- `GET /api/watch?member_id=#A1&timeout=30` -> long-poll for Antigravity watcher. Marks `watching=true` while active. Returns `{ ok, member_id, messages: [...] }` immediately if pending wake messages exist (and marks them `woken`), else waits up to `timeout` seconds and returns `{ ok, member_id, messages: [] }`.
- `GET /api/inbox?member_id=#A1&mark_read=1` -> returns unread wake/queued messages for `member_id`.
- `GET /api/groups` -> `{ groups: [...] }`
- `POST /api/groups` -> body `{ name, member_ids: string[], announcement?, created_by? }` -> `{ ok, group }`
- `PATCH /api/groups/<group_id>` -> body `{ name?, member_ids?, announcement? }` -> `{ ok, group }`
- `DELETE /api/groups/<group_id>` -> `{ ok }`
- `GET /api/groups/<group_id>/messages?viewer_id=#0&limit=200` -> `{ ok, group_id, viewer_id, messages: [...] }`
- `GET /api/direct/<member_a>/<member_b>/messages?viewer_id=#0&limit=200` -> `{ ok, group_id, viewer_id, messages: [...] }`
- `POST /api/messages` -> body `{ group_id?, mode?, to?, sender_id, content, visible_to?: string[], exclude?: string[], wake?: bool }` -> `{ ok, message }`
- `GET /api/events` -> `text/event-stream` pushing JSON events `{ type: "member_updated"|"group_updated"|"message_created"|"delivery_updated"|"ping", data: ... }`
