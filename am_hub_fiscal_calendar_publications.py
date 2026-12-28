"""Offline versioned official calendar compiler and pending-card review.

No dates inferred from arithmetic, recurrence or holidays. A captured official
publication must be independently reviewed; source URL and content pin are
consistency checks, not issuer authentication or legal advice. This module
has no web, database, scheduler, filesystem writer or fiscal operation.
"""
from collections import Counter
from copy import deepcopy
from datetime import date
from hashlib import sha256
import json
import re
from urllib.parse import urlparse

from am_hub_fiscal_intake import read_unique_json
from am_hub_tax_calendar import apply_resolution,metadata,resolve,shift_period,valid_entry
from am_hub_fiscal_onboarding import validate_cuit

FORMAT="AMHUB-FISCAL-CALENDAR-PUBLICATION-1"
MAX_PUBLICATION=1_000_000
MAX_EVIDENCE=20_000_000
DIGITS=set(range(10))
ROUTES={
    ("IVA","MENSUAL","NACIONAL"):("iva_ri","monthly"),
    ("AUTONOMOS","MENSUAL","NACIONAL"):("autonomos_general","monthly"),
    ("MONOTRIBUTO","MENSUAL","NACIONAL"):("monotributo_general","monthly"),
    ("MONOTRIBUTO","RECATEGORIZACION","NACIONAL"):("monotributo_general","semester"),
    ("GANANCIAS","ANTICIPO_PH","NACIONAL"):("ganancias_personas_humanas","monthly"),
    ("IIBB","CM03","COMARB"):("convenio_multilateral","monthly"),
    ("IIBB","CM05","COMARB"):("convenio_multilateral_anual","annual"),
    ("IIBB","MENSUAL","BUENOS AIRES"):("local_general","monthly"),
    ("IIBB","MENSUAL","CABA"):("local_general","monthly"),
}
ORDINARY_MONTHLY={r for r,(regime,cadence) in ROUTES.items() if cadence=="monthly" and r[1]!="ANTICIPO_PH"}
SOURCES={
    "arca_agenda":dict(url="https://seti.afip.gob.ar/av/seleccionVencimientos.do",
                       hosts={"seti.afip.gob.ar","seti.arca.gob.ar"},
                       routes={r for r in ROUTES if r[2]=="NACIONAL"},
                       cadence="monthly_and_publication_revision"),
    "arca_normativa":dict(url="https://biblioteca.arca.gob.ar/",
                          hosts={"biblioteca.arca.gob.ar","biblioteca.afip.gob.ar"},
                          routes={r for r in ROUTES if r[2]=="NACIONAL"},
                          cadence="annual_and_publication_revision"),
    "comarb":dict(url="https://www.ca.gob.ar/resoluciones-comarb",
                  hosts={"www.ca.gob.ar","ca.gob.ar"},
                  routes={r for r in ROUTES if r[2]=="COMARB"},
                  cadence="annual_and_monthly_exception_review"),
    "arba":dict(url="https://web.arba.gov.ar/vencimientos-contribuyentes-locales",
                hosts={"web.arba.gov.ar","www.arba.gov.ar","arba.gov.ar"},
                routes={r for r in ROUTES if r[2]=="BUENOS AIRES"},
                cadence="annual_and_monthly_exception_review"),
    "agip":dict(url="https://www.agip.gob.ar/vencimientos/",
                hosts={"www.agip.gob.ar","agip.gob.ar","documentosboletinoficial.buenosaires.gob.ar"},
                routes={r for r in ROUTES if r[2]=="CABA"},
                cadence="annual_and_monthly_exception_review"),
}
FIELDS=("impuesto","obligacion","jurisdiccion")
BASE_FIELDS=set(FIELDS)|{"periodo","terminaciones","vencimiento","fuente","norma","verificado","verificado_el"}
OPTIONAL={"observaciones","evidence_type","evalwindow","semester_end","reemplaza","fuente_guia",
          "regimen","publication_id","publication_sha256","evidence_sha256","published_on","source_id"}


