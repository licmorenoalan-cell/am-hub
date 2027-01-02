"""Encrypted administrative observations; no fiscal evidence or actions.

The provider's two existing broad read-only roles can see ciphertext and
storage metadata, never keys or plaintext. No grants are created for them.
"""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import hmac
import os
import re
import struct
from sqlalchemy import text
from am_hub_fiscal_operational_control import _actor, _check_actor, _bind, STATES
from am_hub_fiscal_upcoming_store import read_inventory

KEY_NAME="AMHUB_OPERATIONAL_CIPHER_KEY"
SCHEMA="amhub_admin_operational_cipher"
VERSION=b"AMHUB-CONTROL-CIPHER-V1"
MAX_ROWS=512
MAX_AGE=timedelta(days=45)
EPOCH=datetime(1970,1,1,tzinfo=timezone.utc)
CODES={"sesion_pausada":1,"fuentes_pendientes":2,"documentos_en_revision":3}
REVERSE={v:k for k,v in CODES.items()}
PAYLOAD=struct.Struct(">BqB32s")
CIPHER_BYTES=PAYLOAD.size+16

# Strict owner-only explicit ACL. The only tolerated *existing implicit*
# ciphertext readers are the two independently identified provider roles,
# and only with the observed non-super, LOGIN/INHERIT/BYPASSRLS/read-all shape.
# Any effective write/create privilege by any ordinary role, or an additional
# effective reader, is rejected. No grant, role, or RLS bypass is created.
ACL = """
SELECT EXISTS (
 SELECT 1 FROM pg_namespace n JOIN pg_class c ON c.relnamespace=n.oid
 WHERE n.nspname='amhub_admin_operational_cipher' AND c.relname='controls'
   AND c.relkind='r' AND c.relrowsecurity AND n.nspowner=current_user::regrole
   AND c.relowner=current_user::regrole AND current_user=session_user
   AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(n.nspacl, acldefault('n',n.nspowner))) a WHERE a.grantee<>n.nspowner)
   AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(c.relacl, acldefault('r',c.relowner))) a WHERE a.grantee<>c.relowner)
   AND NOT EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attacl IS NOT NULL)
   AND NOT EXISTS (
       SELECT 1 FROM pg_roles r JOIN pg_roles t ON
           (r.oid=t.oid OR pg_has_role(r.oid,t.oid,'MEMBER'))
        WHERE r.oid<>c.relowner AND NOT r.rolsuper
          AND (r.rolcanlogin OR left(r.rolname,3)<>'pg_')
          AND (
             has_schema_privilege(t.oid,n.oid,'CREATE')
             OR (has_schema_privilege(t.oid,n.oid,'USAGE') AND
                (has_table_privilege(t.oid,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                 OR CASE WHEN current_setting('server_version_num')::int>=170000
                         THEN has_table_privilege(t.oid,c.oid,'MAINTAIN') ELSE false END
                 OR (has_table_privilege(t.oid,c.oid,'SELECT') AND NOT (
                     r.rolname IN ('supabase_etl_admin','supabase_read_only_user')
                     AND r.rolcanlogin AND r.rolinherit AND r.rolbypassrls
                     AND pg_has_role(r.oid,'pg_read_all_data'::regrole,'USAGE')
                     AND pg_has_role(r.oid,'pg_read_all_data'::regrole,'SET')
                     AND NOT pg_has_role(r.oid,c.relowner,'MEMBER')
                 ))
                ))
          )
   )
   AND NOT EXISTS (SELECT 1 FROM pg_trigger t WHERE t.tgrelid=c.oid AND NOT t.tgisinternal)
   AND NOT EXISTS (SELECT 1 FROM pg_rewrite r WHERE r.ev_class=c.oid)
   AND NOT EXISTS (SELECT 1 FROM pg_policy p WHERE p.polrelid=c.oid)
   AND NOT EXISTS (SELECT 1 FROM pg_proc p WHERE p.pronamespace=n.oid)
)
"""


