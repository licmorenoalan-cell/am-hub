"""Strict synthetic pre-presentation IIBB, local ARBA or separate CM Art. 2/10.

No source retrieval, legal rate determination, live DB/UI, file upload or
fiscal action. Existing arithmetic is reached only after complete preflight.
"""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
from fractions import Fraction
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
ART10_COVERAGE="original_art10_explicit_assignment_reviewed_no_minimum_adjustments_fixture"
ART10_ROLES=(ROLES-{"coefficients"})|{"assignment"}
ART10_MULTI_COVERAGE="original_art10_multi_office_80_20_current_review_fixture"
ART10_MULTI_ROLES=ART10_ROLES|{"offices","service_locations"}
ART10_RATE_SOURCE="DEMO_ART10_CURRENT_RATE_TREATMENT_REVIEW"
ART10_BASE_SOURCE="DEMO_ART10_CURRENT_ACCRUAL_DOCUMENTS_REVIEW"
ART10_ASSIGNMENT_SOURCE="DEMO_ART10_CURRENT_ASSIGNMENT_REVIEW"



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


def _art10_bases(bases,activities,period):
    """Independent reviewed accrued ledger; exact per-document inputs."""
    result={};inventory={};seen=set()
    for activity,basis in _exact_keys(bases,activities,"bases").items():
        _require(type(basis) is dict and set(basis)=={"basis","records","income_before_exclusions","documented_exclusions","taxable_base"}
                 and basis["basis"]=="art10_accrued_documented_exclusions_reviewed"
                 and type(basis["records"]) is list and len(basis["records"])<=10000,"Inventario Art.10 no revisado.")
        totals=[ZERO,ZERO,ZERO]
        for row in basis["records"]:
            _require(type(row) is dict and set(row)=={"reference","date","income_before_exclusions","documented_exclusions","taxable_base"}
                     and type(row["reference"]) is str and re.fullmatch(r"[0-9]{1,20}",row["reference"]) and int(row["reference"])>0
                     and int(row["reference"]) not in seen,"Identidad de comprobante Art.10 repetida o ajena.")
            when=row["date"]
            _require(type(when) is str and date.fromisoformat(when).isoformat()==when and when[:7]==period,"Comprobante Art.10 de otro período.")
            seen.add(int(row["reference"]))
            fields=("income_before_exclusions","documented_exclusions","taxable_base")
            income,excluded,base=map(_money,(row[k] for k in fields))
            _require(income>0 and income-excluded==base,"Base de comprobante Art.10 no concilia.")
            totals=[a+b for a,b in zip(totals,(income,excluded,base))]
            inventory[(activity,row["reference"])]=(when,base)
        _require(totals==list(map(_money,(basis[k] for k in ("income_before_exclusions","documented_exclusions","taxable_base")))),
                 "Inventario Art.10 no concilia con control de ingresos/exclusiones por actividad.")
        result[activity]=totals[-1]
    return result,inventory


def _fixture_proof(value,seen):
    _require(type(value) is str and re.fullmatch(r"[0-9a-f]{64}",value) and value not in seen,
             "Evidencia Art.10 ausente o reutilizada.")
    seen.add(value)


