from datetime import datetime, timedelta
from dataclasses import replace
from io import BytesIO
from zipfile import ZipFile
from email import policy
from email.parser import BytesParser
from hashlib import sha256
import json
import re

import pytest

from am_hub_fiscal_card_schedule import demo_config
from am_hub_fiscal_dispatch import ART
from am_hub_fiscal_reviewed_notice import FOLDER_SCOPE, private_archive, review, scope_pin
from am_hub_fiscal_supervised_intake import private_scope, select_case
from am_hub_payment_notice import email_draft
from test_fiscal_iva_payable import PAYABLE, RECEIPT, VEP, pdf
from test_fiscal_iva_local_check import ACK as IVA_ACK, DDJJ
from test_fiscal_iibb_local_check import ACK as ARBA_ACK, ARBA, CM


def dump(folder, name, data):
    path = folder / name
    path.write_text(json.dumps(data))
    path.chmod(0o600)


def folder_bytes(folder):
    return {p.name:p.read_bytes() for p in folder.iterdir()}


def setup(folder, route, scenario):
    folder.chmod(0o700)
    demo = demo_config()
    index = {("IVA","NACIONAL"):0, ("IIBB","COMARB"):1, ("IIBB","BUENOS AIRES"):3,
             ("AUTONOMOS","NACIONAL"):4, ("MONOTRIBUTO","NACIONAL"):5}[route]
    ref = "999999990" if route == ("IIBB","BUENOS AIRES") else "9999999991" if route == ("IIBB","COMARB") else "9999999990"
    pin = {k: demo[k] for k in ("clients","profiles","cards")}
    pin.update(client=demo["client_id"], profile=demo["profile_id"], cuit=demo["profiles"][0]["cuit"],
               card=demo["card_ids"][index], period="2026-12" if route[0]=="MONOTRIBUTO" else "2026-11",
               route=route, reference=ref, sequence="cuota" if route[0] in {"MONOTRIBUTO","AUTONOMOS"} else "original")
    pin["cards"] = [pin["cards"][index]]
    case = select_case(**pin, fixture=True)
    pin["reviewed_agenda_revision"] = case.agenda_revision
    dump(folder,"alcance.json",pin)
    case, pins = private_scope(folder,fixture=True)
    token = scope_pin(case,pins)
    day = case.legal_due - timedelta(days=1)
    now = datetime.combine(day,datetime.min.time(),ART).replace(hour=10)
    source = {"scope_sha256":token, "observed_on":day.isoformat(), "payment_status":"no_debt_observed"}
    if route == ("IVA","NACIONAL"):
        if scenario == "payable":
            ddjj_hash = pdf(PAYABLE,folder,"ddjj.pdf")
            ack_hash = pdf(RECEIPT,folder,"acuse.pdf")
            dump(folder,"iva-pago.json",dict(source="SCT",tax="IVA",cuit=case.cuit,period=case.period,
                transaction=case.reference,sequence=case.sequence,agenda_revision=case.agenda_revision,
                legal_due=case.legal_due.isoformat(),observed_on=day.isoformat(),balance="40.00",
                payment_status="no_imputation_observed",ddjj_sha256=ddjj_hash,acuse_sha256=ack_hash,
                sct_sha256=pdf("SCT synthetic exact record",folder,"sct.pdf"),
                vep=dict(reference="9999999991",status="issued",expires_on="2026-12-31",
                         sha256=pdf(VEP,folder,"vep.pdf"))))
        else:
            pdf(DDJJ,folder,"ddjj.pdf"); pdf(IVA_ACK,folder,"acuse.pdf")
            source.update(source="SCT",balance_kind="credit",amount="158.50")
    elif route == ("IIBB","BUENOS AIRES"):
        detail = ARBA.replace("10/2026","11/2026").replace("03/11/2026","03/12/2026")
        ack = ARBA_ACK.replace("2026 / 10","2026 / 11").replace("03/11/2026","03/12/2026")
        if scenario == "zero":
            detail, ack = (v.replace("$-150,00","$0,00") for v in (detail,ack))
        if scenario == "payable":
            detail, ack = (v.replace("$-150,00","$150,00") for v in (detail,ack))
        pdf(detail,folder,"ddjj.pdf"); pdf(ack,folder,"acuse.pdf")
        source.update(source="ARBA",balance_kind="zero" if scenario=="zero" else "credit",
                      amount="0.00" if scenario=="zero" else "150.00")
    elif route == ("IIBB","COMARB"):
        detail = CM.replace("202610","202611").replace("03/11/2026","03/12/2026")
        if scenario == "zero":
            detail = re.sub(r"\d+,\d\d","0,00",detail)
        if scenario == "mixed_zero":
            detail = detail.replace("capital $ 90,00  $ 0,00  $ 0,00  $ 0,00  $ 90,00  $ 90,00",
                                    "capital $ 0,00  $ 0,00  $ 0,00  $ 0,00  $ 0,00  $ 90,00")
            detail = detail.replace("buenos aires $ 80,00  $ 0,00  $ 0,00  $ 0,00  $ 80,00  $ 80,00",
                                    "buenos aires $ 0,00  $ 0,00  $ 0,00  $ 0,00  $ 0,00  $ -90,00")
            detail = detail.replace("totales $ 170,00  $ 0,00  $ 0,00  $ 0,00  $ 170,00  $ 170,00",
                                    "totales $ 0,00  $ 0,00  $ 0,00  $ 0,00  $ 0,00  $ 0,00").replace("total a pagar: $ 170,00","total a pagar: $ 0,00")
        ticket = ("Acuse de recibo de DJ\nOrganismo Recaudador: SIFERE CONVENIO MULTILATERAL\n"
                  "Formulario: 5866 v600 - CM PRESENTACION Y\n PAGO\nCUIT: 00-00000001-9\n"
                  "Período: 2026-11\nNro. de Transacción: 9999999991\nFecha de presentación: 2026-12-03 Hora: 11:23:45")
        pdf(detail,folder,"ddjj.pdf"); pdf(ticket,folder,"acuse.pdf")
        # Explicit operator-reviewed documentary fixtures. No SIFERE
        # consolidated balance is an independent issuer record.
        from am_hub_fiscal_comarb_review import ISSUERS
        base = dict(cuit=case.cuit, period=case.period, observed_on=day.isoformat())
        codes = ["901","902"]
        monthly = dict(base, source="SIFERE_DDJJ_MENSUALES", transaction=case.reference,
            sequence=case.sequence, jurisdictions=codes,
            sha256=pdf("DEMO monthly filing corroboration",folder,"sifere-mensuales.pdf"))
        payments = [dict(base, source="SIFERE_PAGOS", jurisdiction=code,
            status="no_movements_observed",
            sha256=pdf("DEMO empty payments " + code,folder,"sifere-pagos-"+code+".pdf")) for code in codes]
        from test_fiscal_comarb_review import issuer_text
        balances = [dict(base, source=ISSUERS[code], jurisdiction=code, balance_kind="zero",amount="0.00") for code in codes]
        for row in balances:
            row["sha256"]=pdf(issuer_text(row),folder,"saldo-provincial-"+row["jurisdiction"]+".pdf")
        dump(folder,"comarb-review.json",dict(scope_sha256=token,monthly=monthly,payments=payments,balances=balances))
    else:
        qr = scenario == "qr"
        ccma_digest=pdf("CCMA synthetic exact monthly observation",folder,"ccma.pdf")
        vep_digest=pdf("VEP synthetic exact monthly observation",folder,"vep.pdf")
        observation = dict(source="CCMA",tax=route[0],period=case.period,cuit=case.cuit,reference=case.reference,
            legal_due=case.legal_due.isoformat(),observed_on=day.isoformat(),source_sha256=ccma_digest,
            balance="20.42",balance_kind="debt",installment=None,payment=None,
            vep=dict(reference=case.reference,status="issued",expires_on="2026-12-31",sha256=vep_digest))
        metadata = dict(reference=case.reference,cuit=case.cuit,period=case.period,tax=route[0],amount="20.42",
                        network="ARCA" if qr else "Red Link",medium="QR" if qr else "bank",qr_sha256=None)
        if qr:
            path=folder/"qr.png"; path.write_bytes(b"\x89PNG\r\n\x1a\nDEMO QR"); path.chmod(0o600)
            metadata["qr_sha256"] = observation["vep"]["qr_sha256"] = sha256(path.read_bytes()).hexdigest()
        components = {"impositivo":"5.12","previsional":"10.20","obra_social":"5.10"} if route[0]=="MONOTRIBUTO" else {"aporte":"20.42"}
        dump(folder,"ccma-review.json",dict(scope_sha256=token,observation=observation,components=components,voucher=metadata))
    if "source" in source:
        source["sha256"] = pdf("Independent synthetic current fiscal observation",folder,"saldo.pdf")
        dump(folder,"saldo-review.json",source)
    target = dict(scope_sha256=token,account_id="1",sender="sender@example.com",recipient="fixture@example.com",
                  reviewed_at=now.isoformat())
    dump(folder,"notice-target.json",target)
    return case, now, target


