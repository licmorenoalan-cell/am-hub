"""Shared exact profile-regime vocabulary, never a source of fiscal evidence."""
import unicodedata


def normalize_label(value):
    return " ".join(unicodedata.normalize("NFKC", str(value or "")).casefold().split())


def expected_profile_regime(route):
    """Only canonical route and the previously supported full local aliases."""
    tax, obligation, jurisdiction = route
    if tax == "IVA":
        return {"condicion_iva": ("Responsable inscripto",)}
    if tax == "MONOTRIBUTO":
        return {"condicion_iva": ("Monotributo",)}
    if tax == "IIBB":
        jurisdiction_labels = (jurisdiction,)
        local_alias = {"CABA": "AGIP - CABA", "BUENOS AIRES": "ARBA - Buenos Aires"}
        if obligation == "MENSUAL" and jurisdiction in local_alias:
            jurisdiction_labels += (local_alias[jurisdiction],)
        return {
            "iibb_regimen": ("Convenio Multilateral" if obligation in {"CM03", "CM05"} else "Local",),
            "iibb_jurisdiccion": jurisdiction_labels,
        }
    return {}


def profile_regime_matches(profile, route, *, normalize=normalize_label):
    """Matches only existing explicit field values, not enrollment or owner proof."""
    return all(
        normalize(profile.get(field)) in {normalize(value) for value in accepted}
        for field, accepted in expected_profile_regime(route).items()
    )
