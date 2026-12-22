# Activación controlada: worker fiscal y Zoho

## Worker

El ensayo documental `python -m pytest -q tests/test_fiscal_orchestration_fixture.py`
recorre las siete rutas con expedientes sintéticos. Usa la cola y
diario locales, con checkpoints separados de cálculo, documento, acuse,
VEP y borrador; CCMA no exige una DDJJ. Cuando se pierde la respuesta de
guardado, solo concilia por un ID confirmado y no intenta otro POST. No
infiere el pago del VEP. Para pasar a un ensayo real, validar fuentes y
vigencia con el lector autorizado; confirmar aparte el permiso de borrador
y relectura de adjuntos en Zoho. No conecta portales ni instala un timer.

| Ruta | Prueba local | Falta para una integración real |
| --- | --- | --- |
| IVA | Papel de trabajo, DDJJ/acuse, VEP y borrador; subconjuntos de archivos F.2051 ensayados por separado | Lector Portal IVA autorizado y conciliación de saldo/VEP vigente. |
| ARBA local | DDJJ/acuse, VEP y borrador; ZIP R/P validado por separado | Cotejo de aceptación de un ZIP exacto y lector de DDJJ Web. |
| AGIP local | DDJJ/acuse, VEP y borrador | Esquema vigente de e-SICOL, caso aceptado y lector autorizado. |
| Convenio CM03 | DDJJ/acuse, VEP y borrador; XML de actividades validado por separado | Aceptación del XML y lector SIFERE por jurisdicción. |
| Monotributo | Conciliación de tres componentes, CCMA y VEP, sin inventar DDJJ | Lector CCMA, período exacto e imputaciones. |
| Autónomos | Cargo, constancia y VEP, sin DDJJ | Consulta vigente de CCMA e imputaciones. |
| Anticipos | Cargo, constancia y VEP, sin DDJJ | Consulta del anticipo exacto en Cuentas Tributarias e imputaciones. |

En las siete rutas se ensayan saldo a pagar, ausencia de obligación a pagar,
evidencia faltante y pago acreditado por constancia independiente. El saldo a
favor se prueba como tal para DDJJ; no se infiere un crédito de CCMA o anticipos.
Los borradores usan la tabla de cinco columnas y adjuntos por régimen. La
prueba de reinicio usa el mismo buzón ficticio como sistema externo; no valida
la API real de Zoho.

Las plantillas Linux en deploy/systemd son solo para el preflight de inventario.
No están instaladas. Validarlas con systemd-analyze verify en el host privado
elegido; crear primero un usuario dedicado y un rol PostgreSQL SELECT-only con
límite de tiempo de consulta. Instalar el checkout revisado en /opt/am-hub-worker
y guardar el alcance privado (0600) en /etc/am-hub-worker/iva-scope.json. El
archivo preflight.env es opcional, privado y nunca va a Git. Comprobar primero
que el servicio devuelve «Deshabilitado» sin conectarse. Solo tras autorización
del host, alcance y hora, habilitar flag y timer; deshabilitar ambos para revertir.
No recupera disparos perdidos ni reintenta fallas. No activa un ejecutor de DDJJ.

## Zoho

En el ensayo puntual autorizado se confirmó un único guardado API en
`mode: draft` al buzón del propio operador. Se releyó el ID de Borradores,
se descargó el PDF sintético y coincidió su SHA-256; una búsqueda acotada
por asunto único no encontró coincidencias en Enviados. No repetir el
ensayo real ni eliminar su borrador. La prueba de reinicio sin otro POST
se hace en local con el diario y el transporte ficticio; no fue parte de
esa operación real. El identificador real y el receptor temporal quedan
fuera de Git.

La autorización puntual no habilita un proceso permanente. La credencial
renovable requiere consentimiento separado con los mismos cuatro scopes
de [configuración](zoho_drafts.md), renovación verificada contra el buzón
exacto y custodia en un almacén privado. El flag del worker no se activa
al guardar la credencial. CREATE permite técnicamente envíos: mantener el
adaptador que restringe el POST a borrador, con remitente/destinatario
exactos y sin CC/CCO, y bloquea redirecciones, listados y búsquedas de
mensajes en el worker. No usar SMTP ni conceder acceso al binario genérico
del sistema para evitar una autorización interactiva del Llavero.
El [puente nativo de renovación](../deploy/zoho_bridge/README.md) describe
la identidad y las dos entradas concretas que deberán aprobarse; no está
instalado ni tiene acceso a las credenciales actuales.

