/**
 * End-to-end integration test for BOTH plugins (dsh-nexus-hub & agy-nexus-hub)
 * running against the REAL Python NexusDesk Hub server!
 */

import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, '..', '..');

const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'nexus-plugin-test-'));
const PORT = 19941;
const HUB_URL = `http://127.0.0.1:${PORT}`;
process.env.NEXUS_HUB_URL = HUB_URL;

// 1. Start real Python Hub server
const hubProc = spawn('python', ['-m', 'hub.server', '--port', String(PORT), '--data-dir', tmpDir], {
  cwd: ROOT,
  stdio: ['ignore', 'pipe', 'pipe'],
});

async function waitForHub() {
  for (let i = 0; i < 40; i += 1) {
    try {
      const r = await fetch(`${HUB_URL}/api/health`);
      if (r.ok) return;
    } catch {
      // wait
    }
    await new Promise((r) => setTimeout(r, 150));
  }
  throw new Error('Hub failed to start in time');
}

function sendMcp(proc, msg) {
  proc.stdin.write(`${JSON.stringify(msg)}\n`);
}

function createLineReader(stream) {
  let buf = '';
  const waiters = [];
  const lines = [];
  stream.setEncoding('utf8');
  stream.on('data', (chunk) => {
    buf += chunk;
    for (;;) {
      const idx = buf.indexOf('\n');
      if (idx === -1) break;
      const line = buf.slice(0, idx).replace(/\r$/, '');
      buf = buf.slice(idx + 1);
      if (!line.trim()) continue;
      if (waiters.length > 0) waiters.shift()(JSON.parse(line));
      else lines.push(JSON.parse(line));
    }
  });
  return () =>
    new Promise((resolve, reject) => {
      if (lines.length > 0) return resolve(lines.shift());
      const t = setTimeout(() => reject(new Error('MCP response timeout')), 8000);
      waiters.push((val) => {
        clearTimeout(t);
        resolve(val);
      });
    });
}

