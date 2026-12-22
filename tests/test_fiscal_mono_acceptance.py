import json
import sqlite3
from dataclasses import replace
from datetime import timedelta

from am_hub_fiscal_mono_acceptance import CLOCK, DAY, cases
from am_hub_fiscal_pilot import decision
from am_hub_fiscal_worker import tick


class OfflineDec:
    def inventory(self):
        return cases()

    def prepare(self, candidate, day):
        return candidate


def test_december_flags_and_audit_are_durable_and_inert(tmp_path):
    path = tmp_path / "fiscal-fixture-mono.sqlite3"
    first, retry = [tick(path, OfflineDec(), clock=lambda: CLOCK) for _ in range(2)]
    expect = {
        "PAGO-IMPUTADO": "Pago acreditado", "DEBITO-EN-CURSO": "Débito en curso",
        "VEP-VIGENTE-LINK": "VEP oficial reutilizable", "VEP-VENCIDO": "VEP vencido",
        "CERO-SIN-CONSTANCIA": "Sin saldo", "VEP-DEUDA-DE-OTRO-PERIODO": "Bloqueado",
        "VEP-DE-OTRO-TITULAR": "Bloqueado", "VEP-OTRA-RED": "Bloqueado",
        "SALDO-SIN-CONSULTA-VEP": "Evidencia incompleta", "SIN-VEP-CONFIRMADO": "Revisión interna",
        "VEP-VIGENTE-QR": "VEP oficial reutilizable", "VEP-NUEVO": "VEP en tránsito",
    }
    assert (first["nuevos_eventos"], retry["nuevos_eventos"]) == (len(expect), 0)
    assert first["escrituras_productivas"] == retry["escrituras_productivas"] == 0
    for row in first["obligaciones"]:
        name = row["holder"].removeprefix("DEMO-")
        assert row["estado"] == expect[name] and row["vencimiento_legal"] == DAY
        alert = row.get("alerta_interna")
        if row["estado"] in {"Bloqueado", "Evidencia incompleta", "Débito en curso", "VEP vencido", "VEP en tránsito"}:
            assert alert and alert["publicada"] is False and "destinatario" not in alert
            assert row["borrador"] is None
        else:
            assert alert is None
    with sqlite3.connect(path) as connection:
        history = [json.loads(raw) for (raw,) in connection.execute("SELECT payload FROM event")]
        assert len(history) == len(expect) and sum(bool(r.get("alerta_interna")) for r in history) == 7
        assert connection.execute("SELECT count(*) FROM local_output").fetchone()[0] == 3
    expired_window = tick(path, OfflineDec(), clock=lambda: CLOCK + timedelta(days=1))
    assert all(not row["borrador"] for row in expired_window["obligaciones"])


def test_current_debit_blocks_even_if_a_volante_exists_and_old_debit_is_not_a_payment():
    debit = next(c for c in cases() if "DEBITO" in c.key.holder)
    vep = next(c for c in cases() if c.key.holder.endswith("LINK")).evidence[0]
    together = replace(debit, evidence=(*debit.evidence, replace(vep, key=debit.key)))
    assert decision(together, DAY)["estado"] == "Débito en curso"
    assert decision(together, DAY + timedelta(days=1))["estado"] == "Evidencia incompleta"
    paid = next(c for c in cases() if "PAGO-IMPUTADO" in c.key.holder)
    assert decision(replace(paid, balance=paid.assessed), DAY)["estado"] == "Bloqueado"
