"""Join requests: save the user, send the welcome DM, then approve."""

from __future__ import annotations

import asyncio
import html
import logging
from typing import TYPE_CHECKING

from pyrogram.errors import HideRequesterMissing, RPCError, UserAlreadyParticipant
from pyrogram.types import ChatJoinRequest

from ..templates import render, send_card, user_placeholders
from .common import save_user

if TYPE_CHECKING:
    from ..app import ReqBot

log = logging.getLogger(__name__)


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
