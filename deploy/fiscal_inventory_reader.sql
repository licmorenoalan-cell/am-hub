-- Proposed: run as the deployment owner; do not grant membership to API roles.
BEGIN;
CREATE ROLE amhub_fiscal_inventory_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE SCHEMA amhub_fiscal_private;
REVOKE ALL ON SCHEMA amhub_fiscal_private FROM PUBLIC;
CREATE TABLE amhub_fiscal_private.approved_inventory (
    client_id text NOT NULL CHECK (length(client_id) BETWEEN 1 AND 128),
    fiscal_period text NOT NULL CHECK (fiscal_period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
    obligation text NOT NULL CHECK (length(obligation) BETWEEN 1 AND 128),
    revision uuid NOT NULL UNIQUE,
    due_date date NOT NULL,
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    PRIMARY KEY (client_id, fiscal_period, obligation)
);
ALTER TABLE amhub_fiscal_private.approved_inventory ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE amhub_fiscal_private.approved_inventory FROM PUBLIC;
CREATE FUNCTION amhub_fiscal_private.lookup_inventory(text, text, text, uuid)
RETURNS TABLE (revision uuid, due_date date, expires_at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
AS $$
    SELECT a.revision, a.due_date, a.expires_at
    FROM amhub_fiscal_private.approved_inventory AS a
    WHERE a.client_id = $1 AND a.fiscal_period = $2 AND a.obligation = $3
      AND a.revision = $4 AND a.revoked_at IS NULL
      AND a.expires_at > pg_catalog.statement_timestamp()
$$;
REVOKE ALL ON FUNCTION amhub_fiscal_private.lookup_inventory(text,text,text,uuid) FROM PUBLIC;
GRANT USAGE ON SCHEMA amhub_fiscal_private TO amhub_fiscal_inventory_reader;
GRANT EXECUTE ON FUNCTION amhub_fiscal_private.lookup_inventory(text,text,text,uuid)
    TO amhub_fiscal_inventory_reader;
COMMIT;
