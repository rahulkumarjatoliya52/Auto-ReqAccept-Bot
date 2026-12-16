"""Telegram update handlers."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pyrogram import filters
from pyrogram.handlers import CallbackQueryHandler, ChatJoinRequestHandler, MessageHandler

from .broadcast import CANCEL_DATA, on_broadcast, on_cancel_button
from .join_requests import on_join_request
from .start import on_start
from .stats import on_stats

if TYPE_CHECKING:
    from ..app import ReqBot


def register_handlers(bot: ReqBot) -> None:
    admins = filters.user(list(bot.cfg.admins))
    bot.add_handler(MessageHandler(on_start, filters.command("start") & filters.private))
    bot.add_handler(MessageHandler(on_stats, filters.command("stats") & admins))
    bot.add_handler(MessageHandler(on_broadcast, filters.command("broadcast") & admins))
    bot.add_handler(CallbackQueryHandler(on_cancel_button, filters.regex(f"^{CANCEL_DATA}$") & admins))
    bot.add_handler(ChatJoinRequestHandler(on_join_request))
