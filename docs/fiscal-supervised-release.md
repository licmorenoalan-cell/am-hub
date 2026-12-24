# Fiscal release review — code only, no activation

Integration baseline: main `0a363af`. Review the exact PR heads
and their virtual merge with current main before any release. No
commit in this stack authorizes production action. The editorial
PR #85 and inventory role #77 are not release dependencies.

| layer | delta | acceptance |
| --- | --- | --- |
| #78 → main | local orchestrator, evidence/draft contracts, Swift fixture | Linux suite; local native scope, account, readback and duplicate tests |
| #79 → #78 | durable portable worker and PG claims; recurrence and simulated readiness | disposable PG, two containers, lost response and restart (one POST), full synthetic CCMA-to-draft; no running service |
| #86 → #79 | manually exported CCMA scope and offline verification; per-draft writer and one-off build source | Chrome through Liquidaciones with all features off/on; signed order validation; Swift fixture and mode fences; whole-stack container CI |

## Deployment check

- Verify that all the `AMHUB_FISCAL_*` activation flags named in
  [the CCMA runbook](fiscal-ccma-one-case.md) are unset. Do not set
  `AMHUB_PORTABLE_FIXTURE` on the host. No changes to Streamlit
  secrets, runner identities, OAuth or Keychain.
- The combined fiscal diff does not modify either app entry point,
  runtime requirements or systemd units. PostgreSQL DDL in the diff
  is under `deploy/portable_worker/*fixture*.sql` and runs only in
  disposable CI containers; it must never be used as a migration.
  SQLite creation requires explicit invocation with a private spool
  or isolated fixture. Do not deploy an OCI worker, a native binary,
  database DDL, a schedule or a portal connection to release this code.
- The existing AM Pocket startup after authentication already calls
  `asegurar_columnas()` against its configured database. It is
  unchanged by this stack; do not describe the host as having no
  startup SQL at all. For a strict no-write release check, exercise
  the access screen or use a separate authorized staging database for
  the authenticated flow, and do not restart production just to test.
- On the exact release commit verify login and existing manual
  Liquidaciones modes in AM Hub; check that no new export or readiness
  matrix appears with flags off; smoke-test AM Pocket startup and no
  new scheduler actions. If the host is not serving the intended
  revision, report that separately. Roll back the code release if
  necessary; no data/schema cleanup belongs to this release.

## Single-case supervised checks (not performed in this release)

| portal | exact scope to authorize | success evidence | stop |
| --- | --- | --- | --- |
| IVA | one represented taxpayer, month, sequence and already-filed F.2051 transaction; consent for download separate from viewing | same taxpayer/period/sequence and transaction in F.2051 and accepted receipt; separately tie a VEP or payment to its own evidence | preparing or resubmitting a declaration, wrong sequence, ambiguous receipt |
| SIFERE/CM03 | one already-filed monthly declaration, represented taxpayer, month, sequence and transaction; select explicit jurisdictions; download separately approved | filed CM03 and matching official receipt, jurisdiction breakdown reconciled, separate status of any payments; a receipt is not import acceptance | missing jurisdiction, missing corresponding receipt, any write/import action |
| CCMA | already-authorized case only, exact CUIT and Monotributo monthly period, existing VEP; approved delegated session | visible month and components, explicit imputation or not verified; compare existing voucher independently, no downloads in this scope | missing session, scope mismatch, unrelated month or request to create a VEP |

Use the operator's verified role through the normal portal interface;
operator handles login/MFA. Keep documents only in approved private
storage with exact source and retrieval time; audit only states and
hashes. Do not handle a draft until independently authorized; no
presentation, new VEP, reimputation, payments, shared links or sends.

### Offline intake from an already-authorized case

