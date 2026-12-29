# Una tarjeta IVA: revisión local de preparación y archivo

Este comando reúne los lectores existentes de captura V2, recurrencia
tipificada, ciclo documental y triaje vigente de deducciones/arrastre en una sola ejecución local. Evita rellenar
manualmente otros tres índices que repiten huellas. No genera una
liquidación, no inicia sesión en ARCA ni consulta Drive, Zoho, correo u
otro servicio. Tampoco descarga, sube, guarda resultados o modifica AM Hub.

## Preparación del operador

Usar una carpeta privada **fuera del repositorio**, con propietario actual,
permisos de carpeta 0700 y archivos 0600, sin enlaces. No guardar contraseñas
ni capturas ajenas al titular. En AM Hub, seleccionar la tarjeta IVA
pendiente del mes cerrado y usar la exportación protegida ya existente de
**Preparación de período cerrado**, según la autorización asignada a esa
tarjeta. Guardar `alcance-preliquidacion.json` original, sin editarlo.
Conservar el plan de adquisición y registro de política de compras aprobados
por el flujo existente. No fabricar el alcance de otro período a partir de
un expediente histórico.

Con la sesión y permisos separados de consulta/descarga ya autorizados,
verificar primero DDJJ presentadas para ese titular y período y guardar la
observación original revisada en el expediente. Solo si no está presentada,
capturar los originales con las revisiones existentes y preparar:
- Captura `AMHUB-IVA-ACQUIRED-INTAKE-2` con perfil, observación, consultas y
  fuentes originales, según [fuentes tipificadas](fiscal-iva-typed-sources.md)
  y [adquisición](fiscal-iva-acquisition-plan.md). Dejar `prepare_request:null`.
- Recurrencia `AMHUB-IVA-RECURRENCE-1`, con los hechos nativos, perfil,
  tratamiento probado de partidas ya conocidas y reglas revisadas, según
  [recurrencia](fiscal-iva-recurrence.md). No inventar criterios cuando solo
  se tiene un listado. El lector aplica automáticamente las reglas válidas
  y concentra dudas en las excepciones.
- Historial de cinco períodos, inventario de retenciones/percepciones y
  saldos/usos actuales según la misma captura. Un dato no disponible se
  declara nulo; nunca como cero. Si la política exige Drive, se necesita
  además el manifiesto de cotejo independiente ya admitido por
  [candidato técnico](fiscal-iva-typed-technical.md).

Si ya figura presentada, **no** volver a adquirir originales para liquidar.
Retener el F2051 y acuse exactos, y VEP, constancia de pago y aviso archivado
si existen, con autorización separada. Ver
[ciclo documental](fiscal-iva-documentary-lifecycle.md): el archivo no
certifica el estado efectivo de la presentación, pago, imputación o buzón.
Si el estado es incierto, detener todo trámite adicional.

## Opción directa: sin índice manual

Una vez obtenidos **y revisados** por el operador los archivos existentes
del expediente exacto, se puede prescindir de `one-card-pilot.json` usando
nombres **explícitos** de los JSON privados ya seleccionados:

```sh
python -m scripts.fiscal_review_iva_one_card \
  --private-case-dir /ruta/privada/tarjeta \
  --drive-policy-dir /ruta/privada/politicas \
  --source-dir /ruta/privada/fuentes \
  --capture-name capture-v2.json \
  --recurrence-name recurrence.json \
  --history-dir /ruta/privada/historial
```

Los nombres son basenames, no rutas, glob ni descubrimiento de carpetas.
Para Drive aprobado, añadir `--drive-capture-dir` y
`--drive-manifest-name` exacto. Para la presentación previa, usar únicamente
`--capture-name`, y si existe el archivo autorizado, `--archive-dir` y
`--archive-index-name` exacto en la carpeta de tarjeta. No se abren las
fuentes/recurrencia/Drive de una presentación previa, incluso si sus nombres
siguen indicados. Una observación incierta detiene el recorrido antes de
abrir cualquier manifiesto opcional. Una referencia de archivo de
presentación en caso no presentado produce contradicción/HOLD sin abrirla.

