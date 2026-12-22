"""Read-only boundary for evidence; no write operations or live endpoint bindings."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from enum import Enum
from typing import Protocol

from am_hub_fiscal_pilot import Candidate, Obligation, Proof
from am_hub_fiscal_worker import SuspendedInput


class Channel(Enum):
    OFFICIAL_API = "API oficial"
    VERIFIED_IMPORT = "Importación verificada"
    PERMITTED_BROWSER = "Navegador permitido"


@dataclass(frozen=True)
class ReadGrant:
    channel: Channel
    obligation: Obligation
    source: str
    ends_on: date


class ReadOnlyEvidence(Protocol):
    channel: Channel
    source: str

    def read(self, key: Obligation, day: date) -> tuple[Proof, ...]: ...


class OfflineAcquisition:
    """This release accepts only scoped grants with the synthetic source marker."""

    def __init__(self, inventory, adapter: ReadOnlyEvidence, grants):
        self.candidates = tuple(inventory)
        self.adapter = adapter
        self.grants = tuple(grants)

    def inventory(self):
        return self.candidates

    def prepare(self, candidate: Candidate, day: date):
        source = self.adapter.source
        if not source.startswith("fixture:") or not any(
            (g.channel, g.obligation, g.source) == (self.adapter.channel, candidate.key, source) and g.ends_on >= day
            for g in self.grants
        ):
            raise SuspendedInput("Fuente de prueba no autorizada para esta obligación; no se consultó.")
        evidence = self.adapter.read(candidate.key, day)
        if not evidence or any(item.key != candidate.key for item in evidence):
            raise SuspendedInput("La fuente no devolvió evidencia inequívoca de la obligación.")
        return replace(candidate, evidence=evidence)
