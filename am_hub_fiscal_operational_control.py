"""Admin-declared operational progress, not the official fiscal event ledger."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from sqlalchemy import text
from am_hub_fiscal_acquisition_queue import build_acquisition_plan
from am_hub_fiscal_upcoming_store import read_inventory
from am_hub_fiscal_card_schedule import CLOSED

STATES = {
    "sesion_pausada": "Sesión oficial no disponible",
    "fuentes_pendientes": "Faltan fuentes del período",
    "documentos_en_revision": "Documentos locales en revisión",
}
# The current app database role must own this isolated schema and table.
# No direct or inherited privileges for other ordinary roles, API included.
# No activation by flags or runtime DDL. A reviewed installation is required.
ACL = """
SELECT EXISTS (
 SELECT 1 FROM pg_namespace n JOIN pg_class c ON c.relnamespace=n.oid
 WHERE n.nspname='amhub_admin_operational' AND c.relname='controls'
   AND c.relkind='r' AND n.nspowner=current_user::regrole
   AND c.relowner=current_user::regrole AND current_user=session_user
   AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(n.nspacl, acldefault('n',n.nspowner))) a WHERE a.grantee<>n.nspowner)
   AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(c.relacl, acldefault('r',c.relowner))) a WHERE a.grantee<>c.relowner)
   AND NOT EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attacl IS NOT NULL)
   AND NOT EXISTS (
       SELECT 1 FROM pg_roles r JOIN pg_roles t ON
           (r.oid=t.oid OR pg_has_role(r.oid,t.oid,'MEMBER'))
        WHERE r.oid<>c.relowner AND NOT r.rolsuper
          AND (r.rolcanlogin OR left(r.rolname,3) <> 'pg_')
          AND has_schema_privilege(t.oid,n.oid,'USAGE')
          AND has_table_privilege(t.oid,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
   )
   AND NOT EXISTS (SELECT 1 FROM pg_trigger t WHERE t.tgrelid=c.oid AND NOT t.tgisinternal)
   AND NOT EXISTS (SELECT 1 FROM pg_rewrite r WHERE r.ev_class=c.oid)
)
"""


def _hash(*parts):
    return sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":"),default=str).encode()).hexdigest()


def _actor(state):
    actor = state.get("username")
    if (state.get("role") != "admin_general" or state.get("auth") is not True
            or state.get("logged_in") is not True or not isinstance(actor,str)
            or not actor or len(actor)>200):
        raise PermissionError("Administración autenticada requerida.")
    return actor


def _check_actor(conn, actor):
    rows=conn.execute(text('SELECT role,activo FROM public.usuarios WHERE username=:actor LIMIT 2'),
                      {"actor":actor}).mappings().all()
    if (len(rows)!=1 or rows[0]["role"]!="admin_general" or
        str(rows[0]["activo"]).strip().lower() not in ("sí","si","yes","true","1","activo")):
        raise PermissionError("Administración activa requerida.")


def _check(conn,actor):
    _check_actor(conn,actor)
    if not conn.execute(text(ACL)).scalar_one():
        raise PermissionError("Almacenamiento operativo privado no instalado o no verificable.")


def installation_preflight(engine,*,session):
    """Catalog only; never print credentials nor change grants.
    The managed project's already verified SQL console role is postgres.
    True is a prerequisite, not permission to install.
    """
    actor=_actor(session)
    if engine.dialect.name!="postgresql":
        raise PermissionError("Backend no admitido.")
    with engine.begin() as conn:
        conn.execute(text("SET TRANSACTION READ ONLY"))
        _check_actor(conn,actor)
        return dict(conn.execute(text("""
          SELECT current_user=session_user AND current_user='postgres'
                    AND has_database_privilege(current_user,current_database(),'CREATE') AS owner_matches,
                 EXISTS(SELECT 1 FROM pg_namespace WHERE nspname='amhub_admin_operational') AS schema_exists
        """)).mappings().one())



def _bind(snapshot, *, client, period, tax, plan_id, revision, now):
    allowed={r["cliente"] for r in snapshot["clients"] if isinstance(r.get("cliente"),str)}
    plans=build_acquisition_plan(snapshot,role="admin_general",allowed=allowed,now=now)["plans"]
    selected=[p for p in plans if p["id"]==plan_id and p["revision"]==revision
              and p["id"] and p["revision"] and p["display"]["Cliente"]==client
              and p["display"]["Período"]==period and p["display"]["Impuesto"]==tax
              and p["display"]["Estado tarjeta"].casefold() not in CLOSED
              and p["display"]["Estado plan"]!="Histórico"]
    profiles=[p for p in snapshot["profiles"] if p.get("cliente")==client]
    accounts=[r for r in snapshot["clients"] if r.get("cliente")==client]
    if len(selected)!=1 or len(profiles)!=1 or len(accounts)!=1:
        raise PermissionError("Alcance actual no verificable.")
    # Bind the full profile identity as well as the already scoped plan revision.
    # Never return the source identity, raw fields, or private key to the UI.
    return _hash("admin-control-v1",plan_id),_hash("admin-control-rev-v1",revision,profiles[0],accounts[0])


def _read(conn,scope,revision):
    row=conn.execute(text("""SELECT state,observed FROM amhub_admin_operational.controls
        WHERE scope_id=:scope AND revision=:revision
        ORDER BY observed DESC,event_id DESC LIMIT 1"""),{"scope":scope,"revision":revision}).mappings().first()
    return None if row is None else {"control":STATES[row["state"]],"observado":row["observed"].isoformat()}


def control(engine, *, session, client, period, tax, plan_id, revision, now, approved_state=None,
            confirmed=False, observed=None, expected_binding=None):
    """Single exact current plan, authenticated role, declarative HOLD only.
    This records administrative work, never official evidence or execution.
    No table initialization, positive stage, raw data, or general writer.
    """
    actor=_actor(session)
    if engine.dialect.name!="postgresql" or not isinstance(now,datetime) or now.utcoffset() is None:
        raise PermissionError("Backend o reloj no admitido.")
    if approved_state is not None and (approved_state not in STATES or confirmed is not True
        or not isinstance(observed,datetime) or observed.utcoffset() is None
        or not timedelta(0)<=now-observed<=timedelta(minutes=3)):
        raise PermissionError("Confirmación actual requerida.")
    with engine.begin() as conn:
        conn.execute(text("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE"+(", READ ONLY" if approved_state is None else "")))
        conn.execute(text("SET LOCAL statement_timeout=15000"))
        _check(conn,actor)
        scope,rev=_bind(read_inventory(conn,include_regimes=True),client=client,period=period,tax=tax,
                         plan_id=plan_id,revision=revision,now=now)
        if approved_state is not None:
            if expected_binding != (scope,rev):
                raise PermissionError("La identidad o revisión cambió desde la confirmación.")
            timestamp=observed.astimezone(timezone.utc)
            actor_ref=_hash("admin-control-actor-v1",scope,rev,actor)
            event=_hash("admin-control-event-v1",scope,rev,actor_ref,timestamp.isoformat(),approved_state)
            conn.execute(text("""INSERT INTO amhub_admin_operational.controls
                (event_id,scope_id,revision,actor_ref,observed,state)
                VALUES (:event,:scope,:revision,:actor,:observed,:state)
                ON CONFLICT(event_id) DO NOTHING"""),
                dict(event=event,scope=scope,revision=rev,actor=actor_ref,observed=timestamp,state=approved_state))
        return _read(conn,scope,rev),(scope,rev)