try {
  await waitForHub();
  console.log('[1/4] Real Hub started at', HUB_URL);

  // 2. Load DSH plugin with mock Cordis context
  const dshMod = await import('../dsh-nexus-hub/lib/index.js');
  const registeredTools = new Map();
  const receivedByDsh = [];
  const disposeCbs = [];

  const mockSession1 = {
    id: 'session-dsh-alpha',
    header: { cwd: 'C:/work/demo' },
    snapshotEvents: () => [{ type: 'session/title', data: { title: 'DSH前端', source: { kind: 'user' } } }],
  };
  const mockSession2 = {
    id: 'session-dsh-beta',
    header: { cwd: 'C:/work/demo' },
    snapshotEvents: () => [{ type: 'session/title', data: { title: 'DSH后端', source: { kind: 'user' } } }],
  };
  const mockAgents = new Map([
    [
      'session-dsh-alpha',
      {
        id: 'session-dsh-alpha',
        status: 'idle',
        session: mockSession1,
        followup: (msg) => receivedByDsh.push({ sid: 'session-dsh-alpha', msg }),
      },
    ],
    [
      'session-dsh-beta',
      {
        id: 'session-dsh-beta',
        status: 'idle',
        session: mockSession2,
        followup: (msg) => receivedByDsh.push({ sid: 'session-dsh-beta', msg }),
      },
    ],
  ]);

  const registeredSections = [];
  let sectionDisposed = false;

  const mockCtx = {
    sessions: {
      list: () => [mockSession1, mockSession2],
      flush: async () => true,
    },
    agents: {
      get: (sid) => mockAgents.get(sid),
    },
    tools: {
      register: (tool) => registeredTools.set(tool.name, tool),
    },
    systemPrompt: {
      section: (spec) => {
        registeredSections.push(spec);
        return () => {
          sectionDisposed = true;
        };
      },
    },
    get: (service) => {
      if (service === 'sessionController') {
        return { resolveAgent: async (sid) => ({ agent: mockAgents.get(sid) }) };
      }
      return undefined;
    },
    on: (ev, cb) => {
      if (ev === 'dispose') disposeCbs.push(cb);
    },
  };

  dshMod.apply(mockCtx);
  assert.ok(registeredTools.has('nexus_send'), 'DSH plugin must register nexus_send');
  assert.ok(registeredTools.has('nexus_group_create'), 'DSH plugin must register nexus_group_create');
  assert.equal(registeredSections.length, 1, 'DSH plugin must register 1 systemPrompt.section');
  assert.equal(registeredSections[0].name, 'dsh-nexus-hub:hint');
  assert.equal(registeredSections[0].interpolate, false);
  // Before initial health check completes, section returns empty string (no offline injection)
  assert.equal(registeredSections[0].text({ session: mockSession1 }), '');

  // Wait for first DSH sync
  await new Promise((r) => setTimeout(r, 700));
  const onlinePrompt = registeredSections[0].text({ session: mockSession1 });
  assert.ok(onlinePrompt.includes('[NexusDesk 跨端协作群聊在线]'), 'Online systemPrompt.section must inject hint');
  assert.ok(onlinePrompt.includes('#D1'), 'Online systemPrompt.section must include #D1 identity');
  console.log('[2/4] DSH plugin registered 6 tools, systemPrompt.section, & synced 2 sessions');

  // 3. Test Antigravity MCP server over stdio
  const mcpProc = spawn(process.execPath, [path.join(ROOT, 'plugins', 'agy-nexus-hub', 'src', 'server.mjs')], {
    env: { ...process.env, NEXUS_HUB_URL: HUB_URL },
    stdio: ['pipe', 'pipe', 'pipe'],
  });
  const nextMcp = createLineReader(mcpProc.stdout);

  sendMcp(mcpProc, { jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2024-11-05' } });
  const initResp = await nextMcp();
  assert.equal(initResp.result.serverInfo.name, 'nexus-hub');

  sendMcp(mcpProc, { jsonrpc: '2.0', id: 2, method: 'tools/list', params: {} });
  const listResp = await nextMcp();
  assert.equal(listResp.result.tools.length, 7);

  // Register #A1 and #A2 via MCP
  sendMcp(mcpProc, {
    jsonrpc: '2.0',
    id: 3,
    method: 'tools/call',
    params: { name: 'nexus_register', arguments: { conversation_id: 'conv-a1', title: 'AG主控' } },
  });
  const regA1 = JSON.parse((await nextMcp()).result.content[0].text);
  assert.equal(regA1.member.id, '#A1');

  sendMcp(mcpProc, {
    jsonrpc: '2.0',
    id: 4,
    method: 'tools/call',
    params: { name: 'nexus_register', arguments: { conversation_id: 'conv-a2', title: 'AG旁听' } },
  });
  const regA2 = JSON.parse((await nextMcp()).result.content[0].text);
  assert.equal(regA2.member.id, '#A2');

  // Antigravity #A1 sends a selective message ONLY to #D1 (excluding #D2 and #A2) -> verifies AGY -> DSH delivery + zero wakeup of #D2!
  sendMcp(mcpProc, {
    jsonrpc: '2.0',
    id: 5,
    method: 'tools/call',
    params: {
      name: 'nexus_send',
      arguments: {
        sender_id: '#A1',
        group: 'all',
        visible_to: ['#D1'],
        message: '只发给 DSH前端(#D1)，不要惊醒 DSH后端(#D2)！',
      },
    },
  });
  const sendResp = JSON.parse((await nextMcp()).result.content[0].text);
  assert.deepEqual(sendResp.message.wake_targets, ['#D1']);

  await new Promise((r) => setTimeout(r, 700));
  assert.equal(receivedByDsh.length, 1, 'Exactly ONE DSH session should be woken');
  assert.equal(receivedByDsh[0].sid, 'session-dsh-alpha');
  assert.ok(receivedByDsh[0].msg.content[0].text.includes('不要惊醒 DSH后端'));
  console.log('[3/4] AGY -> DSH selective delivery verified (only #D1 woken, #D2 untouched)');

  // 4. Test DSH -> Antigravity reactive wakeup via watch.mjs (with #A2 staying silent!)
  const watchA1 = spawn(
    process.execPath,
    [path.join(ROOT, 'plugins', 'agy-nexus-hub', 'src', 'watch.mjs'), '--member', '#A1', '--hub', HUB_URL, '--timeout', '5'],
    { stdio: ['ignore', 'pipe', 'pipe'] },
  );
  const watchA2 = spawn(
    process.execPath,
    [path.join(ROOT, 'plugins', 'agy-nexus-hub', 'src', 'watch.mjs'), '--member', '#A2', '--hub', HUB_URL, '--timeout', '5'],
    { stdio: ['ignore', 'pipe', 'pipe'] },
  );

  let a1Out = '';
  let a2Exited = false;
  watchA1.stdout.on('data', (d) => (a1Out += d.toString()));
  watchA2.on('exit', () => (a2Exited = true));

  await new Promise((r) => setTimeout(r, 500));

  // DSH #D1 calls its nexus_send tool targeting ONLY #A1 (excluding #A2)!
  const dshSendTool = registeredTools.get('nexus_send');
  await dshSendTool.execute(
    { group: 'all', visible_to: ['#A1'], message: 'DSH 主动呼叫 AG主控(#A1)，不打扰 #A2！' },
    { agent: mockAgents.get('session-dsh-alpha') },
  );

  const a1Code = await new Promise((resolve, reject) => {
    const t = setTimeout(() => reject(new Error('watchA1 did not wake in time')), 5000);
    watchA1.on('exit', (code) => {
      clearTimeout(t);
      resolve(code);
    });
  });
  assert.equal(a1Code, 0, 'watchA1 should exit 0 on incoming message');
  assert.ok(a1Out.includes('DSH 主动呼叫 AG主控(#A1)'), 'watchA1 stdout must contain incoming message');

  // Verify #A2 is STILL sleeping (not woken!) and cannot read the message via MCP nexus_read!
  await new Promise((r) => setTimeout(r, 400));
  assert.equal(a2Exited, false, 'watchA2 MUST NOT be woken up!');

  sendMcp(mcpProc, {
    jsonrpc: '2.0',
    id: 6,
    method: 'tools/call',
    params: { name: 'nexus_read', arguments: { viewer_id: '#A2', group: 'all' } },
  });
  const readA2 = JSON.parse((await nextMcp()).result.content[0].text);
  assert.equal(readA2.messages.length, 0, '#A2 MUST NOT see any messages excluded from it');

  watchA2.kill();
  mcpProc.kill();
  for (const cb of disposeCbs) cb();
  assert.equal(sectionDisposed, true, 'systemPrompt.section disposer must run on plugin dispose');
  console.log('[4/4] DSH -> AGY reactive watch wakeup & hard isolation verified 100%!');
  console.log('ALL PLUGIN INTEGRATION TESTS PASSED!');
} finally {
  hubProc.kill();
  await new Promise((r) => hubProc.once('exit', r));
  await new Promise((r) => setTimeout(r, 150));
  try {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  } catch {
    // ignore transient Windows file lock on temp dir
  }
}
