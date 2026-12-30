"""
What was said and done in the last day, so that "no, eran 12" or "recupéralo" make sense.

Kept in the database because the server sleeps and restarts between messages.
"""

import json
from datetime import datetime, timedelta
from typing import Any, Dict, List

KIND = "agent"
MEMORY_LASTS = timedelta(days=1)
MAX_TURNS = 6
MAX_CHANGES = 8


class Memory:
    def __init__(self, neon: Any):
        self._neon = neon

    async def load(self, user_id: str, now: datetime) -> Dict[str, List[Any]]:
        payload = await self._neon.fetchval(
            "SELECT payload FROM conversation_state WHERE user_id = $1 AND kind = $2 AND expires_at > NOW()",
            user_id, KIND,
        )
        memory = json.loads(payload) if payload else {"turns": [], "changes": [], "asked": []}
        # Every message renews the row, so each thing in it also has its own date.
        for kind in ("turns", "changes"):
            memory[kind] = [item for item in memory[kind] if datetime.fromisoformat(item["at"]) > now - MEMORY_LASTS]
        return memory

    async def save(self, user_id: str, memory: Dict[str, List[Any]]) -> None:
        kept = {"turns": memory["turns"][-MAX_TURNS:], "changes": memory["changes"][-MAX_CHANGES:], "asked": memory["asked"]}
        await self._neon.execute(
            "INSERT INTO conversation_state (user_id, kind, payload, expires_at) VALUES ($1, $2, $3::jsonb, NOW() + $4) "
            "ON CONFLICT (user_id) DO UPDATE SET kind = EXCLUDED.kind, payload = EXCLUDED.payload, "
            "expires_at = EXCLUDED.expires_at",
            user_id, KIND, json.dumps(kept, ensure_ascii=False), MEMORY_LASTS,
        )
