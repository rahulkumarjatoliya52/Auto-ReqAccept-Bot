import asyncio
import time

import pytest
from pymongo.errors import ServerSelectionTimeoutError

from reqbot.storage.channel_backup import BackupError, parse
from reqbot.storage.users import UserStore


class FakeDB:
    def __init__(self, users=None, down=False):
        self.users = dict(users or {})
        self.down = down

    def _check(self):
        if self.down:
            raise ServerSelectionTimeoutError("down")

    async def connect(self):
        self._check()

    async def load_users(self):
        self._check()
        return dict(self.users)

    async def add_user(self, user_id):
        self._check()
        self.users.setdefault(user_id, int(time.time()))

    async def add_users(self, users):
        self._check()
        for user_id, joined in users.items():
            self.users.setdefault(user_id, joined)

    async def remove_users(self, user_ids):
        self._check()
        return sum(self.users.pop(user_id, None) is not None for user_id in user_ids)


class FakeBackup:
    def __init__(self, users=None, load_error=None):
        self.users = users  # None: nothing pinned yet
        self.load_error = load_error
        self.saved = []
        self.saved_at = None

    async def load(self):
        if self.load_error:
            raise BackupError(self.load_error)
        return None if self.users is None else dict(self.users)

    async def save(self, data, caption):
        self.saved.append(parse(data))
        self.saved_at = time.time()


def run(coro):
    return asyncio.run(coro)


def started(db=None, backup=None):
    store = UserStore(db, backup)
    run(store.start())
    return store


def test_start_merges_both_copies_and_fills_the_gaps():
    db = FakeDB({1: 100, 2: 200})
    backup = FakeBackup({2: 150, 3: 300})
    store = started(db, backup)

    assert sorted(store.ids()) == [1, 2, 3]
    assert db.users == {1: 100, 2: 200, 3: 300}  # the backup-only user reached MongoDB
    assert run(store.save()) is True
    assert backup.saved[-1] == {1: 100, 2: 150, 3: 300}  # earliest join date wins


def test_runs_from_the_backup_while_mongo_is_down():
    db = FakeDB(down=True)
    backup = FakeBackup({5: 0})
    store = started(db, backup)

    assert store.ready and store.ids() == [5]
    assert store.mongo_status == "offline"
    assert run(store.add(6)) is True  # no exception, nothing lost

    db.down = False
    run(store.save())
    assert set(db.users) == {5, 6}  # synced once MongoDB is back
    assert store.mongo_status == "connected"
    assert backup.saved[-1].keys() == {5, 6}


def test_first_backup_is_made_from_mongo():
    backup = FakeBackup(users=None)
    store = started(FakeDB({1: 0, 2: 0}), backup)
    run(store.save())
    assert backup.saved == [{1: 0, 2: 0}]


def test_an_unreadable_backup_is_never_overwritten():
    backup = FakeBackup({9: 0}, load_error="timeout")
    store = started(FakeDB({1: 0}), backup)
    run(store.add(2))

    assert run(store.save()) is False
    assert backup.saved == []
    assert "timeout" in store.last_error

    backup.load_error = None  # the channel works again: merge first, then save
    assert run(store.save()) is True
    assert backup.saved[-1].keys() == {1, 2, 9}
    assert set(store.db.users) == {1, 2, 9}  # the backup-only user reached MongoDB too


def test_save_only_writes_when_something_changed():
    backup = FakeBackup({1: 0})
    store = started(FakeDB({1: 0}), backup)
    assert run(store.save()) is False
    assert run(store.add(1)) is False  # known user
    assert run(store.save()) is False
    run(store.add(2))
    assert run(store.save()) is True
    assert run(store.save()) is False
    assert len(backup.saved) == 1


def test_remove_deletes_from_both_copies():
    db = FakeDB({1: 0, 2: 0, 3: 0})
    backup = FakeBackup({1: 0, 2: 0, 3: 0})
    store = started(db, backup)
    assert run(store.remove([2, 3, 99])) == 2
    assert store.ids() == [1]
    assert set(db.users) == {1}
    run(store.save())
    assert backup.saved[-1] == {1: 0}


def test_counts():
    now = int(time.time())
    store = started(FakeDB({1: now - 86_400, 2: now, 3: 0}), None)
    assert store.count() == 3
    assert store.count_since(now - 60) == 1


@pytest.mark.parametrize("with_db", [True, False])
def test_works_with_only_one_place_to_save(with_db):
    db = FakeDB({1: 0}) if with_db else None
    backup = None if with_db else FakeBackup({1: 0})
    store = started(db, backup)
    run(store.add(2))
    run(store.save())
    assert sorted(store.ids()) == [1, 2]
    assert store.mongo_status == ("connected" if with_db else "off")
    assert store.backup_status == ("off" if with_db else "saved")