`python -m scripts.fiscal_supervised_intake --private-dir /private/case --detail ddjj.pdf --receipt acuse.pdf`
accepts a local directory mode 0700, with `alcance.json` and documents
mode 0600, owned by the operator. Build the JSON from an already authorized
minimal AM Hub projection; this CLI does not grant access or read AM Hub.
The keys are `client, profile, cuit, card, period, route, reference,
sequence, clients, profiles, cards, reviewed_agenda_revision`.
Copy the exact `agenda_revision` of the selected row after reviewing
the due date and its source. The intake CLI resolves both again; if
the chosen card, period, official date or source changes, it refuses
the order before opening PDF or observation input. The fingerprint
does not grant access or replace separately authorized portal scope.
The route is `[tax, jurisdiction]`
using the existing schedule catalog; use the exact transaction/reference
and explicit sequence (`original`, `rectificativa N`, or `cuota`).
The client is the exact existing account label; the fiscal profile and card
must match by ID. Include the respective minimal rows used by
`preview_existing_scope`: client account/status, profile ID/account/CUIT,
and card ID/account/recurrence/series/status/structured fiscal metadata.
Do not download or export other accounts to feed it.

IVA and ARBA correlate the actual local layouts with the pinned case.
CM03 correlates the printed transaction and jurisdiction totals but
continues to require its own verified official receipt. AGIP and CCMA
do not infer filing or payment from an unsupported layout. The report contains no CUIT, names, amount or receipt
number; document hashes stay private. It never approves a draft, registers
a payment, writes AM Hub, or repeats a declaration.

#### Revisión desde Liquidaciones en la Mac

En una instancia privada de Streamlit que escuche en `127.0.0.1` (sin túnel,
proxy público o configuración productiva), `AMHUB_FISCAL_LOCAL_CASE_DIR`
puede apuntar a un único expediente autorizado fuera del repo. Sin esa
variable el bloque no existe. Preparar el mismo `alcance.json` descrito arriba
y dejar los dos comprobantes como `ddjj.pdf` y `acuse.pdf` en el directorio
privado. No se admite una ruta ingresada por navegador.

Como administración general: **Liquidaciones → Piloto fiscal · simulación →
Revisar expediente archivado en esta Mac**. Si el par y los totales coinciden,
descargar `expediente-iva-revision.zip` en el expediente privado. Contiene
los dos PDF exactos cotejados y `revision-iva.json`, con huellas, corte,
resultado y próximos pasos. El JSON no contiene CUIT, importes ni transacción;
los PDF sí contienen datos: mantener el ZIP privado.
Si la declaración informa saldo a favor se incluye una vista HTML interna,
sin destinatario ni archivo de correo listo para enviar. Para saldo a pagar
no se prepara vista de aviso sin evidencia separada de VEP y pago. Si se
constató un aviso previo no se propone otro. Preparar el ZIP dos veces con
la misma revisión produce los mismos bytes y no crea un borrador ni una
entrada de despacho; no verifica por sí solo los avisos que existan en Zoho.
Esto no autoriza un trámite, VEP, pago o borrador. El alcance viene de la
proyección aprobada de la tarjeta; no consulta AM Hub en vivo.

La pantalla admite solo IVA. Para el primer ensayo con evidencia real en la
pantalla, confirmar y proporcionar la proyección mínima de esa tarjeta
(ID exacto, ficha/CUIT, período, secuencia, transacción y revisión de agenda).
CCMA todavía necesita respaldo distinto para cargo, VEP e imputación. SIFERE
requiere el acuse del mismo identificador además del detalle jurisdiccional.

#### Exportar el alcance de una sola tarjeta IVA

Solo cuando `AMHUB_FISCAL_ONE_CARD_EXPORT=1` y se fijan la cuenta exacta
(`AMHUB_FISCAL_ONE_CARD_CLIENT`) y el período (`AMHUB_FISCAL_ONE_CARD_PERIOD`),
una sesión de administración general puede abrir **Tareas internas →
tarjeta IVA mensual → Exportar
alcance de esta tarjeta IVA**. Cotejar número de transacción y secuencia
del archivo ya presentado, confirmar la coincidencia y descargar
`alcance.json`. Moverlo al directorio privado de la Mac y aplicar modo
`0600` antes de usarlo. El archivo contiene el CUIT: no compartirlo ni
subirlo al repositorio.

Sin `AMHUB_FISCAL_ONE_CARD_PIN`, el bloque solo permite **Resolver tarjeta
IVA única**. No lee la ficha ni muestra CUIT, y no permite descargar. Si
existe exactamente una coincidencia, copiar su huella al ajuste individual
`AMHUB_FISCAL_ONE_CARD_PIN`, fuera de Git. Si no hay coincidencia o hay
más de una, detenerse; no elegir arbitrariamente una fila. La descarga
exige la misma tarjeta y unicidad vigente, y una confirmación nueva si
cambia el alcance, la transacción, el estado o la revisión de agenda.