class CalendarHold(ValueError):
    pass


def _need(ok,reason):
    if not ok:raise CalendarHold(reason)


def _json(obj):return json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()
def _pin(obj):return sha256(_json(obj)).hexdigest()
def _sha(x):return type(x) is str and re.fullmatch(r"[0-9a-f]{64}",x) is not None


def _day(value):
    _need(type(value) is str and re.fullmatch(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}",value) is not None,"invalid_date")
    try:parsed=date.fromisoformat(value)
    except ValueError:raise CalendarHold("invalid_date") from None
    _need(parsed.isoformat()==value,"invalid_date")
    return parsed


def _route(row):
    r=tuple(row.get(k) for k in FIELDS);_need(r in ROUTES,"unsupported_exact_regime")
    return r


def _period(value,route):
    shape={"monthly":r"20[0-9]{2}-(?:0[1-9]|1[0-2])","semester":r"20[0-9]{2}-H[12]","annual":r"20[0-9]{2}"}[ROUTES[route][1]]
    _need(type(value) is str and re.fullmatch(shape,value) is not None,"invalid_period_for_route")
    return value


def _digits(values):
    _need(type(values) is list and 0<len(values)<=10 and all(type(d) is int and d in DIGITS for d in values)
          and len(set(values))==len(values),"invalid_or_repeated_terminations")
    return values


def _source(url,route,source_id=None):
    _need(type(url) is str and 0<len(url)<=1500,"invalid_official_source")
    u=urlparse(url)
    _need(u.scheme=="https" and not u.username and not u.password and u.port in (None,443) and bool(u.path),"invalid_official_source")
    allowed=[s for s,v in SOURCES.items() if u.hostname in v["hosts"] and route in v["routes"]]
    _need(bool(allowed) and (source_id is None or source_id in allowed),"official_source_route_mismatch")


def _entry(row):
    _need(type(row) is dict and BASE_FIELDS<=set(row)<=BASE_FIELDS|OPTIONAL,"invalid_catalog_entry")
    route=_route(row);period=_period(row["periodo"],route);digits=_digits(row["terminaciones"])
    _need(valid_entry(row) and row["verificado"] is True and bool(row["norma"]),"unverified_catalog_entry")
    _day(row["vencimiento"]);_day(row["verificado_el"])
    _source(row["fuente"],route,row.get("source_id"))
    if "regimen" in row:_need(row["regimen"]==ROUTES[route][0],"regime_conflict")
    body={k:deepcopy(v) for k,v in row.items() if k!="terminaciones"}
    return route,period,digits,body


def _expand(catalog):
    _need(type(catalog) is list and len(catalog)<=20000,"invalid_catalog")
    result={}
    for row in catalog:
        route,period,digits,body=_entry(row)
        for d in digits:
            key=(*route,period,d)
            _need(key not in result,"ambiguous_base_catalog")
            result[key]=body
    return result


def _revision(body,digit):
    return _pin(dict(body,terminaciones=[digit]))


def entry_revision(row,digit):
    """Exact old digit-slot pin for explicitly superseding a date."""
    _,_,digits,body=_entry(row);_need(digit in digits,"missing_digit")
    return _revision(body,digit)


def _pack(rows):
    groups={}
    for key,body in rows.items():
        ident=_pin(body)
        if ident not in groups:groups[ident]=dict(deepcopy(body),terminaciones=[])
        groups[ident]["terminaciones"].append(key[-1])
    return [dict(r,terminaciones=sorted(r["terminaciones"])) for r in groups.values()]


def compile_publications(catalog,packets,*,as_of):
    """Rebuild candidate from a baseline plus ordered (manifest_bytes,evidence_bytes).

    Exact repeats are idempotent. A changed existing digit-slot requires a
    reviewed revision packet with the exact previous pin; earlier and later
    official dates both supported. Absent slots never delete existing dates.
    All returned rows remain subject to independent official source review.
    """
    out=dict(mode="CALENDAR_PUBLICATIONS_REVIEW_ONLY",disposition="HOLD",external_actions=0,
             writers_enabled=False,source_authority_verified=False)
    try:
        _need(type(as_of) is date and type(packets) in (list,tuple) and len(packets)<=2000,"invalid_publication_input")
        rows=_expand(catalog);base_pin=_pin(catalog)
        seen={};proofs=set();journal=[];last_published=None;duplicates=0
        for packet in packets:
            _need(type(packet) in (tuple,list) and len(packet)==2,"publication_packet_shape")
            raw,evidence=packet
            _need(type(raw) is bytes and 0<len(raw)<=MAX_PUBLICATION
                  and type(evidence) is bytes and 0<len(evidence)<=MAX_EVIDENCE,"publication_size")
            payload=read_unique_json(raw)
            _need(type(payload) is dict and set(payload)=={"format","source_id","publication_id","kind","url",
                    "norma","published_on","reviewed_on","evidence_sha256","entries"} and payload["format"]==FORMAT,
                    "publication_schema")
            sid,pid=payload["source_id"],payload["publication_id"]
            _need(sid in SOURCES and type(pid) is str and re.fullmatch(r"[A-Za-z0-9_.:-]{1,120}",pid) is not None,
                  "publication_identity")
            proof=sha256(evidence).hexdigest();_need(payload["evidence_sha256"]==proof,"publication_evidence_pin_mismatch")
            version=_pin(payload);identity=(sid,pid)
            if identity in seen:
                _need(seen[identity]==version,"publication_id_conflict")
                duplicates+=1
                continue
            _need(proof not in proofs,"publication_evidence_reused")
            published=_day(payload["published_on"]);reviewed=_day(payload["reviewed_on"])
            _need(published<=reviewed<=as_of and (last_published is None or published>=last_published),
                  "publication_date_order")
            kind=payload["kind"]
            _need(kind in ("annual","monthly","revision") and type(payload["norma"]) is str
                  and 0<len(payload["norma"])<=1000,"publication_kind_or_norm")
            items=payload["entries"]
            _need(type(items) is list and 0<len(items)<=2000,"publication_entries")
            active_same_id=[v for v in rows.values() if (v.get("source_id"),v.get("publication_id"))==identity]
            _need(all(v.get("publication_sha256")==version and v.get("evidence_sha256")==proof
                      for v in active_same_id),"active_publication_id_conflict")
            changed=[];packet_slots=set();replayed=0
            for item in items:
                _need(type(item) is dict and set(item)==set(FIELDS)|{"regimen","periodo","terminaciones","vencimiento","replaces"},"publication_entry")
                route=_route(item);period=_period(item["periodo"],route);digits=_digits(item["terminaciones"])
                _need(route in SOURCES[sid]["routes"] and item["regimen"]==ROUTES[route][0],"publication_route_or_regime_conflict")
                _source(payload["url"],route,sid);new_date=_day(item["vencimiento"])
                # No guessed holiday/recurrence adjustment; dates can move
                # earlier or later only through an explicitly reviewed revision.
                replaced=item["replaces"]
                _need(type(replaced) is dict and (set(replaced)=={str(d) for d in digits} if kind=="revision" else not replaced),
                      "revision_previous_pin_required")
                body={**{k:item[k] for k in FIELDS},"periodo":period,"regimen":item["regimen"],
                      "vencimiento":item["vencimiento"],"fuente":payload["url"],"norma":payload["norma"],
                      "verificado":True,"verificado_el":payload["reviewed_on"],"source_id":sid,
                      "publication_id":pid,"publication_sha256":version,"evidence_sha256":proof,"published_on":payload["published_on"]}
                for digit in digits:
                    key=(*route,period,digit)
                    _need(key not in packet_slots,"duplicate_publication_slot");packet_slots.add(key)
                    current=rows.get(key)
                    if kind=="revision":
                        if current is not None and current==body:
                            replayed+=1
                            continue
                        _need(current is not None and _sha(replaced[str(digit)]) and _revision(current,digit)==replaced[str(digit)],
                              "revision_previous_pin_conflict")
                        if current.get("published_on"):
                            _need(published>=_day(current["published_on"]),"revision_older_than_active_publication")
                        old_date=_day(current["vencimiento"])
                        # Preserve specific prior date evidence in the journal.
                        changed.append(dict(key=list(key),old_revision=_revision(current,digit),new_revision=_revision(body,digit),
                                      old_date=current["vencimiento"],new_date=item["vencimiento"],
                                      direction="later" if new_date>old_date else "earlier" if new_date<old_date else "same_date"))
                    elif current is not None:
                        # Official coverage may repeat an identical date.
                        # Preserve the established source; do not supersede it
                        # without an explicit prior revision.
                        _need(current["vencimiento"]==item["vencimiento"],"conflict_requires_explicit_revision")
                        continue
                    else:
                        changed.append(dict(key=list(key),old_revision=None,new_revision=_revision(body,digit),
                                            old_date=None,new_date=item["vencimiento"],direction="new"))
                    rows[key]=body
            seen[identity]=version;proofs.add(proof);last_published=published
            if replayed:
                _need(replayed==len(packet_slots) and not changed,"partial_publication_replay")
                duplicates+=1
                continue
            journal.append(dict(source_id=sid,publication_id=pid,publication_sha256=version,evidence_sha256=proof,
                                published_on=payload["published_on"],reviewed_on=payload["reviewed_on"],kind=kind,
                                changes=changed))
        candidate=_pack(rows) if any(j["changes"] for j in journal) else deepcopy(catalog)
        _need(len(_expand(candidate))>=len(_expand(catalog)),"lost_existing_deadline")
        return dict(out,disposition="reviewed_catalog_candidate_only",base_sha256=base_pin,
                    candidate_sha256=_pin(candidate),catalog=candidate,journal=journal,
                    duplicate_publications_ignored=duplicates,digit_slots=len(rows))
    except CalendarHold as e:return dict(out,reason=str(e))
    except Exception:return dict(out,reason="publication_or_catalog_unverified")


def watch_publication_coverage(catalog,*,as_of,horizon_months=12):
    """Public refresh requirements; no due-date arithmetic or live scheduler."""
    try:
        _need(type(as_of) is date and type(horizon_months) is int and 1<=horizon_months<=18,"watch_scope")
        rows=_expand(catalog)
        months=[shift_period(as_of.strftime("%Y-%m"),i) for i in range(horizon_months+1)]
        routes=[]
        for route in sorted(ORDINARY_MONTHLY):
            missing=[]
            for p in months:
                absent=sorted(d for d in DIGITS if (*route,p,d) not in rows)
                if absent:missing.append(dict(period=p,unknown_terminations=absent))
            routes.append(dict(route=route,regimen=ROUTES[route][0],
                          sources=[s for s,v in SOURCES.items() if route in v["routes"]],
                          missing_official_slots=missing))
        sources=[dict(source_id=k,url=v["url"],cadence=v["cadence"],check_even_when_covered=True)
                 for k,v in SOURCES.items()]
        special=[dict(route=r,regimen=ROUTES[r][0],
                      published_periods=sorted({k[3] for k in rows if k[:3]==r}),
                      future_dates="unknown_until_exact_source_published",client_enrollment="explicit_only")
                 for r in sorted(set(ROUTES)-ORDINARY_MONTHLY)]
        return dict(mode="public_source_watch_plan_only",as_of=as_of.isoformat(),sources=sources,routes=routes,
                    special=special,external_actions=0,scheduler_installed=False)
    except Exception:return dict(mode="HOLD",reason="catalog_watch_unverified",external_actions=0)


def preview_pending_calendar_changes(cards,profiles,old_catalog,new_catalog,*,include_private_patches=False):
    """Pure pending-only before/after projection; no persistence or activation."""
    out=dict(mode="pending_calendar_review_only",external_actions=0,writers_enabled=False)
    try:
        _need(type(cards) is list and type(profiles) is list and type(include_private_patches) is bool,"projection_scope")
        old_slots=_expand(old_catalog);new_slots=_expand(new_catalog)
        _need(set(old_slots)<=set(new_slots),"catalog_slot_removed")
        ids=Counter(r.get("id") for r in cards if type(r) is dict)
        fiscal_keys=Counter()
        for r in cards:
            if type(r) is not dict:continue
            m=metadata(r);client=r.get("cliente")
            if type(client) is str and client.strip() and all(type(m.get(k)) is str for k in FIELDS+("periodo",)):
                fiscal_keys[(client.strip().casefold(),*(m[k] for k in FIELDS),m["periodo"])]+=1
        # Prevent normalized aliases or duplicate profile from supplying dates.
        counts=Counter();patches=[]
        for row in cards:
            if type(row) is not dict or row.get("estado")!="Pendiente":
                counts["not_pending_untouched"]+=1;continue
            m=metadata(row);route=tuple(m.get(k) for k in FIELDS);period=m.get("periodo")
            if route not in ROUTES or not period or m.get("modo_fecha"):
                counts["explicit_scope_not_verified"]+=1;continue
            try:_period(period,route)
            except CalendarHold:counts["explicit_scope_not_verified"]+=1;continue
            ident=row.get("id");client=row.get("cliente")
            if (type(ident) is not str or not ident or ids[ident]!=1 or type(client) is not str or not client
                 or fiscal_keys[(client.strip().casefold(),*route,period)]!=1):
                counts["ambiguous_card"]+=1;continue
            # Do not infer enrollment, route or fiscal period from text.
            exact_profiles=[p for p in profiles if p.get("cliente")==client]
            aliases=[p for p in profiles if str(p.get("cliente","")).strip().casefold()==client.strip().casefold()
                     and p.get("cliente")!=client]
            if len(exact_profiles)!=1 or aliases:
                counts["profile_unverified"]+=1;continue
            try:
                p=exact_profiles[0];owner=validate_cuit(p.get("cuit"))
                if owner!=p.get("cuit") or not p.get("id") or sum(x.get("id")==p["id"] for x in profiles)!=1:
                    raise ValueError()
            except (ValueError,TypeError):
                counts["profile_unverified"]+=1;continue
            old=resolve(row,exact_profiles,old_catalog);new=resolve(row,exact_profiles,new_catalog)
            if old["motivo"] and not old["motivo"].startswith("Calendario oficial no disponible"):
                counts["existing_scope_unverified"]+=1;continue
            if new["motivo"] and not new["motivo"].startswith("Calendario oficial no disponible"):
                counts["new_scope_unverified"]+=1;continue
            if not old["fecha"] and not new["fecha"] and row.get("fecha_limite"):
                counts["legacy_date_unverified"]+=1;continue
            if old==new and row.get("fecha_limite")==new["fecha"] and m.get("estado")==new["contexto"]["estado"]:
                counts["unchanged"]+=1;continue
            candidate=apply_resolution(row,new,preserve_legacy_date=False)
            fields=("fecha_limite","id_externo","comentarios")
            before={k:row.get(k,"") for k in fields};after={k:candidate.get(k,"") for k in fields}
            if before==after:counts["unchanged"]+=1;continue
            # Never change non-calendar fields or state. Private patch is
            # preview only and must be separately revalidated before any write.
            _need(all(candidate.get(k)==v for k,v in row.items() if k not in fields),"noncalendar_mutation")
            patches.append(dict(card=ident,expected_state="Pendiente",before=before,after=after,
                                old_catalog_sha256=_pin(old_catalog),new_catalog_sha256=_pin(new_catalog)))
            counts["pending_unknown_date" if not new["fecha"] else "pending_date_review"]+=1
        result=dict(out,disposition="private_patch_preview_only",counts=dict(counts),suggested_count=len(patches))
        if include_private_patches:result["private_patches"]=patches
        return result
    except CalendarHold as e:return dict(out,disposition="HOLD",reason=str(e))
    except Exception:return dict(out,disposition="HOLD",reason="projection_unverified")
