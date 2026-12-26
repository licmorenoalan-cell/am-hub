from copy import deepcopy
from datetime import date,datetime,timezone,timedelta
from io import BytesIO
import json,os,stat,subprocess,sys
from pathlib import Path

import pytest

from am_hub_fiscal_drive_acquisition import (
    REQUEST_FORMAT,GRANT_FORMAT,READ_SCOPE,FOLDER,SHORTCUT,Scope,
    DriveV3ReadHTTP,DriveReadError,AcquisitionBlocked,parse_read_grant,acquire,month_name,grant_from_fd,
)
from am_hub_fiscal_drive_purchases import POLICY_NAME,pin,review_packet
from test_fiscal_drive_purchases import (
    OWNER,OTHER,PERIOD,DAY,CLIENT,PROFILE,FOLDER as ROOT,policy,arca_zip,pdf_bytes,text_fields,write_private,encode,
)


def meta(file_id,name,mime,*,parent=None,drive=None,raw=None,version="1",download=True,list_children=None):
    from hashlib import md5,sha1,sha256
    out=dict(id=file_id,name=name,mimeType=mime,trashed=False,version=version,modifiedTime="2027-01-03T00:00:00.000Z",
             capabilities=dict(canDownload=download,canListChildren=mime==FOLDER if list_children is None else list_children))
    if parent is not None:out["parents"]=[parent]
    if drive:out["driveId"]=drive
    if raw is not None:
        out.update(size=str(len(raw)),headRevisionId=f"revision-{file_id}-{version}",
                   md5Checksum=md5(raw,usedforsecurity=False).hexdigest(),sha1Checksum=sha1(raw,usedforsecurity=False).hexdigest(),
                   sha256Checksum=sha256(raw).hexdigest())
    return out


class Fixture:
    """No actual credential/network; exercises Drive documented response shapes."""
    def __init__(self,*,shared=False,payload=None):
        self.drive="shared-drive-demo" if shared else None
        self.payload=payload or pdf_bytes(text_fields())
        self.root=meta(ROOT,"Facturas Recibidas",FOLDER,drive=self.drive)
        self.month=meta("month","2026.12 Diciembre",FOLDER,parent=ROOT,drive=self.drive)
        self.other=meta("other-month","2026.11 Noviembre",FOLDER,parent=ROOT,drive=self.drive)
        self.child=meta("child","Nota de crédito",FOLDER,parent="month",drive=self.drive)
        self.invoice=meta("a","Factura.pdf","application/pdf",parent="child",drive=self.drive,raw=self.payload)
        self.objects={x["id"]:x for x in (self.root,self.month,self.other,self.child,self.invoice)}
        self.pages={ROOT:[dict(files=[self.month,self.other])],
                    "month":[dict(files=[],nextPageToken="continue"),dict(files=[self.child])],
                    "child":[dict(files=[self.invoice])]}
        self.calls=[];self.rounds={};self.meta_sequences={};self.media_override={};self.pages_final={}

    def metadata(self,id):
        self.calls.append(("get",id))
        sequence=self.meta_sequences.get(id)
        if sequence:
            result=sequence.pop(0)
        else:result=self.objects.get(id,DriveReadError(404))
        if isinstance(result,Exception):raise result
        return deepcopy(result)

    def page(self,id,drive,page_token):
        self.calls.append(("list",id,drive,page_token))
        if page_token is None:self.rounds[id]=self.rounds.get(id,0)+1
        pages=self.pages_final.get(id,self.pages[id]) if self.rounds[id]>1 else self.pages[id]
        result=pages[0 if page_token is None else 1]
        if isinstance(result,Exception):raise result
        return deepcopy(result)

    def media(self,id,size,mime):
        self.calls.append(("media",id,size,mime))
        result=self.media_override.get(id,self.payload)
        if isinstance(result,Exception):raise result
        return result


def request(tmp_path,decision="drive",*,arpa=True):
    p=tmp_path/"policy";p.mkdir(mode=0o700)
    src=tmp_path/"original";src.mkdir(mode=0o700)
    destination=tmp_path/"dest";destination.mkdir(mode=0o700)
    raw=policy(decision);write_private(p,POLICY_NAME,raw)
    a=None
    if arpa:
        z=arca_zip();write_private(src,"compras.zip",z)
        a=dict(local_name="compras.zip",sha256=pin(z),provenance="official_zip",observed_on=DAY.isoformat(),coverage="complete")
    req=dict(format=REQUEST_FORMAT,client=CLIENT,profile=PROFILE,cuit=OWNER,period=PERIOD,policy_sha256=pin(raw),arca=a)
    return p,src,destination/"capture",req


