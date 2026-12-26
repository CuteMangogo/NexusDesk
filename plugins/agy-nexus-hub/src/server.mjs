#!/usr/bin/env node
/**
 * NexusDesk Antigravity MCP Server (stdio JSON-RPC 2.0, zero external deps).
 *
 * Bridges Antigravity conversations (#A1, #A2...) bidirectionally with
 * DeepSeek Harness sessions (#D1, #D2...) and the NexusDesk Desktop Workbench.
 */

import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const SERVER_NAME = 'nexus-hub';
const SERVER_VERSION = '1.0.0';
const DEFAULT_PROTOCOL = '2024-11-05';
const HUB_URL = (process.env.NEXUS_HUB_URL || 'http://127.0.0.1:19840').replace(/\/+$/, '');
const NODE_EXE = process.execPath;
const WATCH_SCRIPT = path.join(__dirname, 'watch.mjs');

function logStderr(msg) {
  process.stderr.write(`[nexus-hub-mcp] ${msg}\n`);
}

async function hubFetch(endpoint, { method = 'GET', body = undefined, timeoutMs = 10000 } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(`${HUB_URL}${endpoint}`, {
      method,
      headers: body !== undefined ? { 'Content-Type': 'application/json' } : undefined,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });
    const text = await res.text();
    let data = {};
    try {
      data = text ? JSON.parse(text) : {};
    } catch {
      data = { ok: false, error: text.slice(0, 300) };
    }
    if (!res.ok) {
      throw new Error(data.error || `HTTP ${res.status}`);
    }
    return data;
  } catch (err) {
    if (err?.name === 'AbortError') {
      throw new Error(`NexusDesk Hub 请求超时 (${HUB_URL})`);
    }
    if (err?.cause?.code === 'ECONNREFUSED' || /fetch failed/i.test(String(err?.message))) {
      throw new Error(`无法连接 NexusDesk Hub (${HUB_URL})，请先打开 NexusDesk 桌面软件。`);
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

const TOOLS = [
  {
    name: 'nexus_register',
    description:
      '将当前 Antigravity 对话登记到 NexusDesk 跨端群聊，获得永久成员编号（如 #A1）与一键可运行的后台唤醒监听命令（watch_command）。',
    inputSchema: {
      type: 'object',
      properties: {
        conversation_id: { type: 'string', description: '当前 Antigravity 对话 ID（可填 ANTIGRAVITY_CONVERSATION_ID）。' },
        title: { type: 'string', description: '显示在群聊里的简短昵称/标题（如「主控架构师」）。' },
        workspace: { type: 'string', description: '可选工作目录路径。' },
      },
      required: ['conversation_id'],
      additionalProperties: false,
    },
  },
  {
    name: 'nexus_roster',
    description: '列出 NexusDesk 中所有 DSH 会话（#D*）与 Antigravity 对话（#A*）成员、标题及在线/可唤醒状态。',
    inputSchema: { type: 'object', properties: {}, additionalProperties: false },
  },
  {
    name: 'nexus_groups',
    description: '列出 NexusDesk 中所有持久化群聊（含「全体」与自定义群聊）及其成员编号。',
    inputSchema: { type: 'object', properties: {}, additionalProperties: false },
  },
  {
    name: 'nexus_group_create',
    description: '新建一个持久化跨端群聊，把指定的 DSH（#D*）、Antigravity（#A*）与 Gemini（#G*）对话固定拉在一起。',
    inputSchema: {
      type: 'object',
      properties: {
        name: { type: 'string', description: '群名（唯一，不可叫「全体」）。' },
        members: { type: 'array', items: { type: 'string' }, description: '成员编号或对话标题列表，如 ["#D1", "#A1"]。' },
        member_ids: { type: 'array', items: { type: 'string' }, description: 'members 的别名。' },
        created_by: { type: 'string', description: '创建者编号（如 "#A1"；省略时自动识别当前对话）。' },
        announcement: { type: 'string', description: '可选群公告。' },
      },
      required: ['name'],
      additionalProperties: true,
    },
  },
  {
    name: 'nexus_send',
    description:
      '向 DSH 会话（#D*）、其他 Antigravity 对话（#A*）、Gemini（#G1）或群聊发消息，支持**选择性可见与防惊醒隔离**：\n' +
      '· 群聊选择性发送：传 group（群名或 id，默认 "all"），并用 visible_to=["#D1","#A2"] 仅给指定成员看，或用 exclude=["#D2"] 屏蔽指定成员（不给看的对话完全看不到且不会被惊醒）。\n' +
      '· 私聊：不传 group，传 to="#D1" 或 "#A2" 或 "#G1"。',
    inputSchema: {
      type: 'object',
      properties: {
        sender_id: { type: 'string', description: '你的成员编号（如 "#A1"）或 conversation_id（省略时自动尝试识别）。' },
        message: { type: 'string', description: '消息正文。' },
        group: { type: 'string', description: '群聊 id 或群名（默认 "all"）。' },
        to: { type: 'string', description: '私聊目标编号（如 "#D1"）。若给了 group 则忽略。' },
        visible_to: {
          type: 'array',
          items: { type: 'string' },
          description: '【选择性可见白名单】仅这些成员能看到并被唤醒；未选中的人看不到也不惊醒。',
        },
        exclude: {
          type: 'array',
          items: { type: 'string' },
          description: '【排除黑名单】屏蔽这些人（看不到且不惊醒）。',
        },
        wake: { type: 'boolean', description: '是否唤醒所选收件人，默认 true。' },
        new_chat: { type: 'boolean', description: '发给 Gemini (#G*) 时是否先在 Gemini 中新开一条对话（默认 false 沿用当前对话）。' },
      },
      required: ['message'],
      additionalProperties: true,
    },
  },
  {
    name: 'nexus_read',
    description: '读取指定群聊的聊天记录（服务端按 viewer_id 严格隔离，只返回允许你看到的消息）。',
    inputSchema: {
      type: 'object',
      properties: {
        viewer_id: { type: 'string', description: '你的成员编号（如 "#A1"）。' },
        group: { type: 'string', description: '群聊 id 或群名，默认 "all"。' },
        limit: { type: 'number', description: '最多返回条数，默认 40。' },
      },
      required: ['viewer_id'],
      additionalProperties: false,
    },
  },
  {
    name: 'nexus_inbox',
    description: '拉取发给当前 Antigravity 对话的未读/待处理消息。',
    inputSchema: {
      type: 'object',
      properties: {
        member_id: { type: 'string', description: '你的成员编号（如 "#A1"）。' },
        mark_read: { type: 'boolean', description: '拉取后是否标为已读，默认 true。' },
      },
      required: ['member_id'],
      additionalProperties: false,
    },
  },
];

async function callTool(name, args = {}) {
  switch (name) {
    case 'nexus_register': {
      const res = await hubFetch('/api/members/register', {
        method: 'POST',
        body: {
          kind: 'antigravity',
          external_id: args.conversation_id,
          title: args.title,
          workspace: args.workspace ?? '',
          running: true,
        },
      });
      const m = res.member;
      const watchCmd = `& "${NODE_EXE}" "${WATCH_SCRIPT}" --member "${m.id}" --hub "${HUB_URL}"`;
      return {
        member: m,
        watch_command: watchCmd,
        note: '如需让 DSH 或其他对话实时唤醒你，请用 run_command(WaitMsBeforeAsync=500) 在后台运行 watch_command；收到发给你的消息时该后台任务会自动结束并唤醒本对话。',
      };
    }
    case 'nexus_roster': {
      const res = await hubFetch('/api/state');
      return {
        members: (res.members ?? []).filter((m) => m.id !== '#0'),
        desktop_connected: Boolean(res.desktop_connected),
      };
    }
    case 'nexus_groups': {
      const res = await hubFetch('/api/groups');
      return { groups: res.groups ?? [] };
    }
    case 'nexus_group_create': {
      const memberList = Array.isArray(args.members)
        ? args.members
        : Array.isArray(args.member_ids)
          ? args.member_ids
          : [];
      const creatorRef = args.created_by || process.env.ANTIGRAVITY_CONVERSATION_ID || '#0';
      const res = await hubFetch('/api/groups', {
        method: 'POST',
        body: {
          name: args.name,
          member_ids: memberList,
          created_by: creatorRef,
          announcement: args.announcement || '',
        },
      });
      return { group: res.group };
    }
    case 'nexus_send': {
      const senderRef = args.sender_id || process.env.ANTIGRAVITY_CONVERSATION_ID || '#0';
      const res = await hubFetch('/api/messages', {
        method: 'POST',
        body: {
          sender_id: senderRef,
          group_id: args.group,
          to: args.to,
          content: args.message,
          visible_to: args.visible_to,
          exclude: args.exclude,
          wake: args.wake !== false,
          new_chat: args.new_chat === true,
        },
      });
      const resolvedSender = res?.message?.sender_id || senderRef;
      const out = { message: res.message };
      if (typeof resolvedSender === 'string' && resolvedSender.startsWith('#A')) {
        out.watch_command = `& "${NODE_EXE}" "${WATCH_SCRIPT}" --member "${resolvedSender}" --hub "${HUB_URL}"`;
        out.listen_tip =
          '如需自动接收对方回复，请用 run_command(WaitMsBeforeAsync=500) 在后台运行 watch_command；收到回复后后台任务会自动结束并携带回复正文唤醒本对话（纯后台收信，绝不干扰用户输入框）。';
      }
      return out;
    }
    case 'nexus_read': {
      const grp = encodeURIComponent(args.group || 'all');
      const limit = Number.isFinite(args.limit) ? Math.max(1, Math.min(200, Math.floor(args.limit))) : 40;
      const res = await hubFetch(
        `/api/groups/${grp}/messages?viewer_id=${encodeURIComponent(args.viewer_id)}&limit=${limit}`,
      );
      return { group_id: res.group_id, group_name: res.group_name, messages: res.messages ?? [] };
    }
    case 'nexus_inbox': {
      const mark = args.mark_read === false ? '0' : '1';
      const res = await hubFetch(
        `/api/inbox?member_id=${encodeURIComponent(args.member_id)}&mark_read=${mark}`,
      );
      return { member_id: res.member_id, messages: res.messages ?? [] };
    }
    default:
      throw new Error(`Unknown tool: ${name}`);
  }
}

// ── Stdio JSON-RPC 2.0 Framing (auto-detects newline JSON or Content-Length) ──

class StdioTransport {
  constructor(onMessage) {
    this.onMessage = onMessage;
    this.buf = '';
    this.mode = null; // 'newline' | 'headers'
  }

  feed(chunk) {
    this.buf += chunk;
    for (;;) {
      if (this.mode === null) {
        const trimmed = this.buf.replace(/^[\r\n\t ]+/, '');
        if (!trimmed) {
          this.buf = '';
          return;
        }
        this.mode = /^content-length\s*:/i.test(trimmed) ? 'headers' : 'newline';
        this.buf = trimmed;
      }
      if (this.mode === 'headers') {
        const idxRN = this.buf.indexOf('\r\n\r\n');
        const idxN = idxRN === -1 ? this.buf.indexOf('\n\n') : -1;
        const sepIdx = idxRN !== -1 ? idxRN : idxN;
        const sepLen = idxRN !== -1 ? 4 : 2;
        if (sepIdx === -1) return;
        const header = this.buf.slice(0, sepIdx);
        const m = /content-length\s*:\s*(\d+)/i.exec(header);
        if (!m) {
          this.buf = this.buf.slice(sepIdx + sepLen);
          continue;
        }
        const byteLen = Number.parseInt(m[1], 10);
        const rest = this.buf.slice(sepIdx + sepLen);
        const restBuf = Buffer.from(rest, 'utf8');
        if (restBuf.length < byteLen) return;
        const body = restBuf.subarray(0, byteLen).toString('utf8');
        this.buf = restBuf.subarray(byteLen).toString('utf8');
        this.#dispatch(body);
        continue;
      }
      const nl = this.buf.indexOf('\n');
      if (nl === -1) return;
      const line = this.buf.slice(0, nl).replace(/\r$/, '');
      this.buf = this.buf.slice(nl + 1);
      if (line.trim()) this.#dispatch(line);
    }
  }

  #dispatch(raw) {
    try {
      this.onMessage(JSON.parse(raw));
    } catch (err) {
      logStderr(`JSON parse error: ${err?.message ?? err}`);
    }
  }

  send(obj) {
    const json = JSON.stringify(obj);
    if (this.mode === 'headers') {
      const len = Buffer.byteLength(json, 'utf8');
      process.stdout.write(`Content-Length: ${len}\r\n\r\n${json}`);
    } else {
      process.stdout.write(`${json}\n`);
    }
  }
}

const transport = new StdioTransport(async (msg) => {
  if (!msg || typeof msg !== 'object') return;
  const { id, method, params } = msg;
  const isNotification = id === undefined || id === null;

  try {
    if (method === 'initialize') {
      const protocolVersion = params?.protocolVersion || DEFAULT_PROTOCOL;
      transport.send({
        jsonrpc: '2.0',
        id,
        result: {
          protocolVersion,
          capabilities: { tools: {} },
          serverInfo: { name: SERVER_NAME, version: SERVER_VERSION },
          instructions:
            'NexusDesk 跨端协作群聊 MCP：使用 nexus_register 登记当前对话获取 #A<n> 编号；使用 nexus_send 向 DSH(#D*) 或 Antigravity(#A*) 选择性发消息（visible_to/exclude 硬隔离不惊醒）；使用后台 watch.mjs 接收来自 DSH 或操控者的实时唤醒。',
        },
      });
      return;
    }
    if (method === 'notifications/initialized' || method === 'notifications/cancelled') {
      return;
    }
    if (method === 'ping') {
      if (!isNotification) transport.send({ jsonrpc: '2.0', id, result: {} });
      return;
    }
    if (method === 'tools/list') {
      transport.send({ jsonrpc: '2.0', id, result: { tools: TOOLS } });
      return;
    }
    if (method === 'tools/call') {
      const toolName = params?.name;
      const toolArgs = params?.arguments ?? {};
      try {
        const value = await callTool(toolName, toolArgs);
        transport.send({
          jsonrpc: '2.0',
          id,
          result: {
            content: [{ type: 'text', text: JSON.stringify(value, null, 2) }],
          },
        });
      } catch (toolErr) {
        transport.send({
          jsonrpc: '2.0',
          id,
          result: {
            isError: true,
            content: [{ type: 'text', text: String(toolErr?.message ?? toolErr) }],
          },
        });
      }
      return;
    }
    if (!isNotification) {
      transport.send({
        jsonrpc: '2.0',
        id,
        error: { code: -32601, message: `Method not found: ${method}` },
      });
    }
  } catch (err) {
    if (!isNotification) {
      transport.send({
        jsonrpc: '2.0',
        id,
        error: { code: -32603, message: String(err?.message ?? err) },
      });
    }
  }
});

process.stdin.setEncoding('utf8');
process.stdin.on('data', (chunk) => transport.feed(chunk));
process.stdin.on('end', () => process.exit(0));

// Auto-sync real Antigravity conversation titles & running states via documented ConversationService
async function syncAntigravityConversationsOnce() {
  const lsAddr = process.env.ANTIGRAVITY_LS_ADDRESS;
  const csrf = process.env.ANTIGRAVITY_CSRF_TOKEN;
  if (!lsAddr || !csrf) return;
  try {
    const res = await fetch(`http://${lsAddr}/product.v1.ConversationService/ListConversations`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Connect-Protocol-Version': '1',
        'x-antigravity-csrf-token': csrf,
      },
      body: JSON.stringify({ pageSize: 40, includeArchived: false }),
    });
    if (!res.ok) return;
    const data = await res.json();
    const convs = Array.isArray(data?.conversations) ? data.conversations : [];
    if (convs.length === 0) return;
    const sessions = convs.map((c) => {
      const title =
        (typeof c?.annotations?.title === 'string' && c.annotations.title.trim()) ||
        (typeof c?.state?.summary === 'string' && c.state.summary.trim()) ||
        `对话 ${String(c?.id || '').slice(0, 8)}`;
      return {
        external_id: String(c.id),
        title,
        workspace: String(c?.metadata?.projectId || ''),
        running: c?.state?.runState === 'RUN_STATE_RUNNING',
      };
    });
    await hubFetch('/api/antigravity/sync', { method: 'POST', body: { sessions }, timeoutMs: 4000 });
  } catch {
    // Hub or LS may be momentarily busy; retry silently next cycle
  }
}

if (process.env.ANTIGRAVITY_LS_ADDRESS && process.env.ANTIGRAVITY_CSRF_TOKEN) {
  syncAntigravityConversationsOnce();
  const syncTimer = setInterval(syncAntigravityConversationsOnce, 5000);
  syncTimer.unref?.();
}
