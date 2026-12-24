# Próximas obligaciones: vista de planificación sin cierre

La recurrencia administrativa actual genera una nueva tarjeta al finalizar la anterior. Una DDJJ presentada en el organismo, pero aún no registrada/cerrada en AM Hub, no materializa por sí sola el siguiente período. No se debe finalizar una tarjeta solo para obtener la próxima.

`am_hub_fiscal_upcoming.project_upcoming` proyecta un sucesor mensual a partir de tarjetas abiertas seleccionadas, utilizando el ámbito cuenta/ficha de `am_hub_fiscal_card_schedule.plan` y el calendario/resolutor existente. Solo devuelve datos; no crea/actualiza tareas, no consulta portales, no emite volantes, no registra estados fiscales ni prepara avisos.

- `proyectada`: próxima obligación y fecha oficial (con fuente) calculadas; **no existe una tarjeta nueva**.
- `fecha_oficial_pendiente`: siguiente período identificado, sin fecha ni fuente oficial única; no estimar.
- `existente`: ya hay una tarjeta única con obligación/período y serie/ocurrencia coincidentes, aun si está finalizada. No es prueba de presentación, pago o aviso.
- `revision_requerida`: inventario/serie/período/ocurrencia conflictivos; no resolver duplicados automáticamente.
- `blocked`: origen no verificable, cierre previo o cadencia no soportada; revisar el origen. Anticipos y frecuencias no mensuales quedan fuera de este proyector.

El campo `estado_administrativo_origen` conserva el estado original, mientras que presentación/pago/aviso son siempre «No inferida/o». Las evidencias no se arrastran a otros períodos. `crear` y `cerrar` son siempre falsos.

## Ejemplo sintético
Para una serie IVA mensual 2026-11 abierta y una serie IIBB ARBA mensual 2026-11 abierta, con terminación de ejemplo 6:
- IVA 2026-12: fecha oficial pendiente, no se presume vencimiento de enero.
- ARBA 2026-12: 21/01/2027, según la entrada verificada del calendario.
- Si la tarjeta sucesora ya existe, incluso finalizada, se conserva sin proponerse otra. Si la identidad o la ocurrencia no coincide, revisar.

## Integración administrativa incluida (local, no desplegada)
- En Administración → Onboarding, el rol exacto `admin_general` puede activar «Proyectar próximas obligaciones (solo lectura)» antes de las ramas de alta, contactos y preparación de tablas. Mientras está activada, retorna sin ejecutar el bootstrap/DDL ni el formulario de alta/edición. Ningún otro rol puede ejecutar el lector.
- El lector específico efectúa tres SELECTs mínimos, sin adjuntos, importes, correos ni documentos fiscales, en una única transacción PostgreSQL REPEATABLE READ, READ ONLY con tiempo máximo de sentencia. Si faltan tablas o permisos, muestra un bloqueo normalizado sin intentar crearlas ni revelar detalles de error. No usa el escritor.
- El administrador selecciona el cliente y las tarjetas abiertas explícitamente; exige cuenta/ficha única (ID de ficha como identificador de alcance para la tabla sin ID de cliente), mantiene la verificación de CUIT/alias del planificador, utiliza el inventario completo sin filtros de fechas y detecta variantes de nombre NFKC/casefold/espacios únicamente para bloquear, nunca para asociar o fusionar. No muestra CUIT, alias sospechosos ni información de otro cliente, ni guarda selección fuera de la sesión.
- Se admiten estados administrativos conocidos. Un estado no reconocido, períodos/ocurrencias repetidos o distancia mensual incompatible retienen la proyección; no se exige un historial archivado completo si los registros presentes son coherentes.
- La vista muestra filas y bloqueos, fecha/fuente o pendiente, estado administrativo separado del estado fiscal. No tiene botón de guardar, crear ni cerrar. Las tarjetas no se modifican.
- Pendiente: revisión del PR, pruebas del panel en anfitrión autenticado después de autorización de despliegue; no se realizó consulta real ni escritura como parte de esta implementación.
- Cualquier creación futura requiere validación separada e idempotente de identidad exacta, período, serie, ocurrencia y fecha oficial, relectura del inventario antes de escribir y autorización de escritura explícita. La evidencia de presentación exige DDJJ original y acuse conciliados; el saldo/volante/aviso se controlan en etapas independientes. Este componente no implementa esa escritura ni verifica esa evidencia.

Pruebas: `tests/test_fiscal_upcoming.py` usa datos sintéticos y el catálogo ya versionado. No utiliza instalaciones externas, conexión SQL, correo, credenciales ni registros de clientes.

## Diagnóstico de bloqueadores de identidad (solo lectura)
El mismo panel, después de seleccionar una cuenta/ficha única, incluye «Diagnóstico de bloqueadores fiscales (solo lectura)». Usa exclusivamente el inventario ya leído en la transacción consistente; no abre otra consulta ni añade acciones. Solo lista tarjetas fiscales propias con faltantes estructurales o conflictos de identidad, incluido historial finalizado: ID convencional, impuesto/categoría/estado reconocidos, presencia/falta/invalidez de impuesto, obligación, jurisdicción, período, serie y ocurrencia, y motivo. No reproduce descripción, CUIT, datos personales, identificador externo crudo, valores de serie/ocurrencia ni filas de terceros. Un ID no convencional se retiene sin reproducir su texto; aliases o IDs duplicados solo producen una advertencia genérica en la fila propia.

Una referencia a un período en una descripción histórica no es metadato estructurado ni prueba de presentación o fecha oficial. No se asigna período ni se permite excluir un antecedente por haberlo finalizado. Para resolver una fila concreta, comprobar por separado obligación, período, identidad y serie/ocurrencia con documentación propia y calendario oficial; si faltan F2051/acuse u otra constancia, recuperarlos únicamente en una consulta de lectura autorizada al organismo/archivo correspondiente. Cualquier eventual corrección de metadata será una operación distinta, explícitamente autorizada, sin alterar estado, comentarios, documentos ni evidencias previas.
