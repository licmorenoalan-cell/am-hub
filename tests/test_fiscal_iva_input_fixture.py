from datetime import date
from decimal import Decimal
from hashlib import sha256
from copy import deepcopy

import pytest

from am_hub_fiscal_iva_input_fixture import estimate_fixture, fixture_pin, CONTROL_FIELDS, BALANCE_FIELDS
from am_hub_fiscal_onboarding import validate_cuit

OWNER="00000000019"; AGENT="00000000027"; OTHER="00000000035"
# Valid non-real 00-prefixed synthetic identities only.
for cuit in (OWNER,AGENT,OTHER): validate_cuit(cuit)
DAY=date(2027,1,4);PERIOD="2026-12"


def cash(value): return str(int(Decimal(str(value))*100)).zfill(15)
def line(text):return text.encode("cp1252")
def idfields(kind,pv,number):return kind+f"{pv:05d}{number:020d}"
def otherfields(other):return "80"+other.zfill(20)


def sales(kind,number,net,tax,*,rate="0005",other=OTHER,pv=1):
    prefix=idfields(kind,pv,number)
    head=("20261210"+prefix+f"{number:020d}"+otherfields(other)+"CLIENTE FICTÍCIO".ljust(30)+
          cash(Decimal(str(net))+Decimal(str(tax)))+cash(0)*7+"PES0001000000"+"1 "+cash(0)+"00000000")
    alic=prefix+cash(net)+rate+cash(tax)
    assert len(line(head))==266 and len(line(alic))==62
    return line(head),line(alic)


def purchases(kind,number,net,tax,*,rate="0005",other=AGENT,pv=2,perception="0"):
    prefix=idfields(kind,pv,number)
    head=("20261209"+prefix+" "*16+otherfields(other)+"PROVEEDOR FICTÍCIO".ljust(30)+
          cash(Decimal(str(net))+Decimal(str(tax))+Decimal(perception))+cash(0)*2+cash(perception)+cash(0)*4+
          "PES0001000000"+"10"+cash(tax)+cash(0)+"0"*11+" "*30+cash(0))
    alic=prefix+otherfields(other)+cash(net)+rate+cash(tax)
    assert len(line(head))==325 and len(line(alic))==84
    return line(head),line(alic)


def join(rows):return b"\r\n".join(rows)+b"\r\n" if rows else b""


def fixture():
    s=[sales("001",1,"1000","210"),sales("002",2,"100","21"),sales("003",3,"50","10.50")]
    p=[purchases("001",7,"400","84",perception="3.40"),purchases("003",8,"20","4.20"),
       purchases("001",9,"200","21",rate="0004",other=OTHER)]
    files=dict(ventas_cbte=join([x[0] for x in s]),ventas_alicuotas=join([x[1] for x in s]),
               compras_cbte=join([x[0] for x in p]),compras_alicuotas=join([x[1] for x in p]),
               retenciones=f"767;9999;{OTHER};;2026-12-12;1;00001-00000001;112;5,50\r\n".encode(),
               percepciones=f"9999;{AGENT};;2026-12-09;1;00002-00000007;3,40\r\n".encode())
    manifest=dict(mode="SOLO_FIXTURES",profile="DEMO-FICHA",cuit=OWNER,period=PERIOD,
                  coverage="ordinary_A_ARS_no_prorrateo_no_specials_reviewed_fixture",no_movement=False,files={})
    pin(files,manifest)
    base=dict(cuit=OWNER,period=PERIOD,observed_on=DAY.isoformat())
    control=dict(base,source="DEMO_INDEPENDENT_LEDGER_TOTALS",regimes=["9999"],amounts=dict(
        ventas_operaciones_neto="1100.00",ventas_nc_neto="50.00",ventas_operaciones_iva="231.00",ventas_nc_iva="10.50",
        compras_operaciones_neto="600.00",compras_nc_neto="20.00",compras_operaciones_iva="105.00",compras_nc_iva="4.20",
        retenciones="5.50",percepciones="3.40"))
    balances=dict(base,source="DEMO_INDEPENDENT_BALANCES_AND_ADJUSTMENTS",previous_period="2026-11",deductions_coverage="payments_and_restitutions_disjoint_from_ret_percep_reviewed_fixture",amounts=dict(
        tecnico_anterior="20.00",libre_anterior_bruto="50.00",libre_ya_utilizado="10.00",debito_ajuste_positivo="2.00",
        debito_ajuste_negativo="1.00",credito_ajuste_positivo="3.00",credito_ajuste_negativo="2.00",
        pagos_a_cuenta="2.00",restituciones_deducciones="1.00"))
    pin_controls(manifest,control,balances)
    return files,manifest,control,balances


