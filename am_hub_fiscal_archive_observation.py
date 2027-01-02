"""One-case read-only archive observation. No source authority or fiscal stage."""
from base64 import b64decode
from calendar import monthrange
from datetime import date, datetime
from hashlib import sha256
import re
from sqlalchemy import text

from am_hub_fiscal import id_periodo_fiscal
from am_hub_fiscal_acquisition_queue import build_acquisition_plan
from am_hub_fiscal_iva_accepted_book_replay import LIMIT, fresh_cols
from am_hub_fiscal_iva_xlsx_guard import inspect_xlsx_envelope
from am_hub_fiscal_mc_capture_review import _workbook
from am_hub_fiscal_onboarding import validate_cuit
from am_hub_fiscal_progress import _build_board, verified_stage_card_key
from am_hub_fiscal_stage_key import ART

ROUTE=("IVA","MENSUAL","NACIONAL")
CATEGORIES={"comprobantes_emitidos":"ventas","comprobantes_recibidos":"compras"}
HEX=re.compile(r"[0-9a-f]{64}\Z")

def _hold(reason):
    return {"status":"HOLD","reason":reason,"documentos":[],
            "source_authority_verified":False,"coverage_verified":False,
            "calculation":"HOLD","external_actions":0,"stage_written":False}

def _inspect(raw, *, owner, side, period):
    # The archive has no observed query/manifest. The file title contains
    # owner only; its rows may establish their own dates, NOT query coverage.
    start=date.fromisoformat(period+"-01")
    end=start.replace(day=monthrange(start.year,start.month)[1])
    cols=fresh_cols(side)
    n=inspect_xlsx_envelope(raw,width=len(cols),max_rows=20002,max_bytes=LIMIT,
        max_unpacked=25*LIMIT,allow_missing_dimension=True,
        allowed_merge=f"A1:{'AD' if side=='compras' else 'AB'}1",
        allow_missing_merge=True)
    if n<=2:
        # No dated rows: cannot establish requested period from title alone.
        raise ValueError("period_unverified")
    facts=_workbook(raw,owner=owner,side=side,start=start,through=end,count=n-2)
    # Keep only nonidentifying counts; never amount, document ID or raw bytes.
    return {"Lado":side,"Estado":"Original archivado · filas documentales verificadas",
            "Filas":facts["row_count"],"Alias sin validar":facts["owner_alias_unverified"],
            "Receptor anónimo sin verificar":facts["anonymous_receiver_unverified"],
            "Tipo documental sin verificar":facts["unknown_document_type"],
            "Cobertura":"No verificada (sin consulta original)"}

def _load_snapshot(conn, client):
    # Reuse existing alias-matching predicates; read only this account's row
    # bodies. Global boolean collision checks preserve the same safeguards
    # as full-inventory agenda without reading other clients' information.
    from am_hub_onboarding_access import _patterns, _match
    params=dict(_patterns([client]),client=client)
    for table in ("clientes","fiscal_clientes","tareas"):
        if conn.execute(text(
            f'SELECT EXISTS(SELECT 1 FROM public."{table}" WHERE '
            f'"cliente" IS DISTINCT FROM :client AND {_match("cliente")})'),params).scalar_one():
            raise ValueError("scope_alias")
    def rows(query):
        return [dict(r) for r in conn.execute(text(query),params).mappings()]
    clients=rows('SELECT cliente,estado FROM public.clientes WHERE cliente=:client')
    profiles=rows('SELECT id,cliente,cuit,condicion_iva,iibb_regimen,iibb_jurisdiccion FROM public.fiscal_clientes WHERE cliente=:client')
    if len(clients)!=1 or len(profiles)!=1:
        raise ValueError("scope_identity")
    owner=validate_cuit(profiles[0]["cuit"])
    args=dict(params,owner=owner,profile=profiles[0]["id"],
              whitespace="".join(chr(i) for i in range(0x110000) if chr(i).isspace()))
    if conn.execute(text("""
        SELECT EXISTS(SELECT 1 FROM public.fiscal_clientes
        WHERE cliente IS DISTINCT FROM :client AND
        (id=:profile OR replace(btrim(coalesce(cuit::text,''),:whitespace),'-','')=:owner))
        """),args).scalar_one():
        raise ValueError("scope_collision")
    if conn.execute(text("""
        SELECT EXISTS(SELECT 1 FROM public.tareas own
        JOIN public.tareas other ON (other.id=own.id OR
        (own.serie_id IS NOT NULL AND own.serie_id<>'' AND other.serie_id=own.serie_id))
        WHERE own.cliente=:client AND other.cliente IS DISTINCT FROM :client)
        """),params).scalar_one():
        raise ValueError("card_collision")
    tasks=rows('SELECT id,cliente,estado,recurrente,serie_id,frecuencia,intervalo,ocurrencia,fecha_limite,id_externo,tarea,categoria,descripcion FROM public.tareas WHERE cliente=:client')
    return {"clients":clients,"profiles":profiles,"tasks":tasks}

