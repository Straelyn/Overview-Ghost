# discord-sync: your Discord's pinned enemy list, for every OVERVIEW//GHOST

A small Cloudflare Worker. It does nothing until someone types **/sync-enemies** in Discord. Then it reads the pinned message in your enemies channel once, keeps the names, and serves them at `https://ghost-enemies.<you>.workers.dev/enemies.txt`. Everyone puts that address in **Hostiles → Shared list URL** in the overview.

No bot stays online, and the bot token lives only in Cloudflare's secret settings, never in the overview. The free Cloudflare plan is plenty.

## The pinned list

One name per line. Bullets (`-`, `*`, `•`, `1.`), **bold** and mentions are cleaned off, and anything after ` - `, ` — ` or ` | ` is treated as a note (`Raider Joe - podded us at FEN`). Tribes are lines starting `tribe:`, or every line under a heading that mentions tribes:

```
**Pilots**
- Raider Joe - podded us at FEN
- Some Pilot
**Tribes**
- Bad Corp
- BADC
```

Every pin in the channel is read, so keep other pins out of that channel. A pinned message holds up to 2,000 characters, which is roughly 150 names.

## Setup (once, about 15 minutes)

You need: a Discord server where you can manage apps, a free Cloudflare account, and Node.js (for `npx wrangler`).

1. **Discord app.** On the [Developer Portal](https://discord.com/developers/applications), choose **New Application**. Write down the **Application ID** and **Public Key** (General Information).
2. **Bot.** Under **Bot**: press **Reset Token** and copy the token. Turn on **Message Content Intent**, which the bot needs to see the pin's text.
3. **Invite it.** Under **OAuth2 → URL Generator**, tick `bot` and `applications.commands`, with permissions **View Channels** and **Read Message History**. Open the link and add it to your server. If your channels are locked down, let it see the enemies channel.
4. **Channel ID.** In Discord, turn on **Settings → Advanced → Developer Mode**, then right-click the enemies channel → **Copy Channel ID**.
5. **Worker.** In this folder:
   ```
   npx wrangler login
   npx wrangler kv namespace create ENEMIES
   ```
   Paste the id it prints into `wrangler.toml`. Then:
   ```
   npx wrangler secret put DISCORD_PUBLIC_KEY
   npx wrangler secret put DISCORD_BOT_TOKEN
   npx wrangler secret put CHANNEL_ID
   npx wrangler deploy
   ```
   Deploy prints the Worker's address, `https://ghost-enemies.<you>.workers.dev`.
6. **Connect Discord to it.** Back on the Developer Portal → General Information, set **Interactions Endpoint URL** to `https://ghost-enemies.<you>.workers.dev/interactions` and save. Discord checks it right away. If it won't save, the public key secret is wrong.
7. **Add the command.** Run `register-command.ps1` in PowerShell. It asks for the Application ID and bot token, and keeps neither.
8. **Who can use it.** Everyone can run `/sync-enemies`. That is safe, because it only copies the pin, and only members who can pin messages can change the list. To narrow it, use **Server Settings → Integrations → your app** (needs Manage Server).

Then pin the list, type `/sync-enemies`, and share `https://ghost-enemies.<you>.workers.dev/enemies.txt` with the tribe.

## Tribe places

The same Worker can share saved places from the overview's **Places** tab. It needs a key, because places are worth more to an enemy than a list of names.

1. Make a private channel for places and let the bot see it (**View Channel** and **Read Message History**). Copy its channel ID.
2. Make up a long key with no spaces, 16 characters or more. In this folder:
   ```
   npx wrangler secret put PLACES_CHANNEL_ID
   npx wrangler secret put PLACES_KEY
   npx wrangler deploy
   ```
3. Run `register-command.ps1` again. It adds `/sync-places` next to `/sync-enemies`.
4. Give tribemates the key and the address `https://ghost-enemies.<you>.workers.dev/places.txt`. They enter both in the overview under **Places → Tribe list**.

Day to day: press **Copy** on a place, paste it in the channel, pin the message, and type `/sync-places`. The reply is shown only to you. Unpin a message and sync again to remove its places. Up to 50 pinned messages are read, and up to 500 places.

Anyone with the key can read the whole list, so when someone leaves, run `npx wrangler secret put PLACES_KEY` with a new key and hand it out again. Overviews with the old key drop the shared places at their next read. Copies someone already saved can't be taken back.

## Rock scans

**From Ghost Suite 2.3.0 on, the overview sends rock scans to The Saints' Map instead, so this part is only used by older versions.**

The bot can also post Material Analyzer scans that members send with **Post rock scan** in the overview. It has its own key, so people who post rocks can't read the tribe's places with it.

1. Pick a channel. Give the bot **View Channel** and **Send Messages** there, and copy its channel ID.
2. Make up a key with no spaces, 16 characters or more. In this folder:
   ```
   npx wrangler secret put ROCKS_CHANNEL_ID
   npx wrangler secret put ROCKS_KEY
   npx wrangler deploy
   ```
3. Give tribemates the key and the address `https://ghost-enemies.<you>.workers.dev`. They enter both in the overview under **Mining → Bot setup**.

Anyone with the key can post rock scans, but nothing else: the Worker writes the message itself from the numbers. To shut someone out, set a new `ROCKS_KEY` and hand it out again.

## Day to day

Edit the pinned message, then type `/sync-enemies`. The bot replies with how many pilots and tribes it copied, and overviews pick it up within 5 minutes.

The enemy list address is readable by anyone who has it, the same as a shared text file. It holds only the names, never the token.
