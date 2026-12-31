// Wake relay for the userbot. Render's free web service sleeps after 15 minutes without HTTP traffic,
// and only an HTTP request can start it. This Worker receives messages sent to a separate bot. When the
// owner sends .ping or /wake to that bot, it requests the Render URL and reports back. It stores nothing.

const COMMANDS = new Set(['.ping', '/wake']);
const WAKE_TIMEOUT_MS = 120_000;   // a cold start on Render usually takes 30 to 60 seconds

export default {
  async fetch(request, env, ctx) {
    if (request.method !== 'POST') return new Response('wake relay ok');
    // Telegram sends this header when the webhook is set with secret_token (see README)
    if (request.headers.get('X-Telegram-Bot-Api-Secret-Token') !== env.WEBHOOK_SECRET) {
      return new Response('forbidden', { status: 403 });
    }
    let update;
    try {
      update = await request.json();
    } catch {
      return new Response('ok');
    }
    const msg = update.message;
    if (!msg || msg.chat?.type !== 'private' || String(msg.from?.id) !== String(env.OWNER_ID)) {
      return new Response('ok');   // only the owner can wake the userbot; everyone else is ignored silently
    }
    const text = (msg.text || '').trim().toLowerCase();
    if (!COMMANDS.has(text)) return new Response('ok');
    // Answer Telegram at once; the wake itself can take a minute, so it runs after the response
    ctx.waitUntil(wakeAndReport(env, msg.chat.id));
    return new Response('ok');
  },
};

export async function wakeAndReport(env, chatId) {
  await send(env, chatId, 'Waking up the userbot. This takes about a minute.');
  let reply;
  try {
    const res = await fetch(env.RENDER_URL, { signal: AbortSignal.timeout(WAKE_TIMEOUT_MS) });
    reply = res.ok
      ? 'Userbot is up. Send .ping in Saved Messages to check it.'
      : `Wake failed: Render answered ${res.status}. Check the service on Render.`;
  } catch {
    reply = 'Wake failed: Render did not answer in time. Check the service on Render.';
  }
  await send(env, chatId, reply);
}

async function send(env, chatId, text) {
  try {
    await fetch(`https://api.telegram.org/bot${env.BOT_TOKEN}/sendMessage`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ chat_id: chatId, text }),
    });
  } catch (err) {
    console.error('Could not send wake reply', err);
  }
}
