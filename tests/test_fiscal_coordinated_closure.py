"""No real data: exercise the existing fiscal read and draft-only fixture contracts."""
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from am_hub_fiscal_coordinated_closure import AT, DAY, OPTIONS, WINDOW, approval, demo, rehearse, review
from am_hub_fiscal_dispatch import Queue
from am_hub_fiscal_draft_pipeline import FixtureMailbox
from am_hub_fiscal_orchestration_fixture import FixtureDocuments
from am_hub_fiscal_source_contract import Channel
from am_hub_zoho_drafts import ZohoDraftError


def groups(result):
    return {g["client"]:g for g in result["groups"]}


def ready(result):
    return [g["client"] for g in result["groups"] if g["ready"]]


def target(fixtures, client, tax=None, jurisdiction=None):
    cfg, source, checks = fixtures
    key = next(k for k in source.records if k.holder==client and (not tax or k.tax==tax)
               and (not jurisdiction or k.jurisdiction==jurisdiction))
    card = next(c for c,check in checks.items() if check.scope.profile_id=="DEMO-FICHA-"+client.removeprefix("DEMO-")
                and (check.scope.tax,check.scope.jurisdiction)==(key.tax,key.jurisdiction))
    return key,card,source.records[key],checks[card]


def test_review_groups_six_obligations_into_four_client_drafts(tmp_path):
    fixtures=demo()
    configs, source, checks=fixtures
    report=review(*fixtures)
    selected=ready(report)
    assert selected==["DEMO-ARBA","DEMO-AUTO","DEMO-CM","DEMO-MONO"]
    assert sum(len(g["items"]) for g in report["groups"])==6
    assert all(report[k]==0 for k in ("external_writes","new_veps","payments","sends"))
    assert report["mode"]=="SOLO_FIXTURES"
    assert review(configs[::-1],source,checks)["revision"]==report["revision"]
    assert groups(report)["DEMO-MONO"]["items"][0]["filing"]=="No aplica"
    assert groups(report)["DEMO-AUTO"]["items"][0]["filing"]=="No aplica"
    tmp_path.chmod(0o700)
    q,box=Queue(tmp_path.resolve()),FixtureMailbox()
    pin=approval(report,selected)
    with pytest.raises(ValueError,match="selección cambió"):
        rehearse(q,box,*fixtures,selected,"wrong")
    assert not box.drafts
    assert set(rehearse(q,box,*fixtures,selected,pin,now=AT-timedelta(seconds=1)).values())=={"Lote programado"}
    assert not box.drafts
    first=rehearse(q,box,*fixtures,selected,pin)
    assert set(first.values())=={"Borrador de lote verificado · no enviado"}
    assert len(first)==len(box.drafts)==4
    assert rehearse(Queue(tmp_path.resolve()),box,*fixtures,selected,pin)==first
    assert len(box.drafts)==4
    for fields, files in box.drafts.values():
        client=fields["cliente"]
        assert client in selected and fields["email"]=="fixture@example.com"
        expected=groups(report)[client]["batch"]["files"]
        assert tuple(expected)==files
        assert all(client.encode() in raw for _,raw in files)
        assert len(fields["avisos"])==len(groups(report)[client]["members"])
    mono=next((fields, files) for fields, files in box.drafts.values() if fields["cliente"]=="DEMO-MONO")
    assert sum(name.endswith(".png") for name,_ in mono[1])==1
    # The existing individual queue must not subsequently generate another
    # message for a card already reserved by the coordinated fixture batch.
    m=groups(report)["DEMO-CM"]["members"][0]
    q.stage(m.scope,m.proof,m.fields,m.documents,AT)
    assert q.tick(m.scope,m.proof,m.fields,box,AT,approved=q._binding(m.scope,m.proof,m.fields),
                  absence_reviewed=True).startswith("Bloqueado: obligación reservada")
    assert len(box.drafts)==4


