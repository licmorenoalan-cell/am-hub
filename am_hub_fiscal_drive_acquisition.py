"""Scoped, read-only Drive v3 original-byte acquisition for a closed month.

No OAuth flow, refresh, token discovery, Drive modification or fiscal action.
The trusted runtime must inject an already authorized short-lived read-only
grant. A transport fixture has no access to a real user account. Even a
complete API listing is a record of observations, not an atomic snapshot or
proof of every external document.
"""
from __future__ import annotations

from collections import Counter,deque
from dataclasses import dataclass,field,asdict
from datetime import date,datetime,timezone,timedelta
from hashlib import md5,sha1,sha256
from http.client import HTTPSConnection
from pathlib import Path
import json
import os
import re
import select
import ssl
import stat
import time
from urllib.parse import quote,urlencode
from typing import Protocol

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_drive_capture import CAPTURE_FORMAT,build_manifest,encode
from am_hub_fiscal_drive_purchases import (
    EXTENSIONS,MAX_BYTES,MAX_FILES,MAX_MANIFEST,MAX_PACKET_BYTES,POLICY_NAME,
    _period,day,digest,exact_keys,identifier,owner_id,pin,policy_for_client,require,token,
)
from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_historical_replay import read_private

REQUEST_FORMAT="AMHUB-DRIVE-ACQUIRE-1"
GRANT_FORMAT="AMHUB-DRIVE-READ-GRANT-1"
EVIDENCE_FORMAT="AMHUB-DRIVE-ACQUISITION-EVIDENCE-1"
READ_SCOPE="https://www.googleapis.com/auth/drive.readonly"
FOLDER="application/vnd.google-apps.folder"
SHORTCUT="application/vnd.google-apps.shortcut"
HOST="www.googleapis.com"
FIELDS=("id,name,mimeType,parents,trashed,driveId,version,modifiedTime,size,md5Checksum,"
        "sha1Checksum,sha256Checksum,headRevisionId,capabilities(canDownload,canListChildren)")
MAX_DEPTH=12
MAX_PAGES=100
MAX_API_REQUESTS=30_000
PAGE_SIZE=100
MONTHS=("Enero","Febrero","Marzo","Abril","Mayo","Junio","Julio","Agosto","Septiembre","Octubre","Noviembre","Diciembre")


class AcquisitionBlocked(ValueError):
    """Only stable status codes, never file names, API bodies or token values."""


class DriveReadError(Exception):
    def __init__(self,status=0):
        self.status=status
        super().__init__("drive_read_unavailable")


def check(ok,reason):
    if not ok:raise AcquisitionBlocked(reason)


def utcnow():
    return datetime.now(timezone.utc)


def instant(value):
    check(type(value) is str and len(value)<=40 and "T" in value,"invalid_timestamp")
    try:parsed=datetime.fromisoformat(value.replace("Z","+00:00"))
    except ValueError:raise AcquisitionBlocked("invalid_timestamp") from None
    check(parsed.tzinfo is not None,"invalid_timestamp")
    return parsed.astimezone(timezone.utc)


def numeric(value, *, optional=False):
    if optional and value is None:return None
    check(type(value) is str and re.fullmatch(r"(?:0|[1-9][0-9]{0,18})",value) is not None,"invalid_file_number")
    return int(value)


def checksum(value, length):
    if value is None:return None
    check(type(value) is str and re.fullmatch(r"[0-9a-f]{"+str(length)+"}",value) is not None,"invalid_checksum")
    return value


def local_name(name):
    check(type(name) is str and 0<len(name)<=180 and Path(name).name==name and name not in (".","..")
          and "\\" not in name and all(32<=ord(ch)!=127 for ch in name),"unsafe_local_name")
    return name


def month_name(period):
    _period(period)
    return period.replace("-",".")+" "+MONTHS[int(period[-2:])-1]


@dataclass(frozen=True)
class Scope:
    client: str
    profile: str
    cuit: str
    period: str
    folder: str
    policy_sha256: str


@dataclass(frozen=True,repr=False)
class ReadGrant:
    scope: Scope
    expires_at: datetime
    bearer: str=field(repr=False,compare=False)

    def assert_valid(self,now=None):
        now=now or utcnow()
        check(now<self.expires_at<=now+timedelta(hours=1),"read_grant_expired_or_too_long")
        return self

    def __repr__(self):return "<Drive read grant>"


