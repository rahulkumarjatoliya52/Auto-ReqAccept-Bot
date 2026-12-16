"""/broadcast end to end, with fakes for the user store and the Bot API.

Every call on a fake message is checked against the real Pyrogram method
signature, so a wrong keyword argument fails here instead of in production.
"""

import asyncio
import inspect
import time
from types import SimpleNamespace

import pytest
from pyrogram.types import CallbackQuery, Message

from reqbot.handlers.broadcast import CANCEL_BUTTON, RateLimiter, on_broadcast, on_cancel_button

OK = {"ok": True}
BLOCKED = {"ok": False, "error_code": 403, "description": "Forbidden: bot was blocked by the user"}
DELETED = {"ok": False, "error_code": 403, "description": "Forbidden: user is deactivated"}
NOT_STARTED = {"ok": False, "error_code": 400, "description": "Bad Request: chat not found"}
FLOOD = {"ok": False, "error_code": 429, "description": "Too Many Requests", "parameters": {"retry_after": 0}}


class FakeBot:
    def __init__(self, replies, rate=200, latency=0.0):
        """``replies`` maps a user ID to Telegram's reply, or to a list of replies in order."""
        self.cfg = SimpleNamespace(broadcast_rate=rate, log_channel=None)
        self.broadcast = None
        self.tasks = []
        self.removed = []
        self.copied = []

        async def remove(ids):
            self.removed = list(ids)
            return len(self.removed)

        async def request(method, params):
            assert method == "copyMessage"
            self.copied.append(params)
            await asyncio.sleep(latency)
            reply = replies[params["chat_id"]]
            return reply.pop(0) if isinstance(reply, list) else reply

        async def send_log(chat_id, text):
            pass

        self.users = SimpleNamespace(ready=True, ids=lambda: list(replies), remove=remove)
        self.api = SimpleNamespace(request=request, send_log=send_log)

    def spawn(self, coro):
        task = asyncio.ensure_future(coro)
        self.tasks.append(task)
        return task


class FakeMessage:
    def __init__(self, reply_to=None):
        self.reply_to_message = reply_to
        self.chat = SimpleNamespace(id=-5)
        self.id = 77
        self.replies = []
        self.markups = []
        self.edits = []
        self.edit_markups = []

    async def reply_text(self, *args, **kwargs):
        bound = inspect.signature(Message.reply_text).bind(self, *args, **kwargs)
        self.replies.append(bound.arguments["text"])
        self.markups.append(bound.arguments.get("reply_markup"))
        self.status = FakeMessage()
        return self.status

    async def edit_text(self, *args, **kwargs):
        bound = inspect.signature(Message.edit_text).bind(self, *args, **kwargs)
        self.edits.append(bound.arguments["text"])
        self.edit_markups.append(bound.arguments.get("reply_markup"))


class FakeQuery:
    def __init__(self):
        self.answers = []

    async def answer(self, *args, **kwargs):
        bound = inspect.signature(CallbackQuery.answer).bind(self, *args, **kwargs)
        self.answers.append(bound.arguments["text"])


def make_command(reply_to=True):
    return FakeMessage(reply_to=FakeMessage() if reply_to else None)


def run_broadcast(bot, command):
    async def go():
        await on_broadcast(bot, command)
        await asyncio.gather(*bot.tasks)

    asyncio.run(go())


def test_broadcast_copies_to_everyone_and_removes_unreachable_users():
    bot = FakeBot({1: OK, 2: BLOCKED, 3: DELETED, 4: NOT_STARTED})
    command = make_command()
    run_broadcast(bot, command)

    assert sorted(p["chat_id"] for p in bot.copied) == [1, 2, 3, 4]
    assert bot.copied[0]["from_chat_id"] == -5 and bot.copied[0]["message_id"] == 77
    assert sorted(bot.removed) == [2, 3]  # never-started users are kept

    state = bot.broadcast
    assert (state.delivered, state.blocked, state.deleted, state.not_started) == (1, 1, 1, 1)
    assert state.finished and not state.cancelled
    assert "Broadcast completed" in command.status.edits[-1]


def test_cancel_button_shows_while_running_and_goes_away_at_the_end():
    bot = FakeBot({1: OK})
    command = make_command()
    run_broadcast(bot, command)
    assert command.markups[0] is CANCEL_BUTTON
    assert command.status.edit_markups[-1] is None


def test_sends_in_parallel():
    # 40 users at 50 ms each would take 2 s one by one.
    bot = FakeBot({i: OK for i in range(40)}, rate=1000, latency=0.05)
    started = time.monotonic()
    run_broadcast(bot, make_command())
    assert time.monotonic() - started < 1
    assert bot.broadcast.delivered == 40