def observe_archived_native(engine, *, role, allowed, client, period, plan_id, revision, now, calendar=None):
    """Exact one-case admin observation of already uploaded private XLSX only.

    Selection is from a current server-generated plan ID/revision, not an
    externally supplied query, file ID, path, credential or authorization.
    The existing app engine remains server-side; no uploads/writes/cache.
    """
    if role!="admin_general" or client not in allowed:
        raise PermissionError("Control reservado a administración general.")
    if (type(client) is not str or not client or client.strip()!=client
        or type(period) is not str or not re.fullmatch(r"20\d{2}-(0[1-9]|1[0-2])",period)
        or not all(type(x) is str and HEX.fullmatch(x) for x in (plan_id,revision))
        or not isinstance(now,datetime) or now.utcoffset() is None):
        return _hold("Selección no verificable")
    if period >= now.astimezone(ART).strftime("%Y-%m"):
        return _hold("Mes no cerrado")
    try:
        if engine.dialect.name!="postgresql":return _hold("Base compartida no disponible")
        with engine.connect() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            conn.execute(text("SET LOCAL statement_timeout = 15000"))
            # RLS-hidden rows cause an error, never a falsely complete empty inventory.
            conn.execute(text("SET LOCAL row_security = off"))
            snap=_load_snapshot(conn,client)
            plans=build_acquisition_plan(snap,role=role,allowed={client},now=now,calendar=calendar)
            matches=[p for p in plans["plans"] if p["id"]==plan_id and p["revision"]==revision
                     and p["display"]["Cliente"]==client and p["display"]["Período"]==period
                     and p["display"]["Impuesto"]=="IVA"]
            if len(matches)!=1:return _hold("Plan modificado o no verificable")
            _,_,contexts=_build_board(snap,role=role,allowed={client},now=now)
            selected=[(card,cuit,pid) for name,route,per,card,meta,cuit,pid,unresolved,_ in contexts
                      if name==client and route==ROUTE and per==period and not unresolved]
            if len(selected)!=1:return _hold("Identidad o tarjeta no verificable")
            card,owner,pid=selected[0]
            if validate_cuit(owner)!=owner:return _hold("Identidad no verificable")
            verified_stage_card_key(snap,role=role,allowed=allowed,client=client,profile_id=pid,
                card_id=card["id"],tax=ROUTE[0],obligation=ROUTE[1],jurisdiction=ROUTE[2],period=period)
            period_id=id_periodo_fiscal(client,period)
            args={"client":client,"period":period,"pid":period_id}
            # Period ID is casefold-derived; collision or orphan row HOLD.
            if conn.execute(text("""SELECT EXISTS(SELECT 1 FROM public.fiscal_periodos
                WHERE (id=:pid AND (cliente IS DISTINCT FROM :client OR periodo IS DISTINCT FROM :period))
                OR (cliente=:client AND periodo=:period AND id IS DISTINCT FROM :pid))"""),args).scalar_one():
                return _hold("Expediente del período contradictorio")
            count=conn.execute(text("""SELECT count(*) FROM public.fiscal_periodos
                WHERE id=:pid AND cliente=:client AND periodo=:period"""),args).scalar_one()
            if count!=1:return _hold("Expediente del período no verificado")
            bad=conn.execute(text('''SELECT EXISTS(SELECT 1 FROM public.fiscal_archivos
                 WHERE (periodo_id=:pid AND (cliente IS DISTINCT FROM :client OR periodo IS DISTINCT FROM :period))
                 OR (cliente=:client AND periodo=:period AND periodo_id IS DISTINCT FROM :pid))'''),args).scalar_one()
            if bad:return _hold("Asociación de expediente contradictoria")
            # Only two specifically classified native Excel archives; no names,
            # contents or summaries from other document types are selected.
            metas=list(conn.execute(text('''SELECT id,categoria,familia,tamano,sha256,visible_cliente,
                 octet_length(contenido_base64) AS encoded_size,
                 lower(right(coalesce(nombre,''),5))='.xlsx' AS xlsx
                 FROM public.fiscal_archivos
                 WHERE cliente=:client AND periodo=:period AND periodo_id=:pid
                 AND categoria IN ('comprobantes_emitidos','comprobantes_recibidos')
                 ORDER BY id LIMIT 5'''),args).mappings())
            if len(metas)>=5:return _hold("Varios originales archivados; revisión individual requerida")
            documents=[]
            for category,side in CATEGORIES.items():
                got=[r for r in metas if r["categoria"]==category]
                if len(got)!=1:
                    documents.append({"Lado":side,"Estado":"No verificado" if not got else "Varios archivos; conciliar"})
                    continue
                r=got[0]
                try:
                    size=int(r["tamano"])
                    if not (str(size)==str(r["tamano"]) and 0<size<=LIMIT and
                            r["xlsx"] is True and r["familia"]==category and r["visible_cliente"]=="No"
                            and type(r["sha256"]) is str and HEX.fullmatch(r["sha256"])
                            and r["encoded_size"]==4*((size+2)//3)):
                        raise ValueError()
                    # Duplicate row/id even elsewhere => no read; only boolean/global count.
                    id_args={**args,"id":r["id"],"category":category,"sha":r["sha256"]}
                    if conn.execute(text('SELECT count(*) FROM public.fiscal_archivos WHERE id=:id'),id_args).scalar_one()!=1:
                        raise ValueError()
                    encoded=conn.execute(text('''SELECT contenido_base64 FROM public.fiscal_archivos
                         WHERE id=:id AND cliente=:client AND periodo=:period AND periodo_id=:pid
                         AND categoria=:category AND sha256=:sha AND visible_cliente='No' '''),
                         id_args).scalar_one()
                    if type(encoded)is not str:raise ValueError()
                    raw=b64decode(encoded,validate=True)
                    if len(raw)!=size or sha256(raw).hexdigest()!=r["sha256"]:raise ValueError()
                    documents.append(_inspect(raw,owner=owner,side=side,period=period))
                except (ValueError,TypeError,KeyError,OverflowError):
                    documents.append({"Lado":side,"Estado":"Archivo no verificable"})
            return {**_hold("Falta verificar consulta oficial, deducciones, SCT y estado de presentación"),
                    "status":"Revisión documental archivada","documentos":documents}
    except Exception:
        return _hold("Archivo o alcance no verificable")
