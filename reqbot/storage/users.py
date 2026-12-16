"""Every user the bot knows, saved in two places.

The list lives in memory and is saved to MongoDB (when ``DB_URL`` is set) and
to a pinned ``users.json`` file in the log channel (when ``LOG_CHANNEL`` is
set). Either copy alone is enough to restart without losing anyone, so the bot
keeps approving, greeting and broadcasting while MongoDB is down. When MongoDB
comes back, the two copies are merged again.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Iterable
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from pymongo.errors import PyMongoError

from .channel_backup import TAG, BackupError, Users, dump

if TYPE_CHECKING:
    from .channel_backup import ChannelBackup
    from .mongo import Database

log = logging.getLogger(__name__)


class UserStore:
    def __init__(self, db: Database | None, backup: ChannelBackup | None) -> None:
        self.db = db
        self.backup = backup
        self.ready = False  # True once both copies have been read
        self.last_error = ""
        self._users: Users = {}
        self._dirty = False  # the backup file is out of date
        self._mongo_synced = False
        self._backup_merged = False  # safe to overwrite the pinned file
        self._lock = asyncio.Lock()

    # ── reading ──────────────────────────────────────────────

    def ids(self) -> list[int]:
        return list(self._users)

    def count(self) -> int:
        return len(self._users)

    def count_since(self, timestamp: float) -> int:
        return sum(1 for joined in self._users.values() if joined >= timestamp)

    @property
    def mongo_status(self) -> str:
        if not self.db:
            return "off"
        return "connected" if self._mongo_synced else "offline"

    @property
    def backup_status(self) -> str:
        if not self.backup:
            return "off"
        return "saved" if self.backup.saved_at else "pending"

    # ── changes ──────────────────────────────────────────────

    async def start(self) -> None:
        """Read both copies and merge them."""
        await self._sync_backup()
        await self._sync_mongo()
        self.ready = True

    async def add(self, user_id: int) -> bool:
        """Remember a user. Returns True if they are new. Never raises."""
        if user_id in self._users:
            return False
        self._users[user_id] = int(time.time())
        self._dirty = True
        if self._mongo_synced:
            try:
                await self.db.add_user(user_id)
            except PyMongoError as exc:
                self._mongo_failed(exc)  # the next sync stores them
        return True

    async def remove(self, user_ids: Iterable[int]) -> int:
        """Forget users (blocked the bot or deleted their account). Returns how many."""
        removed = [uid for uid in user_ids if self._users.pop(uid, None) is not None]
        if removed:
            self._dirty = True
            if self._mongo_synced:
                try:
                    await self.db.remove_users(removed)
                except PyMongoError as exc:
                    # They may come back from MongoDB at the next sync; the next
                    # broadcast removes them again.
                    self._mongo_failed(exc)
        return len(removed)

    async def save(self) -> bool:
        """Bring MongoDB and the log channel backup up to date.

        The backup is only rewritten when there are changes. Returns True if it was.
        """
        async with self._lock:
            await self._sync_backup()  # retried until the pinned file has been read
            await self._sync_mongo()
            if not self.backup or not self._dirty:
                return False
            if not self._backup_merged:
                return False  # never replace a backup we couldn't read
            self._dirty = False  # users added during the upload mark it dirty again
            try:
                await self.backup.save(dump(self._users), self._caption())
            except BackupError as exc:
                self._dirty = True
                self.last_error = str(exc)
                log.warning("Backup to LOG_CHANNEL failed: %s", exc)
                return False
            self.last_error = ""
            return True

    async def run_forever(self, interval: float) -> None:
        """Save every ``interval`` seconds, while there is something new."""
        while True:
            await asyncio.sleep(interval)
            try:
                await self.save()
            except Exception:
                log.exception("Saving users failed")

    # ── internals ────────────────────────────────────────────

    def _merge(self, users: Users) -> int:
        """Add ``users`` to memory, keeping the earliest known join time. Returns how many were new."""
        added = 0
        for uid, joined in users.items():
            known = self._users.get(uid)
            if known is None:
                self._users[uid] = joined
                added += 1
            elif joined and (not known or joined < known):
                self._users[uid] = joined
        return added

    async def _sync_backup(self) -> None:
        if not self.backup or self._backup_merged:
            return
        try:
            users = await self.backup.load()
        except BackupError as exc:
            self.last_error = str(exc)
            log.warning("Can't read the backup in LOG_CHANNEL yet: %s", exc)
            return
        self._backup_merged = True
        if users is None:
            log.info("No backup pinned in LOG_CHANNEL yet; one will be created.")
            self._dirty = True
            return
        if self._merge(users):
            self._mongo_synced = False  # copy the new ones to MongoDB at the next sync
        if len(self._users) > len(users):
            self._dirty = True
        log.info("Loaded %d users from the LOG_CHANNEL backup.", len(users))

    async def _sync_mongo(self) -> None:
        """Merge MongoDB with memory both ways. Silently retried later if MongoDB is down."""
        if not self.db or self._mongo_synced:
            return
        try:
            await self.db.connect()
            stored = await self.db.load_users()
            if self._merge(stored):
                self._dirty = True
            missing = {uid: joined for uid, joined in self._users.items() if uid not in stored}
            if missing:
                await self.db.add_users(missing)
        except PyMongoError as exc:
            self._mongo_failed(exc)
            return
        self._mongo_synced = True
        log.info("MongoDB in sync: %d users (%d copied from the backup).", len(self._users), len(missing))

    def _mongo_failed(self, exc: Exception) -> None:
        if self._mongo_synced or not self.ready:
            log.warning("MongoDB unavailable, users are kept in the log channel backup: %s", exc)
        self._mongo_synced = False

    def _caption(self) -> str:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        return (
            f"{TAG} · <b>{len(self._users):,}</b> users · {now}\n"
            "<i>Keep this message pinned: the bot restores its users from it.</i>"
        )
