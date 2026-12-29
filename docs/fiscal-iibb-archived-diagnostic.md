# IIBB — diagnóstico documental redacted de una evidencia archivada

**Siempre HOLD.** El operador ya puede invocar las dos comparaciones
archivadas desde el mismo CLI de revisión fiscal supervisada utilizado
para las otras rutas, sin recurrir a funciones sueltas ni promoverlas
a un aviso. Se agrega únicamente `--iibb-archived-diagnostic`; no
altera los modos anteriores. No consulta ningún portal, DB o buzón, no
emite ni presenta, no crea archivo/ZIP/aviso, no cambia tarjeta,
permisos ni flags. Devuelve JSON redacted por stdout, incluso cuando
la evidencia coincide. Que el proceso termine correctamente indica
que devolvió un diagnóstico, jamás aptitud fiscal.

## Operación privada

1. Seleccionar un solo expediente **histórico cerrado** previamente
   autorizado y revisar el alcance exacto y las huellas de sus
   fuentes originales/transcripción. El manifiesto de este modo
   es un alcance manual para el diagnóstico de bytes, **no**
   `alcance.json` de una ficha/tarjeta AM Hub; no certifica identidad
   real de una pantalla, ni concede permisos. En los dos expedientes
   históricos que motivaron este bloque no se dispone de una
   proyección/tarjeta fiscal de AM Hub confirmada; no se inventa
   ni se busca por coincidencias de CUIT. Sin el alcance manual
   completo el diagnóstico se detiene antes de leer fuentes.
2. Utilizar directorios absolutos, privados (0700, del operador),
   archivos regulares 0600 sin enlaces, sin copiar material real a
   Git y sin PII en la consola o historial de comandos. El manifiesto
   revisado se lee exclusivamente de stdin (puede provenir de
   un manifiesto privado ya revisado); no se persiste ni se devuelve.
   El lector verifica los roles, nombres base, extensiones, huellas
   distintas y límites, usa el helper protegido `read_private`
   existente y re-lee exactamente los bytes/pins tras comparar
   y antes de entregar resultados. Si cambian, quedan HOLD sin
   resultados parciales.
3. Usar exactamente un modo de comparación, con un manifiesto JSON
   de `format` = `AMHUB-IIBB-ARCHIVED-DIAGNOSTIC-1` y campos
   `route`, `scope`, `files` (sin claves adicionales, repetidas
   o faltantes). Las huellas son de los bytes efectivamente
   autorizados/revisados; no autentican emisor, clave fiscal o permiso.
   Las rutas y campos tienen la forma siguiente.

### Convenio Multilateral Art. 10

```sh
python -m scripts.fiscal_supervised_intake \
  --private-dir /directorio/privado/captura \
  --iibb-archived-diagnostic < /directorio/privado/manifiesto-revisado.json
```

No pasar `--replay-source-dir`. `route` es
`["IIBB","COMARB"]`; `scope` exige estas claves exactas:

| Clave | Dato de selector manual revisado |
| -- | -- |
| holder, owner_cuit | Titular y CUIT completo validable |
| period, filed | Mes histórico AAAA-MM, fecha de presentación AAAA-MM-DD |
| arca_transaction, sifere_transaction | Referencias distintas observadas en el listado |
| activity, sede | Código de actividad y sede que muestra el panel histórico |
| observed_at | Corte ISO AAAA-MM-DDTHH:MM:SS-03:00 |

`files` tiene un único rol `visible`, de tipo JSON, con
`name` (basename del artefacto) y `sha256` (64 dígitos hex
minúsculas del archivo completo); se lee en el directorio primario.
Ejemplo estructural sin datos de cliente:

```json
{
  "format": "AMHUB-IIBB-ARCHIVED-DIAGNOSTIC-1",
  "route": ["IIBB", "COMARB"],
  "scope": {
    "holder": "DEMO TITULAR",
    "owner_cuit": "00000000019",
    "period": "2026-10",
    "filed": "2026-11-15",
    "arca_transaction": "9999999990",
    "sifere_transaction": "9999999991",
    "activity": "123456",
    "sede": "902",
    "observed_at": "2026-12-20T11:00:00-03:00"
  },
  "files": {
    "visible": {
      "name": "visible-ui-transcription.json",
      "sha256": "REEMPLAZAR_POR_HUELLA_REVISADA"
    }
  }
}
```

El ejemplo no es un manifiesto válido hasta reemplazar la huella por la
real revisada de la transcripción sintética/autorizada correspondiente.
El modo compara el contexto visible histórico 901/902 y panel País
Art. 6–13. Solo expone coincidencias, conteos y el indicador de base
positiva con alícuota cero reportada. No es un original ni acuse
nativo, no demuestra tratamiento de exención, tampoco acredita
transacción propia de los paneles. Todo lo que falta se mantiene HOLD.
Ver [contrato de transcripción](fiscal-cm03-art10-visible.md).

### ARBA local: contraste acumulado vs período

