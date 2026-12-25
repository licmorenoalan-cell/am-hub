from dataclasses import replace
from datetime import date
from hashlib import sha256
from html import escape
import sqlite3
from contextlib import contextmanager

import pytest

from am_hub_fiscal_draft_pipeline import (Scope, Evidence, FixtureDraftReadback, _prepare,
                                          notice_from_evidence, reconcile_fixture_readback, run)
from am_hub_payment_notice import body, body_html, calendar_attachments, calendar_outputs, notice_subject
from am_hub_zoho_drafts import ZohoConfig, ZohoDraftClient, ZohoDraftError
from test_zoho_drafts import Response, Session
from am_hub_fiscal_dispatch import ART, Queue
from datetime import datetime, timedelta


def _signature_reply():
    return Response({"data":[dict(name="Contable",content="Depto. Contable")]})


class Download:
    status_code=200

    def __init__(self, payload):
        self.payload=payload

    def __enter__(self):
        return self

    def __exit__(self,*_):
        pass

    def iter_content(self,chunk_size):
        yield self.payload


@pytest.mark.parametrize("case,attachments", [("Sin saldo",2),("Saldo a favor",2),("A pagar",3)])
def test_integrated_card_scheduler_and_no_restart_duplicate(case, attachments):
    from am_hub_fiscal_draft_pipeline import sandbox_preview
    result=sandbox_preview(case)
    assert result["antes_del_horario"]=="Programado"
    assert result["primera_corrida"]==result["segunda_corrida"]=="Borrador verificado · no enviado"
    assert result["borradores_ficticios_creados"]==1 and result["escrituras_externas"]==0
    assert result["adjuntos_ficticios"]==attachments and result["aviso"]["resultado"]==case


def test_admin_pilot_entrypoint_can_switch_from_credit_to_payable():
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_string("""
import streamlit as st
from am_hub_fiscal_pilot_ui import render
st.session_state.role = "admin_general"
render(st)
""").run()
    app.checkbox[0].check().run()
    for case in ("Saldo a favor", "A pagar"):
        app.selectbox[0].select(case).run()
        assert not app.exception
        assert case in app.json[0].value and "Borrador verificado" in app.json[0].value


@pytest.fixture
def setup(tmp_path):
    tmp_path.chmod(0o700)
    scope=Scope("DEMO-FICHA","00000000019","2026-11","123","fixture@example.com")
    documents={"ddjj":b"%PDF-fixture-ddjj","acuse":b"%PDF-fixture-acuse"}
    day=date(2026,12,21)
    proof=Evidence(scope,"9999999990",day,"0",tuple(sorted(
        (k,sha256(v).hexdigest()) for k,v in documents.items())),True)
    fields=dict(email=scope.email,cliente="Prueba",resultado="Sin saldo",monto="0")
    config=ZohoConfig("fixture","fixture","fixture","123","demo@example.com")
    normalized,_=notice_from_evidence(scope,proof,fields,documents,day)
    read=[
        Response({"access_token":"demo"}),
        Response({"data":[dict(folderType="Drafts",folderId="33")]}),
        Response({"data":dict(folderId="33",messageId="456",subject=notice_subject(normalized),
                              toAddress=scope.email,fromAddress=config.from_address)}),
        Response({"data":{"attachments":[dict(attachmentName=f"{k.upper()} IVA {scope.period}.pdf",attachmentId=str(i))
                                         for i,k in enumerate(documents,1)]}}),
        *[Download(v) for v in documents.values()],
        Response({"data":{"content":body_html(normalized)+"<br>Depto. Contable"}}),
        _signature_reply(),
    ]
    create=[Response({"access_token":"demo"}),Response({"data":[dict(name="Contable",content="Depto. Contable")]}),
            *[Response({"data":dict(attachmentName=f"{k.upper()} IVA {scope.period}.pdf",attachmentPath="path",storeName=k)})
              for k in sorted(documents)],Response({"data":{"messageId":"456"}})]
    return (tmp_path/"fiscal-draft-journal.sqlite3", scope, proof, fields, documents), config, day, create, read


def test_existing_is_read_only_and_never_recreated(setup):
    args, config, day, _, read=setup
    s=Session(read*2)
    for i in range(2):
        assert run(*args,ZohoDraftClient(config,s),day,existing_id="456").startswith("Borrador verificado")
    assert all(method=="GET" or url.endswith("/oauth/v2/token") for (method,url),_ in s.calls)


def test_corrupt_pdf_readback_blocks_and_retry_only_reads(setup):
    args, config, day, create, read=setup
    corrupted=read.copy()
    corrupted[4]=Download(b"bad")
    s=Session(create+corrupted[:5]+read)
    box=ZohoDraftClient(config,s)
    assert run(*args,box,day,allow_submit=True,absence_reviewed=True).startswith("Revisión humana")
    assert run(*args,box,day,allow_submit=True,absence_reviewed=True).startswith("Borrador verificado")
    assert sum(m=="POST" and u.endswith("/messages") for (m,u),_ in s.calls)==1


