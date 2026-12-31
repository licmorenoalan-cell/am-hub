# IVA December readiness rehearsal — fixture-only bridge

This isolated synthetic component exercises the currently disconnected
acquisition/preparation and calculation-preview paths together. It is not
an IVA calculation provider for real customers. No production entry point
or writer is enabled. It deliberately accepts only the existing
`ReviewedScope` / `ReviewedInput` **DEMO and 00-prefixed** fixture contract,
a closed period and a matching private prefiling projection, exact card and
agenda revisions and exact reviewed source hashes. The normal preparation
reader's real scope validator remains unchanged; the test harness uses its
existing fixture-only substitution, not a runtime bypass.

The rehearsal:

1. Uses the actual preparation runner on synthetic original-shaped native
   Mis Comprobantes ZIPs and reviewed native PDF facts, independent standing
   treatment criteria, and an explicit purchase-source policy. Requires a
   complete inventory, no classification/document exceptions, and the
   satisfied official-only or compared-only gate. The preparation itself
   remains provisional and unverified for legal eligibility.
2. Rereads the native inventory using its original pinned bytes and compares
   every row with the independent fixed-width fixture inputs by side, date,
   document type, point, number, counterparty and **each rate's net and VAT**.
   Candidate credit/debit must equal the native reported VAT for the narrow
   ordinary full-credit subset. There is no conversion of original exports
   into supposedly independent official TXT files; the test supplies those
   independently and explicitly. Equal aggregate totals, a changed source
   after preparation, unsupported treatments, FX, non-credit purchases,
   exento/no gravado, other taxes or missing lines do not pass this bridge.
3. Uses the existing synthetic operator preview and six source inputs,
   independent reviewed controls including deduction and carry/use proofs.
   The output is a synthetic aggregate audit packet with content hashes,
   never the underlying documents, rows, identities or addresses. It does
   not attest official origin or current eligibility, and all execution
   flags remain false.
4. Retains the draft handoff as HOLD. A future supervised operational
   handoff requires the actual filed original DDJJ and matching accepted
   receipt, independent current balance/payment state, a verified current
   voucher if payable, explicit recipient/mailbox and exact attachments
   review, and independent draft/sent readback. None of these facts can be
   inferred from an arithmetic preview. No duplicate-proof guarantee or
   sender authorization is created by the audit packet.

Run the synthetic tests:

```sh
python -m pytest -q tests/test_fiscal_iva_readiness_rehearsal.py
```

The result is a December ordinary IVA **rehearsal**. It does not prove anyone's
December sources are complete or support CM Article 14 or independently
provincial allocation. The actual Article 14 route requires explicit current
regime/activities and directly attributable jurisdiction-specific income,
rates, deductions and independent balances before any real calculation;
do not reuse previous zero coefficients or reports. A real IVA run requires
a restricted acquisition and current-scope provider, independently reviewed
deduction eligibility/uses and balance inputs, a supported original-source
layout, current treatment coverage and an independently reviewed production
bridge. Nothing here changes those gates.

## Ensayo integrado del flujo vigente V2 (una tarjeta)

La versión actual del piloto dispone además de un recorrido **sintético
independiente** que encadena la selección privada de nombres, la captura
tipificada V2, el lector real de una tarjeta, la recurrencia y candidato
técnico, las consultas documentales de deducciones/saldos y el estimador
existente de insumos independientes en un solo ensayo. No requiere crear
índices extra, convertir XLSX a TXT, transcribir montos desde un informe
documental o ejecutar una presentación.

```sh
python -m pytest -q tests/test_fiscal_iva_typed_one_card_preview_rehearsal.py
```

El ensayo ejerce exactamente `review_one_card` desde su módulo operador,
con las mismas validaciones y selección por nombres, no un sustituto
simplificado. La proyección sintética se limita al mismo contrato
`ReviewedScope` / `ReviewedInput` DEMO/00 del ensayo anterior, y el
harness de prueba contiene la sustitución habitual de alcance ficticio;
**no se cambia el verificador real ni su entrada productiva cerrada**.
La puerta revisada de no presentación se verifica antes de leer fuentes
optativas y no se abre un expediente ya presentado o incierto para
prepararlo de nuevo.

El subconjunto de este ensayo es deliberadamente estrecho:

