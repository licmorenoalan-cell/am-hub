"""Display-only labels for existing master-profile IVA values; no tax decisions."""
import unicodedata

IVA_LABELS = ("", "Responsable inscripto", "Monotributo", "Exento", "No responsable")


def _fold(value):
    if not isinstance(value, str):
        return ""
    normalized = unicodedata.normalize("NFKD", value)
    return " ".join("".join(c for c in normalized if not unicodedata.combining(c)).casefold().split())


def iva_label(value):
    """Recognize only known labels modulo accent/case/space. Never infer status."""
    folded = _fold(value)
    for label in IVA_LABELS:
        if folded == _fold(label):
            return label
    return value if isinstance(value, str) else ""


def iva_options(value):
    """Keep raw stored text as the selected value so an untouched save preserves it.

    A normalized label is display only; unknown nonempty text remains visible,
    never silently replaced with an empty or inferred tax status.
    """
    label = iva_label(value)
    choices = list(IVA_LABELS)
    if isinstance(value, str) and value != label:
        choices[choices.index(label)] = value
        return choices, choices.index(value)
    if label not in choices:
        choices.append(label)
    return choices, choices.index(label)
