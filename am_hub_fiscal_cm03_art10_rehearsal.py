"""Offline Art. 10 CM03 historical comparison rehearsal.

The real Article 10 document/print layout is not captured and reviewed yet.
This deliberately synthetic adapter never admits a real taxpayer, produces
only historical reported values, and never calculates or sets a current
tax treatment. A zero-rate positive base must not be discarded or mistaken
for a legal finding of exemption.
"""
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
import re

from am_hub_fiscal_card_schedule import TZ
from am_hub_fiscal_cm03_art14_replay import (
    LIMIT, LIQUIDATION, _lines, _pdf, Hold, need,
)
from am_hub_fiscal_iibb_local_check import (
    _CM03_MONEY, _CM03_NEGATIVE, money, verified_cm03_facts,
)
from am_hub_fiscal_iva_local_check import normalized
from am_hub_fiscal_onboarding import validate_cuit

ROLES = ("ddjj", "acuse", "jur901", "jur902")
JURIS = {
    "901": ("caba", "ciudad autonoma de buenos aires"),
    "902": ("buenos aires", "buenos aires"),
}
MARKER = "demo cm03 art10 historical fixture"
ZERO = Decimal("0.00")
AMOUNT = r"(0|[1-9][0-9]{0,2}(?:\.[0-9]{3})*),([0-9]{2})"


def _empty_report():
    return dict(
        mode="CM03_ART10_HISTORICAL_REHEARSAL_ONLY",
        disposition="HOLD", calculation="HOLD",
        historical_source_verified=False,
        current_treatment_verified=False, current_eligibility_verified=False,
        independent_deductions_verified=False, current_balance_verified=False,
        detail_transaction_linked=False, authority_verified=False,
        presentacion_allowed=False, import_allowed=False, vep_allowed=False,
        payment_allowed=False, draft_allowed=False, external_actions=0,
    )


def _fixture_scope(owner, period, reference, observed, today):
    return (
        type(owner) is str and re.fullmatch(r"00[0-9]{9}", owner)
        and validate_cuit(owner) == owner and type(period) is str
        and re.fullmatch(r"20[0-9]{2}-(?:0[1-9]|1[0-2])", period)
        and type(reference) is str and re.fullmatch(r"9{9}[0-9]", reference)
        and type(observed) is date and type(today) is date and observed <= today
        and period < observed.strftime("%Y-%m")
    )


def _pinned(files, pins):
    return (
        type(files) is dict and type(pins) is dict
        and set(files) == set(pins) == set(ROLES)
        and all(type(pins[k]) is str and re.fullmatch(r"[a-f0-9]{64}", pins[k])
                and type(files[k]) is bytes and 0 < len(files[k]) <= LIMIT
                and sha256(files[k]).hexdigest() == pins[k] for k in ROLES)
        and len(set(pins.values())) == len(ROLES)
    )


def _money_scalar(value):
    need(re.fullmatch(AMOUNT, value), "fixture_amount")
    return money(value)


