from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import sqlite3
from datetime import date
from decimal import Decimal
from dataclasses import replace
import json
from hashlib import sha256
import subprocess
import sys

from am_hub_fiscal_period_materialization import (reconcile_period, materialize_fixture, preview_monthly_fixtures,
                                                  voucher_preview, VoucherCopy, ExistingNotice,
                                                  reconcile_notice_fixture)
from am_hub_fiscal_pilot import Candidate, Obligation, Proof
from am_hub_tax_calendar import encode_metadata, load_calendar, metadata


ROUTE = ("MONOTRIBUTO", "MENSUAL", "NACIONAL")
SERIES = "DEMO-CUOTA"


def card(holder, period, obligation="MENSUAL", **fields):
    return dict(cliente=holder, serie_id=SERIES, recurrente="Sí", estado="Pendiente",
                id_externo=encode_metadata(dict(impuesto="MONOTRIBUTO", obligacion=obligation,
                                                 jurisdiccion="NACIONAL", periodo=period)), **fields)


def scope(holder, inventory, **overrides):
    args = dict(account=dict(id=holder, cliente=holder, estado="Activo"),
                profile=dict(id=f"{holder}-FICHA", cliente=holder, cuit="00000000019"),
                series=SERIES, route=ROUTE, target="2026-12", inventory=inventory)
    return dict(args, **overrides)


def test_materialize_current_month_with_two_old_open_cards_and_one_existing(tmp_path):
    tmp_path.chmod(0o700)
    inv = [
        card("DEMO-A","2026-11",fecha_limite="2026-11-20",checklist=[False,False,False],
             evidencias={"borrador":"Listo","envio":"No verificado","pago":"No verificado"}),
        card("DEMO-B","2026-11",fecha_limite="2026-11-20",checklist=[False,False,False],
             evidencias={"borrador":"Listo","envio":"Enviado","pago":"No verificado"},qr="DEMO-QR",acuse="DEMO-ACUSE"),
        card("DEMO-A","2026-H2","RECATEGORIZACION"),
        card("DEMO-B","2026-H2","RECATEGORIZACION"),
        card("DEMO-C","2026-12",checklist=[False,False,False]),
    ]
    prior = deepcopy(inv)
    for holder in ("DEMO-A","DEMO-B"):
        first = reconcile_period(**scope(holder,inv))
        new = first["tarjeta"]
        assert new["estado"] == "Pendiente" and new["checklist"] == []
        assert new["fecha_limite"] == "2026-12-21" and metadata(new)["periodo"] == "2026-12"
        assert new["evidencias"] == {"borrador":"No generado","envio":"No verificado","pago":"No verificado"}
        assert "acuse" not in new and "qr" not in new
        assert materialize_fixture(tmp_path.resolve(),first) == "materializado_en_prueba"
        assert materialize_fixture(tmp_path.resolve(),reconcile_period(**scope(holder,inv))) == "ya_materializado"
        assert reconcile_period(**scope(holder,[*inv,new])) == {"estado":"periodo_existente"}
    assert reconcile_period(**scope("DEMO-C",inv)) == {"estado":"periodo_existente"}
    assert inv == prior
    with sqlite3.connect(tmp_path / "fiscal-period-fixtures.sqlite3") as conn:
        assert conn.execute("SELECT count(*) FROM period_fixture").fetchone() == (2,)


def test_block_ambiguous_calendar_series_and_duplicate_current_period():
    owner = "DEMO-A"
    prev = card(owner,"2026-11")
    dec = card(owner,"2026-12")
    assert reconcile_period(**scope(owner,[dec,dict(dec,serie_id="DEMO-OTRA")])) == {"estado":"periodo_duplicado"}
    assert reconcile_period(**scope(owner,[prev,prev.copy()])) == {"estado":"serie_ambigua"}
    assert reconcile_period(**scope(owner,[prev],calendar=[]))["estado"] == "fecha_oficial_no_verificada"
    catalog = load_calendar()
    official = next(row for row in catalog if row["impuesto"]=="MONOTRIBUTO" and row["periodo"]=="2026-12")
    assert reconcile_period(**scope(owner,[prev],calendar=[*catalog,official]))["estado"] == "fecha_oficial_no_verificada"
    assert reconcile_period(**scope(owner,[card(owner,"2026-H2","RECATEGORIZACION")])) == {"estado":"serie_no_verificada"}
    assert reconcile_period(**scope(owner,[prev,dict(cliente=owner,tarea="Monotributo histórico")])) == {
        "estado":"inventario_fiscal_ambiguo"}


