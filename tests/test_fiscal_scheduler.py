from datetime import datetime,timedelta

import am_hub_fiscal_scheduler as scheduler
from am_hub_fiscal_dispatch import ART


def test_scheduler_off_never_reads_config(monkeypatch,capsys):
    monkeypatch.delenv("AMHUB_FISCAL_READ_PREFLIGHT",raising=False)
    monkeypatch.setattr("sys.argv",["test","--scope","/not-a-real-path"])
    assert scheduler.main()==0 and "Deshabilitado" in capsys.readouterr().out


def test_scheduler_checks_window_and_exact_period_before_invoking_any_connector(monkeypatch):
    now=datetime(2026,12,23,9,tzinfo=ART)
    job=dict(account="DEMO",profile_id="DEMO-1",card_id="DEMO-T1",cuit="00000000019",
             period="2026-11",scheduled=now.isoformat(),expires=(now+timedelta(hours=1)).isoformat())
    calls=[]
    monkeypatch.setattr(scheduler,"read_inventory",lambda *a,**kw: calls.append(kw) or ((),(),()))
    monkeypatch.setattr(scheduler,"preview_existing_scope",lambda *a: ([],{}))
    assert scheduler.preflight(None,job,now-timedelta(minutes=1))["estado"]=="Programado"
    assert "vencido" in scheduler.preflight(None,job,now+timedelta(hours=2))["estado"]
    assert not calls
    assert "no elegible" in scheduler.preflight(None,job,now)["estado"]
    assert calls==[dict(account="DEMO",profile_id="DEMO-1",card_id="DEMO-T1")]
