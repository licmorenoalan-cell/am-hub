from datetime import date
from decimal import Decimal
from hashlib import sha256
import pytest

from am_hub_fiscal_iva_sct_movement import RUBRICS, TAIL, review_sct_filed_movement
from test_fiscal_iva_historical_replay import pdf, setup_case, run, held, TODAY, OWNER, PERIOD

def movement_text(**overrides):
    amounts={k:"0,00" for k,_ in RUBRICS}
    amounts.update(debit="31,50",credit="66.927,00",technical_favor="66.895,50",
                   prior_free_gross="8,00",compensations="2,00",refunds_transfers="1,00",
                   gross_ret_perc="60,50",restitutions="2,25",free_favor="63,25")
    amounts.update(overrides)
    return "\n".join([
      "CUIT nº: 00-00000001-9   Establecimiento: 0",
      "IVA Simple   Apellido y Nombre o Razón Social: DEMO",
      "F. 2051   Versión 101   Fecha de la Operación: 15/01/2027 10:00",
      "Datos de la Declaración Jurada","Período Impuesto Concepto Subconcepto","Fiscal",
      "2026/12   30 - IMPUESTO AL VALOR AGREGADO   19 - DECLARACIÓN JURADA   19 - DECLARACIÓN JURADA",
      "LEY 23349 y sus modificaciones","Determinación del Impuesto",
      *[label+" $ "+amounts[k] for k,label in RUBRICS],*TAIL])

def strict_pair():
    # Synthetic full *structure*, no real captured content or IDs.
    digest="a"*32
    detail="\n".join([
        "IVA SIMPLE", "Inicio / Comprobante Declaración Jurada","Inicio / Comprobante Declaración Jurada",
        "Comprobante Declaración Jurada | 12/2026","Original - Presentada",
        "A continuación, podés visualizar e imprimir el formulario de la declaración jurada que presentaste.",
        "CUIT   Denominación","00-00000001-9   DEMO","Período   Secuencia",
        "IMPUESTO AL VALOR   202612   Original","AGREGADO   Fecha de Presentación   Nro. de Transacción",
        "15/01/2027   9999999990","Código de identificación de","presentación (MD5)",
        "F.2051 V.100 "+digest,"Determinación del impuesto",
        "Total del débito fiscal del período $ 31,50","Total del crédito fiscal del período $ 66.927,00",
        "Saldo técnico a favor del contribuyente del período anterior $ 0,00",
        "Saldo técnico a favor del contribuyente $ 66.895,50",
        "Determinación de la posición mensual","Saldo técnico a favor de ARCA $ 0,00",
        "Saldo técnico a favor del contribuyente $ 66.895,50",
        "Saldo a favor de libre disponibilidad del período anterior neto de usos $ 5,00",
        "Total de retenciones, percepciones y pagos a cuenta neto de restituciones $ 58,25",
        "Saldo de libre disponibilidad a favor del contribuyente del período $ 63,25",
        "Declaro que los datos consignados en este formulario son correctos, completos y que he confeccionado la presente",
        "utilizando la aplicación aprobada por ARCA, sin omitir ni falsear dato alguno que deba contener, siendo fiel expresión",
        "de la verdad conforme lo dispuesto por el artículo 28 del Decreto 1397/79, texto sustituido por el artículo 1 de su",
        "similar N° 658/02"])
    receipt="\n".join([
        "Presentación de DJ por Internet","Acuse de recibo de DJ","Organismo Recaudador: ARCA",
        "Formulario: 2051 v101 - IVA SIMPLE","CUIT: 00-00000001-9","Impuesto: 30 - IVA",
        "Concepto: 19 - OBLIGACION","MENSUAL/ANUAL","Subconcepto: 19 - OBLIGACION","MENSUAL/ANUAL",
        "Período: 2026-12","Nro. verificador: 999999","Cantidad de registros: 99",
        "Fecha de Presentación: 2027-01-15 Hora: 10:00:00","Nro. de Transacción: 9999999990",
        "Código de Control: DEMO01","Usuario autenticado por: ARCA (ClaveFiscal)",
        "[999999F2051."+digest+".b99]","Verificador de integridad (algorítmo MD5)","["+digest+"]",
        "Conserve este Acuse de Recibo como comprobante de presentación","Datos sujetos a verificación"])
    return pdf(detail),pdf(receipt)

def install_strict_pair(save):
    d,a=strict_pair();save("ddjj",d);save("acuse",a)


def replay(text=None, *, orig=None, pins=None, owner=OWNER, period=PERIOD, reference="9999999990", observed=TODAY,today=TODAY):
    m=pdf(movement_text() if text is None else text)
    d,a=strict_pair() if orig is None else orig
    return review_sct_filed_movement(m,d,a,owner=owner,period=period,expected_reference=reference,observed_on=observed,today=today,
            pins=pins or {k:sha256(v).hexdigest() for k,v in dict(sct_movement=m,ddjj=d,acuse=a).items()})

