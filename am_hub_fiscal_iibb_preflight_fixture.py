"""Strict synthetic pre-presentation IIBB, local ARBA or CM article 2.

No source retrieval, legal rate determination, live DB/UI, file upload or
fiscal action. Existing arithmetic is reached only after complete preflight.
"""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
import json
import re

from am_hub_fiscal import calcular_iibb_local_actividades
from am_hub_fiscal_onboarding import validate_cuit

ZERO=Decimal("0.00")
CENT=Decimal("0.01")
JURIS={str(k) for k in range(901,925)}
ROLES={"registration","bases","rates","coefficients","deductions","carry","control"}
CONTROL_FIELDS={"base","determinado","retenciones","percepciones","bancarias","saldo_anterior","saldo_pagar","saldo_favor"}
COVERAGE="original_ordinary_devengado_gravado_no_minimum_or_special_adjustments_fixture"


def _require(condition,message="Insumo IIBB fuera del piloto ordinario de prueba."):
    if not condition:raise ValueError(message)


def pin(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(",", ":"),ensure_ascii=False).encode()).hexdigest()


def _money(value):
    _require(type(value) is str and re.fullmatch(r"(?:0|[1-9][0-9]{0,12})\.[0-9]{2}",value),
             "Importe explícito ausente, negativo o inválido.")
    return Decimal(value)


def _rate(value):
    _require(type(value) is str and re.fullmatch(r"(?:0|[1-9][0-9]{0,2})\.[0-9]{4}",value),"Alícuota no canónica.")
    val=Decimal(value);_require(0<val<=100,"Alícuota cero/especial o fuera de rango.")
    return val


def _coef(value):
    _require(type(value) is str and re.fullmatch(r"(?:0\.[0-9]{4}|1\.0000)",value),"Coeficiente no canónico.")
    val=Decimal(value);_require(val>0,"Coeficiente cero, inicio/cese o artículo 14 fuera del piloto.")
    return val


def _scope(value,owner,period,route,day,source,data_key):
    _require(type(value) is dict and set(value)=={"source","cuit","period","route","observed_on",data_key} and
             (value["source"],value["cuit"],value["period"],value["route"],value["observed_on"])==
             (source,owner,period,route,day.isoformat()),"Alcance de evidencia distinto o incompleto.")
    return value[data_key]


def _exact_keys(rows,expected,field):
    _require(type(rows) is dict and set(rows)==set(expected),f"Inventario {field} incompleto o ajeno.")
    return rows


