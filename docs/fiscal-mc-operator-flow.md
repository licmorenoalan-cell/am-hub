# Contrato de adquisición supervisada de Mis Comprobantes

This is the first deterministic visible-operator workflow for the observed
Mis Comprobantes v2.2.7 interface. It is **not** a live browser integration,
scheduler, authentication mechanism or automatic tax calculator. Python
has no supported CUA browser transport embedded in this repository. The
existing FixtureBrowser is intentionally fictitious and cannot be used
against ARCA. Do not substitute Playwright, cookie/session extraction,
network interception, guessed URLs or a direct download endpoint.

Once a trusted operator has a **real, independently authorized CUA** browser
surface with exact authenticated/represented owner, exact private
`alcance-preliquidacion.json` and distinct active read and native Excel
download authorizations, initialize `SupervisedMC` with the private folders,
scope SHA256 and approved window observations. The only admitted surface is
`CUA_OPERATOR_VISIBLE`; this label is an operator declaration, **not proof
of authentication or authorization**. The calling operator must actually
verify and honor the authorization independently. No login, password,
CAPTCHA, MFA or delegation alteration is an action of this contract.

The supported period is the immediately previous closed calendar month
in ART (the actually observed **Mes Pasado** date-picker option).
For each independently observed screen, provide the actual values, visible
control counts (exactly one), exact stable tab identity, official HTTPS
Mis Comprobantes origin, version, authenticated/represented owner and
zoned observation time. No hidden DOM fields or cookies. Do not fabricate
missing observations. If source version, UI or authorized period differs,
hold for independent commissioning. All date and owner observations
must be verified again on the result screen, including the absence of
extra filters and the availability "hasta el día de ayer inclusive".

- `menu`: exact `#btnEmitidos` or `#btnRecibidos` for current direction.
- `filters`: exact `#fechaEmision`, `#cuitConsultada`, `#buscarComprobantes`;
  verify Emisor/Receptor exact CUIT. If range differs, open date picker;
  choose a uniquely visible **Mes Pasado** option, reobserve and verify.
- `results`: exact `#tabResultados`, `#tablaDataTables_wrapper`,
  `#tablaDataTables`; verify applied range/owner and parse total,
  not the number of rows on the visible page. Require a single visible
  enabled **Excel** button. The returned action denotes that button
  by exact accessible label, not a generated URL.
- `download`: after the supported native Excel click, observe the actual
  native browser download event and event time, then completed original
  .xlsx basename, physical byte size, SHA256 of the private original and
  completion time. A supported CUA download may return a null driver path;
  in that case the operator must independently observe the newly completed
  actual local file after the event and verify original name/size/hash.
  Do not guess filenames or reuse a pre-existing Downloads file. Preserve
  original bytes; transfer only to the private source folder without
  changing format. No reformat/reconstruction. CSV/PDF are not
  this acquisition path. Missing or blocked downloads (including
  ERR_BLOCKED_BY_CLIENT), login/MFA/CAPTCHA, invalid scope or ambiguous
  controls stop immediately, no replay or workaround.
- After the first verified file, reobserve the official visible menu to
  begin the other direction; no guessed back URL. If not accessible,
  hold. A second separately observed original must be physically valid
  and have a distinct name and hash. Zero without a native valid workbook
  is not zero documentary inventory.

The next action is a typed instruction only; the operator executes
it through the supported CUA interface after checking authorization.
Then supply the next actual observation. There is no automatic caller
or live browser claim. The original bytes must be supplied via the
existing private local receiver, directory 0700, files 0600. When both
directions are complete, `finish` creates the existing supervised handoff
in memory and calls `fiscal_capture_mc_handoff.receive`, now additionally
pinning each original to the verified browser-download SHA. It validates
both actual native XLSX structures, ownership, rows, scope and observed
query, rechecks original pins and only retains a private bundle if
explicitly requested. No reports are published. The existing HOLD
fiscal gates remain false; matched documentary inventory does not prove
source completeness, eligibility, no presentation, deductions, payment,
or live authority.

Tests use only local constructed workbooks and synthetic actual-shape
observations, no mock claimed as a real browser driver. Real commissioning
still requires a genuine authorized exact scope and successful native
Excel acquisition from the supported operator surface for both directions,
then independent reconciliation before any fiscal operation. Prior actual
Matías/Red downloads substantiate file shape and observed UI controls,
not live success of this new adapter, and must not be replayed as new
captures. The actual observed CSV block is not resolved by this contract.

## Ejecutar el supervisor sin conectar un navegador por detrás

The line-oriented console makes this contract usable by an externally
authorized CUA operator: run it in a private local process and supply one
JSON object per line through stdin (not command-line arguments):

    python -B -m scripts.fiscal_mc_operator_console --private-case-dir /ruta/privada/caso --source-dir /ruta/privada/originales

First line: exact `scope_pin`, `approved_windows`, `operator_role`, `surface`.
Subsequent lines: `{"observation": {...}}` with actual screen observations
corresponding to the next step. After both originals, send
`{"finish": true, "retain": false}` (or true only when private retention
was separately authorized). Output lines contain only allowlisted next
action and aggregate status, not raw inputs. EOF/invalid input or any
blocked step ends HOLD. The console never asks for credentials and cannot
click by itself; it has no capability to claim a supported CUA session
exists merely because the input label says so.
