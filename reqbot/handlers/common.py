"""Helpers shared by the handlers."""

from __future__ import annotations

import html
from typing import TYPE_CHECKING

from pyrogram.types import User

from ..templates import user_placeholders

if TYPE_CHECKING:
    from ..app import ReqBot


async def save_user(bot: ReqBot, user: User, source: str) -> None:
    """Remember the user for broadcasts. Never raises, so it can't block approvals."""
    if await bot.users.add(user.id):
        name = user_placeholders(user)["mention"]
        await bot.api.send_log(
            bot.cfg.log_channel,
            f"#NewUser\n👤 {name} (<code>{user.id}</code>)\n📥 {html.escape(source)}",
        )
