import smtplib
from pathlib import Path
from unittest.mock import patch
import pytest
from streamlit.testing.v1 import AppTest
from connection_check import check

CFG = {'private_preview_ready': True, 'smtp_user': 'synthetic-user', 'smtp_password': 'synthetic-secret'}

class Probe:
    calls = []
    def __init__(self, host, port, context, timeout):
        assert host == 'smtp.zeptomail.com' and port == 465
        assert context.check_hostname and context.verify_mode == 2
        self.calls.append('connect')
    def __enter__(self): return self
    def __exit__(self, *args): self.calls.append('quit')
    def login(self, user, password):
        assert (user, password) == ('synthetic-user', 'synthetic-secret')
        self.calls.append('auth')
    def noop(self):
        self.calls.append('noop')
        return 250, b'OK'

def test_no_envelope_or_delivery():
    Probe.calls = []
    assert check(CFG, smtp_factory=Probe) == 'authenticated_no_mail_sent'
    assert Probe.calls == ['connect', 'auth', 'noop', 'quit']

@pytest.mark.parametrize('cfg,expected', [({}, 'disabled'), ({'private_preview_ready': 'true'}, 'disabled'), ({'private_preview_ready': True}, 'credential_required')])
def test_fail_closed(cfg, expected):
    def forbidden(*a, **kw): raise AssertionError('must not connect')
    assert check(cfg, smtp_factory=forbidden) == expected

def test_errors_redacted():
    def rejected(*a, **kw): raise smtplib.SMTPAuthenticationError(535, b'synthetic-secret')
    assert check(CFG, smtp_factory=rejected) == 'authentication_rejected'
    def failed(*a, **kw): raise RuntimeError('synthetic-secret')
    assert check(CFG, smtp_factory=failed) == 'connection_not_confirmed'

@pytest.fixture(autouse=True)
def no_gate_network():
    with patch('single_trial.read_gate', return_value=None):
        yield

def app(cfg):
    at = AppTest.from_file(str(Path(__file__).with_name('connection_preview.py')))
    at.secrets['connection_preview'] = cfg
    return at

def test_entrypoint_disabled():
    with patch('connection_check.smtplib.SMTP_SSL', side_effect=AssertionError('network forbidden')) as smtp:
        at = app({}).run()
        assert not at.exception
        assert at.button[0].disabled
        smtp.assert_not_called()

def test_entrypoint_click_refresh_no_send_no_secret():
    Probe.calls = []
    with patch('connection_check.smtplib.SMTP_SSL', Probe):
        at = app(CFG).run()
        assert Probe.calls == []
        at.button[0].click().run()
        assert not at.exception
        assert Probe.calls == ['connect', 'auth', 'noop', 'quit']
        at.run()
        assert Probe.calls == ['connect', 'auth', 'noop', 'quit']
        rendered = '\n'.join(str(x.value) for kind in ('markdown', 'caption', 'info', 'warning', 'success', 'error') for x in getattr(at, kind))
        assert 'synthetic-secret' not in rendered and 'synthetic-user' not in rendered
        assert any('Autenticación confirmada' in x.value for x in at.markdown)
