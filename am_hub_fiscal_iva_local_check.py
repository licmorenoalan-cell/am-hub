"""Read-only comparison of one F2051/ARCA receipt layout; no evidence exported."""
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
import re
import unicodedata

from am_hub_fiscal_onboarding import validate_cuit


def normalized(text):
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c))


def field(pattern, text):
    matches = re.findall(pattern, text, re.M)
    if len(matches) != 1:
        raise ValueError("Campo ausente o ambiguo en este layout.")
    return matches[0]


def compare(ddjj, acknowledgement):
    """The receipt links the filed return by transaction, not by its monetary totals."""
    ddjj, ack = normalized(ddjj), normalized(acknowledgement)
    checks = {"titular": False, "periodo": False, "formulario": False, "transaccion": False,
              "fecha": False, "secuencia_vinculada": False, "saldos_en_ddjj": False,
              "saldos_en_acuse": False, "acuse_de_recibo": False}
    if not ack.strip():
        return {"presentacion": "No acreditada", "pago": "No evaluado", "controles": checks}
    try:
        identity = r"(\d{2}-\d{8}-\d|\d{11})"
        checks["titular"] = validate_cuit(field(r"^\s*cuit[ \t]+[^\n]+\n\s*" + identity + r"(?=[ \t]{2,}|$)", ddjj)) == validate_cuit(
            field(r"^\s*cuit\s*:\s*" + identity + r"\s*$", ack))
        period, sequence = field(r"^\s*periodo[ \t]+secuencia\s*\n[^\n]*?(?<!\d)(\d{6})[ \t]+"
                                 r"(original|rectificativa\s+\d+)\s*$", ddjj)
        checks["periodo"] = period == field(r"^\s*periodo\s*:\s*(\d{4}-\d{2})\s*$", ack).replace("-", "")
        date_ddjj, transaction = field(r"^[^\n]*?\bfecha (?:de )?presentacion[ \t]+(?:nro|n[°º])\.?\s*(?:de )?transaccion"
                                       r"\s*\n\s*(\d{2}/\d{2}/\d{4})\s+(\d{8,16})\s*$", ddjj)
        checks["transaccion"] = transaction == field(r"^\s*nro\.?\s*(?:de )?transaccion\s*:\s*(\d{8,16})\s*$", ack)
        ack_date = field(r"^\s*fecha (?:de )?presentacion\s*:\s*(\d{4}-\d{2}-\d{2})(?:[ \t]+(?:hora\s*:\s*)?\d{2}:\d{2}:\d{2})?\s*$", ack)
        checks["fecha"] = datetime.strptime(date_ddjj, "%d/%m/%Y").date() == date.fromisoformat(ack_date)
        checks["formulario"] = (bool(re.search(r"\biva simple\b", ddjj)) and
                                 bool(re.search(r"\bformulario\s*:\s*2051\b", ack)))
        checks["acuse_de_recibo"] = (bool(re.search(r"\bacuse de recibo\b", ack)) and
                                     not bool(re.search(r"\brechaz\w*\b", ack)))
        checks["secuencia_vinculada"] = bool(sequence and checks["transaccion"] and checks["fecha"])
        money = r"\$\s*([0-9.]+,\d{2})\s*$"
        totals = [field(prefix + money, ddjj) for prefix in (
            r"^\s*saldo tecnico a favor de arca\s*",
            r"^\s*saldo de libre disponibilidad a favor del contribuyente del periodo\s*",
        )]
        checks["saldos_en_ddjj"] = all(Decimal(n.replace(".", "").replace(",", ".")) >= 0 for n in totals)
        # This particular printout supports a positive credit with no ARCA technical balance.
        # A positive technical balance cannot stand in for a verified final tax payable.
        zero_technical, credit = (Decimal(n.replace(".", "").replace(",", ".")) for n in totals)
        presentation = all(value for name, value in checks.items() if name not in {"saldos_en_ddjj", "saldos_en_acuse"})
        return {"presentacion": "Acreditada" if presentation else "No acreditada",
                "pago": "Por verificar" if presentation else "No evaluado", "controles": checks,
                "resultado_ddjj": "Saldo a favor informado" if zero_technical == 0 and credit > 0 else "Revisión de totales"}
    except (ValueError, ArithmeticError):
        return {"presentacion": "No acreditada", "pago": "No evaluado", "controles": checks}


def inspect_local(ddjj_path, ack_path):
    from pypdf import PdfReader

    def read(path):
        path = Path(path)
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 10 * 1024 * 1024:
            raise ValueError("Archivo local no admitido.")
        pdf = PdfReader(path)
        if not 1 <= len(pdf.pages) <= 8:
            raise ValueError("Cantidad de páginas fuera de alcance.")
        return "\n".join(page.extract_text(extraction_mode="layout") or "" for page in pdf.pages)

    return compare(read(ddjj_path), read(ack_path))


def main():
    import argparse
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ddjj", required=True)
    parser.add_argument("--acuse", required=True)
    args = parser.parse_args()
    try:
        report = inspect_local(args.ddjj, args.acuse)
    except (ValueError, OSError):
        parser.exit(2, "No se pudo leer el par de comprobantes locales.\n")
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["presentacion"] == "Acreditada" else 1


if __name__ == "__main__":
    raise SystemExit(main())
