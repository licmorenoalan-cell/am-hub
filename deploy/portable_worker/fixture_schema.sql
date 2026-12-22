-- Synthetic CI database only; do not apply to a real AM Hub database.
CREATE TABLE draft_claim (
    obligation text PRIMARY KEY,
    revision text NOT NULL,
    state text NOT NULL CHECK (state IN ('pending','uncertain','created')),
    message_id text,
    CHECK ((state = 'created') = (message_id IS NOT NULL))
);
