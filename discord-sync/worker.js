// OVERVIEW//GHOST shared enemy list: a Cloudflare Worker.
// It does nothing until someone types /sync-enemies in Discord. Then it reads the pinned message(s) in the
// enemies channel once, keeps the names, and serves them at  https://<worker>.workers.dev/enemies.txt
// for the overview's "Shared list URL". No always-on bot; the bot token stays in the Worker's secrets.
//
// /sync-places does the same for saved places: pinned "[place] ..." codes in the places channel, served at
// /places.txt only to overviews that send the tribe key.
//
// POST /rocks is the overview's "Post rock scan": with the rock key, the bot writes that scan in the rocks channel.
//
// Secrets (wrangler secret put NAME): DISCORD_PUBLIC_KEY, DISCORD_BOT_TOKEN, CHANNEL_ID
// and, for places: PLACES_CHANNEL_ID, PLACES_KEY (16 characters or more)
// for rock scans: ROCKS_CHANNEL_ID, ROCKS_KEY (16 characters or more)
// KV binding: ENEMIES (see wrangler.toml)

const API = 'https://discord.com/api/v10';

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    if (req.method === 'GET' && url.pathname === '/enemies.txt') {
      const text = (await env.ENEMIES.get('list')) || '# not synced yet: type /sync-enemies in Discord\n';
      return new Response(text, { headers: { 'content-type': 'text/plain; charset=utf-8', 'cache-control': 'max-age=60' } });
    }
    if (req.method === 'GET' && url.pathname === '/places.txt') {
      const h = { 'content-type': 'text/plain; charset=utf-8', 'cache-control': 'no-store' };
      if (!(await keyOk(req, env.PLACES_KEY))) return new Response('wrong or missing key\n', { status: 401, headers: h });
      return new Response((await env.ENEMIES.get('places')) || '# not synced yet: type /sync-places in Discord\n', { headers: h });
    }
    if (req.method === 'POST' && url.pathname === '/rocks') return postRock(req, env);
    if (req.method === 'POST' && url.pathname === '/interactions') {
      const sig = req.headers.get('X-Signature-Ed25519'), ts = req.headers.get('X-Signature-Timestamp');
      const body = await req.text();
      if (!sig || !ts || !(await verify(env.DISCORD_PUBLIC_KEY, sig, ts + body)))
        return new Response('bad request signature', { status: 401 });
      const i = JSON.parse(body);
      if (i.type === 1) return json({ type: 1 });                       // Discord's PING when you save the URL
      if (i.type === 2 && i.data && i.data.name === 'sync-enemies') return json(await sync(env, i));
      if (i.type === 2 && i.data && i.data.name === 'sync-places') return json(await syncPlaces(env, i));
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

const PLACE = /\[place\]\s*[^|\n]*\|\s*\d{1,12}\b.*?\|\s*-?\d{1,16}[ ,]+-?\d{1,16}[ ,]+-?\d{1,16}[ \t]*(?:\|.*)?$/i;

export function parsePlaces(text) {
  const out = new Set();
  for (const raw of text.split(/\r?\n/)) {
    const m = raw.trim().replace(/^`+|`+$/g, '').trim().match(PLACE);
    if (m) out.add(m[0].slice(0, 500));
  }
  return [...out].slice(0, 500);
}

// Replies here are seen only by whoever typed the command.
async function syncPlaces(env, i) {
  const ch = String(env.PLACES_CHANNEL_ID || '').trim();
  if (!ch || String(env.PLACES_KEY || '').trim().length < 16)
    return reply('Places are not set up: the Worker needs the secrets PLACES_CHANNEL_ID and PLACES_KEY (16 characters or more).', true);
  let msgs;
  try { msgs = await pins(env, ch); }
  catch (e) { return reply(`Sync failed: ${e.message}${diag(env, i, ch, '/sync-places', 'PLACES_CHANNEL_ID')}`, true); }
  const text = msgs.map(m => m.content || '').join('\n');
  if (msgs.length && !text.trim()) return reply('The pinned messages read as empty: turn on Message Content Intent for the bot (Developer Portal > Bot).', true);
  const list = parsePlaces(text);
  await env.ENEMIES.put('places', `# OVERVIEW//GHOST shared places, synced ${new Date().toISOString()}\n` + list.map(l => l + '\n').join(''));
  return reply(list.length ? `Synced ${list.length} place${list.length === 1 ? '' : 's'}. Overviews pick them up within 5 minutes.`
    : 'No pinned place codes in the places channel, so the shared list is now empty.', true);
}

// ---------- rock scans ----------
async function postRock(req, env) {
  const no = (error, status) => new Response(JSON.stringify({ error }), { status, headers: { 'content-type': 'application/json' } });
  if (!(await keyOk(req, env.ROCKS_KEY))) return no('wrong or missing key', 401);
  const ch = String(env.ROCKS_CHANNEL_ID || '').trim();
  if (!/^\d{5,25}$/.test(ch)) return no('the bot has no rocks channel: set the secret ROCKS_CHANNEL_ID', 503);
  const text = await req.text();
  if (text.length > 16000) return no('scan too big', 413);
  let content;
  try { content = rockMessage(JSON.parse(text)); } catch { return no('that is not a rock scan', 400); }
  const r = await fetch(`${API}/channels/${ch}/messages`, {
    method: 'POST',
    headers: { Authorization: 'Bot ' + env.DISCORD_BOT_TOKEN, 'content-type': 'application/json',
      'user-agent': 'DiscordBot (https://github.com/Straelyn/Overview-Ghost, 1.0)' },
    body: JSON.stringify({ content, allowed_mentions: { parse: [] } }),
  });
  if (r.ok) return json({ ok: true });
  if (r.status === 403) return no('the bot may not write there: give it View Channel and Send Messages in the rocks channel', 502);
  if (r.status === 404) return no('rocks channel not found: check ROCKS_CHANNEL_ID', 502);
  if (r.status === 429) return no('Discord says slow down: try again in a moment', 502);
  return no(`Discord said ${r.status}`, 502);
}

// The Worker writes the text itself, so a key holder can only post rocks. Names are cut short and escaped.
export function rockMessage(s) {
  const t = (v, n = 40) => String(v ?? '').replace(/[\x00-\x1f\x7f]+/g, ' ').trim().slice(0, n).replace(/[\\*_~`|<>#@:\[\]()-]/g, '\\$&');
  const num = v => { if (typeof v !== 'number' || !isFinite(v) || v < 0) throw new Error('number'); return v; };
  const pct = v => { const p = Math.min(1, num(v)) * 100; return p > 0 && p < 1 ? '<1%' : Math.round(p) + '%'; };
  const mix = s.mix.slice(0, 8);
  if (!t(s.name) || !mix.length) throw new Error('empty');
  const pieces = Math.round(num(s.pieces));
  const out = [`**${t(s.name)}**` + (pieces > 1 ? `, ${pieces} pieces` : '') + (t(s.by) ? `, scanned by ${t(s.by)}` : '')];
  out.push(mix.map(m => `${t(m.name)} ${pct(m.share)}` + (m.variants && m.variants.length ? ` (${m.variants.slice(0, 3).map(v => t(v)).join(', ')})` : '')).join(' · '));
  for (const x of (s.traits || []).slice(0, 4))
    out.push(`-# ${t(x.variant)}: ` + x.bands.slice(0, 4).map(([n, lo, hi]) => `${t(n)} ${Math.round(Math.min(1, num(lo)) * 100)}–${Math.round(Math.min(1, num(hi)) * 100)}%`).join(', '));
  out.push(`Analyzed ${pct(s.analyzed)}` + (s.voxels ? ` · ${Math.round(num(s.voxels)).toLocaleString('en-US')} voxels` : '') + (t(s.system) ? ` · ${t(s.system)}` : ''));
  return out.join('\n').slice(0, 1900);
}

// The key is compared by hash, so a guess learns nothing from how long the answer took.
async function keyOk(req, key) {
  const want = String(key || '').trim();
  const m = (req.headers.get('authorization') || '').match(/^Bearer (.+)$/);
  if (want.length < 16 || !m) return false;
  const h = async s => new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(s)));
  const [a, b] = [await h(m[1].trim()), await h(want)];
  let d = 0;
  for (let n = 0; n < a.length; n++) d |= a[n] ^ b[n];
  return d === 0;
}

// What the bot may do in the channel the command was typed in (Discord sends it with every command).
function diag(env, i, channel = env.CHANNEL_ID, cmd = '/sync-enemies', secret = 'CHANNEL_ID') {
  const here = String(i.channel_id || (i.channel && i.channel.id) || '');
  const want = String(channel || '').trim();
  if (here !== want)
    return `\nThe list is read from channel ${want || '(none set)'}, and this is channel ${here}. Run ${cmd} in that channel to check the bot's access there, or fix ${secret} if it's the wrong one.`;
  const p = BigInt(i.app_permissions || '0'), has = b => (p & b) === b;
  return `\nIn this channel the bot has: View Channel ${has(1024n) ? 'yes' : 'NO'}, Read Message History ${has(65536n) ? 'yes' : 'NO'}.` +
    (has(1024n) && has(65536n) ? ' Both are on, so the bot was likely re-added without its role: kick and re-invite it.' : ' Turn the missing one on for the bot (or its role) in this channel\'s Permissions.');
}

function reply(content, onlyYou) {
  return { type: 4, data: { content, flags: onlyYou ? 64 : 0, allowed_mentions: { parse: [] } } };
}

// Pinned messages, newest first. Newer API shape first, then the older one.
async function pins(env, channel = env.CHANNEL_ID) {
  const h = { Authorization: 'Bot ' + env.DISCORD_BOT_TOKEN };
  let r = await fetch(`${API}/channels/${channel}/messages/pins?limit=50`, { headers: h });
  if (r.ok) { const d = await r.json(); return (d.items || []).map(x => x.message); }
  r = await fetch(`${API}/channels/${channel}/pins`, { headers: h });
  if (r.ok) return await r.json();
  if (r.status === 403) throw new Error('the bot cannot read that channel (give it View Channel + Read Message History)');
  if (r.status === 404) throw new Error('channel not found (check the channel id secret)');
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