def parse_key(value):
    # Presence must be explicit; no session, database or demo fallback.
    if not isinstance(value,str) or not re.fullmatch("[0-9a-f]{64}",value):
        raise PermissionError("Clave de control cifrado no configurada.")
    key=bytes.fromhex(value)
    # Reject obvious low-entropy placeholders; only actual random generation
    # by the owner establishes entropy, not this structural test.
    if len(set(key))<16:
        raise PermissionError("Clave de control cifrado no verificable.")
    return key


def configured_key(st):
    raw=os.getenv(KEY_NAME)
    try:
        stored=st.secrets.get(KEY_NAME)
    except Exception:
        stored=None
    if raw is not None and stored is not None and raw!=stored:
        raise PermissionError("Configuración de control cifrado contradictoria.")
    return parse_key(raw if raw is not None else stored)


def _keys(root):
    if not isinstance(root,bytes) or len(root)!=32 or len(set(root))<16:
        raise PermissionError("Clave de control cifrado inválida.")
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    # Independent per-purpose keys with immutable labels; no key is persisted.
    enc=HKDF(algorithm=hashes.SHA256(),length=32,salt=sha256(VERSION).digest(),info=VERSION+b"/aead").derive(root)
    mac=HKDF(algorithm=hashes.SHA256(),length=32,salt=sha256(VERSION).digest(),info=VERSION+b"/index").derive(root)
    return enc,mac


def _tag(mac,domain,*parts):
    body=VERSION+b"\0"+domain+b"\0"+b"".join(struct.pack(">I",len(p))+p for p in parts)
    return hmac.digest(mac,body,"sha256")


def _micros(t):
    if not isinstance(t,datetime) or t.utcoffset() is None:
        raise PermissionError("Reloj no verificable.")
    d=t.astimezone(timezone.utc)-EPOCH
    return (d.days*86400+d.seconds)*1000000+d.microseconds


def _payload(mac,lookup,actor,state,observed):
    actor_tag=_tag(mac,b"actor",lookup,actor.encode("utf-8"))
    return PAYLOAD.pack(1,_micros(observed),CODES[state],actor_tag)


def _encode(enc,mac,lookup,payload):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    event=_tag(mac,b"event",lookup,payload)
    nonce=os.urandom(12)
    encrypted=AESGCM(enc).encrypt(nonce,payload,VERSION+lookup+event)
    return event,nonce,encrypted


def _decode(enc,mac,lookup,row,now):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    event,nonce,encrypted=[bytes(row[k]) for k in ("event_id","nonce","ciphertext")]
    if len(event)!=32 or len(nonce)!=12 or len(encrypted)!=CIPHER_BYTES:
        raise PermissionError("Control cifrado no verificable.")
    try:
        p=AESGCM(enc).decrypt(nonce,encrypted,VERSION+lookup+event)
        if not hmac.compare_digest(event,_tag(mac,b"event",lookup,p)):
            raise ValueError("event")
        version,micros,code,actor_tag=PAYLOAD.unpack(p)
        timestamp=EPOCH+timedelta(microseconds=micros)
        if version!=1 or code not in REVERSE or timestamp>now.astimezone(timezone.utc):
            raise ValueError("scope")
    except Exception:
        raise PermissionError("Control cifrado no verificable.") from None
    return timestamp,STATES[REVERSE[code]],event


def _verify_key_tag(conn,mac):
    expected=_tag(mac,b"key-epoch")
    tags=conn.execute(text("SELECT DISTINCT key_tag FROM amhub_admin_operational_cipher.controls LIMIT 2")).scalars().all()
    if any(not hmac.compare_digest(expected,bytes(t)) for t in tags):
        raise PermissionError("Clave de controles existente no coincide; no se inició otro historial.")
    return expected


def _read(conn,enc,mac,lookup,now):
    rows=conn.execute(text("""SELECT event_id,nonce,ciphertext FROM amhub_admin_operational_cipher.controls
        WHERE lookup=:lookup LIMIT 513"""),{"lookup":lookup}).mappings().all()
    if len(rows)>MAX_ROWS:
        raise PermissionError("Controles históricos requieren revisión; no se truncaron.")
    opened=[_decode(enc,mac,lookup,r,now) for r in rows]
    if not opened:
        return None,len(rows)
    stamp,state,_=max(opened,key=lambda x:(x[0],x[2]))
    if now.astimezone(timezone.utc)-stamp>MAX_AGE:
        return None,len(rows)
    return {"control":state,"observado":stamp.isoformat()},len(rows)


