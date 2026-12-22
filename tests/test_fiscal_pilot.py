from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import json

import pytest

from am_hub_fiscal_pilot import DEMO_DAY, Sirtac, demo_cases, dry_run, sirtac_total
from am_hub_fiscal_pilot_reconcile import FakeNetwork, rehearse


def find(report, holder, *, jurisdiction="NACIONAL", period=None):
    return next(r for r in report["obligaciones"]
                if (r["holder"], r["jurisdiction"]) == (holder, jurisdiction)
                and (period is None or r["period"] == period))


def test_repeat_deduplicates_without_mutating_input():
    data = demo_cases()
    original = deepcopy(data)
    first = dry_run(data, DEMO_DAY)
    assert first == dry_run(reversed(data + data), DEMO_DAY)
    assert first["escrituras"] == 0
    assert data == original
    assert len(first["obligaciones"]) == len({r["id"] for r in first["obligaciones"]}) == 12
    assert not any(r["borrador"] for r in first["obligaciones"])


def test_holder_qr_network_and_historical_debt_stay_separate():
    report = dry_run(demo_cases(), DEMO_DAY)
    a, b = [find(report, label) for label in ("Titular-A", "Titular-B")]
    assert a["id"] != b["id"] and a["referencia_vep"] != b["referencia_vep"]
    assert (a["modalidad"], b["red"]) == ("QR", "Banelco")
    assert a["vencimiento_legal"] != a["expiracion_volante"]
    assert find(report, "Autónomos-D")["red"] == "Banelco"
    expired = find(report, "Autónomos-E")
    assert (expired["estado"], expired["red"]) == ("VEP vencido", "Red Link")
    assert find(report, "Cuota-C", period="2026-10")["estado"] == "Deuda histórica"
    monthly = find(report, "Cuota-C", period="2026-12")
    assert monthly["importe"] == Decimal("12000")
    review = dry_run(demo_cases(), DEMO_DAY, reviewed=tuple(
        (r["id"], r["version"]) for r in (monthly, expired)))
    assert find(review, "Cuota-C", period="2026-12")["borrador"]["asunto"].startswith("[SIMULACIÓN INTERNA]")
    assert find(review, "Autónomos-E")["borrador"] is None
    assert sum(r["revision_simulada"] for r in review["auditoria"]) == 1


def test_filing_payment_and_differences_by_jurisdiction():
    report = dry_run(demo_cases(), DEMO_DAY)
    assert find(report, "IVA-F")["estado"] == "Pago acreditado"
    assert find(report, "IVA-F")["importe"] == Decimal("11000")
    assert find(report, "Local-I", jurisdiction="CABA")["importe"] == Decimal("2500")
    assert find(report, "Local-G", jurisdiction="CABA")["estado"] == "Evidencia incompleta"
    assert find(report, "Convenio-H", jurisdiction="901")["importe"] == Decimal("1200")
    assert find(report, "Convenio-H", jurisdiction="902")["estado"] == "Bloqueado"


def test_disagreement_cross_holder_and_stale_or_partial_proof_are_not_payable():
    a, _, b = demo_cases()[:3]
    attempts = [
        ((a, replace(a, balance=a.balance + 1)), "Bloqueado"),
        ((replace(a, evidence=b.evidence),), "Bloqueado"),
        ((replace(a, evidence=(replace(a.evidence[0], checked=DEMO_DAY-timedelta(days=1)),)),),
         "Evidencia incompleta"),
        ((replace(a, evidence=(replace(a.evidence[0], expires=DEMO_DAY),)),), "Evidencia incompleta"),
        ((replace(a, evidence=(replace(a.evidence[0], kind="payment", status="accredited",
                                       amount=a.balance-1),)),), "Bloqueado"),
        ((replace(a, evidence=(*a.evidence, replace(a.evidence[0], kind="payment", verified=False))),),
         "Evidencia incompleta"),
    ]
    for cases, status in attempts:
        report = dry_run(cases, DEMO_DAY)
        assert report["obligaciones"][0]["estado"] == status


