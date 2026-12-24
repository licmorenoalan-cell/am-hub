# Primer cliente: habilitar lectura fiscal, no ejecución de trámites

**Decisión actual: NO-GO en producción.** El piloto y las comprobaciones documentales en la Mac no demuestran que exista una vía autorizada de consulta, un inventario completo del cliente ni una fuente suficiente para obtener evidencia actual. No activar ninguna automatización real a partir de los resultados ficticios.

## Puertas de aceptación

1. **Alcance autorizado:** aprobar un cliente activo, ID de ficha, coincidencia cuenta/CUIT en privado, IDs de las tarjetas y régimen/jurisdicción/período exactos. Si cambia cualquiera o la ficha no es única, suspender. Una tarjeta recurrente no autoriza una consulta.
2. **Canal permitido de solo lectura:** verificar con el organismo y con el titular qué permiso habilita exactamente el lector. No almacenar secretos en AM Hub ni reutilizar la sesión personal. Sesión vencida, MFA, CAPTCHA, cambio de pantalla o permiso incierto: detener y pedir intervención por canal interno.
3. **Fuentes independientes:** una fecha exacta de calendario oficial con eventuales corrimientos; evidencia de obligación y acuse cuando aplica; constancia separada de VEP/boleta y de imputación del pago. No comparar una deuda histórica con una cuota vigente. Ante falta o contradicción queda «Revisión humana requerida»; no emitir, presentar, pagar, ni avisar.
4. **Primera corrida controlada:** ejecutar una sola obligación en paralelo al procedimiento manual y contrastar CUIT, período, secuencia, jurisdicción, importes y estado con el contador. Resultado firmado internamente; si hay diferencias, no habilitar. Repetir el mismo corte y comprobar que no duplica; cambiar una evidencia y verificar que exige nueva revisión. Probar aislamiento y deshabilitación antes de autorizar un horario.
5. **Operación y reversión:** decidir alojamiento privado y responsables del worker, diario por alcance, permisos mínimos, retención, monitoreo y parada. Probar recuperación, reconsulta y auditoría sin datos sensibles. No desplegar sin aprobación del entorno, revisor y alcance. No incluir escritura fiscal en esta primera autorización.

## Entradas que faltan por régimen

| Ruta | Prueba local disponible | Evidencia necesaria para aceptar el primer caso real |
| --- | --- | --- |
| IVA Simple | Par local F.2051 y acuse vinculado; formatos parciales de carga | F.2051 y acuse de la obligación seleccionada, secuencia y saldo final separado del técnico, consulta autorizada del VEP/pago cuando aplique |
| IIBB ARBA | R-606M histórico con acuse y saldo cotejados | Par del período elegido, con fecha/transacción, secuencia y saldo; constancia de imputación aparte |
| IIBB AGIP | Proyección y ensayo de acuse | DDJJ e-SICOL y acuse aceptado del mismo anticipo, no solo listado ni VEP; saldo y pago por separado |
| Convenio Multilateral | CM03 históricos con transacción impresa y totales conciliados | DDJJ completa del anticipo elegido con jurisdicciones, transacción, secuencia y saldos; acuse vinculado cuando el documento no acredita presentación; constancia por jurisdicción cuando corresponda |
| Autónomos / Monotributo | Replay CCMA; decisiones con pago, débito y volante ficticios | Extracto CCMA autorizado con fecha de corte, capital/intereses, componentes según régimen, pago imputado o saldo; estado del VEP separado por el mismo concepto/período |
| Anticipos Ganancias PH | Inventario/fixture de tarjeta y calendario; sin lookup exacto #99 | Ficha, año fiscal y número de anticipo correctos; Cuentas Tributarias con cargo al corte e imputación, VEP separado si existe |

**GO de solo lectura:** completar las cinco puertas para una única ficha y obligación, confirmar el resultado con el responsable y obtener autorización específica antes de activar. **Presentación, emisión de VEP, pago y comunicaciones automáticas permanecen deshabilitados**; requieren otra validación y autorización.

### Estado de conciliación de pagos