def test_create_then_verify_and_retry_without_second_draft_post(setup):
    args, config, day, create, read=setup
    s=Session(create+read*2)
    for i in range(2):
        assert run(*args,ZohoDraftClient(config,s),day,allow_submit=True,absence_reviewed=True).startswith("Borrador verificado")
    posts=[kw["json"] for (method,url),kw in s.calls if method=="POST" and url.endswith("/messages")]
    assert len(posts)==1 and posts[0]["mode"]=="draft" and len(posts[0]["attachments"])==2


def test_reconcile_independent_reader_after_process_cut_without_second_post(setup, monkeypatch):
    args, config, day, create, _ = setup
    path, scope, proof, fields, docs = args
    at = datetime.combine(day, datetime.min.time(), ART)
    queue = Queue(path.parent)
    queue.stage(scope, proof, fields, docs, at)
    pin = queue._binding(scope, proof, fields)
    attempted = Session(create)
    writer = ZohoDraftClient(config, attempted)

    def cut(*_):
        raise KeyboardInterrupt

    monkeypatch.setattr(writer, "verify_draft", cut)
    with pytest.raises(KeyboardInterrupt):
        queue.tick(scope, proof, fields, writer, at, approved=pin, absence_reviewed=True)
    assert sum(m == "POST" and u.endswith("/messages") for (m, u), _ in attempted.calls) == 1

    key, version, _, _ = _prepare(scope, proof, fields, docs, day)
    result = FixtureDraftReadback(key, version, "456", "readback_verified")
    for changes in ({"message_id": "789"}, {"version": "old"}, {"obligation": "other"},
                    {"outcome": "readback_failed"}):
        assert not reconcile_fixture_readback(*args, day, replace(result, **changes))
    assert not reconcile_fixture_readback(*args, day, "readback_verified")
    assert reconcile_fixture_readback(*args, day, result)
    assert reconcile_fixture_readback(*args, day, result)

    blocked_network = Session([])
    resumed = Queue(path.parent)
    assert resumed.tick(scope, proof, fields, ZohoDraftClient(config, blocked_network), at,
                        approved=pin, absence_reviewed=True) == "Borrador verificado · no enviado"
    assert not blocked_network.calls
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT * FROM iva_draft").fetchall() == [
            (key, version, "456", "readback_verified")]


def test_timeout_requires_exact_reference_and_never_reposts(setup):
    args, config, day, create, read=setup
    s=Session(create[:-1]+[TimeoutError("fixture")]+read)
    for i in range(2):
        assert run(*args,ZohoDraftClient(config,s),day,allow_submit=True,absence_reviewed=True).startswith("Revisión humana")
    assert run(*args,ZohoDraftClient(config,s),day,existing_id="456").startswith("Borrador verificado")
    assert sum(m=="POST" and u.endswith("/messages") for (m,u),_ in s.calls)==1


def test_default_and_identity_or_document_mismatch_never_use_mailbox(setup):
    args, config, day, _, _=setup
    db,scope,proof,fields,docs=args
    s=Session([])
    mailbox=ZohoDraftClient(config,s)
    assert run(*args,mailbox,day).startswith("Revisión humana")
    for change in ((replace(scope,profile_id="DEMO-OTRA"),proof,fields,docs),
                   (scope,proof,dict(fields,email="otra@example.com"),docs),
                   (scope,proof,fields,dict(docs,ddjj=b"%PDF-other"))):
        with pytest.raises(ValueError):
            run(db,*change,mailbox,day,allow_submit=True,absence_reviewed=True)
    assert not s.calls


def test_payable_requires_fresh_unpaid_and_a_live_matching_vep(setup):
    from datetime import timedelta
    args, config, day, _, _=setup
    db,scope,proof,fields,docs=args
    docs=dict(docs,vep=b"%PDF-ticket")
    ready=replace(proof,balance="23,04",vep_amount="23,04",vep_number="999123456",vep_expires=day+timedelta(days=1),
                  reviewed_at=datetime.combine(day,datetime.min.time(),ART),
                  unpaid_verified_on=day,reviewed_hashes=tuple(sorted(
                      (k,sha256(v).hexdigest()) for k,v in docs.items())))
    fields=dict(fields,monto="23,04",resultado="A pagar")
    s=Session([])
    box=ZohoDraftClient(config,s)
    for p in (replace(ready,vep_expires=day),replace(ready,unpaid_verified_on=None),
              replace(ready,vep_amount="22,00"),replace(ready,vep_number=""),replace(ready,due=day-timedelta(days=1))):
        with pytest.raises(ValueError,match="vigencia"):
            run(db,scope,p,fields,docs,box,day,allow_submit=True,absence_reviewed=True)
    assert run(db,scope,ready,fields,docs,box,day).startswith("Revisión humana")
    assert not s.calls


