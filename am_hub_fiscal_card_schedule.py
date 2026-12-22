"""Read-only recurrence mapping; runnable staging journal with synthetic IDs only."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from hashlib import sha256
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from am_hub_fiscal_onboarding import validate_cuit
from am_hub_tax_calendar import encode_metadata, load_calendar, metadata, resolve
from am_hub_fiscal_worker import tick, ROUTES
from am_hub_fiscal_pilot import Candidate, Obligation

TZ = ZoneInfo("America/Argentina/Buenos_Aires")
ROUTE = {
    ("IVA", "MENSUAL", "NACIONAL"): "IVA Simple · insumos",
    ("IIBB", "CM03", "COMARB"): "SIFERE · actividades",
    ("IIBB", "MENSUAL", "CABA"): "AGIP · sin lector conectado",
    ("IIBB", "MENSUAL", "BUENOS AIRES"): "ARBA · sin lector conectado",
    ("AUTONOMOS", "MENSUAL", "NACIONAL"): "CCMA · Autónomos",
    ("MONOTRIBUTO", "MENSUAL", "NACIONAL"): "CCMA · Monotributo",
    ("GANANCIAS", "ANTICIPO_PH", "NACIONAL"): "ARCA · anticipos PH · sin lector conectado",
}
CLOSED = {"finalizada", "finalizado", "cancelada", "cancelado", "anulada", "anulado", "archivada", "archivado", "completada", "completado"}


def plan(client_id, profile_id, card_ids, clients, profiles, cards, *, calendar=None, _fixture=False):
    """Trusted caller scopes the inputs. ID joins only; use names solely for exact consistency."""
    if not client_id or not profile_id or not card_ids or len(set(card_ids)) != len(card_ids):
        raise ValueError("Seleccioná IDs de cliente, ficha y tarjetas sin duplicados.")
    client = [r for r in clients if r.get("id") == client_id]
    profile = [r for r in profiles if r.get("id") == profile_id]
    if (len(client) != 1 or len(profile) != 1 or not client[0].get("cliente")
            or client[0]["cliente"] != profile[0].get("cliente")):
        raise ValueError("La ficha no corresponde de forma única al cliente autorizado.")
    if str(client[0].get("estado", "")).strip().casefold() not in {"activo", "activa"}:
        raise ValueError("La cuenta autorizada no está activa.")
    cuit = validate_cuit(profile[0].get("cuit"))
    if (cuit.startswith("00")) != _fixture:
        raise ValueError("La identidad no corresponde al modo solicitado.")
    aliases = [r for r in profiles if r.get("id") != profile_id
               and (r.get("cliente") == client[0]["cliente"]
                    or str(r.get("cuit", "")).strip().replace("-", "") == cuit)]
    if aliases:
        raise ValueError("Existe otra ficha para el mismo cliente o CUIT.")
    selected = defaultdict(list)
    for row in cards:
        if row.get("id") in card_ids:
            selected[row["id"]].append(row)
    out, blocked = [], {}
    catalog = load_calendar() if calendar is None else calendar
    for ident in sorted(card_ids):
        matches = selected[ident]
        if (len(matches) != 1 or matches[0].get("cliente") != client[0]["cliente"]):
            blocked[ident] = "Tarjeta no encontrada de forma única en esta cuenta."
            continue
        row = matches[0]
        fiscal = metadata(row)
        identity = tuple(fiscal.get(k) for k in ("impuesto", "obligacion", "jurisdiccion"))
        period = fiscal.get("periodo")
        if (str(row.get("recurrente")).strip().casefold() not in {"sí", "si", "true", "1"}
                or not row.get("serie_id") or str(row.get("estado", "")).strip().casefold() in CLOSED
                or not row.get("estado")):
            blocked[ident] = "Tarjeta cerrada o sin serie recurrente activa."
        elif (not all(isinstance(v, str) for v in identity) or identity not in ROUTE
              or not isinstance(period, str) or not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period)):
            blocked[ident] = "Falta período, régimen o jurisdicción explícitos y admitidos."
        elif (not _fixture and identity[0] in {"AUTONOMOS", "MONOTRIBUTO", "GANANCIAS"}
              and cuit[:2] not in {"20", "23", "24", "27"}):
            blocked[ident] = "La ruta requiere CUIT de persona humana."
        elif fiscal.get("modo_fecha") or (fiscal.get("terminacion") is not None
                and str(fiscal["terminacion"]) != cuit[-1]):
            blocked[ident] = "Fecha preventiva o terminación de CUIT contradictoria."
        else:
            # Resolve only explicit structured fields against the official catalog.
            verified = resolve({"id_externo": encode_metadata(dict(fiscal, terminacion=int(cuit[-1])))}, calendar=catalog)
            if verified["contexto"].get("estado") != "verificado":
                blocked[ident] = verified["motivo"] or "Vencimiento oficial sin verificar."
            else:
                key = Obligation(client_id, identity[0], identity[2], period)
                out.append(dict(card=ident, key=key, due=date.fromisoformat(verified["fecha"]),
                                channel=ROUTE[identity], source=verified["contexto"]["fuente"]))
    keys = defaultdict(list)
    for item in out:
        keys[item["key"]].append(item["card"])
    for duplicates in keys.values():
        if len(duplicates) > 1:
            blocked.update(dict.fromkeys(duplicates, "Más de una tarjeta para la misma obligación."))
    return [item for item in out if item["card"] not in blocked], blocked


def preview_existing_scope(profile_id, expected_account, expected_cuit, card_ids, clients, profiles, cards,
                           *, calendar=None):
    """Existing AM Hub clients have no ID column. Pin this exact relationship externally.

    Read-only projection, not a production adapter or an authorization store.
    The approved account/CUIT pin is supplied by an authorized caller, not by
    taking the first value found after a rename or profile change.
    """
    if not expected_account or not profile_id:
        raise ValueError("Falta alcance explícito de cuenta y ficha.")
    scoped = [r for r in clients if r.get("cliente") == expected_account]
    anchor = [p for p in profiles if p.get("id") == profile_id]
    if (len(scoped) != 1 or len(anchor) != 1 or anchor[0].get("cliente") != expected_account
            or validate_cuit(anchor[0].get("cuit")) != validate_cuit(expected_cuit)):
        raise ValueError("La cuenta o identidad ya no coincide con el alcance aprobado.")
    return plan(profile_id, profile_id, card_ids, [dict(scoped[0], id=profile_id)], profiles, cards, calendar=calendar)


class Readiness:
    def __init__(self, rows):
        self.rows = {r["key"]: r for r in rows}

    def inventory(self):
        return tuple(Candidate(key, row["due"], None) for key, row in self.rows.items())

    def prepare(self, candidate, day):
        # This process validates identity/calendar only, never debt or absence of a VEP.
        return candidate

    def prepared_summary(self, key):
        row = self.rows[key]
        return dict(tarjeta=row["card"], canal=row["channel"], fuente_fecha=row["source"],
                    alcance="Solo validación de identidad y calendario; sin evidencia de saldo, acuse, VEP ni pago")


def staging_tick(config, db, *, clock):
    """A durable, single-tenant staging tick. Never accepts external credentials or actual CUIT."""
    if not isinstance(config, dict) or set(config) != {"mode", "enabled", "client_id", "profile_id", "card_ids",
                                                       "clients", "profiles", "cards"}:
        raise ValueError("Configuración de prueba inválida.")
    client, profile = config["client_id"], config["profile_id"]
    sequence = (config["card_ids"], config["cards"], config["clients"], config["profiles"])
    if (config["mode"] != "STAGING_CARD_VALIDATION" or type(config["enabled"]) is not bool
            or not all(isinstance(s, list) for s in sequence)
            or any(len(s) > 200 for s in sequence)):
        raise ValueError("Solo se admite validación aislada del piloto.")
    # Strict allowlist: reject data beyond the minimum fixture schema.
    for label, fields in (("clients", {"id","cliente","estado"}), ("profiles", {"id","cliente","cuit"}),
                          ("cards", {"id","cliente","estado","serie_id","recurrente","id_externo"})):
        if any(not isinstance(r, dict) or set(r) != fields for r in config[label]):
            raise ValueError("La fila de prueba no coincide con la proyección permitida.")
        if any(not all(isinstance(v, str) for v in r.values()) or not r["cliente"].startswith("DEMO-")
               or not r["id"].startswith("DEMO-") for r in config[label]):
            raise ValueError("Solo identidades ficticias en staging.")
    ids = [client, profile, *config["card_ids"]]
    if (not all(isinstance(v, str) and re.fullmatch(r"DEMO-[A-Z0-9-]{1,36}", v) for v in ids)
            or any(not re.fullmatch(r"00\d{9}", p["cuit"]) for p in config["profiles"])
            or str(Path(db).name) != f"fiscal-fixture-card-{client}.sqlite3"):
        raise ValueError("Diario o identidad no admitidos para este cliente ficticio.")
    rows, blocked = plan(client, profile, config["card_ids"], config["clients"], config["profiles"], config["cards"], _fixture=True)
    account = next(r["cliente"] for r in config["clients"] if r["id"] == client)
    cuit = next(r["cuit"] for r in config["profiles"] if r["id"] == profile)
    pin = sha256(json.dumps([client, profile, account, cuit], ensure_ascii=False).encode()).hexdigest()
    result = tick(db, Readiness(rows if config["enabled"] else ()), clock=clock,
                  routes=ROUTES | {"GANANCIAS"}, _card_validation=True,
                  _validation_identity=pin,
                  _validation_diagnostics={"habilitado": config["enabled"],
                                           "bloqueos": blocked if config["enabled"] else {}})
    result.update(mode="STAGING_CARD_VALIDATION", habilitado=config["enabled"], bloqueos=blocked)
    return result


def next_slot(now, hour, minute):
    if now.utcoffset() is None:
        raise ValueError("El reloj debe incluir zona horaria.")
    local = now.astimezone(TZ)
    target = datetime.combine(local.date(), time(hour, minute), TZ)
    return target if target >= local else target + timedelta(days=1)


def demo_config():
    """Production-shaped projection, not an export of real AM Hub records."""
    name = "DEMO-CUENTA"
    cards = []
    for n, (tax, obligation, jurisdiction) in enumerate(ROUTE, 1):
        period = "2026-11" if tax in {"IVA", "IIBB", "AUTONOMOS"} else "2026-12"
        cards.append(dict(id=f"DEMO-TARJETA-{n}", cliente=name, recurrente="Sí", estado="Pendiente",
                          serie_id=f"DEMO-SERIE-{n}", id_externo=encode_metadata(dict(
                              impuesto=tax, obligacion=obligation, jurisdiccion=jurisdiction, periodo=period))))
    return dict(mode="STAGING_CARD_VALIDATION", enabled=False, client_id="DEMO-CUENTA",
                profile_id="DEMO-FICHA", card_ids=[row["id"] for row in cards],
                clients=[dict(id="DEMO-CUENTA", cliente=name, estado="Activo")],
                profiles=[dict(id="DEMO-FICHA", cliente=name, cuit="00000000019")], cards=cards)


def main():
    import argparse
    from am_hub_fiscal_intake import read_unique_json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--at", help="Corte de prueba ISO con zona")
    parser.add_argument("--slot", help="Hora diaria de Argentina, HH:MM; esperar solo hasta el próximo disparo y salir")
    args = parser.parse_args()
    if args.at and args.slot:
        parser.error("No combines un corte fijo con una ejecución programada.")
    if args.slot:
        import time as wall_clock
        t = time.fromisoformat(args.slot)
        current = datetime.now(TZ)
        delay = (next_slot(current, t.hour, t.minute) - current).total_seconds()
        if delay > 3600:
            parser.error("Prueba efímera: elegí un horario dentro de la próxima hora.")
        wall_clock.sleep(max(0, delay))
    with args.config.open("rb") as source:
        raw = source.read(256001)
    if len(raw) > 256000:
        parser.error("Configuración demasiado grande.")
    contour = datetime.fromisoformat(args.at) if args.at else datetime.now(TZ)
    print(json.dumps(staging_tick(read_unique_json(raw), args.db, clock=lambda: contour), default=str, ensure_ascii=False))


if __name__ == "__main__":
    main()
