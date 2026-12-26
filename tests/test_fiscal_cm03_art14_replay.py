from datetime import date
from hashlib import sha256
from io import BytesIO
import pytest
from reportlab.pdfgen import canvas

from am_hub_fiscal_cm03_art14_replay import LIQUIDATION,ROLES,review_historical_art14

OWNER="00000000019"
OTHER="00000000027"
PERIOD="2026-10"
REF="9999999990"
TODAY=date(2026,12,20)


def pdf(text,*,pages=1):
    buf=BytesIO(); c=canvas.Canvas(buf,invariant=True)
    for _ in range(pages):
        cursor=c.beginText(16,800);cursor.setFont("Courier",7);cursor.setLeading(10)
        for row in text.splitlines():cursor.textLine(row)
        c.drawText(cursor);c.showPage()
    c.save();return buf.getvalue()


def original_text():
    return "\n".join([
        "IMPUESTO SOBRE LOS INGRESOS BRUTOS","CONVENIO MULTILATERAL","DJ MENSUAL - CM03",
        "CUIT: 00-00000001-9 N° Verificador: 999999","Razón social: DEMO SAS N° Formulario: 5866",
        "Sede: 901 Estado: PRESENTADA","Anticipo: 202610","Secuencia: Original",
        "Datos Presentación Arca: DDJJ presentada el 15/11/2026 - 10:00:00 ante ARCA, Nº de Transacción: "+REF,
        "Jurisdicciones incluidas","Jurisdicción Anticipo Valores Restan Valores Suman A Favor A Favor Fisco A Pagar",
        "Impuesto Contribuyente","Determinado",
        *[label+" "+"$ 0,00 "*5+"$ 0,00" for label in ("CABA","SANTA FE","TOTALES")],"Total a pagar: $ 0,00",
        "El que suscribe DEMO REPRESENTANTE, DNI Nro.: 00000000027 en carácter de ADMINISTRADOR declara que los datos consignados en este",
        "formulario son correctos y completos, y que esta declaración se ha realizado utilizando el software/aplicativo aprobado por la Comisión Arbitral,",
        "sin omitir ni falsear dato alguno que deba contener siendo fiel expresión de la verdad."
    ])


def receipt_text():
    return "\n".join([
        "Presentación de DJ por Internet","Acuse de recibo de DJ","Organismo Recaudador: SIFERE CONVENIO",
        "MULTILATERAL","Formulario: 5866 v600 - CM PRESENTACION","Y PAGO","CUIT: 00-00000001-9","Impuesto: 5825 - CM GCBA",
        "Concepto: 19 - OBLIGACION","MENSUAL/ANUAL","Subconcepto: 19 - OBLIGACION","MENSUAL/ANUAL","Período: 2026-10",
        "Nro. verificador: 999999","Cantidad de registros: 99","Fecha de Presentación: 2026-11-15 Hora: 10:00:00",
        "Nro. de Transacción: "+REF,"Código de Control: DEMO01","Usuario autenticado por: ARCA (ClaveFiscal)",
        "Presentada por el Usuario: 00000000027","[F5866.00000000019.txt]","Verificador de integridad (algorítmo MD5)",
        "["+"a"*32+"]","Conserve este Acuse de Recibo como comprobante de presentación","Datos sujetos a verificación"])


def detail_text(jur):
    label="Ciudad Autónoma de Buenos Aires" if jur=="901" else "Santa Fe"
    a,b,c=("2,00","4,00","4,00") if jur=="901" else ("0,00","0,00","0,00")
    return "\n".join([
        "DEMO REPRESENTANTE (00-00000002-7) representando a","DEMO SAS (00-00000001-9)",
        "Información presentación CM03 (Jurisdicción "+jur+" - "+label+")",
        "10/2026 Datos Coef. Otras",
        "Anticipo - 0 Presentación Juris 0,0000 DDJJs y 10/2026 - 0 | 15/11/2026 | 5866 - Pres entac ion Y PagoTotal",
        "(15/11/2026) Pagos País","Base Imponible e Impuesto a Liquidar",
        "Art Cod TF Ppal Descripción de la Actividad Base Ajte a la Base Imp Alícuota Impuesto",
        "Act Imponible Base Neta",
        "14 123456 Fabricación de piezas ficticias $0,00 0,00 $0,00 "+a+"% $0,00",
        "continuacion primera","14 234567 Venta al por mayor de elementos ficticios $0,00 0,00 $0,00 "+b+"% $0,00",
        "continuacion segunda","14 345678 Venta al por menor de productos ficticios $0,00 0,00 $0,00 "+c+"% $0,00",
        "continuacion tercera","Total $0,00 $0,00 $0,00 $0,00","Liquidación Mensual",
        *[label+" 0,00" for label in LIQUIDATION],"Im presión: PDF"])


