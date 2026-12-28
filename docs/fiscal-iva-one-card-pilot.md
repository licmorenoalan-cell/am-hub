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

## Índice privado mínimo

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
restituciones y cobertura de consultas, nunca importes de deducciones,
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
