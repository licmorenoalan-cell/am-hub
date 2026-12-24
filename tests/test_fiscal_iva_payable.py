from datetime import date
from hashlib import sha256
import json

import pytest

from am_hub_fiscal_iva_payable import review
from am_hub_fiscal_supervised_intake import Case
from test_fiscal_iva_local_check import DDJJ, ACK


DAY = date(2026,12,15)
DIGEST = "a" * 32
PAYABLE = DDJJ.split("  Saldo técnico")[0] + f"""
 F.2051 V.100 {DIGEST}
 Total del débito fiscal del período $ 100,00
 Total del crédito fiscal del período $ 40,00
 Saldo técnico a favor del contribuyente del período anterior $ 10,00
 Saldo técnico a favor de ARCA $ 50,00
 Saldo técnico a favor de ARCA $ 50,00
 Saldo a favor de libre disponibilidad del período anterior neto de usos $ 8,00
 Total de retenciones, percepciones y pagos a cuenta neto de restituciones $ 2,00
 Saldo de impuesto a favor de ARCA $ 40,00
"""
RECEIPT = ACK + f"Verificador de integridad (algorítmo MD5)\n[{DIGEST}]\n"
VEP = """Volante electrónico de pago
Nro. VEP: 9999999991
CUIT: 00-00000001-9
Impuesto: 030 - IVA
Período fiscal: 2026-11
Importe total: $40,00
Fecha de expiración: 31/12/2026"""


def pdf(text, directory, name):
    # Fully fictitious PDF with deterministic bytes and explicit text labels.
    from reportlab.pdfgen import canvas
    from io import BytesIO
    b = BytesIO()
    c = canvas.Canvas(b, invariant=True)
    c.setFont("Courier", 8)
    cursor = c.beginText(20,780)
    cursor.setFont("Courier",8)
    for line in text.splitlines():
        cursor.textLine(line)
    c.drawText(cursor)
    c.save()
    raw = b.getvalue()
    path = directory / name
    path.write_bytes(raw)
    path.chmod(0o600)
    return sha256(raw).hexdigest()


@pytest.fixture
def scope(tmp_path):
    folder = tmp_path.resolve()
    folder.chmod(0o700)
    case = Case("DEMO-TARJETA","00000000019","2026-11",("IVA","NACIONAL"),date(2026,12,18),
                "9999999990","original","a"*64)
    evidence = dict(source="SCT",tax="IVA",cuit=case.cuit,period=case.period,
                    transaction=case.reference,sequence=case.sequence,agenda_revision=case.agenda_revision,
                    legal_due=case.legal_due.isoformat(),observed_on=DAY.isoformat(),balance="40.00",
                    payment_status="no_imputation_observed", ddjj_sha256=pdf(PAYABLE,folder,"ddjj.pdf"),
                    acuse_sha256=pdf(RECEIPT,folder,"acuse.pdf"),
                    sct_sha256=pdf("SCT evidence (synthetic)",folder,"sct.pdf"),
                    vep=dict(reference="9999999991",status="issued",expires_on="2026-12-31",
                             sha256=pdf(VEP,folder,"vep.pdf")))
    def save(data):
        target = folder / "iva-pago.json"
        target.write_text(json.dumps(data))
        target.chmod(0o600)
    save(evidence)
    return case, folder, evidence, save


def test_one_payable_matches_existing_voucher_without_creating_anything(scope):
    case, folder, evidence, save = scope
    before = {f.name:f.read_bytes() for f in folder.iterdir()}
    first = review(case, folder, as_of=DAY)
    assert first == review(case, folder, as_of=DAY)
    assert first["presentation"] == "document_match"
    assert first["vep"] == "existing_pdf_matched"
    assert first["payment"] == "no_imputation_observed"  # not an independent verified payment
    assert first["state"] == "review_mailbox_before_separate_draft_approval"
    assert first["mailbox"] == "not_verified" and first["draft"] == "not_authorized"
    assert not any(first[key] for key in ("new_vep_allowed","new_ddjj_allowed","new_draft_allowed","write_attempted"))
    assert before == {f.name:f.read_bytes() for f in folder.iterdir()}
    serialized = json.dumps(first)
    assert not any(value in serialized for value in (case.cuit,case.reference,evidence["vep"]["reference"],"40.00"))