def sample():
    return dict(ddjj=pdf(original_text()),acuse=pdf(receipt_text()),jur901=pdf(detail_text("901")),jur921=pdf(detail_text("921")))


def run(files=None,*,pins=None,owner=OWNER,period=PERIOD,reference=REF,observed=TODAY,today=TODAY):
    files=sample() if files is None else files
    pins=pins or {role:sha256(value).hexdigest() for role,value in files.items()}
    return review_historical_art14(files,pins,owner=owner,period=period,expected_reference=reference,observed_on=observed,today=today)


def safe(r):
    assert r["calculation"]=="HOLD" and r["external_actions"]==0
    assert not any(v for k,v in r.items() if k.endswith("_allowed") or k.endswith("_verified"))
    assert not r["detail_transaction_linked"]
    assert OWNER not in str(r) and OTHER not in str(r) and REF not in str(r) and "DEMO" not in str(r)


def test_exact_historical_art14_zero_and_rates_recorded_only():
    r=run();safe(r)
    assert r["disposition"]=="historical_art14_detail_contextual_match" and r["original_pair_match"]
    assert r["original_zero_summary_matches_detail"]
    assert r["reported_jurisdictions"]["901"]==dict(activity_count=3,declared_rate_counts={"2.00":1,"4.00":2},
        declared_art14=True,declared_coefficient="0.0000",all_reported_monetary_fields_zero=True)
    assert r["reported_jurisdictions"]["921"]["declared_rate_counts"]=={"0.00":3}
    assert not r["declared_national_totals_in_detail_print"] and not r["tf_principal_text_available"]


@pytest.mark.parametrize("old,new",[
    ("DEMO SAS (00-00000001-9)","OTRO (00-00000001-9)"),
    ("DEMO SAS (00-00000001-9)","DEMO SAS (00-00000002-7)"),
    ("00-00000002-7) representando a","00-00000001-9) representando a"),
    ("Jurisdicción 901","Jurisdicción 921"),
    ("Ciudad Autónoma de Buenos Aires","Santa Fe"),
    ("10/2026 Datos","09/2026 Datos"),
    ("Anticipo - 0","Anticipo - 1"),
    ("Juris 0,0000","Juris 0,5000"),
    ("15/11/2026","16/11/2026"),
    ("5866 - Pres","5865 - Pres"),
    ("14 123456","2 123456"),
    ("14 234567","14 123456"),
    ("Fabricación de piezas ficticias","Fabricación de otras piezas ficticias"),
    ("continuacion primera","continuacion cambiada"),
    ("2,00%","101,00%"),
    ("2,00%","-1,00%"),
    ("$0,00 0,00 $0,00 2,00%","$0,01 0,00 $0,00 2,00%"),
    ("$0,00 0,00 $0,00 2,00%","$0,00 0,01 $0,00 2,00%"),
    ("2,00% $0,00","2,00% $0,01"),
    ("Total $0,00 $0,00 $0,00 $0,00","Total $0,01 $0,00 $0,00 $0,00"),
    ("total retenciones soportadas 0,00","total retenciones soportadas 0,01"),
    ("saldo a favor ddjj anteriores 0,00","saldo a favor ddjj anteriores 0,01"),
    ("m onto a pagar 0,00","m onto a pagar 1,00"),
    ("subtotal a favor de la d.g.r. 0,00\n",""),
    ("Liquidación Mensual","Liquidación Mensual\nOtra fila 0,00"),
    ("Im presión: PDF","Im presión: PDF\nEstado: Rechazada"),
])
def test_invalid_scope_layout_nonzero_or_changed_inventory(old,new):
    files=sample();text=detail_text("901")
    assert old in text
    files["jur901"]=pdf(text.replace(old,new,1))
    r=run(files);safe(r);assert r["disposition"]=="HOLD" and "reported_jurisdictions" not in r