def test_queue_restarts_with_private_artifacts_but_only_for_current_scope(setup):
    args,config,day,create,read=setup
    db,scope,proof,fields,docs=args
    queue=Queue(db.parent.resolve())
    at=datetime.combine(day,datetime.min.time(),ART)
    assert queue.stage(scope,proof,fields,docs,at)==queue.stage(scope,proof,fields,docs,at)
    assert queue.path.stat().st_mode & 0o777 == 0o600
    pin=queue._binding(scope,proof,fields)
    s=Session(create+read*2)
    mailbox=ZohoDraftClient(config,s)
    assert queue.tick(scope,proof,fields,mailbox,at).startswith("Bloqueado")
    assert queue.tick(scope,proof,fields,mailbox,at-timedelta(seconds=1),approved=pin)=="Programado"
    other=replace(scope,profile_id="DEMO-OTRA")
    assert queue.tick(other,replace(proof,scope=other),fields,mailbox,at,approved=pin).startswith("Bloqueado")
    assert not s.calls
    for i in range(2):
        assert Queue(db.parent.resolve()).tick(scope,proof,fields,mailbox,at,approved=pin,
            absence_reviewed=True).startswith("Borrador verificado")
    assert sum(m=="POST" and u.endswith("/messages") for (m,u),_ in s.calls)==1


def test_credit_has_no_vep_and_cannot_be_replaced_by_secondary_obligations(setup):
    args,config,day,_,_=setup
    db,scope,proof,fields,docs=args
    proof=replace(proof, credit="56,01")
    fields=dict(fields, resultado="Saldo a favor", monto="56,01",
                avisos=[{"impuesto":"IIBB","resultado":"A pagar"}])
    notice, _ = notice_from_evidence(scope,proof,fields,docs,day)
    assert "Saldo a favor: $ 56,01" in body_html(notice)
    assert "Agendar" not in body(notice) and "IIBB" not in notice_subject(notice)
    box=ZohoDraftClient(config,Session([]))
    for wrong in (replace(proof,vep_amount="56,01"),replace(proof,balance="56,01")):
        with pytest.raises(ValueError):
            run(db,scope,wrong,fields,docs,box,day,allow_submit=True,absence_reviewed=True)
    with pytest.raises(ValueError,match="saldo final"):
        run(db,scope,proof,dict(fields,resultado="Sin saldo",monto="0"),docs,box,day,
            allow_submit=True,absence_reviewed=True)


@pytest.mark.parametrize("legal_offset,expiry_offset", [(1,3),(3,1)])
def test_notice_distinguishes_legal_and_vep_deadline_and_agendas_earliest(setup, legal_offset, expiry_offset):
    args,_,day,_,_=setup
    _,scope,proof,fields,docs=args
    docs=dict(docs,vep=b"%PDF-ticket")
    proof=replace(proof,due=day+timedelta(days=legal_offset),balance="23,04",vep_amount="23,04",vep_number="999123456",
                  reviewed_at=datetime.combine(day,datetime.min.time(),ART),
                  vep_expires=day+timedelta(days=expiry_offset),unpaid_verified_on=day,
                  reviewed_hashes=tuple(sorted((k,sha256(v).hexdigest()) for k,v in docs.items())))
    notice,_=notice_from_evidence(scope,proof,dict(fields,monto="23,04",resultado="A pagar"),docs,day)
    for render in (body,body_html):
        assert "999123456" in render(notice)
        assert f"Vencimiento fiscal: {proof.due:%d/%m/%Y}" in render(notice)
        assert f"Expiración del VEP: {proof.vep_expires:%d/%m/%Y}" in render(notice)
    assert (day+timedelta(days=1)).strftime("%Y%m%d") in calendar_outputs(notice)[0]
    assert b"DTSTAMP:20261221T030000Z" in calendar_outputs(notice)[1]


