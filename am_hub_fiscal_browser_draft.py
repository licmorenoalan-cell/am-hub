"""Web draft contract, wired only to an in-memory fixture, never to Zoho UI."""
from dataclasses import dataclass
from hashlib import sha256

from am_hub_zoho_drafts import ZohoDraftError


@dataclass(frozen=True)
class WebDraft:
    subject: str
    recipients: tuple
    description: str
    attachments: tuple


class FixtureComposer:
    def __init__(self):
        self.drafts = {}
        self.sent = {}
        self.posts = 0

    def lookup(self, subject):
        return ([v for v in self.drafts.values() if v.subject == subject],
                [v for v in self.sent.values() if v.subject == subject])

    def save_draft(self, document):
        self.posts += 1
        self.drafts[str(self.posts)] = document


def rehearse(composer, artifact, key):
    if (type(composer) is not FixtureComposer or not isinstance(key,str) or not key.startswith("DEMO-")
            or not isinstance(artifact,bytes) or not artifact.startswith(b"%PDF-DEMO")):
        raise ValueError("Solo se admite compositor y PDF sintéticos.")
    digest = sha256(artifact).hexdigest()
    identifier = sha256(key.encode()).hexdigest()[:16]
    expected = WebDraft(f"[PRUEBA AM HUB] {identifier}", (), "Prueba interna. No enviar.",
                        (("prueba-fiscal.pdf", digest),))
    drafts, sent = composer.lookup(expected.subject)
    if not drafts and not sent:
        # Re-query after a timeout on the next run, never retry the save here.
        composer.save_draft(expected)
        drafts, sent = composer.lookup(expected.subject)
    if sent or drafts != [expected]:
        raise ZohoDraftError("No concilian Borradores, destinatarios o adjuntos; no duplicar.")
    return dict(estado="Borrador ficticio verificado", destinatarios=0, adjuntos=1,
                en_enviados=False, operaciones_externas=0)
