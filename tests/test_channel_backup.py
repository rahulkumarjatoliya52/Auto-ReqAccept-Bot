import asyncio
import json

import pytest

from reqbot.storage.channel_backup import FILE_NAME, TAG, BackupError, ChannelBackup, dump, parse

CHANNEL = -1001234567890
NETWORK_ERROR = {"ok": False, "error_code": 0, "description": "Network error (ClientError)"}


def test_dump_and_parse_round_trip():
    users = {111: 1_700_000_000, 222: 0}
    data = dump(users)
    assert parse(data) == users
    payload = json.loads(data)
    assert payload["count"] == 2
    assert payload["users"][0] == {"id": 111, "joined_at": "2023-11-14T22:13:20Z"}
    assert payload["users"][1] == {"id": 222, "joined_at": None}


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("[1, 2, 3]", {1: 0, 2: 0, 3: 0}),  # a plain list of IDs
        ('[{"id": 5}, {"id": "6", "joined_at": "2023-11-14T22:13:20Z"}]', {5: 0, 6: 1_700_000_000}),
    ],
)
def test_parse_accepts_simple_exports(raw, expected):
    assert parse(raw.encode()) == expected


@pytest.mark.parametrize("raw", [b"not json", b'{"hello": 1}', b'[{"name": "x"}]', b'["abc"]'])
def test_parse_rejects_other_files(raw):
    with pytest.raises(BackupError):
        parse(raw)


class FakeAPI:
    def __init__(self, replies):
        self.replies = replies  # method -> list of replies, used in order
        self.calls = []

    def _reply(self, method):
        return self.replies[method].pop(0)

    async def call(self, method, **params):
        self.calls.append((method, params))
        return self._reply(method)

    async def upload(self, method, file_field, filename, data, **params):
        self.calls.append((method, {**params, file_field: (filename, data)}))
        return self._reply(method)


def pinned_backup(message_id=7):
    return {
        "message_id": message_id,
        "caption": f"{TAG} · 2 users",
        "document": {"file_name": FILE_NAME, "file_id": "FILE-ID"},
    }


def make_backup(replies, files=None):
    downloads = []

    async def download(file_id):
        downloads.append(file_id)
        return files[file_id]

    backup = ChannelBackup(FakeAPI(replies), download, CHANNEL)
    return backup, downloads


def test_load_reads_the_pinned_backup():
    backup, downloads = make_backup(
        {"getChat": [{"ok": True, "result": {"pinned_message": pinned_backup()}}]},
        files={"FILE-ID": dump({1: 0, 2: 5})},
    )
    assert asyncio.run(backup.load()) == {1: 0, 2: 5}
    assert downloads == ["FILE-ID"]
    assert backup.message_id == 7


@pytest.mark.parametrize(
    "chat",
    [
        {},  # nothing pinned
        {"pinned_message": {"message_id": 3, "text": "Rules"}},  # someone else's pin
    ],
)
def test_load_without_a_backup_returns_none(chat):
    backup, downloads = make_backup({"getChat": [{"ok": True, "result": chat}]})
    assert asyncio.run(backup.load()) is None
    assert downloads == []
    assert backup.message_id is None


def test_load_reports_an_unreachable_channel():
    backup, _ = make_backup({"getChat": [{"ok": False, "description": "Bad Request: chat not found"}]})
    with pytest.raises(BackupError, match="chat not found"):
        asyncio.run(backup.load())


def test_first_save_posts_and_pins_the_file():
    backup, _ = make_backup({
        "sendDocument": [{"ok": True, "result": {"message_id": 9}}],
        "pinChatMessage": [{"ok": True}],
    })
    asyncio.run(backup.save(b"{}", "caption"))

    (send, params), (pin, pin_params) = backup.api.calls
    assert send == "sendDocument" and params["chat_id"] == CHANNEL
    assert params["document"] == (FILE_NAME, b"{}")
    assert pin == "pinChatMessage" and pin_params["message_id"] == 9
    assert backup.message_id == 9
    assert backup.saved_at


def test_later_saves_replace_the_pinned_file():
    backup, _ = make_backup({"editMessageMedia": [{"ok": True, "result": {}}]})
    backup.message_id = 7
    asyncio.run(backup.save(b"{}", "caption"))

    [(method, params)] = backup.api.calls
    assert method == "editMessageMedia" and params["message_id"] == 7
    assert params["media"]["media"] == "attach://backup"
    assert params["backup"] == (FILE_NAME, b"{}")


def test_a_deleted_backup_message_is_posted_again():
    backup, _ = make_backup({
        "editMessageMedia": [{"ok": False, "error_code": 400, "description": "message to edit not found"}],
        "sendDocument": [{"ok": True, "result": {"message_id": 10}}],
        "pinChatMessage": [{"ok": True}],
    })
    backup.message_id = 7
    asyncio.run(backup.save(b"{}", "caption"))
    assert [call[0] for call in backup.api.calls] == ["editMessageMedia", "sendDocument", "pinChatMessage"]
    assert backup.message_id == 10


def test_a_network_error_does_not_post_a_duplicate():
    backup, _ = make_backup({"editMessageMedia": [NETWORK_ERROR]})
    backup.message_id = 7
    with pytest.raises(BackupError):
        asyncio.run(backup.save(b"{}", "caption"))
    assert [call[0] for call in backup.api.calls] == ["editMessageMedia"]
    assert backup.message_id == 7
