from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
import os
import sqlite3
import threading

import pytest

from am_hub_fiscal_draft_pipeline import obligation_id
from am_hub_fiscal_manual_draft_fixture import FixtureApproval, FixtureMailbox, _expected, rehearse
from am_hub_fiscal_portable_journal import claim
from am_hub_fiscal_reviewed_notice import review
from test_fiscal_reviewed_notice import setup

ROOT=Path(__file__).resolve().parents[1]
DDL=(ROOT/"deploy/portable_worker/fixture_schema.sql").read_text()


@pytest.fixture(params=["sqlite", "postgres"])
def store(request,tmp_path):
    if request.param=="sqlite":
        file=tmp_path/"shared.sqlite"
        with sqlite3.connect(file) as db:
            db.executescript(DDL)
        class Cursor:
            def __init__(self,c): self.c=c
            def execute(self,sql,params): self.c.execute(sql.replace("%s","?"),params); return self
            def __getattr__(self,name): return getattr(self.c,name)
        class Connection:
            def __init__(self,db): self.db=db
            @contextmanager
            def cursor(self):
                yield Cursor(self.db.cursor())
        @contextmanager
        def connect():
            db=sqlite3.connect(file,timeout=10)
            try:
                with db: yield Connection(db)
            finally: db.close()
        def rows():
            with sqlite3.connect(file) as db: return db.execute("SELECT * FROM draft_claim").fetchall()
        yield connect,rows
        return
    port=os.getenv("AMHUB_TEST_FISCAL_POSTGRES_PORT","")
    if not port:
        pytest.skip("Requiere PostgreSQL efímero de CI.")
    assert port.isdecimal() and 1<=int(port)<=65535
    import psycopg
    from uuid import uuid4
    schema="manual_draft_fixture_"+uuid4().hex
    def pg():
        return psycopg.connect(host="127.0.0.1",port=int(port),dbname="fiscal_fixture",user="fiscal_fixture",
                               password="fiscal_fixture",connect_timeout=2,
                               options="-c lock_timeout=5s -c statement_timeout=15s")
    with pg() as db:
        assert db.execute("SELECT current_database(),current_user").fetchone()==("fiscal_fixture","fiscal_fixture")
        db.execute("CREATE SCHEMA "+schema)
        db.execute("SET LOCAL search_path TO "+schema)
        db.execute(DDL,prepare=False)
    @contextmanager
    def connect():
        with pg() as db:
            db.execute("SET LOCAL search_path TO "+schema)
            yield db
    def rows():
        with connect() as db: return db.execute("SELECT * FROM draft_claim").fetchall()
    try:
        yield connect,rows
    finally:
        with pg() as db: db.execute("DROP SCHEMA "+schema+" CASCADE")


@pytest.fixture
def candidate(tmp_path):
    folder=tmp_path/"archive";folder.mkdir(mode=0o700)
    _,now,_=setup(folder,("IVA","NACIONAL"),"credit")
    status,packet=review(folder,now=now,fixture=True)
    approval=FixtureApproval(packet.revision,packet.case_pin,now,now+timedelta(minutes=14))
    return folder,status,packet,approval,now


def dispatch(store,candidate,box):
    folder,status,packet,approval,now=candidate
    return rehearse(store[0],folder,status,packet,approval,box,now)


def test_two_sessions_compete_same_scope_and_restart(store,candidate,monkeypatch):
    box=FixtureMailbox()
    waiting,release=threading.Event(),threading.Event()
    real=box.save
    def slow(packet):
        waiting.set(); assert release.wait(5); return real(packet)
    monkeypatch.setattr(box,"save",slow)
    with ThreadPoolExecutor(2) as workers:
        one=workers.submit(dispatch,store,candidate,box)
        assert waiting.wait(5)
        two=workers.submit(dispatch,store,candidate,box)
        try:
            assert two.result(timeout=5)=="uncertain_no_retry"
        finally: release.set()
        assert one.result(timeout=5)=="draft_verified_no_send"
    assert dispatch(store,candidate,box)=="draft_verified_no_send"
    assert box.posts==1 and len(store[1]())==1 and store[1]()[0][2:]==("created","1001")


@pytest.mark.parametrize("mode",["timeout_after","cut_after","bad_id","timeout_before"])
def test_unknown_outcome_recover_exact_or_never_repeat(store,candidate,mode):
    box=FixtureMailbox();box.mode=mode
    if mode=="cut_after":
        with pytest.raises(KeyboardInterrupt): dispatch(store,candidate,box)
    else: assert dispatch(store,candidate,box)=="uncertain_no_retry"
    box.mode="normal"
    expected="uncertain_no_retry" if mode=="timeout_before" else "draft_verified_no_send"
    assert dispatch(store,candidate,box)==expected
    assert box.posts==1
    if mode!="timeout_before":
        assert store[1]()[0][2:]==("created","1001")
    else:
        assert store[1]()[0][2:]==("uncertain",None)


def test_stale_claim_with_empty_folders_is_not_authorization_to_post(store,candidate):
    _,_,packet,_,_=candidate;key=obligation_id(packet.scope)
    assert claim(store[0],key,packet.revision)[0]=="create"
    box=FixtureMailbox()
    assert dispatch(store,candidate,box)=="uncertain_no_retry"
    assert box.posts==0 and store[1]()[0][2:]==("pending",None)