La carpeta de prueba admite una constancia independiente `AM-HUB-PAYMENT-FIXTURE-1` además del expediente base. Se vincula por identidad ficticia, período y formato; exige el mismo corte y concilia el cargo revisado, la imputación y el saldo neto. El débito en curso no se toma como pago. No acepta VEP, acuse ni comprobante parcial como constancia de imputación total. Copias idénticas no cuentan dos veces; si hay versiones contradictorias se suspende. El ensayo programable usa el diario local y no modifica tarjetas. Este sobre JSON **no es un formato oficial ni acepta CUIT reales**.

| Régimen | Evidencia real cotejada localmente | Únicamente probado en simulación | Para habilitar lectura real |
| --- | --- | --- | --- |
| IVA F.2051 | DDJJ y acuse; preflight de tarjeta exacta | Importación de insumos, decisión y borrador | Autorización del Portal IVA y exportación del mismo período; [Cuentas Tributarias](https://arca.gob.ar/cuentasTributarias/funcionamiento/) para cargo e imputación, VEP aparte |
| IIBB Convenio | Dos CM03 históricos con totales jurisdiccionales conciliados | Secuencias y XML de actividades | [SIFERE Consultas](https://www.ca.gob.ar/descargas/faqs/sifere/evento_85_estados_ddjj_y_deudas.pdf) por titular, período y jurisdicción; no usar un listado sin identificación ni saldo nacional en lugar del local |
| IIBB ARBA | R-606M y acuse histórico | Vinculación por tarjeta y estado de presentación | DDJJ, acuse y cuenta corriente de ARBA del mismo período; verificar por separado pago e imputación |
| IIBB AGIP | Sin par real conciliado | Vinculación por tarjeta y estado de presentación | DDJJ e-SICOL y acuse aceptado; saldo/pago del anticipo exacto |
| Autónomos | Sin par completo autorizado en este piloto | Aporte, VEP existente/ausente y borrador interno | [CCMA](https://serviciosweb.arca.gob.ar/genericos/guiasPasoPaso/VerGuia.aspx?id=100), capital e intereses por período, imputación y VEP en consulta separada |
| Monotributo | Sin par local completo para diciembre | Tres componentes, pago imputado, débito, VEP vigente/vencido y reinicios | [CCMA](https://monotributo.arca.gob.ar/Public/Ayuda/Sitio/Pagos.aspx), cuota exacta, componentes y VEP aparte; no usar comprobante de deuda de otro mes |
| Anticipos Ganancias PH | Inventario y catálogo, no pago conciliado | Identidad, fecha y bloqueo sin lector | Cuentas Tributarias: año fiscal, número de anticipo, cargo al corte, imputación y volante separado |

Ni la conciliación documental histórica ni los resultados sintéticos habilitan el portal. Elegir una obligación exacta, validar el permiso, verificar cada pieza contra la fuente autorizada y obtener aprobación antes de instalar el programador. No se confirmó aquí un canal oficial de escritura disponible para AM Consultora.

**Cobertura transversal de prueba:** en Liquidaciones → Piloto fiscal → Comparar cobertura fiscal por obligación se cruzan siete tipos de tarjeta de ejemplo con sus contratos de evidencia. En IVA, ARBA, Convenio y AGIP, un VEP sin acuse no permite avanzar; en Autónomos, Monotributo y anticipos, no se usa una DDJJ como prueba de la obligación. Se exige permiso vigente por titular/período y se separa un VEP reutilizable de un pago acreditado. El ensayo de entrega ejecuta los cuatro escenarios por régimen en un diario privado temporal: para IVA e IIBB, DDJJ y acuse ficticios; para cuotas y anticipos, constancia de saldo ficticia, sin inventar una DDJJ. Agrega el VEP ficticio solo con saldo a pagar y evidencia vigente. Al reiniciar conserva un solo borrador por obligación. No consulta portales ni calcula impuestos. Los seis regímenes no IVA se bloquean si el buzón no es el adaptador exclusivamente ficticio.

**Canal y formato:** [ARBA DDJJ Web](https://www.arba.gov.ar/archivos/Publicaciones/DISENIODEREGISTROiibbddjjweb.pdf) documenta lotes R/P y [COMARB](https://www.ca.gob.ar/preguntas-frecuentes/sistemas/sifere/sifere-web-ddjj/cuales-son-las-ventajas-del-armado-de-un-archivo-xml-o-excel) permite importar actividades por XML/Excel; el piloto genera solo los subconjuntos documentados, sin acreditar aceptación. [AGIP local](https://www.agip.gob.ar/tramites/81?categoria=3) requiere miBA y e-SICOL; aún falta validar su esquema actual. [CCMA](https://serviciosweb.arca.gob.ar/genericos/guiasPasoPaso/VerGuia.aspx?id=484) es la fuente operativa para Monotributo/Autónomos y [Cuentas Tributarias](https://www.arca.gob.ar/cuentasTributarias/funcionamiento/) para cotejar anticipos: no se verificaron layouts de importación ni conectores autorizados de escritura para esas rutas. Documentar consulta por titular, obligación y período no equivale a operar el portal.

### Qué orquesta el worker de IVA

`am_hub_fiscal_iva_runner.tick` relee la tarjeta y ficha antes de contactar al lector. Requiere ID explícito, CUIT exacto, período, fecha del catálogo, permiso vigente y revisión fijada a la evidencia. Si el aviso ya consta enviado, termina sin crear borrador. Sin estado de entrega verificado, detiene. El lector `PortalRead` no recibe credenciales y no puede presentar ni emitir. La vista de piloto conecta el recorrido completo con fuentes ficticias; para producción aún se necesitan proveedor autorizado de permisos, lector real, verificación independiente de Enviados/Borradores, y registro del scheduler en un entorno privado.

Canales oficiales revisados: [Portal IVA F.2051, RG 5705 art. 2](https://biblioteca.arca.gob.ar/search/query/norma.aspx?p=t%3ARAG%7Cn%3A5705%7Co%3A9%7Ca%3A2025%7Cf%3A30%2F05%2F2025); [SIFERE DDJJ/Consultas](https://www.ca.gob.ar/preguntas-frecuentes/sistemas/sifere/sifere-web-consultas/que-funcionalidad-tiene-cada-uno-de-los-modulos-del-sifere-web); [ARBA DDJJ Web](https://www.arba.gov.ar/archivos/Publicaciones/Instructivo%20Presentacion%20Web%20DDJJ%20IIBB%20Periodicas%20y%20Anuales.pdf) y [AGIP e-SICOL](https://www.agip.gob.ar/tramites/81?categoria=3). Son circuitos de portal; no se comprobó una API pública autorizada para presentar por cuenta de AM Consultora en esas rutas. En CCMA/anticipos el trabajo es conciliación de deuda/volante, no presentación de una nueva DDJJ mensual. Consultar el [catálogo ARCA](https://www.arca.gob.ar/ws/documentacion/catalogo.asp) y el manual SETI para habilitación específica; no usar servicios de facturación o credenciales de portal como sustituto.

**Preflight invocable por horario:** `python -m am_hub_fiscal_scheduler --scope /ruta/privada/iva-scope.json`. Por defecto termina como «Deshabilitado». En un runner privado, configurar `AMHUB_FISCAL_READ_PREFLIGHT=1` y un DSN de un rol PostgreSQL con permisos SELECT únicamente en las tablas necesarias mediante `AMHUB_FISCAL_READONLY_DATABASE_URL`. El archivo privado (0600) contiene exclusivamente account, profile_id, card_id, cuit, period, scheduled y expires; las dos últimas son ISO 8601 con zona horaria. Se produce un estado sin identidad ni datos fiscales y la transacción es de solo lectura. No se instaló cron/servicio ni existe un planificador productivo en este repo. No alojar el runner ni sus archivos en GitHub Actions. Con el lector fiscal bloqueado, la alternativa operativa es importar PDFs oficiales desde almacenamiento controlado, cotejarlos y no generar nada hasta verificar Enviados/Borradores.

**Revisión del aviso, no dispatch:** el
[cotejo documental a paquete privado de aviso](fiscal-reviewed-notice.md)
agrega el destinatario y buzón previstos, contenido/adjuntos vinculados y
observaciones separadas de Borradores y Enviados. No firma una orden ni
certifica una consulta en vivo. IIBB/CCMA se mantienen sin escritor
real habilitado; ningún resultado modifica el NO-GO de producción.
