"""/stats: users, storage and bot status for admins."""

from __future__ import annotations

import html
import time
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

from pyrogram.types import Message

from .. import __version__

if TYPE_CHECKING:
    from ..app import ReqBot


async def on_stats(bot: ReqBot, message: Message) -> None:
    cfg, users = bot.cfg, bot.users
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)

    saved_at = users.backup.saved_at if users.backup else None
    if saved_at:
        backup = f"saved {datetime.fromtimestamp(saved_at, timezone.utc):%H:%M} UTC"
    else:
        backup = users.backup_status
    storage = f"🗄 MongoDB: <b>{users.mongo_status}</b> · 📦 Backup: <b>{backup}</b>\n"
    if users.last_error:
        storage += f"⚠️ <code>{html.escape(users.last_error)}</code>\n"

    if cfg.auto_approve:
        approval = f"on (after {cfg.approve_delay}s)" if cfg.approve_delay else "on"
    else:
        approval = "off"
    scope = f"{len(cfg.allowed_chats)} chat(s)" if cfg.allowed_chats else "all chats"
    running = bot.broadcast and not bot.broadcast.finished
    uptime = timedelta(seconds=int(time.monotonic() - bot.started_at))

    await message.reply_text(
        "📊 <b>Bot statistics</b>\n\n"
        f"👥 Total users: <b>{users.count():,}</b>\n"
        f"🆕 New today (UTC): <b>{users.count_since(today.timestamp()):,}</b>\n\n"
        f"✅ Auto-approve: <b>{approval}</b> · {scope}\n"
        f"💬 Welcome message: <b>{'on' if cfg.send_welcome else 'off'}</b>\n"
        f"📡 Broadcast: <b>{'running' if running else 'idle'}</b>\n"
        f"{storage}\n"
        f"⏱ Uptime: <code>{uptime}</code>\n"
        f"🏷 Version: <code>v{__version__}</code>"
    )
