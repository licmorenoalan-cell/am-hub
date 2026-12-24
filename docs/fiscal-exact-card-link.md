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
