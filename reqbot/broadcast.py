"""/broadcast and /cancel: copy a message to every stored user with live progress."""

from __future__ import annotations

import asyncio
import html
import logging
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING

from pymongo.errors import PyMongoError
from pyrogram.errors import RPCError
from pyrogram.types import Message

if TYPE_CHECKING:
    from .core import ReqBot

log = logging.getLogger(__name__)

PROGRESS_EVERY = 3  # seconds between progress edits (stays clear of edit limits)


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
                f"⏱ Elapsed: <code>{_duration(elapsed)}</code> · ETA ~<code>{_duration(eta)}</code>",
                "",
                "Send /cancel to stop.",
            ]
        return "\n".join(lines)


def _duration(seconds: float) -> str:
    return str(timedelta(seconds=int(seconds)))


async def _edit(message: Message, text: str) -> None:
    try:
        await message.edit_text(text)
    except RPCError:
        pass  # unchanged text or a rate limit; the next update will catch up


async def start_broadcast(bot: ReqBot, message: Message) -> None:
    source = message.reply_to_message
    if not source:
        await message.reply_text("↩️ Reply to the message you want to broadcast with /broadcast.")
        return
    if bot.broadcast and not bot.broadcast.finished:
        await message.reply_text("⏳ A broadcast is already running. Send /cancel to stop it.")
        return

    # Claim the slot now so a second /broadcast can't start meanwhile.
    state = bot.broadcast = Broadcast(total=0)
    try:
        # Read every ID up front: a long broadcast must not hold a MongoDB cursor open.
        user_ids = await bot.db.list_user_ids()
        if not user_ids:
            state.finished = True
            await message.reply_text("📭 There are no users in the database yet.")
            return
        state.total = len(user_ids)
        status = await message.reply_text(state.report())
    except PyMongoError as exc:
        state.finished = True
        await message.reply_text(f"❌ Database error: <code>{html.escape(str(exc))}</code>")
        return
    except BaseException:
        state.finished = True  # never leave a broadcast that can't finish marked as running
        raise
    # Run in the background so the bot keeps handling updates (and /cancel) meanwhile.
    bot.spawn(_run(bot, state, user_ids, source, status))


async def cancel_broadcast(bot: ReqBot, message: Message) -> None:
    if not bot.broadcast or bot.broadcast.finished:
        await message.reply_text("ℹ️ No broadcast is running.")
        return
    bot.broadcast.cancelled = True
    await message.reply_text("🛑 Stopping the broadcast…")


async def _run(
    bot: ReqBot, state: Broadcast, user_ids: list[int], source: Message, status: Message
) -> None:
    unreachable: list[int] = []  # blocked the bot or deleted their account
    last_edit = time.monotonic()
    try:
        for user_id in user_ids:
            if state.cancelled:
                break
            result = await bot.api.call(
                "copyMessage",
                chat_id=user_id,
                from_chat_id=source.chat.id,
                message_id=source.id,
            )
            if result.get("ok"):
                state.delivered += 1
            else:
                error = f"{result.get('error_code')}: {result.get('description')}"
                if state.record_failure(error) in ("blocked", "deleted"):
                    unreachable.append(user_id)
            state.done += 1
            await asyncio.sleep(bot.cfg.broadcast_delay)

            if time.monotonic() - last_edit >= PROGRESS_EVERY:
                last_edit = time.monotonic()
                await _edit(status, state.report())
    except asyncio.CancelledError:
        state.cancelled = True  # the bot is shutting down
        raise
    except Exception as exc:
        log.exception("Broadcast stopped by an unexpected error")
        state.cancelled = True
        state.crash = f"{type(exc).__name__}: {exc}"
    finally:
        state.finished = True
        try:
            state.removed = await bot.db.remove_users(unreachable)
        except Exception:
            log.exception("Could not remove unreachable users")
        await _edit(status, state.report())
        log.info(
            "Broadcast finished: %d delivered, %d failed, %d removed.",
            state.delivered, state.done - state.delivered, state.removed,
        )
        await bot.api.send_log(bot.cfg.log_channel, state.report())