El comando calcula las huellas externas a partir de esos archivos seleccionados
y compone el índice **solo en memoria**, sin imprimirlo ni escribir ningún
archivo. El alcance original y el manifiesto V2 tienen que conciliar; no se
reparan sus huellas, no se inventan fuentes, política, hechos ni revisiones.
El lector valida primero el alcance, período cerrado, fecha vigente y
observación de presentación, y después reaplica los mismos controles y
relecturas que el modo de índice. Una modificación durante el recorrido
produce HOLD. Calcular una huella no demuestra que el operador revisó el
documento ni autentica la fuente; sólo usar esta opción con los expedientes
exactos previamente aprobados, no para reemplazar una aprobación. Si
falta un nombre requerido se informa el bloqueo; nunca se busca otro.
Se trata de una modalidad explícita alternativa: no lee, modifica ni
sobrescribe un índice anterior existente. No se crea ni descarga nada.

## Opción de captura V2 sin transcribir las huellas

Si los archivos originales, las consultas y las revisiones correspondientes
ya están disponibles, puede sustituirse `--capture-name capture-v2.json`
por `--capture-selection-name seleccion.json`. No hace falta generar un
manifiesto V2 externo ni un índice de tarjeta. Esta opción **no realiza ni
firma las revisiones pendientes**: usa solamente sus bytes existentes.

Antes de consultar los originales del período, conservar en la carpeta
privada de tarjeta la revisión explícita de DDJJ presentadas, con este
formato (ejemplo de estructura, no datos):

```json
{
  "format": "AMHUB-IVA-PRESENTATION-OBSERVATION-1",
  "source": "Portal IVA / DDJJ presentadas",
  "owner": "<titular exacto del alcance aprobado>",
  "period": "<AAAA-MM exacto>",
  "scope_sha256": "<huella exacta del alcance aprobado>",
  "observed_on": "<fecha real de consulta AAAA-MM-DD>",
  "status": "unfiled_observed",
  "query_evidence": {"name": "consulta-presentadas.pdf", "sha256": "<huella exacta>"}
}
```

La revisión y la consulta son **dos archivos distintos**. Solo registrar
`unfiled_observed` si se constató el estado no presentado, `already_filed`
si consta la presentación, o `uncertain` si no pudo determinarse. El
lector comprueba titular, mes, alcance, fecha argentina vigente y la
huella de la consulta original; no autentica el portal. Los estados
`already_filed` y `uncertain` impiden abrir perfil, fuentes, deducciones,
historial, saldos o cotejos de preparación.

En la misma carpeta de tarjeta guardar una selección de nombres explícitos:
```json
{
  "format": "AMHUB-IVA-ACQUIRED-SELECTION-1",
  "plan": "plan-aprobado.json",
  "unfiled_review": "revision-presentadas.json",
  "profile": "perfil-revisado.json",
  "sources": {
    "ventas_raw": {"file": "ventas.zip", "review": "ventas-revisadas.json", "query_evidence": "consulta-ventas.pdf"},
    "compras_raw": {"file": "compras.xlsx", "review": "compras-revisadas.json", "query_evidence": "consulta-compras.pdf"}
  },
  "deductions": {
    "source_ret": {"coverage": "complete", "file": "retenciones.xlsx", "review": "retenciones-revisadas.pdf"},
    "source_perc": null
  },
  "prior_history": "historial-cotejado.json",
  "current_balances": "saldos-revisados.json"
}
```

Los ejemplos de formatos ZIP/XLSX de ventas y compras son ilustrativos:
el tipo se obtiene de cada revisión tipificada existente, no del nombre.
Los archivos de perfil, fuentes, deducciones y saldos pertenecen al
directorio privado de fuentes; el manifiesto de historial pertenece al
directorio de historial. Se preservan todos los vínculos internos de
evidencia ya revisada, incluidos los del plan y las revisiones tipificadas:
no se sustituyen huellas discordantes por otras nuevas. Cada nombre de
archivo es explícito y distinto; no se recorren carpetas ni se eligen
automáticamente documentos de otros expedientes.

