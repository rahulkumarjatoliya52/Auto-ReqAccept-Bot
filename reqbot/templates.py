"""Message templates: placeholders, buttons and sending text with an optional photo."""

from __future__ import annotations

import html
import logging

from pyrogram import Client
from pyrogram.errors import (
    FloodWait,
    Forbidden,
    InputUserDeactivated,
    PeerIdInvalid,
    RPCError,
    UserIsBlocked,
)
from pyrogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    Message,
    User,
)

from .config import Keyboard

log = logging.getLogger(__name__)

NO_PREVIEW = LinkPreviewOptions(is_disabled=True)
# Errors where retrying as plain text can't help: the user is unreachable or we're rate-limited.
NO_FALLBACK_ERRORS = (Forbidden, UserIsBlocked, InputUserDeactivated, PeerIdInvalid, FloodWait)


def render(template: str, **values: str) -> str:
    """Fill ``{placeholders}``. Unknown placeholders and stray braces are left as they are."""
    for key, value in values.items():
        template = template.replace("{" + key + "}", value)
    return template


def user_placeholders(user: User) -> dict[str, str]:
    """HTML-safe placeholder values describing ``user``."""
    first = html.escape(user.first_name or "")
    full = html.escape(" ".join(filter(None, [user.first_name, user.last_name])))
    return {
        "mention": f'<a href="tg://user?id={user.id}">{first or "there"}</a>',
        "first_name": first,
        "last_name": html.escape(user.last_name or ""),
        "full_name": full,
        "username": f"@{user.username}" if user.username else "",
        "id": str(user.id),
    }


def keyboard(rows: Keyboard) -> InlineKeyboardMarkup | None:
    if not rows:
        return None
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton(text, url=url) for text, url in row] for row in rows]
    )


async def send_card(
    client: Client, chat_id: int, text: str, photo: str = "", buttons: Keyboard = ()
) -> Message:
    """Send ``text`` with an optional photo and buttons.

    ``photo`` may be a URL, a Telegram file_id or a local file path. If the photo
    can't be sent (bad link, caption over 1024 characters…) the text goes out alone.
    """
    markup = keyboard(buttons)
    if photo:
        try:
            return await client.send_photo(chat_id, photo, caption=text, reply_markup=markup)
        except NO_FALLBACK_ERRORS:
            raise
        except (RPCError, ValueError) as exc:
            log.warning("Photo not sent (%s); sending text only.", exc)
    return await client.send_message(
        chat_id, text, reply_markup=markup, link_preview_options=NO_PREVIEW
    )