def _pair(files, owner, period, reference, observed):
    d, a = _pdf(files["ddjj"]), _pdf(files["acuse"])
    rows = _lines(d)
    need(len(rows) == 20 and len(_lines(a)) == 25, "fixture_pair_inventory")
    facts = verified_cm03_facts(
        d, a, expected_cuit=owner, expected_period=period,
        expected_transaction=reference, expected_sequence="original",
        observed_on=observed,
    )
    need(tuple(label for label, _ in facts["rows"]) == ("caba", "buenos aires"),
         "fixture_summary_jurisdictions")
    need(facts["total"] == ZERO and all(
        all(amount == ZERO for amount in amounts) for _, amounts in facts["rows"]
    ), "fixture_summary_nonzero")
    name = re.fullmatch(r"razon social: (demo [a-z ]{1,80}) n° formulario: 5866", rows[4])
    verifier = re.fullmatch(r"cuit: ([0-9]{2}-[0-9]{8}-[0-9]) n° verificador: ([0-9]{6})", rows[3])
    need(name is not None and verifier is not None and validate_cuit(verifier[1]) == owner,
         "fixture_pair_identity")
    filed = facts["filed_at"]
    expected = {
        0: "impuesto sobre los ingresos brutos", 1: "convenio multilateral",
        2: "dj mensual - cm03", 6: "anticipo: " + period.replace("-", ""),
        7: "secuencia: original",
        8: "datos presentacion arca: ddjj presentada el " + filed.strftime("%d/%m/%Y - %H:%M:%S")
           + " ante arca, nº de transaccion: " + reference,
        9: "jurisdicciones incluidas",
        10: "jurisdiccion anticipo valores restan valores suman a favor a favor fisco a pagar",
        11: "impuesto contribuyente", 12: "determinado",
        18: "formulario son correctos y completos, y que esta declaracion se ha realizado utilizando el software/aplicativo aprobado por la comision arbitral,",
        19: "sin omitir ni falsear dato alguno que deba contener siendo fiel expresion de la verdad.",
    }
    need(all(rows[i] == value for i, value in expected.items())
         and rows[5] in {"sede: 901 estado: presentada", "sede: 902 estado: presentada"}
         and re.fullmatch(r"el que suscribe demo [a-z ]{1,80}, dni nro\.: 00[0-9]{9} en caracter de administrador declara que los datos consignados en este", rows[17]),
         "fixture_pair_structure")
    ack = _lines(a)
    expect_ack = {
        0: "presentacion de dj por internet", 1: "acuse de recibo de dj",
        2: "organismo recaudador: sifere convenio", 3: "multilateral",
        4: "formulario: 5866 v600 - cm presentacion", 5: "y pago",
        7: "impuesto: 5825 - cm gcba", 8: "concepto: 19 - obligacion",
        9: "mensual/anual", 10: "subconcepto: 19 - obligacion", 11: "mensual/anual",
        12: "periodo: " + period, 13: "nro. verificador: " + verifier[2],
        15: "fecha de presentacion: " + filed.strftime("%Y-%m-%d hora: %H:%M:%S"),
        16: "nro. de transaccion: " + reference,
        18: "usuario autenticado por: arca (clavefiscal)",
        20: "[f5866." + owner + ".txt]", 21: "verificador de integridad (algoritmo md5)",
        23: "conserve este acuse de recibo como comprobante de presentacion",
        24: "datos sujetos a verificacion",
    }
    need(all(ack[i] == value for i, value in expect_ack.items())
         and re.fullmatch(r"cantidad de registros: [0-9]{2}", ack[14])
         and re.fullmatch(r"codigo de control: demo[0-9]{2}", ack[17])
         and re.fullmatch(r"presentada por el usuario: 00[0-9]{9}", ack[19])
         and re.fullmatch(r"\[[a-f0-9]{32}\]", ack[22]), "fixture_receipt_structure")

    return name[1], facts["filed_at"].date()


