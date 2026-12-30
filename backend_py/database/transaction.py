"""Several services working in a single transaction: either everything is saved or nothing is."""

from contextlib import asynccontextmanager
from typing import Any


class Transaction:
    """One open transaction with the interface of NeonConfig, for the services that run inside it."""

    def __init__(self, conn: Any):
        self._conn = conn
        self.fetch, self.fetchrow, self.fetchval, self.execute = conn.fetch, conn.fetchrow, conn.fetchval, conn.execute

    async def get_pool(self) -> "Transaction":
        return self

    async def get_read_only_pool(self) -> "Transaction":
        return self  # so that a report sees what the same message has just written

    @asynccontextmanager
    async def acquire(self):
        yield self

    @asynccontextmanager
    async def transaction(self, readonly: bool = False):
        async with self._conn.transaction():  # a savepoint
            if readonly:
                await self._conn.execute("SET TRANSACTION READ ONLY")  # until the savepoint ends
            yield


@asynccontextmanager
async def open_transaction(neon: Any):
    pool = await neon.get_pool()
    async with pool.acquire() as conn, conn.transaction():
        yield Transaction(conn)
