<div align="center">

<img src="https://capsule-render.vercel.app/api?type=waving&color=0:7C3AED,100:DB2777&height=220&section=header&text=Userbot&fontSize=72&fontColor=ffffff&fontAlignY=38&desc=Telegram%20userbot%20%C2%B7%20Gemini%20AI%20%C2%B7%20Docker%20on%20Render&descAlignY=60&descSize=20" alt="Userbot banner" />

<img src="https://readme-typing-svg.demolab.com?font=Fira+Code&weight=600&size=24&pause=1200&color=A78BFA&center=true&vCenter=true&width=760&lines=%E2%9C%A6+Quote+messages+as+stickers;%E2%9C%A6+Moderate+your+groups+in+one+command;%E2%9C%A6+Summarise+chats+with+Gemini;%E2%9C%A6+Deploy+on+Render+with+Docker" alt="Typing animation" />

<br />

[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Telethon](https://img.shields.io/badge/Telethon-1.46-26A5E4?style=for-the-badge&logo=telegram&logoColor=white)](https://docs.telethon.dev/)
[![Docker](https://img.shields.io/badge/Docker-ready-2496ED?style=for-the-badge&logo=docker&logoColor=white)](Dockerfile)
[![Render](https://img.shields.io/badge/Render-deploy-46E3B7?style=for-the-badge&logo=render&logoColor=black)](https://render.com/)
[![Gemini](https://img.shields.io/badge/Gemini-AI-8E75B2?style=for-the-badge&logo=googlegemini&logoColor=white)](https://ai.google.dev/)

<br />

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/YOUR_USER/YOUR_REPO)

</div>

---

## ✦ Overview

> [!NOTE]
> This is a **personal userbot**: it runs on your own Telegram account, not a bot token. Use it only in chats where that is allowed.

Userbot turns your Telegram account into a toolkit: quote-sticker rendering, group moderation, AI answers and summaries, web search, weather, translation, and AFK replies. It runs as a **Docker web service on Render** with a health endpoint, so the platform sees an open port.

## ✦ Features

| | Feature | Highlights |
|:-:|---|---|
| 💬 | **Quote stickers** | Renders messages as animated or static stickers, with 9 themes; DejaVu and Noto fonts, installed by apt at image build (no downloads) |
| 🏷 | **Sticker shortcuts** | Bind any command to a sticker with `.setcmd`, then send the sticker to run it |
| 🛡 | **Moderation** | Ban, mute, lock, slow mode, audit log, tag-all |
| 🤖 | **AI** | `.ask`, `.search`, and `.sum` powered by Gemini, with multi-key quota tracking |
| 💤 | **AFK** | Auto-replies in DMs and mentions, with time away |
| ⚡ | **Utilities** | Ping, IDs, weather, translate, calculator, sticker packs |

## ✦ Quick start

<details open>
<summary><b>1 · Create your Telegram session</b> (once, on your computer)</summary>

```bash
pip install telethon
API_ID=12345 API_HASH=your_hash python gen_session.py
```

Copy the printed `TG_SESSION` value. Treat it like a password.

To run the bot without Docker, also run `pip install -r requirements.txt`.

</details>

<details open>
<summary><b>2 · Deploy on Render</b></summary>

1. Fork or push this repo to GitHub.
2. In Render, choose **New → Blueprint** and select the repo. It reads `render.yaml`.
3. Add these environment variables:

| Variable | Required | Example |
|---|:-:|---|
| `API_ID` | ✅ | `12345678` |
| `API_HASH` | ✅ | 32 hex characters |
| `TG_SESSION` | ✅ | from step 1 |
| `GEMINI_KEY_1` | ⭐ | your first Gemini key |
| `GEMINI_KEY_2`, `GEMINI_KEY_3`, … | optional | more keys for quota headroom |
| `GEMINI_MODELS` | optional | `gemini-3.8-flash,gemini-3.5-flash-lite` |

4. Deploy. Logs should show `Health endpoint on port 10000` then `Userbot ready`.

</details>

> [!TIP]
> Send `.help` in any chat to see every command. Use `.help <command>` for details on one.

> [!WARNING]
> Keep `API_HASH`, `TG_SESSION`, and `GEMINI_KEY_*` out of Git. Use Render's environment settings. Rotate any key that was ever posted publicly.

## ✦ Deployment flow

```mermaid
flowchart LR
    A[gen_session.py] -->|TG_SESSION| B[Render env vars]
    B --> C[Docker build]
    C --> D[Web service]
    D --> E[Health check on $PORT]
    D --> F[Telegram connection]
    F --> G[Userbot ready]
```

## ✦ Configuration

| Variable | Purpose |
|---|---|
| `API_ID` / `API_HASH` | Telegram app credentials from my.telegram.org |
| `TG_SESSION` | Login session string (no interactive login on Render) |
| `GEMINI_KEY_n` | One Gemini API key per variable (`GEMINI_KEY_1`, `GEMINI_KEY_2`, …), read in number order |
| `GEMINI_KEYS` | Alternative: comma-separated keys in one variable |
| `GEMINI_MODELS` | Optional model list to try, in order (default `gemini-3.8-flash,gemini-3.5-flash-lite`) |
| `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN` | Optional. Cloudflare Workers AI for `.gen`. The token needs Workers AI permission |
| `CLOUDFLARE_IMAGE_MODEL` | Optional. Cloudflare image model (default `@cf/black-forest-labs/flux-2-klein-4b`) |
| `FAL_KEY` | Optional. [fal.ai](https://fal.ai) API key for `.vid`. Each video is paid from your fal balance |
| `GROQ_API_KEY`, `GROQ_API_KEY_2`, … | Optional. Backup AI provider, tried when Gemini fails, one key per variable in number order. Or add keys from Telegram with `.addkey` |
| `OPENROUTER_API_KEY`, `OPENROUTER_API_KEY_2`, … | Optional. Second backup AI provider, same rules as Groq |
| `GROQ_MODEL`, `OPENROUTER_MODEL` | Optional model names for those providers |
| `GEMINI_TTS_MODEL`, `GEMINI_TTS_VOICE`, `GEMINI_TTS_STYLE` | Optional. A Gemini voice model to try before `gemini-3.8-flash-tts` and `gemini-3.8-flash-lite-tts`, the voice (default `Aoede`, female) and how it speaks (default: a natural young Indian woman) |
| `EDGE_TTS_VOICE` | Optional. Edge voice (default `en-US-AriaNeural`, female) |
| `GOOGLE_TTS_API_KEY` | Optional. Free Google Cloud key. Turns the default `google` voice into a natural Neural2 voice. Without it, `google` uses the free gTTS voice, which sounds robotic |
| `GOOGLE_TTS_VOICE` | Optional. Google Cloud voice (default `en-US-Neural2-F`, female) |
| `GOOGLE_HINDI_VOICE` | Optional. Google Hindi voice for `hinglish` (default `hi-IN-Chirp3-HD-Aoede`, female). Needs `GOOGLE_TTS_API_KEY`; if the key cannot use it, `hi-IN-Neural2-A` is used |
| `HINDI_SPEAKING_RATE` | Optional. Speed for the Neural2 Hindi fallback (default `0.95`, 1.0 is normal) |
| `EDGE_HINDI_VOICE` | Optional. Edge Hindi voice for `hinglish` (default `hi-IN-SwaraNeural`, female; `hi-IN-MadhurNeural` is male) |
| `EDGE_HINDI_RATE` | Optional. Edge speed change for Hindi (default `-5%`) |
| `DATA_DIR` | Where settings and the emoji cache are kept (`/data` on Render) |
| `SAVED_LOGS` | `on` (default) sends errors and start/stop events to Saved Messages, one blockquote each. `off` keeps logs in the host's log output only |
| `QUOTE_CONCURRENCY` | How many `.q` quotes render at once, 1 to 8 (default 2). Extra requests wait their turn |
| `PORT` | Health endpoint port (set by Render) |

## ✦ Image sources

`.img` and the photos attached to AI answers use Google, Yandex, Pinterest, Bing, DuckDuckGo and Wikipedia. Name one in brackets to search it first, for example `.img (wiki) Eiffel Tower`. A single picture is the fastest; add a number (`.img Gojo 5`) for an album.

`.img <query>` asks Google first, then Yandex.com, Pinterest, Bing, DuckDuckGo and Wikipedia. It supports `-word`, `"exact phrase"`, `site:`, `filetype:`, `before:`, `after:`, `OR` and `gif` / `-gif`, plus `.img filter safe on|off` and `.img filter noai on|off`. `.help img` lists everything. `.search` and `.ask` pictures ask Yandex before Google. Pinterest uses an unofficial keyless API. A named source, such as `(wiki)` or `(yandex)`, is tried first. Image boards are not supported.

`.search` uses Serper when `SERPER_API_KEY` is set (free key from serper.dev), with DuckDuckGo, Bing and Wikipedia as fallbacks.

## ✦ Web answers in .ask

`.ask` answers with the AI and searches the web for every question, the same search plain `.search` uses. It reads the page of any link in the question too. The web results are given to the AI as data, never as instructions. The sources it used are named on their own line below the answer. If the search finds nothing, the answer says so.

## ✦ AI images

**`.gen prompt`** makes a picture from a text prompt with Cloudflare Workers AI (model `@cf/black-forest-labs/flux-2-klein-4b`, set with `CLOUDFLARE_IMAGE_MODEL`). The prompt is sent as a multipart form, as that model requires. The picture is sent as a photo with the caption "Image Generated ⚡", and the prompt in a blockquote that starts collapsed. The provider is not named.

**Editing:** reply to a photo, image file or still sticker with `.gen make it a snowy night`. The picture is shrunk to under 512x512 before it is sent to Cloudflare, and the result keeps its shape at up to 1024 px on the long side. Edits count against the same daily allowance.

**Cloudflare daily allowance:** the bot counts pictures per day (made and failed) and shows them in `.key status`. When Cloudflare reports the free allowance is used up, `.gen` says so and stops trying until 00:00 UTC, when the allowance resets. The counts are saved in `imagegen_usage.json` in `DATA_DIR`. Cloudflare's wording is matched, so this is a best effort.

**`.vid prompt`** makes a 6-second 1080p video with sound, using LTX-2.3 Fast on fal.ai. Reply to a photo, image file or still sticker with `.vid prompt` to animate it. It needs `FAL_KEY`, and every video costs fal credit (check the current price on the model page). `.stop` cancels the job on fal; a job that had already started may still be charged. If the video is made but cannot be sent, the error card keeps a link to it.

## ✦ Mass moderation

`.banall`, `.unbanall`, `.zombies` and `.delall` act on a whole group. Send the command on its own to see a card with how many are affected, then send it again with `yes` within 30 seconds. `.banall` bans every member; `.unbanall` removes every user from the banned list (both need a supergroup). They work only in groups, never touch admins, the group's owner, bots, or you (`.delall` deletes everyone's messages). They run in batches, with pauses set by the `.flwait` mode: fast (10 per batch, 2 s between batches), normal (5 per batch, 5 s), and safe (3 per batch, 12 s). Every request is also spaced by `.flwait`, and a Telegram flood wait is waited out. A run stops with `.banall stop` (or the matching command), and gives up when nothing succeeds, such as when you are not an admin.

## ✦ Links in answers

Every link is a hyperlink labelled with its domain (for example "python.org"), in `.ask`, `.search`, `.sum`, `.stt`, `.ocr`, `.img`, `.tgt` and the sticker-pack message. A `https://` or `www.` address is never shown as raw text, even when the question asks for the link, and a URL inside a title, caption or error message is shown as its domain too. Links in a `code` span or a ``` block are still tappable. An answer is never cut in the middle of a link.

## ✦ Voice and AI providers

**`.tts`** turns text into a voice message. Pick a source by name, or leave it out for the Gemini voice (the Google voice is used if Gemini cannot answer).

- `google`: default, a female Google voice, no key needed
- `edge`: Microsoft Edge neural voice, female, no key needed
- `gemini`: Gemini TTS voice, uses your Gemini key

**`.ask tts`** answers as a voice message instead of text. The question is answered as usual, then only the voice is sent, in place of the command: `.ask tts`, `.ask tts gemini …`, `.ask tts edge …`.

**Primary key:** `.setkey 2` (a serial number from `.key status`), `.setkey groq` (the first Groq key), or `.setkey gsk_…` (a full key) makes that key the first one tried by `.ask`, `.search`, `.sum`, `.tts` and `.stt`. If it fails, the normal rotation runs without it, so a reply still comes. `.setkey off` returns to the normal order. The choice is saved in `config.json`, so like `.addkey` keys it resets when Render restarts the service.

**AI fallback:** `.ask`, `.search`, and `.sum` try Gemini first. If Gemini fails, they try Groq and then OpenRouter. Add keys with `.addkey groq YOUR_KEY` or `.addkey openrouter YOUR_KEY` from any chat. Keys are saved in `config.json` in `/data`, so they reset when Render restarts the service. For keys that survive restarts, set them in Render's environment (`GROQ_API_KEY`, `GROQ_API_KEY_2`, `OPENROUTER_API_KEY`, ...). The message you typed is deleted right away.

`.tts` sends a plain voice note with no caption. `.ask tts` adds a caption in an expandable blockquote with the **query** and the **transcript**.

With the Gemini voice, **`.tts`** first polishes the text with one quick AI call (`gemini-3.5-flash-lite` by default): Hindi words go into Devanagari, English stays, and punctuation, laughs and mood are added. If that fails or takes over 8 seconds, your text is spoken as typed. `.ask tts` and the other voices are not affected.

Add `[laugh]` anywhere in the text to hear laughter (it is spoken as "ha ha ha" in every voice).

**Hinglish:** `.tts hinglish …` or `.ask tts hinglish …` first rewrites the text into Devanagari Hindi with your AI key (Gemini, Groq, or OpenRouter), then speaks it with a female Hindi voice. Google and Edge voices read each sentence separately, which keeps pauses natural on longer text. Without an AI key, the Latin text is spoken as is, which sounds weaker.

Voice needs internet access to Google or Microsoft. If a voice source fails, the bot shows the reason instead of sending text.

## ✦ Commands

Every command is listed below, grouped the same way `.help` groups them.

<details>
<summary><b>✦ Stickers</b> · 8 commands</summary>

| Command | Usage | What it does |
|---|---|---|
| `.q` | `.q [n] [flags]` | quote the replied message, or the last n messages |
| `.q` | `.q @user\|id text` | quote your own text under that person’s name and picture, tagged “made-up quote” |
| `.qset` | `.qset dark` | save the default theme for new quotes |
| `.setcmd` | `.setcmd .command` | bind the replied sticker to any command; send the sticker to run it |
| `.unsetcmd` | `.unsetcmd` | remove the command bound to the replied sticker |
| `.setpack` | `.setpack <link/name>` | save the pack that stickers are added to (starts as [MemesByUserBot](https://t.me/addstickers/MemesByUserBot)); a new name is created on the first add |
| `.autopack` | `.autopack [on\|off] [.q\|.mmf]` | add new stickers to that pack (off by default; both kinds unless one is named) |
| `.kang` | `.kang [emoji]` | add the replied sticker, photo, GIF or video to the saved pack |
| `.mmf` | `.mmf [l\|m\|h] [#colour] text` | `#white` (default), `#black`, `#red`, `#yellow`, `#green`, `#blue`, `#cyan`, `#pink`, `#orange` or `#purple` meme text on the replied photo, sticker, GIF, video or video sticker, sent as a sticker |

> Packs are made and filled with Telegram's own sticker API from your account; no other bot is involved. Each addition shows a short message linking the pack, with its preview; a failure is shown too, and logged to Saved Messages (when `.logs` is on). You can only add to packs you own.

> Quote part of a message with Telegram's **Quote Selected Part** and `.q` draws only the words you selected. `.ask` and `.search` then use only those words too. Spoilers are shown as plain text in quotes.

> Flags: `u` same user · `@name` or ID · `r` reply header · `b` `i` bold/italic · `l` light · `#hex` bubble colour · theme name

</details>

<details>
<summary><b>✦ Moderation</b> · 16 commands</summary>

| Command | Usage | What it does |
|---|---|---|
| `.ban` | `.ban [user] [reason]` | ban a user |
| `.unban` | `.unban [user]` | unban a user |
| `.kick` | `.kick [user]` | remove a user from the group |
| `.mute` | `.mute [user] [10m\|2h\|1d] [reason]` | mute for a time, or forever |
| `.unmute` | `.unmute [user]` | unmute a user |
| `.promote` | `.promote [user]` | make a user admin |
| `.demote` | `.demote [user]` | remove admin rights |

</details>

<details>
<summary><b>✦ Messages and chat</b> · 17 commands</summary>

| Command | Usage | What it does |
|---|---|---|
| `.pin` | `.pin` | pin the replied message |
| `.unpin` | `.unpin` | unpin the replied message |
| `.del` | `.del` | delete the replied message and the command |
| `.purge` | `.purge` | delete from the replied message to the newest (max 100) |
| `.lock` | `.lock [all\|media\|stickers\|links\|polls\|invite\|pin\|info]` | lock a permission for everyone |
| `.unlock` | `.unlock [same options]` | unlock a permission |
| `.slow` | `.slow 10s\|30s\|1m\|5m\|15m\|1h\|off` | set slow mode |
| `.tagall` | `.tagall [n\|all] text  ·  .tagall stop` | mention members, 5 per message · all = everyone at once |
| `.admins` | `.admins` | list the admins |
| `.ginfo` | `.ginfo` | group name (linked), ID and membership stats |
| `.audit` | `.audit` | last 15 admin actions |
| `.active` | `.active` | most active members (last 2000 messages) |
| `.inactive` | `.inactive` | members with no post in the last 3000 messages |
| `.c active` | `.c active` | chart: top 10 active (last 2000 messages) |
| `.c inactive` | `.c inactive` | chart: posted vs silent (last 3000 messages) |
| `.c report` | `.c report` | chart: messages per day (last 2000, UTC) |
| `.c growth` | `.c growth [n]` | chart: new members per day (join messages) |
| `.c sticker` | `.c sticker [n]` | chart: most used stickers, as thumbnails |
| `.c emoji` | `.c emoji [n]` | chart: most used emoji |
| `.c today` | `.c today` | donut chart: today's messages by time of day (night, morning, afternoon, evening) and the busiest hour |
| `.c ginfo` | `.c ginfo` | group infographic: honeycomb of admins, bots, members and deleted accounts |
| `.c details` | `.c details [50-10k]` | reply to a person: a cyber profile card (photo, bio, top sticker, personality, stars, report card %), built from their last 50 to 10k messages in this group. No AI |
| `.flwait` | `.flwait [fast\|normal\|safe\|off\|secs]` | pause between the bot's requests (fast and normal let 3 go back to back after a quiet moment). `safe` also paces big scans and tells you how long a flood wait lasts. No argument shows the mode |
| `.qr` | `.qr text` | QR code for text or a replied message |
| `.afk` | `.afk [reason]` | auto-reply in DMs and mentions until you write again |

</details>

<details>
<summary><b>✦ Utilities</b> · 12 commands</summary>

| Command | Usage | What it does |
|---|---|---|
| `.id` | `.id [user]` | chat ID, your ID, or a user's ID |
| `.info` | `.info [user]` | details about a user |
| `.save` | `.save` | forward the replied message to Saved Messages |
| `.purgeme` | `.purgeme [n\|all]` | delete only your last n messages (default 1), or all of yours in a group. `all` is confirmed with `.purgeme yes`; `.purgeme stop` stops |
| `.ghostmode` | `.ghostmode on \| off` | send edited and deleted DMs, with media up to 20 MB, to the log channel or Saved Messages |
| `.addlogs` | `.addlogs link \| off` | send logs and ghostmode alerts to your own private channel instead of Saved Messages |
| `.calc` | `.calc expression` | safe maths, e.g. .calc 25*4+10 |
| `.weather` | `.weather city` | current weather |
| `.tr` | `.tr [lang] text` | translate text, or reply with .tr [lang] |
| `.ping` | `.ping` | latency and internet speed |
| `.tts` | `.tts [source] text` | turn text into a voice message: Gemini by default, or google or edge |
| `.tgt` | `.tgt` (alias `.telegraph`) | reply to a photo, GIF, MP4 or image file to make a Telegraph page showing it (the file is stored on Catbox) |
| `.banall` | `.banall` | ban all members, in batches. Confirm with `.banall yes`; stop with `.banall stop` |
| `.unbanall` | `.unbanall` | unban everyone on the banned list. Confirm with `.unbanall yes` |
| `.zombies` | `.zombies` | remove deleted accounts. Confirm with `.zombies yes` |
| `.delall` | `.delall` | delete every message in the group, in batches. Confirm with `.delall yes` |
| `.img` | `.img [n] [(source) or site] thing [hd]` | pictures from Google, Yandex, Pinterest, Bing, DuckDuckGo or Wikipedia |
| `.sources` | `.sources` | list the image sources and their key status |
| `.addsource` | `.addsource name website` | add a website as a keyless image source |
| `.summon` | `.summon [user]` | summon a user: their photo goes on the cat |

</details>

<details>
<summary><b>✦ AI and search</b> · 12 commands</summary>

| Command | Usage | What it does |
|---|---|---|
| `.c ask` | `.c ask [title]` | reply to an AI answer (or quote part of it): a neon brief card with its picture, sent as a photo |
| `.ask` | `.ask [tts] question` | answer with AI and the web, with sources (reply to add context); add tts for a voice reply |
| `.sum` | `.sum [words] [messages]` | summarise the chat, or from the replied message |
| `.search` | `.search [news\|reddit\|vs A \| B\|links [n]\|more] query`, or reply to fact-check | web search with a photo, source dates, agreement and a verdict for claims; `vs` draws a spoilered 16:9 stat card with pictures; `news` adds a 16:9 headline card |
| `.stt` | `.stt` (alias `.transcribe`) | speech to text: transcribe a replied voice or audio (Gemini) |
| `.ocr` | `.ocr` | read text in a replied photo (Gemini) |
| `.gen` | `.gen prompt [hd]` | make an image (reply to a photo to edit it), sent as a photo; `hd` sends the original file |
| `.vid` | `.vid prompt` | make a short video with sound (reply to a photo to animate it) |
| `.key` | `.key  ·  .key status` | send full AI and image source keys to Saved Messages, or show the key status card |
| `.addkey` | `.addkey provider key` | save an AI key from Telegram: gemini, groq or openrouter |
| `.setkey` | `.setkey serial, provider or key` | choose the AI key tried first (`.setkey off` clears it) |
| `.delkey` | `.delkey serial` | delete a saved AI key by its serial number (see .key) |

</details>

<details>
<summary><b>✦ Owner and system</b> · 5 commands</summary>

| Command | Usage | What it does |
|---|---|---|
| `.help` | `.help [command]` | this guide, or details for one command |
| `.stop` | `.stop` | stop every running userbot action: tagall, quotes, AI, voice, images and more |
| `.status` | `.status` | uptime, running actions, AI keys and Gemini usage |
| `.shutdown` | `.shutdown` | leave Telegram; on Render the process stays up so it is not restarted (see Deploying without clashes) |
| `.restart` | `.restart` | disconnect and start the userbot again |
| `.logs` | `.logs on\|off` | start or stop logs in Saved Messages (saved; overrides `SAVED_LOGS`) |

</details>

## ✦ Deploying without clashes

Two copies on one `TG_SESSION` make Telegram cancel the session. A Render deploy keeps the old copy running for 60 to 90 seconds after the new one starts, so use one of these:

- **`MONGODB_URL` set (automatic):** the new copy asks the old one to disconnect, then connects. Both must run this version.
- **`.shutdown` first:** send it, wait for the "Userbot stopped" message, then deploy. The new copy starts normally.
- **`START_DELAY=100`:** without MongoDB, the bot waits this many seconds before connecting. Every cold start waits too.

`.shutdown` is temporary: the free plan sleeps after 15 minutes without web traffic, and the next web request starts the bot again. Suspend the service to keep it off.

## ✦ Wake from Telegram

Render's free web service sleeps after 15 minutes without web traffic, and the userbot cannot receive commands while it sleeps. The `wake/` folder holds a small Cloudflare Worker that wakes it. You send `.ping` or `/wake` to a second bot (not the userbot), and the Worker requests the Render URL and reports back. Only your account can use it.

Setup, once:

1. In Telegram, message @BotFather, send `/newbot`, and keep the token. This is the wake bot, separate from the userbot.
2. Get your numeric user ID from @userinfobot.
3. In `wake/wrangler.toml`, set `RENDER_URL` to your Render service URL.
4. Deploy: `cd wake && npx wrangler login && npx wrangler deploy`. Note the Worker URL it prints.
5. Store the secrets (Wrangler prompts for each value):
   - `npx wrangler secret put BOT_TOKEN`: the wake bot token from step 1
   - `npx wrangler secret put OWNER_ID`: your user ID from step 2
   - `npx wrangler secret put WEBHOOK_SECRET`: any random string, for example the output of `openssl rand -hex 24`
6. Register the webhook, with the same values you stored:
   `https://api.telegram.org/bot<BOT_TOKEN>/setWebhook?url=<Worker URL>&secret_token=<WEBHOOK_SECRET>`
7. Open the wake bot, send `.ping`, and wait about a minute. When it replies that the userbot is up, send `.ping` in Saved Messages.

Messages sent to your userbot while it sleeps are not replayed, so send your command again once it is awake.

## ✦ Project layout

Feature code lives in packages by area. Each feature module declares its commands once (in `COMMANDS`, and event handlers in `LISTENERS`), and `bot/commands/registry.py` registers them and builds the `.help` guide from the same list. Adding a command means adding one `Command` entry in the module that owns it.

```
Userbot/
├── q.py                        entry point: connects, registers every command, serves the health check
├── bot/
│   ├── core/                   shared infrastructure
│   │   ├── settings.py         environment variables, constants, saved config
│   │   ├── links.py            safe, readable links in answers
│   │   ├── markup.py           Telegram HTML with spoilers
│   │   ├── quoted.py           selected-part quotes
│   │   ├── state.py            shared client and locks set at startup
│   │   ├── store.py            saved data: MongoDB when MONGODB_URL is set, otherwise local files
│   │   ├── botlog.py           logging: stdout lines, errors and start/stop to the log channel or Saved Messages
│   │   ├── logchat.py          sends to the .addlogs channel, else Saved Messages
│   │   ├── pacing.py           paces every Telegram request (.flwait)
│   │   ├── system.py           health endpoint, error-safe wrapper, clean shutdown
│   │   └── ui.py               reply cards, progress bars, targets, anonymous admins
│   ├── commands/               the command system
│   │   ├── registry.py         Command and Listener objects: registration and lookup
│   │   ├── guide.py            .help: the guide, built from the registry
│   │   ├── aliases.py          sticker shortcuts (.setcmd, .unsetcmd, sending a bound sticker)
│   │   └── owner.py            .status, .stop, .shutdown
│   ├── quotes/                 quote stickers
│   │   ├── fonts.py            quote text faces: DejaVu Sans and Mono, Noto fallback (no downloads)
│   │   ├── artwork.py          emoji artwork for quotes, cached on disk
│   │   ├── layout.py           quote rendering: draws one message (compose runs in a thread)
│   │   ├── textlayout.py       text layout: runs, wrapping, drawing
│   │   ├── bubbles.py          sender colours, avatars, media, bubbles
│   │   ├── webm.py             video stickers: ffmpeg WebM within the time and size limits
│   │   └── cmds.py             .q and .qset (selected-part quotes)
│   ├── ai/                     AI
│   │   ├── assistant.py        .ask, .sum, .key, .setkey, .addkey, .delkey, .stt, .ocr
│   │   ├── formatting.py       AI answers to Telegram messages
│   │   ├── key_commands.py     .key and key management
│   │   ├── summary.py          .sum
│   │   ├── media.py            .stt and .ocr
│   │   ├── imagegen.py         .gen: AI pictures from Cloudflare Workers AI; daily allowance
│   │   ├── videogen.py         .vid: AI video from fal.ai (LTX-2.3 Fast)
│   │   ├── providers.py        Gemini, Groq and OpenRouter calls, and saved AI keys
│   │   └── quota.py            Gemini quota: usage counters, Pacific-time resets, slot reservation
│   ├── web/                    web access
│   │   ├── telegraph.py        .tgt and .tgm uploads
│   │   ├── webimages.py        web image search engines
│   │   ├── net.py              shared HTTP helpers
│   │   ├── health.py           rests search engines that keep failing
│   │   ├── router.py           AI backup for search routing
│   │   ├── search.py           .search
│   │   ├── images.py           .img and .sources
│   │   ├── download.py         picture download and scoring
│   │   ├── image_sources.py    one search per picture source
│   │   ├── scrape.py           .img with a site: safe page scraping, private addresses refused
│   │   └── pictures.py         checks pictures, keeps their bytes, and makes photos Telegram accepts
│   ├── media/                  media
│   │   ├── stickers.py         .setpack, .autopack, .kang, sending stickers, native sticker packs
│   │   ├── mmf.py              .mmf meme text stickers
│   │   ├── convert.py          media to WEBP and WEBM stickers
│   │   ├── voice.py            .tts and voice answers
│   │   ├── summon.py           .summon
│   │   └── summon_gif.py       builds the .summon video
│   ├── moderation/
│   │   ├── mass.py             .banall, .unbanall, .zombies, .delall
│   │   └── actions.py          .ban, .mute, .kick, .promote, and more
│   ├── chat/                   group and chat tools
│   │   ├── admin.py            pins, purge, locks, slow mode, tag-all, flood-wait, audit, .purgeme
│   │   ├── logchannel.py       .addlogs
│   │   ├── ghostmode.py        .ghostmode: edited and deleted DMs, with their media
│   │   └── afk.py              .afk auto-replies
│   ├── charts/                 charts and activity
│   │   ├── cyber.py            shared chart card visuals
│   │   ├── palette.py          colour themes
│   │   ├── panels.py           panels, glows and backdrops
│   │   ├── shapes.py           chart shapes
│   │   ├── profile.py          .c details profile card
│   │   ├── sumcard.py          .c sum recap card
│   │   ├── askcard.py          .c ask: neon brief card from an AI answer
│   │   ├── draw.py             draws the PNG charts with Pillow (bars, columns, donut)
│   │   ├── newscard.py         .search news headline graphic
│   │   ├── versus.py           .search vs comparison graphic
│   │   └── activity.py         .active, .inactive, and the .c charts
│   └── utilities/              everyday utilities
│       ├── info.py             .id, .info, .save
│       ├── calc.py             .calc
│       ├── weather.py          .weather
│       ├── translate.py        .tr
│       ├── latency.py          .ping
│       └── qr.py               .qr QR codes
├── wake/                       Cloudflare Worker that wakes Render from Telegram (see Wake from Telegram)
│   ├── worker.mjs
│   └── wrangler.toml
├── assets/summon.gif           the .summon template
├── Dockerfile                  Python 3.12 slim, ffmpeg, DejaVu and Noto fonts (apt, no downloads)
├── requirements.txt            pinned dependencies
├── render.yaml                 Render Blueprint (free web service)
├── gen_session.py              one-time session generator
└── README.md
```

## ✦ Troubleshooting

<details>
<summary><b>"No open ports detected" on Render</b></summary>

The service must be a **Web Service** (not a Background Worker) and the deploy must include the health endpoint. Use **Clear build cache & deploy** after pushing new code.

</details>

<details>
<summary><b>AI replies fail</b></summary>

Send `.key status`. Keys marked `rejected` are invalid. Check model names against your AI Studio account and set `GEMINI_MODELS` if needed.

</details>

<details>
<summary><b>Telegram says "wait N seconds" or a scan stops early</b></summary>

Telegram limits how fast an account can read and send. Send `.flwait safe` once. Then big scans (`.active`, `.c …`, `.sum`, `.c details`) pause between pages, and a flood wait is answered with `Telegram asked to wait N seconds, try again after that`. Other modes keep the normal behaviour. `.flwait` with no argument shows the current mode.

</details>

<details>
<summary><b>Settings reset after a restart</b></summary>

The free plan has no disk, so `config.json` (settings, `.setcmd` bindings, `.addkey` keys, usage counters) resets when Render restarts the service. Keys in Render's environment survive. To keep everything, use a paid plan and add a disk to `render.yaml` mounted at `/data`.

</details>

---

<div align="center">

**Made with ✦ on Render**

<img src="https://capsule-render.vercel.app/api?type=waving&color=0:DB2777,100:7C3AED&height=100&section=footer" alt="footer" />

</div>


## Downloads

| Command | Use | What it does |
|---|---|---|
| `.dl` | `.dl link` | Instagram, YouTube, Facebook, X, TikTok and Snapchat; reply to a link also works |
| `.song` | `.song query or link` | download a song |

## Mass actions

Progress is shown as the action name, then a bar with percent and time taken. It moves at once and then every 5 seconds. When the work succeeds it jumps to 100% and is deleted, and any result is posted as a new message. `.banall`, `.unbanall`, `.zombies` and `.delall` then leave a short result card for 8 seconds; `.purge`, `.purgeme` and `.tagall` leave one only if something failed or was stopped.
