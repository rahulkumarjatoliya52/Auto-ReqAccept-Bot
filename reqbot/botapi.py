"""A tiny client for Telegram's HTTP Bot API.

Used where MTProto would need a cached access hash we may not have: sending a
broadcast to every stored user ID, posting to the log channel, and setting the
command menu for admins. The Bot API only needs the plain numeric ID.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import aiohttp

log = logging.getLogger(__name__)

MAX_FLOOD_RETRIES = 3


class BotAPI:
    def __init__(self, token: str) -> None:
        self._base_url = f"https://api.telegram.org/bot{token}/"
        self._session: aiohttp.ClientSession | None = None

    async def open(self) -> None:
        self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))

    async def close(self) -> None:
        if self._session:
            await self._session.close()

    async def call(self, method: str, **params: Any) -> dict:
        """Call ``method`` and return Telegram's JSON reply.

        Flood limits (HTTP 429) are waited out and retried. Network errors are
        not retried, because the request may already have gone through. Errors
        never include the request URL, which contains the bot token.
        """
        if self._session is None:
            raise RuntimeError("BotAPI.open() must be called first")
        data: dict = {}
        for _ in range(MAX_FLOOD_RETRIES):
            try:
                async with self._session.post(self._base_url + method, json=params) as resp:
                    data = await resp.json(content_type=None)
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
                return {"ok": False, "error_code": 0, "description": f"Network error ({type(exc).__name__})"}
            if data.get("error_code") != 429:
                return data
            await asyncio.sleep(data.get("parameters", {}).get("retry_after", 5) + 1)
        return data

    async def send_log(self, chat_id: int | None, text: str) -> None:
        """Post ``text`` (HTML) to the log channel, if one is configured. Never raises."""
        if not chat_id:
            return
        result = await self.call(
            "sendMessage",
            chat_id=chat_id,
            text=text,
            parse_mode="HTML",
            link_preview_options={"is_disabled": True},
        )
        if not result.get("ok"):
            log.warning("Could not post to LOG_CHANNEL: %s", result.get("description"))
