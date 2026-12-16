"""/broadcast: copy a message to every user, as fast as Telegram allows, with live progress."""

from __future__ import annotations

import asyncio
import html
import logging
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING

from pyrogram.errors import RPCError
from pyrogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from ..services.bot_api import flood_wait

if TYPE_CHECKING:
    from ..app import ReqBot

log = logging.getLogger(__name__)

PROGRESS_EVERY = 3  # seconds between progress edits (stays clear of edit limits)
CANCEL_DATA = "broadcast:cancel"
CANCEL_BUTTON = InlineKeyboardMarkup(
    [[InlineKeyboardButton("🛑 Cancel broadcast", callback_data=CANCEL_DATA)]]
)


@dataclass
class Broadcast:
    total: int
    started: float = field(default_factory=time.monotonic)
    done: int = 0
    delivered: int = 0
    blocked: int = 0
    deleted: int = 0
    not_started: int = 0
    failed: int = 0
    removed: int = 0
    errors: Counter = field(default_factory=Counter)
    cancelled: bool = False
    finished: bool = False
    crash: str = ""  # why the broadcast stopped early, if it did

    def record_failure(self, description: str) -> str:
        """Count a failed delivery and return its kind."""
        text = description.lower()
        if "blocked" in text:
            kind = "blocked"
        elif "deactivated" in text:
            kind = "deleted"
        elif "chat not found" in text or "initiate" in text:
            kind = "not_started"
        else:
            kind = "failed"
        setattr(self, kind, getattr(self, kind) + 1)
        self.errors[description] += 1
        return kind

    def report(self) -> str:
        total = max(self.total, self.done)  # users may join while it runs
        percent = self.done * 100 // total if total else 100
        bar = "▰" * (percent // 10) + "▱" * (10 - percent // 10)
        elapsed = max(time.monotonic() - self.started, 0.001)
        speed = self.done / elapsed

        if not self.finished:
            title = "📡 <b>Broadcasting…</b>"
        elif self.crash:
            title = f"❌ <b>Broadcast stopped by an error</b>\n<code>{html.escape(self.crash)}</code>"
        elif self.cancelled:
            title = "🛑 <b>Broadcast cancelled</b>"
        else:
            title = "✅ <b>Broadcast completed</b>"

        lines = [
            title,
            "",
            f"<code>{bar}</code> {percent}%",
            f"📊 Progress: <b>{self.done:,}</b> / {total:,}",
            "",
            f"✅ Delivered: {self.delivered:,}",
            f"🚫 Blocked the bot: {self.blocked:,}",
            f"👻 Deleted accounts: {self.deleted:,}",
            f"💤 Never started the bot: {self.not_started:,}",
            f"⚠️ Other errors: {self.failed:,}",
            "",
        ]
        if self.finished:
            lines += [
                f"⏱ Time taken: <code>{_duration(elapsed)}</code>",
                f"⚡ Speed: {speed:.1f} msg/s",
            ]
            if self.removed:
                lines.append(f"🧹 Removed {self.removed:,} unreachable users from the database")
            if self.not_started:
                lines += [
                    "",
                    "ℹ️ Telegram lets a bot message only people who have pressed Start in it. "
                    "Users who only sent a join request can't receive broadcasts.",
                ]
            if self.errors:
                lines += ["", "<b>Most common errors</b>"]
                lines += [
                    f"• {count:,} × <code>{html.escape(error)}</code>"
                    for error, count in self.errors.most_common(5)
                ]
        else:
            eta = (total - self.done) / speed if speed else 0
            lines += [
                f"⚡ Speed: {speed:.1f} msg/s",
                f"⏱ Elapsed: <code>{_duration(elapsed)}</code> · ETA ~<code>{_duration(eta)}</code>",
            ]
        return "\n".join(lines)


def _duration(seconds: float) -> str:
    return str(timedelta(seconds=int(seconds)))


class RateLimiter:
    """Spaces calls ``1 / rate`` seconds apart; ``pause`` holds every caller back."""

    def __init__(self, rate: float) -> None:
        self._interval = 1 / rate
        self._next = 0.0
        self._resume_at = 0.0
        self._lock = asyncio.Lock()

    async def wait(self) -> None:
        while True:
            async with self._lock:
                now = time.monotonic()
                start = max(now, self._next)
                self._next = start + self._interval
            await asyncio.sleep(start - now)
            # A slot booked before a pause must not fire during it: queue again behind it.
            if time.monotonic() >= self._resume_at:
                return

    def pause(self, seconds: float) -> None:
        self._resume_at = max(self._resume_at, time.monotonic() + seconds)
        self._next = max(self._next, self._resume_at)


async def _edit(message: Message, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    try:
        await message.edit_text(text, reply_markup=markup)
    except RPCError:
        pass  # unchanged text or a rate limit; the next update will catch up


async def on_broadcast(bot: ReqBot, message: Message) -> None:
    source = message.reply_to_message
    if not source:
        await message.reply_text("↩️ Reply to the message you want to broadcast with /broadcast.")
        return
    if bot.broadcast and not bot.broadcast.finished:
        await message.reply_text("⏳ A broadcast is already running. Tap Cancel on it to stop it.")
        return

    if not bot.users.ready:
        await message.reply_text("⏳ Still loading the users. Try again in a few seconds.")
        return
    user_ids = bot.users.ids()  # a snapshot: users who join meanwhile get the next one
    if not user_ids:
        await message.reply_text("📭 There are no users yet.")
        return

    state = bot.broadcast = Broadcast(total=len(user_ids))
    try:
        status = await message.reply_text(state.report(), reply_markup=CANCEL_BUTTON)
    except BaseException:
        state.finished = True  # never leave a broadcast that can't finish marked as running
        raise
    # Run in the background so the bot keeps handling updates (and the Cancel button) meanwhile.
    bot.spawn(_run(bot, state, user_ids, source, status))


async def on_cancel_button(bot: ReqBot, query: CallbackQuery) -> None:
    if not bot.broadcast or bot.broadcast.finished:
        await query.answer("No broadcast is running.")
        return
    bot.broadcast.cancelled = True
    await query.answer("Stopping the broadcast…")


async def _run(
    bot: ReqBot, state: Broadcast, user_ids: list[int], source: Message, status: Message
) -> None:
    rate = bot.cfg.broadcast_rate
    limiter = RateLimiter(rate)
    pending = iter(user_ids)  # shared by the workers: each user is taken once
    unreachable: list[int] = []  # blocked the bot or deleted their account

    async def deliver(user_id: int) -> None:
        while True:
            await limiter.wait()
            if state.cancelled:
                return
            result = await bot.api.request(
                "copyMessage",
                {"chat_id": user_id, "from_chat_id": source.chat.id, "message_id": source.id},
            )
            if result.get("error_code") != 429:
                break
            limiter.pause(flood_wait(result))  # Telegram asked everyone to slow down
        if result.get("ok"):
            state.delivered += 1
        else:
            error = f"{result.get('error_code')}: {result.get('description')}"
            if state.record_failure(error) in ("blocked", "deleted"):
                unreachable.append(user_id)
        state.done += 1

    async def worker() -> None:
        try:
            for user_id in pending:
                if state.cancelled:
                    return
                await deliver(user_id)
        except Exception as exc:
            if not state.crash:
                log.exception("Broadcast stopped by an unexpected error")
                state.crash = f"{type(exc).__name__}: {exc}"
            state.cancelled = True  # stops the other workers too

    progress = asyncio.create_task(_show_progress(state, status))
    try:
        # Enough parallel requests to keep up with the rate despite network latency.
        await asyncio.gather(*(worker() for _ in range(max(1, int(rate)))))
    except asyncio.CancelledError:
        state.cancelled = True  # the bot is shutting down
        raise
    finally:
        progress.cancel()
        await asyncio.wait([progress])  # so a late progress edit can't overwrite the final report
        state.finished = True
        try:
            state.removed = await bot.users.remove(unreachable)
        except Exception:
            log.exception("Could not remove unreachable users")
        await _edit(status, state.report())
        log.info(
            "Broadcast finished: %d delivered, %d failed, %d removed.",
            state.delivered, state.done - state.delivered, state.removed,
        )
        await bot.api.send_log(bot.cfg.log_channel, state.report())


async def _show_progress(state: Broadcast, status: Message) -> None:
    while True:
        await asyncio.sleep(PROGRESS_EVERY)
        await _edit(status, state.report(), CANCEL_BUTTON)