@pytest.mark.parametrize("state,where,change", [
    ("review_sct_cutoff","root",{"observed_on":"2026-12-14"}),
    ("review_balance_or_payment","root",{"balance":"39.99"}),
    ("review_balance_or_payment","root",{"balance":"0.00"}),
    ("review_balance_or_payment","root",{"payment_status":"imputed"}),
    ("review_balance_or_payment","root",{"payment_status":"bank_pending"}),
    ("review_balance_or_payment","root",{"payment_status":"unknown"}),
    ("recover_existing_vep_no_reissue","root",{"vep":None}),
    ("review_existing_vep_status_or_expiry","vep",{"status":"expired"}),
    ("review_existing_vep_status_or_expiry","vep",{"status":"new","expires_on":None}),
    ("review_existing_vep_status_or_expiry","vep",{"expires_on":"2026-12-15"}),
])
def test_uncertain_or_conflicting_evidence_holds(scope,state,where,change):
    case,folder,evidence,save = scope
    altered = dict(evidence,**change) if where == "root" else dict(evidence,vep=dict(evidence["vep"],**change))
    save(altered)
    got = review(case,folder,as_of=DAY)
    assert got["state"] == state and got["draft"] == "not_authorized"
    assert not got["new_vep_allowed"] and not got["new_draft_allowed"]


@pytest.mark.parametrize("where,change", [
    ("root",{"transaction":"9999999992"}),
    ("root",{"period":"2026-10"}),
    ("root",{"sequence":"rectificativa 1"}),
    ("root",{"agenda_revision":"b"*64}),
    ("root",{"sct_sha256":"b"*64}),
    ("root",{"ddjj_sha256":"b"*64}),
    ("vep",{"reference":"9999999990"}),
    ("vep",{"reference":"9999999993"}),
    ("vep",{"sha256":"b"*64}),
])
def test_scope_and_hash_mismatch_rejected(scope,where,change):
    case,folder,evidence,save = scope
    altered = dict(evidence,**change) if where == "root" else dict(evidence,vep=dict(evidence["vep"],**change))
    save(altered)
    with pytest.raises(ValueError):
        review(case,folder,as_of=DAY)


@pytest.mark.parametrize("change", [
    ("$40,00","$39,99"), ("2026-11","2026-10"), ("030 - IVA","011 - Ganancias"),
    ("030 - IVA","011 - IVA"),
    ("9999999991","9999999992"), ("31/12/2026","30/12/2026"),
    ("00-00000001-9","00-00000002-7"),
    ("Nro. VEP: 9999999991","Nro. VEP: 9999999991\nNro. VEP: 9999999991"),
    ("Fecha de expiración","Vencimiento"),
    ("$40,00","$40,00\nImporte total: $40,00"),
    ("$40,00","$40,00 otro importe"),
    ("$40,00","$40,00\nImporte total: NO LEÍDO"),
    ("31/12/2026","31/12/2026\nFecha de expiración: ilegible"),
])
def test_even_operator_hash_cannot_override_explicit_vep_conflict(scope,change):
    case,folder,evidence,save = scope
    # Rebind changed bytes within the observation: direct PDF values still block.
    changed_hash = pdf(VEP.replace(*change),folder,"vep.pdf")
    save(dict(evidence,vep=dict(evidence["vep"],sha256=changed_hash)))
    with pytest.raises(ValueError):
        review(case,folder,as_of=DAY)


def test_overdue_and_missing_observation_do_not_suggest_another_voucher(scope):
    case,folder,evidence,save = scope
    day = date(2026,12,19)
    save(dict(evidence,observed_on=day.isoformat()))
    assert review(case,folder,as_of=day)["state"] == "review_legal_deadline"
    (folder/"iva-pago.json").unlink()
    assert review(case,folder,as_of=DAY)["state"] == "recover_current_sct_and_existing_vep"
    # The already filed return remains verified, but it is not a payment.
    assert not review(case,folder,as_of=DAY)["new_ddjj_allowed"]


def test_cli_reports_only_review_and_refuses_combined_modes(scope,monkeypatch,capsys):
    import sys
    from scripts import fiscal_supervised_intake as cli

    case,folder,evidence,save = scope
    monkeypatch.setattr(cli,"private_case",lambda d: case if d == folder else pytest.fail())
    args = ["intake","--private-dir",str(folder),"--iva-payable-as-of",DAY.isoformat()]
    monkeypatch.setattr(sys,"argv",args)
    cli.main()
    out = capsys.readouterr().out
    assert json.loads(out)["vep"] == "existing_pdf_matched"
    assert case.cuit not in out and evidence["vep"]["reference"] not in out
    monkeypatch.setattr(sys,"argv",args+["--observation"])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 2


def test_credit_case_cannot_trigger_sct_or_voucher_review(scope,monkeypatch):
    case,folder,evidence,save = scope
    pdf(DDJJ,folder,"ddjj.pdf")
    pdf(ACK,folder,"acuse.pdf")
    from am_hub_fiscal_iva_payable import _read_pdf as actual
    def constrained(directory,name,**opts):
        assert name in {"ddjj.pdf","acuse.pdf"}
        return actual(directory,name,**opts)
    monkeypatch.setattr("am_hub_fiscal_iva_payable._read_pdf",constrained)
    report = review(case,folder,as_of=DAY)
    assert report["state"] == "not_payable"
    assert report["vep"] == "not_verified"
    assert not report["new_draft_allowed"]