def _art10_office_weights(record,jurisdictions,period,seen):
    """RG 1/2021 updated: explicit qualifying offices and independently reviewed year facts."""
    year=int(period[:4]);prior=str(year-1)
    _require(type(record) is dict and set(record)=={"year","office_jurisdictions","first_activity_year",
             "first_multi_office_year","situation_review_sha256","expense_review"} and record["year"]==str(year) and
             type(record["first_activity_year"]) is bool and type(record["first_multi_office_year"]) is bool,
             "Año/situación multi-oficina Art.10 no revisada.")
    _fixture_proof(record["situation_review_sha256"],seen)
    offices=record["office_jurisdictions"]
    _require(type(offices) is dict and 2<=len(offices)<=len(jurisdictions) and set(offices)<=set(jurisdictions),
             "Inventario de oficinas calificadas Art.10 ausente.")
    for j,office in offices.items():
        _require(type(office) is dict and set(office)=={"period","qualification","evidence_sha256"} and
                 office["period"]==period and office["qualification"]=="qualifying_physical_office_reviewed_fixture",
                 "Oficina Art.10 no acreditada para el mes.")
        _fixture_proof(office["evidence_sha256"],seen)
    expense=record["expense_review"]
    if record["first_activity_year"] or record["first_multi_office_year"]:
        _require(expense is None,"Primer año Art.10: no sustituir partes iguales por gastos.")
        return {j:Fraction(1,len(offices)) for j in offices}
    _require(type(expense) is dict and set(expense)=={"basis","previous_calendar_year","balance_closed_on",
             "period_from","period_through","coverage","by_jurisdiction","review_sha256"} and
             expense["previous_calendar_year"]==prior and
             expense["coverage"]=="all_computable_and_noncomputable_office_costs_actually_borne_reviewed_fixture",
             "Falta revisión completa gastos efectivos de oficina del año aplicable.")
    _fixture_proof(expense["review_sha256"],seen)
    if expense["basis"]=="last_balance_closed_in_previous_calendar_year_reviewed_fixture":
        closed=expense["balance_closed_on"]
        _require(type(closed) is str and date.fromisoformat(closed).isoformat()==closed and closed[:4]==prior
                 and expense["period_from"] is None and expense["period_through"] is None,
                 "Balance Art.10 no es el último revisado del año calendario anterior.")
    else:
        _require(expense["basis"]=="no_balance_previous_calendar_year_reviewed_fixture" and
                 expense["balance_closed_on"] is None and expense["period_from"]==prior+"-01-01" and
                 expense["period_through"]==prior+"-12-31","Ejercicio de gastos sin balance Art.10 incorrecto.")
    values={}
    for j,row in _exact_keys(expense["by_jurisdiction"],offices,"gastos de oficina").items():
        _require(type(row) is dict and set(row)=={"computable","noncomputable","evidence_sha256"},
                 "Gastos computables y no computables requeridos.")
        _fixture_proof(row["evidence_sha256"],seen)
        values[j]=Fraction(_money(row["computable"])+_money(row["noncomputable"]))
    total=sum(values.values(),Fraction(0))
    _require(total>0,"Gastos de oficina totales cero; no inferir partes iguales.")
    return {j:v/total for j,v in values.items()}


def _art10_multi_expected_from_weights(weights,locations,jurisdictions,inventory,seen):
    """Exact rational 80/20 *only* for expressly reviewed fictional circumstances."""
    _require(type(locations) is dict and set(locations)=={"basis","by_document"} and
             locations["basis"]=="one_actual_activity_jurisdiction_per_document_independently_reviewed_fixture",
             "Falta lugar de actividad Art.10 revisado por comprobante.")
    documented={f"{a}:{ref}":(when,base) for (a,ref),(when,base) in inventory.items()}
    expected={}
    for key,row in _exact_keys(locations["by_document"],documented,"lugar de actividad Art.10").items():
        when,base=documented[key]
        _require(type(row) is dict and set(row)=={"date","jurisdiction","evidence_sha256"} and
                 row["date"]==when and row["jurisdiction"] in jurisdictions,
                 "Lugar de actividad Art.10 ajeno al comprobante o jurisdicción.")
        _fixture_proof(row["evidence_sha256"],seen)
        cents=Fraction(base)*100
        parts={j:cents*Fraction(1,5)*weights.get(j,Fraction(0)) for j in jurisdictions}
        parts[row["jurisdiction"]]+=cents*Fraction(4,5)
        # Do not invent round-off legislation. Fixture accepts only exact
        # cent totals; fractional residuals are explicitly held for review.
        _require(all(v.denominator==1 for v in parts.values()) and sum(parts.values())==cents,
                 "Distribución Art.10 no concilia centavos exactos.")
        expected[key]={j:(Decimal(v.numerator)/100).quantize(CENT) for j,v in parts.items()}
    return expected