def estimate_fixture(manifest,evidence,*,observed_on):
    """Return a synthetic estimate by jurisdiction, never authorization."""
    _require(type(manifest) is dict and set(manifest)=={"mode","profile","cuit","period","route","coverage","hashes"})
    owner=validate_cuit(manifest["cuit"]);period=manifest["period"];route=manifest["route"]
    _require(manifest["mode"]=="SOLO_FIXTURES" and owner.startswith("00") and manifest["cuit"]==owner and
             type(manifest["profile"]) is str and manifest["profile"].startswith("DEMO-") and
             type(period) is str and re.fullmatch(r"20[0-9]{2}-(?:0[1-9]|1[0-2])",period) and
             type(route) is str and route in {"ARBA_LOCAL","CM_ART2"} and manifest["coverage"]==COVERAGE,
             "Solo ficha IIBB ficticia ordinaria original, sin mínimo/especial.")
    _require(type(observed_on) is date and observed_on.isoformat()[:7]>period,"Período aún abierto.")
    _require(type(evidence) is dict and set(evidence)==ROLES and type(manifest["hashes"]) is dict and
             set(manifest["hashes"])==ROLES and all(pin(evidence[k])==manifest["hashes"][k] for k in ROLES),
             "Falta evidencia o cambió su revisión.")
    read=lambda role,source,key:_scope(evidence[role],owner,period,route,observed_on,source,key)
    registration=read("registration","DEMO_PADRON_AND_TREATMENT_REVIEW","registration")
    _require(type(registration) is dict and set(registration)=={"status","sequence","jurisdictions","activities","treatment"} and
             registration["status"]=="already_enrolled_no_changes" and registration["sequence"]=="original" and
             registration["treatment"]=="all_gravada_ordinary_no_minimum_effect_reviewed",
             "Mínimo, exención, inicio/cese, rectificativa o tratamiento fuera del piloto.")
    jurisdictions=registration["jurisdictions"];activities=registration["activities"]
    _require(type(jurisdictions) is list and bool(jurisdictions) and all(type(j) is str and j in JURIS for j in jurisdictions)
             and len(set(jurisdictions))==len(jurisdictions),"Jurisdicciones inválidas o repetidas.")
    _require(type(activities) is list and bool(activities) and all(type(a) is str and re.fullmatch(r"[0-9]{6}",a) and int(a)>0
             for a in activities) and len(set(activities))==len(activities),"Actividades inválidas o repetidas.")
    if route=="ARBA_LOCAL":_require(jurisdictions==["902"],"ARBA local no mezcla jurisdicciones.")
    else:_require(len(jurisdictions)>=2,"CM artículo 2 exige inventario completo del subconjunto.")
    # Exact accounting income basis, not an IVA sales total: an independent
    # reviewer identifies accrued income and all permitted exclusions before
    # this arithmetic fixture accepts the already-reviewed taxable base.
    bases=read("bases","DEMO_ACCRUAL_LEDGER_BASES_REVIEW","by_activity")
    base_by_activity={}
    for activity,basis in _exact_keys(bases,activities,"bases").items():
        _require(type(basis) is dict and set(basis)=={"income_before_exclusions","documented_exclusions","taxable_base","basis"}
                 and basis["basis"]=="ordinary_accrued_documented_exclusions_reviewed","Base no documentada o tratamiento especial.")
        income,excluded,base=map(_money,(basis["income_before_exclusions"],basis["documented_exclusions"],basis["taxable_base"]))
        _require(income-excluded==base,"Base imponible no concilia con ingresos y exclusiones revisados.")
        base_by_activity[activity]=base
    rates=read("rates","DEMO_PERIOD_RATE_REVIEW","by_jurisdiction")
    for j,rows in _exact_keys(rates,jurisdictions,"alícuotas").items():
        for activity,record in _exact_keys(rows,activities,"alícuotas por actividad").items():
            _require(type(record) is dict and set(record)=={"period","treatment","percent"} and
                     record["period"]==period and record["treatment"]=="gravada","Alícuota no revisada para mes/actividad/jurisdicción.")
            _rate(record["percent"])
    coefficients=read("coefficients","DEMO_CM05_COEFFICIENT_REVIEW","coefficients")
    if route=="ARBA_LOCAL":
        _require(coefficients=={"mode":"not_applicable_local"},"ARBA local no utiliza coeficientes CM.")
        coeff={"902":Decimal("1.0000")}
    else:
        year,month=map(int,period.split("-"))
        # Ordinary first pilot avoids Jan–Mar provisional and April adjustments.
        # Do not generalize this fence as a legal rule for every contributor.
        _require(month>=5,"Transición enero–abril fuera del piloto; revisar coeficiente aplicable y ajustes.")
        _require(type(coefficients) is dict and set(coefficients)=={"mode","valid_year","annual_exercise","by_jurisdiction"} and
                 coefficients["mode"]=="art2_exact_cm05_no_article14" and coefficients["valid_year"]==str(year) and
                 coefficients["annual_exercise"]==str(year-1),"CM05/coefficient period mismatch or regime change.")
        coeff={j:_coef(v) for j,v in _exact_keys(coefficients["by_jurisdiction"],jurisdictions,"coeficientes CM").items()}
        _require(sum(coeff.values(),ZERO)==1,"Distribución CM incompleta: coeficientes no suman uno.")
    allocated={j:{a:(base_by_activity[a]*coeff[j]).quantize(CENT,ROUND_HALF_UP) for a in activities} for j in jurisdictions}
    _require(all(sum((allocated[j][a] for j in jurisdictions),ZERO)==base_by_activity[a] for a in activities),
             "Distribución por actividad no concilia centavos; revisar, no asignar diferencia a una jurisdicción al azar.")
    deductions=read("deductions","DEMO_INDEPENDENT_DEDUCTION_DETAIL_REVIEW","rows")
    _require(type(deductions) is list,"Detalle de deducciones no disponible.")
    cents={j:{k:ZERO for k in ("R","P","B")} for j in jurisdictions};seen=set();bank_alloc={};bank_seen=set();reference_kinds={};bank_dates={};bank_references={}
    for row in deductions:
        _require(type(row) is dict and set(row)=={"kind","source","jurisdiction","date","agent","reference","amount"})
        kind,j,when,agent,reference=row["kind"],row["jurisdiction"],row["date"],row["agent"],row["reference"]
        _require(type(kind) is str and kind in {"R","P","B"} and type(j) is str and j in jurisdictions,"Deducción fuera de jurisdicción o tipo no reconocido.")
        source=("DEMO_SIRCREB_ALLOCATED" if kind=="B" else ("DEMO_ARBA_" if route=="ARBA_LOCAL" else "DEMO_SIFERE_")+kind)
        _require(row["source"]==source,"Fuente de deducción no corresponde al régimen/jurisdicción.")
        _require(type(when) is str and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",when) and
                 date.fromisoformat(when).isoformat()==when and when[:7]==period,"Deducción de otro período.")
        _require(type(agent) is str and validate_cuit(agent)==agent and agent.startswith("00") and agent!=owner and
                 type(reference) is str and re.fullmatch(r"[0-9]{1,20}",reference) and int(reference)>0,
                 "Identidad de certificado ficticio no válida.")
        amount=_money(row["amount"]);_require(amount>0,"Deducción cero, restitución o corrección fuera del piloto.")
        # Numeric-only fixture references: aliases with leading zeros are held
        # as ambiguous, not treated as proof of legal equivalence.
        identity=(agent,int(reference))
        _require(reference_kinds.setdefault(identity,kind)==kind,"Referencia de deducción ambigua entre rubros.")
        key=(kind,*identity)
        if kind=="B":
            _require((key,j) not in bank_seen,"Asignación bancaria duplicada por jurisdicción.")
            bank_seen.add((key,j));control_key=f"{agent}:{int(reference)}"
            _require(bank_dates.setdefault(key,when)==when,"Distribución bancaria con fechas ambiguas.")
            _require(bank_references.setdefault(key,reference)==reference,"Distribución bancaria con referencia o alias ambiguo.")
            bank_alloc[control_key]=bank_alloc.get(control_key,ZERO)+amount
        else:
            _require(key not in seen,"Deducción repetida o ambigua entre jurisdicciones.")
            seen.add(key)
        cents[j][kind]+=amount
    carry=read("carry","DEMO_PRIOR_DDJJ_AND_CURRENT_USES_REVIEW","by_jurisdiction")
    y,m=map(int,period.split("-"));prev=f"{y-1:04d}-12" if m==1 else f"{y:04d}-{m-1:02d}"
    previous={}
    for j,row in _exact_keys(carry,jurisdictions,"arrastres").items():
        _require(type(row) is dict and set(row)=={"jurisdiction","previous_period","prior_favor","used","other_debits","other_credits","minimum_tax","prior_payment"}
                 and row["jurisdiction"]==j and row["previous_period"]==prev,"Saldo anterior de otra jurisdicción/período.")
        net=_money(row["prior_favor"])-_money(row["used"])
        _require(net>=0 and all(_money(row[k])==0 for k in ("other_debits","other_credits","minimum_tax","prior_payment")),
                 "Usos exceden saldo, mínimo/otros créditos/débitos o pago previo fuera del piloto.")
        previous[j]=net
    control=read("control","DEMO_INDEPENDENT_PERIOD_TOTALS_REVIEW","controls")
    _require(type(control) is dict and set(control)=={"by_jurisdiction","bank_source_totals","deduction_records"} and
             type(control["deduction_records"]) is int and control["deduction_records"]==len(deductions),"Inventario de deducciones no conciliado.")
    _require(type(control["bank_source_totals"]) is dict and set(control["bank_source_totals"])==set(bank_alloc) and
             all(_money(v)==bank_alloc[k] for k,v in control["bank_source_totals"].items()),
             "Asignaciones bancarias no concilian con el total independiente; no redistribuir SIRCREB.")
    expected=_exact_keys(control["by_jurisdiction"],jurisdictions,"totales por jurisdicción")
    result={}
    for j in jurisdictions:
        rows=[dict(codigo=a,actividad="Fixture",tratamiento="Gravada",base_imponible=allocated[j][a],
                   alicuota=_rate(rates[j][a]["percent"])) for a in activities]
        # Existing arithmetic receives strictly reviewed inputs. Crucially,
        # deductions are supplied once per jurisdiction, not per activity.
        local=calcular_iibb_local_actividades(rows,retenciones=cents[j]["R"],percepciones=cents[j]["P"],
                    recaudaciones_bancarias=cents[j]["B"],saldo_favor_anterior=previous[j],otros_creditos=ZERO,ajustes=ZERO)
        values=dict(base=local["base_imponible"],determinado=local["impuesto_determinado"],retenciones=cents[j]["R"],
                    percepciones=cents[j]["P"],bancarias=cents[j]["B"],saldo_anterior=previous[j],
                    saldo_pagar=local["saldo_pagar"],saldo_favor=local["saldo_favor"])
        _require(type(expected[j]) is dict and set(expected[j])==CONTROL_FIELDS and
                 all(_money(expected[j][field])==values[field] for field in CONTROL_FIELDS),
                 "Totales independientes por jurisdicción no coinciden; revisar antes de presentar.")
        result[j]=dict(values,allocated=allocated[j])
    return dict(mode="FIXTURE_ESTIMATE_ONLY",input_revision=pin(manifest),by_jurisdiction=result,
                total_pagar=sum((v["saldo_pagar"] for v in result.values()),ZERO),
                total_favor=sum((v["saldo_favor"] for v in result.values()),ZERO),
                import_allowed=False,presentacion_allowed=False,vep_allowed=False,payment_allowed=False,draft_allowed=False,
                external_actions=0)
