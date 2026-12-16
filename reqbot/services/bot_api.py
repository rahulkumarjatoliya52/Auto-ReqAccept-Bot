"""A tiny client for Telegram's HTTP Bot API.

Used where MTProto would need a cached access hash we may not have: sending a
broadcast to every stored user ID, posting to the log channel, and setting the
command menu for admins. The Bot API only needs the plain numeric ID.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import aiohttp

log = logging.getLogger(__name__)

MAX_FLOOD_RETRIES = 3


def flood_wait(reply: dict) -> float:
    """Seconds to wait after a 429 reply, with a second of margin."""
    return (reply.get("parameters") or {}).get("retry_after", 5) + 1


def _network_error(exc: Exception) -> dict:
    return {"ok": False, "error_code": 0, "description": f"Network error ({type(exc).__name__})"}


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
        """Call ``method`` and return Telegram's JSON reply, waiting out flood limits (429)."""
        data: dict = {}
        for _ in range(MAX_FLOOD_RETRIES):
            data = await self.request(method, params)
            if data.get("error_code") != 429:
                return data
            await asyncio.sleep(flood_wait(data))
        return data

    async def request(self, method: str, params: dict[str, Any]) -> dict:
        """Call ``method`` once, without retries.

        Network errors come back as ``error_code`` 0 and are not retried, because
        the request may already have gone through. Errors never include the
        request URL, which contains the bot token.
        """
        if self._session is None:
            raise RuntimeError("BotAPI.open() must be called first")
        try:
            async with self._session.post(self._base_url + method, json=params) as resp:
                return await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
            return _network_error(exc)

    async def upload(
        self, method: str, file_field: str, filename: str, data: bytes, **params: Any
    ) -> dict:
        """Call ``method`` with ``data`` attached as a file named ``filename``.

        Other parameters go in as form fields; lists and dicts are sent as JSON.
        Not retried: the caller decides when to try again.
        """
        if self._session is None:
            raise RuntimeError("BotAPI.open() must be called first")
        form = aiohttp.FormData()
        for key, value in params.items():
            form.add_field(key, value if isinstance(value, str) else json.dumps(value))
        form.add_field(file_field, data, filename=filename, content_type="application/json")
        try:
            async with self._session.post(self._base_url + method, data=form) as resp:
                return await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
            return _network_error(exc)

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
