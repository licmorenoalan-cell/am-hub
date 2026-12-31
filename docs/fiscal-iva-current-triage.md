# Current IVA documentary triage (offline, no determination)

A read-only companion to `review_typed_technical`, using its exact scoped,
closed-period capture and recurrence packet. Does not alter existing preparation
or import code. The bridge must rerun the technical reader and its original
evidence validation; caller-provided results are not accepted.

* Request format `AMHUB-IVA-CURRENT-TRIAGE-1` binds exact SHA256 of the
  technical request, acquisition capture and recurrence packet.
* Each current retention/perception item in that capture must be complete,
  with the original XLSX accepted by the **existing observed layout** parser.
  Its review JSON (`AMHUB-IVA-CURRENT-DEDUCTION-QUERY-1`) binds the selected
  owner, period, observation date and scope hash, role, file digest,
  exact-filter coverage, count and separately pinned query evidence. These
  are operator-reviewed claims: the XLSX omits the owner; the query evidence
  is not automatically authenticated or parsed.
* Five consecutive prior accepted original pairs, signed applied exports
  and independent perception exports must satisfy the existing prior-history
  gate. A current candidate is flagged for canonical certificate/document
  collisions and signed payload similarities (including undated). Canonical
  numeric-shaped aliases only identify possible collisions; do not merge,
  drop or adjudicate. Different certificates on one document are not assumed
  to be duplicates. Historical perception certificate/tax fields are absent
  in the applied CSV; an independent source is not substitution proof. No
  no-hit row is automatically cleared: earlier/outside history, legal use
  window, reversal linkage, and all other source coverage remain unresolved.
* Current balance and uses evidence must be independently pinned in a
  `AMHUB-IVA-CURRENT-SCT-QUERY-1` scope manifest, with IVA 30 and est. 0,
  exact dates, origin through previous period and uses query through the
  observation date. The origin query must at least span all five prior months;
  this **does not prove complete historical origins**. Coverage values are
  complete_reviewed, partial or no_rows_observed. They describe the reported
  query, not monetary availability or zero. The documents are not parsed as
  an unobserved official layout and user-entered balances are rejected.
* A missing or partial R/P source, a no-row observation **without the original
  export**, unsupported layout, or missing current SCT query holds the packet.
  Only in the current typed V2 route, an independently acquired original
  workbook with the exact existing ordinary R/P header and **one physical
  header row**, no data rows, plus the exact scoped and separate reviewed query
  proof can pass documentary triage as an empty inventory. It must use the
  explicit review coverage `complete_exact_filter_empty_export_reviewed`
  and integer `row_count: 0` (see below). This is a row count, not an
  eligible deduction amount. A missing file, blank worksheet, different
  header, hidden/extra row or partial/contradictory review cannot pass.
  Historical replay and applied-history validators still require nonempty
  observed inputs; the new reader does not invent a historic empty layout.
  ARCA ordinary observed R/P layouts only;
  customs and other regimes, delayed deduction windows or prior-use beyond
  this inventory are not handled.
* Output reports aggregate signed **observed documentary amounts** only, not
  eligible deductions. Reported prior filing technical/free are separate from
  current availability, which remains null. No adjusted/remaining balance,
  deduction eligibility, tax determination, payable, VEP, import, draft,
  payment, writer permission, storage, live query or filing is produced.

This is a new private in-memory API; no production wiring, schema, flag or
credentials. December 2026 is not closed at development time. Tests are
synthetic; historic accepted files are not an unfiled current source.


## Caso documental vacío en el período actual

Conservar el XLSX original de la consulta: una hoja visible `Hoja1`, las
12 columnas del encabezado ya implementado `HEADER`, dimensión exacta
`A1:L1` y ningún otro renglón físico. No crear un Excel de encabezados
a mano si el portal no ofrece descarga. Esta opción **no demuestra que
el portal entregue esta forma**: solo acepta el original si efectivamente
existe y sus bytes coinciden con el formato estricto. Mantener el expediente
y sus referencias privadas, sin compartir sus hashes ni valores.

En captura V2 (o selección por nombres), marcar el archivo de ese rol
`coverage: "complete"` con su referencia a XLSX y al JSON de revisión
existente. La revisión JSON usa el mismo formato `AMHUB-IVA-CURRENT-DEDUCTION-QUERY-1`
y contiene solo estos campos (esquema ilustrativo, no datos):

```json
{
  "format": "AMHUB-IVA-CURRENT-DEDUCTION-QUERY-1",
  "scope": {
    "owner": "<titular exacto>",
    "period": "<AAAA-MM exacto>",
    "observed_on": "<fecha argentina vigente>",
    "scope_sha256": "<huella del alcance aprobado>"
  },
  "role": "source_ret",
  "coverage": "complete_exact_filter_empty_export_reviewed",
  "file_sha256": "<huella exacta del XLSX original>",
  "query_evidence": {"name": "consulta-original.ext", "sha256": "<huella exacta>"},
  "row_count": 0
}
```

Para percepciones se utiliza `source_perc` con su consulta original
independiente. No reutilizar el archivo, evidencia ni revisión de otro rol,
período o contribuyente; si son indistinguibles por huella quedan HOLD.
Las consultas con filas siguen usando `complete_exact_filter_reviewed`
y conteo positivo. Las observaciones sin archivo son `no_rows_observed`
y **no** transitan por esta excepción.

Cuando todos los demás requisitos de triaje estén presentes, el resumen
muestra cero **filas**, no importe cero. El campo de importes documentales
de ese origen permanece nulo y el informe no verifica titularidad externa,
computabilidad, disponibilidad, usos anteriores, otras fuentes ni
autorización de liquidación o presentación.


## Revisión de las consultas al ingresar los originales

Antes de contar con el historial de los cinco meses, el intake V2 puede
validar las consultas **ya capturadas** y estructuradas de cada rol R/P
(no solo exportaciones sin filas), y de SCT saldos por origen y usos.
Verifica el alcance, fecha, período, tipo de consulta y prueba separada
pinneada mediante el mismo lector del triaje; reserva las huellas de todas
esas pruebas para que no puedan reutilizarse como hechos de comprobantes,
recurrencia, otras consultas, historial u otras evidencias. No se obtienen
datos adicionales ni se altera el flujo de presentación. Un documento
histórico no estructurado continúa como inventario o referencia
documental, **no** como consulta exacta revisada.

Si la evidencia estructurada ya aportada es inválida, el intake la bloquea
en `deduction_sources` o `current_balances`, antes del candidato técnico;
si cambió durante la lectura se retiene en la revisión de evidencia.
Si una prueba se reutiliza en recurrencia, se retiene el candidato aunque
historial falte. No se reconstruye un original faltante o incorrecto.
La ausencia de un rol sigue siendo ausencia (no cero); si el documento
existente solo describe cobertura parcial, no adquiere cobertura completa.

El resumen de una tarjeta añade `current_sct_documentary_query_coverage`
si ambas consultas estructuradas existen y sus referencias concilian, aunque
falte el historial. Los valores por rol describen **solo** la cobertura
revisada: `complete_reviewed`, `partial`, `no_rows_observed`.
El triaje final conserva su propia revisión de estos originales, colisiones
e historial; no se adelanta por esta señal. Tanto el preflight como el
triaje siguen HOLD, sin leer importes de SCT no implementados, acreditar
saldos, usos anteriores ni verificar disponibilidad o habilitar acciones.
