from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

from am_hub_fiscal_pilot import DEMO_DAY, demo_cases, dry_run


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
    assert len(first["obligaciones"]) == len({r["id"] for r in first["obligaciones"]}) == 11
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
    review = dry_run(demo_cases(), DEMO_DAY, reviewed=(monthly["id"], expired["id"]))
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
