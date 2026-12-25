"""Isolated design: metadata-only PostgreSQL fiscal claim capability check.

No app call site, engine construction, secrets, flags, DDL, row data, approval or
writer. It may only be wired to a specifically authorized restricted connection
and a freshly verified admin_general host action. Results never authorize writes.
"""
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

# Future candidate name only, not evidence of an installed production migration.
# Known historical names are probed by catalog metadata, never via their tables.
# No caller-defined identifiers or query, and never return relation/role names.
CATALOG_SQL = """
WITH known_relations AS (
    SELECT c.oid, c.relname, n.nspname
    FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
    WHERE (n.nspname,c.relname) IN (
      ('amhub_fiscal_draft_private','draft_claim'),
      ('amhub_fiscal_draft_private','draft_event'),
      ('public','fiscal_worker_events'), ('fiscal_operator_private','lease'),
      ('public','draft_claim'), ('fiscal_approval_fixture','claim'))
), targets AS (
    SELECT (SELECT oid FROM known_relations WHERE nspname='amhub_fiscal_draft_private' AND relname='draft_claim') AS candidate,
           (SELECT oid FROM known_relations WHERE nspname='public' AND relname='fiscal_worker_events') AS event_ledger,
           (SELECT oid FROM known_relations WHERE nspname='fiscal_operator_private' AND relname='lease') AS operator_lease,
           EXISTS(SELECT 1 FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
             WHERE n.nspname='amhub_fiscal_private' AND p.proname='lookup_inventory' AND p.pronargs=4
               AND p.proargtypes[0]='pg_catalog.text'::pg_catalog.regtype
               AND p.proargtypes[1]='pg_catalog.text'::pg_catalog.regtype
               AND p.proargtypes[2]='pg_catalog.text'::pg_catalog.regtype
               AND p.proargtypes[3]='pg_catalog.uuid'::pg_catalog.regtype) AS inventory_lookup,
           (SELECT oid FROM known_relations WHERE nspname='public' AND relname='draft_claim') AS public_claim,
           (SELECT oid FROM known_relations WHERE nspname='fiscal_approval_fixture' AND relname='claim') AS fixture_claim,
           (SELECT oid FROM known_relations WHERE nspname='amhub_fiscal_draft_private' AND relname='draft_event') AS audit
), relation AS (
    SELECT c.oid, c.relkind, c.relrowsecurity, n.oid AS namespace, n.nspowner, n.nspacl,
           c.relowner, c.relacl
    FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
    JOIN targets t ON t.candidate = c.oid
), columns AS (
    SELECT a.attnum, a.attname, a.atttypid, a.attnotnull
    FROM pg_catalog.pg_attribute a JOIN relation r ON r.oid = a.attrelid
    WHERE a.attnum > 0 AND NOT a.attisdropped
), constraints AS (
    SELECT c.contype, c.conkey, c.convalidated, c.condeferrable
    FROM pg_catalog.pg_constraint c JOIN relation r ON r.oid = c.conrelid
), inspector AS (
    SELECT NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication) AS limited
    FROM pg_catalog.pg_roles WHERE rolname = current_user
)
SELECT
    pg_catalog.current_setting('transaction_read_only') = 'on' AS read_only,
    COALESCE((SELECT limited FROM inspector),false) AS restricted_inspector,
    t.event_ledger IS NOT NULL AS event_ledger_present,
    t.operator_lease IS NOT NULL AS operator_lease_present,
    t.inventory_lookup AS inventory_lookup_present,
    t.public_claim IS NOT NULL AS public_claim_present,
    t.fixture_claim IS NOT NULL AS fixture_claim_present,
    (SELECT count(*) FROM pg_catalog.pg_class c
       WHERE c.relname = 'draft_claim' AND c.relkind IN ('r','p')) AS claim_table_count,
    t.candidate IS NOT NULL AS candidate_present,
    COALESCE((SELECT relkind = 'r' FROM relation),false) AS ordinary_table,
    COALESCE((SELECT relrowsecurity FROM relation),false) AS rls_enabled,
    ((SELECT count(*) FROM columns) = 9 AND
     (SELECT count(*) FROM columns WHERE
        (atttypid = 'pg_catalog.text'::pg_catalog.regtype AND
         ((attname IN ('obligation','revision','mailbox_digest','approval_digest','state') AND attnotnull) OR
          (attname IN ('message_id','readback_digest') AND NOT attnotnull))) OR
        (atttypid = 'pg_catalog.timestamptz'::pg_catalog.regtype AND
         attname IN ('created_at','updated_at') AND attnotnull)) = 9) AS columns_exact,
    EXISTS(SELECT 1 FROM constraints k JOIN columns a ON a.attname='obligation'
       WHERE k.contype='p' AND k.convalidated AND NOT k.condeferrable
         AND k.conkey = ARRAY[a.attnum]::smallint[]) AS exact_obligation_primary_key,
    EXISTS(SELECT 1 FROM constraints k JOIN columns a ON a.attname='mailbox_digest'
       JOIN columns b ON b.attname='message_id'
       WHERE k.contype='u' AND k.convalidated AND NOT k.condeferrable
         AND k.conkey = ARRAY[a.attnum,b.attnum]::smallint[]) AS exact_mailbox_message_unique,
    ((SELECT count(*) FROM constraints WHERE contype='c' AND convalidated) >= 10)
       AS validated_checks_present,
    EXISTS(SELECT 1 FROM pg_catalog.pg_class c WHERE c.oid=t.audit AND c.relkind='r'
        AND c.relrowsecurity) AS audit_table_rls,
    CASE WHEN t.candidate IS NULL THEN false ELSE
       NOT (pg_catalog.has_table_privilege(current_user,t.candidate,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
         OR pg_catalog.has_any_column_privilege(current_user,t.candidate,'SELECT,INSERT,UPDATE,REFERENCES')
         OR pg_catalog.has_schema_privilege(current_user,(SELECT namespace FROM relation),'CREATE')
         OR pg_catalog.pg_has_role(current_user,(SELECT relowner FROM relation),'MEMBER')
         OR pg_catalog.pg_has_role(current_user,(SELECT nspowner FROM relation),'MEMBER')) END AS inspector_no_candidate_data_access,
    CASE WHEN t.candidate IS NULL THEN false ELSE
      NOT EXISTS (SELECT 1 FROM relation r, LATERAL pg_catalog.aclexplode(COALESCE(r.relacl,pg_catalog.acldefault('r',r.relowner))) a
                WHERE a.grantee=0)
      AND NOT EXISTS (SELECT 1 FROM relation r, LATERAL pg_catalog.aclexplode(COALESCE(r.nspacl,pg_catalog.acldefault('n',r.nspowner))) a
                WHERE a.grantee=0)
      AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_attribute x JOIN relation r ON x.attrelid=r.oid,
                LATERAL pg_catalog.aclexplode(x.attacl) a WHERE a.grantee=0) END AS no_public_grants
FROM targets t
"""