def _art10_allocation(assignment,jurisdictions,activities,inventory,*,multi_expected=None):
    """Use explicit reviewed amounts by document; do NOT determine legal attribution."""
    _require(type(assignment) is dict and set(assignment)=={"mode","records"} and
             assignment["mode"]==("art10_multi_office_80_20_reviewed_fixture" if multi_expected is not None else "explicit_art10_assignment_reviewed_no_unified_coefficient")
             and type(assignment["records"]) is list and len(assignment["records"])==len(inventory),
             "Falta asignación Art.10 revisada; no aplicar coeficientes.")
    allocated={j:{a:ZERO for a in activities} for j in jurisdictions};seen=set();document_parts={}
    for row in assignment["records"]:
        _require(type(row) is dict and set(row)=={"activity","reference","date","jurisdiction_bases"},"Asignación Art.10 fuera del formato.")
        key=row["activity"],row["reference"]
        _require(key in inventory and key not in seen and row["date"]==inventory[key][0],"Comprobante de asignación Art.10 no coincide.")
        seen.add(key)
        parts={j:_money(v) for j,v in _exact_keys(row["jurisdiction_bases"],jurisdictions,"asignación Art.10").items()}
        _require(sum(parts.values(),ZERO)==inventory[key][1],"Asignación Art.10 no concilia base del comprobante.")
        for j,v in parts.items():allocated[j][key[0]]+=v
        doc_key=f"{key[0]}:{key[1]}"
        if multi_expected is not None:
            _require(parts==multi_expected[doc_key],"Asignación Art.10 no concilia 80/20 y evidencia de oficinas.")
        document_parts[doc_key]=parts
    _require(seen==set(inventory),"Asignación Art.10 incompleta.")
    return allocated,document_parts


def _art10_rate(record,period):
    # A zero rate is allowed only as an explicitly reviewed fictional
    # taxable base treatment for this month (not inferred exemption).
    _require(type(record) is dict and set(record)=={"period","treatment","percent","basis"} and
             record["period"]==period and record["basis"]=="independent_period_activity_jurisdiction_treatment_fixture",
             "Tratamiento Art.10 sin revisión del período.")
    if record["treatment"]=="explicit_taxable_zero_rate_reviewed":
        _require(record["percent"]=="0.0000","Tratamiento tasa cero contradictorio.")
        return Decimal("0.0000")
    _require(record["treatment"]=="gravada","Tratamiento Art.10 no admitido en fixture.")
    return _rate(record["percent"])