- Titular ficticio, período cerrado y política explícita de solo fuentes
  oficiales. Se ejecutan recorridos XLSX del candidato técnico (sin crear
  CSV/ZIP intermedio), recurrencia exacta con crédito potencial en compras
  ordinarias ARS A y todos los controles del expediente presente.
- Cinco períodos históricos ficticios y documentos de consulta de saldos/usos
  de prueba permiten alcanzar el triaje actual; la consulta de origen debe
  tener cobertura documental completa, y la de usos completa o explícitamente
  sin filas observadas, nunca parcial. Ambas exportaciones actuales
  ordinarias R/P son originales **sintéticos con encabezado físico exacto**
  y revisiones de consulta independientes con cero filas. No se generaliza
  esa ausencia a deducciones de un caso auténtico.
- El estimador recibe, por separado, los seis archivos fijos de prueba y
  controles de montos, deducciones, arrastres/usos y ajustes revisados
  sintéticamente. El código no los genera desde el XLSX, no fija deducciones
  en cero a partir de la observación documental ni calcula disponibilidad
  desde una DDJJ histórica. Se requiere concordancia de identidad de cada
  comprobante, neto/IVA de cada alícuota, tratamiento candidato e inventario
  completo, no solo de importes agregados. La vista de cálculo continúa
  limitada al estimador de prueba.
- Casos ejecutables: factura ordinaria con crédito, factura ordinaria con
  resultado ficticio a pagar, una consulta nativa sin ventas con una fila
  física final vacía y compras no vacías, y un período sin comprobantes ni R/P actuales
  (el saldo anterior **independientemente aportado** no desaparece por estar
  vacío el período). Los números de este ensayo son de ejemplo ficticio,
  nunca saldos de clientes. La huella y el resumen agregado identifican
  únicamente la comprobación de ensayo.
- Evidencias faltantes o alteradas, observación previa presentada/incierta,
  identidad de factura distinta pese a tener igual total, deducción
  independiente contradictoria, saldo inválido o incompleto, ausencia de uno de
  los originales R/P (cada rol por separado, incluso con observación visible
  sin filas y controles sintéticos en cero), y modificación en la etapa
  final bloquean la cadena. Se vuelven a cotejar los archivos seleccionados
  y las referencias exactas después de repetir el lector real; un resumen
  agregado idéntico por sí solo no puede sustituir los bytes originales.

**Salida:** el resultado de ensayo es
`typed_fixture_chain_matched_no_fiscal_authority` con `calculation:HOLD`,
todos los permisos de operación falsos, y totales agregados solo dentro
del paquete de auditoría sintético. No expone documentos, CUIT, nombres,
rutas ni destinatarios. El puente real de cálculo continúa bloqueado.

Al cierre de diciembre sigue siendo necesario obtener el alcance real y
fuentes oficiales autorizados, verificar la observación vigente de no
presentación, recuperar los originales y tratamientos aplicables, revisar
crédito computable, alcance/uso de deducciones y disponibilidad/correcciones
de saldos independientes y ejecutar una validación operativa restringida
del lector real. Luego, con autorización y evidencia separadas, se requiere
el par oficial presentado/aceptado y los controles de pago/VEP y del aviso.
El ensayo no abre un portal, no sustituye esas fuentes y no habilita
escritura, presentación, pago, cierre de tarjeta o correo.


## Qué falta al proveedor real (cierre sin ventas)

El caso mixto de cero ventas con compras demuestra el recorrido de cálculo
independiente **de prueba**, no ausencia de movimiento, deducciones legales
ni disponibilidad. Ambos caminos existentes pasan por el mismo comparador
por comprobante; no se introduce otro calculador ni se fabrican archivos
de importación desde un XLSX. El estimador de prueba exige seis archivos
independientes, totales de control y todos los campos de saldos/usos.

Para desbloquear el proveedor real sin aceptar una mera declaración manual:

1. Alcance real vigente, rol, permiso de consulta separado, cuenta/perfil
   y tarjeta únicos; observación actual genuina de no presentación y período
   cerrado. El JSON de alcance local de V2 no es una credencial ni un permiso
   de ejecución. Debe existir una lectura restringida y revalidada en servidor.