def pin_controls(manifest,control,balances):
    manifest.update(control_sha256=fixture_pin(control),balances_sha256=fixture_pin(balances))


def pin(files,manifest):
    manifest["files"]={k:dict(sha256=sha256(v).hexdigest(),records=len(v.splitlines())) for k,v in files.items()}


def run(case):return estimate_fixture(*case,observed_on=DAY)


def test_layout_exact_crossed_credit_notes_and_final_balance():
    case=fixture(); result=run(case)
    assert result["debito"]==Decimal("236.20") # 231 + 4.20 + 2 -1
    assert result["credito"]==Decimal("116.50") # 105 +10.50 +3 -2
    assert result["tecnico_arca"]==Decimal("99.70")
    assert result["libre_previo_neto"]==Decimal("40")
    assert result["deducciones_netas"]==Decimal("9.90")
    assert result["saldo_pagar"]==Decimal("49.80") and result["libre_favor"]==0
    assert not any(result[k] for k in ("presentacion_allowed","import_allowed","vep_allowed","draft_allowed","payment_allowed","external_actions"))


def test_credit_carry_separately_and_explicit_zero_documents():
    case=fixture(); case[3]["amounts"]["tecnico_anterior"]="200.00";pin_controls(case[1],case[2],case[3])
    result=run(case)
    assert result["tecnico_favor"]==Decimal("80.30") and result["libre_favor"]==Decimal("49.90")
    assert result["saldo_pagar"]==0
    files,manifest,control,balances=fixture()
    files={k:b"" for k in files};pin(files,manifest);manifest["no_movement"]=True
    control["amounts"]={k:"0.00" for k in CONTROL_FIELDS};balances["amounts"]={k:"0.00" for k in BALANCE_FIELDS}
    pin_controls(manifest,control,balances)
    result=run((files,manifest,control,balances));assert result["saldo_pagar"]==0 and result["libre_favor"]==0
    manifest["no_movement"]=False
    with pytest.raises(ValueError,match="Sin movimiento"): run((files,manifest,control,balances))


@pytest.mark.parametrize("role,mutate,reason",[
    ("ventas_cbte",lambda r:r[:-1],"Longitud fija"),
    ("compras_cbte",lambda r:r[:239]+b"x"+r[240:],"Importe de registro"),
    ("ventas_cbte",lambda r:r[:8]+b"006"+r[11:],"Tipo fuera"),
    ("ventas_cbte",lambda r:b"20261110"+r[8:],"Fecha fuera"),
    ("compras_cbte",lambda r:b"20261299"+r[8:],"Fecha de fuente"),
    ("ventas_cbte",lambda r:r[:228]+b"DOL"+r[231:],"Moneda"),
    ("compras_cbte",lambda r:r[:239]+cash(80).encode()+r[254:],"Crédito computable"),
    ("ventas_cbte",lambda r:r[:108]+cash(999).encode()+r[123:],"Total de comprobante"),
    ("compras_alicuotas",lambda r:r[:65]+b"9999"+r[69:],"Alícuota desconocida"),
    ("ventas_alicuotas",lambda r:r[:47]+cash(200).encode()+r[62:],"IVA liquidado"),
    ("ventas_cbte",lambda r:r[:36]+b"0"*19+b"9"+r[56:],"Rango de comprobantes"),
    ("compras_cbte",lambda r:r[:237]+b"2"+r[238:],"Alícuota huérfana"),
    ("ventas_cbte",lambda r:r[:108]+b"-"+r[109:],"Importe de registro"),
])
def test_fixed_width_mutation_even_if_repinned_is_held(role,mutate,reason):
    files,manifest,control,balances=fixture();rows=files[role].splitlines();rows[0]=mutate(rows[0]);files[role]=join(rows);pin(files,manifest)
    with pytest.raises(ValueError,match=reason):run((files,manifest,control,balances))


