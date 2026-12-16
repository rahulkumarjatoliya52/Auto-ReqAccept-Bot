"""Keep the bot running around the clock.

* ``self_ping``: free hosting plans put a web service to sleep when its public
  URL gets no visits (Koyeb after 1 hour, Render after 15 minutes). A polling
  bot gets no visits, so it falls asleep and stops answering. Requesting our
  own public URL every few minutes keeps it awake.
* ``watchdog``: if Telegram stops answering for several minutes in a row, give
  up, so the process exits and the host restarts the bot on a fresh connection.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any

import aiohttp
from pyrogram import idle
from pyrogram.errors import RPCError

log = logging.getLogger(__name__)

WATCHDOG_INTERVAL = 60  # seconds between checks
WATCHDOG_TIMEOUT = 30  # seconds one check may take
WATCHDOG_FAILURES = 5  # failed checks in a row before giving up (~5 minutes)


async def self_ping(url: str, interval: float) -> None:
    """Request ``url`` every ``interval`` seconds until cancelled. Never raises."""
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as session:
        while True:
            try:
                async with session.get(url) as resp:
                    if resp.status >= 400:
                        log.warning("Keep-alive: %s answered HTTP %d.", url, resp.status)
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                log.warning("Keep-alive: can't reach %s (%s).", url, exc or type(exc).__name__)
            await asyncio.sleep(interval)


async def watchdog(
    check: Callable[[], Awaitable[Any]],
    *,
    interval: float = WATCHDOG_INTERVAL,
    timeout: float = WATCHDOG_TIMEOUT,
    max_failures: int = WATCHDOG_FAILURES,
) -> None:
    """Return once ``check`` has failed or hung ``max_failures`` times in a row."""
    failures = 0
    while failures < max_failures:
        await asyncio.sleep(interval)
        try:
            await asyncio.wait_for(check(), timeout)
        except (RPCError, OSError, asyncio.TimeoutError) as exc:
            failures += 1
            log.warning(
                "Telegram didn't answer (%d/%d): %s", failures, max_failures, exc or type(exc).__name__
            )
        else:
            failures = 0


async def wait_for_stop(health_check: Coroutine[Any, Any, Any]) -> bool:
    """Wait for a stop signal (Ctrl+C, SIGTERM) or for ``health_check`` to finish.

    Returns True for a normal stop and False when the health check gave up.
    """
    stop = asyncio.ensure_future(idle())
    health = asyncio.ensure_future(health_check)
    done, _ = await asyncio.wait({stop, health}, return_when=asyncio.FIRST_COMPLETED)
    for task in (stop, health):
        task.cancel()
    await asyncio.gather(stop, health, return_exceptions=True)
    if health in done and health.exception():
        log.error("The health check crashed: %r", health.exception())
    return stop in done
