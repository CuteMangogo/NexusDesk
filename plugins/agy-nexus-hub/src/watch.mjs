#!/usr/bin/env node
/**
 * NexusDesk Zero-Token Reactive Wakeup Sentinel for Antigravity Conversations.
 *
 * Run this in the background (`WaitMsBeforeAsync: 500`) inside an Antigravity conversation.
 * While waiting, it uses ZERO LLM tokens and stays silent on messages that exclude this member.
 * The instant NexusDesk Hub routes a wake message explicitly targeting this member,
 * this script prints the message block to stdout and exits 0 — triggering Antigravity's
 * native background-task notification to wake up the exact same conversation!
 *
 * Usage:
 *   node watch.mjs --member #A1 [--hub http://127.0.0.1:19840]
 *   node watch.mjs --conv <conversation_id> --title "主控" [--hub http://127.0.0.1:19840]
 */

function parseArgs(argv) {
  const out = {
    member: process.env.NEXUS_MEMBER_ID || '',
    conv: process.env.ANTIGRAVITY_CONVERSATION_ID || '',
    title: '',
    hub: process.env.NEXUS_HUB_URL || 'http://127.0.0.1:19840',
    timeout: 25,
  };
  for (let i = 2; i < argv.length; i += 1) {
    const a = argv[i];
    if (a === '--member' && argv[i + 1]) out.member = argv[++i];
    else if (a === '--conv' && argv[i + 1]) out.conv = argv[++i];
    else if (a === '--title' && argv[i + 1]) out.title = argv[++i];
    else if (a === '--hub' && argv[i + 1]) out.hub = argv[++i];
    else if (a === '--timeout' && argv[i + 1]) out.timeout = Number(argv[++i]) || 25;
  }
  out.hub = out.hub.replace(/\/+$/, '');
  return out;
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

async function resolveMemberId(opts) {
  if (opts.member) return opts.member;
  if (!opts.conv) {
    process.stderr.write('Usage: node watch.mjs --member #A1 | --conv <conversation_id>\n');
    process.exit(2);
  }
  const res = await fetch(`${opts.hub}/api/members/register`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      kind: 'antigravity',
      external_id: opts.conv,
      title: opts.title || undefined,
      running: true,
    }),
  });
  const data = await res.json();
  if (!res.ok || !data?.member?.id) {
    throw new Error(data?.error || `Register failed: HTTP ${res.status}`);
  }
  return data.member.id;
}

async function main() {
  const opts = parseArgs(process.argv);
  let memberId = '';

  // Wait until Hub is reachable and member is resolved
  while (!memberId) {
    try {
      memberId = await resolveMemberId(opts);
    } catch {
      await sleep(3000);
    }
  }

  for (;;) {
    try {
      const url = `${opts.hub}/api/watch?member_id=${encodeURIComponent(memberId)}&timeout=${opts.timeout}`;
      const res = await fetch(url);
      if (!res.ok) {
        await sleep(2500);
        continue;
      }
      const data = await res.json();
      const msgs = Array.isArray(data?.messages) ? data.messages : [];
      if (msgs.length > 0) {
        const lines = [`=== [NexusDesk 实时来信 · 收件人 ${memberId}] ===`];
        for (const m of msgs) {
          const vis = (m.visible_to || []).filter((x) => x !== '#0').join(', ');
          const exc = (m.excluded || []).join(', ');
          const scope = m.mode === 'direct' ? '私聊' : `群聊「${m.group_name || m.group_id}」`;
          lines.push(
            `[${scope}] 来自 ${m.sender_id} ${m.sender_title || ''}`.trim() +
              (vis ? ` | 可见: ${vis}` : '') +
              (exc ? ` | 已屏蔽: ${exc}` : ''),
          );
          lines.push(m.content || '');
          lines.push('---');
        }
        lines.push('处理完毕后，请用 nexus_send 回复对应群/成员，并重新启动后台 watch.mjs 继续监听。');
        process.stdout.write(`${lines.join('\n')}\n`);
        process.exit(0);
      }
    } catch {
      await sleep(3000);
    }
  }
}

main().catch((err) => {
  process.stderr.write(`[nexus-watch] fatal: ${err?.message ?? err}\n`);
  process.exit(1);
});
