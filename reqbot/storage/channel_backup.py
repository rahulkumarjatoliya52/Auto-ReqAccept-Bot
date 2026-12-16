"""Keep a copy of the user list in the log channel as a pinned ``users.json`` file.

The bot edits the same pinned message each time, so the channel doesn't fill
up with files, and reads it back after a restart. That way the users survive
even if MongoDB is down, wiped or not used at all.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..services.bot_api import BotAPI

log = logging.getLogger(__name__)

FILE_NAME = "users.json"
TAG = "#UsersBackup"
FORMAT = "reqbot-users"

# user ID -> when they joined (Unix seconds, 0 if unknown)
Users = dict[int, int]


class BackupError(RuntimeError):
    """The backup could not be read or written."""


def _iso(timestamp: int) -> str | None:
    if not timestamp:
        return None
    return datetime.fromtimestamp(timestamp, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _timestamp(value: Any) -> int:
    if not value:
        return 0
    try:
        return int(datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp())
    except ValueError:
        return 0


def dump(users: Users) -> bytes:
    """The user list as a ``users.json`` file."""
    payload = {
        "format": FORMAT,
        "version": 1,
        "saved_at": _iso(int(time.time())),
        "count": len(users),
        "users": [{"id": uid, "joined_at": _iso(joined)} for uid, joined in users.items()],
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()


def parse(data: bytes) -> Users:
    """Read a ``users.json`` backup, or a plain JSON list of IDs or of ``{"id": …}`` records."""
    try:
        payload = json.loads(data)
    except ValueError:
        raise BackupError("the file is not valid JSON") from None
    records = payload.get("users") if isinstance(payload, dict) else payload
    if not isinstance(records, list):
        raise BackupError("the file has no list of users")

    users: Users = {}
    try:
        for record in records:
            if isinstance(record, dict):
                users[int(record["id"])] = _timestamp(record.get("joined_at"))
            else:
                users[int(record)] = 0
    except (KeyError, TypeError, ValueError):
        raise BackupError("the file has a user without a numeric id") from None
    return users


def _is_backup(message: dict | None) -> bool:
    if not message:
        return False
    document = message.get("document") or {}
    return document.get("file_name") == FILE_NAME and TAG in (message.get("caption") or "")


class ChannelBackup:
    def __init__(
        self, api: BotAPI, download: Callable[[str], Awaitable[bytes]], chat_id: int
    ) -> None:
        self.api = api
        self._download = download
        self.chat_id = chat_id
        self.message_id: int | None = None  # the pinned backup message
        self.saved_at: float | None = None

    async def load(self) -> Users | None:
        """Users from the pinned backup, or None if nothing is pinned yet."""
        result = await self.api.call("getChat", chat_id=self.chat_id)
        if not result.get("ok"):
            raise BackupError(f"can't open LOG_CHANNEL: {result.get('description')}")
        pinned = result["result"].get("pinned_message")
        if not _is_backup(pinned):
            return None
        try:
            data = await self._download(pinned["document"]["file_id"])
        except Exception as exc:  # any download failure means "try again later"
            raise BackupError(f"can't download the backup: {exc}") from exc
        users = parse(data)
        self.message_id = pinned["message_id"]
        return users

    async def save(self, data: bytes, caption: str) -> None:
        """Replace the pinned backup with ``data``, or post and pin a new one."""
        if self.message_id:
            media = {"type": "document", "media": "attach://backup", "caption": caption, "parse_mode": "HTML"}
            result = await self.api.upload(
                "editMessageMedia", "backup", FILE_NAME, data,
                chat_id=self.chat_id, message_id=self.message_id, media=media,
            )
            if result.get("ok"):
                self.saved_at = time.time()
                return
            if not result.get("error_code"):  # network trouble: retry later, don't post a duplicate
                raise BackupError(result.get("description", "network error"))
            log.info("Posting a new backup, the pinned one can't be edited: %s", result.get("description"))

        result = await self.api.upload(
            "sendDocument", "document", FILE_NAME, data,
            chat_id=self.chat_id, caption=caption, parse_mode="HTML", disable_notification=True,
        )
        if not result.get("ok"):
            raise BackupError(f"can't post to LOG_CHANNEL: {result.get('description')}")
        self.message_id = result["result"]["message_id"]
        self.saved_at = time.time()

        pin = await self.api.call(
            "pinChatMessage", chat_id=self.chat_id, message_id=self.message_id, disable_notification=True
        )
        if not pin.get("ok"):
            log.warning(
                "Can't pin the backup in LOG_CHANNEL (%s). Give the bot the right to pin "
                "(channels: Edit messages), or it won't find the backup after a restart.",
                pin.get("description"),
            )