def go(p,s,out,req,fixture,*,today=DAY):
    return acquire(encode(req),policy_dir=p,source_dir=s,output_dir=out,
                   transport_factory=lambda scope:fixture,today=today)


def report(p,out):
    return review_packet(p,out,(out/"revision-compras-drive.json").read_bytes(),policy_dir=p,today=DAY)


def assert_safe(result):
    assert not result["authority_verified"] and not result["fiscal_writes"] and not result["external_writes"]
    assert result["presentacion_allowed"] is False
    assert OWNER not in str(result) and CLIENT not in str(result)


@pytest.mark.parametrize("shared",[False,True])
def test_actual_capture_builder_review_end_to_end(tmp_path,shared):
    p,s,out,req=request(tmp_path);fixture=Fixture(shared=shared)
    result=go(p,s,out,req,fixture);assert_safe(result)
    assert result["disposition"]=="captured_originals",result
    assert result["original_files"]==1 and result["coverage_claim"]=="observed_complete"
    assert result["transport"]=="injected_transport_unverified"
    assert ("list","month",fixture.drive,"continue") in fixture.calls
    assert [c[1] for c in fixture.calls if c[0]=="media"]==["a"]
    assert stat.S_IMODE(out.stat().st_mode)==0o700
    assert all(stat.S_IMODE(f.stat().st_mode)==0o600 for f in out.iterdir())
    metadata=json.loads((out/"captura.json").read_bytes())
    manifest=json.loads((out/"revision-compras-drive.json").read_bytes())
    evidence=json.loads((out/"evidencia-drive-adquisicion.json").read_bytes())
    assert manifest["drive"]["acquisition_evidence"]["sha256"]==pin((out/"evidencia-drive-adquisicion.json").read_bytes())
    assert evidence["scope"]["folder"]==ROOT and evidence["files"]["a"]["sha256"]==pin(fixture.payload)
    assert (out/metadata["drive"]["files"][0]["local_name"]).read_bytes()==fixture.payload
    result=report(p,out)
    assert result["matched_documentary"]==1 and result["disposition"]=="documentary_comparison_only"
    assert result["acquisition_transport"]=="injected_transport_unverified"


@pytest.mark.parametrize("decision",["official_only","pending"])
def test_policy_before_transport(tmp_path,decision):
    p,s,out,req=request(tmp_path,decision)
    result=acquire(encode(req),policy_dir=p,source_dir=s,output_dir=out,
                   transport_factory=lambda _:pytest.fail("unexpected auth or API access"),today=DAY)
    assert_safe(result);assert not out.exists()
    assert result["disposition"]==("drive_not_required_explicit" if decision=="official_only" else "confirm_client_source_policy")


def test_open_month_rejected_before_transport(tmp_path):
    p,s,out,req=request(tmp_path)
    result=acquire(encode(req),policy_dir=p,source_dir=s,output_dir=out,
                   transport_factory=lambda _:pytest.fail("unexpected API"),today=date(2026,12,26))
    assert result["disposition"]=="period_not_closed" and not out.exists()


@pytest.mark.parametrize("which",["duplicate","shortcut","partial","loose","cycle"])
def test_month_selection_exact_no_downloads(tmp_path,which):
    p,s,out,req=request(tmp_path);fixture=Fixture()
    if which=="duplicate":fixture.pages[ROOT][0]["files"].append(meta("dup",fixture.month["name"],FOLDER,parent=ROOT))
    if which=="shortcut":fixture.pages[ROOT][0]["files"].append(meta("shortcut",fixture.month["name"],SHORTCUT,parent=ROOT))
    if which=="partial":fixture.pages[ROOT][0]["incompleteSearch"]=True
    if which=="loose":fixture.pages[ROOT][0]["files"][0]["name"]="2026.12 Diciembre - copia"
    if which=="cycle":fixture.pages[ROOT]=[dict(files=[fixture.month],nextPageToken="x"),dict(files=[],nextPageToken="x")]
    result=go(p,s,out,req,fixture);assert not out.exists() and not any(c[0]=="media" for c in fixture.calls)
    assert result["disposition"] in ("month_folder_missing_or_ambiguous","month_parent_listing_partial")


