from datetime import date
from decimal import Decimal
from hashlib import sha256
import json
import pytest

from am_hub_fiscal_iva_prior_history import review_prior_history, FORMAT, prior_periods
from test_fiscal_iva_historical_replay import pdf
from test_fiscal_iva_local_check import DDJJ, ACK
from test_fiscal_iva_deduction_replay import xlsx, row

TODAY = date(2026,12,25)
OWNER = "00000000019"
PERIODS = prior_periods("2026-12")


def packet(tmp_path):
    m = dict(format=FORMAT, owner_cuit=OWNER, target_period="2026-12", observed_on=TODAY.isoformat(), periods={})
    folders={}
    for i, period in enumerate(PERIODS):
        root=tmp_path/period;root.mkdir(mode=0o700)
        filed=date(2026,int(period[-2:])+1,15)
        ref=str(9999999990+i);digest=hex(i+1)[2:]*32
        ddjj=DDJJ.split("  Saldo técnico")[0].replace("202611",period.replace("-","")).replace("15/12/2026",filed.strftime("%d/%m/%Y")).replace("9999999990",ref)+f"""
 F.2051 V.100 {digest}
 Total del débito fiscal del período $ 31,50
 Total del crédito fiscal del período $ 66.927,00
 Saldo técnico a favor del contribuyente del período anterior $ 0,00
 Saldo técnico a favor del contribuyente $ 66.895,50
 Saldo técnico a favor de ARCA $ 0,00
 Saldo técnico a favor del contribuyente $ 66.895,50
 Saldo a favor de libre disponibilidad del periodo anterior neto de usos $ 5,00
 Total de retenciones, percepciones y pagos a cuenta neto de restituciones $ 58,25
 Saldo de libre disponibilidad a favor del contribuyente del período $ 63,25
"""
        ack=ACK.replace("2026-11",period).replace("2026-12-15",filed.isoformat()).replace("9999999990",ref)+f"Verificador de integridad (algorítmo MD5)\n[{digest}]\n"
        day=period+"-01"
        # Repeated cross-month cert and document, intentionally ambiguous.
        raws=dict(ddjj=pdf(ddjj),acuse=pdf(ack),applied_ret=f"767;214;0;00000000000;;{day};1;0000000000000001;0000000001;10.25\n".encode(),
                  applied_perc=(f"493;0;00000000000;;{day};1;0000000000000001;20.25\n493;0;00000000000;;{day};1;0000000000000001;30\n493;0;00000000000;;{day};3;0000000000000001;-2.25\n").encode())
        dates={'Fecha Ret./Perc.':f'01/{period[-2:]}/2026','Fecha Comprobante':f'01/{period[-2:]}/2026','Fecha Ingreso':f'02/{period[-2:]}/2026'}
        raws['source_perc']=xlsx([row('1' if i in (2,3) else str(100+i),20.25,**dates),row(str(200+i),30,**dates),
                                 row(str(300+i),-2.25,doc_type='NOTA DE CREDITO',**dates)])
        m["periods"][period]=dict(reference=ref,filed_on=filed.isoformat(),files={})
        folders[period]={}
        for role,b in raws.items():
            p=root/(role+(".pdf" if role in ("ddjj","acuse") else ".xlsx" if role=="source_perc" else ".csv"));p.write_bytes(b);p.chmod(0o600)
            m["periods"][period]["files"][role]=dict(name=p.name,sha256=sha256(b).hexdigest());folders[period][role]=root
    return folders,m


def run(f,m,pin=None):
    raw=json.dumps(m).encode()
    return review_prior_history(f,raw,expected_manifest_sha256=pin or sha256(raw).hexdigest(),today=TODAY)


def test_five_prior_periods_cross_year():
    assert prior_periods("2027-02")==["2026-09","2026-10","2026-11","2026-12","2027-01"]


def test_documentary_match_keeps_prior_use_unknown_and_only_aggregates(tmp_path):
    f,m=packet(tmp_path);r=run(f,m)
    assert r["disposition"]=="historical_five_period_documentary_match"
    assert r["calculation"]=="HOLD" and not r["future_deductions_ready"] and r["external_actions"]==0
    assert r["collisions"]==dict(retention_certificate_groups_repeated=1,retention_certificate_cross_month_groups=1,
        retention_certificate_cross_month_occurrences=5,retention_certificate_cross_month_max_periods=5,
        perception_document_date_groups_repeated=5,perception_signed_key_groups_repeated=0,perception_document_cross_month_groups=1,
        perception_document_cross_month_occurrences=15,perception_document_cross_month_max_periods=5)
    assert all(v["applied_net"]==Decimal("58.25") and v["pair_match"] for v in r["periods"].values())
    assert all(v["independent_perception_signed_multiset_match"] and v["independent_perception_rows"]==3 for v in r["periods"].values())
    assert r["independent_perception_collisions"]==dict(certificate_cross_period_groups=1,certificate_occurrences=2,
        certificate_same_literal_conflicting_payload_groups=1,certificate_numeric_alias_groups=0,
        document_cross_period_groups=1,document_occurrences=15,document_distinct_literal_certificates=14,
        document_distinct_amounts=3,document_groups_with_repeated_canonical_certificates=1)
    assert "potential_independent_perception_certificate_collision" in r["holds"]
    assert len(r["reported_carry"])==4 and "reported_carry_difference_requires_review" in r["holds"]
    assert all(v["current_prior_free_net_reported"]==Decimal("5.00") for v in r["reported_carry"].values())
    serialized=json.dumps(r,default=str)
    assert OWNER not in serialized and "9999999990" not in serialized and "sha256" not in serialized and "applied_ret.csv" not in serialized