@pytest.mark.parametrize("role,old,new",[
    ("ddjj","Estado: PRESENTADA","Estado: Borrador"),
    ("ddjj","Secuencia: Original","Secuencia: Rectificativa 1"),
    ("ddjj","CABA $ 0,00","CABA $ 1,00"),
    ("ddjj","TOTALES $ 0,00","TOTALES $ 1,00"),
    ("ddjj","similar","similar"), # replaced below with appended conflict
    ("acuse","Nro. verificador: 999999","Nro. verificador: 999998"),
    ("acuse","[F5866.00000000019.txt]","[F5866.00000000027.txt]"),
    ("acuse","Datos sujetos a verificación","Datos sujetos a verificación\nObservación: DDJJ denegada"),
    ("acuse","Impuesto: 5825 - CM GCBA","Impuesto: 5826 - CM GCBA"),
    ("acuse","Nro. de Transacción: "+REF,"Nro. de Transacción: 9999999991"),
])
def test_pair_not_just_loose_claim(role,old,new):
    files=sample();text=original_text() if role=="ddjj" else receipt_text()
    if old=="similar":changed=text+"\nResultado: no aceptada"
    else:
        assert old in text
        changed=text.replace(old,new,1)
    files[role]=pdf(changed)
    r=run(files);safe(r);assert r["disposition"]=="HOLD"


@pytest.mark.parametrize("mutation",["missing_role","duplicate_pin","wrong_pin","wrong_owner","wrong_period","wrong_reference","future_observation","before_filed","swapped_jurs","extra_page"])
def test_exact_four_pinned_roles_and_closed_scope(mutation):
    f=sample();kw={}
    if mutation=="missing_role":del f["jur901"]
    elif mutation=="duplicate_pin":f["jur901"]=f["jur921"]
    elif mutation=="wrong_pin":kw["pins"]={k:"a"*64 for k in ROLES}
    elif mutation=="wrong_owner":kw["owner"]=OTHER
    elif mutation=="wrong_period":kw["period"]="2026-09"
    elif mutation=="wrong_reference":kw["reference"]="9999999991"
    elif mutation=="future_observation":kw["observed"]=date(2026,12,21)
    elif mutation=="before_filed":kw["observed"]=date(2026,11,14)
    elif mutation=="swapped_jurs":f["jur901"],f["jur921"]=f["jur921"],f["jur901"]
    else:f["jur901"]=pdf(detail_text("901"),pages=2)
    r=run(f,**kw);safe(r);assert r["disposition"]=="HOLD"


def sircar_text(kind):
    lines=["DEMO REPRESENTANTE (00-00000002-7) representando a","DEMO SAS (00-00000001-9)",
           kind+" sufridas por los Contribuyentes por parte de los Agentes en SIRCAR",
           "Ingrese parámetros de búsqueda","Jurisdicción 921 - Santa Fe CUIT Agente",
           "Desde 10 / 2026 Hasta 10 / 2026","Buscar",kind+" del Contribuyente"]
    if kind=="retenciones":
        lines += ["Agente Mes/Año DDJJ Rect Nro Tipo Régimen Monto Alícuota Monto Fecha Tipo Fecha Nro",
                  "Comprob Comprob Sujeto Retenido Retención Op Constancia Const"]
    else:
        lines += ["Nro Tipo Letra Monto Monto Fecha Tipo Nro",
                  "Agente Mes/Año DDJJ Rect Comprob Comprob Comprob Régimen Sujeto Alícuota Percibido Percepción Op Const",
                  "Orig"]
    return "\n".join(lines+["N o se encontró nada que m ostrar.","Total $0,00","Im presión: Excel | PDF"])


