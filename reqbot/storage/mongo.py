"""MongoDB storage for the bot's users (PyMongo's native async client)."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import datetime, timezone

from pymongo import AsyncMongoClient, UpdateOne
from pymongo.errors import BulkWriteError, DuplicateKeyError, OperationFailure

log = logging.getLogger(__name__)

DUPLICATE_KEY = 11000
BULK_SIZE = 1000


class Database:
    def __init__(self, url: str, name: str) -> None:
        self._client: AsyncMongoClient = AsyncMongoClient(url, serverSelectionTimeoutMS=15_000)
        self.users = self._client[name]["users"]

    async def connect(self) -> None:
        """Check the connection and make sure each user is stored only once."""
        await self._client.admin.command("ping")
        await self._ensure_unique_index()

    async def close(self) -> None:
        await self._client.close()

    async def add_user(self, user_id: int) -> bool:
        """Store a user. Returns True only if they were not stored before."""
        try:
            result = await self.users.update_one(
                {"id": user_id},
                {"$setOnInsert": {"joined_at": datetime.now(timezone.utc)}},
                upsert=True,
            )
        except DuplicateKeyError:  # the same user arrived twice at the same moment
            return False
        return result.upserted_id is not None

    async def load_users(self) -> dict[int, int]:
        """Every stored user: ID -> join time in Unix seconds (0 if unknown).

        Records without a numeric ``id`` are skipped.
        """
        users: dict[int, int] = {}
        cursor = self.users.find({"id": {"$type": "number"}}, {"_id": 0, "id": 1, "joined_at": 1})
        async for doc in cursor:
            joined = doc.get("joined_at")
            if isinstance(joined, datetime):
                # PyMongo returns naive datetimes that are in UTC.
                users[int(doc["id"])] = int(joined.replace(tzinfo=timezone.utc).timestamp())
            else:
                users[int(doc["id"])] = 0
        return users

    async def add_users(self, users: dict[int, int]) -> None:
        """Store many users at once (ID -> join time), skipping ones already stored."""
        requests = [
            UpdateOne(
                {"id": uid},
                # null when unknown, so restored users don't count as "new today"
                {"$setOnInsert": {"joined_at": datetime.fromtimestamp(joined, timezone.utc) if joined else None}},
                upsert=True,
            )
            for uid, joined in users.items()
        ]
        for start in range(0, len(requests), BULK_SIZE):
            try:
                await self.users.bulk_write(requests[start:start + BULK_SIZE], ordered=False)
            except BulkWriteError as exc:
                if any(error.get("code") != DUPLICATE_KEY for error in exc.details.get("writeErrors", [])):
                    raise

    async def remove_users(self, user_ids: Iterable[int]) -> int:
        ids = list(user_ids)
        if not ids:
            return 0
        result = await self.users.delete_many({"id": {"$in": ids}})
        return result.deleted_count

    async def _ensure_unique_index(self) -> None:
        try:
            await self.users.create_index("id", unique=True)
            return
        except OperationFailure as exc:
            if exc.code != DUPLICATE_KEY:
                log.warning("Could not create a unique index on users.id: %s", exc)
                return
        # Older records may hold the same user twice; drop the extra copies, then retry once.
        removed = await self._remove_duplicates()
        log.info("Removed %d duplicate user records.", removed)
        try:
            await self.users.create_index("id", unique=True)
        except OperationFailure as exc:
            log.warning("Could not create a unique index on users.id: %s", exc)

    async def _remove_duplicates(self) -> int:
        pipeline = [
            {"$group": {"_id": "$id", "docs": {"$push": "$_id"}, "count": {"$sum": 1}}},
            {"$match": {"count": {"$gt": 1}}},
        ]
        extra = []
        async for group in await self.users.aggregate(pipeline, allowDiskUse=True):
            extra.extend(group["docs"][1:])
        if not extra:
            return 0
        result = await self.users.delete_many({"_id": {"$in": extra}})
        return result.deleted_count
