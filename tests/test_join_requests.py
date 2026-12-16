"""Join-request flow, exercised with small fakes instead of Telegram and MongoDB."""

import asyncio
import dataclasses
from types import SimpleNamespace

import pytest
from pymongo.errors import ServerSelectionTimeoutError
from pyrogram.errors import UserAlreadyParticipant, UserIsBlocked

from reqbot.config import Config
from reqbot.handlers import on_join_request

CHAT_ID = -1001111111111


@pytest.fixture
def cfg(monkeypatch):
    for name, value in {
        "API_ID": "1", "API_HASH": "x", "BOT_TOKEN": "1:x", "ADMINS": "1", "DB_URL": "mongodb://x",
    }.items():
        monkeypatch.setenv(name, value)
    for name in ("WELCOME_TEXT", "WELCOME_MSG", "default_text", "AUTO_APPROVE", "APPROVE_DELAY",
                 "ALLOWED_CHATS", "SEND_WELCOME", "WELCOME_PHOTO", "WELCOME_BUTTONS"):
        monkeypatch.delenv(name, raising=False)
    return dataclasses.replace(Config.from_env(), welcome_text="Hi {first_name}, welcome to {title}")


class FakeBot:
    def __init__(self, cfg, *, db_error=None, send_error=None):
        self.cfg = cfg
        self.events = []
        self.me = SimpleNamespace(first_name="Req Bot")
        self.spawned = []
        self._send_error = send_error

        async def add_user(user_id):
            if db_error:
                raise db_error
            self.events.append(("saved", user_id))
            return True

        async def send_log(chat_id, text):
            self.events.append(("log", chat_id))

        self.db = SimpleNamespace(add_user=add_user)
        self.api = SimpleNamespace(send_log=send_log)

    async def send_message(self, chat_id, text, **kwargs):
        if self._send_error:
            raise self._send_error
        self.events.append(("welcome", chat_id, text))

    async def send_photo(self, *args, **kwargs):
        raise AssertionError("no photo configured")

    def spawn(self, coro):
        self.spawned.append(coro)
        coro.close()


class FakeRequest:
    def __init__(self, bot, chat_id=CHAT_ID, approve_error=None):
        self.from_user = SimpleNamespace(id=42, first_name="Ana", last_name=None, username=None)
        self.chat = SimpleNamespace(id=chat_id, title="News & Co")
        self._bot = bot
        self._approve_error = approve_error

    async def approve(self):
        if self._approve_error:
            raise self._approve_error
        self._bot.events.append(("approved", self.from_user.id))


def handle(bot, request):
    asyncio.run(on_join_request(bot, request))
    return [event[0] for event in bot.events]


def test_saves_welcomes_then_approves(cfg):
    bot = FakeBot(cfg)
    assert handle(bot, FakeRequest(bot)) == ["saved", "log", "welcome", "approved"]
    assert bot.events[2] == ("welcome", 42, "Hi Ana, welcome to News &amp; Co")


def test_ignores_chats_outside_allowed_chats(cfg):
    bot = FakeBot(dataclasses.replace(cfg, allowed_chats=(-1002222222222,)))
    assert handle(bot, FakeRequest(bot)) == []


def test_handles_listed_chat(cfg):
    bot = FakeBot(dataclasses.replace(cfg, allowed_chats=(CHAT_ID,)))
    assert "approved" in handle(bot, FakeRequest(bot))


def test_database_outage_does_not_block_approval(cfg):
    bot = FakeBot(cfg, db_error=ServerSelectionTimeoutError("down"))
    assert handle(bot, FakeRequest(bot)) == ["welcome", "approved"]


def test_undeliverable_welcome_does_not_block_approval(cfg):
    bot = FakeBot(cfg, send_error=UserIsBlocked())
    assert handle(bot, FakeRequest(bot)) == ["saved", "log", "approved"]


def test_auto_approve_off_only_greets(cfg):
    bot = FakeBot(dataclasses.replace(cfg, auto_approve=False))
    assert handle(bot, FakeRequest(bot)) == ["saved", "log", "welcome"]


def test_welcome_off_only_approves(cfg):
    bot = FakeBot(dataclasses.replace(cfg, send_welcome=False))
    assert handle(bot, FakeRequest(bot)) == ["saved", "log", "approved"]


def test_delayed_approval_runs_in_background(cfg):
    bot = FakeBot(dataclasses.replace(cfg, approve_delay=30))
    assert handle(bot, FakeRequest(bot)) == ["saved", "log", "welcome"]
    assert len(bot.spawned) == 1


def test_already_handled_request_is_not_an_error(cfg):
    bot = FakeBot(cfg)
    handle(bot, FakeRequest(bot, approve_error=UserAlreadyParticipant()))
