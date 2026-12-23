from dataclasses import replace
from datetime import date
from hashlib import sha256

import pytest

from am_hub_fiscal_card_schedule import demo_config, plan
from am_hub_fiscal_ccma_notice import prepare
from am_hub_fiscal_supervised_intake import select_case


@pytest.mark.parametrize("tax,network,medium", [("MONOTRIBUTO","ARCA","QR"),
                                               ("AUTONOMOS","Red Link","bank")])
def test_from_assigned_card_to_existing_voucher_review(tax,network,medium):
    config = demo_config()
    common = {k:config[k] for k in ("clients","profiles","cards")}
    card = config["card_ids"][5 if tax == "MONOTRIBUTO" else 4]
    ref = "999456789"
    row = plan(config["client_id"],config["profile_id"],[card],**common,_fixture=True)[0][0]
    case = select_case(client=config["client_id"],profile=config["profile_id"],
                       cuit=config["profiles"][0]["cuit"],card=card,period=row["key"].period,
                       route=(tax,"NACIONAL"),reference=ref,sequence="cuota",fixture=True,**common)
    day = case.legal_due
    pdf,ccma,qr = b"%PDF-DEMO quote",b"CCMA synthetic evidence",b"\x89PNG\r\n\x1a\nDEMO QR"
    digest = lambda value: sha256(value).hexdigest()
    observation = dict(source="CCMA",tax=tax,period=case.period,cuit=case.cuit,reference=ref,
                       legal_due=day.isoformat(),observed_on=day.isoformat(),source_sha256=digest(ccma),
                       balance="20.42",balance_kind="debt",installment=None,payment=None,
                       vep=dict(reference=ref,status="issued",expires_on="2026-12-31",sha256=digest(pdf)))
    voucher = dict(reference=ref,cuit=case.cuit,period=case.period,tax=tax,amount="20.42",
                   network=network,medium=medium,pdf=pdf,qr=None,qr_sha256=None)
    components = {"impositivo":"5.12","previsional":"10.20","obra_social":"5.10"} if tax == "MONOTRIBUTO" else {"aporte":"20.42"}
    def run(**updates):
        return prepare(case,**dict(dict(observation=observation,ccma_capture=ccma,voucher=voucher,
                                       as_of=day,components=components),**updates))
    if medium == "QR":
        assert run().status["review"] == "recover_official_qr_of_same_voucher"
        voucher.update(qr=qr,qr_sha256=digest(qr))
        assert run().status["review"] == "review_official_qr_binding"
        observation["vep"]["qr_sha256"] = digest(qr)
        wrong = qr + b" QR de otra cuenta"
        with pytest.raises(ValueError, match="QR archivado"):
            run(voucher=dict(voucher,qr=wrong,qr_sha256=digest(wrong)))
        archived = dict(observation,vep=dict(observation["vep"],qr_sha256=digest(pdf)))
        with pytest.raises(ValueError, match="respaldos distintos"):
            run(observation=archived)
    first = run()
    assert first == run() and not first.status["new_vep_allowed"] and not first.status["new_draft_allowed"]
    assert first.status["fiscal_imputation"] == "not_verified"
    assert first.status["notice"] == "not_checked_do_not_duplicate"
    assert ref in first.html and "Destinatario no asignado" in first.html
    assert first.files[0] == ("vep-existente.pdf",pdf)
    assert len(first.files) == (2 if medium == "QR" else 1)
    if tax == "MONOTRIBUTO":
        unified = dict(components, impositivo="4.12", iibb_simplificado_arba="1.00")
        assert run(components=unified).files == first.files
        assert run(components=unified).status["revision"] != first.status["revision"]
        for changed in (dict(unified,iibb_simplificado_arba="0.00"),
                        dict(unified,iibb_simplificado_arba="1.01"),
                        dict(components, otro="0.00")):
            with pytest.raises(ValueError):
                run(components=changed)
    before = dict(period=case.period,reference=ref,agenda_revision=case.agenda_revision,folder="Sent",sha256="d"*64)
    assert not run(notice=before).files
    pending = {k:v for k,v in observation["vep"].items() if k != "qr_sha256"}
    assert not run(observation=dict(observation,vep=dict(pending,status="new",expires_on=None))).html
    assert not run(as_of=date(2027,1,1)).files
    payment=dict(reference="MOV-PAGO",status="bank_pending",amount="20.42",sha256="c"*64,
                 cuit=case.cuit,tax=tax,period=case.period,installment=None)
    assert not run(observation=dict(observation,payment=payment)).html
    for update in (dict(voucher=dict(voucher,reference="999000001")),dict(voucher=dict(voucher,pdf=pdf+b"bad")),
                   dict(ccma_capture=ccma+b"bad"),dict(components={"otro":"20.42"})):
        with pytest.raises(ValueError):
            run(**update)
    with pytest.raises(ValueError):
        prepare(replace(case,period="2026-01"),observation=observation,ccma_capture=ccma,voucher=voucher,
                as_of=day,components=components)
