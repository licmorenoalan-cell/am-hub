# Construir hechos fiscales desde el comprobante original

Este adaptador privado reduce la carga manual del paquete de recurrencia. No presume el concepto, actividad o crédito a partir del CSV oficial (no contiene el detalle de conceptos), nombre del proveedor, importe, QR o carpeta. Lee directamente el comprobante original PDF de texto nativo y coteja los hechos con el inventario oficial del mismo caso. Las facturas no verificables quedan como excepciones a resolver por el operador/capturador, no como preguntas automáticas al cliente.

## Qué automatiza y límites

- Factura A ordinaria en pesos, CAE, fecha, tipo, punto de venta, número, emisor y receptor exactos (roles impresos o QR real decodificado localmente; no se visita el enlace), y aritmética de cada línea: concepto, cantidad, precio, bonificación, neto, alícuota e IVA, total con IVA. Coteja todas las alícuotas/bases y los totales contra el comprobante y el ZIP raw oficial. Soporta el encabezado de ítems nativo y la continuación exacta y alineada de unidad «otras unidades». Copias idénticas de la misma identidad no se computan dos veces; copias contradictorias o incompletas no se eligen arbitrariamente.
- Ventas: con **una sola actividad vigente verificada** y un criterio permanente explícito, vigente y aprobado para esa actividad, concepto/operación de venta, clientes, tasas previstas y alcance de monto, propone automáticamente el débito de la venta actual. Los importes pueden variar si el criterio lo permite: jamás copia valores históricos. No elige alícuota por menor carga tributaria ni extiende una aprobación de un mes a otros.
- Compras: con criterio permanente comprobado de actividad, concepto/operación, proveedor y vínculo con el negocio, construye automáticamente los **hechos del comprobante** (incluidos bienes, servicios, bienes de uso, locaciones, o gasto no vinculado cuando esa circunstancia está explícitamente documentada). No decide crédito fiscal, inclusión o exclusión: esa decisión sigue en el circuito de recurrencia de tratamientos independientes y verificables. Una factura A, una actividad y un IVA no demuestran crédito computable.
- Requiere identidad y actividad/período exactos, registro y contexto normativo vigentes comprobados, regla explícita, y documento original completo. No interpreta fotos/QR sin texto de conceptos, facturas no ordinarias, notas de crédito, moneda extranjera, exentas/no gravadas, otros tributos, redondeos/estructuras discrepantes, filas sin documento o errores OCR como comprobantes verificados. Continúa las coincidencias exactas restantes y expone excepciones. Un documento Drive-only no se incorpora al libro ni crea filas oficiales.
- No adquiere documentos ni claves, ni valida vigencia de CAE ante ARCA, ni acredita disponibilidad de crédito, retenciones o historial de deducciones. La extracción desde los archivos ya obtenidos y el registro de criterios son pasos separados. Las condiciones de operación/negocio y las tasas/contexto permitidos deben provenir de una verificación vigente y criterio realmente aprobado; anclar bytes no autentica la fuente. Mantiene los escritores fiscales, DB, pagos, correos y VEP apagados. Sin dependencia de API paga (lector QR local opcional según `requirements-fiscal-drive-local.txt`).

## Reutilización de las políticas (una vez por patrón, no por comprobante)

La entrada privada tiene el mismo `scope: {client,profile,owner,period}`, `observed_on`, `profile` y `sources` de la revisión de recurrencia. Cada archivo se referencia por `{name,sha256}` apuntando a bytes privados reales (carpeta absoluta canónica 0700, archivos 0600; usar `read_private`, sin enlaces ni sustituciones). El paquete tiene además `role: admin_general`, `format`, `document_snapshot` y `policy`:

- Ventas: `format: AMHUB-IVA-SALE-FACTS-BUILD-1`; compras: `AMHUB-IVA-PURCHASE-FACTS-BUILD-1`.
- El snapshot privado `AMHUB-IVA-SALE-DOCUMENT-SNAPSHOT-1` o `AMHUB-IVA-PURCHASE-DOCUMENT-SNAPSHOT-1` tiene `format, scope, observed_on, coverage: complete|partial, documents`. Cada documento `{file:{name,sha256},mime}` es la captura original del caso. El adaptador encuentra automáticamente la fila oficial por identidad, sin lista manual de CUIT/importe/concepto. La metadata de cobertura es una afirmación de captura, no certificación externa: una carpeta incompleta o un documento sin texto nunca equivale a ausencia de comprobantes.
- Política ventas `AMHUB-IVA-SOLE-ACTIVITY-SALES-POLICY-1`: `subject:{owner,client,profile}, profile_revision, activity, approved_on, valid_from, valid_through, verification: explicit_scope_approved_sole_activity_sales, approval_evidence, criteria`. Un criterio fija `operation` (sale_goods, sale_services, sale_rental), `concept_templates, customer_mode (all_verified_customer_cuit|listed_customer_cuit), customers, allowed_rates, amount_mode, min_total, max_total, treatment_context_sha256`. La política de todos los clientes de la actividad debe estar expresamente aprobada, no ser el comportamiento por defecto.
- Política compras `AMHUB-IVA-PURCHASE-FACTS-POLICY-1`: mismas claves salvo `activity` global (cada criterio fija actividad vigente propia), `verification: explicit_purchase_operation_and_business_scope_reviewed`. Cada criterio tiene `activity, operation, business_link: business|non_business, concept_templates, supplier_mode: all_verified_supplier_cuit|listed_supplier_cuit, suppliers, allowed_rates, amount_mode, min_total, max_total, treatment_context_sha256`; no tiene tratamiento fiscal ni permite inferir crédito. La operación no vinculada exige `non_business_expense`.
- Conceptos literales exactos tras normalizar mayúsculas y blancos, no coincidencias difusas. Si la prueba de criterio recurrente incluye una fecha variable, admite las plantillas literales `{period}` (YYYY-MM), `{month_year}` (mes en castellano + año) o `{month_slash_year}` (MM/YYYY) correspondientes al período exacto. Ejemplo sintético: «Servicios profesionales {month_year}». No se generalizan importes, texto vacío o descripciones nuevas sin verificación.
- Cada modo de clientes/proveedores enumerados usa CUIT exactos. `allowed_rates` se fija en decimal de dos posiciones según criterio fiscal vigente (ej. `"21.00"`), no se deduce de la actividad ni de lo habitual. `amount_mode` es `explicit_variable_same_structure` con ambos límites nulos o `explicit_total_range` con límites de dos decimales. Solapamientos o cambios de tasa/monto respecto del criterio llevan a excepción.
- La prueba de aprobación es un registro separado `AMHUB-IVA-SOLE-ACTIVITY-SALES-APPROVAL-1` o `AMHUB-IVA-PURCHASE-FACTS-APPROVAL-1`, con `subject, profile_revision, approved_on, valid_from, valid_through, criteria_sha256` (JSON canónico de los criterios exactamente aprobados), `verification: explicit_standing_scope_reviewed, source_evidence` (archivo del criterio verificado). En ventas incluye `activity`. No se supera el control reutilizando el mismo archivo de aprobación de otra regla editada. Revisión de perfil/actividad/régimen/normativa diferente invalida la política previa; el operador revisa el cambio en las fuentes o criterios, no consulta al cliente por rutina.