def test_shared_folder_wrong_parent_never_accessed(tmp_path):
    p,s,out,req=request(tmp_path);fixture=Fixture(shared=True)
    wrong=meta("wrong","Invoice.pdf","application/pdf",parent="outside",drive=fixture.drive,raw=fixture.payload)
    fixture.pages["child"][0]["files"].append(wrong)
    result=go(p,s,out,req,fixture)
    assert result["disposition"]=="capture_partial"
    assert not any(c[0] in ("media","get") and c[1]=="wrong" for c in fixture.calls)


def test_shortcut_and_google_doc_not_followed(tmp_path):
    p,s,out,req=request(tmp_path);fixture=Fixture()
    fixture.pages["child"][0]["files"].extend([meta("shortcut","shortcut.pdf",SHORTCUT,parent="child"),
        meta("sheet","Listado","application/vnd.google-apps.spreadsheet",parent="child")])
    result=go(p,s,out,req,fixture)
    assert result["disposition"]=="capture_partial" and result["reasons"]["unsupported_or_not_downloadable"]==2
    assert [c[1] for c in fixture.calls if c[0]=="media"]==["a"]
    review=report(p,out)
    assert review["disposition"]=="review_exceptions" and review["missing_captured_items"]==2


@pytest.mark.parametrize("failure",["checksum","size","before_revision","after_revision","final_listing","404","missing_hash","cant_download"])
def test_changed_missing_or_corrupt_original_not_materialized(tmp_path,failure):
    p,s,out,req=request(tmp_path);fixture=Fixture()
    if failure=="checksum":fixture.media_override["a"]=b"%PDF-"+b"X"*(len(fixture.payload)-5)
    elif failure=="size":fixture.media_override["a"]=fixture.payload+b"X"
    elif failure in ("before_revision","after_revision","final_listing"):
        changed=meta("a","Factura.pdf","application/pdf",parent="child",raw=fixture.payload,version="2")
        if failure=="before_revision":fixture.meta_sequences["a"]=[changed]
        if failure=="after_revision":fixture.meta_sequences["a"]=[fixture.invoice,changed]
        if failure=="final_listing":fixture.pages_final["child"]=[dict(files=[changed])]
    elif failure=="404":fixture.media_override["a"]=DriveReadError(404)
    elif failure=="missing_hash":
        fixture.invoice.pop("md5Checksum");fixture.invoice.pop("sha256Checksum")
    elif failure=="cant_download":fixture.invoice["capabilities"]["canDownload"]=False
    result=go(p,s,out,req,fixture);assert_safe(result)
    assert result["disposition"]=="capture_partial",result
    assert result["original_files"]==0 and not list(out.glob("drive-*"))
    assert report(p,out)["disposition"]=="review_exceptions"


def test_new_child_after_capture_not_fetched(tmp_path):
    p,s,out,req=request(tmp_path);fixture=Fixture()
    new=meta("new","Factura nueva.pdf","application/pdf",parent="child",raw=fixture.payload)
    fixture.pages_final["child"]=[dict(files=[fixture.invoice,new])]
    result=go(p,s,out,req,fixture)
    assert result["disposition"]=="capture_partial" and result["original_files"]==1
    assert result["reasons"]["new_child_after_capture"]==1
    assert [c[1] for c in fixture.calls if c[0]=="media"]==["a"]
    assert report(p,out)["missing_captured_items"]==1


def test_incomplete_search_paginated_and_duplicate_original(tmp_path):
    p,s,out,req=request(tmp_path);fixture=Fixture()
    fixture.pages["child"]=[dict(files=[fixture.invoice],nextPageToken="p",incompleteSearch=True),
                             dict(files=[fixture.invoice])]
    result=go(p,s,out,req,fixture)
    assert result["disposition"]=="capture_partial"
    assert [c[1] for c in fixture.calls if c[0]=="media"]==["a"]


