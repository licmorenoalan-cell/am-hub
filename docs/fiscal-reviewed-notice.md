# Expediente archivado → revisión privada de aviso → control del buzón

Este recorrido une los cotejos de IVA, ARBA, Convenio y CCMA con el formato
de aviso existente de AM Hub. **No abre ARCA/ARBA/SIFERE/Zoho, no crea
borradores ni DDJJ/VEP, no paga, no firma, no envía ni modifica tarjetas.**
No es una orden de ejecución ni una autorización de lectura. Probar solo
con archivos ficticios hasta obtener alcance individual del operador.

## 1. Alcance y documentos privados

Usar exclusivamente una carpeta absoluta 0700, del operador, fuera de Git;
todos los archivos 0600, sin enlaces. La selección exacta de tarjeta, ficha,
CUIT, período, obligación, secuencia, referencia ya presentada/emitida y
revisión de agenda vive en el `alcance.json` del
[circuito supervisado](fiscal-supervised-release.md). La versión revisada
se vuelve a resolver antes de entregar cualquier resultado. El hash
`scope_sha256` del reporte liga también cuenta, ficha y nombre exacto;
no es un permiso ni una firma.

| Ruta | Evidencia archivada admitida para este paquete |
| --- | --- |
| IVA a pagar original | `ddjj.pdf`, `acuse.pdf`, `sct.pdf`, `vep.pdf` e `iva-pago.json` del [cotejo IVA](fiscal-iva-payable-handoff.md); VEP distinto de la DDJJ y vencimiento vigente. |
| IVA saldo a favor | F.2051 y acuse originales, saldo final no técnico, más observación independiente SCT. Un cero IVA sin layout comprobado no se interpreta. |
| ARBA crédito o cero | R-606M original y acuse con saldo conciliado, renglón secundario cero según layout (en el resumen con anexo, excedente cooperativa), más observación independiente ARBA. |
| CM03 cero | DDJJ original completa F.5866 presentada y ticket separado F.5866 v600; se cotejan CUIT, período, transacción y fecha/hora exactas, posteriores al cierre y no posteriores a la observación. El encabezado de las seis columnas monetarias debe corresponder al layout revisado; se concilian los seis agregados y se exige toda la tabla monetaria cero, sin compensar jurisdicciones. SIFERE Mensuales/Pagos solo corroboran declaración y movimientos, no saldo provincial. Se requieren constancias independientes de todos los fiscos; las observaciones incompletas no habilitan un candidato. |
| Monotributo/Autónomos | `ccma.pdf`, VEP ya emitido `vep.pdf`, QR existente `qr.png` si corresponde, y `ccma-review.json`. Se reutiliza el [cotejo CCMA](fiscal-ccma-one-case.md) de componentes, importe, estado, expiración, PDF/QR y captura. |

Cuando el R-606M original trae «ver hoja 2», se admite únicamente el
resumen de dos páginas con su anexo oficial de actividades. Se exige
misma identidad, referencia, período, estado original/cerrado y las cuatro
fechas en ambas hojas; la fecha de envío acredita la presentación, no la
de expedición de una reimpresión. El vencimiento impreso debe coincidir
con la agenda revisada; la presentación debe ser posterior al cierre del
período y la expedición no puede superar el corte observado (una
presentación tardía legítima no se rechaza por su fecha). Se acepta el
orden exacto de encabezados y campos de este layout, sin filas sobrantes
ni datos conflictivos. La fila principal repetida en el anexo no se suma
dos veces. Se concilian las cuatro columnas y cinco filas de deducciones,
las bases, alícuotas e impuesto de cada actividad conforme a la
truncación a un decimal constatada en el layout revisado; no se presume
alícuota fiscal correcta, mínimo ni excepciones legales no documentadas.
Una base positiva a tasa cero contradice el subtotal cero de exentos/tasa
cero de este layout y requiere revisión; un renglón base e impuesto cero
no agrega un importe exento ni altera las sumas.
Se concilia saldo del período menos crédito anterior con saldo acumulado
con su signo y se requiere saldo excedente cooperativa cero;
layouts con bases exentas/no gravadas, compensaciones, otros créditos,
formatos monetarios mal agrupados, anexos adicionales o ambiguos quedan en
revisión. El acuse separado exige encabezado oficial de constancia,
Original, Mensual y Obligación Principal, no estados pendientes ni texto
personal adicional fuera del layout. El acuse no imprime nombre: el
vínculo externo de identidad es por CUIT exacto y transacción, no un alias. Las dos páginas originales se conservan con una sola
huella del PDF completo. Acuse separado de una página y saldo corriente
independiente siguen siendo obligatorios; esto no habilita correo/IIBB.

