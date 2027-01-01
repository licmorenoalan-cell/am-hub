from datetime import date
from pathlib import Path
from copy import deepcopy

import pytest

from am_hub_fiscal_calendar_arca_capture import capture_arca,compare_arca_capture,fetch_arca_month
from am_hub_tax_calendar import load_calendar

DAY=date(2026,12,28)
ROOT=Path(__file__).with_name("fixtures")/"arca_public_agenda"
JAN=(ROOT/"jan-2027-excerpt.html").read_bytes()
FEB=(ROOT/"feb-2027-excerpt.html").read_bytes()


def parse(raw=FEB,month="2027-02"):
    return capture_arca(raw,due_month=month,as_of=DAY)


def test_actual_public_layout_month_and_regime_differences():
    jan=parse(JAN,"2027-01");feb=parse()
    assert jan["disposition"]==feb["disposition"]=="extracted_arca_ordinary_monthly_only"
    assert jan["agenda_updated_at_art"]=="2026-12-27T06:23:03"
    assert feb["agenda_updated_at_art"]=="2026-12-27T06:23:09"
    assert compare_arca_capture(load_calendar(),jan)["counts"]==dict(matched=30,new=0,conflict=0)
    from fiscal_calendar_legacy_fixture import legacy_calendar
    assert compare_arca_capture(legacy_calendar(),feb)["counts"]==dict(matched=0,new=30,conflict=0)
    assert compare_arca_capture(load_calendar(),feb)["counts"]==dict(matched=30,new=0,conflict=0)
    for row in feb["rows"]:
        assert row["periodo"]==("2027-02" if row["impuesto"]=="MONOTRIBUTO" else "2027-01")
        assert row["obligacion"]=="MENSUAL"
    iva=[r["vencimiento"] for r in feb["rows"] if r["impuesto"]=="IVA"]
    auto=[r["vencimiento"] for r in feb["rows"] if r["impuesto"]=="AUTONOMOS"]
    mono=[r["vencimiento"] for r in feb["rows"] if r["impuesto"]=="MONOTRIBUTO"]
    assert iva==["2027-02-18","2027-02-19","2027-02-22","2027-02-23","2027-02-24"]
    assert auto==["2027-02-05","2027-02-10","2027-02-11"] and mono==["2027-02-22"]
    assert feb["requires_independent_review"] and not feb["writer_enabled"] and not feb["revision_effect_verified"]


@pytest.mark.parametrize("before,after",[
    (b"Desde 01/02/2027",b"Desde 02/02/2027"),
    (b"Hasta 28/02/2027",b"Hasta 27/02/2027"),
    (b"Todos</td>",b"1</td>"),
    (b"Sun Dec 27 06:23:09 ART 2026",b"Mon Dec 27 06:23:09 ART 2026"),
    (b"Sun Dec 27 06:23:09 ART 2026",b"Tue Dec 29 06:23:09 ART 2026"),
    (b"Sujetos pasivos del impuesto.",b"Sujetos no alcanzados."),
    (b'F. 2051',b'F. 2002'),
    (b"Trabajadores aut\xf3nomos.</td>",b"Trabajadores aut\xf3nomos especiales.</td>"),
    (b"18/02/2027",b"18/03/2027"),
    (b"0-1</td>",b"0-2</td>"),
    (b'rowspan="4" class="grilla-titulo-inf"',b'rowspan="3" class="grilla-titulo-inf"'),
    (b"Recategorizaci\xf3n semestral en el R\xe9gimen Simplificado:",b"R\xe9gimen especial:"),
    (b'22/02/2027</td>',b'31/02/2027</td>'),
    (b'class="tabla-fecha"',b'class="tabla-otra"'),
    (b'class="grilla-dato">Sujetos pasivos',b'class="grilla-dato" hidden>Sujetos pasivos'),
])
def test_wrong_filters_regime_date_or_structure_never_return_partial(before,after):
    assert before in FEB
    raw=FEB.replace(before,after)
    r=parse(raw)
    assert r["disposition"]=="HOLD" and "rows" not in r,r


def test_duplicate_target_scope_and_wrong_month():
    # Duplicate the exact observed blocks so duplicate target can't silently win.
    body=FEB[FEB.index(b"<body>")+6:FEB.index(b"</body>")]
    r=parse(FEB.replace(b"</body>",body+b"</body>"))
    assert r["disposition"]=="HOLD" and "rows" not in r
    assert parse(FEB,"2027-03")["disposition"]=="HOLD"


def test_comparison_duplicate_or_wrong_period_hold():
    c=parse()
    for mutation in (lambda r:r["rows"].__setitem__(1,deepcopy(r["rows"][0])),
                     lambda r:r["rows"][0].update(periodo="2027-02"),
                     lambda r:r.update(source_url="https://example.com")):
        altered=deepcopy(c);mutation(altered)
        assert compare_arca_capture([],altered)["disposition"]=="HOLD"


def test_query_validation_before_transport(monkeypatch):
    monkeypatch.setattr("am_hub_fiscal_calendar_arca_capture.build_opener",lambda *a: pytest.fail("network attempted"))
    with pytest.raises(ValueError):fetch_arca_month("2027-13")
    with pytest.raises(ValueError):fetch_arca_month("2027-01?other")


def test_cli_no_credentials_and_network_failure(monkeypatch,capsys):
    from scripts import fiscal_watch_arca_public as cli
    monkeypatch.setattr("sys.argv",["arca","--due-month","2027-02"])
    def fail(*a):raise ValueError("do not disclose session")
    monkeypatch.setattr(cli,"fetch_arca_month",fail)
    assert cli.main()==2
    assert "do not disclose session" not in capsys.readouterr().out