def mailbox(folder, packet, now, *, drafts=(), sent=(), complete=True):
    result=dict(scope_sha256=packet.case_pin,content_revision=packet.revision,account_id=packet.scope.account_id,
        sender=packet.sender,recipient=packet.scope.email,reviewed_at=now.isoformat())
    for label,matches in (("drafts",drafts),("sent",sent)):
        result[label]=dict(scope=FOLDER_SCOPE,complete=complete,possible_matches=list(matches),
                           sha256=pdf("DEMO independent "+label+" search review",folder,label+"-review.pdf"))
    dump(folder,"mailbox-review.json",result)
    return result


@pytest.mark.parametrize("route,scenario,expected,files",[
    (("IVA","NACIONAL"),"credit","Saldo a favor",{"ACUSE","DDJJ"}),
    (("IVA","NACIONAL"),"payable","A pagar",{"ACUSE","DDJJ","VEP","vencimiento.ics"}),
    (("IIBB","BUENOS AIRES"),"credit","Saldo a favor",{"ACUSE","DDJJ"}),
    (("IIBB","BUENOS AIRES"),"zero","Sin saldo",{"ACUSE","DDJJ"}),
    (("IIBB","COMARB"),"zero","Sin saldo",{"ACUSE","DDJJ"}),
    (("AUTONOMOS","NACIONAL"),"bank","A pagar",{"VEP","vencimiento.ics"}),
    (("MONOTRIBUTO","NACIONAL"),"qr","A pagar",{"VEP","QR","vencimiento.ics"}),
])
def test_exact_archive_through_notice_and_independent_mailbox_review(tmp_path,route,scenario,expected,files):
    folder=tmp_path.resolve()
    case,now,target=setup(folder,route,scenario)
    before=folder_bytes(folder)
    result, packet=review(folder,now=now,fixture=True)
    assert result["state"] == "review_drafts_and_sent"
    assert packet is not None and packet.fields["resultado"] == expected
    assert set(n.split(" ")[0] for n,_ in packet.attachments)==files
    assert packet.scope.email==target["recipient"] and packet.scope.period==case.period
    assert packet.case_pin==target["scope_sha256"]
    assert before == folder_bytes(folder)
    mailbox(folder,packet,now)
    after=folder_bytes(folder)
    verified,new=review(folder,now=now+timedelta(seconds=30),fixture=True)
    expected_state = ("review_packet_ready_for_separate_draft_approval" if route[0]=="IVA"
                      else "review_packet_ready_for_writer_scope_review")
    assert verified["state"] == expected_state and new == packet
    assert verified["mailbox"]=="absence_operator_observed"
    assert verified["draft"]=="not_authorized" and not any(verified[k] for k in
        ("new_draft_allowed","new_vep_allowed","new_ddjj_allowed","write_attempted"))
    assert after==folder_bytes(folder)
    zipped=private_archive(verified,packet)
    assert zipped==private_archive(verified,packet)
    with ZipFile(BytesIO(zipped)) as archive:
        assert set(archive.namelist())==set(n for n,_ in packet.attachments)|{"revision-aviso.json","vista-aviso-no-enviar.html"}
        assert all(archive.read(n)==v for n,v in packet.attachments)
        manifest=json.loads(archive.read("revision-aviso.json"))
        assert manifest["mode"]=="PRIVATE_REVIEW_ONLY" and not manifest["send_allowed"] and not manifest["draft_allowed"]
        assert manifest["subject"]==packet.subject and manifest["recipient"]==packet.scope.email
        assert manifest["fiscal_evidence_sha256"]==dict(packet.fiscal_hashes)
    # An amended attachment cannot be smuggled into the reviewed ZIP.
    altered=replace(packet,attachments=tuple((n,v+b"x") if n==packet.attachments[0][0] else (n,v) for n,v in packet.attachments))
    with pytest.raises(ValueError):
        private_archive(verified,altered)
    with pytest.raises(ValueError):
        private_archive(verified,replace(packet,scope=replace(packet.scope,profile_id="DEMO-WRONG")))
    report=json.dumps(verified)
    assert not any(secret in report for secret in (case.cuit,case.reference,target["sender"],target["recipient"]))
    if route[0] in {"IVA","IIBB"}:
        # Existing composer contract exercised only in-memory on synthetic bytes.
        draft = BytesParser(policy=policy.default).parsebytes(email_draft(dict(packet.fields),
                    [(n,v) for n,v in packet.attachments if n.endswith(".pdf")]))
        assert draft["X-Unsent"]=="1" and draft["To"]==packet.scope.email and draft["Subject"]==packet.subject
        assert draft.get_body(preferencelist=("html",)).get_content().strip()==packet.html
        assert {a.get_filename():a.get_payload(decode=True) for a in draft.iter_attachments()}==dict(packet.attachments)
    else:
        assert packet.route=="ccma_internal_candidate_writer_not_supported"
        assert "CCMA" not in " ".join(n for n,_ in packet.attachments)  # source capture remains private


