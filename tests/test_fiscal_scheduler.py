from datetime import datetime,timedelta
import json

import am_hub_fiscal_scheduler as scheduler
from am_hub_fiscal_dispatch import ART


def test_scheduler_off_never_reads_config(monkeypatch,capsys):
    monkeypatch.delenv("AMHUB_FISCAL_READ_PREFLIGHT",raising=False)
    monkeypatch.setattr("sys.argv",["test","--scope","/not-a-real-path"])
    assert scheduler.main()==0 and "Deshabilitado" in capsys.readouterr().out


def test_scheduler_checks_window_and_exact_period_before_invoking_any_connector(monkeypatch):
    now=datetime(2026,12,23,9,tzinfo=ART)
    job=dict(client_id="DEMO",obligation="IVA",revision="77359762-d098-46c0-801e-ee15375f26b1",
             period="2026-11",scheduled=now.isoformat(),expires=(now+timedelta(hours=1)).isoformat())
    calls=[]
    monkeypatch.setattr(scheduler,"read_approval",lambda *a,**kw: calls.append(kw))
    assert scheduler.preflight(None,job,now-timedelta(minutes=1))["estado"]=="Programado"
    assert "vencido" in scheduler.preflight(None,job,now+timedelta(hours=2))["estado"]
    assert not calls
    assert scheduler.preflight(None,job,now)["codigo"]=="approval_unavailable"
    assert calls==[dict(client_id="DEMO",period="2026-11",obligation="IVA",revision=job["revision"])]
    assert scheduler.preflight(None,dict(job,cuit="NO-ADMITIDO"),now)["codigo"]=="invalid_scope"
    assert scheduler.preflight(None,dict(job,revision="NO-ADMITIDA"),now)["codigo"]=="invalid_window"
    assert len(calls)==1


def test_monitoring_output_distinguishes_disabled_from_bad_config(monkeypatch,capsys):
    monkeypatch.setattr("sys.argv",["test"])
    monkeypatch.delenv("AMHUB_FISCAL_READ_PREFLIGHT",raising=False)
    assert scheduler.main()==0
    assert json.loads(capsys.readouterr().out)==dict(codigo="disabled",estado="Deshabilitado",requiere_revision=False)
    monkeypatch.setenv("AMHUB_FISCAL_READ_PREFLIGHT","1")
    monkeypatch.setenv("AMHUB_FISCAL_READONLY_DATABASE_URL","INVALID-PRIVATE-VALUE")
    assert scheduler.main()==2
    captured=capsys.readouterr()
    report=json.loads(captured.out)
    assert report["codigo"]=="missing_config" and report["requiere_revision"] is True
    assert "INVALID-PRIVATE-VALUE" not in captured.out+captured.err