BOOL_FIELDS = (
    "read_only", "restricted_inspector", "event_ledger_present", "operator_lease_present",
    "inventory_lookup_present", "public_claim_present", "fixture_claim_present",
    "candidate_present", "ordinary_table", "rls_enabled", "columns_exact",
    "exact_obligation_primary_key", "exact_mailbox_message_unique", "validated_checks_present", "audit_table_rls",
    "inspector_no_candidate_data_access", "no_public_grants",
)
STRUCTURE = ("ordinary_table","rls_enabled","columns_exact","exact_obligation_primary_key",
             "exact_mailbox_message_unique","validated_checks_present","audit_table_rls","inspector_no_candidate_data_access","no_public_grants")


def _hold(code):
    return {"state": code, "writer_authorized": False, "writer_ready": False, "write_attempted": False}


def assess_metadata(row):
    """Only a bounded boolean result. Even structural success is not readiness."""
    if (not isinstance(row, dict) or set(row) != set(BOOL_FIELDS) | {"claim_table_count"}
            or any(type(row[k]) is not bool for k in BOOL_FIELDS)
            or type(row["claim_table_count"]) is not int or row["claim_table_count"] < 0):
        return _hold("catalog_result_not_verified")
    if not row["read_only"] or not row["restricted_inspector"]:
        return _hold("restricted_connection_not_verified")
    facts = {key: row[key] for key in BOOL_FIELDS}
    facts['claim_table_count'] = min(row['claim_table_count'], 20)
    if row["public_claim_present"] or row["fixture_claim_present"] or row["claim_table_count"] > int(row["candidate_present"]):
        code = "hold_ambiguous_or_fixture_claim"
    elif not row["candidate_present"]:
        code = "hold_no_private_claim_registry"
    elif row["claim_table_count"] != 1 or not all(row[k] for k in STRUCTURE):
        code = "hold_private_claim_shape_or_permissions"
    else:
        code = "metadata_shape_only_review_required"
    # Counts/check existence are not proof of CHECK semantics, writer grants,
    # transactional locking, outbox completeness, or common durable endpoint.
    return dict(_hold(code), metadata=facts)


def inspect_claim_catalog(engine, *, role, operator_reviewed=False):
    """Do not call without trusted admin identity and scoped operator authorization.

    The caller supplies a verified connection; this helper cannot authenticate it,
    does not source a DSN and does not grant or activate a capability.
    """
    if role != "admin_general" or operator_reviewed is not True:
        return _hold("operator_review_required")
    if engine.dialect.name != "postgresql":
        return _hold("backend_not_verified")
    try:
        with engine.connect() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            conn.execute(text("SET LOCAL search_path = pg_catalog, pg_temp"))
            # First connection check excludes privileged or writable transaction
            # before inspecting any fixed registry identities.
            allowed = conn.execute(text("""SELECT pg_catalog.current_setting('transaction_read_only') = 'on'
               AND NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication)
               FROM pg_catalog.pg_roles WHERE rolname=current_user""")).scalar_one()
            if allowed is not True:
                return _hold("restricted_connection_not_verified")
            result = conn.execute(text(CATALOG_SQL)).mappings().one()
            return assess_metadata(dict(result))
    except (SQLAlchemyError, ValueError, TypeError, KeyError):
        return _hold("catalog_unavailable")
