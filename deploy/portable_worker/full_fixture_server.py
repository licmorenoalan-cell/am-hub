"""Two isolated simulated providers. No portal or Zoho credentials/URLs."""
import base64
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import sys
from threading import Lock


def voucher_pdf():
    stream = b"BT /F1 12 Tf 50 700 Td (FIXTURE - MONOTRIBUTO 2026-12) Tj ET"
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
               b"/Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length "+str(len(stream)).encode()+b" >>\nstream\n"+stream+b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    raw, offsets = b"%PDF-1.4\n", []
    for i, obj in enumerate(objects,1):
        offsets.append(len(raw))
        raw += f"{i} 0 obj\n".encode()+obj+b"\nendobj\n"
    xref = len(raw)
    raw += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(f"{n:010d} 00000 n \n".encode() for n in offsets)
    return raw + f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()


ROLE = sys.argv[1]
VOUCHER = "VE-FIXTURE-02"
PDF = voucher_pdf()
HASH = sha256(PDF).hexdigest()
PDF64 = base64.b64encode(PDF).decode()


class Handler(BaseHTTPRequestHandler):
    lock = Lock()
    drafts = []
    reads = 0
    saves = 0

    def log_message(self, *_):
        pass

    def reply(self, data):
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def do_GET(self):
        with self.lock:
            if self.path == "/status":
                self.reply({"reads":Handler.reads,"saves":Handler.saves})
            elif ROLE == "portal" and self.path == "/voucher/"+VOUCHER:
                Handler.reads += 1
                self.reply(dict(voucher=VOUCHER,period="2026-12",payer="DEMO-CCMA",tax="MONOTRIBUTO",
                                due="2026-12-21",expiry="2027-01-15",status="pending",pdf=PDF64,sha256=HASH))
            elif ROLE == "mail" and self.path == "/draft/700" and len(Handler.drafts) == 1:
                Handler.reads += 1
                self.reply(Handler.drafts[0])
            else:
                self.send_error(404)

    def do_POST(self):
        if ROLE != "mail" or self.path != "/draft":
            self.send_error(405)
            return
        size = int(self.headers.get("Content-Length",0))
        if not 0 < size <= 4096:
            self.send_error(400)
            return
        body = json.loads(self.rfile.read(size))
        if (set(body)!={"subject","fromAddress","toAddress","period","voucher","due","mode","pdf","pdf_sha256"}
                or body["mode"]!="draft" or body["fromAddress"]!="operator@example.com"
                or body["toAddress"]!="operator@example.com" or body["period"]!="2026-12"
                or body["voucher"]!=VOUCHER or body["pdf"]!=PDF64 or body["pdf_sha256"]!=HASH):
            self.send_error(403)
            return
        with self.lock:
            Handler.saves += 1
            Handler.drafts.append(dict(body,id="700",folder="Drafts",payment="unverified"))
            self.reply({"id":"700"})


if ROLE not in ("portal","mail"):
    raise SystemExit("fixture_role_required")
ThreadingHTTPServer(("0.0.0.0",8080),Handler).serve_forever()