def parse_read_grant(raw,scope,*,now=None):
    """The credential provider's scope assertion. No tokeninfo/network call."""
    check(type(raw) is bytes and 0<len(raw)<=16_384,"read_grant_missing")
    try:obj=read_unique_json(raw)
    except Exception:raise AcquisitionBlocked("read_grant_invalid") from None
    check(exact_keys(obj,{"format","scope","expires_at","scopes","access_token"}) and obj["format"]==GRANT_FORMAT
          and obj["scopes"]==[READ_SCOPE] and obj["scope"]==asdict(scope),"read_grant_scope_mismatch")
    bearer=obj["access_token"]
    check(type(bearer) is str and 8<=len(bearer)<=8000 and re.fullmatch(r"[A-Za-z0-9_~.\-+/=]+",bearer) is not None,
          "read_grant_invalid")
    return ReadGrant(scope,instant(obj["expires_at"]),bearer).assert_valid(now)


def grant_from_fd(fd,scope):
    """Only an inherited pipe, not a path, command argument value or secret file."""
    check(type(fd) is int and fd>=3,"read_grant_missing")
    try:
        check(stat.S_ISFIFO(os.fstat(fd).st_mode),"read_grant_pipe_required")
        result=bytearray();deadline=time.monotonic()+10
        while True:
            remaining=deadline-time.monotonic()
            check(remaining>0 and bool(select.select([fd],[],[],remaining)[0]),"read_grant_pipe_timeout")
            chunk=os.read(fd,min(4096,16_385-len(result)))
            if not chunk:break
            result.extend(chunk)
            check(len(result)<=16_384,"read_grant_invalid")
        return parse_read_grant(bytes(result),scope)
    except OSError:raise AcquisitionBlocked("read_grant_missing") from None
    finally:
        try:os.close(fd)
        except OSError:pass


class DriveReadTransport(Protocol):
    def metadata(self,file_id):...
    def page(self,folder_id,drive_id,page_token):...
    def media(self,file_id,expected_size,mime):...


class DriveV3ReadHTTP:
    """Only fixed-host TLS GET endpoints; no redirects/proxy/auth refresh."""

    def __init__(self,grant):
        check(isinstance(grant,ReadGrant),"read_grant_missing")
        self._grant=grant.assert_valid()
        self._requests=0

    def _get(self,path,params,*,limit,accept):
        self._grant.assert_valid()
        self._requests+=1
        check(self._requests<=MAX_API_REQUESTS,"request_limit")
        connection=HTTPSConnection(HOST,timeout=20,context=ssl.create_default_context())
        try:
            connection.request("GET",path+"?"+urlencode(params),headers={
                "Authorization":"Bearer "+self._grant.bearer,
                "Accept":accept,"Accept-Encoding":"identity","User-Agent":"AMHub-Drive-ReadCapture/1",
            })
            response=connection.getresponse()
            if response.status!=200:raise DriveReadError(response.status)
            if response.getheader("Content-Encoding","identity").lower()!="identity":
                raise DriveReadError()
            if response.getheader("Content-Range") is not None:raise DriveReadError()
            length=response.getheader("Content-Length")
            if length is not None:
                try:valid=0<=int(length)<=limit
                except ValueError:valid=False
                if not valid:raise DriveReadError()
            content_type=response.getheader("Content-Type","").split(";",1)[0].strip().lower()
            if content_type not in (accept,"application/octet-stream") or (accept=="application/json" and content_type!=accept):
                raise DriveReadError()
            raw=response.read(limit+1)
            if len(raw)>limit or (length is not None and len(raw)!=int(length)):raise DriveReadError()
            return raw
        except (AcquisitionBlocked,DriveReadError):raise
        except Exception:raise DriveReadError() from None
        finally:connection.close()

    def metadata(self,file_id):
        check(token(file_id),"invalid_file_id")
        raw=self._get("/drive/v3/files/"+quote(file_id,safe=""),
                      {"fields":FIELDS,"supportsAllDrives":"true"},limit=250_000,accept="application/json")
        try:return read_unique_json(raw)
        except Exception:raise DriveReadError() from None

    def page(self,folder_id,drive_id,page_token):
        check(token(folder_id) and (drive_id is None or token(drive_id)),"invalid_folder_id")
        target={"q":f"'{folder_id}' in parents and trashed = false","spaces":"drive","pageSize":PAGE_SIZE,
                "fields":"nextPageToken,incompleteSearch,files("+FIELDS+")",
                "supportsAllDrives":"true","includeItemsFromAllDrives":"true",
                "corpora":"drive" if drive_id else "user"}
        if drive_id:target["driveId"]=drive_id
        if page_token is not None:target["pageToken"]=page_token
        raw=self._get("/drive/v3/files",target,limit=MAX_MANIFEST,accept="application/json")
        try:return read_unique_json(raw)
        except Exception:raise DriveReadError() from None

    def media(self,file_id,expected_size,mime):
        check(token(file_id) and mime in EXTENSIONS and type(expected_size) is int and 0<expected_size<=MAX_BYTES,
              "invalid_media_request")
        return self._get("/drive/v3/files/"+quote(file_id,safe=""),
                         {"alt":"media","supportsAllDrives":"true"},limit=expected_size,accept=mime)


