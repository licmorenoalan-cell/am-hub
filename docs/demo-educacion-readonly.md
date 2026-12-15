# AM Hub / Demo privada para redes educativas

Entrada: `app.py?demo=read-only` (en Streamlit, agregar `?demo=read-only` al origen de la app).
Es una vista independiente de los usuarios operativos: no autentica contra cuentas de clientes
ni accede a la base, archivos o proveedores del portal. No se debe provisionar como rol `cliente`
porque el rol regular puede pedir contenido, enviar insumos y opinar sobre tarjetas.

## Activación y caducidad

Sin configuración, la ruta queda cerrada. Generar localmente una clave aleatoria de al menos 32 bytes,
entregarla solo a la persona autorizada y configurar en el hosting únicamente el SHA-256 de esa clave
y una caducidad corta, ISO 8601 en UTC. No enviar credenciales por URL, nunca subir la clave al repositorio
y no reutilizar el secreto de las sesiones normales.

Variables: `AM_READONLY_DEMO_SHA256` y `AM_READONLY_DEMO_EXPIRES`. Alternativa:
sección `[readonly_demo]` en los secretos de Streamlit, con `key_sha256` y `expires_utc`.
Como alternativa acotada para una prueba de producción, el archivo rotativo
`am_hub_demo_invitation.json` puede incluir solo el SHA-256 de una clave criptográficamente
aleatoria y su vencimiento ISO. No se escribe el nombre del invitado en ese archivo.
Para personalizar la demo, una clave firmemente aleatoria en formato `am1.<etiqueta UTF-8
en base64url>.<32 bytes aleatorios en base64url>` muestra la etiqueta solo después
de validar el SHA-256 de la clave completa. No pasarla como parámetro de la URL.
Cambiar o retirar el valor invalida sesiones previas en la siguiente interacción.
Antes de compartir, probar desde una sesión independiente: acceso anónimo bloqueado,
acceso de invitado con clave, selección colegio, detalle de tarjeta sin controles de escritura,
generación y descarga de PDF y cierre de sesión. No hacer públicos credenciales ni datos de la reunión.

## Guion de demo

1. Abrir **Inteligencia**: señal simulada «horarios y adaptación en jardín», por nivel y zona;
   identificar la acción y el indicador. Mostrar que los datos internos, de proveedores y del
   entorno tienen fuente y estado; no hay conectores activos.
2. Abrir **Calendario** y **Seguimiento**: ficha web para la pregunta detectada, pieza editorial,
   vencimiento, responsable, estado y próximos pasos. Vista invitado sin formularios operativos.
3. Abrir **Reportes**: filtrar un colegio o la red y generar el PDF de muestra con el mismo motor
   de reportería de AM Hub.
4. Piloto sugerido: relevar dos colegios, importar primero CSV/planillas agregadas, acordar
   métricas y accesos antes de conectar APIs; relevamiento externo reproducible de búsquedas,
   comparables y referencias de prensa. Evitar datos personales de alumnos y familias en la demo.