def test_auth_failure_never_retried_and_rolls_back(tmp_path):
    p,s,out,req=request(tmp_path);fixture=Fixture()
    fixture.media_override["a"]=DriveReadError(401)
    result=go(p,s,out,req,fixture)
    assert result["disposition"]=="drive_authorization_unavailable" and not out.exists()
    assert [c[1] for c in fixture.calls if c[0]=="media"]==["a"]


def test_folder_moved_during_capture_rolls_back(tmp_path):
    p,s,out,req=request(tmp_path);fixture=Fixture()
    moved=meta("child","Nota de crédito",FOLDER,parent="outside",version="2")
    fixture.meta_sequences["child"]=[fixture.child,moved]
    result=go(p,s,out,req,fixture)
    assert result["disposition"]=="folder_scope_changed" and not out.exists()


def test_existing_or_nonprivate_output_never_overwritten(tmp_path):
    p,s,out,req=request(tmp_path);fixture=Fixture()
    out.mkdir(mode=0o700);sentinel=out/"keep";sentinel.write_text("keep")
    result=go(p,s,out,req,fixture)
    assert result["disposition"]=="private_output_exists_or_invalid" and sentinel.read_text()=="keep"
    assert not fixture.calls


def test_missing_arca_capture_can_acquire_drive_without_making_it_official(tmp_path):
    p,s,out,req=request(tmp_path,arpa=False);fixture=Fixture()
    result=go(p,s,out,req,fixture)
    assert result["disposition"]=="captured_originals" and not result["arca_source_included"]
    assert report(p,out)["disposition"]=="missing_source_capture"


def test_tamper_acquisition_evidence_fails_review(tmp_path):
    p,s,out,req=request(tmp_path);fixture=Fixture()
    assert go(p,s,out,req,fixture)["disposition"]=="captured_originals"
    ev=out/"evidencia-drive-adquisicion.json";data=json.loads(ev.read_bytes())
    data["scope"]["folder"]="other"
    ev.write_bytes(encode(data))
    m=json.loads((out/"revision-compras-drive.json").read_bytes())
    m["drive"]["acquisition_evidence"]["sha256"]=pin(ev.read_bytes())
    assert review_packet(p,out,encode(m),today=DAY)["disposition"]=="source_or_scope_unverified"


def grant_raw(scope,**changes):
    from dataclasses import asdict
    envelope=dict(format=GRANT_FORMAT,scope=asdict(scope),scopes=[READ_SCOPE],
                  access_token="fixture_not_a_real_token",expires_at="2027-01-04T00:30:00Z")
    envelope.update(changes);return encode(envelope)


@pytest.mark.parametrize("changes",[{"scopes":["https://www.googleapis.com/auth/drive"]},
                                     {"expires_at":"2027-01-04T03:00:00Z"},{"expires_at":"2027-01-03T23:59:00Z"},
                                     {"access_token":"bad\r\nBearer"}])
def test_grant_scope_expiry_and_header_safety(changes):
    scope=Scope(CLIENT,PROFILE,OWNER,PERIOD,ROOT,"a"*64)
    with pytest.raises(AcquisitionBlocked):
        parse_read_grant(grant_raw(scope,**changes),scope,now=datetime(2027,1,4,tzinfo=timezone.utc))


def test_inherited_pipe_grant_no_secret_file(monkeypatch):
    scope=Scope(CLIENT,PROFILE,OWNER,PERIOD,ROOT,"a"*64)
    monkeypatch.setattr("am_hub_fiscal_drive_acquisition.utcnow",lambda:datetime(2027,1,4,tzinfo=timezone.utc))
    read,write=os.pipe();os.write(write,grant_raw(scope));os.close(write)
    grant=grant_from_fd(read,scope)
    assert "fixture_not_a_real_token" not in repr(grant) and grant.scope==scope


