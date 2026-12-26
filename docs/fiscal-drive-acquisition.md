# Captura Drive v3 en lectura para cotejo fiscal privado

Este adaptador materializa originales de una carpeta de compras autorizada
y de un período **cerrado**. No OAuth, ningún refresh ni obtención o
persistencia de tokens, no modificación de Drive, ni cambios de campaña,
DB, fichas, impuestos, pagos o correo. La captura no es una DDJJ y no
habilita ningún escritor. El reporte contiene solamente cantidades,
estados y huellas; los IDs, nombres y bytes de respaldo quedan en el
legajo local privado.

## Registro de fuentes, una sola vez

El registro existente `politica-compras-drive.json` sigue siendo la
decisión por cliente/ficha/CUIT; los clientes no registrados quedan
pendientes, no heredan una decisión negativa. Se puede inicializar un
registro nuevo a partir de una **proyección autorizada y verificada de
los clientes fiscales activos**, sin digitar uno por uno. No se implementó
un nuevo exportador de DB ni se presume que toda ficha encontrada vigente
estaba dentro de una aprobación anterior.

El proyector ya existente de AM Hub define estas columnas mínimas
(`CLIENT_FIELDS = ("cliente", "estado")`, `PROFILE_FIELDS = ("id",
"cliente", "cuit")`). El operador autorizado aporta el padrón revisado
con esos campos estrictos y con membresía **a la fecha de corte**.
Ejemplo ficticio del sobre de proyección:

```json
{
  "format": "AMHUB-PURCHASE-ROSTER-1",
  "as_of": "2026-12-26T05:00:00Z",
  "captured_at": "2026-12-26T06:00:00Z",
  "coverage": "reviewed_active_fiscal_roster_at_cutoff",
  "clients": [
    {"cliente": "DEMO UNO", "estado": "Activo"}
  ],
  "profiles": [
    {"cliente": "DEMO UNO", "id": "perfil-demo", "cuit": "00000000019"}
  ]
}
```

Debe vincularse a una aprobación explícita real (archivo de evidencia
privado ya autorizado, no una aprobación fabricada). Su manifiesto tiene
el siguiente esquema:

```json
{
  "format": "AMHUB-PURCHASE-INITIAL-POLICY-APPROVAL-1",
  "roster_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "approved_at": "2026-12-26T05:10:00Z",
  "decision": "one_drive_existing_official_only",
  "target": {
    "client": "DEMO UNO",
    "profile": "perfil-demo",
    "cuit": "00000000019",
    "folder_id": "demo_root_folder"
  },
  "approval_evidence_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
}
```

Hashes y datos son ilustrativos. El inicializador exige fecha de
membresía al corte (mismo día local que la aprobación, anterior o igual
a ese instante), proyección capturada y aprobación no futuras, un perfil
fiscal único por cliente activo exacto y un único objetivo afirmativo
por cliente/perfil/CUIT/carpeta. Si se obtiene la proyección después de
la aprobación, debe estar verificada como membresía **al corte
autorizado**, no aplicar una orden anterior a clientes incorporados más
tarde. No admite altas implícitas, nombres afines, perfiles ausentes,
duplicados ni campos adicionales sensibles.

```sh
python -m scripts.fiscal_drive_policy_provision \
  --private-dir /ruta/privada/proyeccion \
  --registry-dir /ruta/privada/registro-nuevo \
  --roster roster.json --approval aprobacion.json --evidence evidencia-aprobacion.json
```

La carpeta destino debe ser nueva, el padre existente privado (0700).
Escribe el registro privado (0600) y una constancia con huellas y
conteos. El registro no se sustituye si ya existe. Las filas existentes
afirmadas negativas quedan `official_only`; cada cliente futuro no
listado queda `pending` y se debe confirmar una sola vez al incorporarlo.
Las huellas vinculan los respaldos que revisó el operador, no demuestran
por sí solas ni identidad externa ni aprobación.

## Adquisición mensual

El directorio raíz registra un único ID de carpeta por cliente. Se
resuelve solamente el nombre mensual **exacto**
`YYYY.MM NombreMes` (por ejemplo `2026.11 Noviembre`) como hijo directo,
o el mismo ID raíz si corresponde a ese mes. Nunca por texto parcial,
nombres aproximados, atajos a otras carpetas ni carpetas de otros
clientes. Dos coincidencias, un resultado parcial en la selección o
ninguna coincidencia impiden descargar contenido.

