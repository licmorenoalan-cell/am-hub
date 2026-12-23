from dataclasses import replace
from datetime import date, datetime, time, timedelta
from hashlib import sha256

import pytest

from am_hub_fiscal_batch_fixture import Member, dispatch, preview, stage
from am_hub_fiscal_dispatch import ART, Queue
from am_hub_fiscal_draft_pipeline import Evidence, FixtureMailbox, Scope, source_documents


@pytest.fixture
def setup(tmp_path):
    root = tmp_path.resolve()
    root.chmod(0o700)
    today = date(2026, 12, 17)
    now = datetime.combine(today, time(10), ART)

    def make(tax, jurisdiction, due, voucher=""):
        scope = Scope("DEMO-FICHA", "00000000019", "2026-11", "1", "fixture@example.com", tax, jurisdiction)
        kinds = source_documents(scope) | ({"vep"} if voucher else set())
        variant = jurisdiction + tax
        docs = {k: ("%PDF-DEMO-" + variant + k).encode() for k in kinds}
        value = "10,25" if voucher else "0"
        proof = Evidence(scope, "999123456", due, value,
                         tuple(sorted((k, sha256(v).hexdigest()) for k,v in docs.items())), True,
                         vep_expires=due + timedelta(days=1) if voucher else None,
                         vep_amount=value if voucher else "", vep_number=voucher,
                         unpaid_verified_on=today if voucher else None, reviewed_at=now if voucher else None)
        return Member(scope, proof, dict(cliente="Fixture",email=scope.email,monto=value,
                                        resultado="A pagar" if voucher else "Sin saldo"), docs)

    members = [make("IVA", "NACIONAL", date(2026,12,18), "1001"),
               make("IIBB", "COMARB", date(2026,12,21), "1002"),
               make("IIBB", "BUENOS AIRES", date(2026,12,22))]
    return root, members, (today, date(2026,12,22), today), now


def test_batch_is_stable_and_scoped_with_correction_and_restart(setup):
    root, members, window, now = setup
    queue, box = Queue(root), FixtureMailbox()
    first = preview(members, *window)["batch"]
    assert first["revision"] == preview(members[::-1], *window)["batch"]["revision"]
    assert len(first["manifest"]) == 3 and len(first["files"]) == 8
    assert ["20261218" in first["links"][0], "20261221" in first["links"][1], first["links"][2] is None] == [True]*3
    assert first["fields"]["avisos"][2]["resultado"] == "Sin saldo"
    pin = stage(queue,members,*window,now)
    individual = queue._binding(members[0].scope, members[0].proof, members[0].fields)
    assert dispatch(queue,members,*window,now,now,box,approved=individual) == "Falta aprobación exacta del lote"
    m = members[0]
    corrected_docs = dict(m.documents, acuse=b"%PDF-DEMO-corregido")
    corrected_proof = replace(m.proof, transaction="999345678", reviewed_hashes=tuple(sorted(
        (k, sha256(v).hexdigest()) for k,v in corrected_docs.items())))
    changed = [replace(m, proof=corrected_proof, documents=corrected_docs), *members[1:]]
    updated = preview(changed, *window)["batch"]
    assert updated["id"] == first["id"] and updated["revision"] != first["revision"]
    assert dispatch(queue,changed,*window,now,now,box,approved=pin,absence_reviewed=True).endswith("revisión reemplazada")
    assert not box.drafts
    queue.stage(m.scope,m.proof,m.fields,m.documents,now)
    new_pin = stage(queue,changed,*window,now,replaces=pin)
    assert dispatch(queue,changed,*window,now,now,box,approved=pin,absence_reviewed=True) == "Falta aprobación exacta del lote"
    assert dispatch(queue,members,*window,now,now,box,approved=pin,absence_reviewed=True).endswith("revisión reemplazada")
    assert dispatch(queue,changed,*window,now,now,box,approved=new_pin,absence_reviewed=True).startswith("Borrador")
    assert dispatch(Queue(root),changed,*window,now,now,box,approved=new_pin).startswith("Borrador")
    assert dispatch(queue,members,*window,now,now,box,approved=pin,absence_reviewed=True).startswith("Revisión humana")
    assert queue.tick(m.scope,m.proof,m.fields,box,now,approved=individual,
                      absence_reviewed=True).startswith("Bloqueado: obligación reservada")
    assert len(box.drafts) == 1


def test_uncertain_result_and_blocked_members_are_not_retried_or_silently_dropped(setup, monkeypatch):
    root, members, window, now = setup
    queue, box = Queue(root), FixtureMailbox()
    mixed = [*members[:-1], replace(members[-1], blocked_reason="Pago pendiente de conciliar")]
    result = preview(mixed, *window)
    assert len(result["ready"]) == 2 and list(result["blocked"].values()) == ["Pago pendiente de conciliar"]
    assert result["batch"] is None
    assert dispatch(queue,mixed,*window,now,now,box).startswith("Lote bloqueado")
    pin = stage(queue,mixed[:-1],*window,now)
    create = box.create_draft

    def lost(*args):
        create(*args)
        raise KeyboardInterrupt

    monkeypatch.setattr(box, "create_draft", lost)
    with pytest.raises(KeyboardInterrupt):
        dispatch(queue,mixed[:-1],*window,now,now,box,approved=pin,absence_reviewed=True)
    assert dispatch(Queue(root),mixed[:-1],*window,now,now,box,approved=pin,absence_reviewed=True).startswith("Revisión humana")
    narrower = (window[0], window[1] - timedelta(days=1), window[2])
    overlap = stage(queue,mixed[:-1],*narrower,now)
    assert dispatch(queue,mixed[:-1],*narrower,now,now,box,approved=overlap,
                    absence_reviewed=True).endswith("otro aviso")
    assert len(box.drafts) == 1


def test_blocking_correction_invalidates_approval_and_individual_claim_wins(setup):
    root,members,window,now = setup
    queue,box = Queue(root),FixtureMailbox()
    old = stage(queue,members,*window,now)
    changed = [replace(members[0], blocked_reason="Comprobante de pago pendiente"), *members[1:]]
    blocked = stage(queue,changed,*window,now,replaces=old)
    assert dispatch(queue,members,*window,now,now,box,approved=old,absence_reviewed=True).endswith("revisión reemplazada")
    m = members[0]
    queue.stage(m.scope,m.proof,m.fields,m.documents,now)
    assert queue.tick(m.scope,m.proof,m.fields,box,now,approved=queue._binding(m.scope,m.proof,m.fields),
                      absence_reviewed=True).startswith("Borrador")
    revised = stage(queue,members,*window,now,replaces=blocked)
    assert revised != old
    assert dispatch(queue,members,*window,now,now,box,approved=revised,absence_reviewed=True).endswith("otro aviso")
    assert len(box.drafts) == 1