def test_http_transport_only_get_fixed_google_host_and_shared_drive_params(monkeypatch):
    from urllib.parse import urlsplit,parse_qs
    import am_hub_fiscal_drive_acquisition as module
    now=datetime(2027,1,4,tzinfo=timezone.utc);scope=Scope(CLIENT,PROFILE,OWNER,PERIOD,ROOT,"a"*64)
    grant=parse_read_grant(grant_raw(scope),scope,now=now)
    monkeypatch.setattr(module,"utcnow",lambda:now)
    calls=[]
    class Response:
        status=200
        def getheader(self,name,default=None):return {"Content-Type":"application/json"}.get(name,default)
        def read(self,size):return b'{"files":[]}'
    class Connection:
        def __init__(self,host,**kwargs):assert host=="www.googleapis.com"
        def request(self,method,path,headers):calls.append((method,path,headers))
        def getresponse(self):return Response()
        def close(self):pass
    monkeypatch.setattr(module,"HTTPSConnection",Connection)
    transport=DriveV3ReadHTTP(grant)
    assert transport.page(ROOT,"shared-drive",None)=={"files":[]}
    method,path,header=calls[0];params=parse_qs(urlsplit(path).query)
    assert method=="GET" and path.startswith("/drive/v3/files?")
    assert params["q"]==[f"'{ROOT}' in parents and trashed = false"] and params["corpora"]==["drive"]
    assert params["driveId"]==["shared-drive"] and params["supportsAllDrives"]==["true"]
    assert "access_token" not in path and "Bearer " in header["Authorization"]
    Response.status=302
    with pytest.raises(DriveReadError):transport.page(ROOT,None,None)
    assert len(calls)==2


def test_cli_no_grant_does_not_connect_or_write(tmp_path):
    p,s,out,req=request(tmp_path)
    req["period"]="2020-01";req["arca"]=None
    process=subprocess.run([sys.executable,"-B","-m","scripts.fiscal_drive_acquire","--policy-dir",str(p),
                            "--source-dir",str(s),"--output-dir",str(out)],input=encode(req),capture_output=True)
    assert process.returncode==2 and json.loads(process.stdout)["disposition"]=="read_grant_unavailable"
    assert not out.exists()


def test_folder_moved_before_media_not_downloaded(tmp_path):
    p,s,out,req=request(tmp_path);fixture=Fixture()
    moved=meta("child","Nota de crédito",FOLDER,parent="outside",version="2")
    fixture.meta_sequences["child"]=[fixture.child,moved]
    result=go(p,s,out,req,fixture)
    assert result["disposition"]=="folder_scope_changed" and not out.exists()
    assert not any(c[0]=="media" for c in fixture.calls)


def test_empty_complete_month_supplemental_not_missing_arca(tmp_path):
    p,s,out,req=request(tmp_path);fixture=Fixture()
    fixture.pages["month"]=[dict(files=[])]
    result=go(p,s,out,req,fixture)
    assert result["disposition"]=="captured_originals" and result["original_files"]==0
    review=report(p,out)
    assert review["disposition"]=="documentary_comparison_only"
    assert review["counts"]["arca_only_official"]==1
    assert not any(c[0]=="media" for c in fixture.calls)


def test_duplicate_name_original_bytes_distinct_ids_no_overwrite(tmp_path):
    p,s,out,req=request(tmp_path);fixture=Fixture()
    dup=meta("dup","Factura.pdf","application/pdf",parent="child",raw=fixture.payload)
    fixture.objects["dup"]=dup;fixture.pages["child"][0]["files"].append(dup)
    result=go(p,s,out,req,fixture)
    assert result["disposition"]=="captured_originals" and result["original_files"]==2
    assert len(list(out.glob("drive-*")))==2
    review=report(p,out)
    assert review["counts"]["native_fields_matched"]==1 and review["counts"]["identical_drive_copies_ignored"]==1


def test_shared_drive_mismatch_even_with_correct_parent(tmp_path):
    p,s,out,req=request(tmp_path);fixture=Fixture(shared=True)
    fixture.pages["child"][0]["files"].append(meta("bad","Factura.pdf","application/pdf",parent="child",
                                                    drive="foreign-drive",raw=fixture.payload))
    result=go(p,s,out,req,fixture)
    assert result["disposition"]=="capture_partial"
    assert not any(c[0] in ("media","get") and c[1]=="bad" for c in fixture.calls)


def test_policy_month_folder_itself_is_valid_root(tmp_path):
    p,s,out,req=request(tmp_path);fixture=Fixture()
    fixture.root=meta(ROOT,month_name(PERIOD),FOLDER)
    fixture.invoice=meta("a","Factura.pdf","application/pdf",parent=ROOT,raw=fixture.payload)
    fixture.objects={ROOT:fixture.root,"a":fixture.invoice}
    fixture.pages={ROOT:[dict(files=[fixture.invoice])]}
    result=go(p,s,out,req,fixture)
    assert result["disposition"]=="captured_originals"
    assert report(p,out)["matched_documentary"]==1