@pytest.mark.parametrize("mode",["duplicate","orphan","reorder","conflicting_duplicate","missing_aliquot"])
def test_duplicate_or_missing_rows_never_silently_deduplicate(mode):
    files,manifest,control,balances=fixture()
    h=files["ventas_cbte"].splitlines();a=files["ventas_alicuotas"].splitlines()
    if mode in ("duplicate","conflicting_duplicate"):
        h.append(h[0] if mode=="duplicate" else h[0][:108]+cash(999).encode()+h[0][123:]);a.append(a[0])
    elif mode=="orphan":a.append(a[0])
    elif mode=="reorder":a.reverse()
    else:a.pop()
    files["ventas_cbte"]=join(h);files["ventas_alicuotas"]=join(a);pin(files,manifest)
    with pytest.raises(ValueError):run((files,manifest,control,balances))


@pytest.mark.parametrize("mode",["other_period","missing","wrong_cuit","amount","unknown_regime","missing_perception","extra_perception","duplicate_date","negative"])
def test_deductions_and_carry_never_invent_missing_or_duplicate_credit(mode):
    files,manifest,control,balances=fixture()
    if mode=="other_period":balances["previous_period"]="2026-10"
    elif mode=="missing":del balances["amounts"]["libre_ya_utilizado"]
    elif mode=="wrong_cuit":control["cuit"]=OTHER
    elif mode=="amount":control["amounts"]["retenciones"]="0.00"
    elif mode=="unknown_regime":control["regimes"]=[]
    elif mode=="missing_perception":files["percepciones"]=b"";control["amounts"]["percepciones"]="0.00"
    elif mode=="extra_perception":files["percepciones"]=files["percepciones"].replace(b"3,40",b"4,40");control["amounts"]["percepciones"]="4.40"
    elif mode=="duplicate_date":files["percepciones"]+=files["percepciones"].replace(b"2026-12-09",b"2026-12-10")
    else:files["retenciones"]=files["retenciones"].replace(b"5,50",b"-5,50")
    pin(files,manifest);pin_controls(manifest,control,balances)
    with pytest.raises(ValueError):run((files,manifest,control,balances))


def test_scope_and_hash_and_counts_cannot_be_bypassed_by_empty_file():
    case=fixture()
    for wrong in ("hash","row_count","owner","open","missing_role","control","free_uses"):
        files,manifest,control,balances=deepcopy(case)
        observed=DAY
        if wrong=="hash":files["retenciones"]=b""
        elif wrong=="row_count":manifest["files"]["ventas_cbte"]["records"]+=1
        elif wrong=="owner":manifest["cuit"]=OTHER
        elif wrong=="open":observed=date(2026,12,30)
        elif wrong=="missing_role":del files["compras_alicuotas"]
        elif wrong=="control":control["amounts"]["compras_operaciones_neto"]="601.00"
        else:balances["amounts"]["libre_ya_utilizado"]="51.00"
        pin_controls(manifest,control,balances)
        with pytest.raises(ValueError):estimate_fixture(files,manifest,control,balances,observed_on=observed)


def test_changed_control_without_fresh_pin_is_held_and_revision_changes_on_new_fixture():
    case=fixture();first=run(case)["input_revision"]
    case[3]["amounts"]["tecnico_anterior"]="21.00"
    with pytest.raises(ValueError,match="Controles cambiaron"):run(case)
    pin_controls(case[1],case[2],case[3]);assert run(case)["input_revision"]!=first


