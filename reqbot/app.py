"""The bot client and its start-up / shut-down sequence."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Coroutine
from typing import TYPE_CHECKING, Any

from pyrogram import Client
from pyrogram.enums import ParseMode

from . import __version__
from .config import Config
from .handlers import register_handlers
from .services.bot_api import BotAPI
from .services.health import start_health_server
from .services.uptime import self_ping, wait_for_stop, watchdog
from .storage.channel_backup import ChannelBackup
from .storage.mongo import Database
from .storage.users import UserStore
from .templates import preload_media

if TYPE_CHECKING:
    from .handlers.broadcast import Broadcast

log = logging.getLogger(__name__)


class ReqBot(Client):
    """A Pyrogram client that also carries the bot's config, database and helpers."""

    def __init__(self, cfg: Config) -> None:
        super().__init__(
            name="reqbot",
            api_id=cfg.api_id,
            api_hash=cfg.api_hash,
            bot_token=cfg.bot_token,
            # HTML and Markdown together, so templates can use either (<b>bold</b> or **bold**).
            parse_mode=ParseMode.DEFAULT,
        )
        self.cfg = cfg
        self.db = Database(cfg.db_url, cfg.db_name) if cfg.db_url else None
        self.api = BotAPI(cfg.bot_token)
        backup = ChannelBackup(self.api, self.download_bytes, cfg.log_channel) if cfg.log_channel else None
        self.users = UserStore(self.db, backup)
        self.started_at = time.monotonic()
        self.broadcast: Broadcast | None = None
        self._background: set[asyncio.Task] = set()

    def spawn(self, coro: Coroutine[Any, Any, Any]) -> asyncio.Task:
        """Run ``coro`` in the background, keeping a reference so it isn't garbage-collected."""
        task = asyncio.create_task(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)
        return task

    async def cancel_background(self) -> None:
        for task in list(self._background):
            task.cancel()
        await asyncio.gather(*self._background, return_exceptions=True)

    async def download_bytes(self, file_id: str) -> bytes:
        """Download a Telegram file into memory (MTProto, so no 20 MB Bot API limit)."""
        file = await self.download_media(file_id, in_memory=True)
        return file.getvalue()


async def set_command_menus(bot: ReqBot) -> None:
    """Show /start to everyone and the admin commands to admins only."""
    public = [{"command": "start", "description": "Start the bot"}]
    admin = public + [
        {"command": "stats", "description": "Users and bot status"},
        {"command": "broadcast", "description": "Reply to a message to send it to all users"},
    ]
    await bot.api.call("setMyCommands", commands=public)
    for admin_id in bot.cfg.admins:
        result = await bot.api.call(
            "setMyCommands", commands=admin, scope={"type": "chat", "chat_id": admin_id}
        )
        if not result.get("ok"):
            # Usually means this admin hasn't opened the bot yet.
            log.info("Admin menu not set for %s: %s", admin_id, result.get("description"))


async def run(cfg: Config) -> int:
    """Run the bot until it is stopped. Returns the process exit code."""
    bot = ReqBot(cfg)
    register_handlers(bot)
    web_runner = None
    exit_code = 0

    try:
        # Start the health check first so the hosting platform sees the service as up.
        if cfg.web_server:
            web_runner = await start_health_server(bot, cfg.port)
        if cfg.ping_url:
            bot.spawn(self_ping(cfg.ping_url, cfg.ping_interval))
            log.info("Keep-alive on: visiting %s every %ds.", cfg.ping_url, cfg.ping_interval)
        await bot.api.open()
        await bot.start()
        me = bot.me
        log.info("Bot @%s is online (v%s).", me.username, __version__)

        # Users come from MongoDB and the log channel backup; either one is enough.
        await bot.users.start()
        log.info(
            "%d users loaded · MongoDB: %s · log channel backup: %s",
            bot.users.count(), bot.users.mongo_status, "on" if bot.users.backup else "off",
        )
        await bot.users.save()  # store what was merged right away
        bot.spawn(bot.users.run_forever(cfg.backup_interval))

        await preload_media(bot, {"START_PHOTO": cfg.start_photo, "WELCOME_PHOTO": cfg.welcome_photo})
        await set_command_menus(bot)
        await bot.api.send_log(
            cfg.log_channel, f"🤖 <b>@{me.username}</b> started · v{__version__}"
        )
        if not await wait_for_stop(watchdog(bot.get_me)):
            log.critical("Telegram stopped answering. Exiting so the host restarts the bot.")
            exit_code = 1
    finally:
        log.info("Shutting down…")
        await bot.cancel_background()
        if bot.users.ready:
            try:
                await asyncio.wait_for(bot.users.save(), 20)  # keep the newest users
            except Exception:
                log.exception("Could not save the users before shutting down")
        if bot.is_connected:
            try:
                # A dead connection must not hang the exit, or the host never restarts us.
                await asyncio.wait_for(bot.stop(), 30)
            except asyncio.TimeoutError:
                log.warning("Telegram didn't close the connection in time.")
        if web_runner:
            await web_runner.cleanup()
        await bot.api.close()
        if bot.db:
            await bot.db.close()
    return exit_code
