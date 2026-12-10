# Aviso de Seguimiento — entrega local, 10/12/2026

Base: f7f0560f73242b746c1a15fb88da9e0fbced693d.
Rama aislada: codex/tracking-share-mail. Sin push, despliegue, modificaciones de datos reales ni configuración de credenciales.

## Comportamiento
El botón existente Marketing digital → Seguimiento → Compartir actualización solicita el aviso sólo para una versión nueva compartida en En revisión. Guardar, navegar, repetir una versión, volver a solicitar insumo o compartir otros estados no envía. Una corrección sustantiva compartida nuevamente puede generar otro aviso. Cambiar sólo la fecha técnica updated no cuenta como corrección.

El evento se guarda en amhub_editorial_documents, kind tracking_mail, en la misma transacción que la versión compartida. ID determinista por cliente/tarjeta/revisión. No se crea tabla ni migración. La entrega ocurre después del commit. Los errores de configuración/transporte no revierten la publicación; un error de almacenamiento del evento sí aborta la transacción antes de considerar exitoso el compartir.

Cada destinatario se filtra por identidad, cliente exacto, activo, autorización y allowlist; vuelve a comprobarse antes del despacho. CAS y una marca duradera sending preceden al transporte. Se intenta como máximo una vez por evento/destinatario. Respuesta perdida o interrupción tras claim queda sending/uncertain sin reintento automático. Esto evita reenvíos ciegos, pero NO garantiza entrega exactamente una vez en el buzón: SMTP no ofrece esa garantía. La reconciliación de resultados inciertos y una cola operativa de recuperación quedan pendientes antes de ampliar uso.

El correo proyecta sólo título, descripción de content_request compartida si existe, estado, próximo paso y pedido visible. Excluye notas, recursos y enlaces internos; escapa HTML. El enlace es una ruta de navegación, no un token: el ingreso normal y las comprobaciones de cliente y tarjeta compartida siguen siendo obligatorios.

## Configuración y alcance
Desactivado por defecto. La factoría sólo acepta AMHUB_TRACKING_MAIL_MODE=internal-test y permite únicamente contabilidad@amconsultora.ar. La vinculación username → correo debe ser explícita, además de que la cuenta cliente esté activa y pertenezca al cliente exacto. No se infieren direcciones desde nombres o contactos fiscales.

No se encontró transporte de envío general ya configurado en el código vigente: los módulos de avisos fiscales/Zoho preparan borradores. Se preparó adaptador SMTP_SSL estándar sin credenciales predeterminadas. Configuración futura: AMHUB_TRACKING_MAIL_RECIPIENTS (JSON), AMHUB_TRACKING_PORTAL_URL (HTTPS), AMHUB_TRACKING_MAIL_FROM, AMHUB_TRACKING_SMTP_HOST/PORT/USER/PASSWORD, en entorno seguro del host. No se configuró ninguno. No reutilizar credenciales de Naomi/Resend.

Para activar primero el ensayo interno instalado faltan transporte funcional y mapping explícito de cuenta ficticia, URL del entorno y publicación aprobada. La habilitación a clientes no está implementada en la factoría; requiere otra revisión y autorización, no sólo cambiar una variable. No backfill de tarjetas anteriores, incluso si más tarde se configura transporte.

## Evidencia
- pytest tests -ra: 404 aprobadas, 1 omitida (tests/test_fiscal.py:287: constancia local del piloto ausente). Python 3.9.6; CI usa 3.11, no ejecutado aquí. Advertencia existente urllib3/LibreSSL.
- 11 pruebas nuevas: botón real con AppTest, filtros, permiso cliente, ausencia de backfill, pérdida de respuesta, CAS, rollback, corrección/versión, timestamp solo, revocación, concurrencia de despachadores y nueva instancia.
- py_compile de app.py, pocket_app.py, core, módulos tocados y scripts: aprobado.
- pip check: No broken requirements found.
- Navegador en loopback: renderer real tracking_view, login y datos exclusivamente ficticios en tests/fixtures/tracking_mail_app.py. Compartir → En revisión; guardar sin cambios → compartir de nuevo → un solo evento persistente. El enlace exacto generado exige login y abre el detalle esperado como cliente-prueba. No se ejecutó main/app.py completo ni se probó login productivo o PostgreSQL para esta entrega. SQLite valida estos recorridos, no sustituye una prueba de concurrencia PostgreSQL.
- Primer arranque del harness abortó por comparación /tmp vs /private/tmp de macOS; corregido canonicalizando ambos lados antes de continuar. No se relajó el marcador ficticio.
- Se intentó UNA vez enviar el payload ficticio por conector Consultora a contabilidad@amconsultora.ar. Gmail API devolvió HTTP 400 FAILED_PRECONDITION, no reintentable. Sin ID/recibo de envío, sin entrega confirmada. Búsqueda previa también rechazó por failedPrecondition. No se probó otra cuenta ni se cambiaron permisos. Ningún mensaje a clientes/Jazmín.
- El enlace de ese ensayo es loopback y deja de funcionar al apagar el servidor: no es enlace productivo ni entrega permanente.
- Servidor temporal detenido al cerrar; verificar puerto 18571 en evidencia final.

## Pendiente verificable
Resolver disponibilidad del canal de Consultora sin cambiar permisos por inferencia; después completar un único envío interno y comprobar recepción desde el buzón destinatario. Esta entrega NO afirma que el correo llegó ni que el envío automático ya esté instalado. La cuenta destinataria no figura entre los conectores disponibles: recepción requiere confirmación o acceso autorizado a ese buzón. No repetir un envío con resultado incierto.

Antes de publicar: revisar diff aislado, configurar solamente prueba interna, ensayar en PostgreSQL y entrypoint completo aislado, y acordar despliegue. Mantener envíos externos cerrados.