def safe(result):
    held(result)
    assert result["sct_transaction_linked"] is False and result["sct_sequence_linked"] is False
    assert result["current_availability_verified"] is False and not result["authority_verified"] and not result["eligibility_verified"]
    assert OWNER not in str(result) and "9999999990" not in str(result)

def test_sct_context_matches_exact_minute_reported_gross_uses_and_restitutions():
    r=replay();safe(r)
    assert r["disposition"]=="filing_recorded_contextual_match" and r["contextual_corroboration"]
    assert r["gross_prior_free"]==Decimal("8.00") and r["prior_uses"]==Decimal("3.00") and r["prior_free_net"]==Decimal("5.00")
    assert r["gross_ret_perc"]==Decimal("60.50") and r["reported_restitutions"]==Decimal("2.25")
    assert r["deductions_net"]==Decimal("58.25") and r["technical_favor"]==Decimal("66895.50")
    assert r["free_favor"]==Decimal("63.25") and r["reported_only"] is True

@pytest.mark.parametrize("change",[
    ("00-00000001-9","00-00000002-7"), ("Establecimiento: 0","Establecimiento: 1"),
    ("Razón Social: DEMO","Razón Social: OTRO"), ("2026/12   30","2026/11   30"),
    ("30 - IMPUESTO","31 - IMPUESTO"), ("19 - DECLARACIÓN","20 - DECLARACIÓN"),
    ("Versión 101","Versión 100"), ("10:00","10:01"), ("15/01/2027","14/01/2027"),
    ("Determinación del Impuesto","Determinación distinta"), ("pagina 1 de 1","pagina 1 de 2"),
    ("cuit importe","cuit importe\nDEMO $ 1,00"),
    ("total compensaciones $ 2,00","total compensaciones $ 2,00\nunknown $ 0,00"),
    ("total compensaciones $ 2,00\n",""),
    ("total compensaciones $ 2,00","total devoluciones/transferencias $ 2,00"),
    ("total compensaciones $ 2,00","total compensaciones $ -2,00"),
    ("total compensaciones $ 2,00","total compensaciones $ 9,00"),
    ("total compensaciones $ 2,00","total compensaciones $ 2,01"),
    ("saldo tecnico a favor del responsable del periodo $ 66.895,50","saldo tecnico a favor del responsable del periodo $ 66.895,51"),
    ("total retenciones y percepciones en el periodo $ 60,50","total retenciones y percepciones en el periodo $ 60,51"),
    ("saldo de libre disponibilidad a favor del contribuyente del periodo $ 63,25","saldo de libre disponibilidad a favor del contribuyente del periodo $ 63,24"),
    ("total credito fiscal del periodo $ 66.927,00","total credito fiscal del periodo $ 66.92,00"),
    ("saldo a favor del contribuyente liberado $ 0,00","saldo a favor del contribuyente liberado $ 1,00"),
    ("monto de retenciones agropecuarias reintegrado en el periodo $ 0,00","monto de retenciones agropecuarias reintegrado en el periodo $ 1,00"),
    ("saldo de impuesto a favor de arca $ 0,00","saldo de impuesto a favor de arca $ 1,00"),
    ("total compensaciones $ 2,00\ntotal devoluciones/transferencias $ 1,00",
     "total devoluciones/transferencias $ 1,00\ntotal compensaciones $ 2,00"),
])
def test_mutated_official_context_rubric_or_arithmetic_fails_closed(change):
    t=movement_text().replace(*change)
    assert t!=movement_text()
    r=replay(t);safe(r);assert r["disposition"]=="HOLD" and not r["contextual_corroboration"]
    assert "gross_prior_free" not in r

@pytest.mark.parametrize("kw",[{"owner":"00000000027"},{"period":"2026-11"},{"reference":"9999999991"},
                               {"observed":date(2027,1,14)},{"observed":date(2027,1,25)},{"pins":{"sct_movement":"1"*64,"ddjj":"2"*64,"acuse":"3"*64}}])
def test_wrong_scope_pin_or_date(kw):
    r=replay(**kw);safe(r);assert r["disposition"]=="HOLD"

def add_sct(p,m,text):
    data=pdf(text); path=p/"sct.pdf";path.write_bytes(data);path.chmod(0o600)
    m["files"]["sct_movement"]={"name":path.name,"sha256":sha256(data).hexdigest()}