def test_zoho_readback_checks_calendar_href_not_just_link_label():
    fields = dict(cliente="Demo", email="fixture@example.com", impuesto="IVA", periodo="2026-11",
                  monto="100,25", resultado="A pagar", vencimiento="23/12/2026", formato_aviso="tabla_vep",
                  numero_vep="999123456", marca_calendario="20261221T030000Z")
    config = ZohoConfig("fixture","fixture","fixture","123","fixture@example.com")
    pdf = ("vep.pdf", b"%PDF-test")
    attachments = [pdf, *calendar_attachments(fields)]
    replies = [
        Response({"access_token":"demo"}),
        Response({"data":[dict(folderType="Drafts",folderId="33")]}),
        Response({"data":dict(folderId="33",messageId="456",subject=notice_subject(fields),
                              toAddress=fields["email"],fromAddress=config.from_address)}),
        Response({"data":{"attachments":[dict(attachmentName=n,attachmentId=str(i))
                                         for i,(n,_) in enumerate(attachments,1)]}}),
        *[Download(v) for _,v in attachments],
    ]
    html = body_html(fields)
    verified = ZohoDraftClient(config,Session(replies+[Response({"data":{"content":html+"<br>Depto. Contable"}}),_signature_reply()]))
    assert verified.verify_draft("456",fields,[pdf])["attachments"]==2
    for bad in (html.replace("calendar.google.com","example.invalid"),
                html.replace("20261223","20261224")):
        client=ZohoDraftClient(config,Session(replies+[Response({"data":{"content":bad+"<br>Depto. Contable"}}),_signature_reply()]))
        with pytest.raises(ZohoDraftError,match="enlaces de calendario"):
            client.verify_draft("456",fields,[pdf])


def test_combined_notice_readback_and_durable_restart(tmp_path):
    from am_hub_fiscal_portable_journal import execute

    # Only the unprivileged claim/readback SQL branch. Real SQLite transactions
    # with new connections on restart; no PostgreSQL roles or external network.
    class Cursor:
        def __init__(self, cursor):
            self.cursor = cursor

        def execute(self, sql, params):
            self.cursor.execute(sql.replace("%s", "?"), params)

        def __getattr__(self, name):
            return getattr(self.cursor, name)

    class Connection:
        def __init__(self, db):
            self.db = db

        @contextmanager
        def cursor(self):
            yield Cursor(self.db.cursor())

    @contextmanager
    def connect():
        db = sqlite3.connect(tmp_path / "claim.sqlite")
        try:
            with db:
                yield Connection(db)
        finally:
            db.close()

    with connect() as db:
        db.db.execute("CREATE TABLE draft_claim (obligation TEXT PRIMARY KEY, revision TEXT NOT NULL,"
                      "state TEXT NOT NULL, message_id TEXT)")

    common = dict(periodo="2026-11", resultado="A pagar", monto="130,45",
                  marca_calendario="20261215T030000Z")
    items = [dict(common, impuesto="IVA", vencimiento="18/12/2026", numero_vep="3333"),
             dict(common, impuesto="IIBB", vencimiento="21/12/2026", numero_vep="4444"),
             dict(common, impuesto="Ganancias", resultado="Sin saldo", monto="0",
                  vencimiento="", numero_vep="")]
    fields = dict(cliente="Cliente ficticio", email="fixture@example.com", formato_aviso="tabla_vep", avisos=items)
    pdfs = [("iva.pdf", b"%PDF-demo-IVA"), ("iibb.pdf", b"%PDF-demo-IIB"), ("ganancias.pdf", b"%PDF-demo-GAN")]
    config = ZohoConfig("fixture", "fixture", "fixture", "123", "sender@example.com")
    message_id = "9876543210123456789"
    html = body_html(fields)
    urls = [escape(calendar_outputs(dict(row, cliente=fields["cliente"], email=fields["email"]))[0],
                   quote=True) for row in items[:2]]
    rows = html.split("<tbody>")[1].split("</tbody>")[0].split("</tr>")
    for row, label, due, url, stamp in zip(rows[:2], ("IVA","Ingresos brutos"),
            ("18/12/2026","21/12/2026"), urls, ("20261218","20261221")):
        assert f"<td>{label}</td>" in row and f"<td>{due}</td>" in row
        assert f'href="{url}"' in row and stamp in url
    assert "Sin saldo" in rows[2] and "href=" not in rows[2]
    assert all(f'scope="col">{label}<' in html
               for label in ("Impuesto", "Importe", "N.º de VEP", "Vencimiento", "Calendario"))
    ical = calendar_attachments(fields)
    assert len(ical) == 2
    files = pdfs + ical

    create = Session([
        Response({"access_token": "fixture"}),
        Response({"data": [dict(name="Contable", content="Depto. Contable")]}),
        *[Response({"data": dict(attachmentName=name, attachmentPath="fixture", storeName=name)})
          for name, _ in files],
        Response({"data": {"messageId": message_id}}),
    ])
    writer = ZohoDraftClient(config, create)

    def cut(identifier):
        assert identifier == message_id
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        execute(connect, "fixture-combinado", "revision-1",
                lambda: writer.create_draft(fields, pdfs)["message_id"], cut)
    posts = [kw["json"] for (method, url), kw in create.calls if method == "POST" and url.endswith("/messages")]
    assert len(posts) == 1 and posts[0]["mode"] == "draft"
    assert posts[0]["toAddress"] == fields["email"] and posts[0]["content"] == html + "<br>Depto. Contable"

    def readback(*, recipient=fields["email"], content=html, attachments=files):
        return Session([
            Response({"access_token": "fixture"}),
            Response({"data": [dict(folderType="Drafts", folderId="33")]}),
            Response({"data": dict(folderId="33", messageId=message_id, subject=notice_subject(fields),
                                   toAddress=recipient, fromAddress=config.from_address)}),
            Response({"data": {"attachments": [dict(attachmentName=name, attachmentId=str(i))
                                               for i, (name, _) in enumerate(files, 1)]}}),
            *[Download(payload) for _, payload in attachments],
            Response({"data": {"content": content + "<br>Depto. Contable"}}),
            _signature_reply(),
        ])

    def no_post():
        pytest.fail("El reinicio no debe volver a guardar el borrador")

    swapped = html.replace(urls[0], "temporary").replace(urls[1], urls[0]).replace("temporary", urls[1])
    for kwargs, error in [
        (dict(recipient="other@example.com"), "destinatarios"),
        (dict(content=swapped), "enlaces de calendario"),
        (dict(content=html.replace("130,45", "130,46", 1)), "contenido del borrador"),
        (dict(attachments=[(pdfs[0][0], b"%PDF-demo-XYZ"), *files[1:]]), "contenido descargado"),
    ]:
        reader = ZohoDraftClient(config, readback(**kwargs))
        with pytest.raises(ZohoDraftError, match=error):
            execute(connect, "fixture-combinado", "revision-1", no_post,
                    lambda identifier: reader.verify_draft(identifier, fields, pdfs))
    session = readback()
    reader = ZohoDraftClient(config, session)
    assert execute(connect, "fixture-combinado", "revision-1", no_post,
                   lambda identifier: reader.verify_draft(identifier, fields, pdfs)) == "draft_verified"
    assert all(method == "GET" or url.endswith("/oauth/v2/token") for (method, url), _ in session.calls)
    assert any(f"/messages/{message_id}/details" in url for (_, url), _ in session.calls)
    with connect() as db:
        assert db.db.execute("SELECT state,message_id FROM draft_claim").fetchall() == [("created", message_id)]


