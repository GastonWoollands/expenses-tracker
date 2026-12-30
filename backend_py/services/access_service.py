"""Who may use Guita, and which WhatsApp number belongs to whom."""

import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from config.settings import local_now
from database.neon_client import get_neon

LINK_CODE_TTL = timedelta(minutes=10)
# No characters that look alike. Eight of them cannot be guessed within the ten minutes.
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8
EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
LINK_MESSAGE = re.compile(r"\s*conectar\s+guita\s+([a-z0-9][a-z0-9 -]{3,20})\s*", re.IGNORECASE)

ACTIVE_USER = """
    SELECT u.id, u.email, u.name, u.surname, u.phone_number, u.created_at, i.is_admin
    FROM invitations i JOIN users u ON u.id = i.user_id
    WHERE i.revoked_at IS NULL AND (i.user_id = $1 OR ($3 AND i.email = $2))
    ORDER BY i.user_id = $1 DESC LIMIT 1
"""


def normalize_email(email: Optional[str]) -> str:
    return (email or "").strip().lower()


def phone_forms(phone: str) -> List[str]:
    """Both ways a number may be stored: with and without the leading +."""
    digits = re.sub(r"\D", "", phone or "")
    return [f"+{digits}", digits]


def link_code_in(text: str) -> Optional[str]:
    """The code of a "Conectar Guita XXXX-XXXX" message, or None if it is any other text."""
    match = LINK_MESSAGE.fullmatch(text or "")
    return re.sub(r"[^A-Z0-9]", "", match[1].upper()) if match else None


class AccessService:
    def __init__(self, neon: Any = None):
        self.neon = neon or get_neon()

    async def sign_in(
        self, uid: str, email: Optional[str], email_verified: bool, name: Optional[str] = None
    ) -> Optional[Any]:
        """
        The user behind a verified token, or None if they are not invited.

        A user is recognised by their Firebase id or by a *verified* email, so changing
        how they sign in keeps their data. An unverified email proves nothing.
        """
        identity = (uid, normalize_email(email), bool(email_verified))
        user = await self.neon.fetchrow(ACTIVE_USER, *identity)
        if user or not email_verified:
            return user

        pool = await self.neon.get_pool()
        async with pool.acquire() as conn, conn.transaction():
            invited = await conn.fetchval(
                "SELECT email FROM invitations "
                "WHERE email = $1 AND user_id IS NULL AND revoked_at IS NULL FOR UPDATE",
                identity[1],
            )
            if invited:
                await conn.execute(
                    "INSERT INTO users (id, email, name) VALUES ($1, $2, $3) ON CONFLICT (id) DO NOTHING",
                    uid, invited, name,
                )
                await conn.execute("UPDATE invitations SET user_id = $1 WHERE email = $2", uid, invited)
        # Read again either way: a parallel first request may have just created the user.
        return await self.neon.fetchrow(ACTIVE_USER, *identity)

    async def user_by_phone(self, phone: str) -> Optional[str]:
        return await self.neon.fetchval(
            "SELECT u.id FROM users u JOIN invitations i ON i.user_id = u.id "
            "WHERE i.revoked_at IS NULL AND u.phone_number = ANY($1::text[])",
            phone_forms(phone),
        )

    # People -----------------------------------------------------------------

    async def people(self) -> List[Dict[str, Any]]:
        rows = await self.neon.fetch(
            "SELECT i.email, i.is_admin, i.user_id IS NOT NULL AS has_signed_in, "
            "u.phone_number IS NOT NULL AS whatsapp_connected "
            "FROM invitations i LEFT JOIN users u ON u.id = i.user_id "
            "WHERE i.revoked_at IS NULL ORDER BY i.is_admin DESC, i.created_at DESC"
        )
        return [dict(row) for row in rows]

    async def invite(self, email: str) -> bool:
        """Give access, or give it back. False if they already had it."""
        email = normalize_email(email)
        if not EMAIL.fullmatch(email):
            raise ValueError("Invalid email")
        pool = await self.neon.get_pool()
        async with pool.acquire() as conn, conn.transaction():
            invited = await conn.fetchrow(
                "INSERT INTO invitations (email) VALUES ($1) "
                "ON CONFLICT (email) DO UPDATE SET revoked_at = NULL WHERE invitations.revoked_at IS NOT NULL "
                "RETURNING user_id",
                email,
            )
            if invited and invited["user_id"]:
                # Recurring expenses of the time they were away are not charged.
                await conn.execute(
                    "UPDATE fixed_expenses SET applied_through = GREATEST(applied_through, $2) WHERE user_id = $1",
                    invited["user_id"], local_now().date() - timedelta(days=1),
                )
        return invited is not None

    async def revoke(self, email: str) -> bool:
        """Take access away. Their data stays. An administrator cannot be removed."""
        return await self.neon.fetchval(
            "UPDATE invitations SET revoked_at = NOW() "
            "WHERE email = $1 AND NOT is_admin AND revoked_at IS NULL RETURNING TRUE",
            normalize_email(email),
        ) or False

    # WhatsApp ---------------------------------------------------------------

    async def create_link_code(self, user_id: str) -> Tuple[str, datetime]:
        """The code still waiting to be sent, or a new one. Reusing it keeps the message valid
        on every screen where it is shown: a laptop with the QR and the phone itself."""
        waiting = await self.neon.fetchrow(
            "SELECT code, expires_at FROM whatsapp_link_codes "
            "WHERE user_id = $1 AND expires_at > NOW() + INTERVAL '1 minute'", user_id
        )
        if waiting:
            return waiting["code"], waiting["expires_at"]
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
        expires_at = datetime.now(timezone.utc) + LINK_CODE_TTL
        await self.neon.execute(
            "INSERT INTO whatsapp_link_codes (user_id, code, expires_at) VALUES ($1, $2, $3) "
            "ON CONFLICT (user_id) DO UPDATE SET code = EXCLUDED.code, expires_at = EXCLUDED.expires_at",
            user_id, code, expires_at,
        )
        return code, expires_at

    async def has_link_code(self, user_id: str) -> bool:
        """Whether a code was asked for and not used. An expired one counts, so that it is
        never mistaken for a used one."""
        return await self.neon.fetchval(
            "SELECT EXISTS (SELECT 1 FROM whatsapp_link_codes WHERE user_id = $1)", user_id
        )

    async def link_phone(self, code: str, phone: str) -> Optional[Dict[str, Any]]:
        """Give the number to whoever asked for the code. None if it is wrong, used or expired."""
        pool = await self.neon.get_pool()
        async with pool.acquire() as conn, conn.transaction():
            user_id = await conn.fetchval(
                "DELETE FROM whatsapp_link_codes c USING invitations i "
                "WHERE c.code = $1 AND c.expires_at > NOW() "
                "AND i.user_id = c.user_id AND i.revoked_at IS NULL RETURNING c.user_id",
                code,
            )
            if not user_id:
                return None
            # Whoever is writing holds the number now, even if another account had it.
            await conn.execute(
                "UPDATE users SET phone_number = NULL WHERE phone_number = ANY($1::text[])", phone_forms(phone)
            )
            return dict(await conn.fetchrow(
                "UPDATE users SET phone_number = $2 WHERE id = $1 RETURNING name, email",
                user_id, phone_forms(phone)[0],
            ))
