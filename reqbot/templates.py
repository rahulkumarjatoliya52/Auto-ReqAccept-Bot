"""Message templates: placeholders, buttons and sending text with an optional photo."""

from __future__ import annotations

import asyncio
import html
import logging
import re
from collections.abc import Mapping

from pyrogram import Client
from pyrogram.errors import (
    FileReferenceExpired,
    FileReferenceInvalid,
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

# Link to a channel post: https://t.me/c/1234567890/45 (private) or https://t.me/name/45 (public).
MESSAGE_LINK = re.compile(
    r"^(?:https?://)?(?:www\.)?(?:t\.me|telegram\.(?:me|dog))/(?:c/)?\w+(?:/\d+)+/?$", re.IGNORECASE
)
_media_cache: dict[str, str] = {}  # post link -> file_id of its media


class MediaLinkError(Exception):
    """A post link that can't be used as a photo. Never an RPCError, so it can't be
    mistaken for an error about the user the message is for."""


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


def _clean_link(value: str) -> str:
    return value.strip().split("?", 1)[0].split("#", 1)[0]


def is_message_link(value: str) -> bool:
    return bool(MESSAGE_LINK.match(_clean_link(value)))


async def resolve_media(client: Client, link: str) -> str:
    """The file_id of the photo, GIF, video or file in the channel post at ``link``.

    Looked up once and then remembered. The bot must be a member of that channel.
    """
    link = _clean_link(link)
    if link in _media_cache:
        return _media_cache[link]
    try:
        post = await client.get_messages(message_ids=link, replies=0)
    except (RPCError, ValueError, KeyError, OSError, asyncio.TimeoutError) as exc:
        raise MediaLinkError(
            f"can't open {link} ({exc}). Add the bot to that channel as a member or admin."
        ) from exc
    media = post and not post.empty and (post.photo or post.animation or post.video or post.document)
    if not media:
        raise MediaLinkError(f"{link} has no photo, GIF or video (or was deleted).")
    _media_cache[link] = media.file_id
    return media.file_id


async def preload_media(client: Client, settings: Mapping[str, str]) -> None:
    """Look up every post link among ``settings`` now, so a broken one shows in the log at start-up."""
    for name, value in settings.items():
        if not value or not is_message_link(value):
            continue
        try:
            await resolve_media(client, value)
        except MediaLinkError as exc:
            log.warning("%s: %s Messages are sent without it until this is fixed.", name, exc)
        else:
            log.info("%s: using the media from %s.", name, _clean_link(value))


async def _send_post_media(
    client: Client, chat_id: int, link: str, text: str, markup: InlineKeyboardMarkup | None
) -> Message:
    try:
        file_id = await resolve_media(client, link)
        return await client.send_cached_media(chat_id, file_id, caption=text, reply_markup=markup)
    except (FileReferenceExpired, FileReferenceInvalid):
        # Telegram file references expire after a while: look the post up again, once.
        _media_cache.pop(_clean_link(link), None)
        file_id = await resolve_media(client, link)
        return await client.send_cached_media(chat_id, file_id, caption=text, reply_markup=markup)


async def send_card(
    client: Client, chat_id: int, text: str, photo: str = "", buttons: Keyboard = ()
) -> Message:
    """Send ``text`` with an optional photo and buttons.

    ``photo`` may be a URL, a Telegram file_id, a local file path or the link of a
    channel post holding a photo, GIF or video. If it can't be sent (bad link,
    caption over 1024 characters…) the text goes out alone.
    """
    markup = keyboard(buttons)
    if photo:
        try:
            if is_message_link(photo):
                return await _send_post_media(client, chat_id, photo, text, markup)
            return await client.send_photo(chat_id, photo, caption=text, reply_markup=markup)
        except NO_FALLBACK_ERRORS:
            raise
        except (RPCError, ValueError, MediaLinkError) as exc:
            log.warning("Photo not sent (%s); sending text only.", exc)
    return await client.send_message(
        chat_id, text, reply_markup=markup, link_preview_options=NO_PREVIEW
    )
