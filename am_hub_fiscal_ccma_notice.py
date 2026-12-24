"""Join a one-card CCMA review with bytes for the same existing VEP, offline."""
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from types import MappingProxyType
from collections.abc import Mapping
import json

from am_hub_fiscal_case_view import Evidence, checked_notice, dossier
from am_hub_fiscal_supervised_intake import Case
from am_hub_fiscal_supervised_observation import _amount, reconcile_observation
from am_hub_fiscal_route_delivery import _verify_mono_components
from am_hub_payment_notice import body_html


@dataclass(frozen=True)
class Review:
    status: Mapping
    files: tuple = ()
    html: str = ""


def prepare(case, *, observation, ccma_capture, components, voucher, as_of, notice=None,
            external_payment=None):
    """Existing CCMA artifact handoff, not a portal reader or a draft creator.

    The operator-reviewed transcript binds PDF/QR bytes to the portal's existing
    voucher. This does not claim that a PDF, QR or capture was downloaded here.
    """
    if (not isinstance(case, Case) or case.route not in
            {("MONOTRIBUTO","NACIONAL"),("AUTONOMOS","NACIONAL")} or case.sequence != "cuota"
            or type(as_of) is not date or not case.agenda_revision):
        raise ValueError("Falta una tarjeta CCMA mensual revisada.")
    observed = reconcile_observation(case, observation)
    if (not isinstance(ccma_capture, bytes) or not 0 < len(ccma_capture) <= 10_000_000
            or sha256(ccma_capture).hexdigest() != observation["source_sha256"]):
        raise ValueError("No coincide el respaldo archivado de CCMA.")
    day = date.fromisoformat(observation["observed_on"])
    if day > as_of:
        raise ValueError("La observación es posterior al corte.")
    balance = _amount(observation["balance"])
    if not isinstance(components, dict):
        raise ValueError("Faltan componentes de la cuota.")
    values = {key: _amount(value) for key,value in components.items()}
    if case.route[0] == "MONOTRIBUTO":
        # The reviewed unified monthly VEP can include a separately labelled
        # ARBA simplified-regime amount; don't assign it to federal tax.
        provincial = values.pop("iibb_simplificado_arba", None)
        if provincial is not None and not 0 < provincial <= balance:
            raise ValueError("Componente provincial fuera del total observado.")
        _verify_mono_components(values,balance - (provincial or 0))
    elif values != {"aporte":balance}:
        raise ValueError("No concilia el aporte de Autónomos.")
    evidence = [Evidence(case,"portal",observed)]
    if notice is not None:
        evidence.append(Evidence(case,"notice",checked_notice(case,notice)))
    if external_payment is not None:
        from am_hub_fiscal_external_receipt import review_external_receipt

        evidence.append(Evidence(case,"external_payment",review_external_receipt(
            case,expected_amount=observation["balance"],**external_payment)))
    status = dossier(case,evidence,as_of=as_of)
    status.update(draft="not_authorized", write_attempted=False)
    def hold(reason):
        return Review(MappingProxyType(dict(status,review=reason)))
    if status["notice"] == "sent_verified" or external_payment is not None:
        return hold("existing_notice_or_external_payment")
    if observed["payment"] != "not_verified":
        return hold("review_payment_without_duplicate")
    if observed["balance"] != "debt":
        return hold("no_reviewable_debt")
    if observed["vep"] != "issued" or voucher is None:
        return hold("recover_same_voucher_no_reissue")
    if day != as_of or as_of > case.legal_due or as_of >= date.fromisoformat(observation["vep"]["expires_on"]):
        return hold("review_due_and_voucher_expiry")
    fields = {"reference","cuit","period","tax","amount","network","medium","pdf","qr","qr_sha256"}
    if (not isinstance(voucher,dict) or set(voucher)!=fields
            or (voucher["reference"],voucher["cuit"],voucher["period"],voucher["tax"])
            != (case.reference,case.cuit,case.period,case.route[0])
            or _amount(voucher["amount"]) != balance
            or (voucher["network"],voucher["medium"]) not in
                {("Banelco","bank"),("Red Link","bank"),("ARCA","QR")}):
        raise ValueError("El volante no corresponde a la cuota y al saldo revisados.")
    raw = voucher["pdf"]
    if (not isinstance(raw,bytes) or not 0 < len(raw) <= 10_000_000 or not raw.startswith(b"%PDF-")
            or sha256(raw).hexdigest() != observation["vep"]["sha256"]):
        raise ValueError("El PDF no corresponde al VEP observado.")
    files = [("vep-existente.pdf",raw)]
    qr = voucher["qr"]
    reviewed_qr = observation["vep"].get("qr_sha256")
    if voucher["medium"] == "QR":
        if qr is None and voucher["qr_sha256"] is None:
            return hold("recover_official_qr_of_same_voucher")
        if reviewed_qr is None:
            return hold("review_official_qr_binding")
        if (not isinstance(qr,bytes) or not 8 < len(qr) <= 2_000_000 or not qr.startswith(b"\x89PNG\r\n\x1a\n")
                or sha256(qr).hexdigest() != reviewed_qr or voucher["qr_sha256"] != reviewed_qr):
            raise ValueError("El QR archivado no coincide con la referencia revisada.")
        files.append(("qr-del-mismo-vep.png",qr))
    elif qr is not None or voucher["qr_sha256"] is not None or reviewed_qr is not None:
        raise ValueError("El medio bancario no admite este QR.")
    expires = date.fromisoformat(observation["vep"]["expires_on"])
    money = f"{balance:.2f}".replace(".",",")
    notice_fields = dict(cliente="Revisión interna",email="fixture@example.com",periodo=case.period,
        impuesto="Monotributo" if case.route[0] == "MONOTRIBUTO" else "Autónomos", resultado="A pagar",
        monto=money,numero_vep=case.reference,formato_aviso="tabla_vep",
        vencimiento=min(case.legal_due,expires).strftime("%d/%m/%Y"),
        vencimiento_fiscal=case.legal_due.strftime("%d/%m/%Y"),expiracion_vep=expires.strftime("%d/%m/%Y"),
        marca_calendario=as_of.strftime("%Y%m%dT030000Z"))
    html = "<p>Vista interna. Destinatario no asignado. No enviar.</p>" + body_html(notice_fields)
    revision = sha256(json.dumps([case.card,case.cuit,case.period,case.agenda_revision,case.reference,
                                day.isoformat(),observation["source_sha256"],voucher["network"],
                                as_of.isoformat(),components,html,
                                [(name,sha256(data).hexdigest()) for name,data in files]],
                                sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return Review(MappingProxyType(dict(status,review="existing_voucher_preview_only",revision=revision,
                  notice="not_checked_do_not_duplicate", network=voucher["network"])),tuple(files),html)