def test_payable_queue_to_zoho_http_contract_and_restart(setup):
    args, config, day, _, _ = setup
    db, scope, proof, fields, docs = args
    at = datetime.combine(day, datetime.min.time(), ART)
    docs = dict(docs, vep=b"%PDF-synthetic-VEP")
    proof = replace(proof, due=day+timedelta(days=1), balance="23,04", vep_amount="23,04",
                    vep_number="999123456", vep_expires=day+timedelta(days=2), reviewed_at=at,
                    unpaid_verified_on=day,
                    reviewed_hashes=tuple(sorted((k, sha256(v).hexdigest()) for k, v in docs.items())))
    fields = dict(fields, monto="23,04", resultado="A pagar")
    notice, _ = notice_from_evidence(scope, proof, fields, docs, day)
    attachments = [(f"{k.upper()} IVA {scope.period}.pdf", docs[k]) for k in sorted(docs)]
    attachments += calendar_attachments(notice)
    create = [
        Response({"access_token": "fixture"}),
        Response({"data": [dict(name="Contable", content="Depto. Contable")]}),
        *[Response({"data": dict(attachmentName=name, attachmentPath="fixture", storeName=name)})
          for name, _ in attachments],
        Response({"data": {"messageId": "456"}}),
    ]
    read = [
        Response({"access_token": "fixture"}),
        Response({"data": [dict(folderType="Drafts", folderId="33")]}),
        Response({"data": dict(folderId="33", messageId="456", subject=notice_subject(notice),
                               toAddress=scope.email, fromAddress=config.from_address)}),
        Response({"data": {"attachments": [dict(attachmentName=name, attachmentId=str(i))
                                           for i, (name, _) in enumerate(attachments, 1)]}}),
        *[Download(payload) for _, payload in attachments],
        Response({"data": {"content": body_html(notice) + "<br>Depto. Contable"}}),
        _signature_reply(),
    ]
    session = Session(create + read * 2)
    box = ZohoDraftClient(config, session)
    queue = Queue(db.parent.resolve())
    queue.stage(scope, proof, fields, docs, at)
    approval = queue._binding(scope, proof, fields)
    assert queue.tick(scope, proof, fields, box, at-timedelta(seconds=1), approved=approval) == "Programado"
    assert not session.calls
    for store in (queue, Queue(db.parent.resolve())):
        assert store.tick(scope, proof, fields, box, at, approved=approval,
                          absence_reviewed=True) == "Borrador verificado · no enviado"
    requests = [kw["json"] for (method, url), kw in session.calls if method=="POST" and url.endswith("/messages")]
    assert len(requests)==1 and requests[0]["mode"]=="draft" and len(requests[0]["attachments"])==4
    assert "999123456" in requests[0]["content"]
    assert "dates=20261222%2F20261223" in requests[0]["content"]


