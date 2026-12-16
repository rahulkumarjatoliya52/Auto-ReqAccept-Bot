"""/stats with a real UserStore and fake Telegram objects."""

import asyncio
import inspect
import time
from types import SimpleNamespace

from pyrogram.types import Message

from reqbot.handlers.stats import on_stats
from reqbot.storage.channel_backup import BackupError, parse
from reqbot.storage.users import UserStore


class FakeBackup:
    def __init__(self, users=None, save_error=None):
        self.users = users
        self.save_error = save_error
        self.saved_at = None

    async def load(self):
        return self.users

    async def save(self, data, caption):
        if self.save_error:
            raise BackupError(self.save_error)
        parse(data)
        self.saved_at = time.time()


class FakeMessage:
    def __init__(self):
        self.replies = []

    async def reply_text(self, *args, **kwargs):
        bound = inspect.signature(Message.reply_text).bind(self, *args, **kwargs)
        self.replies.append(bound.arguments["text"])


def stats_text(backup):
    async def go():
        store = UserStore(None, backup)
        await store.start()
        await store.add(3)
        await store.save()
        bot = SimpleNamespace(
            users=store,
            cfg=SimpleNamespace(auto_approve=True, approve_delay=0, allowed_chats=(), send_welcome=True),
            started_at=time.monotonic(),
            broadcast=None,
        )
        message = FakeMessage()
        await on_stats(bot, message)
        return message.replies[0]

    return asyncio.run(go())


def test_stats_shows_users_and_storage():
    text = stats_text(FakeBackup({1: 0, 2: 0}))
    assert "Total users: <b>3</b>" in text
    assert "New today (UTC): <b>1</b>" in text
    assert "MongoDB: <b>off</b>" in text
    assert "Backup: <b>saved" in text


def test_stats_shows_a_backup_problem():
    text = stats_text(FakeBackup({}, save_error="can't post to LOG_CHANNEL: not enough rights"))
    assert "Backup: <b>pending" in text
    assert "not enough rights" in text
