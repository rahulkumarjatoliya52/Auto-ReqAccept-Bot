<div align="center">

<img src="https://capsule-render.vercel.app/api?type=waving&color=0:2AABEE,100:1E3A8A&height=160&section=header" width="100%" alt="" />

<img src="https://readme-typing-svg.demolab.com?font=Poppins&weight=700&size=40&duration=2200&pause=100000&color=2AABEE&center=true&vCenter=true&repeat=false&width=760&height=70&lines=Auto+Request+Accept+Bot" alt="Auto Request Accept Bot" />

<img src="https://readme-typing-svg.demolab.com?font=JetBrains+Mono&weight=500&size=18&duration=3200&pause=900&color=8B949E&center=true&vCenter=true&width=640&lines=Approves+join+requests+in+milliseconds;Greets+every+new+member+in+DM;Broadcasts+to+all+users+with+live+progress" alt="Approves join requests · Greets new members · Broadcasts to all users" />

<br />

<img src="https://img.shields.io/badge/version-2.1.0-2AABEE?style=for-the-badge" alt="Version 2.1.0" />
<img src="https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.12" />
<img src="https://img.shields.io/badge/Kurigram-Pyrogram%20fork-2AABEE?style=for-the-badge&logo=telegram&logoColor=white" alt="Kurigram" />
<img src="https://img.shields.io/badge/MongoDB-async-47A248?style=for-the-badge&logo=mongodb&logoColor=white" alt="MongoDB" />
<img src="https://img.shields.io/badge/Docker-ready-2496ED?style=for-the-badge&logo=docker&logoColor=white" alt="Docker ready" />
<a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-F7B93E?style=for-the-badge" alt="MIT License" /></a>

<br /><br />

<b>A fast, fully configurable Telegram bot that approves channel and group join requests,<br />welcomes every new member in private and lets you broadcast to all of them.</b>

<br /><br />

<a href="#-features">Features</a> •
<a href="#-deployment">Deployment</a> •
<a href="#-keeping-the-bot-online">Uptime</a> •
<a href="#%EF%B8%8F-configuration">Configuration</a> •
<a href="#%EF%B8%8F-message-formatting">Formatting</a> •
<a href="#-commands">Commands</a> •
<a href="#-upgrading-from-v1">Upgrading</a>

</div>

<br />

## ✨ Features

<table>
<tr>
<td width="50%" valign="top">

**⚡ Instant approval**<br />
<sub>Approves join requests as they arrive, or after a delay you choose. Can be limited to the chats you list.</sub>

**💌 Welcome DM**<br />
<sub>Sends each requester a private welcome with text, a photo and link buttons, personalised with their name and the chat title.</sub>

**📣 Broadcast**<br />
<sub>Reply to any message with <code>/broadcast</code> to copy it to every user. A live progress bar shows the ETA, and <code>/cancel</code> stops it.</sub>

</td>
<td width="50%" valign="top">

**🧹 Self-cleaning database**<br />
<sub>Users who blocked the bot or deleted their account are removed after each broadcast. Duplicate records are cleaned up automatically.</sub>

**🔐 100% environment-driven**<br />
<sub>Texts, photos, buttons, admins and behaviour all come from environment variables. Nothing is hard-coded.</sub>

**🩺 Always online**<br />
<sub>Keep-alive ping so free hosts don't put the bot to sleep, a watchdog that restarts it if Telegram stops answering, a health check, clear start-up errors and a Docker image.</sub>

</td>
</tr>
</table>

## 🧭 How it works

```mermaid
flowchart LR
    A([User taps a join link]) --> B{Chat in<br/>ALLOWED_CHATS?}
    B -- no --> X([Ignored])
    B -- yes --> C[(Save user<br/>to MongoDB)]
    C --> D[Send welcome DM]
    D --> E{AUTO_APPROVE}
    E -- true --> F([Approve after<br/>APPROVE_DELAY])
    E -- false --> G([Left pending<br/>for your admins])
```

