"""Health-check HTTP server for hosts that expect an open port (Koyeb, Render, Heroku…)."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from aiohttp import web

from .. import __version__

if TYPE_CHECKING:
    from ..app import ReqBot


async def start_health_server(bot: ReqBot, port: int) -> web.AppRunner:
    async def health(_: web.Request) -> web.Response:
        return web.json_response(
            {
                "status": "ok" if bot.is_connected else "starting",
                "version": __version__,
                "uptime": int(time.monotonic() - bot.started_at),
            }
        )

    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)

    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", port).start()
    return runner