@dataclass(frozen=True)
class Entry:
    id: str
    name: str
    mime: str
    parents: tuple
    drive: str|None
    version: int
    modified: str
    size: int|None
    revision: str|None
    md5: str|None
    sha1: str|None
    sha256: str|None
    download: bool
    list_children: bool

    @property
    def folder(self):return self.mime==FOLDER

    @property
    def can_capture(self):
        return (self.mime in EXTENSIONS and self.download and self.size is not None and 0<self.size<=MAX_BYTES
                and self.revision is not None and (self.sha256 is not None or self.md5 is not None))


def entry(obj):
    check(type(obj) is dict and set(obj)<=set(FIELDS.replace("capabilities(canDownload,canListChildren)","capabilities").split(",")),
          "unexpected_metadata")
    check(token(obj.get("id")) and identifier(obj.get("name")) and identifier(obj.get("mimeType"))
          and obj.get("trashed") is False and (obj.get("driveId") is None or token(obj.get("driveId"))),
          "unverified_file_identity")
    parents=obj.get("parents",[])
    check(type(parents) is list and len(parents)<=1 and all(token(p) for p in parents),"unverified_parent")
    version=numeric(obj.get("version"));check(version>0,"unverified_version")
    instant(obj.get("modifiedTime"))
    cap=obj.get("capabilities")
    check(type(cap) is dict and set(cap)<= {"canDownload","canListChildren"}
          and all(type(v) is bool for v in cap.values()),"unverified_capability")
    revision=obj.get("headRevisionId")
    check(revision is None or identifier(revision),"unverified_revision")
    return Entry(obj["id"],obj["name"],obj["mimeType"],tuple(parents),obj.get("driveId"),version,obj["modifiedTime"],
                 numeric(obj.get("size"),optional=True),revision,checksum(obj.get("md5Checksum"),32),
                 checksum(obj.get("sha1Checksum"),40),checksum(obj.get("sha256Checksum"),64),
                 cap.get("canDownload",False),cap.get("canListChildren",False))


def fatal(error):
    if isinstance(error,AcquisitionBlocked):return error.args[0] in ("request_limit","read_grant_expired_or_too_long","root_or_month_changed","folder_scope_changed")
    return isinstance(error,DriveReadError) and error.status in (401,403,429,500,502,503,504)


def get_exact(transport,file_id):
    value=entry(transport.metadata(file_id))
    check(value.id==file_id,"metadata_identity_mismatch")
    return value


