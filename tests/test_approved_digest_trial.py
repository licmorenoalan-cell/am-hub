import importlib.util
from pathlib import Path
from types import SimpleNamespace


def load():
    spec=importlib.util.spec_from_file_location('trial_runner',Path('scripts/send_approved_digest_trial.py'))
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod


def test_live_launcher_suspended_before_secret_or_send(monkeypatch):
    m=load()
    monkeypatch.setattr(m.sys,'argv',['trial'])
    monkeypatch.setattr(m,'trial',lambda: (_ for _ in ()).throw(AssertionError('Must not load/send')))
    m.main()
