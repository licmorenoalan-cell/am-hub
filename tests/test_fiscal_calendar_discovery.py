from datetime import date
import pytest
import am_hub_fiscal_calendar_discovery as d

DAY = date(2026,12,28)
LINK = "https://www.ca.gob.ar/resoluciones-comarb/download/454-2026/8725-rg-14-vencimientos-sifere-2027"
TITLE = "Resolución General N° 14/2026"
REV = "/resoluciones-comarb?task=download.send&amp;id=8651:disposicion-de-presidencia-n-04-prorroga-sifere&amp;catid=455"


def link(url, title):
    return f'<a href="{url}">{title}</a>'


def page(*links):
    return ("<html>"+ "".join(links) +"</html>").encode()


def test_actual_link_shape_discovery():
    raw=page(link(LINK,TITLE),link(REV,"Disposición de Presidencia N° 4/2026"),link(LINK,TITLE))
    r=d.discover_comarb(raw,as_of=DAY)
    assert r["disposition"]=="candidate_links_only"
    assert r["annual_candidates"]==[{"period_year":"2027","url":LINK.replace("/download/","/send/")}]
    assert len(r["revision_candidates"])==1
    assert r["revision_effect_unverified"] and not r["coverage_exhaustive"]


@pytest.mark.parametrize("raw",[
    page(link(LINK,"Resolución General N° 15/2026")),
    page(link(LINK.replace("www.ca.gob.ar","evil.example"),TITLE)),
    page(link(LINK+"?ignored=1",TITLE)),
    page(link(LINK,TITLE),link(LINK.replace("8725","9999"),TITLE)),
    page(link(LINK.replace("2027","2029"),TITLE)),
    b"<html>no actual publication</html>",
])
def test_unverified_annual_candidates_hold(raw):
    assert d.discover_comarb(raw,as_of=DAY)["disposition"]=="HOLD"


def test_revision_host_not_followed():
    raw=page(link(LINK,TITLE),link("https://evil.example/resoluciones/prorroga-2026","Prórroga 2026"))
    assert d.discover_comarb(raw,as_of=DAY)["revision_candidates"]==[]


def test_failed_sources_unknown_without_mutation(monkeypatch):
    def fail(*a,**kw):raise RuntimeError("SECRET")
    monkeypatch.setattr(d,"fetch_index",fail)
    monkeypatch.setattr(d,"fetch_arba",fail)
    catalog=[]
    r=d.review_public_sources(catalog,as_of=DAY,horizon_months=1)
    assert catalog==[]
    assert r["comarb_discovery"]["disposition"]=="HOLD"
    assert r["arba_monthly_comparison"]["disposition"]=="HOLD"
    assert r["comarb_annual_comparisons"]==[]
    assert r["missing_dates"]=="unknown_not_zero"
    assert not r["source_observation_complete"]
    assert not r["writers_enabled"] and not r["scheduler_installed"]
    assert "SECRET" not in str(r)


def test_annual_and_monthly_separate_no_revision_follow(monkeypatch):
    monkeypatch.setattr(d,"fetch_index",lambda:page(link(LINK,TITLE),link(REV,"Disposición 4/2026")))
    calls=[]
    monkeypatch.setattr(d,"fetch_annual_comarb",lambda url:calls.append(url) or b"test")
    monkeypatch.setattr(d,"capture_annual_comarb",lambda *a,**kw:{"role":"annual"})
    monkeypatch.setattr(d,"compare_public_capture",lambda catalog,capture:{"role":capture["role"],"disposition":"public_comparison_only"})
    monkeypatch.setattr(d,"fetch_arba",lambda:b"monthly")
    monkeypatch.setattr(d,"capture_arba",lambda *a,**kw:{"role":"monthly"})
    monkeypatch.setattr(d,"compare_arba_capture",lambda catalog,capture:dict(capture,disposition="public_comparison_only"))
    original=[]
    r=d.review_public_sources(original,as_of=DAY)
    assert calls==[LINK.replace("/download/","/send/")]
    assert r["comarb_annual_comparisons"][0]["comparison"]=={"role":"annual","disposition":"public_comparison_only"}
    assert r["arba_monthly_comparison"]=={"role":"monthly","disposition":"public_comparison_only"}
    assert r["published_revision_effect"]=="unknown_until_independently_reviewed"
    assert r["source_observation_complete"]
    assert original==[]

@pytest.mark.parametrize("result,expected",[
    ({"disposition":"HOLD"},2),
    ({"disposition":"review_required","source_observation_complete":False},2),
    ({"disposition":"review_required","source_observation_complete":True,
      "published_revision_effect":"unknown_until_independently_reviewed"},0),
])
def test_cli_exit_observation_status(monkeypatch,result,expected,capsys):
    from scripts import fiscal_discover_public_calendar as cli
    monkeypatch.setattr("sys.argv",["calendar"])
    monkeypatch.setattr(cli,"load_calendar",lambda:[])
    monkeypatch.setattr(cli,"review_public_sources",lambda *a,**kw:result)
    assert cli.main()==expected
    assert "disposition" in capsys.readouterr().out