def test_two_rates_in_one_invoice_and_identical_sequence_other_supplier():
    files,manifest,control,balances=fixture()
    h=files["ventas_cbte"].splitlines();a=files["ventas_alicuotas"].splitlines()
    h[0]=h[0][:108]+cash(1320.50).encode()+h[0][123:241]+b"2"+h[0][242:]
    a.insert(1,a[0][:28]+cash(100).encode()+b"0004"+cash("10.50").encode())
    files["ventas_cbte"]=join(h);files["ventas_alicuotas"]=join(a)
    # The same invoice number/PV for a different supplier is not a duplicate.
    p=files["compras_cbte"].splitlines();pa=files["compras_alicuotas"].splitlines()
    p[2]=p[2][:16]+f"{7:020d}".encode()+p[2][36:]
    pa[2]=pa[2][:8]+f"{7:020d}".encode()+pa[2][28:]
    files["compras_cbte"]=join(p);files["compras_alicuotas"]=join(pa)
    control["amounts"].update(ventas_operaciones_neto="1200.00",ventas_operaciones_iva="241.50")
    pin(files,manifest);pin_controls(manifest,control,balances)
    assert run((files,manifest,control,balances))["debito"]==Decimal("246.70")
    a[1]=a[1][:43]+b"0005"+cash(21).encode();files["ventas_alicuotas"]=join(a);pin(files,manifest)
    with pytest.raises(ValueError,match="repetida"):run((files,manifest,control,balances))


@pytest.mark.parametrize("role,old,new",[("retenciones",OTHER.encode(),AGENT.encode()),
    ("retenciones",b"00001-00000001",b"00001-00000003"),
    ("percepciones",b"00002-00000007",b"00002-00000008")])
def test_credit_documents_cannot_link_to_other_customer_or_invoice(role,old,new):
    files,manifest,control,balances=fixture();files[role]=files[role].replace(old,new)
    pin(files,manifest)
    with pytest.raises(ValueError):run((files,manifest,control,balances))


def test_nonoverlap_of_payments_and_deductions_must_be_explicitly_reviewed():
    files,manifest,control,balances=fixture();balances["deductions_coverage"]="unknown"
    pin_controls(manifest,control,balances)
    with pytest.raises(ValueError,match="no solapamiento"):run((files,manifest,control,balances))


def test_retention_higher_than_linked_invoice_iva_held_not_clamped():
    files,manifest,control,balances=fixture();files["retenciones"]=files["retenciones"].replace(b"5,50",b"211,00")
    control["amounts"]["retenciones"]="211.00";pin(files,manifest);pin_controls(manifest,control,balances)
    with pytest.raises(ValueError,match="superior a su IVA"):run((files,manifest,control,balances))


def test_zero_padded_certificate_alias_cannot_count_same_credit_twice_even_if_repinned():
    files,manifest,control,balances=fixture()
    files["retenciones"]+=files["retenciones"].replace(b";112;",b";000112;")
    control["amounts"]["retenciones"]="11.00";pin(files,manifest);pin_controls(manifest,control,balances)
    with pytest.raises(ValueError,match="duplicado"):run((files,manifest,control,balances))


def test_numeric_regime_aliases_are_not_two_reviewed_regimes():
    files,manifest,control,balances=fixture();control["regimes"]=["999","0999"]
    files["retenciones"]=files["retenciones"].replace(b";9999;",b";999;")
    files["percepciones"]=files["percepciones"].replace(b"9999;",b"999;")
    pin(files,manifest);pin_controls(manifest,control,balances)
    with pytest.raises(ValueError,match="alias"):run((files,manifest,control,balances))


def test_sales_perception_uncategorized_is_held_even_if_total_balances():
    files,manifest,control,balances=fixture();rows=files["ventas_cbte"].splitlines()
    rows[0]=rows[0][:108]+cash(1211).encode()+rows[0][123:138]+cash(1).encode()+rows[0][153:]
    files["ventas_cbte"]=join(rows);pin(files,manifest)
    with pytest.raises(ValueError,match="no categorizados"):run((files,manifest,control,balances))