@pytest.mark.parametrize("altered",["recipient","sender","account","subject","html","attachments","revision"])
def test_exact_existing_draft_requires_every_binding(store,candidate,altered):
    _,_,packet,_,_=candidate
    box=FixtureMailbox();record=_expected(packet,"42")
    bad=() if altered=="attachments" else "different"
    box.drafts["42"]=replace(record,**{altered:bad})
    assert dispatch(store,candidate,box)=="draft_content_mismatch_review_only"
    assert not store[1]() and box.posts==0


def test_sent_multiple_or_incomplete_preflight_never_creates_or_claims(store,candidate):
    _,_,packet,_,_=candidate;box=FixtureMailbox()
    box.sent["1"]=_expected(packet,"1")
    assert dispatch(store,candidate,box)=="prior_sent_review_only"
    box.sent.clear();box.complete=False
    assert dispatch(store,candidate,box)=="mailbox_review_incomplete"
    box.complete=True;box.drafts={i:_expected(packet,i) for i in ("1","2")}
    assert dispatch(store,candidate,box)=="multiple_drafts_review_only"
    assert box.posts==0 and not store[1]()
    del box.drafts["2"]
    assert dispatch(store,candidate,box)=="draft_verified_no_send"
    assert store[1]()[0][2:]==("created","1") and box.posts==0
    box.sent["1"]=box.drafts.pop("1")
    assert dispatch(store,candidate,box)=="prior_sent_review_only"
    assert box.posts==0


def test_existing_journal_never_replaces_id_even_when_same_content(store,candidate):
    _,_,packet,_,_=candidate;box=FixtureMailbox()
    assert dispatch(store,candidate,box)=="draft_verified_no_send"
    box.drafts={"2":_expected(packet,"2")}
    assert dispatch(store,candidate,box)=="different_record_review_only"
    assert store[1]()[0][2:]==("created","1001") and box.posts==1


def test_scope_revision_expiry_and_forged_packet_fail_before_claim(store,candidate):
    folder,status,packet,approval,now=candidate;box=FixtureMailbox()
    for wrong in (replace(approval,revision="wrong"),replace(approval,scope_pin="wrong"),
                  replace(approval,valid_until=now),replace(approval,valid_until=now+timedelta(hours=1))):
        with pytest.raises(ValueError): rehearse(store[0],folder,status,packet,wrong,box,now)
    for wrong in (replace(packet,scope=replace(packet.scope,email="other@example.com")),
                  replace(packet,scope=replace(packet.scope,period="2026-12")),
                  replace(packet,html=packet.html+"x"),replace(packet,attachments=())):
        with pytest.raises(ValueError): rehearse(store[0],folder,status,wrong,approval,box,now)
    assert not store[1]() and box.posts==0
    key=obligation_id(packet.scope)
    claim(store[0],key,"a"*64)
    assert dispatch(store,candidate,box)=="revision_conflict_review_only" and box.posts==0


def test_recovery_races_with_original_ack_same_record_only(store,candidate,monkeypatch):
    box=FixtureMailbox();saved,release=threading.Event(),threading.Event();real=box.save
    def delayed_ack(packet):
        ident=real(packet);saved.set();assert release.wait(5);return ident
    monkeypatch.setattr(box,"save",delayed_ack)
    with ThreadPoolExecutor(2) as workers:
        first=workers.submit(dispatch,store,candidate,box)
        assert saved.wait(5)
        try:
            assert workers.submit(dispatch,store,candidate,box).result(timeout=5)=="draft_verified_no_send"
        finally: release.set()
        assert first.result(timeout=5)=="draft_verified_no_send"
    assert box.posts==1 and store[1]()[0][2:]==("created","1001")


def test_existing_exact_record_changed_between_reviews_is_not_adopted(store,candidate,monkeypatch):
    _,_,packet,_,_=candidate;box=FixtureMailbox();box.drafts["12"]=_expected(packet,"12")
    real=box.lookup;calls=0
    def replaced(key):
        nonlocal calls
        calls+=1
        if calls==2: box.drafts={"13":_expected(packet,"13")}
        return real(key)
    monkeypatch.setattr(box,"lookup",replaced)
    assert dispatch(store,candidate,box)=="different_record_review_only"
    assert box.posts==0 and store[1]()[0][2:]==("pending",None)


def test_changed_original_evidence_or_target_never_claims(store,candidate):
    folder,status,packet,approval,now=candidate; box=FixtureMailbox()
    from test_fiscal_reviewed_notice import dump
    import json
    target=json.loads((folder/"notice-target.json").read_text())
    dump(folder,"notice-target.json",dict(target,recipient="other@example.com"))
    with pytest.raises(ValueError): dispatch(store,candidate,box)
    dump(folder,"notice-target.json",target)
    (folder/"ddjj.pdf").write_bytes(b"%PDF-fixture-changed")
    with pytest.raises((ValueError,RuntimeError)): dispatch(store,candidate,box)
    assert not store[1]() and box.posts==0
