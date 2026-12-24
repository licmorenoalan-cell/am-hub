# Vinculación documental de una sola tarjeta

Liquidaciones → Vincular tarjeta fiscal existente toma un CUIT documentado,
régimen, período y obligación. Exige una sesión administrativa general sin
cliente fijo y confirma que el usuario exacto sigue activo antes de consultar.
El interruptor independiente `AMHUB_FISCAL_CARD_LINK` está apagado si no se
configura. No activa el exportador IVA, el programador ni el lector #77.

Se usa el acceso PostgreSQL existente de la aplicación, sin rol, migración ni
API nuevos. La consulta, parametrizada y acotada, toma una sola instantánea
de solo lectura: ficha por CUIT, maestro por cuenta exacta y metadatos de
tarjetas para esa cuenta. Coincidencias múltiples, legados ambiguos, perfil
contradictorio o volumen fuera del límite no devuelven ID. La respuesta
única contiene estado, ID y revisión de alcance fiscal; nunca el CUIT, la
cuenta, candidatos, adjuntos ni una URL de descarga. Una tarjeta recurrente
finalizada se identifica como histórica: no se reabre ni autoriza despacho.

No es una búsqueda de nombres y no determina si se presentó o pagó. Si el
lector #77 llegara a instalarse, seguiría verificando autorizaciones ya
emitidas, sin acceso directo a fichas ni tarjetas. Este resultado sirve para
el cotejo documental y no sustituye esa autorización ni el control de
vigencia transaccional al despachar.

Antes de considerar habilitarlo, verificar por separado que el rol ya
utilizado por AM Hub pueda leer las columnas estrechas de las tablas de
usuarios (identidad/rol/activo), fichas fiscales, clientes y tareas. Si no
alcanza, mantener OFF: la alternativa es una función privada de una sola
consulta con el mismo contrato, no conceder SELECT genérico a un trabajador.
No hay ruta CSV, endpoint público, registro de consultas con CUIT ni altas.

## Permiso exacto de un solo uso

La consulta no se habilita solo con el interruptor. Requiere además una
autorización independiente, registrada fuera de la UI, que fije usuario
administrador, CUIT documentado, impuesto, obligación, jurisdicción y período.
El emisor aprobado usa `commitment(actor, scope, nonce, start, end)`: la tupla
`scope` contiene esos cinco campos fiscales (CUIT normalizado sin guiones
primero). Generar el nonce con `secrets.token_hex(32)` de forma privada. El
servidor solo recibe `digest:inicio_epoch:fin_epoch` como
`AMHUB_FISCAL_CARD_READ_COMMITMENT`, con vigencia máxima de quince minutos.
No poner el nonce, actor ni contribuyente en código, logs o configuración
compartida. No se pueden emitir permisos desde la pantalla.

El operador vuelve a ingresar con su usuario y contraseña normales, entra
en Liquidaciones y confirma la consulta exacta con su código privado. Se
reutiliza el registro PostgreSQL privado de permisos de operador: cinco
minutos desde el ingreso y tres desde la emisión, sujetos a la ventana
absoluta del compromiso. Se consume antes de leer el inventario. El ID
opaco único del registro impide usar el mismo permiso desde otra sesión o
tras reinicio, aun si la lectura falla o no encuentra tarjeta. Solo se
escribe el estado del permiso en el registro, jamás fichas o tarjetas.

El lector #77 solo verifica proyecciones de aprobaciones conocidas; no
resuelve por CUIT. El exportador IVA no cubre CM03. No se confirmó que el
registro de operador esté instalado y disponible con sus permisos acotados
en producción. Si falta el registro existente, su conexión restringida o
una vía aislada ya autorizada para cargar el digest, mantener OFF: no
instalar, otorgar permisos ni usar la conexión general como sustituto.
Cuando existe esa vía, se carga una sola vez el digest (sin cambiar
Secrets por cada paso); la expiración y el consumo cierran el acceso
automáticamente, sin volver a editarlo para desactivar la prueba.