2. Conservación de originales de ambos caminos y comprobación realmente
   independiente de su procedencia y cobertura. Actualmente el inventario
   V2 es un resultado documental revisado; no existe lector para adquirir y
   verificar los seis insumos independientes exactos del estimador real, o
   una fuente alternativa de igual detalle con layout observado y validado.
3. Evidencia del crédito computable por renglón y control independiente de
   totales, incluidos NC/ND y tratamientos excluidos: el crédito potencial
   V2 no puede pasar a crédito computable sin prueba. Para deducciones,
   inventario original exacto de R/P, cobertura, elegibilidad, uso previo
   y no duplicación; una consulta visible sin filas no prueba cero.
4. Evidencia monetaria independiente de SCT, con layout oficial observado:
   saldo técnico anterior aplicable, saldo libre bruto anterior, saldo libre
   ya utilizado, ajustes positivos y negativos de débito y crédito, pagos a
   cuenta y restituciones, con desglose de movimientos y no solapamiento.
   El triaje actual solo coteja alcance y cobertura de las consultas de
   saldos/usos; no interpreta los importes de estos layouts. No se obtiene
   la disponibilidad actual de una DDJJ histórica o de una ausencia de filas.

Hasta contar con esos contratos y sus originales, el entrypoint
`preview_operator_calculation` continúa HOLD. Los campos de prueba
independientemente estipulados no son un esquema de captura oficial ni pueden
rellenarse con valores por defecto. El circuito local de una tarjeta puede
avanzar únicamente hasta la clasificación/triage documental descritos en el
[checklist de cierre](fiscal-iva-zero-sales-closeout.md), manteniendo todos
los bloqueos fiscales.

## Inventario positivo R/P independiente (solo fixture)

El mismo ensayo `rehearse_typed_one_card_preview_fixture` acepta una opción
**exclusivamente DEMO/00**, `positive_deduction_review`, para comprobar un
inventario ordinario positivo de retenciones y percepciones. Es un modo de
cotejo, **no** una extensión del estimador, y permanece HOLD. El operador
real no puede invocarlo mediante un expediente real ni rellenar dicha
revisión a partir del listado nativo. La prueba sintética proporciona tres
insumos distintos, preparados fuera del algoritmo:

- dos exportaciones R/P originales-shaped, con sus consultas exactas
  revisadas, más la cadena de una tarjeta cerrada y cinco períodos
  históricos de prueba;
- una revisión independiente **ficticia** con identidad exacta de cada
  certificado, agente, tributo, régimen, fecha, comprobante, tipo e importe
  positivo; está vinculada al mismo alcance DEMO y a la huella de revisión
  independiente de deducciones del contrato de prueba;
- los CSV independientes de prueba, y sus controles de montos. No se
  construye un CSV a partir de filas nativas. La revisión ficticia estipula
  explícitamente para ese ensayo la relación del documento de origen con
  el número del comprobante del inventario fijo. No establece una regla
  general de conversión de numeración entre layouts. El CSV de percepción
  no tiene certificado: la identidad completa se compara contra la
  revisión separada, nunca se inventa del CSV.

La coincidencia exige inventario completo de ambos roles, consulta actual
exacta y original, ausencia de colisiones potenciales con el historial
revisado y de duplicados o reversión. Los números de comprobante y
certificado se comparan como cadenas exactas, no como alias numéricos;
se rechaza además que una misma referencia numérica se repita en el
subconjunto de prueba. Se coteja el vínculo con una factura del inventario
independiente y nativo, y se revalidan los archivos/pines al terminar.
Una ausencia de coincidencias históricas **no** acredita no utilización
legal; no se modifica el triaje real.

El resultado positivo de este ensayo es
`typed_fixture_positive_deduction_inventory_matched_no_fiscal_authority`,
con recuentos agregados, sin montos, saldo, importes a pagar, créditos,
archivo de auditoría/calculado ni salida fiscal. La ruta de cálculo
independiente existente continúa limitada a las consultas R/P vacías.
En particular no se presupone que una percepción se corresponda con
un rubro explícito en el original de compras, que sea aplicable, ni que
las deducciones dejen saldos disponibles. Si hay una diferencia, duplicado,
restitución, alias, choque histórico, control o prueba ausente, o cambio
de evidencia durante el ensayo, queda HOLD sin resultado de cotejo.
No se amplía el proveedor real ni se habilita ninguna acción fiscal.