def test_cli_entrypoint_fixture_transport_exact_output(tmp_path,monkeypatch,capsys):
    from io import TextIOWrapper
    from scripts import fiscal_drive_acquire as cli
    import am_hub_fiscal_drive_acquisition as module
    p,s,out,req=request(tmp_path);fixture=Fixture()
    monkeypatch.setattr(module,"utcnow",lambda:datetime(2027,1,4,15,tzinfo=timezone.utc))
    monkeypatch.setattr(sys,"stdin",TextIOWrapper(BytesIO(encode(req))))
    code=cli.main(["--policy-dir",str(p),"--source-dir",str(s),"--output-dir",str(out)],
                  fixture_transport_factory=lambda _:fixture)
    assert code==0 and json.loads(capsys.readouterr().out)["disposition"]=="captured_originals"
    assert report(p,out)["matched_documentary"]==1


def test_separate_drive_acquisition_integrates_same_prefiling_sha(tmp_path,monkeypatch):
    from am_hub_fiscal_iva_prefiling_readiness import review_prefiling_packet
    from test_fiscal_iva_prefiling_readiness import setup
    from am_hub_fiscal_drive_purchases import POLICY_FORMAT
    case,source,pre,scope=setup(tmp_path,monkeypatch)
    pol=tmp_path/"policy";pol.mkdir(mode=0o700)
    destination=tmp_path/"captures";destination.mkdir(mode=0o700);out=destination/"month"
    policy_bytes=encode(dict(format=POLICY_FORMAT,clients=[dict(client=scope["client"],profile=scope["profile"],
        cuit=scope["cuit"],decision="drive",folder_id=ROOT,review_sha256="a"*64)]))
    write_private(pol,POLICY_NAME,policy_bytes)
    a=pre["files"]["compras_raw"]
    req=dict(format=REQUEST_FORMAT,client=scope["client"],profile=scope["profile"],cuit=scope["cuit"],
             period=PERIOD,policy_sha256=pin(policy_bytes),
             arca=dict(local_name=a["name"],sha256=a["sha256"],coverage="complete",provenance="official_zip",
                       observed_on=DAY.isoformat()))
    assert go(pol,source,out,req,Fixture())["disposition"]=="captured_originals"
    raw_manifest=(out/"revision-compras-drive.json").read_bytes()
    review=review_prefiling_packet(case,source,encode(pre),today=DAY,drive_policy_dir=pol,
                                   drive_source_dir=out,drive_manifest_bytes=raw_manifest)
    assert review["purchase_source_gate"]=="documentary_compared_only"
    assert review["purchase_source_review"]["arca_sha256"]==a["sha256"]
    assert review["purchase_source_review"]["matched_documentary"]==1
    assert review["purchase_source_review"]["acquisition_transport"]=="injected_transport_unverified"
    # Same manifest with the wrong source folder cannot be consumed.
    wrong=review_prefiling_packet(case,source,encode(pre),today=DAY,drive_policy_dir=pol,
                                  drive_manifest_bytes=raw_manifest)
    assert wrong["purchase_source_gate"]=="HOLD_purchase_source_exceptions"


def test_grant_fd_regular_file_rejected(tmp_path):
    path=tmp_path/"fake-token";path.write_bytes(b"fixture only")
    fd=os.open(path,os.O_RDONLY)
    scope=Scope(CLIENT,PROFILE,OWNER,PERIOD,ROOT,"a"*64)
    with pytest.raises(AcquisitionBlocked,match="read_grant_pipe_required"):
        grant_from_fd(fd,scope)
    with pytest.raises(OSError):os.fstat(fd)


def test_arca_source_mismatch_stops_before_media(tmp_path):
    p,s,out,req=request(tmp_path);fixture=Fixture()
    req["arca"]["sha256"]="b"*64
    result=go(p,s,out,req,fixture)
    assert result["disposition"]=="arca_capture_hash" and not out.exists()
    assert not any(c[0]=="media" for c in fixture.calls)
