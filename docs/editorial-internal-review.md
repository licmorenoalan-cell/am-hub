# Piloto privado: preparación → revisión interna → visto bueno del cliente

Por defecto desactivado. Configurar únicamente en el despliegue autorizado:

- `AM_HUB_INTERNAL_REVIEW_CLIENT`: nombre canónico **exacto** de la cuenta piloto tal como figura en AM Hub.
- `AM_HUB_INTERNAL_REVIEW_REVIEWER`: usuario canónico del administrador que opera la cuenta (no el nombre visible).
- `AM_HUB_INTERNAL_REVIEW_EDITOR`: usuario canónico del miembro operativo asignado a esa cuenta.

Con cuenta definida y usuarios ausentes las acciones restringidas fallan de forma segura. El host vuelve a validar rol, sesión y acceso a la cuenta por acción. Desactivar requiere eliminar la variable de cuenta: no elimina datos ni convierte aprobaciones client-facing existentes. El piloto no otorga acceso a otros clientes. No hay migración de base ni llamadas a Meta, Canva, correo o WhatsApp.

1. El administrador abre o crea la pieza una sola vez en Marketing digital → Calendario y guarda el briefing privado en el detalle. El briefing vive en el mismo ID de pieza y no crea otra tarjeta.
2. La editora abre esa pieza, carga su copy salvo historias, y un archivo JPG, PNG, MP4 o MOV de esa versión. Usa **Enviar a revisión interna**.
3. El administrador ve **En revisión interna**, pide cambios internos o marca **Aprobar internamente**. Luego decide **Compartir para revisión**. La segunda acción es la única que hace visible la pieza al cliente. También se controla el envío en lote.
4. El cliente autoriza o pide cambios desde su portal habitual. Los estados públicos y el historial anterior no cambian. Solo la autorización real del portal habilita publicar o programar para las versiones de este circuito. La aprobación externa o el cierre interno no sustituyen ese visto bueno. El archivo exacto autorizado queda como referencia publicable, no una copia Canva editable.
5. Cambiar exclusivamente fecha/hora conserva la versión y sus decisiones; modificar contenido o re-adjuntar el archivo crea una versión nueva privada. El briefing se conserva y se vuelve a solicitar revisión interna para el nuevo contenido. Si se corrige el briefing mientras un borrador estaba en revisión, se vuelve a pedir aprobación interna.

Criterios de aceptación del piloto: desde una cuenta operativa autorizada verificar que no existen acciones de compartir/programar/publicar para esa cuenta; revisar en una sesión de administración que las acciones aparecen solo en la fase correcta; revisar desde el portal del cliente que la misma pieza no aparece antes de compartir y que no se exponen las notas internas. Probar con una cuenta ficticia de la misma configuración antes de activar para la cuenta real. No toca piezas ni agenda durante la activación.


### Videos MOV
La creatividad puede cargarse como MOV QuickTime autocontenido, hasta 25 MB
(también 25 MB totales en una carga por lote). Se comprueban los átomos del
contenedor, pista de video, referencias locales y tablas de muestras dentro
del archivo. No se reconstruyen ni cambian los bytes, no se realiza
transcodificación ni se disfraza un MOV como MP4. Un archivo de referencia
externa, truncado o incompatible con el control se rechaza con orientación
para exportarlo realmente como MP4. La reproducción depende del navegador
y del códec; si no aparece, se ofrece **Descargar MOV original** dentro de
la sesión autenticada para revisarlo, o exportar desde el editor a MP4
(H.264/AAC) y adjuntar esa nueva versión. No se comparte automáticamente ni
se usa una aprobación de otra versión. El límite y los permisos de las
creatividades y los documentos PDF separados no cambian.