@pytest.mark.parametrize("drafts,sent,complete,state",[
    (("12",),(),True,"existing_draft_reconcile_only"),
    (("12","13"),(),True,"ambiguous_prior_drafts_reconcile_only"),
    ((),("123",),True,"possible_prior_sent_reconcile_only"),
    (("12",),("13",),False,"possible_prior_sent_reconcile_only"),
    ((),(),False,"partial_mailbox_review"),
])
def test_prior_notice_and_incomplete_search_never_generate_or_offer_packet(tmp_path,drafts,sent,complete,state):
    folder=tmp_path.resolve(); _,now,_=setup(folder,("IVA","NACIONAL"),"credit")
    _,packet=review(folder,now=now,fixture=True)
    mailbox(folder,packet,now,drafts=drafts,sent=sent,complete=complete)
    report,packet=review(folder,now=now,fixture=True)
    assert report["state"]==state and packet is None and not report["new_draft_allowed"]


@pytest.mark.parametrize("route,scenario",[(("IIBB","BUENOS AIRES"),"payable"),
    (("IIBB","COMARB"),"payable"),(("IIBB","COMARB"),"mixed_zero")])
def test_unverified_payable_or_mixed_iibb_never_nets_jurisdictions(tmp_path,route,scenario):
    folder=tmp_path.resolve(); _,now,_=setup(folder,route,scenario)
    result,packet=review(folder,now=now,fixture=True)
    assert result["state"]=="review_other_or_mixed_balance_layout" and packet is None


