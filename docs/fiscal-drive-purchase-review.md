# Cotejo de compras ARCA + Drive (revisión local privada)

Este bloque distingue una decisión por cliente de una captura por período.
No consulta ARCA ni Google Drive, no instala permisos o credenciales, no
modifica fichas ni comprobantes, no registra compras ni calcula/presenta
impuestos. Los hash vinculan archivos exactos, no acreditan autenticidad o
autorización de acceso. El archivo de política y la enumeración son
afirmaciones de alcance del operador o del capturador autorizado.

## Una vez por cliente

Mantener un registro privado, fuera del repositorio, reutilizable todos los
meses: `politica-compras-drive.json`. Cada fila se identifica por nombre de
cliente exacto de AM Hub, ID exacto de ficha y CUIT normalizado verificado.
No usar variantes del nombre ni duplicar fichas. Valores:

- `drive`: decisión afirmativa; requiere el ID de carpeta raíz aprobada
  (no un link público ni el nombre de la carpeta) y hash de evidencia de la
  decisión.
- `official_only`: decisión negativa explícita; carpeta nula y hash de
  evidencia de la decisión. No lee ninguna fuente de Drive.
- `pending` o cliente aún no registrado: preguntar una vez si requiere
  cotejo. No supone que no lo necesita; ningún archivo extra se lee.
  La selección sólo cambia mediante actualización privada de la política
  tras una decisión confirmada.

Ejemplo **ficticio** (no es un registro productivo ni una autorización):

```json
{
  "format": "AMHUB-PURCHASE-SOURCES-1",
  "clients": [
    {
      "client": "CLIENTE DEMO",
      "profile": "PERFIL-DEMO",
      "cuit": "00000000019",
      "decision": "drive",
      "folder_id": "demo_folder_root",
      "review_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    }
  ]
}
```

Guardarlo en un directorio absoluto, local y privado (0700, archivos 0600,
sin enlaces). Usar `--policy-dir` / `--drive-policy-dir` para apuntar todos
los meses al mismo registro, sin copiarlo ni recargar la selección. La
confirmación de un cliente nuevo modifica solamente su política privada, no
un valor por defecto aplicado a otros clientes.

## Cada período cerrado

El capturador autorizado obtiene la exportación original de compras
recibidas de ARCA y enumera la carpeta específica del mes por identificador
exacto. Incluye las subcarpetas y sus archivos, sin explorar otros clientes.
Las imágenes y archivos se copian al directorio privado de fuentes con
nombres locales únicos y huellas SHA-256. No usar el Excel resumen de
compras como original; un listado sin CUIT de emisor no confirma la
identidad. Una copia de "Mis Comprobantes Recibidos" guardada en Drive
tampoco sustituye una descarga independiente de ARCA.

El capturador prepara `revision-compras-drive.json` fuera del repositorio.
Ejemplo de esquema **ficticio** (hashes ilustrativos):

```json
{
  "format": "AMHUB-PURCHASE-DRIVE-1",
  "client": "CLIENTE DEMO",
  "profile": "PERFIL-DEMO",
  "cuit": "00000000019",
  "period": "2026-11",
  "policy_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "arca": {
    "file": {"name": "arca-compras.zip", "sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"},
    "observed_on": "2026-12-04",
    "coverage": "complete",
    "review_sha256": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
    "provenance": "official_zip"
  },
  "drive": {
    "folder_id": "demo_folder_november",
    "parent_id": "demo_folder_root",
    "period": "2026-11",
    "observed_on": "2026-12-04",
    "coverage": "complete",
    "enumeration_sha256": "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
    "expected_count": 2,
    "folders": [
      {"id": "demo_folder_nc", "parent_id": "demo_folder_november", "expected_count": 1, "coverage": "complete"}
    ],
    "files": [
      {
        "id": "demo_file_a",
        "parent_id": "demo_folder_november",
        "mime": "application/pdf",
        "file": {"name": "source-a.pdf", "sha256": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"}
      },
      {
        "id": "demo_file_b",
        "parent_id": "demo_folder_nc",
        "mime": "image/jpeg",
        "file": {"name": "source-b.jpg", "sha256": "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"}
      }
    ]
  }
}
```

