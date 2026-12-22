"""Conservative rehearsal of DDJJ reconciliation; no official connector."""
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
import re

from am_hub_fiscal_pilot import Candidate, Obligation, Proof, dry_run
from am_hub_fiscal_worker import SuspendedInput
from am_hub_tax_calendar import encode_metadata, resolve

FORMS = {("IVA", "NACIONAL"): "F2051", ("IIBB", "CABA"): "E-SICOL",
         ("IIBB", "BUENOS AIRES"): "ARBA-DDJJ", ("IIBB", "COMARB"): "CM03"}
NO_EXTERNAL_EFFECTS = dict(presentaciones=0, veps_emitidos=0, pagos=0, avisos_enviados=0)


@dataclass(frozen=True)
class Receipt:
    key: Obligation
    form: str
    sequence: int  # 0 original; >0 explicit rectificativa number
    ref: str
    observed: date
    balance: Decimal
    credit: Decimal
    state: str = "aceptada-fixture"


@dataclass(frozen=True)
class Filing:
    candidate: Candidate
    sequence: int
    receipts: tuple[Receipt, ...] = ()


def reconcile(case, day):
    c = case.candidate
    if not c.key.holder.startswith("DEMO-") or (c.key.tax, c.key.jurisdiction) not in FORMS:
        raise SuspendedInput("Ruta, titular o formulario fuera del ensayo.")
    if type(case.sequence) is not int or not 0 <= case.sequence <= 99:
        raise SuspendedInput("Falta número explícito de original o rectificativa.")
    receipts = set(case.receipts)
    if any(r.key != c.key or r.form != FORMS[(c.key.tax, c.key.jurisdiction)] for r in receipts):
        raise SuspendedInput("Acuse de otro titular, período, formulario o jurisdicción.")
    if any(not re.fullmatch(r"DEMO-ACUSE-[A-Z0-9-]+", r.ref) or r.observed > day
           or type(r.sequence) is not int or not 0 <= r.sequence <= 99
           or not r.balance.is_finite() or r.balance < 0 or not r.credit.is_finite() or r.credit < 0
           for r in receipts):
        raise SuspendedInput("Acuse fuera del corte o con datos inválidos.")
    accepted = [r for r in receipts if r.state == "aceptada-fixture"]
    if (len({r.ref for r in accepted}) != len(accepted)
            or len({r.sequence for r in accepted}) != len(accepted)):
        raise SuspendedInput("Acuses aceptados contradictorios; no desempatar por fecha ni por orden de lectura.")
    current = next((r for r in accepted if r.sequence == case.sequence), None)
    evidence = tuple(p for p in c.evidence if p.kind != "filed")
    if current and (current.balance, current.credit) != (c.balance, c.credit):
        raise SuspendedInput("El resultado de la DDJJ no concilia con el acuse de esa secuencia.")
    if current:
        evidence += (Proof(c.key, "filed", f"{current.ref}:sec-{current.sequence}", current.balance,
                           current.observed, credit=current.credit),)
    return replace(c, requires_filing=True, evidence=evidence), {
        "presentacion": "DDJJ presentada (simulación)" if current else "Presentación no acreditada",
        "secuencia_consultada": case.sequence,
        "secuencias_aceptadas": sorted(r.sequence for r in accepted),
        "acuse": current.ref if current else None,
        "pago_verificado_por_acuse": False,
    }


class Rehearsal:
    def __init__(self, cases):
        cases = tuple(cases)
        self.by_key = {x.candidate.key: x for x in cases}
        if len(cases) != len(self.by_key):
            raise ValueError("Ensayá una sola revisión vigente por obligación.")
        self.manifest = {}

    def inventory(self):
        return tuple(c.candidate for c in self.by_key.values())

    def prepare(self, candidate, day):
        checked, detail = reconcile(self.by_key[candidate.key], day)
        self.manifest[candidate.key] = detail
        return checked

    def prepared_summary(self, key):
        return self.manifest.get(key)


