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

## Worker programable de prueba

Ejecutar desde el repo, en un directorio temporal privado:

```sh
run_dir=$(mktemp -d)
python -m am_hub_fiscal_worker --db "$run_dir/fiscal-fixture-worker.sqlite3" --at 2026-12-21T09:00:00-03:00
python -m am_hub_fiscal_worker --db "$run_dir/fiscal-fixture-worker.sqlite3" --at 2026-12-21T09:00:00-03:00
```

Cada invocación hace un tick completo y sale. Un scheduler futuro puede invocar el mismo comando con ruta absoluta y sin `--at` (zona Argentina); **no se instaló ni programó ninguno**. La ventana configurable `--lead-days` usa días calendario respecto a la fecha ya resuelta en el insumo, no calcula feriados ni mueve vencimientos por su cuenta. Las obligaciones vencidas se muestran y no conservan un borrador activo. La salida JSON puede ser leída por un supervisor; «Escalado» es un estado local, no un aviso enviado.

La primera ruta automática prepara borradores sintéticos para Autónomos y Monotributo. `--contrast-iva-iibb` agrega el contraste de estados de IVA/IIBB, sin preparar salidas de esas rutas. La interfaz `EvidenceAdapter` explicita inventario y preparación; el único adaptador del ejecutable es `Fixtures`. No se admiten archivos de entrada, claves ni endpoints.

SQLite local: `current_result` guarda la decisión vigente, `event` la traza de transiciones, `local_output` una salida interna por obligación; `retry` conserva intentos y próxima fecha, y `checkpoint` impide sobrescribir resultados con cortes anteriores. `BEGIN IMMEDIATE` serializa dos procesos contra el mismo archivo; repetir el mismo corte y evidencia agrega cero eventos. Los fallos temporales simulados se reintentan con espera creciente y se escalan al límite. Escalado no se rearma automáticamente. No reutilizar un mismo diario para inventarios de prueba distintos ni sobre almacenamiento de red.

Contraste parcial local de noviembre: dos QR documentados para titulares distintos y con expiraciones distintas dieron «VEP existente · pago por verificar»; dos saldos a favor quedaron intactos, sin generar salida operativa. Se probaron los importes indicados solo de forma efímera; Git conserva únicamente valores ficticios alterados. Esto comprueba clasificación, no autenticidad de documentos, vigencia en red ni acreditación bancaria. El contraste no tomó fechas oficiales de esos expedientes.

El componente real aún no puede correr de punta a punta sin intervención: falta un canal oficial y habilitado para obtener evidencia por contribuyente (calendario vigente, cuenta corriente, acuse y estado de VEP) y, si se autoriza emitir en el futuro, un canal permitido de emisión/consulta con conciliación por referencia. La publicación del manual de SETIWS-PAGO-API no concede acceso a AM; no se comprobó canal disponible para AM ni se propuso automatizar el portal. No integrar hasta resolver la lista anterior y obtener aprobación expresa.

### Aceptación de horario y calendario

`python -m pytest -q tests/test_fiscal_worker_schedule.py` programa dos disparos con reloj de pared real mediante un scheduler efímero de Python. Cada disparo inicia un proceso CLI nuevo, sin Streamlit, y escribe su salida en el directorio temporal de la prueba. El reloj fiscal sigue fijado al mismo corte sintético para medir deduplicación: primer disparo 7 eventos, segundo 0; mismo diario, tres borradores y estados actuales (incluidos vencidos). No queda un servicio ni una tarea del sistema instalada.

El catálogo compartido corrige la fila de IVA general 11/2026 (terminaciones 8–9) al 23/12 según RG ARCA 5934/2026 art. 1, punto 1.1. Añade exclusivamente los 48 grupos CM03 del período fiscal 2027, conforme al [anexo de la RG CA 14/2026](https://www.ca.gob.ar/resoluciones/resoluciones/gr/2026/2026-14.pdf#page=3), sin alterar diciembre 2026. Si la autoridad publica un corrimiento ulterior, hay que verificarlo y actualizar el catálogo; no se calculan fechas sin fuente. El worker de prueba conserva su calendario sintético independiente.