El backend vuelve a leer solo esa tarjeta y su ficha (columnas permitidas,
cuenta e ID exactos), exige una sola coincidencia y compara la fecha de la
tarjeta con el catálogo legal. Una tarjeta de otra cuenta, fecha distinta,
duplicado o falta de metadatos bloquea la exportación; no se corrige ni se
actualiza el dato en origen. No se emite una autorización. Para una primera
prueba luego de aprobar el diff, habilitar únicamente esta vista de lectura,
exportar el alcance del IVA noviembre ya presentado y cotejar los PDF en
la Mac, con las banderas de operación fiscal apagadas. No necesita
migración ni una credencial de base nueva.

Si el host solo permite declarar variables raíz mediante el editor de
Secrets, no abrirlo desde una sesión asistida: podría exponer credenciales
ajenas al piloto. El operador del host conserva todas las entradas
existentes y agrega únicamente las variables no sensibles de este alcance.
El exportador está inactivo si `AMHUB_FISCAL_ONE_CARD_EXPORT` está ausente
o no vale `1`. Primero: valor `1`, cuenta y período exactos, sin PIN; solo
permite resolver la huella y no lee ficha. Segundo: fijar solo esa huella.
Quitar las variables o devolver el interruptor a `0` revierte la vista.
El release actual no ofrece una alternativa de sesión para esa resolución
sin configurar esos parámetros. Mantener apagada la ejecución fiscal.

Para la prueba autorizada, sin cambiar ninguna otra entrada del host:

1. Agregar `AMHUB_FISCAL_ONE_CARD_EXPORT="1"`,
   `AMHUB_FISCAL_ONE_CARD_CLIENT="<cuenta autorizada>"` (rótulo exacto visible)
   y `AMHUB_FISCAL_ONE_CARD_PERIOD="<AAAA-MM>"`. No establecer el PIN aún.
2. En la tarjeta IVA, obtener la huella única. Si el sistema no la resuelve,
   detenerse: no elegir otro registro ni cambiar la fecha de la tarjeta.
3. Agregar solo `AMHUB_FISCAL_ONE_CARD_PIN` con esa huella, descargar el
   alcance privado y cotejar el expediente en la Mac. Deshabilitar la vista
   (`AMHUB_FISCAL_ONE_CARD_EXPORT="0"`) y retirar los valores del piloto.

### AGIP, CCMA and anticipos: supervised correlation

### Control fresco antes del despacho (ensayo aislado)

La cola verifica de nuevo ID, revisión de tarjeta y obligación en el mismo
bloqueo SQLite con el que reclama el trabajo. La aprobación debe ligar esa
tarjeta y revisión al contenido exacto y revisión de agenda, estar vigente
y no revocada. Una tarjeta cerrada, datos ausentes o un cambio impiden
reclamar el trabajo. Un reclamo previo no habilita una nueva escritura.
Esta ruta acepta únicamente datos y buzón ficticios. Las tablas de estado
vigente las crea el ensayo, no la aplicación ni una migración de producción.

El registro transaccional de aprobación PostgreSQL del worker ya valida su
propia revisión y agenda, pero no consulta la tarjeta AM Hub. Para llevar
este control a operación real hace falta una vía autorizada y mínima que
pueda consultar esa tarjeta y su aprobación y reclamar en una sola
transacción del servidor. No usar el archivo exportado como fuente vigente.

En PostgreSQL aislado, `current_card_fixture.sql` agrega esa comprobación
al registro de prueba existente. `execute(..., fixture_registry=True,
current_card=(id,revision))` valida filas demo de tarjeta/aprobación,
bloquea ambas antes de tomar la obligación y reclama en la misma transacción
que anota el intento en el diario. Una revocación que gana el bloqueo se
observa antes del claim. Si el claim gana y se confirma, una revocación
posterior no puede deshacer un efecto externo ya iniciado. Un segundo
ejecutor no emite otro POST ni consulta el borrador tras fallar el control.
Repro local: `python -m tests.review_pg_current_card_fixture /ruta/al/socket`,
solo PostgreSQL desechable por socket privado modo 0700, puerto 55441,
rol sintético `fixture_owner`, sin TCP. No aplicar este SQL a producción.

