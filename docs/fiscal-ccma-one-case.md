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

## Local export and execution rehearsal (no #77)

On the test instance only, set `AMHUB_FISCAL_CCMA_TICKET_PREVIEW=1`.
As admin, open Liquidaciones → Piloto fiscal · simulación → Orden de
consulta CCMA · prueba. Review and download the fictitious request.
The downloaded request is deliberately **not** an authorization. The
operator starts the local fixture explicitly:

```sh
spool=$(mktemp -d)
python -m scripts.fiscal_ccma_ticket_fixture --reviewed-fixture /path/ccma-solicitud-fixture.json --private-spool "$spool"
```

Repeat with the same private directory to verify durable replay. The
standalone harness authenticates its own ephemeral fixture ticket
(HMAC, ten minutes); no production signer, shared secret, network or
credential is configured. Payment remains unverified, and the result
does not grant draft creation. The first supervised read can be
performed by an operator in the delegated browser without any signed
production ticket or #77. Before trusting cross-process production
tickets, move authorization to a private asymmetric issuer with a pinned
public key, verified actor scope and explicit revocation. Integrate
the independently approved writer only after reconciling the existing
notice and approving a separate draft job.

## Manual supervised export (real scope, offline trust boundary)

The separate `AMHUB_FISCAL_CCMA_MANUAL_EXPORT` switch is **off by
default**. The administrator can prepare a one-case JSON in the
same Liquidaciones entry point. The form doesn't read the roster,
know the correct taxpayer, or grant any permission: match the two
IDs, represented taxpayer, month and existing VEP against the
authorized file before downloading. The request is held only in the
Streamlit session; download to private storage, not Git or CI.

On the dedicated Mac an authorized operator reviews the bytes and
signs locally with an existing, separately approved Ed25519 key.
The application never handles that private key. The public fingerprint
must arrive independently of the request (from the operator's approved
inventory), not embedded in the request or taken from a stranger.

```sh
/usr/bin/ssh-keygen -Y sign -f /private/approved-key -n am-hub-ccma-supervised-read-v1 /private/ccma-alcance.json
python -m scripts.fiscal_ccma_verify --request /private/ccma-alcance.json \
  --signature /private/ccma-alcance.json.sig --public-key /private/approved-key.pub \
  --fingerprint 'SHA256:<fingerprint-from-approved-inventory>'
```

This pins and verifies exact bytes, namespace and a 15-minute window.
It is a supervised review aid, not a durable revocation or automation
protocol. If cancelled, do not use the order; automatic handling
requires an authoritative live claim/revocation check. Reconfirm the
delegated browser session and visible taxpayer and period before
reading. Stop if no session, no exact scope match, or the original
operator approval was revoked. No download, VEP issuance, payment,
or draft access can be granted by this format.

**Release order:** review #78 and #79 before the stacked manual export
in #86; review the fiscal diff against the then-current main. Keep
`AMHUB_FISCAL_CCMA_MANUAL_EXPORT`, `AMHUB_FISCAL_CCMA_TICKET_PREVIEW`,
`AMHUB_FISCAL_ROUTE_READINESS_PREVIEW`,
`AMHUB_FISCAL_CASE_PREVIEW`,
`AMHUB_FISCAL_PERIOD_PREVIEW`, `AMHUB_FISCAL_STATUS_LEDGER`,
`AMHUB_FISCAL_STATUS_PUBLISH`, `AMHUB_FISCAL_READ_PREFLIGHT` and
`AMHUB_FISCAL_ZOHO_WORKER` unset. Do not run fixture SQL/migrations
or install a timer. Check AM Hub and AM Pocket entry points before
and after; roll back code independently if needed. Enabling the
export only lets an admin download a request. Enrolling a signer,
authenticating the delegated CCMA session, or authorizing a writer
remain separate. The installed renewal-only binary is not a writer.

**Writer gate:** reuse the native draft protocol in
[the Zoho bridge](../deploy/zoho_bridge/README.md), not this supervised
read ticket. The signer must pin the independent draft approval to
the exact fiscal obligation and revision, mailbox, one destination,
the final rendered content and each PDF hash. Never issue it for a
case with an existing notice without a separately reviewed reason.
The shipped fixture binding has no usable credential references or
approval key and returns `draft_disabled`. Prior to any real trial:
review the private binding, prepare and record the exact binary hash
and signature, test its isolated ACL, then request approval for
that build alone to read only its two OAuth entries and for a single
synthetic draft in the operator's own mailbox. Do not broaden the
renewal binary's authorization or grant general access to Keychain.

### First supervised live run and release gate

* CCMA: the authorized operator opens the delegated session for the
  one already approved case. Export and locally sign that exact scope.
  Check the downloaded order and visible represented taxpayer, month
  and existing VEP before reading. If the session is unavailable or
  the scope differs, stop. The live result is a private observation:
  verified payment imputation, still pending, or not verified. Keep the
  VEP and payment statuses separate. Do not create a second VEP.
* Do not use this existing case to test draft creation: its notice
  was already sent. For one subsequent live vendor test supply an
  operator-controlled destination, synthetic PDF and explicit separate
  draft approval; for a real unsent notice require exact recipient,
  obligation and fresh no-duplicate check in addition. Never send.