def children(transport,folder):
    """Read every page; empty intermediate pages and incompleteSearch matter."""
    if not folder.list_children:return {},False
    items={};loop=set();page_token=None;complete=True
    for _ in range(MAX_PAGES):
        try:
            page=transport.page(folder.id,folder.drive,page_token)
            check(type(page) is dict and set(page)<= {"files","nextPageToken","incompleteSearch"}
                  and type(page.get("files")) is list and type(page.get("incompleteSearch",False)) is bool,
                  "invalid_list_response")
            if page.get("incompleteSearch",False):complete=False
            for row in page["files"]:
                try:
                    item=entry(row)
                    check(item.parents==(folder.id,) and item.drive==folder.drive and item.id!=folder.id,
                          "child_scope_mismatch")
                    if item.id in items:
                        complete=False
                        # Identical repeats can be kept as one candidate, a
                        # conflicting metadata repeat cannot be trusted.
                        if items[item.id]!=item:items[item.id]=None
                    else:items[item.id]=item
                except AcquisitionBlocked:complete=False
                if len(items)>MAX_FILES:raise AcquisitionBlocked("inventory_limit")
            page_token=page.get("nextPageToken")
            if page_token is None:return {k:v for k,v in items.items() if v is not None},complete
            check(type(page_token) is str and 0<len(page_token)<=4096
                  and all(ord(x)>=32 and ord(x)!=127 for x in page_token) and page_token not in loop,"pagination_invalid")
            loop.add(page_token)
        except (DriveReadError,AcquisitionBlocked) as error:
            if fatal(error) or (isinstance(error,AcquisitionBlocked) and error.args[0]=="inventory_limit"):raise
            return {k:v for k,v in items.items() if v is not None},False
    return {k:v for k,v in items.items() if v is not None},False


def choose_month(transport,root,period):
    check(root.folder and root.list_children and root.mime!=SHORTCUT,"root_not_accessible_folder")
    label=month_name(period)
    if root.name==label:return root
    options,complete=children(transport,root)
    check(complete,"month_parent_listing_partial")
    selected=[x for x in options.values() if x.name==label]
    check(len(selected)==1 and selected[0].folder and selected[0].list_children,"month_folder_missing_or_ambiguous")
    result=get_exact(transport,selected[0].id)
    check(result==selected[0],"month_folder_changed")
    return result


def inventory(transport,month):
    """Only verified direct-parent edges within the same Drive; no shortcuts."""
    folders={month.id:month};listings={};files={};coverage={};queue=deque([(month,0)])
    seen={month.id};conflicting=set()
    while queue:
        folder,depth=queue.popleft()
        if depth>=MAX_DEPTH:
            listings[folder.id]={};coverage[folder.id]=False;continue
        current,complete=children(transport,folder)
        listings[folder.id]=current;coverage[folder.id]=complete
        for item in current.values():
            if item.id in seen:
                conflicting.add(item.id);coverage[folder.id]=False;continue
            seen.add(item.id);check(len(seen)<=MAX_FILES+1,"inventory_limit")
            if item.folder:
                folders[item.id]=item
                if not item.list_children:
                    listings[item.id]={};coverage[item.id]=False
                else:
                    try:present=get_exact(transport,item.id)
                    except (DriveReadError,AcquisitionBlocked) as error:
                        if fatal(error):raise
                        present=None
                    if present!=item:
                        listings[item.id]={};coverage[item.id]=False;coverage[folder.id]=False
                    else:queue.append((item,depth+1))
            else:files[item.id]=item
    # A repeated ID which conflicts across distinct parent edges is not a
    # usable descendant. Refuse the capture rather than following that graph.
    check(not conflicting,"repeated_cross_folder_identity")
    return folders,listings,files,coverage


def ensure_ancestry(transport,parent,folders,month,root):
    """Recheck every already-verified folder edge before/after content GET.

    A final listing alone is too late if a subfolder was moved out of the
    approved tree before the download. No single Drive API GET is an atomic
    transaction over parent membership and content; this brackets it.
    """
    visited=set()
    while parent!=root.id:
        check(parent in folders and parent not in visited,"folder_scope_changed")
        visited.add(parent);folder=folders[parent]
        reason="root_or_month_changed" if parent==month.id else "folder_scope_changed"
        try:present=get_exact(transport,parent)
        except DriveReadError as error:
            if fatal(error):raise
            raise AcquisitionBlocked(reason) from None
        check(present==folder and len(folder.parents)==1,reason)
        parent=folder.parents[0]
    try:present=get_exact(transport,root.id)
    except DriveReadError as error:
        if fatal(error):raise
        raise AcquisitionBlocked("root_or_month_changed") from None
    check(present==root,"root_or_month_changed")


