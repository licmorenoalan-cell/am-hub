# Activación controlada: worker fiscal y Zoho

## Worker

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

En la [Consola de API](https://api-console.zoho.com/) Alan debe completar
«Confirme su identidad» con su cuenta de AM Consultora. Luego se podrá revisar
la aplicación y la URL de retorno; no confundir ese paso con otorgar permisos.
Solicitar primero scopes de lectura, según [configuración](zoho_drafts.md).
CREATE se pide aparte: también habilita envío en la API. No reusar SMTP ni
reintentar el token rechazado.

Antes de habilitar CREATE para SaaS, validar un único PDF sintético y un
destinatario propio de Alan. Confirmar el POST efectivo con mode: draft,
reabrir Borradores, comparar los bytes devueltos por la API de lectura y
verificar que no exista en Enviados. Repetir con la misma clave del diario
y exigir cero nuevos POST. La [API de guardado](https://www.zoho.com/mail/help/api/post-save-draft-template.html)
no documenta attachments; si no retiene el archivo no habilitar el circuito.
El [compositor web](https://www.zoho.com/mail/help/using-drafts.html) es una
alternativa manual, no una integración desatendida. Un POST incierto se
reconcilia por ID; no se reenvía ni se crea otro automáticamente.

## ARCA

La RG 5705 art. 2 documenta Portal IVA para F.2051. Importar insumos no es
presentar una DDJJ. No se validó un lector autorizado ni una sesión activa;
no usar endpoints internos, reintentar credenciales o pasar desafíos.

## Señales del preflight IVA

El timer de referencia sigue deshabilitado. El comando de preflight emite JSON sin identidades ni DSN: `codigo`, `estado` y `requiere_revision`. `disabled` y `scheduled` son esperas normales. `reader_missing` significa que tarjeta y fecha concilian pero aún no hay lector autorizado; no acredita presentación, VEP ni borrador. Un permiso vencido, tarjeta no elegible, inventario no verificable o configuración inválida requieren revisión interna. El JSON se puede recoger del journal del servicio cuando se instale; no se habilitaron alertas ni destinos externos.