def test_changed_data_and_stale_scope_invalidate_previous_mailbox_review(tmp_path):
    folder=tmp_path.resolve(); case,now,target=setup(folder,("IVA","NACIONAL"),"credit")
    _,packet=review(folder,now=now,fixture=True)
    prior=mailbox(folder,packet,now)
    assert review(folder,now=now+timedelta(minutes=16),fixture=True)[0]["state"]=="review_recipient_cutoff"
    dump(folder,"notice-target.json",dict(target,reviewed_at=(now+timedelta(minutes=16)).isoformat()))
    assert review(folder,now=now+timedelta(minutes=16),fixture=True)[0]["state"]=="review_mailbox_cutoff"
    dump(folder,"notice-target.json",target)
    # Replacing validated DDJJ with an otherwise matching PDF changes seal.
    pdf(DDJJ+"\nDEMO revised archival bytes",folder,"ddjj.pdf")
    with pytest.raises(ValueError,match="buzón"):
        review(folder,now=now,fixture=True)
    pdf(DDJJ,folder,"ddjj.pdf")
    for changed in (dict(target,recipient="other@example.com"),dict(target,account_id="2"),
                    dict(target,sender="other-sender@example.com")):
        dump(folder,"notice-target.json",changed)
        with pytest.raises(ValueError,match="buzón"):
            review(folder,now=now,fixture=True)
    dump(folder,"notice-target.json",target)
    for key,value in (("scope_sha256","0"*64),("recipient","other@example.com"),("content_revision","0"*64)):
        dump(folder,"mailbox-review.json",dict(prior,**{key:value}))
        with pytest.raises(ValueError):
            review(folder,now=now,fixture=True)


