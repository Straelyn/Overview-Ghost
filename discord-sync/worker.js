// OVERVIEW//GHOST shared enemy list: a Cloudflare Worker.
// It does nothing until someone types /sync-enemies in Discord. Then it reads the pinned message(s) in the
// enemies channel once, keeps the names, and serves them at  https://<worker>.workers.dev/enemies.txt
// for the overview's "Shared list URL". No always-on bot; the bot token stays in the Worker's secrets.
//
// Secrets (wrangler secret put NAME): DISCORD_PUBLIC_KEY, DISCORD_BOT_TOKEN, CHANNEL_ID
// KV binding: ENEMIES (see wrangler.toml)

const API = 'https://discord.com/api/v10';

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    if (req.method === 'GET' && url.pathname === '/enemies.txt') {
      const text = (await env.ENEMIES.get('list')) || '# not synced yet: type /sync-enemies in Discord\n';
      return new Response(text, { headers: { 'content-type': 'text/plain; charset=utf-8', 'cache-control': 'max-age=60' } });
    }
    if (req.method === 'POST' && url.pathname === '/interactions') {
      const sig = req.headers.get('X-Signature-Ed25519'), ts = req.headers.get('X-Signature-Timestamp');
      const body = await req.text();
      if (!sig || !ts || !(await verify(env.DISCORD_PUBLIC_KEY, sig, ts + body)))
        return new Response('bad request signature', { status: 401 });
      const i = JSON.parse(body);
      if (i.type === 1) return json({ type: 1 });                       // Discord's PING when you save the URL
      if (i.type === 2 && i.data && i.data.name === 'sync-enemies') return json(await sync(env, i));
      return json({ type: 4, data: { content: 'Unknown command', flags: 64 } });
    }
    return new Response('OVERVIEW//GHOST enemy list. The list is at /enemies.txt', { status: 404 });
  },
};

async function sync(env, i) {
  const who = (i.member && i.member.user && (i.member.user.global_name || i.member.user.username)) || 'someone';
  let msgs;
  try { msgs = await pins(env); }
  catch (e) { return reply(`Sync failed: ${e.message}${diag(env, i)}`, true); }
  if (!msgs.length) return reply('No pinned message in the enemies channel.', true);
  const text = msgs.map(m => m.content || '').join('\n');
  if (!text.trim()) return reply('The pinned message reads as empty: turn on Message Content Intent for the bot (Developer Portal > Bot).', true);
  const { pilots, tribes } = parseList(text);
  const out = `# OVERVIEW//GHOST shared enemies, synced ${new Date().toISOString()} by ${who.replace(/[\r\n#]/g, ' ')}\n` +
    pilots.join('\n') + (pilots.length ? '\n' : '') + tribes.map(t => 'tribe: ' + t).join('\n') + (tribes.length ? '\n' : '');
  await env.ENEMIES.put('list', out);
  return reply(`Synced ${pilots.length} pilot${pilots.length === 1 ? '' : 's'} and ${tribes.length} tribe${tribes.length === 1 ? '' : 's'}. Overviews pick it up within 5 minutes.`);
}

// What the bot may do in the channel the command was typed in (Discord sends it with every command).
function diag(env, i) {
  const here = String(i.channel_id || (i.channel && i.channel.id) || '');
  const want = String(env.CHANNEL_ID || '').trim();
  if (here !== want)
    return `\nThe list is read from channel ${want || '(none set)'}, and this is channel ${here}. Run /sync-enemies in the enemies channel to check the bot's access there, or fix CHANNEL_ID if it's the wrong one.`;
  const p = BigInt(i.app_permissions || '0'), has = b => (p & b) === b;
  return `\nIn this channel the bot has: View Channel ${has(1024n) ? 'yes' : 'NO'}, Read Message History ${has(65536n) ? 'yes' : 'NO'}.` +
    (has(1024n) && has(65536n) ? ' Both are on, so the bot was likely re-added without its role: kick and re-invite it.' : ' Turn the missing one on for the bot (or its role) in this channel\'s Permissions.');
}

function reply(content, onlyYou) {
  return { type: 4, data: { content, flags: onlyYou ? 64 : 0, allowed_mentions: { parse: [] } } };
}

// Pinned messages, newest first. Newer API shape first, then the older one.
async function pins(env) {
  const h = { Authorization: 'Bot ' + env.DISCORD_BOT_TOKEN };
  let r = await fetch(`${API}/channels/${env.CHANNEL_ID}/messages/pins?limit=50`, { headers: h });
  if (r.ok) { const d = await r.json(); return (d.items || []).map(x => x.message); }
  r = await fetch(`${API}/channels/${env.CHANNEL_ID}/pins`, { headers: h });
  if (r.ok) return await r.json();
  if (r.status === 403) throw new Error('the bot cannot read that channel (give it View Channel + Read Message History)');
  if (r.status === 404) throw new Error('channel not found (check CHANNEL_ID)');
  throw new Error(`Discord said ${r.status}`);
}

// One name per line. Bullets, numbering and **bold** are stripped; text after " - ", " — " or " | " is a note.
// Lines starting "tribe:" are tribes, and so is every line under a heading that mentions tribes
// (until a heading that doesn't). Headings: "# ...", "**Tribes**", "Tribes:" on their own line.
export function parseList(text) {
  const pilots = [], tribes = [], seen = new Set();
  let inTribes = false;
  for (let raw of text.split(/\r?\n/)) {
    let l = raw.replace(/<a?:\w+:\d+>/g, '').replace(/<[@#][!&]?\d+>/g, '').trim();
    if (!l || /^```/.test(l)) continue;
    const heading = /^#{1,3}\s/.test(l) || /^(\*\*|__)[^*_]+(\*\*|__):?$/.test(l) || /^[A-Za-z ]{2,30}:$/.test(l);
    if (heading && !/^tribe:\s*\S/i.test(l)) { inTribes = /tribe|corp|alliance|clan/i.test(l); continue; }
    l = l.replace(/^(?:[-*•>+]|\d+[.)])\s+/, '').replace(/[*_`~|]{2,}/g, '').replace(/^[*_`]+|[*_`]+$/g, '');
    l = l.split(/\s+[-—–|]\s+/)[0].replace(/#.*$/, '').trim();
    let tribe = inTribes;
    const m = l.match(/^tribe:\s*(.+)$/i);
    if (m) { l = m[1].trim(); tribe = true; }
    if (!l || l.length > 80) continue;
    // "The Agency (AGNT)" or "The Agency [AGNT]": the overview matches a tribe by name or by ticker, so keep both
    const tk = tribe && l.match(/^(.+?)\s*[(\[]\s*([^()\[\]]{1,10}?)\s*[)\]]$/);
    for (const n of tk ? [tk[1].trim(), tk[2]] : [l]) {
      const key = (tribe ? 't:' : 'p:') + n.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      (tribe ? tribes : pilots).push(n);
    }
  }
  return { pilots, tribes };
}

async function verify(pubHex, sigHex, msg) {
  try {
    const key = await crypto.subtle.importKey('raw', hex(pubHex), { name: 'Ed25519' }, false, ['verify']);
    return await crypto.subtle.verify({ name: 'Ed25519' }, key, hex(sigHex), new TextEncoder().encode(msg));
  } catch { return false; }
}

function hex(s) { return new Uint8Array((s.match(/../g) || []).map(b => parseInt(b, 16))); }
function json(o) { return new Response(JSON.stringify(o), { headers: { 'content-type': 'application/json' } }); }
