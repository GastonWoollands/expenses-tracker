"""
Runs parameterized queries on the read-only pool.
"""

import asyncio
import logging
from typing import Any, Dict, List

from .query_spec import MAX_ROWS

logger = logging.getLogger(__name__)

QUERY_TIMEOUT = 10


class QueryExecutor:
    def __init__(self, neon_client):
        self.neon = neon_client

    async def execute(self, sql: str, args: List[Any]) -> List[Dict[str, Any]]:
        async with asyncio.timeout(QUERY_TIMEOUT):
            pool = await self.neon.get_read_only_pool()
            async with pool.acquire() as conn:
                # Enforced per transaction: Neon's pooler does not apply the
                # connection-level default_transaction_read_only setting.
                async with conn.transaction(readonly=True):
                    rows = await conn.fetch(sql, *args)
        logger.info("Query returned %d rows", len(rows))
        return [dict(row) for row in rows[:MAX_ROWS]]

    async def category_names(self, user_id: str) -> List[str]:
        rows = await self.execute(
            "SELECT DISTINCT name FROM categories WHERE user_id = $1 OR user_id IS NULL ORDER BY name",
            [user_id],
        )
        return [row["name"] for row in rows]