def preview(day):
    rows = []
    for case in cases():
        try:
            checked, detail = reconcile(case, day)
        except SuspendedInput as exc:
            checked = case.candidate
            detail = dict(presentacion="Revisión requerida", secuencia_consultada=case.sequence,
                          secuencias_aceptadas=[], acuse=None, pago_verificado_por_acuse=False)
            outcome = dict(estado="Suspendido", causa=str(exc))
        else:
            outcome = {}
        row = dry_run((checked,), day)["obligaciones"][0]
        detail["pago"] = ("Pago verificado (prueba)" if row["estado"] == "Pago acreditado" else
                          "Por verificar" if detail["acuse"] else "No evaluado")
        state = outcome.get("estado", row["estado"])
        detail["revision_humana"] = (
            (outcome.get("causa") or row["causa"]) if state in {"Suspendido", "Bloqueado", "Evidencia incompleta"}
            else "Cotejar constancia de pago por separado." if detail["pago"] == "Por verificar" else None
        )
        rows.append(dict(row, **outcome, preparacion=detail))
    return dict(modo="ENSAYO_DDJJ_SINTÉTICO", fecha_corte=day, obligaciones=rows, escrituras=0,
                efectos_externos=dict(NO_EXTERNAL_EFFECTS))


def cases():
    day = date(2026, 12, 21)
    def build(name, route, scenario="original", ending=3):
        tax, jurisdiction = route
        obligation = "CM03" if jurisdiction == "COMARB" else "MENSUAL"
        key = Obligation(f"DEMO-{name}", tax, jurisdiction, "2026-11")
        result = resolve({"id_externo": encode_metadata(dict(impuesto=tax, jurisdiccion=jurisdiction,
                              obligacion=obligation, periodo=key.period, terminacion=ending))})
        if result["contexto"].get("estado") != "verificado":
            raise ValueError("Fecha oficial no resuelta para el caso de DDJJ.")
        amount = Decimal("253.04") if scenario == "paid" else Decimal(0)
        c = Candidate(key, date.fromisoformat(result["fecha"]), amount, requires_filing=True)
        original = Receipt(key, FORMS[route], 0, f"DEMO-ACUSE-{name}-0", day, c.balance, c.credit)
        rect = replace(original, sequence=1, ref=f"DEMO-ACUSE-{name}-1")
        variants = {
            "original": Filing(c, 0, (original,)),
            "rect": Filing(c, 1, (rect, original, original)),
            "rect_pending": Filing(c, 1, (original, replace(rect, state="borrador"))),
            "tie": Filing(c, 1, (original, rect, replace(rect, ref=f"DEMO-ACUSE-{name}-OTRO"))),
            "wrong_period": Filing(c, 0, (replace(original, key=replace(key, period="2026-10")),)),
            "wrong_holder": Filing(c, 0, (replace(original, key=replace(key, holder="DEMO-OTRO")),)),
            "wrong_destination": Filing(c, 0, (replace(original, key=replace(key, jurisdiction="CABA")),)),
            "vep": Filing(replace(c, evidence=(Proof(key, "vep", "DEMO-VOLANTE", Decimal("920"), day, day,
                                                    status="recorded"),)), 0),
            "closed": Filing(c, 0),  # The closure marker doesn't enter the evidence model.
            "paid": Filing(replace(c, evidence=(Proof(key, "payment", "DEMO-PAGO-SEPARADO", amount, day,
                                                      status="accredited"),)), 0, (original,)),
        }
        return variants[scenario]
    return (
        build("IVA-ORIGINAL", ("IVA", "NACIONAL")),
        build("IVA-PAGO-SEPARADO", ("IVA", "NACIONAL"), "paid"),
        build("IVA-SOLO-VEP", ("IVA", "NACIONAL"), "vep"),
        build("ARBA-ORIGINAL", ("IIBB", "BUENOS AIRES")),
        build("CABA-ORIGINAL", ("IIBB", "CABA")),
        build("CABA-CERRADA-SIN-ACUSE", ("IIBB", "CABA"), "closed"),
        build("CM-RECT-ACEPTADA", ("IIBB", "COMARB"), "rect"),
        build("CM-RECT-BORRADOR", ("IIBB", "COMARB"), "rect_pending"),
        build("CM-EMPATE-MISMA-SECUENCIA", ("IIBB", "COMARB"), "tie"),
        build("IVA-OTRO-PERIODO", ("IVA", "NACIONAL"), "wrong_period"),
        build("ARBA-OTRO-TITULAR", ("IIBB", "BUENOS AIRES"), "wrong_holder"),
        build("CM-OTRA-JURISDICCION", ("IIBB", "COMARB"), "wrong_destination"),
    )