def test_missing_stale_or_mismatched_balance_and_mailbox_fingerprints(tmp_path):
    folder=tmp_path.resolve(); _,now,_=setup(folder,("IVA","NACIONAL"),"credit")
    balance=json.loads((folder/"saldo-review.json").read_text())
    for updates,state in (({"observed_on":"2026-12-01"},"review_balance_cutoff"),
                          ({"amount":"158.51"},"review_balance_conflict"),
                          ({"payment_status":"imputed"},"review_balance_conflict")):
        dump(folder,"saldo-review.json",dict(balance,**updates))
        report,packet=review(folder,now=now,fixture=True)
        assert report["state"]==state and packet is None
    dump(folder,"saldo-review.json",dict(balance,sha256="0"*64))
    with pytest.raises(ValueError):
        review(folder,now=now,fixture=True)
    dump(folder,"saldo-review.json",balance)
    _,packet=review(folder,now=now,fixture=True)
    prior=mailbox(folder,packet,now)
    pdf("changed capture",folder,"sent-review.pdf")
    with pytest.raises(ValueError):
        review(folder,now=now,fixture=True)
    (folder/"sent-review.pdf").write_bytes((folder/"drafts-review.pdf").read_bytes())
    prior["sent"]["sha256"]=prior["drafts"]["sha256"]
    dump(folder,"mailbox-review.json",prior)
    with pytest.raises(ValueError):
        review(folder,now=now,fixture=True)


def test_projection_client_period_and_agenda_drift_fail_closed(tmp_path):
    folder=tmp_path.resolve(); case,now,_=setup(folder,("IVA","NACIONAL"),"credit")
    original=json.loads((folder/"alcance.json").read_text())
    for updates in ({"period":"2026-10"},{"client":"DEMO-OTHER"},{"profile":"DEMO-OTHER"},
                    {"reviewed_agenda_revision":"0"*64},{"card":"DEMO-OTHER"}):
        dump(folder,"alcance.json",dict(original,**updates))
        with pytest.raises(ValueError):
            review(folder,now=now,fixture=True)
    dump(folder,"alcance.json",original)
    report,packet=review(folder,now=now+timedelta(days=3),fixture=True)
    assert report["state"]=="review_legal_deadline" and packet is None


