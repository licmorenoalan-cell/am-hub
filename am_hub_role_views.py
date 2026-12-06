"""Shared portal decisions; no role mutation or account-changing side effects."""
import unicodedata

ADMIN_PAGES = ("Usuarios", "Onboarding", "Actividad", "Edición rápida")
ACCOUNTING_PAGES = frozenset(("Cash Flow", "Ficha cliente", "Liquidaciones", "Contabilidad"))
MATERIAL_PENDING = {"solicitado", "en preparacion", "requiere cambios", "pendiente", "faltante", "a enviar"}
CAMPAIGN_VISIBLE = {"activa", "activo", "en curso", "publicada", "publicado", "finalizada", "finalizado",
                    "completada", "completado", "entregada", "entregado", "cerrada", "cerrado", "pausada", "pausado"}


def key(value):
    value = unicodedata.normalize("NFKD", str(value).strip().casefold())
    return "".join(c for c in value if not unicodedata.combining(c))


def configured(value, username):
    return key(username) in {key(item) for item in value.split("|") if item.strip()}


def team_accounting(username, *, allow=None, deny=""):
    # Preserve existing assignments until administrators configure a policy.
    return bool(username and not configured(deny, username) and
                (allow is None or configured(allow, username)))


def visible_campaign(campaign):
    return bool(str(campaign.get("campania", "")).strip() and key(campaign.get("estado")) in CAMPAIGN_VISIBLE)


def pending_material(row):
    return bool(str(row.get("solicitud", "")).strip() and key(row.get("estado")) in MATERIAL_PENDING)


def attention(pieces, tracking, materials):
    approvals = [p for p in pieces if p.get("review_open")]
    requests = [r for r in tracking if r.get("owner") == "Cliente" and r.get("request_text")
                and not r.get("received") and r.get("state") != "Finalizada"]
    return approvals, requests, [r for r in materials if pending_material(r)]
