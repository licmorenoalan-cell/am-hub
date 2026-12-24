# Reconciliación local de una lectura de borrador

El ensayo usa una cola de AM Hub y un diario SQLite privados y temporales, con
un buzón simulado. Si el proceso se corta después de registrar el ID del
borrador, una lectura independiente de prueba puede confirmar ese registro
sin un segundo POST. El resultado se liga a la obligación, la revisión
(que incluye destinatario, buzón, acuse y hashes de adjuntos) y el ID exacto
ya registrado. Si falta el ID o no coincide alguno de esos datos, se
conserva la revisión humana. No se crea una fila a partir de una lectura.
Registrar la misma confirmación dos veces no duplica registros.

La confirmación es solo de correo en borrador. No es un acuse, una prueba
de emisión de VEP ni una acreditación de pago; la función no actualiza
ninguno de esos estados.

Antes de integrar el verificador real, falta comprobar el ejecutable exacto
desde su ruta protegida con sus permisos ya autorizados, y vincular de modo
autenticado su salida al expediente y a la revisión exacta. Una cadena
`readback_verified` por sí sola no alcanza. Un caso sin ID tras un resultado
incierto debe conciliarse por una referencia hallada y verificada, nunca
mediante otro POST. Para el portal fiscal, el primer ensayo sigue siendo la
lectura supervisada de una declaración existente con cotejo de identidad,
período, transacción y PDFs; el acuse y cualquier evidencia de pago conservan
verificaciones independientes. Ninguna de estas integraciones se activa
con este cambio.

## Correo combinado

La aceptación local usa la plantilla de cinco columnas y el adaptador Zoho
con transporte simulado. Incluye dos impuestos a pagar con enlaces y archivos
ICS para fechas distintas y una tercera fila «Sin saldo» sin enlace ni ICS.
Se prueba la relectura de destinatario, HTML y bytes de adjuntos; se rechaza
intercambiar enlaces entre filas o cambiar un PDF aun si conserva tamaño y
nombre. La prueba reabre el diario de claims en SQLite (rama común del código,
no prueba de roles PostgreSQL), conserva los 19 dígitos del ID y no vuelve a
guardar el borrador. No usa Zoho real.

El programador local puede armar un lote por cliente y ventana legal y
congelar su revisión en el diario SQLite que ya usa la cola. Al registrar una
corrección se reemplaza explícitamente la revisión anterior, incluso si la
corrección bloquea el lote. Los miembros listos de un lote bloqueado pueden
revisarse como una selección independiente; nunca se omiten automáticamente.
El claim reserva las obligaciones también frente al camino individual. Si
el guardado queda incierto, el lote no se reintenta ni se rearma para eludir
esa reserva. El estado de cada expediente fiscal y de pago no se actualiza
desde el lote.

Este código acepta exclusivamente alcances y buzón ficticios. No vuelve
durable la sesión del compositor manual. Para el primer ensayo supervisado
real faltan una fuente autorizada de evidencia vigente, una aprobación
autenticada y revocable del lote exacto, y un escritor y lector de borradores
verificados en ese alcance. El identificador local de aprobación es un dato
de prueba, no una firma ni una autorización de producción.

### Pantalla de revisión

En local, con `AMHUB_FISCAL_BATCH_PREVIEW=1`, abrir **Liquidaciones →
Piloto fiscal · simulación → Revisar lote de avisos por cliente (prueba)** como
administración general. Los registros y documentos de la pantalla vienen
de tarjetas de prueba; no se aceptan archivos ni destinatarios ingresados.
Con la variable apagada o ausente no se muestra el bloque. La entrada
**Aviso DDJJ / VEP** conserva su recorrido.

El número de revisión se congela para la selección, ventana y evidencia
actuales. Un cambio obliga a revisar de nuevo. El ensayo de guardado y
reapertura usa un directorio temporal y un buzón en memoria; la pantalla
no conserva un lote real ni otorga permisos. La prueba de interfaz usa
el despachador real de Liquidaciones con las dependencias de I/O sustituidas.
