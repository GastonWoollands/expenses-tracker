"""
The queue of WhatsApp messages. A message is stored before Meta gets its 200, and then:

1. A worker takes it for a while (`locked_until`), renewing the lease while it works.
   If the process dies the lease expires and another worker takes it.
2. Everything the message does (expenses, memory, "done" and the text of the reply) is
   committed in one transaction. A failure leaves nothing behind, so a retry starts from zero.
3. The reply is sent after that. If only the sending fails, only the sending is repeated.

There is no polling while nothing is open: the server could never go to sleep.
"""

import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from database.neon_client import get_neon
from database.transaction import open_transaction

logger = logging.getLogger(__name__)

WORKERS = 5  # some may be waiting for a voice note to be transcribed
LEASE_SECONDS = 60
RENEW_SECONDS = 20
RETRY_SECONDS = (5, 20, 60)
MAX_ATTEMPTS = len(RETRY_SECONDS) + 1
KEEP_DAYS = 30
FAILED = "No he podido procesar tu mensaje y no he guardado nada. Vuelve a enviármelo en un momento."

# Messages of one number are dealt with in order: a correction needs the expense it corrects.
READY = """
    (m.status IN ('pending', 'processing') AND NOT EXISTS (
        SELECT 1 FROM inbound_messages e
        WHERE e.status IN ('pending', 'processing') AND e.payload->>'from' = m.payload->>'from'
            AND (e.sent_at, e.created_at, e.id) < (m.sent_at, m.created_at, m.id))
    OR m.status IN ('done', 'failed') AND m.reply_text IS NOT NULL)
"""


def _storable(value: Any) -> Any:
    """Without the characters Postgres rejects: Meta would send the same message for days."""
    if isinstance(value, str):
        return value.replace("\x00", "").encode("utf-8", "ignore").decode()
    return {key: _storable(item) for key, item in value.items()} if isinstance(value, dict) else value


class LostLease(Exception):
    """Another worker has the message now."""