@pytest.mark.parametrize("scenario,blocked,reason",[
    (OPTIONS[1],"DEMO-CM","acuse"),
    (OPTIONS[2],"DEMO-MONO","permiso"),
    (OPTIONS[3],"DEMO-AUTO","Constancia acreditada"),
    (OPTIONS[4],"DEMO-CM","ausencia"),
    (OPTIONS[5],"DEMO-ARBA","respaldos difieren"),
    (OPTIONS[6],"DEMO-MONO","Recuperar el QR"),
])
def test_blocker_visible_only_for_affected_client(tmp_path, scenario, blocked, reason,monkeypatch):
    fixtures=demo(scenario)
    source=fixtures[1]
    reads=[]
    read=source.read
    def spy(key):
        reads.append(key)
        return read(key)
    monkeypatch.setattr(source,"read",spy)
    result=review(*fixtures)
    group=groups(result)[blocked]
    assert not group["ready"] and group["batch"] is None and not group["members"]
    assert any(reason in i["blocker"] for i in group["items"])
    selected=ready(result)
    assert len(selected)==3 and blocked not in selected
    if scenario==OPTIONS[2]:
        assert not any(k.holder==blocked for k in reads)
    if scenario==OPTIONS[3]:
        assert group["items"][0]["payment"]=="Acreditado en fixture"
    # A blocked member cannot silently disappear to create a partial draft.
    with pytest.raises(ValueError,match="sin bloqueos"):
        approval(result,[*selected,blocked])
    tmp_path.chmod(0o700)
    q,box=Queue(tmp_path.resolve()),FixtureMailbox()
    assert len(rehearse(q,box,*fixtures,selected,approval(result,selected)))==3
    assert {fields["cliente"] for fields,_ in box.drafts.values()}==set(selected)
    assert blocked not in {fields["cliente"] for fields,_ in box.drafts.values()}


@pytest.mark.parametrize("variant",["other_account","card_version","agenda","grant_scope","grant_channel",
                                    "wrong_grant_source","grant_expired","no_grant","wrong_notice_day"])
def test_permission_or_exact_scope_change_blocks_before_read_except_mail_review(variant,monkeypatch):
    configs,source,checks=demo()
    key,card,record,check=target((configs,source,checks),"DEMO-ARBA",jurisdiction="BUENOS AIRES")
    _,_,_,other=target((configs,source,checks),"DEMO-CM",tax="IVA")
    changes={
        "other_account":dict(scope=other.scope),
        "card_version":dict(card_revision="changed"),
        "agenda":dict(agenda_revision="changed"),
        "grant_scope":dict(grant=other.grant),
        "grant_channel":dict(grant=replace(check.grant,channel=Channel.OFFICIAL_API)),
        "wrong_grant_source":dict(grant=replace(check.grant,source="fixture:other")),
        "grant_expired":dict(grant=replace(check.grant,ends_on=DAY-timedelta(days=1))),
        "no_grant":dict(grant=None),
        "wrong_notice_day":dict(notice_checked=DAY-timedelta(days=1)),
    }
    checks=dict(checks,**{card:replace(check,**changes[variant])})
    reads=[]
    read=source.read
    def spy(k):
        reads.append(k)
        return read(k)
    monkeypatch.setattr(source,"read",spy)
    result=review(configs,source,checks)
    assert not groups(result)["DEMO-ARBA"]["ready"]
    if variant!="wrong_notice_day":
        assert key not in reads
    assert "DEMO-CM" in ready(result)


@pytest.mark.parametrize("mutation",["no_receipt","rejected_receipt","wrong_receipt_transaction",
    "wrong_receipt_sequence","no_file","old_vep","wrong_vep_client","wrong_vep_amount",
    "fractional_cents","new_document","missing_components","pending_debit","wrong_qr"])
def test_unverified_source_never_promoted_to_ready(mutation):
    config,source,checks=demo()
    client="DEMO-MONO" if mutation in {"missing_components","wrong_qr"} else "DEMO-CM"
    key,card,record,check=target((config,source,checks),client,tax=None if client=="DEMO-MONO" else "IVA")
    changes={
        "no_receipt":lambda:replace(record,receipt=None),
        "rejected_receipt":lambda:replace(record,receipt=replace(record.receipt,state="rechazado")),
        "wrong_receipt_transaction":lambda:replace(record,receipt=replace(record.receipt,ref="DEMO-ACUSE-1234567890")),
        "wrong_receipt_sequence":lambda:replace(record,receipt=replace(record.receipt,sequence=1)),
        "no_file":lambda:replace(record,documents={k:v for k,v in record.documents.items() if k!="acuse"}),
        "old_vep":lambda:replace(record,voucher=replace(record.voucher,checked=DAY-timedelta(days=1))),
        "wrong_vep_client":lambda:replace(record,voucher=replace(record.voucher,key=replace(key,holder="DEMO-OTRO"))),
        "wrong_vep_amount":lambda:replace(record,voucher=replace(record.voucher,amount=record.voucher.amount+1)),
        "fractional_cents":lambda:replace(record,candidate=replace(record.candidate,balance=record.candidate.balance+Decimal("0.001"))),
        "new_document":lambda:replace(record,documents=dict(record.documents,ddjj=record.documents["ddjj"]+b" cambiado")),
        "missing_components":lambda:replace(record,inputs=record.inputs[:-1]),
        "pending_debit":lambda:replace(record,payment=replace(record.voucher,kind="payment",status="debit_pending",ref="DEMO-DEBITO")),
        "wrong_qr":lambda:replace(record,documents=dict(record.documents,qr=record.documents["qr"]+b" otro")),
    }
    source.records[key]=changes[mutation]()
    report=review(config,source,checks)
    assert not groups(report)[client]["ready"]
    assert all(g["ready"] for g in report["groups"] if g["client"]!=client)