En compras/ventas nativas, el caso cero filas solo admite el título,
encabezado y, si el original trae esa forma, una única fila física final
sin celdas (r=3) con el guard exacto de Mis Comprobantes; la revisión
tipificada debe indicar conteo 0 y referenciar la consulta separada exacta.
No se reutiliza la captura anterior al cierre para ese conteo. Ver
[checklist de cierre para una tarjeta sin ventas](fiscal-iva-zero-sales-closeout.md).

Para un rol no adquirido, utilizar `null`; una deducción con
`coverage:"no_rows_observed"` requiere una revisión existente y
`file:null`. La ausencia nunca prueba importe cero. Si existe un XLSX
original de consulta vigente genuinamente vacío (encabezado físico exacto
y ninguna fila de datos), seleccionalo como `coverage:"complete"` junto
con el JSON de revisión explícita
`complete_exact_filter_empty_export_reviewed`, conteo entero 0 y evidencia
distinta de la consulta exacta. Ver
[contrato documental vacío](fiscal-iva-current-triage.md#caso-documental-vacío-en-el-período-actual).
No fabricar una exportación ni sustituir una observación sin archivo.

```sh
python -m scripts.fiscal_review_iva_one_card \
  --private-case-dir /ruta/privada/tarjeta \
  --drive-policy-dir /ruta/privada/politicas \
  --source-dir /ruta/privada/fuentes \
  --capture-selection-name seleccion.json \
  --recurrence-name recurrence.json \
  --history-dir /ruta/privada/historial
```

No usar las dos opciones de captura a la vez. Para presentación previa,
omitir los directorios y nombres de preparación y agregar únicamente,
si existe, el archivo autorizado con `--archive-dir` y
`--archive-index-name`. La captura compuesta existe solo en memoria;
el comando no escribe ni imprime ningún dato privado. Una revisión
inválida, faltante, discordante o modificada durante el recorrido produce
HOLD, igual que los modos anteriores.

## Índice privado mínimo (modo anterior, sigue disponible)

Crear `one-card-pilot.json` en la misma carpeta privada de la tarjeta.
El operador usa únicamente archivos ya obtenidos/revisados. Cada REF es
`{"name":"nombre-local-exacto.json","sha256":"<SHA-256 exacto de 64 caracteres>"}`.
Se puede calcular la huella con `shasum -a 256` local sobre cada archivo
exacto. No publicar las huellas ni generar referencias de archivos faltantes.
Ejemplo de forma, **no datos**:

```json
{
  "format": "AMHUB-IVA-ONE-CARD-PILOT-1",
  "scope_sha256": "<huella exacta del alcance original>",
  "capture": {"name": "capture-v2.json", "sha256": "<huella exacta>"},
  "recurrence": {"name": "recurrence.json", "sha256": "<huella exacta>"},
  "drive": null,
  "archive": null
}
```

`capture` en la carpeta de la tarjeta, `recurrence` en la carpeta de
fuentes privadas, `drive` en la carpeta de cotejo Drive, si corresponde.
Para una observación de presentación previa, conservar `recurrence:null`
y `drive:null`; incluso si aún quedaron referencias de una preparación
anterior, se ignoran sin abrir esos archivos. `archive` es la referencia
en la carpeta de tarjeta a un JSON con exactamente el objeto `archive`
de [ciclo documental](fiscal-iva-documentary-lifecycle.md) y los documentos
a los que ese objeto apunta en una carpeta privada de archivo separada.
No copiar un archivo de otro titular/mes ni el mismo archivo para dos roles.

Desde el repositorio:

```sh
python -m scripts.fiscal_review_iva_one_card \
  --private-case-dir /ruta/privada/tarjeta \
  --drive-policy-dir /ruta/privada/politicas \
  --source-dir /ruta/privada/fuentes
```

Añadir `--history-dir /ruta/privada/historial` únicamente si corresponde a
una referencia histórica de la captura; `--drive-capture-dir` solo para
la captura ya autorizada de Drive; `--archive-dir /ruta/privada/archivo`
para una presentación previa con documentos. En esta última ruta la
carpeta de fuentes puede omitirse: no se abre. Se utiliza la fecha local
actual de Argentina, no una fecha parametrizable para aparentar cierre.

## Lectura del resultado

La salida estándar es un único JSON agregado, con mensaje en español,
checkpoint, estados documentales de fuentes y cantidad/categoría de
excepciones cuando corresponda. No imprime CUIT, nombre, dirección,
rutas, huellas, valores de facturas ni importes candidatos. El código de
salida 2 significa **HOLD**, incluso con el checkpoint documental completo;
no interpretar como permiso para presentar o repetir una ejecución externa.

El programa compone en memoria los índices técnico, de ciclo documental y
de triaje vigente a partir de los mismos bytes fijados por el índice único.
No se requiere un tercer índice manual ni otra copia de la evidencia.
Solo para período no presentado y candidato técnico completo agrega
`current_triage_checkpoint` y el próximo paso en español, sin cambiar el
checkpoint técnico existente. Si falta historial de cinco períodos,
consulta exacta de retenciones/percepciones o respaldo de saldos/usos, no
repite validaciones costosas ni convierte ausencia en cero. Cuando esos
roles están presentes el lector [triaje vigente](fiscal-iva-current-triage.md)
reaplica sus controles, incluyendo nueva revisión técnica y relectura final
de huellas (no confía en resultados cacheados). Concilia únicamente
excepciones documentales y devuelve recuentos de posibles colisiones,
restituciones y cobertura de consultas (incluida la distinción expresa de
una exportación original con cero filas revisada), nunca importes de deducciones,
saldo declarado anterior, datos de comprobantes ni saldo disponible.
El expediente externo se coteja de nuevo al terminar; si cambió, HOLD
sin devolver un resultado positivo de triaje. La ruta ya presentada o
incierta no abre los archivos de preparación ni invoca el triaje. Un original
documental positivo, saldo informado o VEP no reemplaza la verificación
vigente de la cuenta corriente ni prueba aplicación de deducciones,
pago o entrega de correo. Una ausencia de EML no prueba ausencia del aviso.

Para enero, sólo después del cierre real de diciembre, el flujo puede
reusar automáticamente las reglas y los respaldos históricos exactos
autorizados, sin redescargarlos sólo para clasificar. Todavía necesita la
consulta actual verdadera, originales del mes, hechos/cobertura de
comprobantes, usos y saldos vigentes y tratamiento de las excepciones;
los permisos de lectura y de presentar siguen separados. Este comando
no es un conector live, no inventa esa evidencia y no cambia escritores.

### Selección de archivo ya presentado por nombres (sin recalcular huellas)

Cuando la observación exacta actual informa **ya presentado**, el argumento
`--archive-index-name` también admite una selección privada con formato
`AMHUB-IVA-ARCHIVE-SELECTION-1`. Debe estar vinculada a la misma huella de
alcance aprobado e indicar referencia oficial y fecha de la observación
archivística revisada; no se inventan de los nombres ni de un VEP. Ejemplo
estructural, no evidencia real:

```json
{"format":"AMHUB-IVA-ARCHIVE-SELECTION-1","scope_sha256":"<alcance exacto>",
 "reference":"<referencia oficial>","observed_on":"<AAAA-MM-DD>",
 "files":{"ddjj":"original.pdf","acuse":"acuse.pdf"},"mail":null}
```

Si existen comprobantes revisados, `files` puede incluir `payment` y
`vep`; sólo se aceptan nombres exactos de PDF dentro del directorio de
archivo autorizado. Para una copia de correo conocida, `mail` contiene
`folder` (`drafts` o `sent`), `sender`, `recipient`, `file` (nombre EML) y
`folder_review` (nombre de evidencia separada de carpeta). Esos datos
son declaraciones del expediente revisado: la selección no certifica
la identidad del buzón, pago, imputación ni entrega de mensaje.

El índice se compone únicamente en memoria y el lector documental ya
existente coteja los originales, pago/VEP y adjuntos. Relee las huellas
antes de emitir su resumen agregado; cambios, aliases, archivos
faltantes, otra referencia/alcance o datos contradictorios conservan
HOLD. Las observaciones no presentadas o inciertas no abren este archivo
ni documentos de archivo. No se vuelve a presentar, emitir VEP, mandar
correo, cerrar tareas ni generar archivos. El índice anterior sigue
admitido sin cambios.

### Cotejo contextual de movimiento SCT archivado

En una presentación previa ya observada, el archivo puede incluir un quinto
rol opcional `sct_movement` con el PDF original de movimiento histórico SCT
F2051 V101 del mismo titular y período. En el índice por referencias es un
REF privado; en la selección por nombres es un basename PDF explícito y
distinto. El lector aplica únicamente el layout ordinario de crédito ya
admitido, cotejando la declaración, acuse, minuto de operación, rúbricas y
aritmética exactos. Un conflicto se señala por separado sin eliminar el
cotejo independiente del par original. No se acepta como constancia de
pago, saldo actual o prueba de la transacción de SCT, que no incluye número
ni secuencia. No se abre este rol si el estado es no presentado o incierto.

La salida fija distingue posición **histórica** declarada a pagar, cero o
saldo a favor, recibo coincidente, VEP previo y conflicto documental. Sugiere
la siguiente revisión (saldos vigentes, imputación, VEP existente o buzón)
sin mostrar importes ni nombres. Un VEP anterior conflictivo requiere
revisión aunque exista recibo de otro volante. El resultado permanece HOLD,
sin autorizar presentación, pago, borrador, aviso ni cierre.

### Handoff operativo de la misma revisión (sin permisos)

El resumen de preparación puede incluir `operator_review_handoff` cuando
el flujo ya verificó el alcance de una tarjeta, plan y política, período
cerrado al día local y una observación documental de no presentación. Es una
proyección de los **mismos pasos del plan de adquisición**, no un manifiesto
de operación fiscal ni un archivo nuevo. Incluye:

- período objetivo y día de observación; una revisión de archivo del día no
  demuestra vigencia de sesión, autenticidad externa o autorización para una
  consulta. En otro día se exige nueva captura/revisión exacta;
- fuente, períodos y estado por rol del plan, con próximo paso fijo:
  faltante, parcial, referencia legacy sin consulta exacta, ausencia de
  filas sin original, consulta/inventario documentales revisados,
  clasificación candidata o excepciones; para política Drive se conserva
  su cotejo independiente requerido;
- estado de los dos roles SCT (saldo por origen/usos) si fueron revisados;
  incluso una consulta de cobertura documental completa deja pendiente la
  evidencia monetaria independiente de movimientos y disponibilidad;
- lista de requisitos documentales pendientes y controles independientes
  que **siempre** faltan para determinar y operar. Una clasificación
  candidata no es crédito computable y una coincidencia histórica no prueba
  uso/disponibilidad presente.

El resultado distingue la observación de presentación estructurada y
pinneada de la legacy: ésta exige obtener evidencia exacta, no se presenta
como validación de estado externo. La lista permite preparar de una sola vez
los originales faltantes, aunque el próximo checkpoint técnico sea el
historial de cinco períodos. No imprime titular, rutas, referencias,
huellas ni importes; no incluye número de tarjeta ni archivo descargable.

Se emite únicamente al pasar el cotejo final de referencias y plan
incluyendo el caso sin paquete de recurrencia. Si cambian el alcance,
observación, política u originales durante la revisión, se retiene el
handoff completo; un período equivocado, abierto, revisión de otro día,
estado incierto o presentación previamente observada no habilitan esta
ruta. El informe sigue HOLD, no es un grant ni una solicitud automática a
ARCA, no autoriza descarga, cálculo, DDJJ, VEP, pago, cierre ni aviso.