El corredor autorizado conoce el scope de la ficha y genera una solicitud
privada con el hash de la política actual. Ejemplo **ficticio**:

```json
{
  "format": "AMHUB-DRIVE-ACQUIRE-1",
  "client": "DEMO UNO",
  "profile": "perfil-demo",
  "cuit": "00000000019",
  "period": "2026-11",
  "policy_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "arca": {
    "local_name": "compras.zip",
    "observed_on": "2026-12-04",
    "coverage": "complete",
    "provenance": "official_zip",
    "sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
  }
}
```

`arca` puede ser nulo: sólo se captura Drive, sin inferir que su copia
XLSX es una descarga independiente de ARCA. Para preliquidación se exige
la exportación oficial original de compras y sus huellas. El capturador
copia sólo el archivo oficial privado expresamente indicado si se
incluye en la solicitud; verifica tamaño, SHA y fecha. El archivo
original de ARCA no se vuelve a descargar desde Drive. El corte
documental de ambos orígenes debe coincidir al revisarlos.

### Acceso de lectura ya concedido, no onboarding OAuth

`scripts.fiscal_drive_acquire` admite una autorización **inyectada por el
runtime autorizado**, de vigencia máxima una hora y alcance declarado
exclusivamente `https://www.googleapis.com/auth/drive.readonly`. La recibe
por un descriptor heredado de tipo pipe (no un argumento con el token,
variable de entorno, archivo con secretos ni consola). El sobre
`AMHUB-DRIVE-READ-GRANT-1` contiene `scope` exacto con cliente, profile,
cuit, period, folder y policy_sha256, `expires_at`, `scopes` y
`access_token` ya obtenido y autorizado por ese runtime.

**No** se busca, solicita, renueva ni guarda una autorización. La
afirmación de alcance/fecha del proveedor debe ser confiable; el
adaptador no llama a tokeninfo ni acredita por sí mismo el permiso
emitido. No entregar contraseñas o tokens manualmente. Sin un runtime
con acceso a los bytes originales autorizado, se detiene indicando
`read_grant_unavailable`; no se simula una conexión. Un transporte
inyectado para prueba se marca como `injected_transport_unverified`.

El corredor, cuando ya entregue el descriptor, invoca:

```sh
python -m scripts.fiscal_drive_acquire \
  --policy-dir /ruta/privada/registro-estable \
  --source-dir /ruta/privada/arca-original \
  --output-dir /ruta/privada/capturas/nueva-captura-mensual \
  --grant-fd "$DESCRIPTOR_HEREDADO_DEL_RUNTIME" \
  < /ruta/privada/solicitud.json
```

`DESCRIPTOR_HEREDADO_DEL_RUNTIME` es sólo el número de un pipe existente
en el proceso autorizado, no el secreto. El padre de la nueva carpeta
debe ser privado (0700). El destino no puede existir; no sobrescribe
capturas, y si falla por alcance/identidad retira sólo los archivos que
creó ese intento. Una captura parcial contiene los originales cuya
identidad y versión se comprobaron y deja los omitidos marcados.

### Contrato con endpoints oficiales

Usa únicamente TLS GET al host fijo `www.googleapis.com` mediante:

- [files.list](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/list):
  `q='<id exacto>' in parents and trashed = false`, `spaces=drive`,
  proyección mínima de metadatos, paginación hasta terminar incluso si
  una página intermedia está vacía. `incompleteSearch`, ciclo de token,
  límites, páginas parciales e identidades repetidas impiden afirmar
  cobertura completa.