def test_ccma_expired_or_changed_qr_stops_candidate(tmp_path):
    folder=tmp_path.resolve(); case,now,_=setup(folder,("MONOTRIBUTO","NACIONAL"),"qr")
    source=json.loads((folder/"ccma-review.json").read_text())
    changed=dict(source["observation"],vep=dict(source["observation"]["vep"],expires_on=now.date().isoformat()))
    dump(folder,"ccma-review.json",dict(source,observation=changed))
    assert review(folder,now=now,fixture=True)[0]["state"]=="review_due_and_voucher_expiry"
    dump(folder,"ccma-review.json",source)
    (folder/"qr.png").write_bytes(b"\x89PNG\r\n\x1a\nDEMO changed")
    with pytest.raises(ValueError):
        review(folder,now=now,fixture=True)


def test_cli_is_redacted_and_refuses_other_modes(tmp_path,monkeypatch,capsys):
    import sys
    import am_hub_fiscal_reviewed_notice as module
    from scripts import fiscal_supervised_intake as cli
    folder=tmp_path.resolve(); case,now,target=setup(folder,("IVA","NACIONAL"),"credit")
    original=module.review
    monkeypatch.setattr(module,"review",lambda d,now: original(d,now=now,fixture=True))
    args=["review","--private-dir",str(folder),"--notice-review-at",now.isoformat()]
    monkeypatch.setattr(sys,"argv",args)
    cli.main()
    out=capsys.readouterr().out
    assert json.loads(out)["state"]=="review_drafts_and_sent"
    assert case.cuit not in out and target["recipient"] not in out
    monkeypatch.setattr(sys,"argv",args+["--observation"])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code==2


def test_local_view_requires_explicit_flag_loopback_and_authenticated_admin(tmp_path,monkeypatch):
    from streamlit.testing.v1 import AppTest
    import am_hub_fiscal_reviewed_notice as module
    folder=tmp_path.resolve(); _,now,_=setup(folder,("IVA","NACIONAL"),"credit")
    real_review=module.review
    clock=now
    monkeypatch.setattr(module,"review",lambda directory,now,fixture=False: real_review(directory,now=clock,fixture=True))
    monkeypatch.setenv("AMHUB_FISCAL_LOCAL_CASE_DIR",str(folder))
    script="""import streamlit as st
from unittest.mock import patch
from am_hub_fiscal_pilot_ui import render
st.session_state.setdefault("role","admin_general")
st.session_state.setdefault("logged_in",True)
st.session_state.setdefault("auth",True)
st.session_state.setdefault("username","demo")
get=st.get_option
with patch.object(st,"get_option",side_effect=lambda k: ADDRESS if k=="server.address" else get(k)):
    render(st)
"""
    label="Revisar aviso privado de expediente archivado"
    for flag,addr,authenticated in (("0","127.0.0.1",True),("1","0.0.0.0",True),("1","127.0.0.1",False)):
        monkeypatch.setenv("AMHUB_FISCAL_LOCAL_NOTICE_REVIEW",flag)
        text=script.replace("ADDRESS",repr(addr))
        if not authenticated:
            text=text.replace('"auth",True','"auth",False')
        app=AppTest.from_string(text).run()
        assert label not in [c.label for c in app.checkbox]
    monkeypatch.setenv("AMHUB_FISCAL_LOCAL_NOTICE_REVIEW","1")
    app=AppTest.from_string(script.replace("ADDRESS",repr("127.0.0.1"))).run()
    next(c for c in app.checkbox if c.label==label).check().run()
    app.checkbox[-1].check().run()
    assert not app.exception
    assert app.get("download_button")[0].proto.label=="Descargar revisión privada · no enviar"
    from unittest.mock import patch
    import streamlit as st
    with patch.object(st,"download_button",wraps=st.download_button) as download:
        app.run()
        archive=download.call_args.args[1]
        expected_result,expected_packet=real_review(folder,now=now,fixture=True)
        assert archive==private_archive(expected_result,expected_packet)



