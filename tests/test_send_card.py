"""send_card with photos given as URLs or as links to channel posts.

Every call on the fake client is checked against the real Kurigram method
signature, so a wrong keyword argument fails here instead of in production.
"""

import asyncio
import inspect
from types import SimpleNamespace

import pytest
from pyrogram import Client
from pyrogram.errors import ChannelPrivate, FileReferenceExpired, PeerIdInvalid

from reqbot import templates
from reqbot.templates import is_message_link, preload_media, send_card

LINK = "https://t.me/c/1234567890/45"


def post(photo=None, animation=None, video=None, document=None):
    media = lambda file_id: SimpleNamespace(file_id=file_id) if file_id else None  # noqa: E731
    return SimpleNamespace(
        empty=None, photo=media(photo), animation=media(animation), video=media(video), document=media(document)
    )


class FakeClient:
    def __init__(self, posts=None, fail_cached=()):
        self.posts = posts or {}
        self.fail_cached = list(fail_cached)  # errors raised by the next send_cached_media calls
        self.lookups = []
        self.sent = []

    def _check(self, method, *args, **kwargs):
        return inspect.signature(getattr(Client, method)).bind(self, *args, **kwargs).arguments

    async def get_messages(self, *args, **kwargs):
        link = self._check("get_messages", *args, **kwargs)["message_ids"]
        self.lookups.append(link)
        found = self.posts[link]
        if isinstance(found, Exception):
            raise found
        return found

    async def send_cached_media(self, *args, **kwargs):
        sent = self._check("send_cached_media", *args, **kwargs)
        if self.fail_cached:
            raise self.fail_cached.pop(0)
        self.sent.append(("media", sent["file_id"], sent["caption"]))

    async def send_photo(self, *args, **kwargs):
        sent = self._check("send_photo", *args, **kwargs)
        self.sent.append(("photo", sent["photo"], sent["caption"]))

    async def send_message(self, *args, **kwargs):
        sent = self._check("send_message", *args, **kwargs)
        self.sent.append(("text", sent["text"]))


@pytest.fixture(autouse=True)
def fresh_cache():
    templates._media_cache.clear()


def send(client, photo):
    asyncio.run(send_card(client, 42, "Hello", photo))


@pytest.mark.parametrize(
    "value",
    [
        "https://t.me/c/1234567890/45",
        "t.me/c/1234567890/45",
        "https://t.me/MyChannel/7",
        "https://telegram.me/MyChannel/7?single",
        "https://t.me/c/1234567890/3/45",  # a post in a group topic
    ],
)
def test_recognises_post_links(value):
    assert is_message_link(value)


@pytest.mark.parametrize(
    "value",
    ["https://example.com/welcome.jpg", "https://t.me/MyChannel", "AgACAgUAAxkBAAIB", "assets/start.jpg"],
)
def test_other_values_are_not_post_links(value):
    assert not is_message_link(value)


def test_sends_the_photo_from_a_channel_post():
    client = FakeClient({LINK: post(photo="PHOTO_ID")})
    send(client, LINK)
    assert client.sent == [("media", "PHOTO_ID", "Hello")]


def test_a_gif_post_works_too():
    client = FakeClient({LINK: post(animation="GIF_ID")})
    send(client, LINK)
    assert client.sent == [("media", "GIF_ID", "Hello")]


def test_post_is_looked_up_once():
    client = FakeClient({LINK: post(photo="PHOTO_ID")})
    send(client, LINK)
    send(client, LINK)
    assert client.lookups == [LINK]
    assert len(client.sent) == 2


def test_extra_parts_of_the_link_are_ignored():
    client = FakeClient({LINK: post(photo="PHOTO_ID")})
    send(client, LINK + "?single")
    assert client.lookups == [LINK]


def test_expired_file_is_fetched_again():
    client = FakeClient({LINK: post(photo="PHOTO_ID")}, fail_cached=[FileReferenceExpired()])
    send(client, LINK)
    assert client.lookups == [LINK, LINK]
    assert client.sent == [("media", "PHOTO_ID", "Hello")]


@pytest.mark.parametrize("error", [PeerIdInvalid(), ChannelPrivate()])
def test_unreachable_channel_falls_back_to_text(error):
    # PeerIdInvalid about the *channel* must not be mistaken for an unreachable user.
    client = FakeClient({LINK: error})
    send(client, LINK)
    assert client.sent == [("text", "Hello")]


def test_post_without_media_falls_back_to_text():
    client = FakeClient({LINK: post()})
    send(client, LINK)
    assert client.sent == [("text", "Hello")]


def test_plain_urls_still_go_to_send_photo():
    client = FakeClient()
    send(client, "https://example.com/welcome.jpg")
    assert client.sent == [("photo", "https://example.com/welcome.jpg", "Hello")]
    assert client.lookups == []


def test_preload_reports_each_post_link(caplog):
    client = FakeClient({LINK: post(photo="PHOTO_ID"), "https://t.me/c/1/2": ChannelPrivate()})
    caplog.set_level("INFO")
    asyncio.run(
        preload_media(
            client,
            {"START_PHOTO": LINK, "WELCOME_PHOTO": "https://t.me/c/1/2", "OTHER": "https://example.com/a.jpg"},
        )
    )
    assert client.lookups == [LINK, "https://t.me/c/1/2"]
    assert "START_PHOTO" in caplog.text and "WELCOME_PHOTO" in caplog.text
    assert "member" in caplog.text  # tells the admin what to fix