La DDJJ CM03 revisada puede omitir versión en su encabezado; si la imprime, debe ser la misma v600 acreditada por el ticket. Ambos documentos requieren fecha y hora completas. Layouts históricos con campos no verificables, estados desconocidos, versión distinta, fecha/hora contradictorias o encabezados incompatibles quedan en revisión; no se completan datos por inferencia.

No se admite rectificativa ni expediente vencido en este paso de aviso.
ARBA/CM03 a pagar, CM03 con saldo o créditos mixtos, AGIP, otros
layout/medios de pago no comprobados y anticipos quedan en revisión humana;
no se extrapola el parser IVA ni se inventa un volante. CCMA sin deuda
no genera candidato VEP. El expediente histórico puede cotejarse por el
CLI anterior sin preparar un aviso actual.

Para IVA saldo a favor y ARBA sin deuda admitidos,
`saldo-review.json` tiene exactamente `scope_sha256, source, observed_on,
balance_kind, amount, payment_status, sha256`; `source` SCT / ARBA,
`observed_on` AAAA-MM-DD, `balance_kind` credit o zero y `amount` importe
no negativo decimal de dos posiciones (123.45, sin moneda);
`payment_status` = no_debt_observed solo si revisado así, y `sha256` es la
huella de la constancia independiente `saldo.pdf`. La constancia SCT/ARBA queda privada. El operador transcribe un saldo
y estado observados, no una certificación automática de portal ni de pago.