def blob_matches(raw,item):
    if type(raw) is not bytes or len(raw)!=item.size:return False
    signatures={"application/pdf":b"%PDF-","image/jpeg":b"\xff\xd8\xff",
                "image/png":b"\x89PNG\r\n\x1a\n","application/vnd.openxmlformats-officedocument.spreadsheetml.sheet":b"PK\x03\x04"}
    if not raw.startswith(signatures[item.mime]):return False
    return all(expected is None or expected==digest
               for expected,digest in ((item.md5,md5(raw,usedforsecurity=False).hexdigest()),
                 (item.sha1,sha1(raw,usedforsecurity=False).hexdigest()),(item.sha256,sha256(raw).hexdigest())))


class PrivateOutput:
    """Create one new private directory, never overwrite an existing legajo."""

    def __init__(self,path):
        self.path=Path(path)
        check(self.path.is_absolute() and self.path.resolve()==self.path and self.path.name!="","private_output_path")
        local_name(self.path.name)
        self.parent=os.open(self.path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            status=os.fstat(self.parent)
            check(status.st_uid==os.getuid() and not status.st_mode&0o077,"private_output_parent")
            try:os.mkdir(self.path.name,mode=0o700,dir_fd=self.parent)
            except FileExistsError:raise AcquisitionBlocked("private_output_exists") from None
            try:self.fd=os.open(self.path.name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=self.parent)
            except Exception:
                os.rmdir(self.path.name,dir_fd=self.parent);raise
        except Exception:
            os.close(self.parent);raise
        self.names=set();self.complete=False

    def write(self,name,data):
        local_name(name);check(name not in self.names and type(data) is bytes and data,"private_output_collision")
        item=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=self.fd)
        self.names.add(name)
        with os.fdopen(item,"wb") as stream:
            stream.write(data);stream.flush();os.fsync(stream.fileno())

    def remove(self,name):
        check(name in self.names,"private_output_unowned")
        os.unlink(name,dir_fd=self.fd);self.names.remove(name)

    def __enter__(self):return self

    def __exit__(self,typ,value,tb):
        try:
            if typ is not None or not self.complete:
                for name in sorted(self.names):self.remove(name)
                actual=os.stat(self.path.name,dir_fd=self.parent,follow_symlinks=False)
                own=os.fstat(self.fd)
                check((actual.st_dev,actual.st_ino)==(own.st_dev,own.st_ino),"private_output_replaced")
                os.rmdir(self.path.name,dir_fd=self.parent)
        finally:
            os.close(self.fd);os.close(self.parent)


def file_basename(item):
    # Remote names are retained in private evidence, never used as paths.
    ext=EXTENSIONS[item.mime][0]
    return "drive-"+pin(encode([item.id,item.version,item.revision]))[:40]+ext


def parse_request(raw,policy_dir,*,today):
    check(type(raw) is bytes and 0<len(raw)<=MAX_MANIFEST,"request_invalid")
    obj=read_unique_json(raw)
    check(exact_keys(obj,{"format","client","profile","cuit","period","policy_sha256","arca"})
          and obj["format"]==REQUEST_FORMAT and digest(obj["policy_sha256"]),"request_invalid")
    owner=owner_id(obj["cuit"]);period=_period(obj["period"]);check(period<today.strftime("%Y-%m"),"period_not_closed")
    policy_bytes=read_private(policy_dir,POLICY_NAME,limit=MAX_MANIFEST)
    check(pin(policy_bytes)==obj["policy_sha256"],"policy_changed")
    policy=policy_for_client(policy_bytes,client=obj["client"],profile=obj["profile"],owner=owner)
    return obj,policy,policy_bytes


def copy_arca(request,source_dir,out,today):
    a=request["arca"]
    if a is None:return None,0
    check(exact_keys(a,{"local_name","observed_on","coverage","provenance","sha256"})
          and digest(a["sha256"]) and a["provenance"] in ("official_zip","drive_copy_xlsx")
          and a["coverage"] in ("complete","partial")
          and (a["provenance"]=="official_zip" or a["coverage"]=="partial"),"arca_capture_invalid")
    observed=day(a["observed_on"])
    check(request["period"]<observed.strftime("%Y-%m") and observed<=today,"arca_capture_date")
    if source_dir is None:raise AcquisitionBlocked("arca_source_missing")
    original=local_name(a["local_name"]);suffix=".zip" if a["provenance"]=="official_zip" else ".xlsx"
    check(original.lower().endswith(suffix),"arca_capture_format")
    raw=read_private(source_dir,original,limit=10_000_000)
    check(pin(raw)==a["sha256"],"arca_capture_hash")
    name="arca-original-"+pin(raw)[:40]+suffix
    out.write(name,raw)
    result=dict(a,local_name=name);result.pop("sha256")
    return result,len(raw)