def test_simultaneous_recovery_only_materializes_once(tmp_path):
    tmp_path.chmod(0o700)
    target = reconcile_period(**scope("DEMO-A",[card("DEMO-A","2026-11")]))
    with ThreadPoolExecutor(max_workers=2) as pool:
        actions = [pool.submit(materialize_fixture,tmp_path.resolve(),target) for _ in range(2)]
        assert {item.result() for item in actions} == {"materializado_en_prueba","ya_materializado"}
    changed = deepcopy(target)
    changed["tarjeta"]["fecha_limite"] = "2026-12-22"
    assert materialize_fixture(tmp_path.resolve(),changed) == "revision_requerida"


def test_vep_pdf_does_not_replace_qr_and_wrong_reference_is_ignored():
    day, expiry = date(2026,12,21), date(2026,12,28)
    key = Obligation("DEMO-A","MONOTRIBUTO","NACIONAL","2026-12")
    voucher = Proof(key,"vep","DEMO-VEP",Decimal(20),day,expiry,network="ARCA",medium="QR",status="active")
    candidate = Candidate(key,day,Decimal(20),(voucher,),network="ARCA",medium="QR")
    pdf = VoucherCopy(key,voucher.ref,"pdf")
    mismatch = VoucherCopy(key,"DEMO-DIFERENTE","qr_oficial")
    wrong_month = VoucherCopy(replace(key,period="2026-11"),voucher.ref,"qr_oficial")
    report = voucher_preview(candidate,day,(pdf,mismatch,wrong_month))
    assert report["estado_vep"] == "VEP oficial reutilizable" and report["pdf"] == "Disponible"
    assert report["qr"] == "Pendiente de recuperar" and report["borrador"] == "No preparado"
    assert "mismo VEP" in report["proximo_paso"] and not report["reemitir_vep"]
    assert report["vencimiento_legal"] == day and report["expiracion_vep"] == expiry
    assert report["fecha_limite_para_aviso"] == day
    complete = voucher_preview(candidate,day,(pdf,VoucherCopy(key,voucher.ref,"qr_oficial")))
    assert complete["borrador"] == "Listo para revisión ficticia" and complete["pago_real"] == "No verificado"
    expired_due = voucher_preview(replace(candidate,due=date(2026,12,20)),day,(pdf,))
    assert expired_due["borrador"] == "No preparado" and not expired_due["reemitir_vep"]
    earlier_expiry = voucher_preview(replace(candidate,due=date(2026,12,30)),day,(pdf,))
    assert earlier_expiry["fecha_limite_para_aviso"] == expiry


def test_existing_pilot_entrypoint_preview_opt_in_and_admin_only(monkeypatch):
    from streamlit.testing.v1 import AppTest

    def app(role):
        return AppTest.from_string(f"""
import streamlit as st
from am_hub_fiscal_pilot_ui import render
st.session_state.role = "{role}"
render(st)
""").run()

    label = "Simular próxima cuota y seguimiento de VEP"
    monkeypatch.delenv("AMHUB_FISCAL_PERIOD_PREVIEW",raising=False)
    assert label not in [item.label for item in app("admin_general").checkbox]
    monkeypatch.setenv("AMHUB_FISCAL_PERIOD_PREVIEW","1")
    assert not app("contador").checkbox
    preview = app("admin_general")
    next(item for item in preview.checkbox if item.label == label).check().run()
    assert not preview.exception and len(preview.dataframe[0].value) == 3
    preview.selectbox[0].select(1).run()
    missing = json.loads(preview.json[0].value)
    assert missing["anterior"]["envio"] == "Enviado"
    assert missing["seguimiento"]["qr"] == "Pendiente de recuperar"
    assert missing["seguimiento"]["envio"] == "No realizado"
    next(item for item in preview.checkbox if item.label == "Simular recuperación del QR del mismo VEP").check().run()
    found = json.loads(preview.json[0].value)
    assert found["seguimiento"]["qr"] == "Disponible"
    assert found["seguimiento"]["borrador"] == "Listo para revisión ficticia"
    assert not found["seguimiento"]["reemitir_vep"]