- AGIP: the [historical official model](https://www.agip.gob.ar/filemanager/source/Grandes%20contribuyentes/Instructivo%20e-SICOL.pdf#page=30)
  gives F.5220, IIBB 5100, CUIT, month and transaction. Match only
  that narrow layout. Its sample does not identify sequence;
  compare the original/rectificativa in the current read-only
  presented-declarations view before treating it as accepted.
  A barcode or VEP is not proof of payment.
- Autónomos and Monotributo: use [CCMA](https://serviciosweb.arca.gob.ar/genericos/guiasPasoPaso/VerGuia.aspx?id=100).
  Ganancias anticipos: use [Sistema de Cuentas Tributarias](https://www.arca.gob.ar/cuentasTributarias/funcionamiento/)
  and preserve the numbered advance. Keep statutory due date,
  observation date and voucher expiration separate.
- For an already-authorized local capture, supply `--observation` with
  private `observacion.json` (no PDF inputs). Record independently the
  source, taxpayer/tax/month, existing reference, legal due date,
  observation date, source SHA-256, balance kind and amount, installment
  if SCT, and optional separate VEP and payment records. The CLI treats
  the file as a human transcript, not an official download or API response.
  For a payment, verify taxpayer/tax/month/advance again in the imputation
  view, record a separate movement ID/amount/hash and observed state.
  A partial imputation may coexist with outstanding debt. A zero balance,
  credit or VEP does not set payment. Do not call this an unattended check.

- A provider receipt already downloaded locally can be reviewed separately
  with `--external-receipt <image.png>` and a private
  `recibo-externo.json` containing the expected existing-VEP amount
  and the transcribed provider, period, VEP reference, amount, date and
  file SHA-256. A matching Mercado Pago PNG means external evidence
  matches the VEP; do not reissue or authorize another notice. Only
  an independent scoped CCMA observation can support fiscal imputation.
  This is not OCR, an authenticity guarantee or a payment-provider API.

### Review-only agenda for approved pending cards

`python -m scripts.fiscal_supervised_agenda --projection /private/agenda.json --at 2026-12-22T18:00:00-03:00`
takes a private, minimal projection `clients, profiles, cards, enrolled`.
Each enrollment specifies `client, profile, cuit, card_ids` explicitly.
One card cannot be enrolled twice. The catalog supplies the statutory
date and its source; missing or contradictory scope/calendar information
is reported as blocked, not inferred. The report is private because
it contains card IDs. It never opens a scheduler, sleeps, queries a
database or writes one. `planned_run`, `execution`, `portal`,
`filing_receipt`, `vep`, `payment` and `draft` are independent columns:
a due date or an overdue task is not a scheduled or executed job.
The existing read-only scheduler still preflights IVA only, defaults
to disabled, and never completes a portal/draft from this report.

Use `--dossier-as-of YYYY-MM-DD` on supervised intake to combine
the supported, separately verified observations for one card. The
cutoff does not prevent retrieving an overdue receipt. For a notice
already checked privately in Sent, `--confirmed-notice` requires
`aviso.json` with the same period, reference and agenda_revision,
`folder: "Sent"`, and source hash; it does not connect to the
mailbox. External receipt or sent evidence blocks duplicate preparation.
The admin UI sample (`AMHUB_FISCAL_CASE_PREVIEW=1` on a test instance
only) uses no real card data. The local dossier never authorizes writes.

Archive validation: reviewed names and paths in the corrected local
`Documents/AM - Liquidaciones` folder. Four PDFs were present;
none was clearly attributable to AGIP, CCMA or SCT anticipo by
name or folder, so no unmatched PDFs were opened. No real sample
could be confirmed there. Current validated inputs remain the
official historical model and synthetic equivalents. Real acceptance
requires an archived current AGIP receipt plus exact sequence, a
CCMA extract with explicit CUIT/month and separately imputed movement
if available, and SCT detail with tax/year/advance number and movement
reference. A PDF VEP by itself does not satisfy those requirements.
