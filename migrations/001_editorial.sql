BEGIN;

CREATE TABLE IF NOT EXISTS amhub_editorial_documents (
    client VARCHAR(255) NOT NULL,
    kind VARCHAR(20) NOT NULL,
    id VARCHAR(36) NOT NULL,
    revision INTEGER NOT NULL,
    body TEXT NOT NULL,
    PRIMARY KEY (client, kind, id)
);

CREATE TABLE IF NOT EXISTS amhub_editorial_assets (
    client VARCHAR(255) NOT NULL,
    piece VARCHAR(36) NOT NULL,
    version INTEGER NOT NULL,
    name VARCHAR(255) NOT NULL,
    mime VARCHAR(20) NOT NULL,
    payload BYTEA NOT NULL,
    PRIMARY KEY (client, piece, version)
);

-- These tables must not be exposed via Supabase/PostgREST (including anonymous access).
ALTER TABLE amhub_editorial_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE amhub_editorial_assets ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON amhub_editorial_documents, amhub_editorial_assets FROM PUBLIC;
DO $$
DECLARE api_role TEXT;
BEGIN
    FOREACH api_role IN ARRAY ARRAY['anon', 'authenticated'] LOOP
        IF EXISTS (SELECT FROM pg_roles WHERE rolname = api_role) THEN
            EXECUTE format('REVOKE ALL ON amhub_editorial_documents, amhub_editorial_assets FROM %I', api_role);
        END IF;
    END LOOP;
END $$;

COMMIT;