def test_preview_ledger_replay_and_three_distinct_vouchers(tmp_path):
    tmp_path.chmod(0o700)
    report = preview_monthly_fixtures(tmp_path.resolve())
    assert [r["primera_corrida"] for r in report["casos"]] == [
        "materializado_en_prueba","materializado_en_prueba","periodo_existente"]
    assert [r["segunda_corrida"] for r in report["casos"]] == [
        "ya_materializado","ya_materializado","periodo_existente"]
    assert [r["seguimiento"]["qr"] for r in report["casos"]] == [
        "No aplica","Pendiente de recuperar","Disponible"]
    assert all(report[k] == 0 for k in ("escrituras_am_hub","veps_emitidos","borradores_zoho","envios"))


def test_two_periods_across_fresh_processes_recover_qr_without_reissue(tmp_path):
    tmp_path.chmod(0o700)
    command = [sys.executable,"-m","scripts.fiscal_local_review","--fixture-dir",str(tmp_path.resolve())]
    first = json.loads(subprocess.check_output(command,timeout=10))
    resumed = json.loads(subprocess.check_output(command+["--fixture-qr-recovered"],timeout=10))
    a,b = first["casos"][1],resumed["casos"][1]
    assert a["anterior"] == b["anterior"] and b["anterior"]["pago"] == "No verificado"
    assert a["primera_corrida"] == "materializado_en_prueba" and b["primera_corrida"] == "ya_materializado"
    assert a["seguimiento"]["qr"] == "Pendiente de recuperar" and b["seguimiento"]["qr"] == "Disponible"
    assert b["seguimiento"]["estado_vep"] == a["seguimiento"]["estado_vep"]
    assert b["seguimiento"]["borrador"] == "Listo para revisión ficticia"
    assert not resumed["veps_emitidos"] and not resumed["borradores_zoho"] and not resumed["envios"]


def test_pending_archived_document_and_matching_sent_notice_are_not_payment():
    day, expiry = date(2026,12,23), date(2027,1,18)
    key = Obligation("DEMO-ARCHIVO","MONOTRIBUTO","NACIONAL","2026-12")
    recorded = Proof(key,"vep","DEMO-ARCHIVO-VEP",Decimal("57"),day,expiry,
                     network="Banelco",status="recorded")
    case = Candidate(key,date(2026,12,21),Decimal("57"),(recorded,),network="Banelco")
    pdf = b"%PDF-DEMO aviso Banelco pendiente"
    sent = ExistingNotice(key,recorded.ref,sha256(pdf).hexdigest(),"sent")
    assert reconcile_notice_fixture(case,day,pdf,(sent,)) == {
        "vep":"VEP existente · pago por verificar","aviso":"Aviso enviado verificado en prueba",
        "pago":"No verificado","crear_borrador":False,"emitir_vep":False,"enviar":False}
    draft = replace(sent,folder="draft")
    assert reconcile_notice_fixture(case,day,pdf,(draft,))["aviso"] == "Borrador existente verificado en prueba"
    assert reconcile_notice_fixture(case,day,pdf,(replace(sent,key=replace(key,period="2026-11")),))["aviso"] == "Aviso no localizado"
    assert "no coinciden" in reconcile_notice_fixture(case,day,pdf+b" alterado",(sent,))["aviso"]
    assert "no coinciden" in reconcile_notice_fixture(case,day,pdf,(draft,sent))["aviso"]
