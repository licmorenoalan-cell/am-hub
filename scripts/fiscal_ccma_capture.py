"""Create a CCMA replay fixture from a private, manually transcribed snapshot.

Stdin only. Never reads a portal, PDF, CUIT, name, VEP ID or raw free text.
The result is not an official export and does not assert that a VEP is absent.
"""
import json
import re
import sys
from decimal import Decimal

from am_hub_fiscal_intake import read_unique_json


COMPONENTS = {"AUTONOMOS": {"aporte"},
              "MONOTRIBUTO": {"impositivo", "previsional", "obra_social"}}


def capture(record, slot):
    if type(slot) is not int or not 1 <= slot <= 99:
        raise ValueError("Usá un número de titular ficticio entre 1 y 99.")
    if not isinstance(record, dict) or set(record) != {"regimen", "componentes", "total"}:
        raise ValueError("La entrada solo admite régimen, componentes y total, sin identificadores.")
    regime = record["regimen"]
    raw = record["componentes"]
    if (not isinstance(regime, str) or regime not in COMPONENTS or not isinstance(raw, dict)
            or set(raw) != COMPONENTS[regime]):
        raise ValueError("Los componentes no coinciden con el régimen.")
    if not all(isinstance(n, str) and re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{2})?", n)
               for n in (*raw.values(), record["total"])):
        raise ValueError("Usá importes positivos o cero, con punto decimal y sin separador de miles.")
    if sum(map(Decimal, raw.values()), Decimal(0)) != Decimal(record["total"]):
        raise ValueError("El total privado no concilia; separá intereses y revisá el corte antes de continuar.")
    # Preserve only the zero/nonzero pattern. Never reproduce actual amounts,
    # ratios, dates, identifiers, references or free text in the fixture.
    components = {key: str(100 * (i + 1) if Decimal(raw[key]) else 0)
                  for i, key in enumerate(sorted(raw))}
    return dict(schema="AM-HUB-FISCAL-FIXTURE-1", formato=f"CCMA-{regime}", cuit=f"00{slot:09d}",
                periodo="2026-12", regimen=regime, observado="2026-12-21",
                texto="EXTRACTO NORMALIZADO FICTICIO CCMA", componentes=components,
                total=str(sum(map(int, components.values()))))


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slot", type=int, required=True)
    args = parser.parse_args()
    try:
        raw = sys.stdin.read(4097)
        if len(raw) > 4096:
            raise ValueError
        result = capture(read_unique_json(raw), args.slot)
    except (ValueError, TypeError, ArithmeticError):
        parser.exit(2, "No se generó fixture: entrada fuera de formato o total no conciliado.\n")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