def acquire(request_bytes,*,policy_dir,output_dir,transport_factory=None,source_dir=None,today=None):
    """Return aggregate status; capture/manifest/evidence live only locally.

    No actual provider is selected inside this function; the trusted caller
    supplies a transport factory. Non-Drive policies never instantiate it.
    """
    live_clock=today is None
    started=utcnow()
    today=today or started.astimezone(TZ).date()
    result=dict(mode="DRIVE_ORIGINAL_READ_ONLY",disposition="source_or_scope_unverified",authority_verified=False,
                external_writes=0,fiscal_writes=0,presentacion_allowed=False)
    try:
        obj,policy,policy_bytes=parse_request(request_bytes,policy_dir,today=today)
        base={k:obj[k] for k in ("client","profile","cuit","period")}
        base.update(format=CAPTURE_FORMAT,arca=None,drive=None)
        if policy["decision"]!="drive":
            return dict(result,disposition="confirm_client_source_policy" if policy["decision"]=="pending"
                        else "drive_not_required_explicit")
        if transport_factory is None:return dict(result,disposition="read_grant_unavailable")
        scope=Scope(obj["client"],obj["profile"],obj["cuit"],obj["period"],policy["folder_id"],pin(policy_bytes))
        output=Path(output_dir)
        check(output.is_absolute() and output.resolve()==output and not output.exists() and not output.is_symlink(),
              "private_output_exists_or_invalid")
        transport=transport_factory(scope)
        transport_kind="drive_v3_http" if type(transport) is DriveV3ReadHTTP else "injected_transport_unverified"
        if transport_kind=="drive_v3_http":check(transport._grant.scope==scope,"read_grant_scope_mismatch")
        root=get_exact(transport,scope.folder);month=choose_month(transport,root,scope.period)
        folders,listings,files,coverage=inventory(transport,month)
        initial_coverage=dict(coverage);records={k:dict(metadata=asdict(v),local_name=None,status="not_captured",sha256=None) for k,v in files.items()}
        with PrivateOutput(output_dir) as out:
            base["arca"],packet_bytes=copy_arca(obj,source_dir,out,today)
            for file_id,item in sorted(files.items()):
                record=records[file_id];parent=item.parents[0]
                if not item.can_capture:
                    record["status"]="unsupported_or_not_downloadable"
                    coverage[parent]=False;continue
                if packet_bytes+item.size>MAX_PACKET_BYTES:
                    record["status"]="capture_byte_limit";coverage[parent]=False;continue
                try:
                    # Never read a different/moved revision merely because its
                    # ID appeared in a previous page.
                    ensure_ancestry(transport,parent,folders,month,root)
                    if get_exact(transport,file_id)!=item:
                        record["status"]="changed_before_download";coverage[parent]=False;continue
                    data=transport.media(file_id,item.size,item.mime)
                    if not blob_matches(data,item):
                        record["status"]="content_size_checksum_or_signature_mismatch";coverage[parent]=False;continue
                    if get_exact(transport,file_id)!=item:
                        record["status"]="changed_after_download";coverage[parent]=False;continue
                    ensure_ancestry(transport,parent,folders,month,root)
                    name=file_basename(item)
                    out.write(name,data);packet_bytes+=len(data)
                    record.update(local_name=name,status="captured",sha256=pin(data))
                except (DriveReadError,AcquisitionBlocked) as error:
                    if fatal(error):raise
                    record["status"]="file_read_unavailable";coverage[parent]=False
            # Root and unique month must still be the *same scope*. If its
            # ancestry/selection changed, discard new local output.
            check(get_exact(transport,root.id)==root and choose_month(transport,root,scope.period)==month,
                  "root_or_month_changed")
            for folder_id,folder in sorted(folders.items()):
                updated=get_exact(transport,folder.id)
                check(updated.folder and updated.parents==folder.parents and updated.drive==folder.drive,
                      "folder_scope_changed")
                if updated!=folder:coverage[folder_id]=False
                current,complete=children(transport,updated)
                if not complete or current!=listings[folder_id]:coverage[folder_id]=False
                # Do not salvage a version no longer present or provably
                # unchanged in the final direct-child listing.
                for file_id,item in listings[folder_id].items():
                    if file_id in records and current.get(file_id)!=item:
                        record=records[file_id]
                        if record["local_name"] is not None:
                            out.remove(record["local_name"]);record.update(local_name=None,sha256=None)
                        record["status"]="changed_or_unconfirmed_at_final_listing"
                # New children were not downloaded. Record as enumerated
                # omissions; not even a new subfolder is traversed.
                for file_id,item in current.items():
                    if file_id not in listings[folder_id]:
                        check(file_id not in files and file_id not in folders and file_id not in records,"inventory_edge_changed")
                        records[file_id]=dict(metadata=asdict(item),local_name=None,sha256=None,status="new_child_after_capture")
            check(read_private(policy_dir,POLICY_NAME,limit=MAX_MANIFEST)==policy_bytes,"policy_changed")
            coverage_complete=all(coverage.values())
            # A coverage hole propagates globally but exact captured files
            # remain available for evidence. Unvisited new folders are
            # represented as omitted items, never followed.
            drive=dict(folder_id=month.id,parent_id=root.id if month.id!=root.id else None,
                       period=scope.period,observed_on=today.isoformat(),coverage="complete" if coverage_complete else "partial",
                       folders=[dict(id=f.id,parent_id=f.parents[0],coverage="complete" if coverage[f.id] else "partial")
                                for f in folders.values() if f.id!=month.id],
                       files=[dict(id=k,parent_id=r["metadata"]["parents"][0],mime=r["metadata"]["mime"],
                                   local_name=r["local_name"]) for k,r in sorted(records.items())])
            check(len(drive["files"])+len(drive["folders"])<=MAX_FILES,"inventory_limit")
            finished=utcnow()
            check(not live_clock or finished.astimezone(TZ).date()==today,"capture_crossed_local_day")
            evidence=dict(format=EVIDENCE_FORMAT,scope=asdict(scope),observed_on=today.isoformat(),
                started_at=started.isoformat(),finished_at=finished.isoformat(),source=transport_kind,coverage="complete" if coverage_complete else "partial",
                root=asdict(root),month=asdict(month),initial_coverage=initial_coverage,
                folder_metadata={k:asdict(v) for k,v in folders.items()},
                files=records,final_coverage=coverage,metadata_atomic=False)
            evidence_raw=encode(evidence);check(len(evidence_raw)<=MAX_MANIFEST,"evidence_limit")
            out.write("evidencia-drive-adquisicion.json",evidence_raw)
            drive["acquisition_evidence"]=dict(name="evidencia-drive-adquisicion.json",sha256=pin(evidence_raw))
            base["drive"]=drive;metadata=encode(base)
            check(len(metadata)<=MAX_MANIFEST,"capture_metadata_limit")
            out.write("captura.json",metadata)
            manifest=build_manifest(metadata,policy_dir=policy_dir,source_dir=out.path,today=today)
            out.write("revision-compras-drive.json",manifest)
            out.complete=True
            return dict(result,disposition="captured_originals" if coverage_complete else "capture_partial",
                        original_files=sum(r["local_name"] is not None for r in records.values()),
                        enumerated_files=len(records),folders=len(folders),
                        reasons=dict(sorted(Counter(r["status"] for r in records.values()).items())),
                        coverage_claim="observed_complete" if coverage_complete else "partial",
                        arca_source_included=base["arca"] is not None,transport=transport_kind,metadata_sha256=pin(metadata),evidence_sha256=pin(evidence_raw))
    except AcquisitionBlocked as error:
        return dict(result,disposition=error.args[0])
    except DriveReadError as error:
        if error.status in (401,403):return dict(result,disposition="drive_authorization_unavailable")
        return dict(result,disposition="drive_read_unavailable")
    except Exception:
        return result