def _detail(raw, jurisdiction, owner, holder, period, filed):
    text = _pdf(raw)
    rows = _lines(text)
    need(len(rows) == 33 and rows[-1] == MARKER
         and not _CM03_NEGATIVE.search(normalized(text)), "fixture_detail_inventory")
    rep = re.fullmatch(r"(demo [a-z ]{1,80}) \((00-[0-9]{8}-[0-9])\) representando a", rows[0])
    who = re.fullmatch(r"(demo [a-z ]{1,80}) \((00-[0-9]{8}-[0-9])\)", rows[1])
    need(rep is not None and who is not None and validate_cuit(who[2]) == owner
         and who[1] == holder, "fixture_detail_owner")
    representative = (rep[1], validate_cuit(rep[2]))
    month = period[5:] + "/" + period[:4]
    when = filed.strftime("%d/%m/%Y")
    expect = {
        2: "informacion presentacion cm03 (jurisdiccion " + jurisdiction + " - " + JURIS[jurisdiction][1] + ")",
        3: month + " datos coef. otras",
        5: "(" + when + ") pagos pais",
        6: "base imponible e impuesto a liquidar",
        7: "art cod tf ppal descripcion de la actividad base ajte a la base imp alicuota impuesto",
        8: "act imponible base neta",
        12: "liquidacion mensual",
        31: "im presion: pdf",
    }
    need(all(rows[i] == value for i, value in expect.items()), "fixture_detail_context")
    # Merely preserve the reported coefficient; no Article 2 coefficient
    # distribution, sum-to-one check or automatic interpretation.
    coeff = re.fullmatch(
        r"anticipo - 0 presentacion juris ((?:0,[0-9]{4}|1,0000)) ddjjs y "
        + re.escape(month + " - 0 | " + when + " | 5866 - pres entac ion y pagototal"),
        rows[4],
    )
    need(coeff is not None, "fixture_detail_sequence_or_date")
    activity = re.fullmatch(
        r"10 ([0-9]{6}) (demo actividad [a-z ]{1,120}) "
        r"(\$ ?[0-9.,]+) ([0-9.,]+) (\$ ?[0-9.,]+) "
        r"((?:0|[1-9][0-9]{0,2}),[0-9]{2})% (\$ ?[0-9.,]+)", rows[9]
    )
    need(activity is not None and int(activity[1]) > 0, "fixture_art10_activity")
    base, adjustment, net, tax = tuple(
        _money_scalar(activity[i].replace("$", "").strip()) for i in (3, 4, 5, 7)
    )
    rate = money(activity[6])
    need(ZERO <= rate <= 100 and adjustment == ZERO and net == base and tax == ZERO
         and (base == ZERO or rate == ZERO), "fixture_unsupported_historical_amounts")
    need(rows[10] == "demo detalle actividad", "fixture_activity_description")
    totals = re.fullmatch(
        r"total " + (_CM03_MONEY + r" ") * 3 + _CM03_MONEY, rows[11]
    )
    need(totals is not None and tuple(money(v) for v in totals.groups()) ==
         (base, adjustment, net, tax), "fixture_detail_amounts")
    need(all(rows[13 + i] == label + " 0,00" for i, label in enumerate(LIQUIDATION)),
         "fixture_detail_monthly_amounts")
    return representative, (activity[1], activity[2], rows[10]), dict(
        declared_article="10", reported_coefficient=coeff[1].replace(",", "."),
        reported_base=f"{base:.2f}", reported_adjustment=f"{adjustment:.2f}",
        reported_net=f"{net:.2f}", reported_rate=f"{rate:.2f}",
        reported_tax=f"{tax:.2f}",
        positive_base_at_reported_zero_rate=(base > ZERO and rate == ZERO),
        independent_tax_treatment_verified=False,
    )


def review_historical_art10_fixture(files, pins, *, owner, period,
                                   expected_reference, observed_on, today=None):
    """Compare exact synthetic pinned one-activity original archives only.

    No local file or fiscal connection is opened. Callers supply byte copies
    from an isolated, protected archive; a fingerprint need not establish
    authenticity. Real CUITs stop at the scope gate before PDF parsing.
    """
    base = _empty_report()
    try:
        today = datetime.now(TZ).date() if today is None else today
        need(_fixture_scope(owner, period, expected_reference, observed_on, today),
             "fixture_scope_or_real_capture_required")
        need(_pinned(files, pins), "fixture_pins")
        holder, filed = _pair(files, owner, period, expected_reference, observed_on)
        r1, a1, j1 = _detail(files["jur901"], "901", owner, holder, period, filed)
        r2, a2, j2 = _detail(files["jur902"], "902", owner, holder, period, filed)
        need(r1 == r2 and a1 == a2, "fixture_cross_jurisdiction_activity_context")
        need(j1["positive_base_at_reported_zero_rate"] != j2["positive_base_at_reported_zero_rate"]
             and (j1["reported_rate"] != j2["reported_rate"]), "fixture_not_discriminating_art10")
        return dict(
            base, disposition="fixture_historical_art10_contextual_match",
            fixture=True, original_pair_fixture_match=True,
            jurisdiction_detail_fixture_match=True,
            reported_zero_monetary_summary_fixture_match=True,
            reported_jurisdictions={"901": j1, "902": j2},
            national_total_in_detail_verified=False,
            tf_principal_text_available=False,
            holds=[
                "real_art10_native_original_receipt_and_jurisdiction_prints_not_verified",
                "detail_transaction_not_embedded",
                "current_article_activity_treatment_not_verified",
                "national_totals_not_in_detail_fixture",
                "activity_tf_principal_not_available_in_fixture",
                "independent_deductions_and_provincial_ledger_not_verified",
            ],
        )
    except Hold as exc:
        return dict(base, reason=str(exc))
    except Exception:
        return dict(base, reason="fixture_pair_or_layout_unverified")
