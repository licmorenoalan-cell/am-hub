# First CCMA pilot: single case, read only

Use the existing local VEP already in the private case folder. The
historical monthly Monotributo case whose notice was already sent is a
possible read-only comparison, not a writer test. Do not duplicate the
draft. A writer test requires a separate approval, the operator's own
mailbox, and a synthetic PDF.

1. In the isolated/private record, pin client and profile IDs,
   represented CUIT, MONOTRIBUTO / MENSUAL / NACIONAL, exact YYYY-MM,
   CCMA, existing VEP reference, legal deadline source, operative
   window (ART), approval/agenda revision, and named operator.
   Authorize only consultation; download of a named existing document
   is separate. Do not derive authority from a card or a PDF name.
2. Use a dedicated browser profile and a session already authorized
   for that represented CUIT. The operator handles login/MFA directly;
   do not add a service, switch taxpayers, reimpute, generate VEP/QR,
   submit or pay. In Cuenta Corriente de Contribuyentes Monotributistas
   y Autónomos (CCMA) use the same authorized month as both endpoints
   and consult the balance view. Stop at an expired session or
   incomplete/mismatching context.
3. Record distinct evidence: period, tax/pension/health components
   where applicable, and independently verified payment imputation.
   Separate current period from old debt; do not treat missing
   components as exempt. Compare the existing VEP identity, amount,
   network, expiration and authorized PDF SHA-256 separately.
   An archived PDF or a sent notice does not establish payment.
4. Store only a minimal private audit: scope, operator, time, source,
   evidence type, artifact hash, and verified/missing status. No
   production cards, audit events, notices or transactions in this
   acceptance pass; omit actual identifiers and PDFs from Git and CI.

[ARCA CCMA guide](https://serviciosweb.arca.gob.ar/genericos/guiasPasoPaso/VerGuia.aspx?id=100)
· [Payment imputation](https://monotributo.arca.gob.ar/Public/Ayuda/Sitio/Pagos.aspx)
· [ARCA VEP](https://www.arca.gob.ar/comoPagarImpuestos/ayuda/pagos-con-VEP.asp).

## Registry and safe-off release

The disposable PostgreSQL registry has an owner-only table, operator
functions to approve/revoke and an exact-scope dispatcher function
with no direct table read or write. Take joins approval and claim
under one lock, uses the database clock, denies wrong revision,
wrong agenda, expiration and revocation, and returns no manifest
on repeats. Revoke does not undo an external POST already attempted.
The fixture registry does not bind real users or sign: an authenticated
backend must validate jurisdiction/client scope, the exact destination and
PDF hashes before handing a short-lived signed envelope to the
separately consented draft-only binary. Its permission isn't inherited
from the installed renewal-only verifier.

The isolated full worker claims the exact operator approval and writes
its pending draft marker in the same transaction. Without that claim
it has no path to the simulated CCMA read or draft POST; a same-agenda
retry can only reconcile the returned draft ID, not issue another POST.
The disposable login can switch test roles and own the fixture journal;
it is not a proposed production credential.

The local, supervised single-case read does not require #77 or its
TEMP decision. Unattended access to the actual AM Hub inventory
requires #77 or another explicitly approved narrow interface; no
broad production role or real roster may be used in the isolated DB.

Code-only release candidate: leave the period preview, fiscal
publication and scheduler flags unset. No migration, permissions,
timer or credentials. Verify existing manual Liquidaciones views
and absence of side effects. Publish only after separate authorization.
Enroll the actual read-only case separately from publishing code.
