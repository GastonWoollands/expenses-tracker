-- Access by invitation and WhatsApp numbers proven by the person who owns them.
--
-- Additive: no column or row is removed. Safe to run while the previous version of
-- the API is live, and safe to run twice. Apply it BEFORE deploying the code that uses it.

BEGIN;
SET LOCAL lock_timeout = '5s';

-- Who may use Guita, on the web and in WhatsApp. Taking access away sets revoked_at:
-- the user and their expenses stay, so they are all there if the person comes back.
CREATE TABLE IF NOT EXISTS invitations (
    email TEXT PRIMARY KEY CHECK (email = lower(email)),
    user_id TEXT UNIQUE REFERENCES users(id) ON DELETE SET NULL,
    is_admin BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    revoked_at TIMESTAMPTZ
);

-- One live code per person. Sending it from WhatsApp proves the number is theirs.
CREATE TABLE IF NOT EXISTS whatsapp_link_codes (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    code TEXT NOT NULL UNIQUE,
    expires_at TIMESTAMPTZ NOT NULL
);

-- Existing users keep their access. Only a sole user can be assumed to run Guita.
INSERT INTO invitations (email, user_id, is_admin)
SELECT lower(email), id, (SELECT count(*) = 1 FROM users) FROM users
ON CONFLICT DO NOTHING;

COMMIT;