def test_view_cannot_render_for_other_roles():
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_string("""
import streamlit as st
from am_hub_fiscal_pilot_ui import render
render(st)
""")
    for role in ("cliente", "equipo", "contador", "admin"):
        app.session_state["role"] = role
        app.run()
        assert app.error and not app.dataframe


def test_review_is_bound_to_evidence_and_unchanged_resends_are_stable():
    a = demo_cases()[0]
    vep = a.evidence[0]
    filed = replace(vep, kind="filed", ref="DEMO-ACUSE", status="")
    original = replace(a, requires_filing=True, evidence=(vep, filed))
    row = dry_run((original,), DEMO_DAY)["obligaciones"][0]
    approval = ((row["id"], row["version"]),)
    approved = dry_run((original,), DEMO_DAY, approval)
    reordered = replace(original, evidence=(filed, vep, filed))
    assert approved["obligaciones"][0]["borrador"]
    assert dry_run((reordered, original), DEMO_DAY, approval) == approved
    for changed in (
        replace(original, balance=a.balance + 1),
        replace(original, evidence=(replace(vep, ref="DEMO-OTRO-VEP"), filed)),
        replace(original, evidence=(replace(vep, expires=vep.expires + timedelta(days=1)), filed)),
        replace(original, evidence=(vep, replace(filed, ref="OTRO-ACUSE"))),
        replace(original, evidence=(vep, filed, replace(filed, kind="payment", status="accredited"))),
    ):
        later = dry_run((changed,), DEMO_DAY, approval)["obligaciones"][0]
        assert later["id"] == row["id"]
        assert later["version"] != row["version"] and later["borrador"] is None


def test_timeout_after_success_reconciles_on_fresh_instance_without_duplicate():
    report = dry_run(demo_cases(), DEMO_DAY)
    selected = find(report, "Cuota-C", period="2026-12")
    rows = dry_run(demo_cases(), DEMO_DAY, ((selected["id"], selected["version"]),))
    row = find(rows, "Cuota-C", period="2026-12")
    fake = FakeNetwork(lose_reply=True)
    journal, first = rehearse(row, fake, {})
    assert first["estado"] == "Pendiente de conciliación" and fake.issue_calls == 1
    remote, local = json.loads(json.dumps([fake.state, journal]))
    for unknown, expected in ((False, "Reconciliado"), (True, "Pendiente de conciliación")):
        second = FakeNetwork(remote, lookup_unknown=unknown)
        after, result = rehearse(row, second, local)
        assert after == local and second.issue_calls == 0
        assert result["referencia"] == first["referencia"] and result["estado"] == expected
    absent = FakeNetwork()
    revised = dict(row, version="nueva-versión-revisada")
    assert rehearse(revised, absent, local)[1]["estado"] == "Pendiente de conciliación"
    assert absent.issue_calls == 0


def test_nuevo_vep_is_in_transit_and_never_requests_another_issue():
    a = demo_cases()[0]
    new = replace(a, evidence=(replace(a.evidence[0], status="Nuevo", expires=None),))
    row = dry_run((new,), DEMO_DAY)["obligaciones"][0]
    fake = FakeNetwork()
    assert row["estado"] == "VEP en tránsito" and row["referencia_vep"]
    assert rehearse(row, fake, {})[1]["estado"] == "Sin acción simulada"
    assert fake.issue_calls == 0


def test_sirtac_two_sources_deduct_once_or_raise_exception():
    key = next(c.key for c in demo_cases() if c.key.holder == "Local-I")
    item = Sirtac(key, "DEMO-CERT", Decimal("500"), "Fuente A")
    assert sirtac_total(key, [item, replace(item, source="Fuente B")]) == Decimal("500")
    for bad in (replace(item, certificate=""), replace(item, amount=Decimal("501")),
                replace(item, key=replace(key, period="2026-10"))):
        with pytest.raises(ValueError, match="SIRTAC"):
            sirtac_total(key, [item, bad])
