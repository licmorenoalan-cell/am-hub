"""Plan selected fiscal cards from a private projection; no scheduler or portal I/O."""
from datetime import datetime
from hashlib import sha256
import json

from am_hub_fiscal_card_schedule import TZ, preview_existing_scope


def agenda_revision(row):
    """Fingerprint pins catalog date and source; not an authorization signature."""
    keys = ("card","tax","jurisdiction","period","legal_due","legal_source")
    return sha256(json.dumps([row[k] for k in keys],ensure_ascii=False,separators=(",",":")).encode()).hexdigest()


def review_agenda(projection, *, at, calendar=None, mapper=preview_existing_scope):
    if not isinstance(at, datetime) or at.utcoffset() is None:
        raise ValueError("El corte requiere zona horaria.")
    if not isinstance(projection, dict) or set(projection) != {"clients","profiles","cards","enrolled"}:
        raise ValueError("Proyección fiscal no admitida.")
    if not all(isinstance(projection[k],list) for k in projection):
        raise ValueError("Proyección fiscal no admitida.")
    day = at.astimezone(TZ).date()
    planned, blocked, seen = [], [], set()
    for spec in projection["enrolled"]:
        if (not isinstance(spec,dict) or set(spec) != {"client","profile","cuit","card_ids"}
                or not isinstance(spec["card_ids"],list) or not spec["card_ids"]
                or any(not isinstance(k,str) or not k for k in spec["card_ids"])
                or any(not isinstance(spec[k],str) or not spec[k] for k in ("client","profile","cuit"))):
            raise ValueError("Falta el alcance explícito de una cuenta.")
        ids = set(spec["card_ids"])
        if len(ids) != len(spec["card_ids"]) or ids & seen:
            raise ValueError("Hay una tarjeta enrolada más de una vez.")
        seen.update(ids)
        try:
            rows, rejected = mapper(spec["profile"],spec["client"],spec["cuit"],spec["card_ids"],
                                    projection["clients"],projection["profiles"],projection["cards"],calendar=calendar)
        except ValueError:
            blocked += [{"card": key, "reason":"scope_unverified"} for key in sorted(ids)]
            continue
        returned = [row["card"] for row in rows]
        if (len(returned)!=len(set(returned)) or set(returned)&rejected.keys()
                or set(returned)|rejected.keys() != ids):
            raise ValueError("El calendario no devolvió exactamente el alcance aprobado.")
        blocked += [{"card":key,"reason":reason} for key,reason in rejected.items()]
        for row in rows:
            due, key = row["due"],row["key"]
            item = {"card":row["card"],"tax":key.tax,"jurisdiction":key.jurisdiction,"period":key.period,
                            "legal_due":due.isoformat(),"legal_source":row["source"],"route":row["channel"],
                            "timing":"overdue" if due<day else ("due_today" if due==day else "upcoming"),
                            "planned_run":None,"execution":"not_scheduled","portal":"not_consulted",
                            "filing_receipt":"not_verified","vep":"not_verified","payment":"not_verified",
                            "draft":"not_authorized"}
            item["agenda_revision"] = agenda_revision(item)
            planned.append(item)
    return {"mode":"review_only","as_of_art":day.isoformat(),
            "planned":sorted(planned,key=lambda r:(r["legal_due"],r["card"])),
            "blocked":sorted(blocked,key=lambda r:r["card"])}