El `expected_count` cuenta hijos directos de **cada** carpeta (archivos +
subcarpetas). Si una página de inventario o subcarpeta no se obtuvo,
marcar `partial`. Las fechas de observación no pueden ser futuras ni
anteriores al cierre; deben coincidir para afirmar que las dos capturas
tienen corte común. Si la carpeta aprobada es directamente la carpeta
mensual, `folder_id` es ese mismo ID aprobado y `parent_id` es nulo.

Cuando sólo existe una copia XLSX del exportador, el adaptador de revisión
admite la estructura visible: título exacto de Mis Comprobantes Recibidos
del titular, 30 columnas exactas, una hoja visible, sin fórmulas, filas
ocultas por dimensiones incoherentes ni campos inventados. Usar
`arca.provenance = "drive_copy_xlsx"`, `coverage = "partial"`, `file.name`
terminado en .xlsx. Si el XLSX es simultáneamente parte del inventario,
incluirlo con la misma ficha de archivo. Se devuelve siempre revisión con
provenencia no independiente; no puede despejar la puerta de la
preliquidación, incluso si el resto de los documentos coincide. El
lector documental conserva las filas con CUIT exacto cuando encuentra
un receptor explícitamente identificado solo por DNI: lo excluye y
registra una excepción por fila, sin derivar CUIT desde DNI ni atribuir
crédito. El modo estricto sigue rechazando ese libro completo. El
exportador puede rotular moneda extranjera USD directamente; su
cotización se conserva y requiere revisión, no se convierte ni suma
como ARS. Si el resto del layout no coincide, se bloquea sin inferirlo.

Si la política es negativa o pendiente, usar `arca: null, drive: null`:
el circuito fiscal ordinario obtiene sus propias fuentes; este control
solo registra la decisión.

## Ejecutar

Desde la copia del repositorio, con sus dependencias existentes:

```sh
python -m scripts.fiscal_drive_purchase_review \
  --private-dir /ruta/privada/caso \
  --source-dir /ruta/privada/fuentes \
  --policy-dir /ruta/privada/registro-estable \
  < /ruta/privada/caso/revision-compras-drive.json
```

El lector QR de imagen se instala **solo en el entorno local de revisión**
(opcional, sin red durante el cotejo; no incluido en los requisitos del
hosting):

```sh
python -m pip install -r requirements-fiscal-drive-local.txt
```

