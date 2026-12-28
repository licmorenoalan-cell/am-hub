# Ordinary CM Art. 2 effective-coefficient decision review

Official references, verified 28/12/2026:
- [COMARB RG CA 10/2019, arts. 1–4](https://www.ca.gob.ar/comarb-generales/download/226-2019/3993-rg-10-aplicacion-articulo-5-del-convenio-multilateral).
- [SIFERE WEB DDJJ FAQ, adjustment under RG 10/2019](https://www.ca.gob.ar/preguntas-frecuentes/sistemas/sifere/sifere-web-ddjj/como-se-efectua-el-ajuste-de-la-base-imponible-en-relacion-a-lo-declarado-en-los-anticipos-de-enero-febrero-y-marzo-con-motivo-del-uso-de-los-nuevos-coeficientes-unificados-generados-a-traves-de-la-ddjj-anual-aplicacion-rg-10-2019).
- [COMARB SIFERE FAQs, Article 14/new jurisdictions](https://www.ca.gob.ar/preguntas-frecuentes/sistemas/sifere/sifere-web-ddjj).

Ordinary Art. 2 uses the basis under Article 5 (last balance closed in the
previous calendar year, or previous calendar-year income and expenses when
there is no commercial balance). If the information is actually available
at presentation of the first advance, use the new determined coefficient
from January. Only when unavailable at that presentation does the previous
year's coefficient continue for January/March inclusive; in April the new
coefficient applies, with the first-quarter base differences entered in the
separate adjustment field for each activity/jurisdiction. These can be
positive or negative. The April base is April only; the fallback catch-up
does not require reopening or rectifying the first three advances.
New jurisdictions and first Art. 2 after Art. 14 have separate provisory
rules in arts. 3–4 and are explicitly outside this helper. Do not assume an
ordinary unchanged Art. 2 regime or carry the historical Art.14 zero coefficient.

The effective **fiscal month/year** governs; December 2026 filed in January
2027 remains fiscal year 2026. Annual CM05 due date or actual monthly filing
calendar month cannot switch the coefficient. Prior accepted CM05 exercise
(summary of year Y-2 vs new unified coefficient applicable Y-1) and the
new Art.5 determination based on year Y-1 for application Y are distinct
source roles. Never use the annual summary's old coefficient as the new
determination. A current new determination may exist *before* its annual
CM05 is filed; the law does not require pretending the new CM05 is already
accepted. If supplied, any accepted CM05 must have its exact latest sequence.
Both tables, when supplied, require exact four-decimal rows for the ordinary
unchanged jurisdiction roster and sum 1.0000; same numeric coefficients can
legitimately recur but source roles/evidence must not be interchangeable.

## Local pure helper

`review_effective_coefficient(scope, prior, new, first, as_of=..., april_adjustments=...)`
accepts an externally independently reviewed one-owner exact case, never
authenticates a taxpayer or obtains portal evidence. No private records are
built into code/tests. Fields and exact roles are in the synthetic tests.
Caller-supplied as_of is the documented operator cutoff, not a trusted clock.
The period must be closed at that cutoff, and scope reviewed that day.
Scope must explicitly establish ordinary Art.2, unique unchanged jurisdiction
and activity roster, with reviewed scope pin. Distinct source records and
acceptance evidence references are required; no reference is inferred.

- Prior table is the exact accepted latest CM05's newly determined unified
  coefficient for year Y-1, with prior exercise Y-2. New determination for Y
  is a separate reviewed table for exercise Y-1. Both exact year bindings
  and owner/scope pins are required; no dates derived from CM05 due date.
- First advance review must identify fiscal January Y, actual availability
  of the required information then, observed date and evidence, plus the exact role and evidence pin of the actually applied basis (proposed basis only in conditional January). Accepted
  latest sequence required for historical use. A not-yet-presented January
  reviewed on the proposed date can return only **conditional** candidate;
  no accepted history is manufactured. Missing or ambiguous availability
  HOLD rather than assume unavailable.
- First advance available: new basis determined no later than that observed
  date, no fallback April catch-up claim. Unavailable: Jan–Mar previous
  coefficient candidate; new determination may be absent until April;
  if supplied its date must be later (same-day ambiguity is held).
- Starting April in fallback branch: independent reviewed signed cents
  adjustment schedule complete for every exact jurisdiction/activity,
  explicit zero where appropriate, original accepted latest Jan–Mar exact
  scope/period, prior-coefficient role and exact prior basis evidence pin on each advance. The April adjustment package links both exact old/new table pins. January record must match
  first advance. A current April reviewed proposal may omit April acceptance;
  subsequent months require accepted latest April evidence. Adjustments
  remain separate from April base. The helper does **not** compute the
  differences, rates or tax, and does not certify signed values, issuer
  acceptance or source authenticity by hash alone.

Result returns aggregate decision role, counts and holds only: no CUIT,
reference, actual coefficient values, amounts, or active coefficient write.
All calculation, legal application, import, filing, VEP, mail, storage and
payment flags remain false/HOLD. No integration, no network, no scheduler.
Controller must independently validate source provenance, scope, sequence,
availability and schedule; this helper cannot replace that review or
apply a coefficient to a real declaration.