> [!NOTE]
> The welcome message is sent **before** approval on purpose: Telegram only lets a bot message a requester while the request is still pending.

## 🚀 Deployment

**Before you start, collect these five values:**

| Variable | Where to get it |
| :-- | :-- |
| `API_ID` and `API_HASH` | [my.telegram.org](https://my.telegram.org) → *API development tools* |
| `BOT_TOKEN` | [@BotFather](https://t.me/BotFather) → `/newbot` |
| `ADMINS` | Your numeric Telegram user ID (bots such as [@userinfobot](https://t.me/userinfobot) show it) |
| `DB_URL` | A MongoDB connection string. A free [MongoDB Atlas](https://www.mongodb.com/atlas) cluster is enough |

Then **add the bot as an admin** of your channel or group with the **Invite users via link** permission, and create an invite link with **Request admin approval** turned on.

<details>
<summary><b>☁️ Koyeb</b> <sub>(recommended, free tier)</sub></summary>
<br />

[![Deploy to Koyeb](https://www.koyeb.com/static/images/deploy/button.svg)](https://app.koyeb.com/deploy?type=git&builder=buildpack&repository=github.com/rahulkumarjatoliya52/Auto-ReqAccept-Bot&branch=main&name=auto-req-accept-bot&ports=8000;http;/&env[API_ID]=&env[API_HASH]=&env[BOT_TOKEN]=&env[ADMINS]=&env[DB_URL]=)

1. Click the button and sign in.
2. Fill in the five required variables and any [optional ones](#%EF%B8%8F-configuration).
3. Deploy. The service answers health checks on port `8000`.
4. The keep-alive turns itself on. Also add the backup ping from [Keeping the bot online](#-keeping-the-bot-online).

</details>

<details>
<summary><b>🟣 Heroku</b></summary>
<br />

[![Deploy to Heroku](https://www.herokucdn.com/deploy/button.svg)](https://heroku.com/deploy?template=https://github.com/rahulkumarjatoliya52/Auto-ReqAccept-Bot)

Fill in the variables on the form and click **Deploy app**. The `Procfile` starts the bot on a web dyno.

</details>

<details>
<summary><b>🐳 Docker</b></summary>
<br />

```bash
git clone https://github.com/rahulkumarjatoliya52/Auto-ReqAccept-Bot
cd Auto-ReqAccept-Bot
cp .env.example .env        # then fill in your values
docker build -t reqbot .
docker run -d --name reqbot --env-file .env --restart unless-stopped -p 8000:8000 reqbot
```

Follow the logs with `docker logs -f reqbot`.

</details>

<details>
<summary><b>🖥️ VPS / local machine</b> <sub>(Python 3.11+)</sub></summary>
<br />

```bash
git clone https://github.com/rahulkumarjatoliya52/Auto-ReqAccept-Bot
cd Auto-ReqAccept-Bot
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then fill in your values
python3 bot.py
```

To keep it running after you log out, start it inside `tmux` (detach with <kbd>Ctrl</kbd>+<kbd>B</kbd> then <kbd>D</kbd>) or run it as a `systemd` service. Set `WEB_SERVER=false` if nothing needs the health check.

</details>

> [!IMPORTANT]
> Never commit your `.env` file or share your `BOT_TOKEN`. The `.gitignore` already excludes `.env` and session files.

## 🟢 Keeping the bot online

Free plans put a web service to sleep when its URL gets no visits: Koyeb after 1 hour, Render after 15 minutes. A sleeping bot stops answering, so the bot protects itself:

- **Keep-alive ping.** Every `PING_INTERVAL` seconds (5 minutes by default) the bot visits its own public URL. On Koyeb and Render it finds the URL by itself. Anywhere else, set `PING_URL`.
- **Watchdog.** The bot checks its Telegram connection every minute. If Telegram hasn't answered for 5 minutes in a row, the bot exits and the host restarts it with a fresh connection.
- **Backup ping (recommended).** A bot that is already asleep can't ping itself. A free monitor such as [UptimeRobot](https://uptimerobot.com) or [cron-job.org](https://cron-job.org) that opens `https://<your-app-url>/health` every 5 minutes wakes it up again.

The log shows `Keep-alive on: visiting … every 300s.` when the ping is running.

## ⚙️ Configuration

Every setting is an environment variable. On a VPS, put them in a `.env` file. [`.env.example`](.env.example) lists them all with comments.

### Required

| Variable | Description |
| :-- | :-- |
| `API_ID` | Telegram API ID |
| `API_HASH` | Telegram API hash |
| `BOT_TOKEN` | Bot token from @BotFather |
| `ADMINS` | One or more admin user IDs, separated by spaces or commas |
| `DB_URL` | MongoDB connection string |

### Join requests

| Variable | Default | Description |
| :-- | :-: | :-- |
| `AUTO_APPROVE` | `true` | Approve requests automatically. With `false` the bot only greets and saves users |
| `APPROVE_DELAY` | `0` | Seconds to wait before approving |
| `ALLOWED_CHATS` | *all* | Chat IDs to handle (start with `-100`). Empty means every chat where the bot is an admin |
| `SEND_WELCOME` | `true` | Send the welcome DM |
| `WELCOME_TEXT` | *built-in* | Welcome message, see [formatting](#%EF%B8%8F-message-formatting) |
| `WELCOME_PHOTO` | *none* | Image URL, Telegram `file_id` or local file path |
| `WELCOME_BUTTONS` | *none* | Buttons under the welcome message |

### `/start` message

| Variable | Default | Description |
| :-- | :-: | :-- |
| `START_TEXT` | *built-in* | Reply to `/start` |
| `START_PHOTO` | *none* | Image URL, Telegram `file_id` or local file path |
| `START_BUTTONS` | *none* | Buttons under the `/start` message |

### Extras

| Variable | Default | Description |
| :-- | :-: | :-- |
| `DB_NAME` | `Cluster0` | MongoDB database name (v1 used `Cluster0`) |
| `LOG_CHANNEL` | *off* | Chat ID where the bot posts new users, start-ups and broadcast reports. The bot must be an admin there |
| `BROADCAST_DELAY` | `0.05` | Seconds between broadcast messages (`0.05` ≈ 20 messages a second) |
| `WEB_SERVER` | `true` | Run the health-check server (`/` and `/health`) |
| `PORT` | `8000` | Port of the health-check server. Most hosts set this for you |
| `PING_URL` | *auto* | URL the keep-alive visits. Found by itself on Koyeb and Render |
| `PING_INTERVAL` | `300` | Seconds between keep-alive visits. `0` turns the keep-alive off |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |

> [!TIP]
> A wrong value stops the bot at start-up with a plain message naming the variable, for example
> `Configuration error: START_BUTTONS: can't read button 'Join us https://t.me/x'`.

## ✍️ Message formatting

Texts accept **HTML** (`<b>`, `<i>`, `<u>`, `<s>`, `<code>`, `<a href="…">`, `<blockquote>`) and **Markdown** (`**bold**`, `__italic__`). Hosting dashboards usually only take one line, so type `\n` wherever you want a line break.

<table>
<tr><th>Placeholder</th><th>Replaced with</th></tr>
<tr><td><code>{mention}</code></td><td>The user's first name, linked to their profile</td></tr>
<tr><td><code>{first_name}</code> <code>{last_name}</code> <code>{full_name}</code></td><td>Parts of the user's name</td></tr>
<tr><td><code>{username}</code></td><td><code>@username</code>, or empty if the user has none</td></tr>
<tr><td><code>{id}</code></td><td>The user's numeric ID</td></tr>
<tr><td><code>{title}</code></td><td>Title of the channel or group <sub>(welcome message only)</sub></td></tr>
<tr><td><code>{bot_name}</code></td><td>The bot's name</td></tr>
</table>

**Buttons** use `Text - URL`. Put `|` between buttons on the same row and `\n` to start a new row:

```env
WELCOME_TEXT=👋 <b>Hi {mention}!</b>\n\nWelcome to <b>{title}</b> 🎉\n<i>Tap below to explore more.</i>
WELCOME_BUTTONS=📢 Updates - https://t.me/your_channel | 💬 Support - https://t.me/your_support\n🌐 Website - https://example.com
```

## 🤖 Commands

| Command | Who | What it does |
| :-- | :-: | :-- |
| `/start` | Everyone | Shows the start message and saves the user for broadcasts |
| `/stats` | Admins | Total users, new users today, uptime and current settings (`/users` works too) |
| `/broadcast` | Admins | Reply to any message with it to copy that message to every user |
| `/cancel` | Admins | Stops the running broadcast |

Admins get these commands in the bot's menu automatically once they have opened the bot.

> [!NOTE]
> Telegram lets a bot message only people who have pressed **Start** in it. Users who only sent a join request show up as *Never started the bot* in the report. To reach more of them, add a button to `WELCOME_BUTTONS` that opens the bot, for example `🤖 Start the bot - https://t.me/YourBotUsername?start=hi`.

<details>
<summary><b>What a broadcast report looks like</b></summary>
<br />

```text
✅ Broadcast completed

▰▰▰▰▰▰▰▰▰▰ 100%
📊 Progress: 12,480 / 12,480

✅ Delivered: 11,902
🚫 Blocked the bot: 341
👻 Deleted accounts: 37
💤 Never started the bot: 200
⚠️ Other errors: 0

⏱ Time taken: 0:10:42
⚡ Speed: 19.4 msg/s
🧹 Removed 378 unreachable users from the database
```

</details>

## 🔄 Upgrading from v1

Your existing users carry over, because v2 reads the same `Cluster0` → `users` collection.

- **Renamed:** `WELCOME_MSG` is now `WELCOME_TEXT`. The old name still works.
- **Moved out of the code:** the `/start` text and its button are now `START_TEXT` and `START_BUTTONS`.
- **No automatic bold:** v1 wrapped the whole welcome in bold. In v2, wrap it yourself with `<b>…</b>` or `**…**`.
- **More admins:** `ADMINS` accepts several IDs.
- **Removed:** Flask and the separate web thread. The health check is built in and controlled by `WEB_SERVER` and `PORT`.

## 🗂️ Project structure

```text
Auto-ReqAccept-Bot/
├── bot.py               # Entry point
├── reqbot/
│   ├── config.py        # Reads and validates every environment variable
│   ├── core.py          # Bot client, start-up and shutdown
│   ├── handlers.py      # /start, /stats and join requests
│   ├── broadcast.py     # /broadcast and /cancel
│   ├── messages.py      # Templates, placeholders and buttons
│   ├── database.py      # MongoDB (PyMongo async)
│   ├── botapi.py        # Small HTTP Bot API client
│   ├── keepalive.py     # Keep-alive ping and Telegram watchdog
│   └── web.py           # Health-check server
├── tests/               # pytest suite
├── .env.example         # Every setting, documented
├── Dockerfile
├── Procfile · app.json  # Heroku / Koyeb
└── requirements.txt
```

## 🧪 Development

```bash
pip install -r requirements.txt pytest
python -m pytest
```

The tests use small fakes in place of Telegram and MongoDB, so they run offline.

## 📄 License

Released under the [MIT License](LICENSE).

<div align="center">
<img src="https://capsule-render.vercel.app/api?type=waving&color=0:1E3A8A,100:2AABEE&height=110&section=footer" width="100%" alt="" />
</div>
