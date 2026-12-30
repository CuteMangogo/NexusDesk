// NexusDesk · DSH Companion Plugin (ESM, zero external dependencies)
//
// Connects DeepSeek Harness sessions bidirectionally to NexusDesk Hub (127.0.0.1:19840):
//   1. Syncs DSH sessions (live + cold, excluding archived) to Hub so they get permanent #D1.. IDs.
//   2. Long-polls /api/dsh/deliver-poll and injects incoming messages from Antigravity / Operator /
//      other DSH sessions directly into the target session via sessionController.resolveAgent().
//   3. Registers nexus_* tools so DSH sessions can proactively message Antigravity (#A*) or
//      other DSH sessions (#D*) with selective visibility (visible_to / exclude) & custom groups.
//
// IMPORTANT: Never import @deepseek-ai/* here (same safety rule as dsh-workspace-chat).

import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { randomUUID } from 'node:crypto';

export const name = 'dsh-nexus-hub';
export const inject = ['sessions', 'agents', 'tools', 'systemPrompt'];

const HUB_URL = (process.env.NEXUS_HUB_URL || 'http://127.0.0.1:19840').replace(/\/+$/, '');
const DIAG_LOG = process.env.NEXUS_DSH_DIAG || path.join(os.tmpdir(), 'dsh-nexus-hub.log');
const DIAG_MAX_BYTES = 256 * 1024;
const DIAG_KEEP_BYTES = 128 * 1024;
const OFFLINE_BACKOFF_BASE_MS = 5000;
const OFFLINE_BACKOFF_MAX_MS = 30000;
const ONLINE_POLL_MS = 5000;
const ONLINE_HEARTBEAT_MS = 20000;
const PROJCACHE_TTL_MS = 60000;

let diagWriteCount = 0;

function trimDiagLogIfNeeded() {
  try {
    const st = fs.statSync(DIAG_LOG);
    if (st.size <= DIAG_MAX_BYTES) return;
    const keep = Math.min(st.size, DIAG_KEEP_BYTES);
    const fd = fs.openSync(DIAG_LOG, 'r');
    try {
      const buf = Buffer.allocUnsafe(keep);
      fs.readSync(fd, buf, 0, keep, st.size - keep);
      let text = buf.toString('utf8');
      const nl = text.indexOf('\n');
      if (nl !== -1 && nl < text.length - 1) text = text.slice(nl + 1);
      fs.writeFileSync(DIAG_LOG, text, 'utf8');
    } finally {
      fs.closeSync(fd);
    }
  } catch {
    // ignore log rotation failures
  }
}

function diag(msg) {
  try {
    if (diagWriteCount === 0 || diagWriteCount % 25 === 0) {
      trimDiagLogIfNeeded();
    }
    diagWriteCount += 1;
    fs.appendFileSync(DIAG_LOG, `[${new Date().toISOString()}] ${msg}\n`);
  } catch {
    // diagnostics must never crash DSH
  }
}

function nextBackoffMs(currentMs) {
  if (!Number.isFinite(currentMs) || currentMs < OFFLINE_BACKOFF_BASE_MS) {
    return OFFLINE_BACKOFF_BASE_MS;
  }
  return Math.min(OFFLINE_BACKOFF_MAX_MS, currentMs * 2);
}

function sleep(ms, signal) {
  return new Promise((resolve) => {
    if (signal?.aborted) return resolve();
    const t = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(t);
      resolve();
    };
    signal?.addEventListener('abort', onAbort, { once: true });
  });
}

async function hubFetch(endpoint, { method = 'GET', body = undefined, timeoutMs = 8000, signal = undefined } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const onParentAbort = () => controller.abort();
  signal?.addEventListener('abort', onParentAbort, { once: true });
  try {
    const res = await fetch(`${HUB_URL}${endpoint}`, {
      method,
      headers: body !== undefined ? { 'Content-Type': 'application/json' } : undefined,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });
    const text = await res.text();
    let parsed = {};
    try {
      parsed = text ? JSON.parse(text) : {};
    } catch {
      parsed = { ok: false, error: text.slice(0, 300) };
    }
    if (!res.ok) {
      throw new Error(parsed.error || `HTTP ${res.status}`);
    }
    return parsed;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort', onParentAbort);
  }
}