```sh
python -m scripts.fiscal_supervised_intake \
  --private-dir /directorio/privado/original-y-acuse \
  --replay-source-dir /directorio/privado/captura-cuenta \
  --iibb-archived-diagnostic < /directorio/privado/manifiesto-revisado.json
```

`route` es `["IIBB","BUENOS AIRES"]`; `scope` exige
`owner_cuit, period, expected_reference, expected_due, expected_filed,
observed_at`. Fecha de vencimiento y de envío en AAAA-MM-DD; corte
de observación con offset ART como arriba. `files` exige exactamente
`ddjj` y `acuse` (PDF separados, en primario), `account` (JSON
de observación revisada en el segundo directorio privado distinto);
cada uno con `name` y `sha256` independientes. No rellenar
los campos mediante un documento distinto ni reconstituir un DDJJ
o acuse faltante.

Ejemplo estructural ficticio (con huellas que deben sustituirse):

```json
{
  "format": "AMHUB-IIBB-ARCHIVED-DIAGNOSTIC-1",
  "route": ["IIBB", "BUENOS AIRES"],
  "scope": {
    "owner_cuit": "00000000019",
    "period": "2026-11",
    "expected_reference": "999999990",
    "expected_due": "2026-12-29",
    "expected_filed": "2026-12-03",
    "observed_at": "2026-12-29T10:00:00-03:00"
  },
  "files": {
    "ddjj": {"name": "ddjj.pdf", "sha256": "REEMPLAZAR_HUELLA_DDJJ"},
    "acuse": {"name": "acuse.pdf", "sha256": "REEMPLAZAR_HUELLA_ACUSE"},
    "account": {"name": "visible-account.json", "sha256": "REEMPLAZAR_HUELLA_CUENTA"}
  }
}
```

El reporte separa coincidencia de débito, tres rubros (R/B/P), suma y
saldo firmado del período, y aritmética de pantalla de la cuenta;
marca si difiere el crédito mostrado, si la discrepancia es compatible
con el truncamiento observado y si el acumulado difiere. El comparador
subyacente mantiene las diferencias exactas solo dentro del contexto
privado: stdout indica que están retenidas y jamás las imprime. La
deuda observada bajo evento PLAN DE PAGOS se trata separada, sin
netear ni imputar. No certifica saldo disponible, identidad completa
de cuenta basada solo en cuatro dígitos de CUIT ni alcance
independiente de transacción o arrastre. Ver
[contraste documental ARBA](fiscal-arba-balance-contrast.md).

## Qué sale de la revisión

- `mode`, ruta, conteo de roles y relectura de huellas; estado
  diagnóstico específico, observaciones exclusivamente booleanas o
  conteos/rótulos fijos y `holds` con códigos exhaustivos permitidos.
  Próxima evidencia necesaria para poder avanzar.
- `disposition="HOLD"`, `calculation="HOLD"`, todas las banderas
  de autoridad/identidad/autenticidad/acción, cálculo, aviso y deuda
  disponibles falsas y `external_actions=0`, siempre.
- Nunca CUIT, nombre, período/fechas, actividad exacta, referencias,
  hashes, nombres/rutas de archivos, notas humanas, valores monetarios
  o documentos. Proyección explícita (no volcar la salida completa
  del comparador). Una nueva bandera de autoridad o acción anómala,
  texto no permitido, clave faltante o pin inconsistente bloquea
  la entrega. Códigos de error fijos, sin excepciones ni datos
  privados.
- La invocación no se mezcla con ningún modo de aviso, dossier,
  pago, IVA, captura de Drive ni otro flujo fiscal por flags. Los
  modos existentes mantienen su comportamiento. El control
  ARBA de conflicto previo del aviso sigue intacto.
- **Siguiente puerta operacional:** antes de conectar este
  diagnóstico con una obligación real, verificar la proyección
  exacta y única de tarjeta/ficha/período/ruta, originales y
  cobertura independiente, situación fiscal vigente y revisión
  autorizada. Una transcripción visible insuficiente no se
  promueve ni se reemplaza por un PDF inventado. No queda
  ningún escritor autorizado ni se configura integración externa.

Pruebas focales:
```
python -m pytest -q tests/test_fiscal_iibb_archived_diagnostic.py \
  tests/test_fiscal_cm03_art10_visible.py tests/test_fiscal_cm03_art10_rehearsal.py \
  tests/test_fiscal_arba_balance_contrast.py tests/test_fiscal_iva_historical_replay.py \
  tests/test_fiscal_iva_prefiling_readiness.py tests/test_fiscal_iva_accepted_book_replay.py \
  tests/test_fiscal_supervised_intake.py
```

Además se ejecutó privadamente el mismo entrypoint contra los dos
expedientes exactos ya revisados: contraste visible histórico COMARB
y original/acuse más cuenta ARBA. Ambos emitieron HOLD redacted,
identificando respectivamente coincidencia contextual y conflicto
del crédito acumulado. Se comprobó también la negativa por alcance
selector faltante; los archivos originales permanecieron intactos.
