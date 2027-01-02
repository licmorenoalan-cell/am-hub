# Preparar tarjetas del mes cerrado

Independent from the normal completion-based recurrence. In the existing
administrative Liquidaciones menu, the new preview shows only the explicit
monthly routes of the month immediately preceding the last closed month in ART.
For example, on January 1 December is the last closed month. It does not close
November and does not create February or an ongoing January obligation.

The preview compares the entire inventory (including closed rows) against
the active client, unique fiscal profile/CUIT, exact route and period, series
and occurrence; holds unknown fiscal identities/aliases, duplicates and
contradictory dates. Existing exact successors are not reproduced. The official
catalog, not previous stored date arithmetic, determines the deadline. Missing
or ambiguous catalog dates are a hold. Old cards are not proof of a filing.
Unstructured cards are not separately counted as missing monthly obligations.

The optional additive writer is OFF unless
`AMHUB_FISCAL_MONTH_ROLLOVER=1` is deliberately configured (this change does
not enable it). It requires the existing authenticated active general admin
session and an explicit per-card confirmation of a server-computed preview.
It re-reads and verifies the revision in a single PostgreSQL transaction and
inserts exactly one Pending successor with the existing recurrence constructor.
It never updates an old row, applies money/taxes, starts an external service,
creates a VEP, or submits an external form. No scheduler or external API
is added. It locks all three inventory tables in EXCLUSIVE mode briefly to
serialize against legacy SELECT FOR UPDATE completion and administrative
onboarding; lock timeout/deadlock fails closed, with no silent write retry.
There is no schema change; normal completion is unchanged and skips a successor
that has already been created through the independent administrative flow.

Authorization and initial deployment of this code are distinct from enabling
the new writer and creating actual rows. The first live use is preview-only.

### Vocabulario de jurisdicción local

La comparación explícita de régimen de la ficha comparte el mismo catálogo de
etiquetas que la Agenda de preparación y el cotejo documental de cobertura:
`Local` con `CABA` o `AGIP - CABA`, y `Local` con `BUENOS AIRES` o
`ARBA - Buenos Aires`. No se infieren otras jurisdicciones, sedes de Convenio,
régimen ni inscripciones; las etiquetas incompletas, contradictorias,
desconocidas o ausentes siguen bloqueadas. No se reescriben fichas, ni se
habilita la creación automática. La vista usa el valor realmente almacenado
en su revisión/CAS. El alta de una nueva inscripción conserva su propia
revisión y controles.