// ── DSH Session Inspection (mirrors dsh-workspace-chat safely) ─────────────

function archivedSessionIdsOf(ctx) {
  try {
    const ids = ctx.get?.('workspaceRegistry')?.archivedSessionIds;
    return Array.isArray(ids) ? new Set(ids) : new Set();
  } catch {
    return new Set();
  }
}

function resolveTitleFromEvents(events) {
  let latest;
  let userTitle;
  for (const ev of events ?? []) {
    if (ev?.type !== 'session/title') continue;
    const title = ev?.data?.title;
    if (typeof title !== 'string' || title.trim() === '') continue;
    latest = title.trim();
    if (ev?.data?.source?.kind === 'user') userTitle = title.trim();
  }
  return userTitle ?? latest;
}

function projectedTitleOf(ctx, entry) {
  try {
    const snap = entry.live
      ? ctx.get?.('sessionProjections')?.snapshot?.(entry.session, ['title'])
      : ctx.get?.('sessionProjectionCache')?.cachedSnapshot?.(entry.header, ['title']);
    const t = snap?.values?.title;
    return typeof t === 'string' && t.trim() !== '' ? t.trim() : undefined;
  } catch {
    return undefined;
  }
}

const projcacheTitleMemo = new Map(); // sessionId -> { title: string | undefined, checkedAt: number, mtimeMs: number }

function readProjcacheTitle(sessionId) {
  const now = Date.now();
  const cached = projcacheTitleMemo.get(sessionId);
  if (cached && now - cached.checkedAt < PROJCACHE_TTL_MS) {
    return cached.title;
  }
  try {
    const home = process.env.DSH_HOME || path.join(os.homedir(), '.dsh');
    const file = path.join(home, 'storages', 'session_projcache', 'sessions', `${sessionId}.json`);
    let st;
    try {
      st = fs.statSync(file);
    } catch {
      projcacheTitleMemo.set(sessionId, { title: undefined, checkedAt: now, mtimeMs: -1 });
      return undefined;
    }
    if (cached && cached.mtimeMs === st.mtimeMs) {
      cached.checkedAt = now;
      return cached.title;
    }
    const obj = JSON.parse(fs.readFileSync(file, 'utf8'));
    const val = obj?.record?.rows?.title?.val || obj?.record?.rows?.titleSnapshot?.val;
    const title = typeof val === 'string' && val.trim() !== '' ? val.trim() : undefined;
    projcacheTitleMemo.set(sessionId, { title, checkedAt: now, mtimeMs: st.mtimeMs });
    if (projcacheTitleMemo.size > 500) {
      const oldestKey = projcacheTitleMemo.keys().next().value;
      if (oldestKey !== undefined) projcacheTitleMemo.delete(oldestKey);
    }
    return title;
  } catch {
    projcacheTitleMemo.set(sessionId, { title: undefined, checkedAt: now, mtimeMs: -1 });
    return undefined;
  }
}

function buildSessionsSignature(sessions) {
  return sessions
    .map((s) => `${s.external_id}\0${s.title}\0${s.workspace}\0${s.running ? 1 : 0}`)
    .sort()
    .join('\n');
}

function activeWorkspaceSessionIdsOf(ctx) {
  try {
    const reg = ctx.get?.('workspaceRegistry');
    if (!reg || typeof reg.list !== 'function') return undefined;
    const archived = new Set(reg.archivedSessionIds ?? []);
    const ids = new Set();
    for (const ws of reg.list()) {
      for (const sid of ws?.sessionIds ?? []) {
        if (typeof sid === 'string' && !archived.has(sid)) ids.add(sid);
      }
    }
    return ids.size > 0 ? ids : undefined;
  } catch {
    return undefined;
  }
}

