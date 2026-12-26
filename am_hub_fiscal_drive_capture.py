"""Build documentary manifest from already authorized capture metadata and bytes.

No connector calls, no credentials, no source writes, no generated authority.
The capture adapter's pagination, scope and collection metadata are assertions
bound by hashes. Missing local bytes cannot be interpreted as an empty folder.
"""
from collections import Counter
from datetime import date,datetime
import json

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_intake import read_unique_json
from am_hub_fiscal_iva_historical_replay import read_private
from am_hub_fiscal_drive_purchases import (
    FORMAT,POLICY_NAME,MAX_MANIFEST,MAX_FILES,MAX_BYTES,MAX_PACKET_BYTES,
    EXTENSIONS,require,exact_keys,pin,token,identifier,owner_id,_period,_capture,_drive_capture,
    policy_for_client,
)

CAPTURE_FORMAT="AMHUB-PURCHASE-CAPTURE-1"


def encode(obj):
    return json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()


def build_manifest(metadata_bytes,*,policy_dir,source_dir,today=None):
    """Once policy is confirmed, materialize monthly pins without retyping IDs.

    The approved capturer supplies exact folder/file metadata and local file
    names from the authorized scope. Null local_name represents an enumerated
    item that could not be downloaded; its enclosing folder becomes partial.
    """
    if today is None:today=datetime.now(TZ).date()
    require(type(today) is date and type(metadata_bytes) is bytes and 0<len(metadata_bytes)<=MAX_MANIFEST)
    obj=read_unique_json(metadata_bytes)
    require(exact_keys(obj,{"format","client","profile","cuit","period","arca","drive"})
            and obj["format"]==CAPTURE_FORMAT)
    owner=owner_id(obj["cuit"]);period=_period(obj["period"]);require(period<today.strftime("%Y-%m"))
    policy_bytes=read_private(policy_dir,POLICY_NAME,limit=MAX_MANIFEST)
    policy=policy_for_client(policy_bytes,client=obj["client"],profile=obj["profile"],owner=owner)
    manifest=dict(format=FORMAT,client=obj["client"],profile=obj["profile"],cuit=owner,period=period,
                  policy_sha256=pin(policy_bytes),arca=None,drive=None)
    if policy["decision"]!="drive":
        return encode(manifest)  # New/official-only never reads the capture.
    a,d=obj["arca"],obj["drive"]
    if a is None or d is None:return encode(manifest)
    require(exact_keys(a,{"local_name","observed_on","coverage","provenance"}) and identifier(a["local_name"]))
    require(type(d) is dict and set(d) in ({"folder_id","parent_id","period","observed_on","coverage","folders","files"},
                                                  {"folder_id","parent_id","period","observed_on","coverage","folders","files","acquisition_evidence"})
            and d["coverage"] in ("complete","partial") and type(d["folders"]) is list and type(d["files"]) is list
            and len(d["folders"])+len(d["files"])<=MAX_FILES)
    ids={d["folder_id"]};require(token(d["folder_id"]));children=Counter();partial=set();folders=[]
    for f in d["folders"]:
        require(exact_keys(f,{"id","parent_id","coverage"}) and token(f["id"]) and token(f["parent_id"])
                and f["id"] not in ids and f["coverage"] in ("complete","partial"))
        ids.add(f["id"]);children[f["parent_id"]]+=1;folders.append(dict(f,expected_count=0))
    parents=set(ids);files=[]
    for item in d["files"]:
        require(exact_keys(item,{"id","parent_id","mime","local_name"}) and token(item["id"])
                and item["id"] not in ids and item["parent_id"] in parents and identifier(item["mime"]))
        ids.add(item["id"]);children[item["parent_id"]]+=1
        if item["local_name"] is None or item["mime"] not in EXTENSIONS:
            partial.add(item["parent_id"]);continue
        require(identifier(item["local_name"]))
        files.append(dict(id=item["id"],parent_id=item["parent_id"],mime=item["mime"],
                          file=dict(name=item["local_name"],sha256="0"*64)))
    for f in folders:
        f["expected_count"]=children[f["id"]]
        if f["id"] in partial:f["coverage"]="partial"
    manifest["drive"]=dict(folder_id=d["folder_id"],parent_id=d["parent_id"],period=d["period"],
                           observed_on=d["observed_on"],coverage="partial" if d["folder_id"] in partial else d["coverage"],
                           enumeration_sha256=pin(encode(d)),expected_count=children[d["folder_id"]],folders=folders,files=files)
    if "acquisition_evidence" in d:
        evidence=d["acquisition_evidence"]
        from am_hub_fiscal_drive_purchases import _spec
        _spec(evidence,".json")
        manifest["drive"]["acquisition_evidence"]=evidence
    manifest["arca"]=dict(file=dict(name=a["local_name"],sha256="0"*64),observed_on=a["observed_on"],
                          coverage=a["coverage"],review_sha256=pin(encode(a)),provenance=a["provenance"])
    # Check full scope/tree before touching *any* artifact bytes.
    _capture(manifest["arca"],period,today)
    _drive_capture(manifest["drive"],policy["folder_id"],period,today)
    packet_total=0;known={}
    for spec in (manifest["arca"]["file"],*(f["file"] for f in files)):
        name=spec["name"]
        if name not in known:
            raw=read_private(source_dir,name,limit=MAX_BYTES)
            known[name]=pin(raw);packet_total+=len(raw);require(packet_total<=MAX_PACKET_BYTES)
        spec["sha256"]=known[name]
    if "acquisition_evidence" in manifest["drive"]:
        from am_hub_fiscal_drive_purchases import _read_bytes
        from am_hub_fiscal_drive_acquisition import verify_acquisition_evidence
        proof=_read_bytes(source_dir,manifest["drive"]["acquisition_evidence"],limit=MAX_MANIFEST)
        verify_acquisition_evidence(proof,manifest,policy["folder_id"])
    require(read_private(policy_dir,POLICY_NAME,limit=MAX_MANIFEST)==policy_bytes)
    return encode(manifest)