def verify_acquisition_evidence(raw,manifest,policy_folder):
    """Validate local provenance reference; not independent API authentication."""
    try:
        ev=read_unique_json(raw);d=manifest["drive"]
        check(exact_keys(ev,{"format","scope","observed_on","source","coverage","root","month",
                           "initial_coverage","folder_metadata","files","final_coverage","metadata_atomic","started_at","finished_at"})
              and ev["format"]==EVIDENCE_FORMAT and ev["metadata_atomic"] is False
              and ev["source"] in ("drive_v3_http","injected_transport_unverified")
              and ev["coverage"]==d["coverage"] and ev["observed_on"]==d["observed_on"],"capture_evidence_invalid")
        started,finished=instant(ev["started_at"]),instant(ev["finished_at"])
        check(started<=finished,"capture_evidence_timestamp")
        if ev["source"]=="drive_v3_http":
            check(started.astimezone(TZ).date()==finished.astimezone(TZ).date()==day(d["observed_on"]),
                  "capture_evidence_timestamp")
        expected=Scope(manifest["client"],manifest["profile"],manifest["cuit"],manifest["period"],
                       policy_folder,manifest["policy_sha256"])
        check(ev["scope"]==asdict(expected),"capture_evidence_scope")
        root,month=ev["root"],ev["month"]
        check(type(root) is dict and type(month) is dict and root.get("id")==policy_folder
              and root.get("mime")==FOLDER and month.get("mime")==FOLDER and month.get("id")==d["folder_id"]
              and month.get("name")==month_name(manifest["period"])
              and root.get("drive")==month.get("drive")
              and ((d["parent_id"] is None and root==month) or
                   (d["parent_id"]==policy_folder and month.get("parents")==[policy_folder])),
              "capture_evidence_folder")
        folders,final,initial=ev["folder_metadata"],ev["final_coverage"],ev["initial_coverage"]
        check(type(folders) is dict and type(initial) is dict and type(final) is dict
              and set(folders)==set(final)==set(initial)=={d["folder_id"],*(f["id"] for f in d["folders"])}
              and folders[d["folder_id"]]==month and all(type(x) is bool for x in final.values())
              and all(type(x) is bool for x in initial.values())
              and all(not final[k] or initial[k] for k in final),"capture_evidence_tree")
        for f in d["folders"]:
            meta=folders[f["id"]]
            check(meta.get("id")==f["id"] and meta.get("parents")==[f["parent_id"]] and meta.get("mime")==FOLDER
                  and meta.get("drive")==root.get("drive") and f["coverage"]==("complete" if final[f["id"]] else "partial"),
                  "capture_evidence_tree")
        records=ev["files"]
        check(type(records) is dict and len(records)<=MAX_FILES,"capture_evidence_files")
        supplied={f["id"]:f for f in d["files"]};captured=set()
        direct=Counter()
        for f in d["folders"]:direct[f["parent_id"]]+=1
        for key,r in records.items():
            check(exact_keys(r,{"metadata","local_name","status","sha256"}) and token(key)
                  and type(r["metadata"]) is dict and r["metadata"].get("id")==key
                  and type(r["metadata"].get("parents")) is list and len(r["metadata"]["parents"])==1
                  and r["metadata"]["parents"][0] in folders and r["metadata"].get("drive")==root.get("drive")
                  and identifier(r["status"]),"capture_evidence_files")
            parent=r["metadata"]["parents"][0];direct[parent]+=1
            if r["local_name"] is not None:
                check(key in supplied and r["status"]=="captured" and digest(r["sha256"]),"capture_evidence_file_pin")
                f=supplied[key];captured.add(key)
                check(f["parent_id"]==parent and f["mime"]==r["metadata"]["mime"]
                      and f["file"]=={"name":r["local_name"],"sha256":r["sha256"]}
                      and (r["metadata"].get("sha256") is None or r["metadata"]["sha256"]==r["sha256"]),
                      "capture_evidence_file_pin")
            else:
                check(r["sha256"] is None and r["status"]!="captured" and key not in supplied,"capture_evidence_file_pin")
        check(captured==set(supplied) and direct[d["folder_id"]]==d["expected_count"]
              and all(direct[f["id"]]==f["expected_count"] for f in d["folders"]),"capture_evidence_count")
        if ev["coverage"]=="complete":
            check(all(final.values()) and captured==set(records),"capture_evidence_coverage")
        return ev["source"]
    except Exception:
        raise AcquisitionBlocked("capture_evidence_invalid") from None