Lee códigos QR de las fotos JPEG/PNG y de las imágenes que pypdf puede
extraer de un PDF. Los enlaces QR incluidos en la anotación de un PDF se
decodifican **offline**, nunca se visitan. El formato QR v1 está documentado
por [ARCA](https://arca.gob.ar/fe/qr/documentos/QRespecificaciones.pdf).
Coinciden emisor, tipo/PV/número, receptor, fecha, moneda/cotización, código
de autorización y total. La mera presencia de ese código no acredita
autenticidad, IVA ni vinculación de la NC. El texto PDF con campos y
montos exactos puede complementar, sin suponer valores omitidos ni usar
una comparación por nombre/PV/número solamente. Moneda extranjera se
mantiene para revisión: no convertir importes en forma implícita.
PDF heterogéneo, OCR borroso, documento sin QR o de múltiples comprobantes
no se interpretan como carpeta vacía. No se incluye un OCR genérico:
si no se puede extraer una identidad completa, el original queda en la
cola para extracción o revisión, no se suma nada. Si falta el lector
opcional, se informa que ese respaldo no pudo ser examinado.

Ejecutar la revisión integrada en el expediente de preliquidación:

```sh
python -m scripts.fiscal_supervised_intake \
  --private-dir /ruta/privada/caso \
  --replay-source-dir /ruta/privada/fuentes \
  --iva-prefiling-readiness --with-drive-purchases \
  --drive-policy-dir /ruta/privada/registro-estable \
  < /ruta/privada/caso/manifiesto-preliquidacion.json
```

La revisión incluida usa el mismo cliente, perfil, CUIT, período y
**exactamente el mismo SHA de compras ARCA** del expediente. Devuelve
`purchase_source_gate`: sin decisión o sin revisión, HOLD; decisión oficial
explícita, no exige Drive; comparación documental sin excepciones,
documentada (no una autorización). No altera la clasificación, los
controles de deducciones previas ni los bloqueos existentes.

Vista local opcional: acceso autenticado `admin_general` en
`127.0.0.1` y variables `AMHUB_FISCAL_LOCAL_DRIVE_REVIEW=1`,
`AMHUB_FISCAL_LOCAL_DRIVE_DIR`, `AMHUB_FISCAL_LOCAL_DRIVE_SOURCE_DIR`
y opcional `AMHUB_FISCAL_LOCAL_DRIVE_POLICY_DIR` (directorio de política
estable). En piloto fiscal seleccionar “Revisar compras privadas ARCA y
Drive”. No cargar esta captura en hosting compartido. Los hash y números de
página/fila del informe permiten localizar los respaldos en el legajo
privado sin exponer datos fiscales en el registro de revisión.

## Interpretación

- Coincidencias exactas documentales se cuentan automáticamente una vez.
  Original/duplicado/triplicado con todos los campos compartidos idénticos
  no suman tres comprobantes; copias contradictorias o duplicados ARCA
  dejan la identidad en excepción.
- `native_fields_matched`: campos visibles y montos de ese layout
  concilian. `qr_identity_total_matched`: identidad y total corroborados
  por QR; **no** acredita los componentes de IVA. Lectura QR por sí sola no
  prueba la cantidad de comprobantes en una foto.
- Drive-only: candidato ajeno a la captura oficial, no alta ni crédito
  fiscal automático. Drive **complementa** ARCA, no tiene que duplicar cada
  comprobante. Una compra íntegra de ARCA sin copia privada es habitual
  (`arca_only_official`) y no exige intervención ni bloquea el cotejo.
  Captura parcial o distinta fecha de corte deja una única incidencia
  global de cobertura; no exige revisar todas las filas oficiales
  `arca_not_corroborated`. Toda identidad ARCA ambigua, duplicada o
  con componentes discordantes sí queda como excepción.
- Las diferencias e incidencias se listan como excepciones trazables.
  Los campos de prueba se mantienen separados de cualquier cálculo
  tributario. Incluso un cotejo sin excepciones mantiene los escritores
  apagados; no autoriza una presentación, importación, VEP o aviso.

### Constructor de captura (sin digitar hashes mensuales)

El adaptador de adquisición autorizado (todavía por conectar a las fuentes
reales) puede emitir un inventario con formato `AMHUB-PURCHASE-CAPTURE-1`.
No necesita construir ni firmar manualmente el manifiesto. Usa los mismos
cuatro campos de alcance (`client`, `profile`, `cuit`, `period`); en
`arca` informa `local_name`, `observed_on`, `coverage`, `provenance`;
en `drive` los mismos `folder_id`, `parent_id`, `period`, `observed_on`,
`coverage`, `folders` y `files` del ejemplo anterior, sin los hashes ni
contadores. Dentro de `folders` se omite `expected_count`; cada archivo
tiene `id`, `parent_id`, `mime` y `local_name`. Si el archivo enumerado
no se pudo obtener, su nombre local es nulo (no se lo hace desaparecer
del conteo). El constructor calcula cada conteo y marca parcial si faltan
bytes o hay formatos no soportados; valida la jerarquía autorizada antes
de abrir archivos; vincula la captura y la política a las huellas de los
bytes. La decisión oficial-only o pendiente no abre los archivos.

```sh
umask 077
python -m scripts.fiscal_drive_purchase_review --build-capture \
  --private-dir /ruta/privada/caso \
  --source-dir /ruta/privada/fuentes \
  --policy-dir /ruta/privada/registro-estable \
  < /ruta/privada/caso/captura.json > /ruta/privada/caso/revision-compras-drive.json
```

La redirección crea un manifiesto local privado; la revisión no guarda
resultados ni toca los respaldos. Debe comprobarse que la adquisición
real respeta la cuenta, cliente, IDs de carpeta, paginación y período;
la mera creación del archivo no es prueba de que ocurrió. No se
implementó ni vinculó una autorización API de Google Drive en este
bloque.
