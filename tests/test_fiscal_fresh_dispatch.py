from dataclasses import replace
from datetime import date, datetime, timedelta
from hashlib import sha256
import sqlite3

from am_hub_fiscal_dispatch import ART, FixtureDispatchOrder, Queue
from am_hub_fiscal_draft_pipeline import Evidence, FixtureMailbox, Scope


def test_current_card_and_approval_gate_before_existing_queue_claim(tmp_path):
    root = tmp_path.resolve()
    root.chmod(0o700)
    queue = Queue(root)
    now = datetime(2026,12,21,10,tzinfo=ART)
    scope = Scope("DEMO-FICHA","00000000019","2026-11","1","fixture@example.com")
    docs = {"ddjj":b"%PDF-DEMO-declaration","acuse":b"%PDF-DEMO-receipt"}
    proof = Evidence(scope,"999999991",date(2026,12,23),"0",
                     tuple(sorted((k,sha256(v).hexdigest()) for k,v in docs.items())),True)
    fields = dict(cliente="Fixture",email=scope.email,monto="0",resultado="Sin saldo")
    ident = queue.stage(scope,proof,fields,docs,now-timedelta(minutes=1))
    pin = queue._binding(scope,proof,fields)
    order = FixtureDispatchOrder("DEMO-CARD","r1",ident,pin,1)
    mailbox = FixtureMailbox()
    def run(order=order, clock=now):
        return Queue(root).tick(scope,proof,fields,mailbox,clock,approved=pin,
                                absence_reviewed=True,_fixture_order=order)
    assert run().endswith("no disponible")
    with sqlite3.connect(queue.path) as db:
        db.execute("CREATE TABLE fixture_current_card(id TEXT PRIMARY KEY, revision TEXT, obligation TEXT, state TEXT)")
        db.execute("CREATE TABLE fixture_current_approval(obligation TEXT PRIMARY KEY, card TEXT, card_revision TEXT,"
                   "content TEXT, agenda INTEGER, opens_at TEXT, ends_at TEXT, revoked INTEGER)")
        db.execute("INSERT INTO fixture_current_card VALUES (?,?,?,?)",(order.card,"r2",ident,"Pendiente"))
        db.execute("INSERT INTO fixture_current_approval VALUES (?,?,?,?,?,?,?,0)",
                   (ident,order.card,"r1",pin,1,(now-timedelta(minutes=5)).isoformat(),
                    (now+timedelta(minutes=5)).isoformat()))
    assert run().endswith("revisión vigente distinta")
    assert run(replace(order,card="DEMO-OTHER")).endswith("revisión vigente distinta")
    with sqlite3.connect(queue.path) as db:
        db.execute("UPDATE fixture_current_card SET revision='r1',state='Finalizada'")
    assert run().endswith("cerrada o no habilitada")
    with sqlite3.connect(queue.path) as db:
        db.execute("UPDATE fixture_current_card SET state='Pendiente'")
        db.execute("UPDATE fixture_current_approval SET revoked=1")
    assert run().endswith("aprobación exacta no vigente")
    assert not mailbox.drafts
    with sqlite3.connect(queue.path) as db:
        assert db.execute("SELECT state FROM job WHERE id=?",(ident,)).fetchone() == ("scheduled",)
        db.execute("UPDATE fixture_current_approval SET revoked=0,ends_at=?",
                   ((now+timedelta(days=4)).isoformat(),))
    assert run(clock=now+timedelta(days=3)).endswith("vencimiento legal superado")
    assert run() == "Borrador verificado · no enviado"
    assert run() == "Borrador verificado · no enviado"
    assert len(mailbox.drafts) == 1
    with sqlite3.connect(queue.path) as db:
        db.execute("UPDATE fixture_current_card SET revision='r3'")
    assert run().endswith("revisión vigente distinta")
    assert len(mailbox.drafts) == 1
