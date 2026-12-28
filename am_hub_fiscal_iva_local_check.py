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


def compare(ddjj, acknowledgement, *, expected_cuit=None, expected_period=None,
            expected_transaction=None, expected_sequence=None):
    """The receipt links the filed return by transaction, not by its monetary totals."""
    ddjj, ack = normalized(ddjj), normalized(acknowledgement)
    checks = {"titular": False, "periodo": False, "formulario": False, "transaccion": False,
              "fecha": False, "secuencia_vinculada": False, "saldos_en_ddjj": False,
              "saldos_en_acuse": False, "acuse_de_recibo": False}
    if not ack.strip():
        return {"presentacion": "No acreditada", "pago": "No evaluado", "controles": checks}
    try:
        identity = r"(\d{2}-\d{8}-\d|\d{11})"
        holder = validate_cuit(field(r"^\s*cuit[ \t]+[^\n]+\n\s*" + identity + r"(?=[ \t]{2,}|$)", ddjj))
        checks["titular"] = holder == validate_cuit(field(r"^\s*cuit\s*:\s*" + identity + r"\s*$", ack))
        if expected_cuit is not None:
            checks["titular"] &= holder == validate_cuit(expected_cuit)
        period, sequence = field(r"^[ \t]*periodo[ \t]+secuencia[ \t]*\n[^\n]*?(?<!\d)(\d{6})[ \t]+"
                                 r"(original|rectificativa\s+\d+)[ \t]*$", ddjj)
        checks["periodo"] = period == field(r"(?:^[ \t]*|[ \t]{2,})periodo[ \t]*:[ \t]*(\d{4}-\d{2})[ \t]*$", ack).replace("-", "")
        if expected_period is not None:
            checks["periodo"] &= bool(re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[0-2])", expected_period)
                                       and period == expected_period.replace("-", ""))
        date_ddjj, transaction = field(r"^[^\n]*?\bfecha (?:de )?presentacion[ \t]+(?:nro|n[°º])\.?\s*(?:de )?transaccion"
                                       r"\s*\n\s*(\d{2}/\d{2}/\d{4})\s+(\d{8,16})\s*$", ddjj)
        checks["transaccion"] = transaction == field(r"^\s*nro\.?\s*(?:de )?transaccion\s*:\s*(\d{8,16})\s*$", ack)
        if expected_transaction is not None:
            checks["transaccion"] &= transaction == expected_transaction
        ack_date = field(r"^\s*fecha (?:de )?presentacion\s*:\s*(\d{4}-\d{2}-\d{2})(?:[ \t]+(?:hora\s*:\s*)?\d{2}:\d{2}:\d{2})?\s*$", ack)
        checks["fecha"] = datetime.strptime(date_ddjj, "%d/%m/%Y").date() == date.fromisoformat(ack_date)
        checks["formulario"] = (bool(re.search(r"\biva simple\b|\bf\.\s*2051\b", ddjj)) and
                                 bool(re.search(r"\bformulario\s*:\s*2051\b", ack)))
        checks["acuse_de_recibo"] = (bool(re.search(r"\bacuse de recibo\b", ack)) and
                                     not bool(re.search(r"\brechaz\w*\b", ack)))
        checks["secuencia_vinculada"] = bool(sequence and checks["transaccion"] and checks["fecha"])
        if expected_sequence is not None:
            checks["secuencia_vinculada"] &= sequence == expected_sequence
        money = r"\$\s*([0-9.]+,\d{2})\s*$"
        # Extended panel: a technical debit can become a final credit after
        # applying prior available credit and withholding. Select the layout
        # by its labelled inputs, and reject mixed or duplicated final rows.
        labels = (r"^[ \t]*saldo de impuesto a favor de arca\b",
                  r"^[ \t]*saldo de libre disponibilidad a favor del contribuyente del periodo\b")
        final_labels = tuple(len(re.findall(label, ddjj, re.M)) for label in labels)
        expanded = re.search(r"^\s*(?:total del debito fiscal del periodo|saldo a favor de libre disponibilidad del periodo anterior neto de usos)\b", ddjj, re.M)
        if final_labels[0] or expanded:
            form_hash = re.findall(r"\bf\.\s*2051\s+v\.\s*\d+\s+([0-9a-f]{32})\b", ddjj)
            ack_hash = re.findall(r"verificador de integridad[^\n]*\n\s*\[?([0-9a-f]{32})\]?", ack)
            checks["huella_declarada_coincide"] = len(form_hash) == 1 and form_hash == ack_hash
            def cash(label):
                return Decimal(field(r"^\s*" + label + r"\s*" + money, ddjj).replace(".", "").replace(",", "."))
            debit_rows, credit_rows = (re.findall(label + r"[ \t]*" + money, ddjj, re.M) for label in labels)
            if (len(debit_rows), len(credit_rows)) != final_labels or final_labels not in {(1, 0), (0, 1)}:
                raise ValueError("Resultado final ambiguo.")
            owes = bool(debit_rows)
            final_amount = Decimal((debit_rows or credit_rows)[0].replace(".", "").replace(",", "."))
            def panel_values(label):
                rows = re.findall(r"^[ \t]*" + label + r"\b([^\n]*)$", ddjj, re.M)
                result = []
                for tail in rows:
                    tail = tail.strip()
                    if label.endswith("contribuyente") and re.match(r"del periodo anterior\b", tail):
                        continue
                    match = re.fullmatch(money, tail)
                    if not match:
                        raise ValueError("Saldo técnico incompleto.")
                    result.append(Decimal(match[1].replace(".", "").replace(",", ".")))
                return result
            arca = panel_values("saldo tecnico a favor de arca")
            taxpayer = panel_values("saldo tecnico a favor del contribuyente")
            calculation = cash("total del debito fiscal del periodo") - cash("total del credito fiscal del periodo") - cash(
                "saldo tecnico a favor del contribuyente del periodo anterior")
            previous_free = "saldo a favor de libre disponibilidad del periodo anterior neto de usos"
            deductions_label = "total de retenciones, percepciones y pagos a cuenta neto de restituciones"
            if re.search(r"^[ \t]*" + deductions_label + r"\b", ddjj, re.M):
                deductions = cash(deductions_label)
            else:
                # In the reviewed older print the entire monthly position
                # consists of technical debit, prior free credit, final debit.
                # Do not interpret a missing value or unknown row as zero.
                panel = field(r"^[ \t]*determinacion de la posicion mensual[ \t]*\n"
                              r"([\s\S]*?)(?=^[ \t]*saldo de impuesto a favor de arca\b)", ddjj)
                rows = [line.strip() for line in panel.splitlines() if line.strip()]
                if (not owes or len(rows) != 2 or not re.fullmatch(
                        r"saldo tecnico a favor de arca[ \t]+" + money, rows[0])
                        or not re.fullmatch(previous_free + r"[ \t]+" + money, rows[1])):
                    raise ValueError("Posición mensual incompleta o no reconocida.")
                deductions = Decimal(0)
            net = max(calculation, Decimal(0)) - cash(previous_free) - deductions
            valid_panel = (len(arca) in (1, 2) and all(v == calculation for v in arca)
                           and len(taxpayer) <= 2 and all(v == 0 for v in taxpayer)) if calculation >= 0 else (
                               arca == [Decimal(0)] and taxpayer == [-calculation, -calculation])
            checks["saldos_en_ddjj"] = (valid_panel
                                       and net == (final_amount if owes else -final_amount))
            verified = all(value for name,value in checks.items() if name != "saldos_en_acuse")
            return {"presentacion": "Acreditada" if verified else "No acreditada",
                    "pago": "Por verificar" if verified else "No evaluado", "controles": checks,
                    "resultado_ddjj": (("Saldo a pagar informado" if owes else "Saldo a favor informado")
                                       if verified and final_amount > 0 else "Sin saldo final informado" if verified and final_amount == 0
                                       else "Revisión de totales"),
                    "re_presentar": False, "accion": "Omitir presentación duplicada" if verified else "Revisión humana"}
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


def inspect_local(ddjj_path, ack_path, **scope):
    from pypdf import PdfReader

    def read(path):
        path = Path(path)
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 10 * 1024 * 1024:
            raise ValueError("Archivo local no admitido.")
        pdf = PdfReader(path)
        if not 1 <= len(pdf.pages) <= 8:
            raise ValueError("Cantidad de páginas fuera de alcance.")
        return "\n".join(page.extract_text(extraction_mode="layout") or "" for page in pdf.pages)

    return compare(read(ddjj_path), read(ack_path), **scope)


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
