"""Build input for a synthetic, self-addressed, separately approved one-off."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import time

FIELDS = ("keychain", "clientID", "accountID", "address", "clientSecretService", "refreshService")


def pdf():
    stream = b"BT /F1 16 Tf 40 720 Td (PRUEBA INTERNA - NO ENVIAR. Datos ficticios.) Tj ET"
    items = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
             b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
             b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
             b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out = b"%PDF-1.4\n"
    offsets = []
    for i, item in enumerate(items, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + item + b"\nendobj\n"
    xref = len(out)
    return (out + b"xref\n0 6\n0000000000 65535 f \n"
            + b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
            + b"trailer\n<< /Root 1 0 R /Size 6 >>\nstartxref\n%d\n%%%%EOF\n" % xref)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--existing-nonsecret-binding", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--sunset-epoch", required=True, type=int)
    args = parser.parse_args()
    if not time.time() < args.sunset_epoch <= time.time() + 72 * 3600:
        parser.error("sunset must be within 72 hours")
    try:
        source = args.existing_nonsecret_binding.read_text()
        fields = {}
        for name in FIELDS:
            entries = re.findall(rf'^    static let {name} = "([^"\\\n]+)"$', source, re.M)
            if len(entries) != 1:
                raise ValueError
            fields[name] = entries[0]
        if (fields["address"] != "alanmoreno@amconsultora.ar"
                or fields["clientSecretService"] != "AM Hub · Zoho Facturacion ARCA"
                or fields["refreshService"] != "AM Hub · Zoho Facturacion ARCA · Fiscal Draft Refresh"
                or not re.fullmatch(r"[0-9]{1,24}", fields["accountID"])):
            raise ValueError
    except (ValueError, OSError):
        parser.error("unverified existing nonsecret binding")
    attachment = pdf()
    sha = hashlib.sha256(attachment).hexdigest()
    obligation = hashlib.sha256(b"amhub-own-mailbox-single-synthetic-draft-pilot-v1").hexdigest()
    payload = dict(purpose="amhub-fiscal-draft-v1", obligation=obligation, revision=sha, expiresAt=0,
                   sender=fields["address"], accountID=fields["accountID"], recipient=fields["address"],
                   subject="PRUEBA INTERNA NO ENVIAR - AM Hub escritor piloto",
                   html="<p>Prueba interna con datos ficticios. No enviar.</p>",
                   pdfs=[dict(name="prueba-interna.pdf", sha256=sha, bytes=base64.b64encode(attachment).decode())])
    raw = base64.b64encode(json.dumps(payload,sort_keys=True,separators=(",", ":")).encode()).decode()
    binding = ["import Foundation", "enum Binding {"]
    # Match only reviewed literal fields, never copy the source file or secret values.
    binding += [f"    static let {key} = {json.dumps(value,ensure_ascii=False)}" for key,value in fields.items()]
    binding += ["    static let writerEnabled = true",
                f"    static let sunset = {args.sunset_epoch}",
                '    static let journal = "/Users/alanmoreno/Library/Application Support/AM Hub/Zoho OneOff/private-draft.sqlite3"',
                f'    static let pinnedPayload = Data(base64Encoded: "{raw}")!', "}"]
    fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as output:
        output.write("\n".join(binding) + "\n")
    print("Synthetic PDF SHA256:", sha)


if __name__ == "__main__":
    main()
