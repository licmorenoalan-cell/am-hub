# Registrar aprobación externa — preparado, no publicado

Base: f032eb793a30073d310b8064aef10c82575b512a (main después de PR69).
No había un flujo administrativo equivalente: transition exige cliente para aprobar.
Se mantiene esa restricción y se añade una operación diferente y explícita.

Entrada: administrador general → Marketing digital → Calendario → detalle de una
pieza Instagram Feed compartida y Enviado → Registrar aprobación externa.
Una pieza por confirmación; sin selección masiva, inferencia de aprobación ni
consulta automática a WhatsApp. Fecha del visto bueno obligatoria, WhatsApp como
fuente, referencia verificable y confirmación expresa de que la evidencia abarca
exactamente esa versión y no tiene cambios pendientes. La referencia es visible
al cliente: la pantalla advierte no incorporar información privada.

El host existente calendar_admin_check comprueba admin_general actual, identidad,
cliente visible y servicio editorial; deniega sin proveedor. Se revalida antes de
escribir. No se altera Access ni se actúa como cliente. Cliente/ID/revisión/número
de versión/estado/red/formato se comprueban en servidor. El guardado CAS actual y
el evento se conservan en una transacción: rollback si falla; un reintento obsoleto
se rechaza y no duplica auditoría. No correos, publicaciones ni integraciones.

Auditoría: acción Aprobación externa registrada; actor real del administrador;
source=WhatsApp, approved_on (fecha, sin inventar hora), reference, recorded_by y
recorded_at con zona horaria. approved_at conserva el significado operativo de
momento en que el sistema registra la aprobación; NO se antedata ese timestamp.
El visto bueno histórico es approved_on. Por tanto una publicación histórica
anterior al registro no queda habilitada por este cambio.

Solo estado, approved, approved_at y evidencia de la versión activa cambian.
Fecha programada, copy, URL, archivo y versiones anteriores quedan intactos.
Crear una nueva versión vuelve a Borrador sin heredar la aprobación externa;
el historial conserva el registro anterior y su invalidación normal.

Validación local: 558 pruebas aprobadas, 33 subpruebas aprobadas, 1 omitida por
constancia fiscal local ausente. Incluye 14 pruebas nuevas: permisos, revocación
antes de escribir, otro cliente, versión/revisión erróneas, cancelada/borrador,
Instagram Story/LinkedIn, fuente/fecha/referencia/confirmación incompletas,
rollback posterior a escritura, reintento, conservación de campos/versiones y
piezas no seleccionadas. AppTest invoca calendar_view y el detalle real como
administrador ficticio, comprueba error de validación y registro/historial exitoso.
No se ejecutó PostgreSQL, navegador real ni login app.py para esta entrega.
No se consultaron ni modificaron registros productivos.

Antes de aplicar a un lote real: aprobación específica de PR/publicación, verificar
versión activa del despliegue y volver a leer cada pieza exacta; cotejar evidencia
y versión, registrar solo la selección autorizada y verificar el historial.
Cualquier discrepancia o modificación pendiente debe quedar sin registrar.
