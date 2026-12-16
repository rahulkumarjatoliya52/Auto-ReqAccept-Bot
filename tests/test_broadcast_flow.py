"""/broadcast end to end, with fakes for MongoDB and the Bot API.

Every call on a fake message is checked against the real Pyrogram method
signature, so a wrong keyword argument fails here instead of in production.
"""

import asyncio
import inspect
from types import SimpleNamespace

import pytest
from pymongo.errors import PyMongoError
from pyrogram.types import Message

from reqbot.broadcast import cancel_broadcast, start_broadcast

BLOCKED = {"ok": False, "error_code": 403, "description": "Forbidden: bot was blocked by the user"}
DELETED = {"ok": False, "error_code": 403, "description": "Forbidden: user is deactivated"}
NOT_STARTED = {"ok": False, "error_code": 400, "description": "Bad Request: chat not found"}


class FakeBot:
    def __init__(self, replies):
        self.cfg = SimpleNamespace(broadcast_delay=0, log_channel=None)
        self.broadcast = None
        self.tasks = []
        self.removed = []
        self.copied = []

        async def list_user_ids():
            return list(replies)

        async def remove_users(ids):
            self.removed = list(ids)
            return len(self.removed)

        async def call(method, **params):
            assert method == "copyMessage"
            self.copied.append(params)
            return replies[params["chat_id"]]

        async def send_log(chat_id, text):
            pass

        self.db = SimpleNamespace(list_user_ids=list_user_ids, remove_users=remove_users)
        self.api = SimpleNamespace(call=call, send_log=send_log)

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
        self.edits = []

    async def reply_text(self, *args, **kwargs):
        bound = inspect.signature(Message.reply_text).bind(self, *args, **kwargs)
        status = FakeMessage()
        self.replies.append(bound.arguments["text"])
        self.status = status
        return status

    async def edit_text(self, *args, **kwargs):
        bound = inspect.signature(Message.edit_text).bind(self, *args, **kwargs)
        self.edits.append(bound.arguments["text"])


def make_command(reply_to=True):
    command = FakeMessage(reply_to=FakeMessage() if reply_to else None)
    return command


def run_broadcast(bot, command):
    async def go():
        await start_broadcast(bot, command)
        await asyncio.gather(*bot.tasks)

    asyncio.run(go())


def test_broadcast_copies_to_everyone_and_removes_unreachable_users():
    bot = FakeBot({1: {"ok": True}, 2: BLOCKED, 3: DELETED, 4: NOT_STARTED})
    command = make_command()
    run_broadcast(bot, command)
    status = command.status

    assert [p["chat_id"] for p in bot.copied] == [1, 2, 3, 4]
    assert bot.copied[0]["from_chat_id"] == -5 and bot.copied[0]["message_id"] == 77
    assert bot.removed == [2, 3]  # never-started users are kept

    state = bot.broadcast
    assert (state.delivered, state.blocked, state.deleted, state.not_started) == (1, 1, 1, 1)
    assert state.finished and not state.cancelled
    final_text = status.edits[-1]
    assert "Broadcast completed" in final_text


def test_broadcast_needs_a_replied_message():
    bot = FakeBot({1: {"ok": True}})
    command = make_command(reply_to=False)
    run_broadcast(bot, command)
    assert bot.copied == []
    assert "Reply" in command.replies[0]


def test_cancel_stops_the_broadcast():
    bot = FakeBot({i: {"ok": True} for i in range(1, 6)})
    command = make_command()

    async def go():
        await start_broadcast(bot, command)
        await cancel_broadcast(bot, make_command())
        await asyncio.gather(*bot.tasks)

    asyncio.run(go())
    assert bot.broadcast.cancelled
    assert len(bot.copied) < 5
    assert "cancelled" in command.status.edits[-1]


def test_second_broadcast_is_refused_while_one_runs():
    bot = FakeBot({1: {"ok": True}})
    first = make_command()
    second = make_command()

    async def go():
        await start_broadcast(bot, first)
        await start_broadcast(bot, second)
        await asyncio.gather(*bot.tasks)

    asyncio.run(go())
    assert "already running" in second.replies[0]
    assert len(bot.copied) == 1


def test_a_failed_start_does_not_block_later_broadcasts():
    # e.g. a FloodWait or network error while sending the status message
    bot = FakeBot({1: {"ok": True}})
    broken = make_command()

    async def fail(*args, **kwargs):
        raise ConnectionError("Telegram unreachable")

    broken.reply_text = fail
    retry = make_command()

    async def go():
        with pytest.raises(ConnectionError):
            await start_broadcast(bot, broken)
        await start_broadcast(bot, retry)
        await asyncio.gather(*bot.tasks)

    asyncio.run(go())
    assert "already running" not in retry.replies[0]
    assert len(bot.copied) == 1


def test_database_error_is_shown_to_the_admin():
    bot = FakeBot({1: {"ok": True}})

    async def broken():
        raise PyMongoError("connection refused")

    bot.db.list_user_ids = broken
    command = make_command()
    run_broadcast(bot, command)

    assert "Database error" in command.replies[0]
    assert "connection refused" in command.replies[0]
    assert not bot.broadcast or bot.broadcast.finished  # nothing left "running"


def test_a_crash_is_reported_with_its_reason():
    bot = FakeBot({1: {"ok": True}, 2: {"ok": True}})
    copy = bot.api.call

    async def call(method, **params):
        if params["chat_id"] == 2:
            raise ValueError("boom")
        return await copy(method, **params)

    bot.api.call = call
    command = make_command()
    run_broadcast(bot, command)

    final_text = command.status.edits[-1]
    assert "stopped by an error" in final_text
    assert "boom" in final_text
    assert bot.broadcast.finished


def test_report_explains_users_who_never_started_the_bot():
    bot = FakeBot({1: {"ok": True}, 2: NOT_STARTED})
    command = make_command()
    run_broadcast(bot, command)
    assert "pressed Start" in command.status.edits[-1]
