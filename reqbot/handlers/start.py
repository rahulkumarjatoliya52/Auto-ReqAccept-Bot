"""/start: greet the user and remember them for broadcasts."""

from __future__ import annotations

import html
from typing import TYPE_CHECKING

from pyrogram.types import Message

from ..templates import render, send_card, user_placeholders
from .common import save_user

if TYPE_CHECKING:
    from ..app import ReqBot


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
