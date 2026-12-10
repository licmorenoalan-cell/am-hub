> DOCUMENTO HISTÓRICO: el envío automático fue retirado. Ver MANUAL_REVIEW_DIGEST.md para el contrato vigente; no activar ni seguir instrucciones antiguas.

# Correo de revisión en ficha/onboarding y canal Zoho

Continuación de cd2fa0d, en la misma rama aislada. No publicación ni datos reales.

## Implementado
- Campo interno opcional «Correo para avisos de revisión», con validación de una sola dirección, en Ficha del cliente → Avisos de revisión y Onboarding → Correo para avisos de revisión · después del alta.
- Sólo administradores actuales con acceso editorial al cliente ven este editor. El onboarding permite completar la configuración después de crear el cliente/acceso; no modifica el alta de cuentas ni permisos.
- Selector limitado a cuentas cliente activas del cliente exacto. Guardar correo/cuenta no acredita su relación: requiere binding independiente mantenido por el host. Si falta, muestra «Falta vincular...» y no entrega. Nunca se infiere correo desde username, nombre o contactos fiscales.
- Persistencia privada en amhub_editorial_documents, kind review_contact, id primary, con CAS y actor. No migración; sin campos de claves. Otras cuentas cliente no pueden leer el documento por este servicio.
- El dispatcher usa esa ficha y revalida cuenta vigente/binding antes del intento. Un cambio posterior de destino no redirige eventos anteriores. No backfill ni envíos al guardar.
- Transporte transaccional ZeptoMail SMTP_SSL/465. Destino de ensayo fijado exclusivamente a contabilidad@amconsultora.ar. Sin retry de red ni fallback de proveedor, sin redirecciones HTTP; errores no imprimen cuerpos del proveedor ni credenciales. SMTP fija nombre visible AM Hub | AM Consultora.

## Pruebas de esta continuación
Suite final: 412 passed, 1 skipped (constancia fiscal local ausente), advertencia heredada urllib3/LibreSSL; Python 3.9.6. Ocho pruebas nuevas: vínculo faltante/confirmado/revocado, aislamiento y CAS, formulario → compartir con transporte capturado, funciones reales AST de ficha y onboarding hasta el campo nuevo, API exacta y rechazo de destino externo/origen no permitido, SMTP TLS y nombre visible. Compilación y pip check aprobados.

Los tests AppTest ejecutan las funciones reales de app.py extraídas por AST, con usuarios/base ficticios y sustituciones que detienen los módulos fiscales ajenos después del formulario. No equivalen al arranque completo de app.py, navegador de producción ni PostgreSQL. No se iniciaron servidores en esta continuación. No se ejecutó ningún envío real nuevo.

## Canal transaccional vigente (corrige la propuesta anterior)
Zoho Mail ordinario SMTP/API está prohibido en este flujo y fue retirado del transporte. No usar contraseñas de buzón, tokens ZohoMail.messages.CREATE ni endpoints mail.zoho.com. La política oficial excluye uso automatizado/transaccional del buzón común: https://www.zoho.com/mail/help/usage-policy.html

El padre confirmó la creación del alias avisos@amconsultora.ar con nombre AM Hub | AM Consultora, sin cambiar el primario. Esto NO acredita alta/autorización de ZeptoMail ni validación del dominio allí.

Se conserva el envío SMTP seguro (SSL implícito en 465, validación de certificado, timeout y sin reintentos), limitado a Zoho CPaaS/ZeptoMail. Remitente exacto avisos@amconsultora.ar; receptor de prueba exclusivo contabilidad@amconsultora.ar. El modo anterior zoho-smtp/zoho-api y hosts smtp.zoho.com/smtppro.zoho.com se rechazan antes de abrir conexión. No hay fallback HTTP. El parámetro post permanece sólo por compatibilidad de llamadas, nunca se invoca.

Configuración de ejemplo no secreta: docs/tracking-mail.env.example, desactivada. Transporte explícito zeptomail-smtp; smtp.zeptomail.com:465 según https://www.zoho.com/cpaas/articles/smtp-configuration.html . Host/región deben contrastarse con la cuenta futura: no adivinar otro datacenter ni configurar redirecciones.

Pendiente de autorización del dueño: alta del servicio transaccional, condiciones/costos si correspondieran, validación del dominio y registros que indique el proveedor, credencial exclusiva de AM Hub y almacenamiento seguro en hosting. No se ejecutó ninguna de esas acciones ni se creó cuenta, secreto o registro DNS. No se incorporan claves a la ficha/repositorio/chat.

Después de esas autorizaciones y verificación: configurar cuenta ficticia vinculada al único receptor interno, URL autenticada del entorno y ensayo desde hosting. Salida de SMTP desde Community Cloud NO probada; una conexión desde la Mac no la demostraría. No se instaló ni publicó código para probarla. Si hosting no permite SMTP, se evaluará por separado la API TRANSACCIONAL de CPaaS; nunca Zoho Mail común.

Se mantienen sin cambios ficha/onboarding, vínculos por identidad y permiso, no backfill y claims duraderos. No se hicieron envíos en esta corrección. Los resultados inciertos anteriores no se reintentan.

## Validación final de la corrección CPaaS
422 pruebas aprobadas, 1 omitida por constancia fiscal local ausente, advertencia heredada urllib3/LibreSSL. Compilación y pip check aprobados. Pruebas exclusivamente capturadas: TLS/host/remitente/receptor exactos; rechazo previo a red de transportes ordinarios, hosts Mail, remitente distinto, receptor externo, credencial ausente y puerto inseguro; sin retry ante timeout. No hubo conexión SMTP/HTTP real ni servidores temporales en este tramo.