* Build the candidate with `swiftc -D DRAFT_CANDIDATE` from the
  reviewed source, substituting a private binding (no tokens in the
  binding). Pin exact mailbox ID/address, two existing Keychain entry
  labels, independent draft signer's public key, private durable journal
  and `SingleDraftScope`: obligation, revision, recipient and content
  seal (includes subject, HTML and each PDF name/hash). Its hash and
  code signature are **specific to that binding**, not the disabled
  fixture hash. Request approval for the exact protected install path,
  hash/signature and read ACL on only those two entries for the new
  binary; do not reauthorize the installed renewal-only verifier.
  If that build or pinned scope isn't available, no installation or
  access. On success require exact Drafts readback and PDF hashes; on
  uncertainty reconcile the stored ID or stop without reposting.
  The CCMA signing namespace is never accepted as draft authority.

### Separate self-addressed smoke candidate

`DRAFT_ONEOFF` is a distinct, expiring build for the operator's
own mailbox. It takes no payload, recipient, URL or file from stdin
or arguments; the reviewed test PDF and exact draft are compiled in.
It is not a replacement for the signed-order writer. The artifact
hash and per-binary approval are the authorization boundary for this
one test. Do not run the application or grant Keychain ACL by
approving this document alone.

If the exact build is separately approved, verify its SHA-256,
designated requirement and `codesign --verify --strict` before and
after copying to `/Library/Application Support/AM Hub/Zoho/am-hub-zoho-single-draft`
as `root:wheel` mode 0555. Reject symlinks, existing destination files,
or writable parents. Never replace the renewal-only verifier. Keep the
dedicated operator-owned journal directory mode 0700; do not delete or
reinitialize it after a claim. Limit the ACL of only the two existing
entries to the exact signed artifact and leave all existing grants as
they are. Ad hoc runtime signatures are not organizational signatures.
If the OS can't enforce the per-artifact scope, stop.

Run at most once, with `--create-one-supervised-draft`, no stdin.
If the result is uncertain, check only the known test draft by subject
or returned ID; do not repost. Only evidence accepted: one Drafts ID,
same mailbox and recipient, matching PDF hash, no Sent copy. Leave
the draft untouched and revoke the writer's own two ACL grants after
the trial under separate authorization; do not change any other ACL.
# Paso posterior a una consulta autorizada: revisión del VEP existente

`am_hub_fiscal_ccma_notice.prepare` conecta el mismo `Case` obtenido de
una tarjeta exacta con `reconcile_observation`, los bytes archivados del
VEP y, si corresponde, los del QR de ese mismo volante. Valida identidad,
impuesto, período, referencia, saldo, medio y huellas. Monotributo exige
impositivo, previsional y obra social conciliados; Autónomos, el aporte.
Vencimiento legal y expiración del volante se verifican por separado.

Resultado: vista HTML interna sin destinatario asignado, con el PDF y QR
revisados, o un bloqueo concreto. Una evidencia de pago o aviso anterior
bloquea un aviso nuevo y no se confunde con la acreditación fiscal. El QR
faltante, un VEP en tránsito o documentación vencida no habilitan reemisión.
No se escribe en la cola ni en Zoho, y repetir los mismos insumos produce
la misma revisión. El operador debe constatar y documentar la carpeta del
aviso previo si existe; no se presume ausencia a partir de esta vista.

El lector de navegador continúa restringido al portal ficticio: no se
conectó a ARCA. Para el ensayo supervisado real falta autorizar exactamente
una tarjeta/CUIT/período existente, una sesión CCMA delegada, y la consulta
de saldo/imputación más la recuperación **del mismo VEP** y del QR oficial
si corresponde. No se presume autorización de descarga a partir de una
orden anterior de solo saldo. Si se usa una captura local ya autorizada,
la transcripción del operador debe ligar expresamente sus bytes al VEP;
el módulo no verifica autenticidad de una captura por sí solo.
# Recuperación y trazabilidad del QR

Para la modalidad QR, una observación revisada de CCMA del mismo volante debe
incluir `vep.qr_sha256`. La huella declarada por quien adjunta el archivo no
reemplaza esa revisión. Si no existe QR, se solicita recuperar el del mismo VEP;
si falta vincularlo en la observación, no se habilita la vista de aviso.

El ensayo de cola local, limitado a Monotributo y Autónomos ficticios, vincula
referencia, expiración y huellas de PDF/QR a la identidad de obligación
(perfil, impuesto, jurisdicción y período). Tras reinicio, la misma revisión
mantiene un solo borrador en el buzón ficticio. Una revisión que cambia el QR
no usa la aprobación anterior. El PNG no está habilitado para el escritor real.

Reproducir:

```sh
python -m pytest -q tests/test_fiscal_ccma_notice.py tests/test_fiscal_supervised_observation.py tests/test_fiscal_orchestration_fixture.py tests/test_fiscal_draft_pipeline.py tests/test_fiscal_batch_fixture.py
```

La prueba no verifica una descarga oficial ni un pago. Para certificar un
caso vivo faltan autorización de lectura exacta y una observación legítima
que recupere el PDF y, cuando corresponda, el QR del mismo VEP. Antes de cualquier
borrador real debe verificarse imputación y aviso previo por separado; si la
salida del escritor es incierta, conciliar por ID sin un segundo guardado.