def installation_preflight(engine,*,session,root):
    _keys(root);actor=_actor(session)
    if engine.dialect.name!="postgresql":
        raise PermissionError("Backend no admitido.")
    with engine.begin() as conn:
        conn.execute(text("SET TRANSACTION READ ONLY"))
        _check_actor(conn,actor)
        return dict(conn.execute(text("""
          SELECT current_user=session_user AND current_user='postgres'
                    AND has_database_privilege(current_user,current_database(),'CREATE') AS owner_matches,
                 EXISTS(SELECT 1 FROM pg_namespace WHERE nspname='amhub_admin_operational_cipher') AS schema_exists
        """)).mappings().one())


def control(engine,*,session,root,client,period,tax,plan_id,revision,now,approved_state=None,
            confirmed=False,observed=None,expected_binding=None):
    actor=_actor(session)
    enc,mac=_keys(root)
    if engine.dialect.name!="postgresql" or not isinstance(now,datetime) or now.utcoffset() is None:
        raise PermissionError("Backend o reloj no admitido.")
    if approved_state is not None and (approved_state not in CODES or confirmed is not True
        or not isinstance(observed,datetime) or observed.utcoffset() is None
        or not timedelta(0)<=now-observed<=timedelta(minutes=3)):
        raise PermissionError("Confirmación actual requerida.")
    with engine.begin() as conn:
        conn.execute(text("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE"+(", READ ONLY" if approved_state is None else "")))
        conn.execute(text("SET LOCAL statement_timeout=15000"))
        _check_actor(conn,actor)
        if not conn.execute(text(ACL)).scalar_one():
            raise PermissionError("Almacenamiento cifrado no instalado o no verificable.")
        key_tag=_verify_key_tag(conn,mac)
        scope,rev=_bind(read_inventory(conn,include_regimes=True),client=client,period=period,tax=tax,
                        plan_id=plan_id,revision=revision,now=now)
        lookup=_tag(mac,b"lookup",scope.encode("ascii"),rev.encode("ascii"))
        binding=(scope,rev,lookup.hex())
        result,n=_read(conn,enc,mac,lookup,now)
        if approved_state is not None:
            if expected_binding!=binding:
                raise PermissionError("La identidad o revisión cambió desde la confirmación.")
            payload=_payload(mac,lookup,actor,approved_state,observed)
            event,nonce,cipher=_encode(enc,mac,lookup,payload)
            # Existing identical event remains idempotent. At cap, HOLD
            # unless exactly this event already exists; never truncate.
            if n>=MAX_ROWS and not conn.execute(text(
                  "SELECT EXISTS(SELECT 1 FROM amhub_admin_operational_cipher.controls WHERE event_id=:event AND lookup=:lookup)"),
                  {"event":event,"lookup":lookup}).scalar_one():
                raise PermissionError("Límite de controles; revisión requerida.")
            conn.execute(text("""INSERT INTO amhub_admin_operational_cipher.controls
                (event_id,key_tag,lookup,nonce,ciphertext)
                VALUES (:event,:key_tag,:lookup,:nonce,:cipher)
                ON CONFLICT(event_id) DO NOTHING"""),
                dict(event=event,key_tag=key_tag,lookup=lookup,nonce=nonce,cipher=cipher))
            # The confirmed event must exist under the selected scoped lookup.
            written=conn.execute(text("""SELECT event_id,nonce,ciphertext FROM amhub_admin_operational_cipher.controls
                WHERE event_id=:event AND lookup=:lookup"""),{"event":event,"lookup":lookup}).mappings().one_or_none()
            if written is None:
                raise PermissionError("Control no verificable.")
            _decode(enc,mac,lookup,written,now)
            result,_=_read(conn,enc,mac,lookup,now)
        return result,binding
