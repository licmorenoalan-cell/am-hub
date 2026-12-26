from datetime import date
from hashlib import sha256
import pytest
from am_hub_fiscal_calendar_arba_capture import capture_arba,compare_arba_capture,MONTHS,GROUPS

DAY=date(2027,1,2)


def fixture(*,drop=False,bad_group=False,bad_title=False,bad_rollover=False):
    def row(cells):return "<tr>"+"".join(f"<td>{x}</td>" for x in cells)+"</tr>"
    title="Vencimientos 2026 - IIBB Contribuyentes locales" if not bad_title else "Régimen Simplificado 2026"
    html=f"<h2>{title}</h2><h3>Pago Mensual 2026</h3><table>"
    html+=row(["Terminación del CUIT"]+[f"Anticipo {i}º" for i in range(1,13)])
    for i,digits in enumerate(GROUPS):
        if drop and i==4:break
        group=f"{digits[0]}-{digits[1]}" if not bad_group or i!=2 else "4-6"
        dates=[f"{i+3}-{m}" for m in MONTHS[1:]]+[f"0{i+3}/01/2027" if not bad_rollover else f"0{i+3}-ene"]
        html+=row([group]+dates)
    html+="</table><h3>Presentación de DDJJ anual 2025</h3><table>"+row(["Terminación del CUIT","Vencimiento"])+row(["0 y 1","20/04/2026"])+"</table>"
    return html.encode()


def test_monthly_table_excludes_separate_annual():
    b=fixture();r=capture_arba(b,as_of=DAY);assert r["disposition"]=="extracted_arba_monthly_only",r
    assert len(r["rows"])==60 and r["evidence_sha256"]==sha256(b).hexdigest()
    comparison=compare_arba_capture([],r);assert comparison["counts"]=={"matched":0,"new":120,"conflict":0}
    assert all(x["key"][1]=="MENSUAL" for x in comparison["public_differences"])


@pytest.mark.parametrize("kwargs",[{"drop":True},{"bad_group":True},{"bad_title":True},{"bad_rollover":True}])
def test_non_exact_layout_holds(kwargs):
    r=capture_arba(fixture(**kwargs),as_of=DAY);assert r["disposition"]=="HOLD" and "rows" not in r
