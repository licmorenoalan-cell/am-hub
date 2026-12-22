"""Fixture-only remote-state model. No IO, no production adapter or UI action."""
from copy import deepcopy


class LostReply(TimeoutError):
    """The simulator applied the action but the caller did not get its answer."""


class FakeNetwork:
    def __init__(self, state=None, *, lose_reply=False, lookup_unknown=False):
        self.state = deepcopy(state) if state is not None else {"issued": {}}
        self.lose_reply = lose_reply
        self.lookup_unknown = lookup_unknown
        self.issue_calls = 0

    def lookup(self, reference):
        if self.lookup_unknown:
            return "incierto", None
        if reference in self.state["issued"]:
            return "encontrado", self.state["issued"][reference]
        return "ausente", None

    def simulate_issue(self, reference, version):
        self.issue_calls += 1
        if reference in self.state["issued"]:
            raise AssertionError("Emisión simulada duplicada")
        result = {"referencia": reference, "version": version, "estado_vep": "Nuevo"}
        self.state["issued"][reference] = result
        if self.lose_reply:
            raise LostReply
        return result


def rehearse(row, fake, journal):
    """Return a copy of the local fixture journal plus the reconciliation outcome.

    Keep one attempt reference per obligation, even when the reviewed version
    changes: a new revision must not obscure an earlier uncertain action.
    """
    updated = deepcopy(journal)
    reference = "DEMO-INTENTO-" + row["id"]
    status, result = fake.lookup(reference)
    if status == "encontrado":
        return updated, {"estado": "Reconciliado", **result}
    if status == "incierto" or reference in updated:
        return updated, {"estado": "Pendiente de conciliación", "referencia": reference}
    if row["estado"] != "Revisión interna" or not row["borrador"]:
        return updated, {"estado": "Sin acción simulada", "referencia": reference}
    updated[reference] = row["version"]
    try:
        return updated, {"estado": "Emitido en simulación", **fake.simulate_issue(reference, row["version"])}
    except LostReply:
        return updated, {"estado": "Pendiente de conciliación", "referencia": reference}