class Inbox:
    def __init__(self, handler: Any, neon: Any = None):
        """`handler` has prepare(message), answer(message, db), failed(message, db) and send(to, text)."""
        self._handler = handler
        self._neon = neon
        self._workers: List[asyncio.Task] = []
        self._bells: List[asyncio.Event] = []

    @property
    def neon(self) -> Any:
        if self._neon is None:
            self._neon = get_neon()
        return self._neon

    async def add(self, message_id: Optional[str], kind: str, payload: Dict[str, Any], sent_at: Optional[datetime],
                  user_id: Optional[str] = None) -> bool:
        """Store a message. False if it was already here. Raises if it cannot be stored."""
        added = await self.neon.fetchval(
            "INSERT INTO inbound_messages (provider_message_id, kind, payload, sent_at, user_id) VALUES ($1, $2, $3::jsonb, $4, $5) "
            "ON CONFLICT (provider_message_id) DO NOTHING RETURNING TRUE",
            message_id or f"api:{uuid.uuid4()}", kind, json.dumps(_storable(payload)), sent_at or datetime.now(timezone.utc), user_id,
        )
        if added:
            for bell in self._bells:
                bell.set()
        else:
            logger.info("Message already received, skipping")
        return bool(added)

    async def is_connecting(self, number: str) -> bool:
        """Whether the message that connects this number is still waiting."""
        return await self.neon.fetchval(
            "SELECT EXISTS (SELECT 1 FROM inbound_messages WHERE kind = 'link' "
            "AND status IN ('pending', 'processing') AND payload->>'from' = $1)", number,
        )

    async def start(self) -> None:
        self._bells = [asyncio.Event() for _ in range(WORKERS)]
        self._workers = [asyncio.create_task(self._work(bell)) for bell in self._bells]

    async def stop(self) -> None:
        for worker in self._workers:
            worker.cancel()
        await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers, self._bells = [], []

    async def forget_old(self) -> None:
        """Run when the server starts and once a day."""
        try:
            await self.neon.execute(
                "DELETE FROM inbound_messages WHERE created_at < NOW() - make_interval(days => $1)", KEEP_DAYS
            )
        except Exception as e:
            logger.error("Old messages not deleted: %s", type(e).__name__)

    # Workers ------------------------------------------------------------------

    async def _work(self, bell: asyncio.Event) -> None:
        while True:
            bell.clear()
            try:
                if await self.work_once():
                    continue
                wait = await self._next_due()
            except Exception as e:
                logger.error("Message queue not available: %s", type(e).__name__)
                wait = RETRY_SECONDS[-1]
            try:
                await asyncio.wait_for(bell.wait(), wait)
            except asyncio.TimeoutError:
                pass

    async def _next_due(self) -> Optional[float]:
        """Seconds until something can be done, or None if nothing is open."""
        due = await self.neon.fetchval(
            "SELECT EXTRACT(EPOCH FROM MIN(GREATEST(m.next_attempt_at, m.locked_until)) - NOW())::float "
            f"FROM inbound_messages m WHERE {READY}"
        )
        return None if due is None else max(due, 0.5)

    async def work_once(self) -> bool:
        """Take the next message, if there is one, and deal with it."""
        message = await self._take()
        if not message:
            return False
        renewing = asyncio.create_task(self._renew(message))
        try:
            # Every step has its own time limit, except transcribing, which takes what the note needs.
            if message["status"] == "processing":
                message = await self._process(message)
            if message["reply_text"]:
                await self._send(message)
        except LostLease:
            logger.warning("Message taken over by another worker")
        except asyncio.CancelledError:  # shutting down: the next process does not have to wait
            await asyncio.shield(self._release(message))
            raise
        except Exception as e:
            await self._retry_later(message, e)
        finally:
            renewing.cancel()
        return True

    async def _take(self) -> Optional[Dict[str, Any]]:
        row = await self.neon.fetchrow(
            f"""
            UPDATE inbound_messages SET
                status = CASE status WHEN 'pending' THEN 'processing' ELSE status END,
                attempts = attempts + 1, locked_until = NOW() + make_interval(secs => $1)
            WHERE id = (
                SELECT m.id FROM inbound_messages m
                WHERE m.next_attempt_at <= NOW() AND (m.locked_until IS NULL OR m.locked_until < NOW()) AND {READY}
                ORDER BY m.sent_at, m.created_at, m.id LIMIT 1 FOR UPDATE SKIP LOCKED)
            RETURNING id, kind, payload, sent_at, status, attempts, reply_text
            """,
            LEASE_SECONDS,
        )
        return {**row, "payload": json.loads(row["payload"])} if row else None

    async def _renew(self, message: Dict[str, Any]) -> None:
        while True:
            await asyncio.sleep(RENEW_SECONDS)
            try:
                await self.neon.execute(
                    "UPDATE inbound_messages SET locked_until = NOW() + make_interval(secs => $3) "
                    "WHERE id = $1 AND attempts = $2", message["id"], message["attempts"], LEASE_SECONDS,
                )
            except Exception as e:
                logger.warning("Lease not renewed: %s", type(e).__name__)

    async def _process(self, message: Dict[str, Any]) -> Dict[str, Any]:
        if message["attempts"] > MAX_ATTEMPTS:  # it has been killing the process
            return await self._give_up(message, "Killed")
        prepared = await self._handler.prepare(message)  # the slow part: download and transcribe
        if prepared != message["payload"]:
            message = {**message, "payload": prepared}
            ours = await self.neon.fetchval(
                "UPDATE inbound_messages SET payload = $3::jsonb "
                "WHERE id = $1 AND attempts = $2 AND status = 'processing' RETURNING TRUE",
                message["id"], message["attempts"], json.dumps(_storable(prepared)),
            )
            if not ours:
                raise LostLease()
        async with open_transaction(self.neon) as db:
            reply = await self._handler.answer(message, db)
            # `attempts` is the proof that the message is still ours. If it is not, nothing is saved.
            done = await db.fetchval(
                "UPDATE inbound_messages SET status = 'done', reply_text = $3, attempts = 0, last_error = NULL, "
                "payload = CASE WHEN $3::text IS NULL THEN NULL ELSE jsonb_build_object('from', payload->'from') END "
                "WHERE id = $1 AND attempts = $2 AND status = 'processing' RETURNING TRUE",
                message["id"], message["attempts"], reply,
            )
            if not done:
                raise LostLease()
        return {**message, "status": "done", "attempts": 0, "reply_text": reply}

    async def _send(self, message: Dict[str, Any]) -> None:
        await self._handler.send(message["payload"]["from"], message["reply_text"])
        await self.neon.execute(
            "UPDATE inbound_messages SET replied_at = NOW(), reply_text = NULL, "
            "payload = CASE status WHEN 'done' THEN NULL ELSE payload END WHERE id = $1", message["id"],
        )

    async def _retry_later(self, message: Dict[str, Any], error: Exception) -> None:
        name = type(error).__name__  # never the text: it could carry what the user wrote
        logger.error("Message attempt %d failed while %s: %s", message["attempts"], message["status"], name)
        if message["attempts"] >= MAX_ATTEMPTS:
            if message["status"] == "processing":
                await self._give_up(message, name)
            else:  # it was dealt with, but cannot be told
                await self.neon.execute(
                    "UPDATE inbound_messages SET reply_text = NULL, last_error = $2 WHERE id = $1", message["id"], name
                )
            return
        await self.neon.execute(
            "UPDATE inbound_messages SET locked_until = NULL, last_error = $3, "
            "next_attempt_at = NOW() + make_interval(secs => $4) WHERE id = $1 AND attempts = $2",
            message["id"], message["attempts"], name, RETRY_SECONDS[max(message["attempts"], 1) - 1],
        )

    async def _give_up(self, message: Dict[str, Any], error: str) -> Dict[str, Any]:
        """Nothing was saved, and the user is told."""
        try:  # the conversation has to know, or "no, eran 12" would change an older expense
            async with open_transaction(self.neon) as db:
                await self._handler.failed(message, db)
        except Exception as e:
            logger.error("Failure not remembered: %s", type(e).__name__)
        await self.neon.execute(
            "UPDATE inbound_messages SET status = 'failed', attempts = 0, reply_text = $3, last_error = $4, "
            "locked_until = NULL, next_attempt_at = NOW() WHERE id = $1 AND attempts = $2 AND status = 'processing'",
            message["id"], message["attempts"], FAILED, error,
        )
        return {**message, "status": "failed", "attempts": 0, "reply_text": None}  # sent in its own turn

    async def _release(self, message: Dict[str, Any]) -> None:
        try:
            await self.neon.execute(
                "UPDATE inbound_messages SET locked_until = NULL, attempts = GREATEST(attempts - 1, 0) "
                "WHERE id = $1 AND attempts = $2", message["id"], message["attempts"],
            )
        except Exception as e:  # the lease will expire by itself
            logger.warning("Message not released: %s", type(e).__name__)
