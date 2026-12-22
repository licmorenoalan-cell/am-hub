"""Offline verification with an independently pinned OpenSSH approver key."""
import argparse
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from am_hub_fiscal_ccma_export import NAMESPACE, PRINCIPAL, validate


def _read(path, limit):
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("file_too_large")
    return data


def verify(request, signature, public_key, expected_fingerprint, *, now=None):
    if not re.fullmatch(r"SHA256:[A-Za-z0-9+/]{43}", expected_fingerprint):
        raise ValueError("signer_not_pinned")
    public = public_key.rstrip(b"\n")
    if not re.fullmatch(rb"ssh-ed25519 [A-Za-z0-9+/=]{60,100}(?: [\x20-\x7e]{1,128})?", public):
        raise ValueError("public_key_invalid")
    digest = validate(request, now=now)
    if len(signature) > 2048:
        raise ValueError("signature_invalid")
    with TemporaryDirectory(prefix="amhub-ccma-verify-") as temp:
        path = Path(temp)
        pubfile = path / "key.pub"
        pubfile.write_bytes(public + b"\n")
        fingerprint = subprocess.run(
            ["/usr/bin/ssh-keygen", "-l", "-E", "sha256", "-f", str(pubfile)],
            check=True, capture_output=True, timeout=5).stdout.split()[1].decode("ascii")
        if fingerprint != expected_fingerprint:
            raise ValueError("signer_not_pinned")
        signers = path / "allowed"
        signers.write_bytes(PRINCIPAL.encode() + b" " + b" ".join(public.split()[:2]) + b"\n")
        sigfile = path / "order.sig"
        sigfile.write_bytes(signature)
        subprocess.run(["/usr/bin/ssh-keygen", "-Y", "verify", "-f", str(signers), "-I", PRINCIPAL,
                        "-n", NAMESPACE, "-s", str(sigfile)], input=request, capture_output=True,
                       check=True, timeout=5)
    return digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("request", "signature", "public-key"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--fingerprint", required=True, help="Obtain independently of the exported order")
    args = parser.parse_args()
    try:
        digest = verify(_read(args.request,2048), _read(args.signature,2048),
                        _read(args.public_key,256), args.fingerprint)
    except (ValueError, OSError, subprocess.SubprocessError):
        parser.exit(2, "Orden no verificada. No continuar.\n")
    print("Orden válida para consulta supervisada (no habilita descargas ni borradores):", digest)


if __name__ == "__main__":
    main()