Para Convenio CM03 cero se exige el expediente distinto `comarb-review.json`
con `scope_sha256, monthly, payments, balances`. No hay fallback al antiguo
`saldo-review.json` de origen SIFERE. Cada observación contiene
`source, cuit, period, observed_on, sha256` y corresponde al mismo alcance;
la huella debe ser distinta de las demás y de la DDJJ/acuse. `monthly` es
nulo o añade `transaction, sequence, jurisdictions`, con fuente
`SIFERE_DDJJ_MENSUALES` y `sifere-mensuales.pdf`; debe abarcar todos los
códigos de la declaración revisada. `payments` es una lista de entradas con
`jurisdiction, status`, fuente `SIFERE_PAGOS`, `sifere-pagos-<código>.pdf`.
Un listado vacío observado se registra como `no_movements_observed`, jamás
como pagado; los movimientos registrados requieren revisión. `balances`
es una lista por FISCO con `jurisdiction, balance_kind, amount` y
`saldo-provincial-<código>.pdf`. Fuente interna: AGIP (901), ARBA (902),
API_SANTA_FE (921, organismo, no API técnica). FISCO_<código> para los otros
emisores es solo una etiqueta de candidato pendiente de verificar autoridad,
jamás prueba de saldo. Ninguna etiqueta autentica un PDF ni confirma un portal. El
operador debe verificar titular, mes, emisor, corte y saldo de la constancia
oficial existente. Los códigos 901–924 corresponden a la tabla de COMARB
([RG 15/2023](https://www.ca.gob.ar/comarb-generales/download/247-2023/8426-2023-15)).
Véase [criterio oficial de estados y deudas SIFERE](https://www.ca.gob.ar/descargas/faqs/sifere/evento_85_estados_ddjj_y_deudas.pdf).
SIFERE no sustituye a un fisco local. No se generan liquidaciones para
obtener el saldo. Sin todos los fiscos, el estado permanece desconocido o
parcial; sin corroboración Mensuales/Pagos permanece pendiente. Ningún
estado acredita pago ni autoriza VEP, DDJJ o borrador. Los nuevos
respaldos se guardan y cotejan privadamente, nunca se adjuntan al aviso.

La revisión **real** deja los respaldos provinciales como
`issuer_layout_review_pending` hasta probar un formato independiente del
emisor; ninguna declaración de operador o huella por sí sola puede convertirlos
en saldo cero. Se rechazan textos identificables como DDJJ/acuse/SIFERE incluso
si se reexportaron con otra huella. Si el fisco aún no está identificado,
`issuer_not_validated`. La prueba sintética aislada acepta únicamente un
formato ficticio exacto y un CUIT ficticio; tal formato se rechaza en modo real.
Las observaciones SIFERE reales quedan también pendientes de validación de
su formato; no deben confundirse con una comprobación de portal.

| Estado de supervisión | Interpretación |
| --- | --- |
| `unknown` | Sin documento válido de la fuente exacta; no se acredita saldo/pago. |
| `operator_attestation_review_pending` | Transcripción Mensuales con respaldo, layout real pendiente. |
| `operator_reported_no_movements_observed_pending_layout` | Operador informó lista Pagos vacía; no significa pago ni deuda cero. |
| `issuer_not_validated` | Emisor aún no verificado, aunque haya candidato documental. |
| `issuer_layout_review_pending` | Emisor nombrado pero formato independiente aún no verificado: no es un saldo. |
| `review_partial_provincial_balances` | Solo parte del inventario tiene saldo conciliado en el contrato ensayado. |
| `recover_sifere_corroboration` | Fiscales independientes completos en el ensayo; falta Mensuales/Pagos. |
| `review_provincial_balance_conflict` | Saldo provincial no es el cero declarado; revisar sin compensar ni pagar. |
| `documentary_match` | Todos los controles documentales del ensayo coinciden; ningún permiso fiscal o de correo. |

El contrato de navegación `fixture_read_path` solo acepta los caminos
sintéticos DDJJ→Mensuales y Pagos con operaciones de vista/impresión o
descarga admitidas; no es una conexión a SIFERE. No habilita SIRPEI ni
pantallas desconocidas. El servicio de consultas puede tener acciones de
escritura; ver [SIRPEI Alícuotas y Coeficientes](https://www.ca.gob.ar/preguntas-frecuentes/sistemas/sirpei/que-ocurre-si-una-jurisdiccion-no-informa-la-exencion-exclusion-de-un-contribuyente).
La autorización de acceso al organismo y la verificación de rutas reales
son pasos separados.

Para CCMA, `ccma-review.json` contiene exactamente `scope_sha256,
observation, components, voucher` con los mismos datos del módulo
`am_hub_fiscal_ccma_notice.prepare`. `voucher` contiene referencia, CUIT,
período, impuesto, importe, red, medio y huella QR; los bytes `pdf`/`qr`
se leen de los archivos existentes, no del JSON. El respaldo de la cuenta
corriente no es un adjunto de correo; nunca se agrega historia de deuda
al aviso. QR y VEP son observaciones enlazadas por el operador, no una
verificación de un QR bancario por el software.

## 2. Destinatario, contenido y anexos

`notice-target.json` es la selección independiente del destinatario
previsto por el operador: `scope_sha256, account_id, sender, recipient,
reviewed_at` en ISO 8601 con zona, del mismo día ART y hasta 15 minutos
de vigencia. Un solo destinatario, distinto del remitente, un buzón exacto.
No se consulta la libreta ni se busca otro contacto: verificar ambos
según autorización separada antes de preparar la selección.

El módulo utiliza el compositor existente de avisos: asunto, resultado,
detalle, fechas legales/expiración VEP separadas, adjuntos PDF originales e
ICS de vencimiento cuando corresponda; nunca incluye calendario de pago
para crédito/cero. CCMA conserva el VEP y QR ya emitidos como anexos
previstos, no adjunta el extracto privado. El candidato es **sin firma y
sin permiso de correo**: la firma final y el soporte de adjuntos deben
cotejarse separadamente con el escritor restringido. IIBB/CCMA quedan
en revisión de soporte del escritor, incluso si todos los archivos se
cotejan; no se habilita una ruta real de borrador.

## 3. Control independiente de avisos anteriores

Con autorización específica para el buzón y obligación exactos, el
operador debe buscar en **Borradores y Enviados**, no solo por el asunto
literal nuevo. Incluir todas las posibles coincidencias de obligación,
período y cliente aunque tengan asunto anterior o adjuntos distintos.
Cada revisión debe incluir capturas privadas separadas y distintas
`drafts-review.pdf` y `sent-review.pdf`. No declarar revisión completa si
páginas, filtros, identidad, período o búsqueda quedan inciertos.

`mailbox-review.json` contiene exactamente `scope_sha256, content_revision,
account_id, sender, recipient, reviewed_at, drafts, sent`. Cada carpeta
tiene `scope = obligation_period_all_relevant_results`, `complete` booleano,
`possible_matches` lista de IDs de mensajes encontrados (incluso posibles,
no solo los idénticos) y `sha256` de su respaldo archivado. Revisión con la
misma ventana de 15 minutos y día ART. Una posible coincidencia enviada
bloquea. Un borrador existente lleva al control de su ID y relectura,
jamás a otro POST; varios son ambiguos. Una revisión incompleta bloquea.
No inferir que falta un aviso solo por ausencia del ID local.

Sin coincidencias observadas en ambas carpetas y todos los vínculos
comprobados, se obtiene un candidato privado para revisión de una futura
autorización de borrador. Eso **no autoriza** el escritor: la orden
independiente debe revisar el contenido final incluida la firma, el
buzón/destinatario, huellas de anexos y situación actual, autorización
revocable y control de duplicados vigente. Los hashes no acreditan por
sí solos la autenticidad de la observación humana del portal o buzón.
Una revisión histórica tampoco acredita situación actual.

## 4. Entradas locales (siempre modo seguro)

CLI solo de lectura, con fecha de revisión explícita:

```sh
python -m scripts.fiscal_supervised_intake \
  --private-dir /ruta/autorizada --notice-review-at AAAA-MM-DDTHH:MM:SS-03:00
```

El reporte no contiene CUIT, importe, destinatario ni IDs de mensajes;
devuelve estado y huella de revisión, sin escribir archivo alguno.
Un informe anterior no se reutiliza como orden.

El bloque visual usa la vista de **Liquidaciones → Piloto fiscal ·
simulación → Revisar aviso privado de expediente archivado**, únicamente
si existe `AMHUB_FISCAL_LOCAL_CASE_DIR` para una carpeta preseleccionada
y `AMHUB_FISCAL_LOCAL_NOTICE_REVIEW=1`, en instancia privada y
autenticada de administración general ligada a `127.0.0.1`. No configurar
en producción, túnel, proxy o servicio compartido. La descarga del ZIP
privado muestra asunto, destinatario, HTML **NO ENVIAR** y manifest
sin permiso; no genera un .eml ni orden firmada. Nada de la captura
fiscal/buzón se comparte en ese ZIP. El reporte y los documentos se
cotejan nuevamente en cada revisión; bytes alterados invalidan el sello.

El bloque **no configura** una consulta real, no permite escritura de
Zoho ni nueva presentación/pago. Todas esas banderas siguen OFF; no se
instala scheduler, credencial, tabla o servicio. Una revisión por cliente
o permiso futuro se pide separadamente.