def test_cm03_requires_independent_complete_jurisdiction_inventory(tmp_path):
    folder=tmp_path.resolve(); _,now,_=setup(folder,("IIBB","COMARB"),"zero")
    source=json.loads((folder/"comarb-review.json").read_text())
    for balances in ([], source["balances"][:1]):
        dump(folder,"comarb-review.json",dict(source,balances=balances))
        status,packet=review(folder,now=now,fixture=True)
        assert status["state"] in {"recover_independent_provincial_balances","review_partial_provincial_balances"}
        assert packet is None
        assert status["comarb_evidence"]["jurisdictions"]["902"]["balance"] == "unknown"
        assert status["comarb_evidence"]["payment"] == "not_verified"
    for bad in (source["balances"]+[source["balances"][0]],
                [dict(source["balances"][0],jurisdiction="904")],
                [dict(source["balances"][0],source="SIFERE")]):
        dump(folder,"comarb-review.json",dict(source,balances=bad))
        with pytest.raises(ValueError):
            review(folder,now=now,fixture=True)


def test_legacy_sifere_balance_is_not_independent_provincial_evidence(tmp_path):
    folder=tmp_path.resolve(); _,now,target=setup(folder,("IIBB","COMARB"),"zero")
    (folder/"comarb-review.json").unlink()
    digest=pdf("DEMO consolidated SIFERE no balance",folder,"saldo.pdf")
    dump(folder,"saldo-review.json",dict(scope_sha256=target["scope_sha256"],source="SIFERE",
        observed_on=now.date().isoformat(),balance_kind="zero",amount="0.00",
        payment_status="no_debt_observed",sha256=digest,jurisdictions=["capital","buenos aires"]))
    status,packet=review(folder,now=now,fixture=True)
    assert status["state"]=="recover_independent_provincial_balances" and packet is None
    assert all(v["balance"]=="unknown" for v in status["comarb_evidence"]["jurisdictions"].values())
    assert status["comarb_evidence"]["payment"]=="not_verified"


def test_source_update_even_when_unchanged_amount_requires_new_mailbox_review(tmp_path):
    folder=tmp_path.resolve(); _,now,_=setup(folder,("IVA","NACIONAL"),"credit")
    _,packet=review(folder,now=now,fixture=True)
    mailbox(folder,packet,now)
    observation=json.loads((folder/"saldo-review.json").read_text())
    updated=pdf("New synthetic capture, same exact balance",folder,"saldo.pdf")
    dump(folder,"saldo-review.json",dict(observation,sha256=updated))
    with pytest.raises(ValueError,match="buzón"):
        review(folder,now=now,fixture=True)


def test_comarb_each_private_issuer_hash_is_sealed_and_cannot_be_mailbox_evidence(tmp_path):
    folder=tmp_path.resolve(); _,now,_=setup(folder,("IIBB","COMARB"),"zero")
    status,packet=review(folder,now=now,fixture=True)
    assert status["state"]=="review_drafts_and_sent"
    assert set(dict(packet.fiscal_hashes))=={"ddjj","acuse","source/sifere-mensuales",
        "source/sifere-pagos-901","source/sifere-pagos-902",
        "source/saldo-provincial-901","source/saldo-provincial-902"}
    prior=mailbox(folder,packet,now)
    (folder/"drafts-review.pdf").write_bytes((folder/"saldo-provincial-901.pdf").read_bytes())
    prior["drafts"]["sha256"]=dict(packet.fiscal_hashes)["source/saldo-provincial-901"]
    dump(folder,"mailbox-review.json",prior)
    with pytest.raises(ValueError,match="duplicado"): review(folder,now=now,fixture=True)
    mailbox(folder,packet,now)
    source=json.loads((folder/"comarb-review.json").read_text())
    from test_fiscal_comarb_review import issuer_text
    source["balances"][0]["sha256"]=pdf(issuer_text(source["balances"][0])+"\n ",folder,"saldo-provincial-901.pdf")
    dump(folder,"comarb-review.json",source)
    with pytest.raises(ValueError,match="buzón"): review(folder,now=now,fixture=True)
