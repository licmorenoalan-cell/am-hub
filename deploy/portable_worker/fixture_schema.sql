-- Synthetic CI database only; do not apply to a real AM Hub database.
CREATE TABLE draft_claim (
    obligation text PRIMARY KEY,
    revision text NOT NULL,
    state text NOT NULL CHECK (state IN ('pending','uncertain','created')),
    message_id text,
    CHECK ((state = 'created') = (message_id IS NOT NULL))
);

CREATE TABLE fixture_order (
    obligation text PRIMARY KEY,
    revision text NOT NULL,
    agenda int NOT NULL CHECK (agenda > 0),
    scheduled_at timestamptz NOT NULL,
    valid_until timestamptz NOT NULL CHECK (valid_until > scheduled_at),
    revoked boolean NOT NULL DEFAULT false,
    payload jsonb NOT NULL
);