def with_sircar():
    return dict(sample(),sircar_ret_921=pdf(sircar_text("retenciones")),sircar_perc_921=pdf(sircar_text("percepciones")))


def test_scope_specific_no_rows_not_no_deductions():
    r=run(with_sircar());safe(r)
    assert r["jurisdiction_details_contextual_match"]
    q=r["scoped_sircar_source_query"]
    assert q["jurisdiction"]=="921" and not q["other_jurisdictions_or_sources_covered"]
    assert not q["deductions_zero_proven"]
    for role in ("retenciones","percepciones"):
        assert q[role]["no_rows_in_print"] and q[role]["reported_query_total_zero"]
        assert not q[role]["agent_filter_value_in_text"] and not q[role]["all_agents_independently_verified"]

@pytest.mark.parametrize("old,new",[
    ("DEMO SAS (00-00000001-9)","OTRO (00-00000001-9)"),
    ("00-00000002-7) representando a","00-00000001-9) representando a"),
    ("921 - Santa Fe","901 - CABA"),
    ("CUIT Agente","CUIT Agente 00-00000002-7"),
    ("Desde 10 / 2026","Desde 09 / 2026"),
    ("Hasta 10 / 2026","Hasta 11 / 2026"),
    ("N o se encontró nada que m ostrar.","No incorporado al padrón"),
    ("Total $0,00","Total $1,00"),
    ("Total $0,00","Otra fila $0,00\nTotal $0,00"),
    ("Im presión: Excel | PDF","Im presión: Excel | PDF\nObservación: sin cobertura"),
])
def test_corrupt_or_wrong_query_stays_separate_hold(old,new):
    f=with_sircar();t=sircar_text("retenciones");assert old in t
    f["sircar_ret_921"]=pdf(t.replace(old,new,1))
    r=run(f);safe(r)
    assert r["jurisdiction_details_contextual_match"]
    assert r["scoped_sircar_source_query"]=={"state":"HOLD","deductions_zero_proven":False}
    assert "sircar_query_scope_or_layout_unverified" in r["holds"]

@pytest.mark.parametrize("mutation",["one_missing","dup_pin","unsupported_source"])
def test_optional_source_roles_are_pair_only(mutation):
    f=with_sircar()
    if mutation=="one_missing":del f["sircar_ret_921"]
    elif mutation=="dup_pin":f["sircar_ret_921"]=f["sircar_perc_921"]
    else:f["sirpei"]=pdf("synthetic no coverage")
    r=run(f);safe(r);assert r["disposition"]=="HOLD"

@pytest.mark.parametrize("contradiction",["Presentación no aceptada","Estado no aceptada","DDJJ no presentada",
    "Observación. DDJJ no admitida","La presentación fue denegada","Declaración Jurada inválida"])
def test_both_prints_contain_same_explicit_filing_contradiction_in_description(contradiction):
    f=sample()
    for j in ("901","921"):
        f["jur"+j]=pdf(detail_text(j).replace("continuacion primera",contradiction))
    r=run(f);safe(r);assert r["disposition"]=="HOLD" and "reported_jurisdictions" not in r

def test_same_representative_id_but_changed_name_context_held():
    f=sample();f["jur901"]=pdf(detail_text("901").replace("DEMO REPRESENTANTE","OTRO REPRESENTANTE"))
    r=run(f);safe(r);assert r["disposition"]=="HOLD"
    f=with_sircar();f["sircar_ret_921"]=pdf(sircar_text("retenciones").replace("DEMO REPRESENTANTE","OTRO REPRESENTANTE"))
    r=run(f);safe(r);assert r["scoped_sircar_source_query"]["state"]=="HOLD"

def test_other_activity_description_family_not_observed_holds_even_both_equal():
    f=sample()
    for j in ("901","921"):
        f["jur"+j]=pdf(detail_text(j).replace("Fabricación de piezas ficticias","Servicio de actividad desconocida"))
    r=run(f);safe(r);assert r["disposition"]=="HOLD"
