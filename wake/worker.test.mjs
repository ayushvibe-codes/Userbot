// Run with: node --test wake/worker.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import worker from './worker.mjs';

const realFetch = globalThis.fetch;
test.after(() => { globalThis.fetch = realFetch; });

const env = {
  BOT_TOKEN: 'TEST_TOKEN', OWNER_ID: '42', WEBHOOK_SECRET: 's3cret',
  RENDER_URL: 'https://svc.example/',
};

// Replace fetch: Render answers with `renderStatus` (or throws when it is an Error); Telegram always succeeds.
function harness(renderStatus = 200) {
  const calls = [];
  globalThis.fetch = async (url, opts = {}) => {
    const body = opts.body ? JSON.parse(opts.body) : null;
    calls.push({ url: String(url), body });
    if (String(url) === env.RENDER_URL) {
      if (renderStatus instanceof Error) throw renderStatus;
      return new Response('ok', { status: renderStatus });
    }
    return new Response('{"ok":true}', { status: 200 });
  };
  const background = [];
  const ctx = { waitUntil: (p) => background.push(p) };
  return { calls, background, ctx };
}

function update(text, { from = 42, chat = 42, type = 'private' } = {}) {
  return { message: { text, from: { id: from }, chat: { id: chat, type } } };
}

async function post(body, ctx, headers = {}) {
  const allHeaders = { 'content-type': 'application/json', 'X-Telegram-Bot-Api-Secret-Token': env.WEBHOOK_SECRET, ...headers };
  return worker.fetch(new Request('https://wake.example/', {
    method: 'POST', headers: allHeaders, body: typeof body === 'string' ? body : JSON.stringify(body),
  }), env, ctx);
}

test('answers GET with a plain status text and calls nothing', async () => {
  const h = harness();
  const res = await worker.fetch(new Request('https://wake.example/'), env, h.ctx);
  assert.equal(res.status, 200);
  assert.equal(await res.text(), 'wake relay ok');
  assert.equal(h.calls.length, 0);
});

test('rejects a request without the webhook secret', async () => {
  const h = harness();
  const res = await post(update('.ping'), h.ctx, { 'X-Telegram-Bot-Api-Secret-Token': 'wrong' });
  assert.equal(res.status, 403);
  assert.equal(h.calls.length, 0);
  assert.equal(h.background.length, 0);
});

test('ignores messages from anyone but the owner', async () => {
  const h = harness();
  await post(update('.ping', { from: 99, chat: 99 }), h.ctx);
  assert.equal(h.background.length, 0);
  assert.equal(h.calls.length, 0);
});

test('ignores group messages even from the owner', async () => {
  const h = harness();
  await post(update('.ping', { chat: -100, type: 'supergroup' }), h.ctx);
  assert.equal(h.background.length, 0);
});

test('ignores other text from the owner', async () => {
  const h = harness();
  await post(update('hello there'), h.ctx);
  assert.equal(h.background.length, 0);
});

test('.ping from the owner wakes Render and reports it is up', async () => {
  const h = harness(200);
  const res = await post(update('.ping'), h.ctx);
  assert.equal(res.status, 200);
  await Promise.all(h.background);
  assert.deepEqual(h.calls.map((c) => c.url), [
    'https://api.telegram.org/botTEST_TOKEN/sendMessage',
    env.RENDER_URL,
    'https://api.telegram.org/botTEST_TOKEN/sendMessage',
  ]);
  assert.match(h.calls[0].body.text, /Waking up/);
  assert.equal(h.calls[0].body.chat_id, 42);
  assert.match(h.calls[2].body.text, /Userbot is up/);
});

test('/wake works, and the command is case-insensitive and trimmed', async () => {
  const h = harness(200);
  await post(update('  /WAKE  '), h.ctx);
  await Promise.all(h.background);
  assert.equal(h.calls.filter((c) => c.url === env.RENDER_URL).length, 1);
});

test('reports a failed wake when Render answers with an error status', async () => {
  const h = harness(503);
  await post(update('.ping'), h.ctx);
  await Promise.all(h.background);
  assert.match(h.calls[2].body.text, /Render answered 503/);
});

test('reports a failed wake when Render cannot be reached', async () => {
  const h = harness(new Error('network down'));
  await post(update('.ping'), h.ctx);
  await Promise.all(h.background);
  assert.match(h.calls[2].body.text, /did not answer in time/);
});

test('a malformed body is answered with 200 and nothing is sent', async () => {
  const h = harness();
  const res = await post('not json', h.ctx);
  assert.equal(res.status, 200);
  assert.equal(h.calls.length, 0);
});
