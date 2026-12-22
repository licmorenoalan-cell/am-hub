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

### Canales de evidencia y separación del ejecutor

**Contrato en código.** `ReadOnlyEvidence` acepta una clave exacta (titular, impuesto, jurisdicción, período) y devuelve evidencia normalizada. `ReadGrant` ata esa clave, el canal, la fuente y la vigencia; sin coincidencia no hay consulta. `OfflineAcquisition` solo admite fuentes marcadas como fixtures. El enum de canales no registra ni habilita una API. El contrato no contiene métodos de emisión, presentación, pago ni correo. Los futuros CSV/PDF deberán tener procedencia, fecha de extracción, verificación de identidad/período y evidencia conservada de forma privada; importar nunca equivale a acreditar el pago.

**Canales confirmados por documentación pública, no por acceso de AM:**

- **ARCA:** [WSAA](https://www.arca.gob.ar/ws/documentacion/wsaa.asp) autentica aplicaciones y requiere asociar el certificado al web service de negocio; padrón/facturación son capacidades distintas de consultar deuda o estado de pago. [Catálogo](https://www.arca.gob.ar/ws/documentacion/catalogo.asp): WSCREATEVEP deprecado. [SETIWS-PAGO-API, p. 4](https://www.arca.gob.ar/ws/SETIWS-PAGO-API/Manual_para_el_desarrollador_setiws-pago-api.pdf#page=4): convenio vigente obligatorio. No se comprobó acceso de AM ni una API aplicable a su consulta CCMA/Cuentas Tributarias.
- **COMARB:** [SIFERE](https://www.ca.gob.ar/sifere) documenta DDJJ y Consultas con clave fiscal; esa documentación no acredita una API para que AM obtenga acuses/estado de contribuyentes. Evaluar primero exportación autorizada y comprobar permisos y condiciones de uso antes de considerar navegador.
- **ARBA:** [portal de agentes](https://web.arba.gov.ar/agentes) documenta servicios de ese rol y descargas; el [instructivo de DDJJ Web](https://www.arba.gov.ar/archivos/Publicaciones/Instructivo%20Presentacion%20Web%20DDJJ%20IIBB%20Periodicas%20y%20Anuales.pdf) documenta el flujo del contribuyente. No extrapolar servicios de agentes a consulta de acuse/boleta de un tercero.
- **AGIP:** [e-SICOL](https://www.agip.gob.ar/tramites/81?categoria=3) documenta el flujo web para contribuyentes locales, cuenta miBA y asignación del servicio. No se confirmó API de ese flujo ni autorización de automatización para AM.

**Arquitectura propuesta, no desplegada.** AM Hub muestra fecha, obligación, estado, origen y excepción; no ejecuta Chrome ni almacena credenciales. Un worker privado recibe trabajos acotados con clave canónica, revisión esperada e ID de ejecución, comprueba permiso vigente por contribuyente y devuelve solo resultado y referencia de evidencia. Un reintento vuelve a consultar identidad/período y reconcilia antes de considerar otra acción. Separar capacidad y permisos de lectura de cualquier escritura futura, que requiere otra autorización. Al perder sesión, pedir segundo factor o detectar cambios de interfaz, suspender, no rellenar ni navegar por aproximación. La suspensión es durable y requiere revisión; este piloto no ofrece un rearme productivo.

- **Local:** un equipo dedicado debe permanecer encendido y conectado, con perfil de trabajo separado y acceso otorgado por titular. El operador completa cualquier login requerido en ese entorno; no se usa el Chrome personal, no se exportan contraseñas, cookies o segundo factor, y la sesión puede vencer.
- **Nube privada/gestionada:** identidad de servicio aislada, perfil creado allí bajo autorización, sin copiar cookies de Mac. Requiere verificar condiciones de uso con cada organismo, entorno y permisos por contribuyente, allowlist de red, cifrado y control de acceso a evidencias, retención, auditoría sin secretos, revocación, alertas operativas, pruebas de cambios de interfaz y restauración. No hay runner público, servicios ni instalación programada en esta entrega.

**Prueba reversible:** `python -m pytest -q tests/test_fiscal_source_contract.py` (Playwright + Chrome; poner `CHROME_EXECUTABLE` si corresponde). Arranca su propio servidor en 127.0.0.1, programa dos ticks efímeros y crea un perfil temporal nuevo por consulta. Chrome solo admite navegación GET a las dos rutas de la obligación exacta dentro de la fixture; se rechaza tráfico web fuera de esas rutas. El portal emite una cookie ficticia e inocua para la descarga. El artefacto verificable incluye un QR deliberadamente no pagable; el diario retiene un hash, no el archivo, cookie, QR ni credenciales. Dos consultas iguales producen un evento. Login, MFA, UI cambiada o falta de permiso suspenden sin nueva descarga; un tick posterior no insiste. No hay lógica verificable contra portales reales.

### Circuito combinado de preparación

`python -m scripts.fiscal_intake_smoke --work-dir "<directorio temporal existente>" --chrome "<ruta Chrome>"` crea o vuelve a leer la carpeta `entrada-fixture`, usa el diario SQLite de prueba y devuelve un JSON con expedientes y excepciones. El importador solo admite envoltorios JSON **de prueba** con la marca AM-HUB-FISCAL-FIXTURE-1 e identidades ficticias reservadas; no lee PDFs/CSV reales ni acepta un archivo de carga fiscal. El CUIT, período y régimen se cruzan con el inventario; en F.2051/CM03 también se cruzan dentro de la transcripción. Copias exactas se deduplican por hash; versiones distintas se suspenden antes de cualquier consulta.

- **F.2051** ([guía Portal IVA](https://serviciosweb.arca.gob.ar/genericos/guiasPasoPaso/VerGuia.aspx?id=518)): se reutiliza el extractor de AM Hub para un expediente con resultado explícito y conciliado. Un saldo técnico ARCA no se toma como importe a pagar. El acuse debe existir por separado; una vista previa nunca acredita presentación.
- **CM03** ([guía de SIFERE](https://www.ca.gob.ar/descargas/faqs/sifere/76_sifere_web_pasos_ddjj.pdf)): se cruza la fila TOTALES con el total declarado. Si hay mezcla de saldo a pagar y a favor sin detalle conciliado, se suspende. No se genera un TXT de carga.
- **CCMA**: la fixture normalizada valida aporte de Autónomos y los tres componentes de Monotributo contra el saldo y total informados. No afirma que sea el layout oficial. No infiere ausencia de VEP ni acreditación de pago; el caso Monotributo llama al navegador ficticio exclusivamente con permiso exacto.

La salida conserva separado **preparado**, referencia del **acuse** ficticio, **VEP** documentado y **pago** acreditado. El original permanece en la carpeta de entrada; el diario conserva hash y referencia del acuse, no copia un documento a producción. SETI queda **bloqueado incluso con los cuatro requisitos simulados**. Los requisitos auditables se basan en el [manual oficial, pp. 4–6](https://www.arca.gob.ar/ws/SETIWS-PAGO-API/Manual_para_el_desarrollador_setiws-pago-api.pdf#page=4): convenio del organismo solicitante vigente, WSAUTH y habilitación, CUIT del organismo representado con relación válida (distinto del contribuyente), y especificación Osiris por tipo de pago. No se construyen requests, no se guardan credenciales y no se asume que un estudio pueda usarlo. Próximo paso: conseguir muestras oficiales anonimizadas con acuses aceptados y especificación de layouts antes de habilitar importación real.

### Archivos de carga: subconjuntos cotejados offline

- **CM03**: el [diseño oficial de importación XML](https://www.ca.gob.ar/descargas/faqs/sifere/importacion_xml_sifereweb.pdf), enlazado desde la [FAQ de COMARB](https://www.ca.gob.ar/preguntas-frecuentes/sistemas/sifere/sifere-web-ddjj/cuales-son-las-ventajas-del-armado-de-un-archivo-xml-o-excel), muestra cabecera, facturación y actividades. El XML es un insumo para **Actividades por Jurisdicción**, no una DDJJ completa ni un acuse. No incluye el código de jurisdicción: el manifiesto lo vincula al archivo y el operador debe cotejar la pantalla de destino. El subconjunto admite art. 2, tratamiento 0, coeficiente y alícuotas validados, sin ajustes, exentos ni deducciones. Concilia facturación de control y bases atribuidas; rechaza toda deducción en este layout, incluidas duplicadas. Se valida estructura y valores contra el ejemplo documentado; no se encontró XSD oficial en esa publicación ni se probó la aceptación del portal.
- **IVA Simple**: [especificación ARCA, sección 1](https://www.arca.gob.ar/iva/documentos/LID-Ajustes-y-otros-conceptos-para-generar-la-DJ.pdf#page=3), solo operación 3 (exento o no gravado, excepto exportaciones). CSV de ocho campos con punto y coma, coma decimal, subtotal independiente, sin encabezado ni columnas inventadas. No contiene CUIT/período; se vinculan en el manifiesto y se deben verificar en destino. Es un insumo de **Apertura otros conceptos**, no el F.2051 final.
- **Retenciones F.2051**: [especificación de importaciones, p. 2 y tabla de comprobantes](https://www.arca.gob.ar/iva/documentos/F2051-IVA-especificacion-de-importaciones.pdf#page=2). CSV de nueve campos, fecha ISO, punto y coma y coma decimal, distinto de TXT de comprobantes/alícuotas. Solo fixture de retención común 767, factura, sin intermediario, mismo mes y código de régimen sintético que NO acredita vigencia ni existencia real. Rechaza certificados duplicados. El caso de control tiene saldo técnico 350,00 y saldo final 231,65; no son intercambiables, no implica que la fórmula simplificada sirva para otras liquidaciones. El acuse se trata por separado.
- **CCMA**: la [guía pública](https://serviciosweb.arca.gob.ar/genericos/guiasPasoPaso/VerGuia.aspx?id=100) confirma el servicio interactivo, no un diseño de exportación/importación utilizable. No se agregó formato real ni se usaron archivos de clientes.

**SIRCIP** inició el 01/12/2026 con Chaco, La Pampa, Río Negro, San Juan, Santiago del Estero y Tierra del Fuego según el [anexo de la Disposición de Presidencia 13/2026](https://www.ca.gob.ar/resoluciones/resoluciones/disposiciones_presidencia/2026/2026-13.pdf#page=3). No extrapolar a noviembre ni habilitar reglas SIRCIP en este piloto.

Agregar `--load-layouts` al comando de prueba para dejar XML/CSV **con identidades deliberadamente inoperables**, y hashes/manifiestos en el JSON de salida. No tocar infraestructura ni configurar banderas en producción: el exportador exige modo fixture y rechaza CUIT reales.

**Activación futura y reversible:** (1) validar por separado layout, permisos del servicio y una muestra anonimizada con resultado oficial por cliente/impuesto; (2) habilitar solo preparación en una lista autorizada por CUIT, período, régimen y jurisdicción, con interruptor general apagado por defecto y expiración de permisos; (3) correr en paralelo contra el procedimiento manual, comparar totales y revisar el manifiesto y pantalla de destino antes de autorizar otra prueba; (4) ante diferencia o cambio de layout, quitar esa obligación de la lista, bloquear la salida y conservar traza y original privados. La lista productiva todavía no existe. Ninguno de esos pasos autoriza presentar, emitir, pagar ni enviar.

### Aceptación con muestra sanitizada y replay CCMA

Un respaldo local F.2051 permitió comprobar en memoria los rótulos de período, retenciones, saldo técnico y libre disponibilidad; no se guardaron valores, identidad ni documento. Es una impresión, no una muestra del archivo de carga. El XML de actividades y el CSV de retenciones siguen contrastados con los diseños oficiales de COMARB y ARCA de la sección anterior, no con importaciones aceptadas en vivo. No se encontró en la carpeta autorizada un extracto CCMA ni un archivo real de carga CM03 apto para contrastar.

`python -m scripts.fiscal_ccma_capture --slot 3` acepta por stdin una transcripción **de un solo período y solo del subtotal de componentes**: por ejemplo, `{"regimen":"MONOTRIBUTO","componentes":{"impositivo":"100.00","previsional":"200.00","obra_social":"300.00"},"total":"600.00"}`. Conciliá primero el original de forma privada. No enviar CUIT, nombres, referencias, fechas, intereses ni texto libre; el capturador rechaza campos extra y sustituye importes por valores ficticios manteniendo solo el patrón cero/no cero. Devuelve el sobre de prueba con período y titular ficticios; no acredita ausencia de VEP, intereses, saldo actualizado ni acreditación. No usar texto real como argumento del shell ni guardar transcripciones reales en Git.

`python -m scripts.fiscal_intake_smoke --work-dir <carpeta-local-de-prueba> --load-layouts`: Autónomos (aporte conciliado + constancia separada del portal local de que no hay volante) llega a un borrador interno sin identificador de VEP; Monotributo (tres componentes + QR ficticio ya documentado) no duplica ni marca pago. Repetir valida el mismo diario sin agregar eventos. La vista local sigue en **Liquidaciones → Piloto fiscal · simulación** y no acepta documentación real.

Para el próximo contraste se necesita: un extracto CCMA sanitizado que identifique régimen, período, componentes (capital e intereses separados), corte, deuda y estado de pago, más una consulta separada de existencia/estado del VEP; y un archivo de carga CM03/F.2051 sanitizado acompañado de su control de totales y evidencia de aceptación autorizada. Aun con esas muestras, el permiso para consultar o emitir realmente debe verificarse por separado.

### Programación por tarjeta: validación aislada, no operación productiva

`am_hub_fiscal_card_schedule.py` exige alcance por ID de ficha y de tarjeta. La tabla de clientes actual no tiene ID propio: el preview de registros existentes ancla primero el ID de ficha, exige cuenta exacta, única y activa y compara el CUIT de la ficha con el CUIT previamente autorizado. El CUIT no se devuelve ni se escribe en el diario. No unir alias ni seguir automáticamente altas, renovaciones de tarjetas, cambios de nombre o cambios de CUIT: primero se revalida el alcance. Solo tarjetas abiertas recurrentes con serie y metadata fiscal explícita entran; se excluyen duplicados, preventivas, períodos sin fecha verificada y fichas contradictorias. El catálogo suministra la fecha legal, no la fecha de la tarjeta. **Anticipos:** únicamente Ganancias persona humana con número/período reglamentario derivable de la metadata y fecha en el catálogo; no anticipos genéricos ni sociedades por inferencia.

En **Liquidaciones → Piloto fiscal → Ver cobertura de tarjetas recurrentes (prueba)** se ve el mapeo ficticio y los bloqueos. Ejecución local no interactiva:

```sh
python -m am_hub_fiscal_card_schedule --config /ruta/privada/scope.json \
  --db /ruta/privada/fiscal-fixture-card-DEMO-CUENTA.sqlite3 --slot HH:MM
```

La entrada tiene la forma que devuelve `demo_config()`: lista de IDs autorizados, ficha, proyección de tarjetas y booleano `enabled` (apagado por defecto en el ejemplo). El disparo de prueba espera al horario ART y termina; también admite `--at` con zona horaria. El diario SQLite privado se limita a un cliente ficticio, bloquea bases de otros modos, conserva estado actual, transiciones y bloqueos del alcance; un segundo disparo con la misma decisión no duplica eventos. Apagar el alcance retira las obligaciones del inventario actual. No toma capturas oficiales, no guarda datos reales ni programa un servicio persistente de producción. El estado «Evidencia incompleta» es correcto para una tarjeta sin extracto; completar el calendario no aprueba un borrador ni un trámite.

| Ruta | Verificado offline | Pendiente antes de habilitar lectura real |
| --- | --- | --- |
| ARCA IVA Simple | Proyección de tarjeta, catálogo, F.2051 y diseños de CSV documentados | Archivo oficial pertinente del mismo período y acuse separado, permisos de importación/consulta |
| ARCA CCMA | Proyección, replay de componentes y estado de VEP por separado | Extracto autorizado del mismo período y constancia separada del estado de pago y del volante, canal permitido |
| ARCA anticipos PH | Clave mes/anticipo y fecha del catálogo oficial | Importe en Cuentas Tributarias, corte, pago/VEP y permiso de lectura |
| COMARB | Proyección CM03 y XML de actividades, destino en preflight | Conciliación jurisdiccional y archivo/acuse aceptados del mismo anticipo |
| AGIP / ARBA | Proyección separada y calendario local donde existe fila verificada | Exportación/acuse local del mismo período y permiso de lectura; no hay conector operativo |

Una vez comprobadas esas entradas en paralelo al trabajo manual, hacen falta un alcance por ficha, IDs de tarjeta y período, el canal de lectura admitido, y una decisión de alojamiento para instalar el worker con un diario separado, monitoreo, revocación y reversión. Ni el piloto ni un alta de lectura autorizan emitir VEP, presentar, pagar o enviar correos.

**Control de dos alcances:** se verifican dos cuentas ficticias con el mismo impuesto/período, IDs de obligación y diarios distintos. Una tarjeta no enumerada queda fuera; enumerar una tarjeta de otra cuenta genera un bloqueo. El diario se vincula internamente a la identidad ficticia exacta y rechaza cambios de ficha o CUIT aun si se conserva su nombre de archivo; los diarios de prueba anteriores a este vínculo se conservan sin migrar y requieren un archivo nuevo. Deshabilitar A no modifica el diario B. Inventariar tarjetas reales es una verificación separada en modo lectura: contabilizar candidatas no equivale a autorizarlas ni incorporarlas al ejecutor.

**Datos mínimos para una futura validación de lectura:** alcance por ID de ficha y tarjeta, cuenta/CUIT verificado en privado y período/jurisdicción, fuente habilitada y corte exacto. CCMA y Cuentas Tributarias requieren importe/estado con el corte, pago acreditado y consulta separada de VEP (titular, período, red y expiración si existe). IVA, CM03 y regímenes locales requieren insumo, total de control y acuse de ese período por separado; Convenio también requiere jurisdicción. Sin fecha oficial exacta, vínculo no único, diferencias de importe, sesión requerida o evidencia faltante, detener y conservar motivo; no probar con el siguiente cliente ni deducir el estado del expediente.