def test_optional_real_layout_in_historical_cli_preserves_holds_and_matches_signed_rubrics(tmp_path,monkeypatch):
    p,s,m,_,save=setup_case(tmp_path,monkeypatch)
    install_strict_pair(save)
    add_sct(p,m,movement_text())
    result=run(p,s,m);held(result)
    assert result["sct_movement_corroboration"]["contextual_corroboration"]
    assert result["sct_deduction_gross_restitution_control"]["matches"]
    assert result["reported_position_arithmetic"]["gross_prior_free_reported_sct"]==Decimal("8.00")
    assert result["reported_position_arithmetic"]["prior_uses_reported_sct"]==Decimal("3.00")
    assert result["reported_position_arithmetic"]["gross_prior_free"]=="not_verified"
    assert "prior_balances_and_uses_not_independently_verified" in result["coverage_holds"]

def test_equal_net_distinct_gross_restitution_is_conflict_not_filing_readiness(tmp_path,monkeypatch):
    p,s,m,_,save=setup_case(tmp_path,monkeypatch)
    install_strict_pair(save)
    add_sct(p,m,movement_text(gross_ret_perc="61,50",restitutions="3,25"))
    r=run(p,s,m);held(r)
    assert r["sct_movement_corroboration"]["contextual_corroboration"]
    assert not r["sct_deduction_gross_restitution_control"]["matches"]
    assert "sct_deduction_gross_or_restitution_conflict" in r["coverage_holds"]

def test_invalid_optional_file_holds_even_with_existing_historical_match(tmp_path,monkeypatch):
    p,s,m,_,save=setup_case(tmp_path,monkeypatch)
    install_strict_pair(save)
    add_sct(p,m,movement_text().replace("Versión 101","Versión 100"))
    r=run(p,s,m);held(r)
    assert r["filed_pair_match"] and "sct_movement_context_or_rubric_conflict" in r["coverage_holds"]
    assert not r["sct_movement_corroboration"]["contextual_corroboration"]
    assert "gross_prior_free_reported_sct" not in r["reported_position_arithmetic"]

def test_optional_movement_reused_pin_or_wrong_directory_holds(tmp_path,monkeypatch):
    p,s,m,_,save=setup_case(tmp_path,monkeypatch)
    install_strict_pair(save)
    add_sct(p,m,movement_text())
    (p/"sct.pdf").rename(s/"sct.pdf")
    r=run(p,s,m);held(r);assert r["disposition"]=="source_or_scope_unverified"
    m["files"]["sct_movement"]=dict(m["files"]["ddjj"])
    r=run(p,s,m);held(r);assert r["disposition"]=="source_or_scope_unverified"

@pytest.mark.parametrize("label",["Resultado: ERROR en la presentación","Presentación no aceptada",
    "DDJJ denegada","Estado: NO ACEPTADA","Estado: desconocido","Error de presentación",
    "No presentada la DDJJ","Declaración Jurada inválida","La presentación fue denegada",
    "Observación: DDJJ denegada","Datos adicionales Estado: NO ACEPTADA","Presentación no admitida",
    "La DDJJ no fue aceptada","Observación: no admitida"])
def test_receipt_contradictory_explicit_status_is_held(label):
    from am_hub_fiscal_iva_sct_movement import _pdf
    d,a=strict_pair()
    result=replay(orig=(d,pdf(_pdf(a,8)+"\n"+label)))
    safe(result);assert result["disposition"]=="HOLD" and not result["contextual_corroboration"]

@pytest.mark.parametrize("role,old,new",[
    ("acuse","Datos sujetos a verificación","Datos sujetos a verificación\nTexto desconocido"),
    ("acuse","Datos sujetos a verificación",""),
    ("acuse","Concepto: 19 - OBLIGACION","Concepto: 20 - OBLIGACION"),
    ("acuse",".b99]",".b99]\nResultado: ACEPTADA"),
    ("acuse","[999999F2051."+"a"*32,"[999999F2051."+"b"*32),
    ("detail","Original - Presentada","Original - Borrador"),
    ("detail","Original - Presentada","Original - Presentada\nEstado desconocido"),
    ("detail","similar N° 658/02","similar N° 658/02\nLa presentación fue denegada"),
    ("detail","similar N° 658/02",""),
    ("detail","Determinación del impuesto","Otro"),
])
def test_positive_full_inventory_missing_extra_or_conflicting_structural_line_held(role,old,new):
    from am_hub_fiscal_iva_sct_movement import _pdf
    d,a=strict_pair();raw=d if role=="detail" else a
    text=_pdf(raw,8)
    assert old in text
    changed=pdf(text.replace(old,new,1))
    r=replay(orig=(changed,a) if role=="detail" else (d,changed))
    safe(r);assert r["disposition"]=="HOLD" and not r["contextual_corroboration"]