def estimate_fixture(manifest,evidence,*,observed_on,_stage_callback=None):
    """Return a synthetic estimate by jurisdiction, never authorization."""
    _require(type(manifest) is dict and set(manifest)=={"mode","profile","cuit","period","route","coverage","hashes"})
    stage=_stage_callback if _stage_callback is not None else lambda _:None
    owner=validate_cuit(manifest["cuit"]);period=manifest["period"];route=manifest["route"]
    art10=route=="CM_ART10";multi=art10 and manifest["coverage"]==ART10_MULTI_COVERAGE
    roles=ART10_MULTI_ROLES if multi else ART10_ROLES if art10 else ROLES
    _require(manifest["mode"]=="SOLO_FIXTURES" and owner.startswith("00") and manifest["cuit"]==owner and
             type(manifest["profile"]) is str and manifest["profile"].startswith("DEMO-") and
             type(period) is str and re.fullmatch(r"20[0-9]{2}-(?:0[1-9]|1[0-2])",period) and
             type(route) is str and route in {"ARBA_LOCAL","CM_ART2","CM_ART10"} and manifest["coverage"] in ({ART10_COVERAGE,ART10_MULTI_COVERAGE} if art10 else {COVERAGE}),
             "Solo ficha IIBB ficticia ordinaria original, sin mínimo/especial.")
    _require(type(observed_on) is date and observed_on.isoformat()[:7]>period,"Período aún abierto.")
    _require(type(evidence) is dict and set(evidence)==roles and type(manifest["hashes"]) is dict and
             set(manifest["hashes"])==roles and all(pin(evidence[k])==manifest["hashes"][k] for k in roles),
             "Falta evidencia o cambió su revisión.")
    if art10:_require(len(set(manifest["hashes"].values()))==len(roles),"Evidencias Art.10 no independientes.")
    read=lambda role,source,key:_scope(evidence[role],owner,period,route,observed_on,source,key)
    stage("registration")
    registration=read("registration","DEMO_PADRON_ART10_CURRENT_TREATMENT_REVIEW" if art10 else "DEMO_PADRON_AND_TREATMENT_REVIEW","registration")
    _require(type(registration) is dict and set(registration)=={"status","sequence","jurisdictions","activities","treatment"} and
             registration["status"]=="already_enrolled_no_changes" and registration["sequence"]=="original" and
             registration["treatment"]==("art10_explicit_period_assignment_no_minimum_effect_reviewed" if art10 else "all_gravada_ordinary_no_minimum_effect_reviewed"),
             "Mínimo, exención, inicio/cese, rectificativa o tratamiento fuera del piloto.")
    jurisdictions=registration["jurisdictions"];activities=registration["activities"]
    _require(type(jurisdictions) is list and bool(jurisdictions) and all(type(j) is str and j in JURIS for j in jurisdictions)
             and len(set(jurisdictions))==len(jurisdictions),"Jurisdicciones inválidas o repetidas.")
    _require(type(activities) is list and bool(activities) and all(type(a) is str and re.fullmatch(r"[0-9]{6}",a) and int(a)>0
             for a in activities) and len(set(activities))==len(activities),"Actividades inválidas o repetidas.")
    if route=="ARBA_LOCAL":_require(jurisdictions==["902"],"ARBA local no mezcla jurisdicciones.")
    else:_require(len(jurisdictions)>=2,"CM exige inventario completo del subconjunto.")
    # Exact accounting income basis, not an IVA sales total: an independent
    # reviewer identifies accrued income and all permitted exclusions before
    # this arithmetic fixture accepts the already-reviewed taxable base.
    if art10:
        stage("bases")
        reviewed_bases=read("bases",ART10_BASE_SOURCE,"by_activity")
        base_by_activity,inventory=_art10_bases(reviewed_bases,activities,period)
        expected_multi=None
        if multi:
            # The official rule attributes income. Until a separately reviewed
            # treatment of exclusions is available, only this no-exclusions
            # fixture can use its reviewed fee base directly for 80/20.
            _require(all(_money(v["documented_exclusions"])==ZERO for v in reviewed_bases.values()),
                     "Exclusiones y atribución 80/20 requieren revisión independiente adicional.")
            stage("offices")
            offices=read("offices","DEMO_ART10_CURRENT_OFFICE_REVIEW","office_review")
            # Validate offices before reading the independent service-location role.
            seen_proofs=set(manifest["hashes"].values())
            weights=_art10_office_weights(offices,jurisdictions,period,seen_proofs)
            stage("service_locations")
            locations=read("service_locations","DEMO_ART10_CURRENT_SERVICE_LOCATION_REVIEW","locations")
            expected_multi=_art10_multi_expected_from_weights(weights,locations,jurisdictions,inventory,seen_proofs)
        stage("assignment")
        allocated,document_parts=_art10_allocation(read("assignment",ART10_ASSIGNMENT_SOURCE,"assignment"),jurisdictions,activities,inventory,
                                                    multi_expected=expected_multi)
        _require(all(sum(allocated[j][a] for j in jurisdictions)==base_by_activity[a] for a in activities),
                 "Asignación Art.10 no concilia actividad.")
        stage("rates")
        rates=read("rates",ART10_RATE_SOURCE,"by_jurisdiction")
        for j,rows in _exact_keys(rates,jurisdictions,"alícuotas Art.10").items():
            for activity,record in _exact_keys(rows,activities,"alícuotas Art.10 por actividad").items():
                _art10_rate(record,period)
    else:
        stage("bases")
        bases=read("bases","DEMO_ACCRUAL_LEDGER_BASES_REVIEW","by_activity")
        base_by_activity={}
        for activity,basis in _exact_keys(bases,activities,"bases").items():
            _require(type(basis) is dict and set(basis)=={"income_before_exclusions","documented_exclusions","taxable_base","basis"}
                     and basis["basis"]=="ordinary_accrued_documented_exclusions_reviewed","Base no documentada o tratamiento especial.")
            income,excluded,base=map(_money,(basis["income_before_exclusions"],basis["documented_exclusions"],basis["taxable_base"]))
            _require(income-excluded==base,"Base imponible no concilia con ingresos y exclusiones revisados.")
            base_by_activity[activity]=base
        stage("rates")
        rates=read("rates","DEMO_PERIOD_RATE_REVIEW","by_jurisdiction")
        for j,rows in _exact_keys(rates,jurisdictions,"alícuotas").items():
            for activity,record in _exact_keys(rows,activities,"alícuotas por actividad").items():
                _require(type(record) is dict and set(record)=={"period","treatment","percent"} and
                         record["period"]==period and record["treatment"]=="gravada","Alícuota no revisada para mes/actividad/jurisdicción.")
                _rate(record["percent"])
        stage("coefficients")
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
    stage("deductions")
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
    stage("carry")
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
    stage("control")
    control=read("control","DEMO_INDEPENDENT_PERIOD_TOTALS_REVIEW","controls")
    control_fields={"by_jurisdiction","bank_source_totals","deduction_records"}|({"assignment_by_document","by_activity_jurisdiction"} if art10 else set())
    _require(type(control) is dict and set(control)==control_fields and
             type(control["deduction_records"]) is int and control["deduction_records"]==len(deductions),"Inventario de deducciones no conciliado.")
    _require(type(control["bank_source_totals"]) is dict and set(control["bank_source_totals"])==set(bank_alloc) and
             all(_money(v)==bank_alloc[k] for k,v in control["bank_source_totals"].items()),
             "Asignaciones bancarias no concilian con el total independiente; no redistribuir SIRCREB.")
    if art10:
        independent_assignment=_exact_keys(control["assignment_by_document"],document_parts,"control independiente de asignación")
        _require(all({j:_money(v) for j,v in _exact_keys(rows,jurisdictions,"control de comprobante").items()}
                     ==document_parts[key] for key,rows in independent_assignment.items()),
                 "Asignación por comprobante Art.10 no concilia con control independiente.")
        activity_control=_exact_keys(control["by_activity_jurisdiction"],jurisdictions,"control independiente por actividad")
    expected=_exact_keys(control["by_jurisdiction"],jurisdictions,"totales por jurisdicción")
    result={}
    for j in jurisdictions:
        rows=[dict(codigo=a,actividad="Fixture",tratamiento="Gravada",base_imponible=allocated[j][a],
                   alicuota=_art10_rate(rates[j][a],period) if art10 else _rate(rates[j][a]["percent"])) for a in activities]
        # Existing arithmetic receives strictly reviewed inputs. Crucially,
        # deductions are supplied once per jurisdiction, not per activity.
        local=calcular_iibb_local_actividades(rows,retenciones=cents[j]["R"],percepciones=cents[j]["P"],
                    recaudaciones_bancarias=cents[j]["B"],saldo_favor_anterior=previous[j],otros_creditos=ZERO,ajustes=ZERO)
        if art10:
            expected_activities=_exact_keys(activity_control[j],activities,"control por actividad")
            _require(len(local["detalle"])==len(activities))
            for detail in local["detalle"]:
                ctrl=expected_activities[detail["codigo"]]
                _require(type(ctrl) is dict and set(ctrl)=={"base","determinado"} and
                         _money(ctrl["base"])==detail["base_imponible"] and
                         _money(ctrl["determinado"])==detail["impuesto_determinado"],
                         "Base o impuesto Art.10 por actividad no concilia.")
        values=dict(base=local["base_imponible"],determinado=local["impuesto_determinado"],retenciones=cents[j]["R"],
                    percepciones=cents[j]["P"],bancarias=cents[j]["B"],saldo_anterior=previous[j],
                    saldo_pagar=local["saldo_pagar"],saldo_favor=local["saldo_favor"])
        _require(type(expected[j]) is dict and set(expected[j])==CONTROL_FIELDS and
                 all(_money(expected[j][field])==values[field] for field in CONTROL_FIELDS),
                 "Totales independientes por jurisdicción no coinciden; revisar antes de presentar.")
        result[j]=dict(values,allocated=allocated[j])
        if art10:
            # Form-shaped *fixture* review: preserve taxable zero-rate base,
            # explicit treatment and per-activity tax separately.
            result[j]["activity_review"]={d["codigo"]:dict(article="10",base=d["base_imponible"],
                reviewed_treatment=rates[j][d["codigo"]]["treatment"],
                reviewed_rate=d["alicuota"],determinado=d["impuesto_determinado"])
                for d in local["detalle"]}
    return dict(mode="FIXTURE_ESTIMATE_ONLY",input_revision=pin(manifest),by_jurisdiction=result,
                total_pagar=sum((v["saldo_pagar"] for v in result.values()),ZERO),
                total_favor=sum((v["saldo_favor"] for v in result.values()),ZERO),
                import_allowed=False,presentacion_allowed=False,vep_allowed=False,payment_allowed=False,draft_allowed=False,
                external_actions=0)