def test_reschedule_16_to_18_keeps_approval_and_fences_old_job(setup):
    import sqlite3
    args, config, day, create, read = setup
    db, scope, proof, fields, docs = args
    at16 = datetime(day.year, day.month, day.day, 16, tzinfo=ART)
    at18 = at16 + timedelta(hours=2)
    now = at16 - timedelta(hours=1)
    queue = Queue(db.parent.resolve())
    key = queue.stage(scope, proof, fields, docs, at16)
    pin = queue._binding(scope, proof, fields)
    with pytest.raises(ValueError):
        queue.reschedule(scope, replace(proof, due=proof.due+timedelta(days=1)), fields,
                         at18, expected_revision=1, now=now)
    assert queue.reschedule(scope, proof, fields, at18, expected_revision=1, now=now) == 2
    assert queue.reschedule(scope, proof, fields, at18, expected_revision=2, now=now) == 2
    with sqlite3.connect(queue.path) as conn:
        assert conn.execute("SELECT binding,at FROM job WHERE id=?", (key,)).fetchone() == (pin,at18.isoformat())
        assert conn.execute("SELECT revision,previous_at,scheduled_at,changed_at FROM agenda_revision").fetchall() == [
            (2,at16.isoformat(),at18.isoformat(),now.isoformat())]
    session = Session(create + read * 2)
    mailbox = ZohoDraftClient(config, session)
    def tick(time, revision):
        return Queue(db.parent.resolve()).tick(scope, proof, fields, mailbox, time,
                                                approved=pin, agenda_revision=revision, absence_reviewed=True)
    assert tick(at16,1) == "Bloqueado: revisión de agenda reemplazada"
    assert tick(at18,1) == "Bloqueado: revisión de agenda reemplazada"
    assert tick(at18-timedelta(seconds=1),2) == "Programado"
    assert not session.calls
    assert tick(at18,2) == tick(at18+timedelta(seconds=1),2) == "Borrador verificado · no enviado"
    posts = [kw["json"] for (method,url),kw in session.calls if method=="POST" and url.endswith("/messages")]
    assert len(posts)==1 and posts[0]["mode"]=="draft"
    with pytest.raises(ValueError):
        queue.reschedule(scope, proof, fields, at18+timedelta(hours=1), expected_revision=2, now=at18)


def test_private_zoho_worker_checks_grant_and_binds_account_before_write(setup, monkeypatch):
    from am_hub_zoho_worker import DraftGrant, private_worker_mailbox
    args, config, day, create, read = setup
    db, scope, proof, fields, docs = args
    notice,_ = notice_from_evidence(scope,proof,fields,docs,day)
    pdfs = [(f"{k.upper()} IVA {scope.period}.pdf",docs[k]) for k in sorted(docs)]
    grant = DraftGrant.reviewed(config.account_id,config.from_address,scope.email,notice,pdfs)
    monkeypatch.delenv("AMHUB_FISCAL_ZOHO_WORKER",raising=False)
    with pytest.raises(ZohoDraftError,match="desactivado"):
        private_worker_mailbox(config,grant,session=Session([]))
    monkeypatch.setenv("AMHUB_FISCAL_ZOHO_WORKER","1")
    incorrect = Session([create[0],Response({"data":[dict(accountId=config.account_id,
        primaryEmailAddress="other@example.com",mailboxStatus="enabled")]})])
    client = private_worker_mailbox(config,grant,session=incorrect)
    with pytest.raises(ZohoDraftError,match="revisión"):
        client.create_draft(dict(notice,email="other@example.com"),pdfs)
    with pytest.raises(ZohoDraftError,match="revisión"):
        client.create_draft(notice,pdfs[:-1])
    assert not incorrect.calls
    with pytest.raises(ZohoDraftError,match="remitente principal"):
        client.create_draft(notice,pdfs)
    assert len(incorrect.calls)==2
    account = Response({"data":[dict(accountId=config.account_id,
        primaryEmailAddress=config.from_address,mailboxStatus="enabled")]})
    session = Session([create[0],account,*create[1:]]+[read[0],account,*read[1:]]*2)
    client = private_worker_mailbox(config,grant,session=session)
    for _ in range(2):
        assert run(*args,client,day,absence_reviewed=True,allow_submit=True)=="Borrador verificado · no enviado"
    posts = [kw["json"] for (method,url),kw in session.calls if method=="POST" and url.endswith("/messages")]
    assert len(posts)==1 and posts[0]["toAddress"]==scope.email and posts[0]["mode"]=="draft"