async function collectDshSessions(ctx, signal) {
  const byId = new Map();
  const activeIds = activeWorkspaceSessionIdsOf(ctx);
  for (const session of ctx.sessions?.list?.() ?? []) {
    const events = typeof session.snapshotEvents === 'function' ? session.snapshotEvents() : undefined;
    const running = ctx.agents?.get?.(session.id)?.status === 'running';
    byId.set(session.id, {
      id: session.id,
      cwd: session.header?.cwd ?? '',
      header: session.header,
      session,
      events,
      live: true,
      running,
    });
  }
  const query = ctx.get?.('sessionQuery');
  if (typeof query?.listSessions === 'function') {
    try {
      for (const rec of await query.listSessions(signal)) {
        const id = rec?.header?.id;
        if (typeof id !== 'string' || byId.has(id)) continue;
        if (activeIds && !activeIds.has(id)) continue;
        byId.set(id, {
          id,
          cwd: rec.header?.cwd ?? '',
          header: rec.header,
          live: false,
          running: false,
        });
      }
    } catch (err) {
      diag(`listSessions warning: ${err?.message ?? err}`);
    }
  }
  const archived = archivedSessionIdsOf(ctx);
  for (const id of archived) byId.delete(id);

  const out = [];
  for (const entry of byId.values()) {
    const short = entry.id.startsWith('session-') ? entry.id.slice(8, 16) : entry.id.slice(0, 8);
    const title =
      resolveTitleFromEvents(entry.events) ??
      projectedTitleOf(ctx, entry) ??
      readProjcacheTitle(entry.id) ??
      `DSH 会话 ${short}`;
    out.push({
      external_id: entry.id,
      title,
      workspace: entry.cwd || '',
      running: Boolean(entry.running),
    });
  }
  return out;
}

async function deliverToDshSession(ctx, targetSessionId, text) {
  const controller = ctx.get?.('sessionController');
  if (!controller) throw new Error('sessionController 不可用');

  let agent = ctx.agents?.get?.(targetSessionId);
  if (!agent) {
    const resolved = await controller.resolveAgent(targetSessionId);
    if (resolved && 'error' in resolved) throw resolved.error;
    agent = resolved?.agent ?? ctx.agents?.get?.(targetSessionId);
  }
  if (!agent) throw new Error(`会话 ${targetSessionId} 无法唤醒`);

  const msg = {
    id: randomUUID(),
    role: 'user',
    content: [{ type: 'text', text }],
    source: { kind: 'agent-message', form: 'relay', senderSessionId: '@nexus-hub' },
  };
  const running = agent.status === 'running';
  if (running && typeof agent.steer === 'function') {
    agent.steer(msg);
  } else {
    agent.followup(msg);
  }
  if (typeof ctx.sessions?.flush === 'function' && agent.session) {
    await ctx.sessions.flush(agent.session);
  }
  return { queue: running ? 'steer' : 'followup' };
}

function formatIncomingDelivery(item) {
  const who = `${item.sender_id} ${item.sender_title || ''}`.trim();
  const vis = Array.isArray(item.visible_to) ? item.visible_to.filter((x) => x !== '#0').join(', ') : '';
  const scope =
    item.mode === 'direct'
      ? `NexusDesk 私聊 · 来自 ${who}`
      : `NexusDesk 群聊「${item.group_name || item.group_id}」 · 来自 ${who}${vis ? ` · 仅 ${vis} 可见` : ''}`;
  return `[${scope}]\n${item.content}`;
}

// ── Plugin Main Entry ──────────────────────────────────────────────────────