def prepare_art10_fixture(manifest,evidence,*,observed_on):
    """Complete current-month Art.10 fixture or redacted list of gaps.

    No real tax identity even for an incomplete packet. No partial totals,
    XML or current legal rule inference. Only already reviewed fictional
    assignment and treatment are accepted.
    """
    base=dict(mode="CM_ART10_PREPARATION_FIXTURE_ONLY",disposition="HOLD",calculation="HOLD",
              authority_verified=False,eligibility_verified=False,source_authority_verified=False,
              writer_enabled=False,import_allowed=False,presentacion_allowed=False,vep_allowed=False,
              payment_allowed=False,draft_allowed=False,external_actions=0)
    stage="scope"
    try:
        _require(type(manifest) is dict and set(manifest)=={"mode","profile","cuit","period","route","coverage","hashes"} and manifest.get("mode")=="SOLO_FIXTURES" and
                 manifest.get("route")=="CM_ART10" and type(manifest.get("profile")) is str and
                 manifest["profile"].startswith("DEMO-") and type(manifest.get("cuit")) is str and
                 manifest["cuit"].startswith("00") and validate_cuit(manifest["cuit"])==manifest["cuit"] and
                 manifest.get("coverage") in (ART10_COVERAGE,ART10_MULTI_COVERAGE) and type(manifest.get("period")) is str and
                 re.fullmatch(r"20[0-9]{2}-(?:0[1-9]|1[0-2])",manifest["period"]) and
                 type(observed_on) is date and manifest["period"]<observed_on.strftime("%Y-%m"))
        stage="evidence"
        roles=ART10_MULTI_ROLES if manifest["coverage"]==ART10_MULTI_COVERAGE else ART10_ROLES
        _require(type(evidence) is dict and set(evidence)<=roles and type(manifest.get("hashes")) is dict
                 and set(manifest["hashes"])<=roles)
        missing=sorted(roles-(set(k for k,v in evidence.items() if v is not None)&set(manifest["hashes"])))
        if missing:return dict(base,stage=stage,missing_roles=missing)
        def progress(value):
            nonlocal stage
            stage=value
        result=estimate_fixture(manifest,evidence,observed_on=observed_on,_stage_callback=progress)
        report=dict(base,stage="fixture_proposal_reviewed",disposition="synthetic_art10_proposal_for_review_only",
                    period=manifest["period"],proposal=result["by_jurisdiction"],
                    total_pagar=result["total_pagar"],total_favor=result["total_favor"],
                    remaining_controls=["current_official_art10_treatment_and_attribution",
                      "source_authority_and_coverage","deduction_eligibility_and_independent_balance_availability",
                      "independent_official_preliminary_view_and_separate_authorization"])
        if manifest["coverage"]==ART10_MULTI_COVERAGE:
            office=evidence["offices"]["office_review"]
            report["allocation_review"]="synthetic_multi_office_80_20_arithmetic_only"
            report["office_split_basis"]=("reviewed_first_year_equal" if office["first_activity_year"] or office["first_multi_office_year"]
                                          else "reviewed_prior_year_office_expenses")
        return report
    except Exception:
        return dict(base,stage=stage)