def test_private_zoho_worker_rejects_out_of_scope_transport_before_http(setup, monkeypatch):
    from am_hub_zoho_worker import DraftGrant, private_worker_mailbox
    args, config, _, _, _ = setup
    scope = args[1]
    monkeypatch.setenv("AMHUB_FISCAL_ZOHO_WORKER", "1")
    session = Session([])
    grant = DraftGrant.reviewed(config.account_id, config.from_address, scope.email, {}, ())
    box = private_worker_mailbox(config, grant, session=session)
    account = config.mail_url + "/api/accounts/" + config.account_id
    draft = dict(mode="draft", fromAddress=config.from_address, toAddress=scope.email,
                 subject="Fixture", content="", mailFormat="html", attachments=[])
    for method, url, kwargs in [
        ("GET", "https://example.com/api/accounts", {}),
        ("GET", account + "/messages/search", {}),
        ("GET", config.mail_url + "/api/accounts/456/folders/33/messages/1/details", {}),
        ("POST", account + "/messages", {"json": dict(draft, mode="send")}),
        ("POST", account + "/messages", {"json": dict(draft, toAddress="other@example.com")}),
        ("POST", account + "/messages", {"json": dict(draft, bccAddress="other@example.com")}),
        ("POST", account + "/messages", {"json": draft, "params": {"mode": "send"}}),
        ("POST", account + "/messages/1", {"json": draft}),
    ]:
        with pytest.raises(ZohoDraftError, match="fuera del alcance"):
            box._request(method, url, **kwargs)
    with pytest.raises(ZohoDraftError, match="Descarga fuera"):
        box._verify_attachment(account + "/messages/1/attachments/2", {}, b"fixture")
    assert not session.calls


@pytest.mark.parametrize("tax", ["IVA", "Ingresos Brutos · ARBA Local", "Ingresos Brutos · Convenio Multilateral CM03"])
@pytest.mark.parametrize("result", ["Sin saldo", "Saldo a favor", "A pagar"])
def test_exact_rest_readback_declines_added_or_hidden_content_for_every_route(tax, result):
    fields = dict(cliente="Fixture", email="fixture@example.com", impuesto=tax, periodo="2026-11",
                  monto="0" if result == "Sin saldo" else "123,45", resultado=result,
                  vencimiento="23/12/2026" if result == "A pagar" else "", formato_aviso="tabla_vep",
                  numero_vep="999123456" if result == "A pagar" else "", marca_calendario="20261221T030000Z")
    config = ZohoConfig("fixture","fixture","fixture","123","fixture@example.com")
    pdfs = [("ddjj.pdf", b"%PDF-fixture-DDJJ"),("acuse.pdf", b"%PDF-fixture-acuse")]
    if result == "A pagar":
        pdfs.append(("vep.pdf",b"%PDF-fixture-VEP"))
    files=pdfs+calendar_attachments(fields)
    html = body_html(fields)+"<br>Depto. Contable"
    def mailbox(body, recipient=fields["email"], ids=None, signature=None):
        return Session([Response({"access_token":"fixture"}),
            Response({"data":[dict(folderType="Drafts",folderId="33")]}),
            Response({"data":dict(folderId="33",messageId="456",subject=notice_subject(fields),
                toAddress=recipient,fromAddress=config.from_address)}),
            Response({"data":{"attachments":[dict(attachmentName=n,attachmentId=str(i))
                for (n,_),i in zip(files,ids or range(1,len(files)+1))]}}),
            *[Download(v) for _,v in files], Response({"data":{"content":body}}),
            signature or _signature_reply()])
    session=mailbox(html,recipient="Fixture <fixture@example.com>")
    assert ZohoDraftClient(config,session).verify_draft("456",fields,pdfs)["attachments"] == len(files)
    for body in (html+"<p>Importe adicional $999</p>", "<p>Otro cliente</p>"+html,
                 html.replace("<p>","<p style=\"display:none\">",1),
                 html.replace("Depto. Contable","Depto. Contable — otros datos"),
                 html.removesuffix("<br>Depto. Contable"), html+"<img src=\"https://example.invalid/x\">",
                 html.replace("Saludos!","Saludos!<a href=\"https://example.invalid/x\">x</a>")):
        with pytest.raises(ZohoDraftError):
            ZohoDraftClient(config,mailbox(body)).verify_draft("456",fields,pdfs)
    for recipient in ("fixture@example.com,", "fixture@example.com;", "fixture@example.com <fixture@example.com>",
                      "fixture@example.com\r\n", "Fixture <fixture@example.com>, other@example.com"):
        with pytest.raises(ZohoDraftError,match="destinatarios"):
            ZohoDraftClient(config,mailbox(html,recipient=recipient)).verify_draft("456",fields,pdfs)
    with pytest.raises(ZohoDraftError,match="repetidos"):
        ZohoDraftClient(config,mailbox(html,ids=[1]*len(files))).verify_draft("456",fields,pdfs)
    with pytest.raises(ZohoDraftError,match="firma Contable"):
        ZohoDraftClient(config,mailbox(html,signature=Response({"data":[]}))).verify_draft("456",fields,pdfs)
    with pytest.raises(ZohoDraftError,match="firma Contable"):
        ZohoDraftClient(config,mailbox(html,signature=Response({"data":[dict(name="Contable",
            content="Depto. Contable — firma nueva")]}))).verify_draft("456",fields,pdfs)
    assert all(method == "GET" or url.endswith("/oauth/v2/token") for (method,url),_ in session.calls)