export function apply(ctx) {
  diag(`apply called (HUB_URL=${HUB_URL})`);
  const lifecycle = new AbortController();
  const sessionIdToMember = new Map(); // external_id -> member object
  let hubOnline = false;
  let wakeDeliveryWait = null;

  function notifyHubOnline() {
    hubOnline = true;
    if (typeof wakeDeliveryWait === 'function') {
      const fn = wakeDeliveryWait;
      wakeDeliveryWait = null;
      fn();
    }
  }

  function sleepInterruptible(ms, signal, onRegisterWake) {
    return new Promise((resolve) => {
      if (signal?.aborted) return resolve();
      const finish = () => {
        clearTimeout(t);
        signal?.removeEventListener('abort', finish);
        if (onRegisterWake) onRegisterWake(null);
        resolve();
      };
      const t = setTimeout(finish, ms);
      signal?.addEventListener('abort', finish, { once: true });
      if (onRegisterWake) onRegisterWake(finish);
    });
  }

  async function ensureSelfMember(exec) {
    const agent = exec?.agent;
    if (!agent?.id) throw new Error('此工具只能在 DSH 会话中调用');
    const cached = sessionIdToMember.get(agent.id);
    if (cached) return cached;
    const events = typeof agent.session?.snapshotEvents === 'function' ? agent.session.snapshotEvents() : [];
    const title = resolveTitleFromEvents(events) ?? `会话 ${agent.id.slice(0, 8)}`;
    const res = await hubFetch('/api/members/register', {
      method: 'POST',
      body: {
        kind: 'dsh',
        external_id: agent.id,
        title,
        workspace: agent.session?.header?.cwd ?? '',
        running: true,
      },
      signal: exec?.signal,
    });
    if (res.member) sessionIdToMember.set(agent.id, res.member);
    return res.member;
  }

  // ── Background Loop 1: Health Probe + Diff-Based Session Sync ────────────
  (async () => {
    let backoffMs = OFFLINE_BACKOFF_BASE_MS;
    let lastSyncSig = '';
    let lastSyncAt = 0;

    while (!lifecycle.signal.aborted) {
      try {
        // When offline, only run a lightweight health probe — NEVER scan sessions or disk!
        if (!hubOnline) {
          await hubFetch('/api/health', {
            method: 'GET',
            timeoutMs: 1500,
            signal: lifecycle.signal,
          });
          notifyHubOnline();
          backoffMs = OFFLINE_BACKOFF_BASE_MS;
          lastSyncSig = '';
          diag('Hub online (health probe succeeded)');
        }

        const sessions = await collectDshSessions(ctx, lifecycle.signal);
        const sig = buildSessionsSignature(sessions);
        const now = Date.now();
        if (sig !== lastSyncSig || now - lastSyncAt >= ONLINE_HEARTBEAT_MS) {
          const res = await hubFetch('/api/dsh/sync', {
            method: 'POST',
            body: { sessions },
            timeoutMs: 6000,
            signal: lifecycle.signal,
          });
          notifyHubOnline();
          backoffMs = OFFLINE_BACKOFF_BASE_MS;
          lastSyncSig = sig;
          lastSyncAt = now;
          for (const m of res.members ?? []) {
            if (m.kind === 'dsh') sessionIdToMember.set(m.external_id, m);
          }
        }
        await sleep(ONLINE_POLL_MS, lifecycle.signal);
      } catch (err) {
        if (lifecycle.signal.aborted) break;
        if (hubOnline) diag(`Hub offline during sync: ${err?.message ?? err}`);
        hubOnline = false;
        lastSyncSig = '';
        const waitMs = backoffMs;
        backoffMs = nextBackoffMs(backoffMs);
        await sleep(waitMs, lifecycle.signal);
      }
    }
  })();

  // ── Background Loop 2: Delivery Long-Poll (Exponential Backoff Offline) ──
  (async () => {
    let backoffMs = OFFLINE_BACKOFF_BASE_MS;

    while (!lifecycle.signal.aborted) {
      try {
        if (!hubOnline) {
          // Wait until Loop 1 detects Hub online (or backoff interval elapses) instead of hammering TCP
          const waitMs = backoffMs;
          backoffMs = nextBackoffMs(backoffMs);
          await sleepInterruptible(waitMs, lifecycle.signal, (fn) => {
            wakeDeliveryWait = fn;
          });
          if (lifecycle.signal.aborted) break;
          if (!hubOnline) continue;
        }

        const res = await hubFetch('/api/dsh/deliver-poll?timeout=25', {
          method: 'GET',
          timeoutMs: 32000,
          signal: lifecycle.signal,
        });
        hubOnline = true;
        backoffMs = OFFLINE_BACKOFF_BASE_MS;
        for (const item of res.deliveries ?? []) {
          try {
            const text = formatIncomingDelivery(item);
            await deliverToDshSession(ctx, item.target_external_id, text);
            await hubFetch('/api/dsh/deliver-ack', {
              method: 'POST',
              body: { delivery_id: item.delivery_id, status: 'delivered' },
              timeoutMs: 5000,
              signal: lifecycle.signal,
            });
            diag(`delivered ${item.message_id} -> ${item.target_member_id} (${item.target_external_id})`);
          } catch (delErr) {
            const msg = delErr?.message ?? String(delErr);
            diag(`deliver failed ${item.message_id} -> ${item.target_external_id}: ${msg}`);
            try {
              await hubFetch('/api/dsh/deliver-ack', {
                method: 'POST',
                body: { delivery_id: item.delivery_id, status: 'failed', error: msg },
                timeoutMs: 5000,
                signal: lifecycle.signal,
              });
            } catch {
              // ignore ack failure when hub unavailable
            }
          }
        }
      } catch (err) {
        if (lifecycle.signal.aborted) break;
        if (hubOnline) diag(`Hub offline during deliver-poll: ${err?.message ?? err}`);
        hubOnline = false;
        const waitMs = backoffMs;
        backoffMs = nextBackoffMs(backoffMs);
        await sleepInterruptible(waitMs, lifecycle.signal, (fn) => {
          wakeDeliveryWait = fn;
        });
      }
    }
  })();

  // ── Tools Registration ───────────────────────────────────────────────────

  ctx.tools.register({
    name: 'nexus_my_identity',
    description: '查看当前 DSH 会话在 NexusDesk 跨端协作群聊中的永久编号（如 #D1）及连接状态。',
    parameters: { type: 'object', additionalProperties: false, properties: {} },
    output: {
      schema: {
        type: 'object',
        properties: {
          member_id: { type: 'string' },
          title: { type: 'string' },
          hub_url: { type: 'string' },
        },
        required: ['member_id', 'title', 'hub_url'],
      },
      render: (_a, v) => [{ type: 'text', text: `你的 NexusDesk 身份是 ${v.member_id}（${v.title}），Hub: ${v.hub_url}` }],
    },
    async execute(_args, exec) {
      const me = await ensureSelfMember(exec);
      return { member_id: me.id, title: me.title, hub_url: HUB_URL };
    },
  });

  ctx.tools.register({
    name: 'nexus_roster',
    description:
      '列出 NexusDesk 跨端群聊中的所有对话成员，包括 DSH 会话（#D1, #D2…）和 Antigravity 对话（#A1, #A2…），以及在线/运行/可唤醒状态。',
    parameters: { type: 'object', additionalProperties: false, properties: {} },
    output: {
      schema: {
        type: 'object',
        properties: {
          members: { type: 'array', items: { type: 'object' } },
        },
        required: ['members'],
      },
      render: (_a, v) => [
        {
          type: 'text',
          text:
            v.members.length === 0
              ? '当前没有其他在线对话成员。'
              : v.members
                  .map((m) => {
                    const tag =
                      m.kind === 'dsh'
                        ? 'DSH'
                        : m.kind === 'antigravity'
                          ? 'Antigravity'
                          : m.kind === 'gemini'
                            ? 'Gemini'
                            : '操控者';
                    const st =
                      m.kind === 'antigravity' || m.kind === 'gemini'
                        ? m.watching
                          ? '可实时唤醒'
                          : v.desktop_connected
                            ? '在线可自动投递'
                            : '待投递/离线'
                        : m.running
                          ? '运行中'
                          : m.online
                            ? '空闲可唤醒'
                            : '离线';
                    const nick = m.nickname ? ` (${m.nickname})` : '';
                    return `- ${m.id} [${tag}] ${m.title}${nick} (${st})`;
                  })
                  .join('\n'),
        },
      ],
    },
    async execute(_args, exec) {
      await ensureSelfMember(exec);
      const res = await hubFetch('/api/state', { signal: exec?.signal });
      return {
        members: (res.members ?? []).filter((m) => m.id !== '#0'),
        desktop_connected: Boolean(res.desktop_connected),
      };
    },
  });

  ctx.tools.register({
    name: 'nexus_groups',
    description: '列出 NexusDesk 中所有持久化的跨端群聊（含「全体」与自定义群聊）及其成员编号。',
    parameters: { type: 'object', additionalProperties: false, properties: {} },
    output: {
      schema: {
        type: 'object',
        properties: { groups: { type: 'array', items: { type: 'object' } } },
        required: ['groups'],
      },
      render: (_a, v) => [
        {
          type: 'text',
          text: (v.groups ?? [])
            .map((g) => `· ${g.name} (${g.id})：成员 [${(g.member_ids ?? []).join(', ')}]`)
            .join('\n'),
        },
      ],
    },
    async execute(_args, exec) {
      await ensureSelfMember(exec);
      const res = await hubFetch('/api/groups', { signal: exec?.signal });
      return { groups: res.groups ?? [] };
    },
  });

  ctx.tools.register({
    name: 'nexus_group_create',
    description: '在 NexusDesk 新建一个持久化跨端群聊，把指定的 DSH（#D*）、Antigravity（#A*）与 Gemini（#G*）对话固定拉进同一个群。',
    parameters: {
      type: 'object',
      additionalProperties: true,
      properties: {
        name: { type: 'string', description: '群聊名称（不可重复，不可叫「全体」）。' },
        members: {
          type: 'array',
          items: { type: 'string' },
          description: '成员编号或对话标题列表，如 ["#D1", "#A1"]（自己会自动加入）。',
        },
        member_ids: {
          type: 'array',
          items: { type: 'string' },
          description: 'members 的别名。',
        },
        announcement: { type: 'string', description: '可选群公告。' },
      },
      required: ['name'],
    },
    output: {
      schema: {
        type: 'object',
        properties: { group: { type: 'object' } },
        required: ['group'],
      },
      render: (_a, v) => [
        {
          type: 'text',
          text: `已新建持久化群聊「${v.group.name}」(${v.group.id})，成员：${(v.group.member_ids ?? []).join(', ')}`,
        },
      ],
    },
    async execute(args, exec) {
      const me = await ensureSelfMember(exec);
      const list = Array.isArray(args.members)
        ? args.members
        : Array.isArray(args.member_ids)
          ? args.member_ids
          : [];
      const res = await hubFetch('/api/groups', {
        method: 'POST',
        body: {
          name: args.name,
          member_ids: list,
          announcement: args.announcement ?? '',
          created_by: me.id,
        },
        signal: exec?.signal,
      });
      return { group: res.group };
    },
  });

  ctx.tools.register({
    name: 'nexus_send',
    description:
      '通过 NexusDesk 向 Antigravity 对话（#A*）、其他 DSH 会话（#D*）或群聊发消息，支持**选择性可见与防惊醒隔离**：\n' +
      '· 群聊选择性发送：指定 group（群名或群 id，默认 "all"），并用 visible_to=["#A1","#D2"] 仅让指定成员看到并唤醒，或用 exclude=["#D3"] 屏蔽指定成员（被屏蔽者完全看不到且不会被惊醒）。\n' +
      '· 一对一私聊：不传 group，传 to="#A1" 或 "#D2"。',
    parameters: {
      type: 'object',
      additionalProperties: false,
      properties: {
        message: { type: 'string', description: '要发送的消息正文。' },
        group: { type: 'string', description: '目标群聊 id 或群名（如 "all"、"全体" 或自建群名）。' },
        to: { type: 'string', description: '私聊目标编号（如 "#A1"、"#D2"）。若指定了 group 则忽略。' },
        visible_to: {
          type: 'array',
          items: { type: 'string' },
          description: '【选择性可见白名单】仅这些编号能看到并收到本条消息，群内其他人看不到且不被惊醒。',
        },
        exclude: {
          type: 'array',
          items: { type: 'string' },
          description: '【排除黑名单】不给这些人看、不惊醒这些人。',
        },
        wake: { type: 'boolean', description: '是否唤醒所选收件人，默认 true。' },
        new_chat: { type: 'boolean', description: '发给 Gemini (#G*) 时是否先在 Gemini 中新开一条对话（默认 false 沿用当前对话）。' },
      },
      required: ['message'],
    },
    output: {
      schema: {
        type: 'object',
        properties: { message: { type: 'object' } },
        required: ['message'],
      },
      render: (_a, v) => {
        const m = v.message;
        const vis = (m.visible_to ?? []).filter((x) => x !== '#0').join(', ');
        const exc = (m.excluded ?? []).join(', ');
        return [
          {
            type: 'text',
            text:
              `消息已发送 (${m.id})。可见范围：[${vis}]` +
              (exc ? `；已屏蔽未惊醒：[${exc}]` : ''),
          },
        ];
      },
    },
    async execute(args, exec) {
      const me = await ensureSelfMember(exec);
      const res = await hubFetch('/api/messages', {
        method: 'POST',
        body: {
          sender_id: me.id,
          group_id: args.group,
          to: args.to,
          content: args.message,
          visible_to: args.visible_to,
          exclude: args.exclude,
          wake: args.wake !== false,
          new_chat: args.new_chat === true,
        },
        signal: exec?.signal,
      });
      return { message: res.message };
    },
  });

  ctx.tools.register({
    name: 'nexus_read',
    description: '读取某个群聊的最近消息（服务端严格按你的身份过滤，只会返回允许你看到的消息）。',
    parameters: {
      type: 'object',
      additionalProperties: false,
      properties: {
        group: { type: 'string', description: '群聊 id 或群名，默认 "all"。' },
        limit: { type: 'number', description: '最多返回条数，默认 40。' },
      },
    },
    output: {
      schema: {
        type: 'object',
        properties: { messages: { type: 'array', items: { type: 'object' } } },
        required: ['messages'],
      },
      render: (_a, v) => [
        {
          type: 'text',
          text:
            (v.messages ?? []).length === 0
              ? '（该群聊暂无对你可见的消息）'
              : v.messages
                  .map((m) => `[${new Date(m.created_at_ms).toLocaleTimeString()}] ${m.sender_id}: ${m.content}`)
                  .join('\n'),
        },
      ],
    },
    async execute(args, exec) {
      const me = await ensureSelfMember(exec);
      const grp = encodeURIComponent(args.group || 'all');
      const limit = Number.isFinite(args.limit) ? Math.max(1, Math.min(200, Math.floor(args.limit))) : 40;
      const res = await hubFetch(
        `/api/groups/${grp}/messages?viewer_id=${encodeURIComponent(me.id)}&limit=${limit}`,
        { signal: exec?.signal },
      );
      return { messages: res.messages ?? [] };
    },
  });

  // ── Lightweight System Prompt Hint (only injected when Hub is online) ────
  // Uses DSH's real `ctx.systemPrompt.section({ name, order, text, interpolate })` API.
  // Returning "" when offline ensures zero prompt injection (dsh-system-prompt skips empty uncommitted sections).
  let disposePromptSection = null;
  if (typeof ctx.systemPrompt?.section === 'function') {
    try {
      disposePromptSection = ctx.systemPrompt.section({
        name: 'dsh-nexus-hub:hint',
        order: 2805,
        interpolate: false,
        text(assemblyCtx) {
          if (!hubOnline) return '';
          const sid = assemblyCtx?.session?.id ?? assemblyCtx?.agent?.id;
          const me = sid ? sessionIdToMember.get(sid) : undefined;
          const idHint = me ? `你的跨端编号是 ${me.id}。` : '';
          return [
            `[NexusDesk 跨端协作群聊在线] ${idHint}`,
            '- 查看所有 DSH(#D*)、Antigravity(#A*) 与 Gemini(#G1) 对话及编号：nexus_roster',
            '- 随时自主创建持久化跨端群聊：nexus_group_create（传入 name 与 members，如 ["#A1", "#D1"]）',
            '- 向指定群或成员发消息：nexus_send（支持 visible_to / exclude 选择性可见，未选中的对话看不到也不会被惊醒）',
            '- 读取群聊可见记录：nexus_read',
          ].join('\n');
        },
      });
    } catch (err) {
      diag(`systemPrompt.section failed: ${err?.message ?? err}`);
    }
  }

  ctx.on?.('dispose', () => {
    diag('dispose called');
    if (typeof disposePromptSection === 'function') {
      try {
        disposePromptSection();
      } catch {
        // ignore prompt disposer errors on shutdown
      }
      disposePromptSection = null;
    }
    lifecycle.abort();
  });
}