@pytest.mark.parametrize("mutation",["missing_period","extra_period","owner","reference","filed_on","future","before_filed","wrong_pin",
                                    "duplicate_reference","file_reuse","changed_file","repinned_amount","repinned_date","public_file","bad_manifest_pin","missing_source","source_pin","source_changed_amount","source_dup_cert","source_wrong_period"])
def test_fail_closed_history(tmp_path,mutation):
    f,m=packet(tmp_path);p=m["periods"][PERIODS[0]]
    if mutation=="missing_period":del m["periods"][PERIODS[0]]
    elif mutation=="extra_period":m["periods"]["2026-12"]=p
    elif mutation=="owner":m["owner_cuit"]="0000000027"
    elif mutation=="reference":p["reference"]="8888888888"
    elif mutation=="filed_on":p["filed_on"]="2026-08-14"
    elif mutation=="future":m["observed_on"]="2026-12-26"
    elif mutation=="before_filed":m["observed_on"]="2026-12-01"
    elif mutation=="wrong_pin":p["files"]["applied_ret"]["sha256"]="b"*64
    elif mutation=="duplicate_reference":p["reference"]=m["periods"][PERIODS[1]]["reference"]
    elif mutation=="file_reuse":p["files"]["applied_ret"]["sha256"]=m["periods"][PERIODS[1]]["files"]["applied_ret"]["sha256"]
    elif mutation=="missing_source":del p["files"]["source_perc"]
    elif mutation=="source_pin":p["files"]["source_perc"]["sha256"]="d"*64
    elif mutation.startswith("source_"):
        spec=p["files"]["source_perc"];file=f[PERIODS[0]]["source_perc"]/spec["name"]
        dates={'Fecha Ret./Perc.':'01/08/2026' if mutation=="source_wrong_period" else '01/07/2026','Fecha Comprobante':'01/07/2026','Fecha Ingreso':'02/07/2026'}
        b=xlsx([row('1',20.26 if mutation=="source_changed_amount" else 20.25,**dates),row('1' if mutation=="source_dup_cert" else '2',30,**dates),
                row('3',-2.25,doc_type='NOTA DE CREDITO',**dates)])
        file.write_bytes(b);spec["sha256"]=sha256(b).hexdigest()
    elif mutation in ("repinned_amount","repinned_date","changed_file","public_file"):
        spec=p["files"]["applied_ret"];file=f[PERIODS[0]]["applied_ret"]/spec["name"]
        if mutation=="public_file":file.chmod(0o644)
        else:
            b=file.read_bytes().replace(b"10.25",b"10.26") if mutation!="repinned_date" else file.read_bytes().replace(b"2026-07-01",b"2026-08-01")
            file.write_bytes(b)
            if mutation.startswith("repinned"):spec["sha256"]=sha256(b).hexdigest()
    r=run(f,m,pin="a"*64 if mutation=="bad_manifest_pin" else None)
    assert r["disposition"]=="source_or_scope_unverified" and "periods" not in r and "collisions" not in r and not r["future_deductions_ready"]


def test_cli_local_stdin_and_nonzero_malformed(monkeypatch,capsys,tmp_path):
    from io import TextIOWrapper,BytesIO
    import sys
    from am_hub_fiscal_iva_prior_history import main
    f,m=packet(tmp_path)
    manifest=json.dumps(m)
    envelope=json.dumps(dict(manifest_json=manifest,folders=f),default=str).encode()
    monkeypatch.setattr(sys,'argv',['history','--manifest-sha256',sha256(manifest.encode()).hexdigest()])
    monkeypatch.setattr(sys,'stdin',TextIOWrapper(BytesIO(envelope)))
    assert main()==0
    assert json.loads(capsys.readouterr().out)['future_deductions_ready'] is False
    monkeypatch.setattr(sys,'stdin',TextIOWrapper(BytesIO(b'{"broken":true}')))
    assert main()==1
    assert json.loads(capsys.readouterr().out)['disposition']=='source_or_scope_unverified'


def test_repeated_independent_certificate_conflicting_document_amount_date(tmp_path):
    f,m=packet(tmp_path);period=PERIODS[3];p=m["periods"][period]
    # Same literal certificate as prior period, different document/date/amount.
    # Offset another positive amount so declared net stays identical.
    dates={'Fecha Ret./Perc.':'01/10/2026','Fecha Comprobante':'01/10/2026','Fecha Ingreso':'02/10/2026'}
    raw=xlsx([row('1',21.25,**dict(dates,**{'Numero Comprobante':'0000000000000002'})),
              row('203',29,**dates),row('303',-2.25,doc_type='NOTA DE CREDITO',**dates)])
    applied=(b"493;0;00000000000;;2026-10-01;1;0000000000000002;21.25\n"
             b"493;0;00000000000;;2026-10-01;1;0000000000000001;29\n"
             b"493;0;00000000000;;2026-10-01;3;0000000000000001;-2.25\n")
    for role,b in (("source_perc",raw),("applied_perc",applied)):
        spec=p["files"][role];(f[period][role]/spec["name"]).write_bytes(b);spec["sha256"]=sha256(b).hexdigest()
    r=run(f,m)
    assert r["periods"][period]["independent_perception_signed_multiset_match"] and not r["future_deductions_ready"]
    c=r["independent_perception_collisions"]
    assert c["certificate_same_literal_conflicting_payload_groups"]==1 and c["certificate_occurrences"]==2
    assert c["document_groups_with_repeated_canonical_certificates"]==0
    assert "potential_independent_perception_certificate_collision" in r["holds"]
