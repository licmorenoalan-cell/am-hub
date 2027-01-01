"""Shared, fail-closed operator leases. Never fall back to an in-memory store."""
from hashlib import sha256
import json
import secrets

from sqlalchemy import text


def _digest(*parts):
    return sha256(json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def scope_digest(login, grant):
    # Salt all fiscal fingerprints with the high-entropy, server-only login.
    # Its digest is stored separately; SQL/audit cannot recover the input.
    return _digest("scope-v1", login, grant.pin, grant.revision, grant.account_snapshot)


class PostgresPermits:
    def __init__(self, engine):
        self.engine = engine

    def _run(self, op, actor, session, permit=None, binding=None):
        with self.engine().begin() as db:
            safe = db.execute(text("""
                SELECT NOT (current_setting('is_superuser') = 'on'
                  OR (SELECT rolbypassrls FROM pg_catalog.pg_roles WHERE rolname=current_user)
                  OR has_schema_privilege(current_user, 'fiscal_operator_private', 'CREATE')
                  OR has_table_privilege(current_user, 'fiscal_operator_private.lease',
                    'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                  OR has_any_column_privilege(current_user, 'fiscal_operator_private.lease',
                    'SELECT,INSERT,UPDATE,REFERENCES')
                  OR NOT has_function_privilege(current_user,
                    'fiscal_operator_private.transition(text,text,text,text,text)', 'EXECUTE')
                  OR pg_has_role(current_user, (SELECT proowner FROM pg_catalog.pg_proc
                    WHERE oid='fiscal_operator_private.transition(text,text,text,text,text)'::regprocedure), 'MEMBER'))
            """)).scalar_one()
            if not safe:
                raise PermissionError("El rol del registro no está acotado.")
            return db.execute(text("""
                SELECT permit_id, scope_binding FROM fiscal_operator_private.transition(:op,:a,:s,:p,:b)
            """), dict(op=op,a=_digest("actor-v1", actor),s=_digest("login-v1", session),
                       p=permit,b=binding)).first()

    def start(self, actor, session):
        if self._run("start", actor, session) is None:
            raise PermissionError("La autenticación ya se usó.")

    def issue(self, actor, session, grant):
        if self._run("issue", actor, session, grant.id, scope_digest(session, grant)) is None:
            raise PermissionError("No hay autenticación vigente sin usar.")

    def issue_stage(self, actor, session, permit, binding):
        """Separate purpose binding authored by the supervised server UI."""
        if self._run("issue", actor, session, permit, binding) is None:
            raise PermissionError("No hay autenticación vigente sin usar.")

    def current(self, actor, session, grant):
        row = self._run("get", actor, session)
        return bool(grant and row and tuple(row) == (grant.id, scope_digest(session, grant)))

    def revoke(self, actor, session, reason="revoked"):
        self._run("reject" if reason == "rejected" else "revoke", actor, session)

    def consume(self, actor, session, grant):
        if self._run("consume", actor, session, grant.id, scope_digest(session, grant)) is None:
            raise PermissionError("El permiso venció, se revocó o se usó.")


def new_id():
    return secrets.token_hex(32)
