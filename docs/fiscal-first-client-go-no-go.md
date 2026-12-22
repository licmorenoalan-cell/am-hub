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
| Anticipos Ganancias PH | Vinculación de tarjeta y calendario | Ficha, año fiscal y número de anticipo correctos; Cuentas Tributarias con cargo al corte e imputación, VEP separado si existe |

**GO de solo lectura:** completar las cinco puertas para una única ficha y obligación, confirmar el resultado con el responsable y obtener autorización específica antes de activar. **Presentación, emisión de VEP, pago y comunicaciones automáticas permanecen deshabilitados**; requieren otra validación y autorización.

### Qué orquesta el worker de IVA

`am_hub_fiscal_iva_runner.tick` relee la tarjeta y ficha antes de contactar al lector. Requiere ID explícito, CUIT exacto, período, fecha del catálogo, permiso vigente y revisión fijada a la evidencia. Si el aviso ya consta enviado, termina sin crear borrador. Sin estado de entrega verificado, detiene. El lector `PortalRead` no recibe credenciales y no puede presentar ni emitir. La vista de piloto conecta el recorrido completo con fuentes ficticias; para producción aún se necesitan proveedor autorizado de permisos, lector real, verificación independiente de Enviados/Borradores, y registro del scheduler en un entorno privado.

Canales oficiales revisados: [Portal IVA F.2051, RG 5705 art. 2](https://biblioteca.arca.gob.ar/search/query/norma.aspx?p=t%3ARAG%7Cn%3A5705%7Co%3A9%7Ca%3A2025%7Cf%3A30%2F05%2F2025); [SIFERE DDJJ/Consultas](https://www.ca.gob.ar/preguntas-frecuentes/sistemas/sifere/sifere-web-consultas/que-funcionalidad-tiene-cada-uno-de-los-modulos-del-sifere-web); [ARBA DDJJ Web](https://www.arba.gov.ar/archivos/Publicaciones/Instructivo%20Presentacion%20Web%20DDJJ%20IIBB%20Periodicas%20y%20Anuales.pdf) y [AGIP e-SICOL](https://www.agip.gob.ar/tramites/81?categoria=3). Son circuitos de portal; no se comprobó una API pública autorizada para presentar por cuenta de AM Consultora en esas rutas. En CCMA/anticipos el trabajo es conciliación de deuda/volante, no presentación de una nueva DDJJ mensual. Consultar el [catálogo ARCA](https://www.arca.gob.ar/ws/documentacion/catalogo.asp) y el manual SETI para habilitación específica; no usar servicios de facturación o credenciales de portal como sustituto.
