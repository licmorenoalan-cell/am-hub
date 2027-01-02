"""Optional owner-provisioned configuration; never loaded on disabled path."""
import re
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from am_hub_signed_observation_reader import unb, raw
import am_hub_signed_observation_reader as reader_protocol

def read_keys(env):
    """Owner-private env only; expected six exact names. No reads on disabled path."""
    reader_bytes=unb(env["AMHUB_FISCAL_MAILBOX_READER_PRIVATE"],32)
    recipient_bytes=unb(env["AMHUB_FISCAL_MAILBOX_RECIPIENT_PRIVATE"],32)
    lookup=unb(env["AMHUB_FISCAL_MAILBOX_LOOKUP_KEY"],32)
    if len({reader_bytes,recipient_bytes,lookup})!=3:raise ValueError("HOLD")
    reader=Ed25519PrivateKey.from_private_bytes(reader_bytes)
    issuer=Ed25519PublicKey.from_public_bytes(unb(env["AMHUB_FISCAL_MAILBOX_ISSUER_PUBLIC"],32))
    worker=Ed25519PublicKey.from_public_bytes(unb(env["AMHUB_FISCAL_MAILBOX_WORKER_PUBLIC"],32))
    if len({raw(reader.public_key()),raw(issuer),raw(worker)})!=3:raise ValueError("HOLD")
    recipient=X25519PrivateKey.from_private_bytes(recipient_bytes)
    origin=env["AMHUB_FISCAL_MAILBOX_ORIGIN"]
    if not re.fullmatch(r"https://[a-z0-9][a-z0-9-]{0,62}\.[a-z0-9][a-z0-9-]{0,62}\.workers\.dev",origin):raise ValueError("HOLD")
    return dict(reader=reader,issuer=issuer,worker=worker,recipient=recipient,lookup_key=lookup,
                transport=lambda request:reader_protocol.read_https(origin,request))
