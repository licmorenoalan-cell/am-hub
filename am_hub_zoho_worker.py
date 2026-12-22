"""Private fiscal worker adapter; not wired to any running process."""
from dataclasses import dataclass
from hashlib import sha256
import json
import os
import re

from am_hub_zoho_drafts import ZohoDraftClient, ZohoDraftError


def _seal(fields, attachments):
    files = [(name, sha256(payload).hexdigest()) for name, payload in attachments]
    return sha256(json.dumps([fields, files], sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class DraftGrant:
    account_id: str
    sender: str
    recipient: str
    revision: str

    @classmethod
    def reviewed(cls, account_id, sender, recipient, fields, attachments):
        return cls(account_id,sender,recipient,_seal(fields,attachments))


class _ScopedDraftClient(ZohoDraftClient):
    def __init__(self, config, grant, session):
        super().__init__(config,session)
        self.grant = grant

    def _guard(self, fields, attachments):
        recipient = fields.get("email")
        if (not isinstance(recipient,str)
                or not re.fullmatch(r"[a-zA-Z0-9_.+%-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",recipient)
                or recipient != self.grant.recipient or _seal(fields,attachments) != self.grant.revision):
            raise ZohoDraftError("Destinatario o documentos distintos de la revisión autorizada.")

    def _headers(self):
        headers = super()._headers()
        response = self._request("GET",self.config.mail_url+"/api/accounts",headers=headers)
        accounts = response.get("data")
        found = [a for a in accounts if isinstance(a,dict) and str(a.get("accountId"))==self.grant.account_id] if isinstance(accounts,list) else []
        if len(found)!=1 or found[0].get("mailboxStatus")!="enabled":
            raise ZohoDraftError("No se verificó el buzón esperado.")
        addresses = found[0].get("emailAddress")
        primary = found[0].get("primaryEmailAddress")
        if not primary and isinstance(addresses,list):
            candidates = [a.get("mailId") for a in addresses if isinstance(a,dict) and a.get("isPrimary") is True]
            primary = candidates[0] if len(candidates)==1 else None
        if not isinstance(primary,str) or primary.casefold()!=self.grant.sender.casefold():
            raise ZohoDraftError("El buzón devuelto no corresponde al remitente principal aprobado.")
        return headers

    def create_draft(self, fields, attachments):
        attachments = tuple(attachments)
        self._guard(fields,attachments)
        return super().create_draft(fields,attachments)

    def verify_draft(self, message_id, fields, attachments):
        attachments = tuple(attachments)
        self._guard(fields,attachments)
        return super().verify_draft(message_id,fields,attachments)


def private_worker_mailbox(config, grant, *, session=None):
    """Call only after a private backend supplies an independently approved grant."""
    if os.getenv("AMHUB_FISCAL_ZOHO_WORKER")!="1":
        raise ZohoDraftError("Adaptador fiscal de Zoho desactivado.")
    if (not isinstance(grant,DraftGrant) or grant.account_id!=config.account_id
            or grant.sender!=config.from_address or not re.fullmatch(r"[a-f0-9]{64}",grant.revision)):
        raise ZohoDraftError("No coincide el alcance del buzón.")
    return _ScopedDraftClient(config,grant,session)
