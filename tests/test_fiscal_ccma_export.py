import hashlib
import subprocess

import pytest

from am_hub_fiscal_ccma_export import NAMESPACE, new_request
from scripts.fiscal_ccma_verify import verify


def test_offline_scope_and_real_signature(tmp_path):
    import shutil

    ssh = shutil.which("/usr/bin/ssh-keygen")
    if not ssh:
        pytest.skip("OpenSSH not installed")
    private = tmp_path / "reviewer"
    subprocess.run([ssh, "-q", "-t", "ed25519", "-N", "", "-f", str(private)], check=True)
    pub = private.with_suffix(".pub")
    pin = subprocess.check_output([ssh, "-l", "-E", "sha256", "-f", str(pub)]).decode().split()[1]
    # Structurally valid test number assembled without referring to a customer.
    prefix = "9999999999"
    check = (11 - sum(int(v)*w for v,w in zip(prefix,(5,4,3,2,7,6,5,4,3,2))) % 11) % 11
    args = dict(client="TEST-C", profile="TEST-P", cuit=prefix+str(check), period="2026-12",
                reference="123", now=10)
    raw = new_request(**args)
    file = tmp_path / "request.json"
    file.write_bytes(raw)
    subprocess.run([ssh, "-Y", "sign", "-f", str(private), "-n", NAMESPACE, str(file)], check=True, capture_output=True)
    sig = file.with_suffix(".json.sig").read_bytes()
    assert verify(raw, sig, pub.read_bytes(), pin, now=12) == hashlib.sha256(raw).hexdigest()
    with pytest.raises(ValueError, match="expired"):
        verify(raw, sig, pub.read_bytes(), pin, now=910)
    with pytest.raises(ValueError, match="pinned"):
        verify(raw, sig, pub.read_bytes(), "SHA256:"+("A"*43), now=12)
    with pytest.raises(subprocess.CalledProcessError):
        verify(raw.replace(b"2026-12", b"2026-11"), sig, pub.read_bytes(), pin, now=12)
    with pytest.raises(ValueError):
        new_request(**dict(args, cuit="0"*11))