def test_flood_wait_is_waited_out_and_the_user_retried():
    bot = FakeBot({1: [FLOOD, OK], 2: OK})
    started = time.monotonic()
    run_broadcast(bot, make_command())
    assert time.monotonic() - started >= 0.9  # retry_after 0, plus the 1 s safety margin
    assert bot.broadcast.delivered == 2
    assert [p["chat_id"] for p in bot.copied].count(1) == 2
    assert bot.broadcast.failed == 0


def test_rate_limiter_spaces_out_calls():
    async def go():
        limiter = RateLimiter(rate=50)  # one call every 20 ms
        started = time.monotonic()
        await asyncio.gather(*(limiter.wait() for _ in range(6)))
        return time.monotonic() - started

    assert asyncio.run(go()) >= 0.09  # five gaps of 20 ms


def test_rate_limiter_pause_holds_everyone_back():
    async def go():
        limiter = RateLimiter(rate=1000)
        limiter.pause(0.1)
        started = time.monotonic()
        await limiter.wait()
        return time.monotonic() - started

    assert asyncio.run(go()) >= 0.09


def test_rate_limiter_pause_also_holds_slots_booked_before_it():
    async def go():
        limiter = RateLimiter(rate=10)  # one call every 100 ms
        await limiter.wait()
        booked = asyncio.create_task(limiter.wait())  # its slot is ~100 ms away
        await asyncio.sleep(0.01)
        limiter.pause(0.3)  # Telegram said "retry after"
        started = time.monotonic()
        await booked
        return time.monotonic() - started

    assert asyncio.run(go()) >= 0.25


def test_broadcast_needs_a_replied_message():
    bot = FakeBot({1: OK})
    command = make_command(reply_to=False)
    run_broadcast(bot, command)
    assert bot.copied == []
    assert "Reply" in command.replies[0]


def test_cancel_button_stops_the_broadcast():
    bot = FakeBot({i: OK for i in range(1, 6)})
    command = make_command()
    query = FakeQuery()

    async def go():
        await on_broadcast(bot, command)
        await on_cancel_button(bot, query)
        await asyncio.gather(*bot.tasks)

    asyncio.run(go())
    assert bot.broadcast.cancelled
    assert len(bot.copied) < 5
    assert "Stopping" in query.answers[0]
    assert "cancelled" in command.status.edits[-1]


def test_cancel_button_when_nothing_runs():
    bot = FakeBot({})
    query = FakeQuery()
    asyncio.run(on_cancel_button(bot, query))
    assert "No broadcast" in query.answers[0]


def test_second_broadcast_is_refused_while_one_runs():
    bot = FakeBot({1: OK})
    first = make_command()
    second = make_command()

    async def go():
        await on_broadcast(bot, first)
        await on_broadcast(bot, second)
        await asyncio.gather(*bot.tasks)

    asyncio.run(go())
    assert "already running" in second.replies[0]
    assert len(bot.copied) == 1


def test_a_failed_start_does_not_block_later_broadcasts():
    # e.g. a FloodWait or network error while sending the status message
    bot = FakeBot({1: OK})
    broken = make_command()

    async def fail(*args, **kwargs):
        raise ConnectionError("Telegram unreachable")

    broken.reply_text = fail
    retry = make_command()

    async def go():
        with pytest.raises(ConnectionError):
            await on_broadcast(bot, broken)
        await on_broadcast(bot, retry)
        await asyncio.gather(*bot.tasks)

    asyncio.run(go())
    assert "already running" not in retry.replies[0]
    assert len(bot.copied) == 1


def test_waits_until_the_users_are_loaded():
    bot = FakeBot({1: OK})
    bot.users.ready = False
    command = make_command()
    run_broadcast(bot, command)

    assert "Still loading" in command.replies[0]
    assert bot.copied == []
    assert bot.broadcast is None


def test_a_crash_is_reported_with_its_reason():
    bot = FakeBot({1: OK, 2: OK})
    request = bot.api.request

    async def crashing(method, params):
        if params["chat_id"] == 2:
            raise ValueError("boom")
        return await request(method, params)

    bot.api.request = crashing
    command = make_command()
    run_broadcast(bot, command)

    final_text = command.status.edits[-1]
    assert "stopped by an error" in final_text
    assert "boom" in final_text
    assert bot.broadcast.finished


def test_report_explains_users_who_never_started_the_bot():
    bot = FakeBot({1: OK, 2: NOT_STARTED})
    command = make_command()
    run_broadcast(bot, command)
    assert "pressed Start" in command.status.edits[-1]
