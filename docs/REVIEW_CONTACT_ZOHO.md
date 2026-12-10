# Correo de revisión en ficha/onboarding y canal Zoho

Continuación de cd2fa0d, en la misma rama aislada. No publicación ni datos reales.

## Implementado
- Campo interno opcional «Correo para avisos de revisión», con validación de una sola dirección, en Ficha del cliente → Avisos de revisión y Onboarding → Correo para avisos de revisión · después del alta.
- Sólo administradores actuales con acceso editorial al cliente ven este editor. El onboarding permite completar la configuración después de crear el cliente/acceso; no modifica el alta de cuentas ni permisos.
- Selector limitado a cuentas cliente activas del cliente exacto. Guardar correo/cuenta no acredita su relación: requiere binding independiente mantenido por el host. Si falta, muestra «Falta vincular...» y no entrega. Nunca se infiere correo desde username, nombre o contactos fiscales.
- Persistencia privada en amhub_editorial_documents, kind review_contact, id primary, con CAS y actor. No migración; sin campos de claves. Otras cuentas cliente no pueden leer el documento por este servicio.
- El dispatcher usa esa ficha y revalida cuenta vigente/binding antes del intento. Un cambio posterior de destino no redirige eventos anteriores. No backfill ni envíos al guardar.
- Transporte explícito Zoho SMTP_SSL/465 o API HTTPS. Destino de ensayo fijado exclusivamente a contabilidad@amconsultora.ar. Sin retry de red ni fallback de proveedor, sin redirecciones HTTP; errores no imprimen cuerpos del proveedor ni credenciales. SMTP fija nombre visible AM Hub | AM Consultora. Para API, ese nombre debe ser el nombre de envío configurado en la cuenta institucional: no se inventa un parámetro no documentado.

## Pruebas de esta continuación
Suite final: 412 passed, 1 skipped (constancia fiscal local ausente), advertencia heredada urllib3/LibreSSL; Python 3.9.6. Ocho pruebas nuevas: vínculo faltante/confirmado/revocado, aislamiento y CAS, formulario → compartir con transporte capturado, funciones reales AST de ficha y onboarding hasta el campo nuevo, API exacta y rechazo de destino externo/origen no permitido, SMTP TLS y nombre visible. Compilación y pip check aprobados.

Los tests AppTest ejecutan las funciones reales de app.py extraídas por AST, con usuarios/base ficticios y sustituciones que detienen los módulos fiscales ajenos después del formulario. No equivalen al arranque completo de app.py, navegador de producción ni PostgreSQL. No se iniciaron servidores en esta continuación. No se ejecutó ningún envío real nuevo.

## Canal y hosting: qué está demostrado
La revisión anterior del código vigente encontró borradores fiscales/Zoho, no un canal de envío institucional confirmado. El intento Gmail Consultora anterior falló HTTP400 FAILED_PRECONDITION; no se reutiliza ni reintenta aquí. No se inspeccionaron secretos ni se afirmó que ese conector fuese Zoho SMTP.

Fuentes oficiales consultadas 10/12/2026:
- https://www.zoho.com/mail/help/zoho-smtp.html: host depende del tipo de cuenta y datacenter; SSL465/TLS587, remitente asociado a cuenta/alias y posible contraseña de aplicación con MFA.
- https://www.zoho.com/mail/help/api/post-send-an-email.html: POST /api/accounts/{accountId}/messages, remitente de cuenta autenticada, scope mínimo ZohoMail.messages.CREATE (no ALL).
- https://docs.streamlit.io/deploy/streamlit-community-cloud/status: condiciones de Community Cloud. No demuestra conectividad SMTP de este runtime concreto. No se hizo probe desde hosting ni cambio/despliegue para obtenerlo.

La API HTTPS es una alternativa preparada si SMTP no está disponible desde hosting. Su disponibilidad real y permisos no se han acreditado. No se promete salida SMTP basándose en una prueba desde la Mac.

## Paso exacto pendiente del dueño, sin enviar claves al chat
1. Identificar/confirmar la dirección institucional de Zoho que AM Hub puede usar (y su alias/nombre AM Hub | AM Consultora), junto al datacenter/accountId. No se eligió una cuenta personal ni se creó un buzón/plan.
2. Autorizar una credencial EXCLUSIVA para AM Hub y que el responsable la incorpore directamente al almacén seguro del hosting. Para API: autorización ZohoMail.messages.CREATE, token y su renovación segura; para SMTP: credencial de aplicación si la cuenta lo requiere. La renovación OAuth continua no está implementada: token ausente/vencido falla cerrado. No compartir claves por chat ni fichas; no cambiar MFA/DNS.
3. Mantener AMHUB_TRACKING_MAIL_MODE=internal-test y AMHUB_TRACKING_CREDENTIAL_PURPOSE=amhub-exclusive. Configurar remitente, portal HTTPS y transporte explícito zoho-api/zoho-smtp. Para API: AMHUB_TRACKING_ZOHO_ORIGIN/ACCOUNT/TOKEN; para SMTP: AMHUB_TRACKING_SMTP_HOST/PORT/USER/PASSWORD. Host/origen deben corresponder al datacenter verificado, no adivinarse. El indicador de propósito es un requisito de configuración, NO prueba por sí solo de autorización del dueño.
4. Vincular en el host la cuenta ficticia autorizada con contabilidad@amconsultora.ar mediante AMHUB_TRACKING_MAIL_RECIPIENTS (JSON de identidad verificada), y seleccionarla en la ficha ficticia. Guardar el campo nunca crea este binding.
5. Tras aprobar publicación/ensayo en hosting, probar salida desde ese runtime y un único correo interno con recibo, verificando recepción y enlace. Resolver primero cualquier resultado incierto. Clientes continúan bloqueados por código.

No hace falta que Alan diseñe autenticación: sólo confirmar la casilla institucional autorizada y permitir preparar su credencial exclusiva por el flujo seguro. No hay autorización para crearla o activar clientes implícitamente.

Esta nota reemplaza la configuración SMTP genérica de TRACKING_MAIL_REVIEW.md: la factoría ahora requiere transporte Zoho explícito y destinatario procedente de la ficha con binding verificado.
