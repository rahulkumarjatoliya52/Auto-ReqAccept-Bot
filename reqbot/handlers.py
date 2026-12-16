"""Update handlers: /start, join requests and /stats."""

from __future__ import annotations

import asyncio
import html
import logging
import time
from datetime import datetime, timedelta, timezone

from pymongo.errors import PyMongoError
from pyrogram import filters
from pyrogram.errors import HideRequesterMissing, RPCError, UserAlreadyParticipant
from pyrogram.handlers import ChatJoinRequestHandler, MessageHandler
from pyrogram.types import ChatJoinRequest, Message, User

from . import __version__
from .broadcast import cancel_broadcast, start_broadcast
from .core import ReqBot
from .messages import render, send_card, user_placeholders

log = logging.getLogger(__name__)


def register_handlers(bot: ReqBot) -> None:
    admins = filters.user(list(bot.cfg.admins))
    bot.add_handler(MessageHandler(on_start, filters.command("start") & filters.private))
    bot.add_handler(MessageHandler(on_stats, filters.command(["stats", "users"]) & admins))
    bot.add_handler(MessageHandler(start_broadcast, filters.command("broadcast") & admins))
    bot.add_handler(MessageHandler(cancel_broadcast, filters.command("cancel") & admins))
    bot.add_handler(ChatJoinRequestHandler(on_join_request))


async def save_user(bot: ReqBot, user: User, source: str) -> None:
    """Remember the user for broadcasts. A database outage must never block approvals."""
    try:
        is_new = await bot.db.add_user(user.id)
    except PyMongoError as exc:
        log.error("Could not save user %s: %s", user.id, exc)
        return
    if is_new:
        name = user_placeholders(user)["mention"]
        await bot.api.send_log(
            bot.cfg.log_channel,
            f"#NewUser\n👤 {name} (<code>{user.id}</code>)\n📥 {html.escape(source)}",
        )


async def on_start(bot: ReqBot, message: Message) -> None:
    user = message.from_user
    if not user:
        return
    await save_user(bot, user, "Started the bot")
    text = render(
        bot.cfg.start_text,
        **user_placeholders(user),
        bot_name=html.escape(bot.me.first_name),
    )
    await send_card(bot, message.chat.id, text, bot.cfg.start_photo, bot.cfg.start_buttons)


async def on_join_request(bot: ReqBot, request: ChatJoinRequest) -> None:
    cfg = bot.cfg
    user, chat = request.from_user, request.chat
    if not user or (cfg.allowed_chats and chat.id not in cfg.allowed_chats):
        return

    title = chat.title or "our channel"
    await save_user(bot, user, f"Join request · {title}")

    # Welcome first: Telegram only lets a bot DM a requester while the request is pending.
    if cfg.send_welcome:
        text = render(
            cfg.welcome_text,
            **user_placeholders(user),
            title=html.escape(title),
            bot_name=html.escape(bot.me.first_name),
        )
        try:
            await send_card(bot, user.id, text, cfg.welcome_photo, cfg.welcome_buttons)
        except RPCError as exc:
            log.info("Welcome not delivered to %s: %s", user.id, exc)

    if not cfg.auto_approve:
        return
    if cfg.approve_delay:
        bot.spawn(approve_later(request, cfg.approve_delay))
    else:
        await approve(request)


async def approve(request: ChatJoinRequest) -> None:
    user_id, chat = request.from_user.id, request.chat
    try:
        await request.approve()
    except (UserAlreadyParticipant, HideRequesterMissing):
        pass  # already a member, or another admin handled the request first
    except RPCError as exc:
        log.warning("Could not approve %s in %s (%s): %s", user_id, chat.title, chat.id, exc)
    else:
        log.info("Approved %s in %s (%s).", user_id, chat.title, chat.id)


async def approve_later(request: ChatJoinRequest, delay: int) -> None:
    await asyncio.sleep(delay)
    await approve(request)


async def on_stats(bot: ReqBot, message: Message) -> None:
    cfg = bot.cfg
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        total = await bot.db.count_users()
        new_today = await bot.db.count_joined_since(today)
    except PyMongoError as exc:
        await message.reply_text(f"❌ Database error: <code>{html.escape(str(exc))}</code>")
        return

    uptime = timedelta(seconds=int(time.monotonic() - bot.started_at))
    if cfg.auto_approve:
        approval = f"on (after {cfg.approve_delay}s)" if cfg.approve_delay else "on"
    else:
        approval = "off"
    scope = f"{len(cfg.allowed_chats)} chat(s)" if cfg.allowed_chats else "all chats"
    running = bot.broadcast and not bot.broadcast.finished

    await message.reply_text(
        "📊 <b>Bot statistics</b>\n\n"
        f"👥 Total users: <b>{total:,}</b>\n"
        f"🆕 New today (UTC): <b>{new_today:,}</b>\n\n"
        f"✅ Auto-approve: <b>{approval}</b> · {scope}\n"
        f"💬 Welcome message: <b>{'on' if cfg.send_welcome else 'off'}</b>\n"
        f"📡 Broadcast: <b>{'running' if running else 'idle'}</b>\n\n"
        f"⏱ Uptime: <code>{uptime}</code>\n"
        f"🏷 Version: <code>v{__version__}</code>"
    )