- [files.get](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/get)
  para metadatos y `alt=media` para originales binarios.
  [Recursos de archivo](https://developers.google.com/workspace/drive/api/reference/rest/v3/files)
  permiten contrastar `parents`, `driveId`, `version`,
  `modifiedTime`, `headRevisionId`, `size`, `capabilities` y huellas.
- [Shared drives](https://developers.google.com/workspace/drive/api/guides/enable-shareddrives):
  `supportsAllDrives=true`, `includeItemsFromAllDrives=true`,
  `corpora=drive` y `driveId` exacto para un shared drive, o
  `corpora=user` para My Drive/compartido conmigo. Se comprueba cada hijo;
  no busca en todo Drive ni en otros compartidos.
- [Descarga de originales](https://developers.google.com/workspace/drive/api/guides/manage-downloads):
  no sigue redirecciones, enlaces de descarga arbitrarios ni shortcuts.
  No exporta una hoja Google Sheets a un archivo artificial para hacerla
  pasar por original. Originales PDF/JPEG/PNG/XLSX binarios se conservan
  byte a byte; un archivo de MIME no admitido, sin capacidad de descarga,
  versión/revisión/huella ausente o que supera límites se registra como
  omitido, no como inexistente.

Cada original permitido se verifica por identidad, ancestros, revisión,
versión, tamaño, tipo y huellas antes y después de la descarga, incluidos
MD5/SHA que Drive informe y un SHA-256 calculado localmente. Las
subcarpetas se recorren por sus IDs y aristas de padre concretas, nunca
por atajos. Se vuelve a resolver el mes, a comprobar los ancestros y a
enumerar las carpetas después de la captura; cambios de raíz/ancestro
impiden guardar el intento, y cambios de versión/archivo en una
enumeración final dejan la captura parcial, sin reutilizar bytes
contradictorios. Nuevos archivos detectados al final no se dan por
capturados ni se descargan automáticamente en ese intento. 401/403,
limitación de cuota o indisponibilidad del servidor detienen el intento,
sin reautorización ni reintento automático.

Dos descargas de idéntico contenido con IDs distintos conservan ambos
originales bajo nombres locales derivados de ID/revisión, sin sobrescribir.
El cotejo posterior deduplica el comprobante por su identidad; el
inventario Drive no es por sí solo evidencia de crédito fiscal.

No existe una transacción atómica entre metadatos, media y listado
de Drive. Incluso una captura con dos enumeraciones concordantes se
describe como cobertura *observada*, no como prueba de exhaustividad
externa ni autorización. Si cruza el cambio de día local no se presenta
como una sola captura del día. No se pretende cubrir una carpeta
inaccesible, archivo omitido ni OCR ilegible.

### Salida integrada

Originales y `captura.json`, `evidencia-drive-adquisicion.json` y
`revision-compras-drive.json` se guardan en la carpeta local nueva.
El manifiesto se genera automáticamente con los conteos, huellas y las
referencias al registro de política y evidencia de adquisición. No
hay que escribir a mano una lista de facturas, carpetas o hashes.
La revisión comprueba también las huellas y el alcance de la evidencia
de adquisición si están presentes.

Los circuitos offline pueden apuntar al legajo separado sin trasladar
manualmente todos los archivos y cotejan el SHA exacto de compras ARCA
con el del expediente de preliquidación:

```sh
python -m scripts.fiscal_supervised_intake \
  --private-dir /ruta/privada/caso \
  --replay-source-dir /ruta/privada/evidencia-oficial \
  --iva-prefiling-readiness --with-drive-purchases \
  --drive-policy-dir /ruta/privada/registro-estable \
  --drive-capture-dir /ruta/privada/capturas/nueva-captura-mensual \
  < /ruta/privada/caso/manifiesto-preliquidacion.json
```

También `scripts/fiscal_recurrence_review` admite
`--with-drive-purchases --drive-policy-dir ... --drive-capture-dir ...`
con su expediente de preliquidación. Comprueba la misma política y
captura antes y después de proponer las clasificaciones. Ambas comprobaciones
siguen siendo en lectura, no modifican la fuente ni presentan el impuesto.

En clientes que tienen decisión **explícita oficial-only** no hace
falta una captura Drive mensual ni fabricar un manifiesto vacío:
`--with-drive-purchases --drive-policy-dir ...` usa el registro contra
la misma ficha y período oficiales si no hay manifiesto de captura.
Los clientes Drive-requeridos o pendientes quedan HOLD si falta su
captura/decisión. Una ruta de captura explícita sin manifiesto no se
sustituye silenciosamente por la política sola.

El capturador no interpreta los comprobantes al descargar. El cotejo
posterior utiliza los lectores nativos/QR y su cola de excepciones,
sin introducir automáticamente un comprobante Drive-only en una
liquidación. El acceso real mediante una sesión/credencial de lectura
aprobada y la descarga original de ARCA son dependencias operativas
separadas; el presente código se verificó con respuestas sintéticas
fieles al contrato v3 y no con credenciales ni documentos reales.
