# Piloto fiscal sin ejecución

Ruta local: **Liquidaciones → Flujo de trabajo → Piloto fiscal · simulación**. Solo administración general. La vista toma exclusivamente fixtures, tiene un corte fijo y no recibe archivos ni datos reales. La descarga incluye las decisiones, referencias ficticias y una traza de revisión; no crea registros ni borradores en ningún sistema.

## Qué reutiliza

- **Liquidaciones:** `calcular_iva`, `calcular_iibb` y `calcular_iibb_convenio` de `am_hub_fiscal`. El CM03 se concilia por jurisdicción, no contra un pago agregado cuyo reparto se desconoce.
- **Tareas/recurrencias:** el mismo `resolve` de `am_hub_tax_calendar` que usa `siguiente_fecha_fiscal`. El piloto inyecta un calendario sintético y simula dos tarjetas iguales. No genera la próxima tarjeta ni usa fechas legales reales.
- **Aviso DDJJ/VEP:** los módulos existentes extraen datos declarados en documentos y preparan avisos; no certifican por sí solos que un pago se acreditó ni que un volante esté vigente. El piloto simula evidencia ya normalizada y un texto interno sin destinatario, PDF, QR ni enlaces de pago.
- **Auditoría:** producción registra actividad mediante `registrar_actividad`. Este flujo no lo llama: retorna ID estable, estado, motivo y revisión simulada para descargar; no deja una marca en la base ni en correo.

## Casos reproducibles

- Dos titulares separados, QR como modalidad y Banelco como red; el duplicado exacto no duplica la obligación.
- Monotributo mensual separado de deuda de octubre; no consolidar ni simular adhesión a planes.
- Autónomos Banelco reutilizable y Red Link expirado. Sin hora de expiración suficiente, el piloto no acepta como vigente un volante que vence el día del corte.
- IVA noviembre: saldo ficticio $11.000, acuse concordante y pago acreditado ficticio. IIBB local: $2.500 con y sin acuse. CM03: $1.200 en 901 conciliados y $2.300 en 902 bloqueados por diferencia de $1 con el acuse ficticio.
- El estado es evidencia, no sinónimo de fecha: legal y expiración se informan por separado. Una presentación, un VEP y un pago son comprobantes distintos.
- El ID de obligación es estable; la revisión se vincula al ID **y** a la versión de la evidencia, condiciones y corte. Cambiar importe, VEP, expiración, acuse o pago invalida la revisión; cambiar el orden o duplicar evidencia idéntica no.
- VEP **Nuevo**: fue emitido, pero no hay recepción confirmada por la red. Es distinto de ausencia y no habilita otra emisión. El adaptador ficticio simula perder la respuesta tras un éxito: una segunda instancia reconcilia por referencia y no vuelve a emitir si existe resultado o si sigue incierto (incluso si una consulta responde «ausente» tras un intento incierto). El diario y el estado remoto se serializan únicamente en memoria en la prueba.
- SIRTAC repetido entre dos fuentes se cuenta una vez solo con el mismo certificado normalizado, titular, jurisdicción, período e importe. Si falta identidad o hay diferencias, se rechaza la deducción hasta conciliar.

## Lista única de datos y verificaciones pendientes

1. Extracto histórico local autorizado o anonimizado: identificador estable por titular, impuesto, jurisdicción y período; vínculo a tarjetas exactas y correcciones de identidades ambiguas.
2. Calendario oficial con período, régimen, terminación, fuente y corrimientos; papeles fiscales con bases/coeficientes, acuse y desglose por jurisdicción cuando corresponda.
3. Evidencia de cuenta corriente fechada, saldo y estado de acreditación, detalle de deuda previa separado; inventario de VEPs con emisión, expiración y zona horaria, importe, red, modalidad, titular, estado y referencia. Definir tratamiento de pagos parciales, rectificativas y pagos agrupados.
4. Contrastar el motor con esos históricos de forma privada; validar extracción/correspondencia y un mecanismo durable de auditoría y deduplicación antes de evaluar integraciones. Portales, redes, QR reales, correo y envío no se probaron ni se conectaron. Cualquier activación, acceso o escritura futura requiere aprobación separada.
5. No contar con una API de emisión para enero: el [catálogo oficial de ARCA](https://www.arca.gob.ar/ws/documentacion/catalogo.asp) marca WSCREATEVEP como deprecado. El [manual de SETIWS-PAGO-API, p. 4](https://www.arca.gob.ar/ws/SETIWS-PAGO-API/Manual_para_el_desarrollador_setiws-pago-api.pdf#page=4) exige convenio de intercambio para el organismo solicitante. No verificamos que AM Consultora esté habilitada. Antes de cualquier integración, verificar acceso por escrito y probar la conciliación tras cortes en un entorno autorizado. No reintentar a ciegas.

Pruebas: `python -m pytest tests/test_fiscal_pilot.py tests/test_tax_calendar.py`; recorrido local con Chrome: `python scripts/editorial_local_smoke.py --fiscal-pilot`.