def test_ambiguous_readback_does_not_recreate_after_modified_body(setup):
    args, config, day, create, read = setup
    wrong = read.copy()
    wrong[-2] = Response({"data":{"content":read[-2].body["data"]["content"] + "<p>Otro importe</p>"}})
    s=Session(create+wrong+read)
    box=ZohoDraftClient(config,s)
    assert run(*args,box,day,allow_submit=True,absence_reviewed=True).startswith("Revisión humana")
    assert run(*args,box,day,allow_submit=True,absence_reviewed=True).startswith("Borrador verificado")
    assert sum(method=="POST" and url.endswith("/messages") for (method,url),_ in s.calls)==1


def test_documented_provider_wrapping_the_entire_body_not_a_substring():
    from am_hub_zoho_drafts import _exact_or_wrapped_html
    expected='<p>IVA $123,45</p><table><tr><td>A pagar</td><td>23/12</td></tr></table><br>Depto. Contable'
    wrapped='<meta content="text/html;charset=UTF-8"><div style="font-family:Arial;font-size:12pt">'+expected.replace('IVA $123,45','<span style="font-family: Arial">IVA</span> $123,45')+'</div>'
    assert _exact_or_wrapped_html(wrapped,expected)
    for altered in (wrapped.replace('font-size:12pt','display:none'),
                    wrapped.replace('font-family: Arial','visibility:hidden'),
                    wrapped.replace('A pagar','A pagar '),
                    wrapped.replace('<td>23/12','<td colspan="2">23/12'),
                    wrapped.replace('</div>','<p>Otra deuda</p></div>'),
                    wrapped.replace('</div>','<img src="https://example.invalid/x"></div>'),
                    wrapped.replace('</div>','<!--texto--></div>'),
                    wrapped.replace('</div>','</div><p>Otro cliente</p>'),
                    wrapped.replace('</div>','</span>')):
        assert not _exact_or_wrapped_html(altered,expected)


def test_wrappers_cannot_activate_existing_css_or_html_nonvoid_self_closing():
    from am_hub_zoho_drafts import _exact_or_wrapped_html
    expected='<p>IVA $123,45</p><br><style>.secret{display:none}#off{visibility:hidden}</style>Depto. Contable'
    assert _exact_or_wrapped_html(expected,expected)
    assert not _exact_or_wrapped_html('<div>'+expected+'</div>',expected)
    for observed in (expected.replace('IVA $123,45','<span class="secret">IVA $123,45</span>'),
                     '<div id="off">'+expected+'</div>',
                     expected.replace('IVA $123,45','<span class="secret"/>IVA $123,45'),
                     expected.replace('IVA $123,45','<span style="font-size:12pt"/>IVA $123,45'),
                     '<span>'+expected+'</span>'):
        assert not _exact_or_wrapped_html(observed,expected)


@pytest.mark.parametrize("css,decorate", [
    ('<style>span{display:none}</style>',lambda v:v.replace('IVA $123,45','<span>IVA $123,45</span>')),
    ('<style>div p{display:none}</style>',lambda v:'<div>'+v+'</div>'),
    ('<style>[style]{visibility:hidden}</style>',lambda v:v.replace('IVA $123,45','<span style="font-size:12pt">IVA $123,45</span>')),
    ('<link rel="stylesheet" href="https://example.invalid/s.css"/>',lambda v:'<div>'+v+'</div>'),
    ('<iframe src="https://example.invalid/"/>',lambda v:'<div>'+v+'</div>'),
])
def test_nonexact_readback_with_active_template_requires_exact_bytes(css,decorate):
    from am_hub_zoho_drafts import _exact_or_wrapped_html
    expected='<p>IVA $123,45</p><br>'+css+'Depto. Contable'
    assert _exact_or_wrapped_html(expected,expected)
    assert not _exact_or_wrapped_html(decorate(expected),expected)