El [compositor web](https://www.zoho.com/mail/help/using-drafts.html) es una
alternativa manual, no una integración desatendida. Un POST incierto se
reconcilia por ID; no se reenvía ni se crea otro automáticamente.

## ARCA

La RG 5705 art. 2 documenta Portal IVA para F.2051. Importar insumos no es
presentar una DDJJ. No se validó un lector autorizado ni una sesión activa;
no usar endpoints internos, reintentar credenciales o pasar desafíos.

## Señales del preflight IVA

El timer de referencia sigue deshabilitado. El comando de preflight emite JSON sin identidades ni DSN: `codigo`, `estado` y `requiere_revision`. `disabled` y `scheduled` son esperas normales. `reader_missing` significa que tarjeta y fecha concilian pero aún no hay lector autorizado; no acredita presentación, VEP ni borrador. Un permiso vencido, tarjeta no elegible, inventario no verificable o configuración inválida requieren revisión interna. El JSON se puede recoger del journal del servicio cuando se instale; no se habilitaron alertas ni destinos externos.

## Lectura real y próximo paso mínimo por canal

El correo histórico de referencia era visible en Zoho web: se cotejó tabla, enlace con fecha e indicadores de adjuntos, no bytes de la API. El último acceso visible a Portal IVA quedó en pantalla de acceso/401; no se reutilizan cookies ni se repiten credenciales. Para el siguiente ensayo, sin modificar producción:

- **IVA:** sesión autorizada en Portal IVA para una DDJJ ya presentada; cotejar titular/período, acuse y resultado sin crear otra.
- **ARBA local:** sesión de lectura para un anticipo ya presentado y un lote ya procesado; conservar ZIP y resultado de carga inequívoco por separado.
- **Convenio:** SIFERE Consultas para la DDJJ y el estado por jurisdicción; para aceptación del XML, archivo original y resultado de carga del mismo anticipo.
- **AGIP local:** e-SICOL con miBA en el titular autorizado; extraer solo el diseño visible de deducciones y cotejar un ejemplo aceptado ya existente, sin guardar ni importar.
- **Monotributo / Autónomos:** CCMA del período exacto con saldo o imputación; consultas separadas de estado y número de VEP. Para Monotributo, conciliar los tres componentes.
- **Anticipos:** Cuentas Tributarias del titular con número de anticipo, período, saldo y pagos imputados; no usar el saldo anual como sustituto.
- **Zoho API:** ensayo puntual y relectura de PDF completos. Para operar a futuro, instalar solo un backend con acceso privado, revocable y verificable a la credencial renovable, sin conectar ese acceso durante el ensayo de consulta fiscal.

Para operación sin guardar contraseñas: si el organismo ofrece una API de negocio aplicable, usar el mecanismo documentado (por ejemplo, [WSAA](https://www.arca.gob.ar/ws/documentacion/wsaa.asp) exige certificado y autorización del servicio específico) y un almacén de secretos del host privado; emitir credenciales independientes y revocables por entorno. El certificado no habilita por sí solo Portal IVA, CCMA o Cuentas Tributarias. Si solo hay portal, usar navegador dedicado con inicio y MFA manuales; detener el worker al vencer la sesión. Como contingencia, importar exportaciones oficiales desde carpeta privada vinculada a una obligación aprobada. Zoho desatendido necesita OAuth en un backend privado con callback HTTPS registrado y token en su almacén seguro; no copiar cookies del navegador ni secretos a Git/CI.

**Navegador separado (solo prueba):** Liquidaciones → Piloto fiscal → Ensayar pausa y reanudación del navegador. El worker admite exclusivamente el adaptador local de prueba, con un perfil privado por CUIT ficticio vinculado al titular. Solo permite GET de consulta y descarga. Verifica el titular, impuesto, jurisdicción y período visibles antes de descargar, y vuelve a verificar el contenido descargado. El diario registra pausa de sesión, espera de reintento, revisión requerida o referencia verificada, sin guardar el contenido descargado ni cookies en la base. Al reiniciar, conserva la pausa hasta una reanudación explícita y no vuelve a descargar una obligación ya verificada por este ensayo. Esto no verifica rectificativas futuras ni muta AM Hub productivo.

En el backend privado futuro, la reanudación deberá provenir de un operador autenticado de AM Hub; vincular el evento a titular, obligación y vigencia, permitir solo perfiles independientes del navegador personal y repetir la comprobación visible. Con API autorizada, usar OAuth/certificado del servicio con almacenamiento seguro; con portal, login/MFA manuales en el navegador con acceso restringido. No se instaló el backend, no hay callback productivo ni adaptador de portal real.

### Registro de estado de AM Hub: activación por etapas

1. Validar `deploy/fiscal_worker_events.sql` en PostgreSQL aislado antes de aplicarlo en otro entorno. Dar al proceso privado INSERT sobre el registro y SELECT solo sobre `event_id` para resolver `ON CONFLICT`; al lector UI, únicamente SELECT adicional. No autorizar al worker a modificar tareas, fichas ni tablas existentes. La configuración de conexión pertenece al backend privado. Las autorizaciones por obligación y operación deben venir de ese backend, nunca del navegador, de la tarjeta ni del archivo descargado. No se instaló un publicador productivo.
2. Probar en staging lectura y descarga con un único titular y período ya presentado, con acceso previamente autorizado. La autorización de consulta no autoriza descarga. Validar acuse, saldo, estado de VEP y pago por sus propias fuentes, no por estado anterior de la tarjeta. Confirmar que el publicador ignora replays e informa solo estados agregados. Después de aprobar staging, la opción admin se habilita con `AMHUB_FISCAL_STATUS_LEDGER=1`; para revertir, apagar la bandera y detener el publicador; conservar el registro auditado.
3. La integración de eventos admite solo lectura/descarga. Los permisos de presentación y borrador están separados y bloqueados en ese circuito, incluso si alguien aporta un grant. El ensayo de Zoho no los habilita. Enviar o pagar no entra en el flujo.

**Aceptación productiva — un único caso, sin mutaciones.** Candidato: la DDJJ IVA de noviembre 2026 ya conciliada en el archivo privado. Antes de entrar, un operador confirma en un canal interno la ficha/CUIT exactos, período, secuencia, permiso vigente de solo consulta y acceso a la DDJJ ya presentada. No usar la sesión de otro titular. En Portal IVA comparar contra las constancias archivadas: identidad, período, original/rectificativa, referencia y fecha de acuse, saldo final y crédito (no saldo técnico). Si se consulta VEP o pago, registrarlos como evidencias independientes; si no figuran, decir «no verificado». No descargar salvo autorización separada. Interrumpir ante falta de alcance, sesión vencida, datos contradictorios o interfaz inesperada. Criterios de éxito: coincidencia única, cero presentaciones/VEP nuevos/pagos/envíos y cero cambios en tarjetas; no crear borrador en esta prueba. No publicar eventos mientras se prueba lectura en producción.

Datos mínimos para autorizar ese ensayo (registrar en ámbito privado, nunca
en Git o en un log): entorno, operador/rol, ID estable de ficha o cliente,
CUIT representado, servicio Portal IVA, impuesto IVA, jurisdicción Nacional,
período AAAA-MM, formulario F.2051, secuencia original/rectificativa y
referencia de transacción/acuse esperado. Fijar inicio/fin de vigencia,
operación `consulta` y, si se autoriza explícitamente, enumerar por separado
archivos a descargar. La lectura de VEP o de pagos también se explicita;
sin ella se informa «no verificado». No incluir el buzón ni datos de correo.

**Alcance de release y reversión.** Mantener apagados `AMHUB_FISCAL_STATUS_LEDGER`, `AMHUB_FISCAL_STATUS_PUBLISH` y `AMHUB_FISCAL_READ_PREFLIGHT`, sin instalar el timer. La migración crea una tabla e índice aditivos; no altera tarjetas. El catálogo de vencimientos actualizado y la UI de simulación tienen cambios independientes de esas banderas y sí cambiarían al desplegar código: revisar regresiones de AM Hub y AM Pocket antes de autorizar. Para revertir, apagar banderas/detener el proceso; si se necesita volver a la versión previa por UI o catálogo, revertir el commit de release por la vía habitual, conservando el registro auditable.

**Evidencia del ensayo previo al release.** Se cotejó localmente un par histórico oficial F.2051/acuse con saldo a pagar: identidad, período, secuencia, transacción, fecha, identificador de integridad declarado en ambos y aritmética del saldo técnico y final. Se omitió la presentación duplicada en el comprobador local; el saldo del formulario no prueba pago ni existencia de VEP. No hubo lectura live del portal: la sesión expiró. Separadamente, el operador confirmó un borrador con PDF guardado en Zoho web; eso no acredita creación ni relectura de adjuntos por el worker.

**Límites de esta rama:** revisión local independiente, sin fusionar ni
desplegar. No incorpora instalación del lector restringido #77, cambios de
permisos, timer ni activación de flags. Para la primera lectura productiva,
usar solo una sesión válida para el alcance exacto, sin reintentar claves.
