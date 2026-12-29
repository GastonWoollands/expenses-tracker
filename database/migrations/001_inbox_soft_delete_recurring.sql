-- Durable WhatsApp inbox, reversible deletes and linked recurring expenses.
--
-- Additive: no column or row is removed. Safe to run while the previous version of
-- the API is live, and safe to run twice. Apply it BEFORE deploying the code that uses it.

BEGIN;
SET LOCAL lock_timeout = '5s';

-- 1) Every incoming message, stored before Meta gets its 200.
CREATE TABLE IF NOT EXISTS inbound_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_message_id TEXT NOT NULL UNIQUE,
    user_id TEXT REFERENCES users(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    payload JSONB,
    sent_at TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'processing', 'done', 'failed')),
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    locked_until TIMESTAMPTZ,
    reply_text TEXT,
    replied_at TIMESTAMPTZ,
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_inbound_messages_open
    ON inbound_messages (next_attempt_at) WHERE status IN ('pending', 'processing');

-- 2) The question the bot is waiting for the user to answer.
CREATE TABLE IF NOT EXISTS conversation_state (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    payload JSONB NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL
);

-- 3) Categories the user has corrected, by merchant.
CREATE TABLE IF NOT EXISTS merchant_rules (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    pattern TEXT NOT NULL,
    category_id UUID NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, pattern)
);

-- 4) Recurring templates. `applied_through` is the last day already dealt with.
ALTER TABLE fixed_expenses
    ADD COLUMN IF NOT EXISTS fixed_month SMALLINT CHECK (fixed_month BETWEEN 1 AND 12),
    ADD COLUMN IF NOT EXISTS starts_on DATE,
    ADD COLUMN IF NOT EXISTS ends_on DATE,
    ADD COLUMN IF NOT EXISTS applied_through DATE;

-- 5) Where each transaction comes from, and whether it was deleted.
ALTER TABLE transactions
    ADD COLUMN IF NOT EXISTS source TEXT CHECK (source IN ('whatsapp', 'web', 'recurring')),
    ADD COLUMN IF NOT EXISTS source_message_id UUID REFERENCES inbound_messages(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS source_item SMALLINT,
    ADD COLUMN IF NOT EXISTS recurring_id UUID REFERENCES fixed_expenses(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS recurring_date DATE,
    ADD COLUMN IF NOT EXISTS needs_review BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT NOW(),
    ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;
ALTER TABLE transactions ALTER COLUMN currency SET DEFAULT 'EUR';

-- Deleted rows count on purpose: a retry or the scheduler must not bring them back.
CREATE UNIQUE INDEX IF NOT EXISTS uq_transactions_message_item
    ON transactions (source_message_id, source_item);
CREATE UNIQUE INDEX IF NOT EXISTS uq_transactions_recurring
    ON transactions (recurring_id, recurring_date);

-- Every read goes through this view, so no query can forget the filter.
CREATE OR REPLACE VIEW active_transactions AS
    SELECT * FROM transactions WHERE deleted_at IS NULL;

-- 6) Link the rows the previous scheduler created, one per template and day.
UPDATE transactions t
SET recurring_id = m.recurring_id, recurring_date = m.day, source = 'recurring'
FROM (
    SELECT DISTINCT ON (f.id, x.occurred_at::date) x.id, f.id AS recurring_id, x.occurred_at::date AS day
    FROM transactions x
    JOIN fixed_expenses f ON f.user_id = x.user_id AND f.category_id = x.category_id
        AND f.amount = x.amount AND f.description = x.description
    WHERE x.is_fixed AND x.type = 'expense' AND x.recurring_id IS NULL
        AND NOT EXISTS (
            SELECT 1 FROM transactions d
            WHERE d.recurring_id = f.id AND d.recurring_date = x.occurred_at::date)
    ORDER BY f.id, x.occurred_at::date, f.is_active DESC, x.created_at
) m
WHERE t.id = m.id;

-- The previous scheduler records the whole month at once, so this month is already done.
UPDATE fixed_expenses
SET applied_through =
    (date_trunc('month', NOW() AT TIME ZONE 'Europe/Madrid') + INTERVAL '1 month - 1 day')::date
WHERE applied_through IS NULL AND is_active;

COMMIT;