def test_reapproval_and_duplicate_voucher_blocks_both_accounts(tmp_path):
    fixtures=demo()
    configs,source,checks=fixtures
    report=review(*fixtures)
    selected=ready(report)
    original=approval(report,selected)
    a,_,ra,_=target(fixtures,"DEMO-ARBA",jurisdiction="BUENOS AIRES")
    b,_,rb,_=target(fixtures,"DEMO-CM",tax="IVA")
    source.records[b]=replace(rb,voucher=replace(rb.voucher,ref=ra.voucher.ref))
    changed=review(*fixtures)
    assert not groups(changed)["DEMO-ARBA"]["ready"] and not groups(changed)["DEMO-CM"]["ready"]
    assert all(any("duplicado" in i["blocker"] for i in groups(changed)[c]["items"]) for c in ("DEMO-ARBA","DEMO-CM"))
    tmp_path.chmod(0o700)
    q,box=Queue(tmp_path.resolve()),FixtureMailbox()
    with pytest.raises(ValueError):
        rehearse(q,box,*fixtures,selected,original)
    assert not box.drafts
    # A review on the old complete selection cannot be used even for a
    # different ready subset; it requires explicit coordinated approval.
    with pytest.raises(ValueError,match="selección cambió"):
        rehearse(q,box,*fixtures,ready(changed),original)
    assert not box.drafts


def test_uncertain_first_batch_does_not_repeat_or_block_other_clients(tmp_path,monkeypatch):
    fixtures=demo()
    report=review(*fixtures)
    selected=ready(report)
    pin=approval(report,selected)
    tmp_path.chmod(0o700)
    q,box=Queue(tmp_path.resolve()),FixtureMailbox()
    save=box.create_draft
    attempts=[]
    def lose(fields,docs):
        saved=save(fields,docs)
        attempts.append(fields["cliente"])
        if len(attempts)==1:
            raise ZohoDraftError("Prueba de timeout tras guardar")
        return saved
    monkeypatch.setattr(box,"create_draft",lose)
    first=rehearse(q,box,*fixtures,selected,pin)
    assert sum(x.startswith("Revisión humana") for x in first.values())==1
    assert sum(x.startswith("Borrador") for x in first.values())==3
    again=rehearse(Queue(tmp_path.resolve()),box,*fixtures,selected,pin)
    assert sum(x.startswith("Revisión humana") for x in again.values())==1
    assert sum(x.startswith("Borrador") for x in again.values())==3
    assert len(attempts)==len(set(attempts))==len(box.drafts)==4
    assert all(x.startswith("Revisión humana") for x in rehearse(
        q,box,*fixtures,selected,pin,now=AT+timedelta(days=1)).values())
    assert len(attempts)==4


def test_duplicate_or_real_account_and_external_source_fenced():
    configs,source,checks=demo()
    for bad in (
        [*configs,configs[0]],  # duplicate enrollment
        [dict(configs[0],enabled=True),*configs[1:]],
        [dict(configs[0],profiles=[dict(configs[0]["profiles"][0],cuit="20123456786")]),*configs[1:]],
        [dict(configs[0],card_ids=configs[0]["card_ids"][:-1]),*configs[1:]],
    ):
        with pytest.raises(ValueError):
            review(bad,source,checks)
    external=SimpleNamespace(read=lambda key:pytest.fail("must not read a real or unknown source"))
    with pytest.raises(ValueError):
        review(configs,external,checks)
    with pytest.raises(ValueError):
        review(configs,source,dict(checks,EXTRA=next(iter(checks.values()))))


def test_closed_card_and_outside_window_cannot_create_drafts_and_wrong_mailbox_is_rejected(tmp_path,monkeypatch):
    configs,source,checks=demo()
    c=next(c for c in configs if c["client_id"]=="DEMO-CM")
    c["cards"][0]["estado"]="Completada"
    reads=[]
    read=source.read
    def spy(k):
        reads.append(k)
        return read(k)
    monkeypatch.setattr(source,"read",spy)
    report=review(configs,source,checks)
    assert not groups(report)["DEMO-CM"]["ready"]
    assert not any(k.holder=="DEMO-CM" and k.tax=="IVA" for k in reads)
    limited=review(*demo(),window=(DAY,DAY))
    assert not ready(limited)
    tmp_path.chmod(0o700)
    q,box=Queue(tmp_path.resolve()),FixtureMailbox()
    box.config=SimpleNamespace(account_id="2")
    with pytest.raises(ValueError,match="buzón ficticios"):
        rehearse(q,box,configs,source,checks,ready(report),approval(report,ready(report)))
    assert not box.drafts
