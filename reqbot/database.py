"""MongoDB storage for the bot's users (PyMongo's native async client)."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import datetime, timezone

from pymongo import AsyncMongoClient
from pymongo.errors import DuplicateKeyError, OperationFailure

log = logging.getLogger(__name__)

DUPLICATE_KEY = 11000


class Database:
    def __init__(self, url: str, name: str) -> None:
        self._client: AsyncMongoClient = AsyncMongoClient(url, serverSelectionTimeoutMS=15_000)
        # Same collection as v1, so existing users carry over.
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

    async def count_users(self) -> int:
        return await self.users.count_documents({})

    async def count_joined_since(self, since: datetime) -> int:
        return await self.users.count_documents({"joined_at": {"$gte": since}})

    async def list_user_ids(self) -> list[int]:
        """Every stored user ID. Records without a numeric ``id`` are skipped."""
        cursor = self.users.find({"id": {"$type": "number"}}, {"_id": 0, "id": 1})
        return [int(doc["id"]) async for doc in cursor]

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
        # v1 could save the same user twice; drop the extra copies, then retry once.
        removed = await self._remove_duplicates()
        log.info("Removed %d duplicate user records left by an older version.", removed)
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
