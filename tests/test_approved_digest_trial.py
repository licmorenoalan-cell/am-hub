import importlib.util
from pathlib import Path
from types import SimpleNamespace


def load():
    spec=importlib.util.spec_from_file_location('trial_runner',Path('scripts/send_approved_digest_trial.py'))
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod


def test_launcher_single_attempt_and_no_secret_written(tmp_path,monkeypatch):
    m=load();calls=[];config={}
    monkeypatch.setattr(m,'ROOT',tmp_path)
    monkeypatch.setattr(m,'trial',lambda:(SimpleNamespace(engine=SimpleNamespace(dispose=lambda:None)),config))
    monkeypatch.setattr(m.sys,'argv',['trial'])
    monkeypatch.setattr(m.sys.stdin,'isatty',lambda:True)
    monkeypatch.setattr(m.getpass,'getpass',lambda _: 'synthetic-credential')
    monkeypatch.setattr(m,'prepare',lambda *a:('synthetic-id',{}))
    monkeypatch.setattr(m,'confirm',lambda *a:calls.append(1) or 'sent')
    m.main();m.main()
    assert calls==[1] and config=={}
    assert 'synthetic-credential' not in (tmp_path/'approved-real-attempt.json').read_text()


def test_launcher_uncertain_attempt_blocks_retry(tmp_path,monkeypatch):
    m=load();calls=[]
    monkeypatch.setattr(m,'ROOT',tmp_path)
    monkeypatch.setattr(m,'trial',lambda:(SimpleNamespace(engine=SimpleNamespace(dispose=lambda:None)),{}))
    monkeypatch.setattr(m.sys,'argv',['trial'])
    monkeypatch.setattr(m.sys.stdin,'isatty',lambda:True)
    monkeypatch.setattr(m.getpass,'getpass',lambda _: 'synthetic')
    monkeypatch.setattr(m,'prepare',lambda *a:('synthetic-id',{}))
    def fail(*a):calls.append(1);raise RuntimeError()
    monkeypatch.setattr(m,'confirm',fail)
    m.main();m.main();assert calls==[1]
    assert 'started' in (tmp_path/'approved-real-attempt.json').read_text()