Las pruebas sintéticas muestran los contratos completos y ejecutan los lectores reales de PDF y ZIP. No se guardan datos de clientes en el repositorio.

## Ejecutar

Propuestas de ventas (JSON privado con conteos, linaje y filas compatibles con el manifiesto, sin emitir el contenido documentario por defecto):

```sh
python -m scripts.fiscal_sale_facts --private-dir /ruta/privada/fuentes < /ruta/privada/ventas.json
```

Para avanzar directamente un manifiesto privado de preliquidación ya revisado:

```sh
python -m scripts.fiscal_sale_facts --private-dir /ruta/privada/fuentes \
  --prefiling-case-dir /ruta/privada/caso --prefiling-manifest manifiesto.json \
  --with-drive-purchases --drive-policy-dir /ruta/privada/politicas < /ruta/privada/ventas.json
```

Para expedientes con captura automática separada se agrega `--drive-capture-dir /ruta/privada/captura`; conserva los originales y el manifiesto generados por el adquisidor sin copiarlos. Un cliente con política estable explícita de solo fuentes oficiales no necesita manifiesto mensual Drive: basta `--with-drive-purchases --drive-policy-dir`. Si todavía no se definió su política o es obligatorio Drive sin captura, sigue HOLD. La opción Drive puede omitirse solo para el recorrido de propuesta sin cotejo de fuentes; se conserva HOLD de política no verificada. Devuelve el reemplazo **propuesto únicamente** de `classifications`: respeta las decisiones/holds actuales y agrega propuestas nuevas compatibles; deja compras y ventas no verificadas sin completar para el circuito de recurrencia y las excepciones. La validación completa usa placeholders de HOLD internos (no salen en el parche). El mismo gate documental de compras se aplica a las dos verificaciones si está habilitado; los bloqueos no se ocultan ni se toman como aprobación fiscal. No guarda ni modifica el manifiesto.

Hechos de compras (sin generar una clasificación fiscal):

```sh
python -m scripts.fiscal_purchase_facts --private-dir /ruta/privada/fuentes < /ruta/privada/compras.json
```

El operador/automatización puede materializar en privado los hechos normalizados, sin transcribir filas. Una sola llamada genera **ambos** conjuntos para el circuito de recurrencia si apuntan al mismo cliente/ficha/CUIT/período/perfil y los mismos archivos raw (el paquete del argumento es un nombre de archivo en el directorio privado):

```sh
python -m scripts.fiscal_purchase_facts --private-dir /ruta/privada/fuentes \
  --combine-sales-packet ventas.json --emit-private-facts < /ruta/privada/compras.json
```

Salida privada: `facts_document` compatible con el lector de recurrencia, reglas de tratamiento derivadas **solo para ventas** con criterio expresamente aprobado, propuestas/linaje de ventas y hechos/linaje de compras. El adaptador verifica directamente la identidad y los importes con los originales, no copia la fila oficial sin cotejo. Para recurrencia se conservan los hechos y reglas en archivos privados con sus hashes, y se añaden las reglas de compras o tratamientos históricos efectivamente verificados a nivel de ítem; sin esos antecedentes la compra sigue pendiente de determinar crédito. El JSON contiene datos normalizados de identidad/concepto y no debe salir a una conversación/grupo ni al repositorio. El modo explícito `--emit-private-facts` también funciona por separado en ventas o compras.

Estos comandos son una automatización de preparación documental, **no** un conector de extracción en vivo. Todavía requieren adquisición autorizada de originales/ZIP, registro vigente y criterio documentado. El alcance real de cada cliente y la disponibilidad de fuentes se comprueban antes de aplicar el flujo de un período cerrado. El siguiente paso operativo es automatizar esa adquisición y el readback de los antecedentes efectivamente tratados, con revisión humana únicamente si una excepción persiste tras la consulta de evidencia y normativa.
