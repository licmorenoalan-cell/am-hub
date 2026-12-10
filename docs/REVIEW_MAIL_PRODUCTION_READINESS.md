# Integración manual lista para revisión, no activada

La autenticación del preview fue confirmada por el titular/coordinador. Esta
entrega no leyó ni transfirió Secrets, no alteró el preview ni envió correos.
El canal se conecta al renderer existente Marketing digital > Seguimiento.
La integración del host usa exclusivamente la sección review_mail de st.secrets,
inyectada al módulo de configuración; nunca configuration_preview del otro app
ni variables de entorno antiguas. El código de aplicación debe recibir el secreto
para autenticar, pero no lo muestra, exporta ni registra.

Por defecto mode=disabled. Envíos a clientes no están implementados: incluso
clients_enabled=true provoca rechazo. Sólo internal-test y la casilla interna
alanmoreno@amconsultora.ar son admitidos. Estado visible en el expander.
Configuración ausente/malformada no bloquea ficha, onboarding, guardar o compartir.
No hay autenticación SMTP en arranque/refresh. Compartir no encola ni envía.
El antiguo dispatch es no-op: no hay backfill ni drenaje de colas antiguas.

Preparar un resumen conserva selección, actor, contenido y versión; confirmar
revalida permiso del actor, ficha/cuenta activa y configuración. Se registra la
reserva durable antes del transporte. Un fallo o respuesta incierta queda bloqueado
para reenvío; no se promete entrega exactamente una vez del proveedor. La reserva
por versión compartida evita repetir tras respuesta perdida/doble clic.
Una revocación después del último chequeo y antes del proveedor no es atómica con
un sistema externo; la prueba no afirma eliminar esa ventana inevitable.

## Evidencia de esta entrega

21 tests focalizados SQLite/AppTest; 15 tests PostgreSQL 17.11 por socket privado
sin TCP, con TLS/SMTP capturado. Incluye renderer real tracking_view (vista detalle,
no bootstrap completo de app.py), dos tarjetas, un mensaje capturado, refresh sin
reenvío, carreras y revocación. PostgreSQL apagado, pg_ctl: no server running.
Los dos tests iniciales de ficha fallaron por FileNotFoundError cuando faltaban
Secrets: corregido y repetido en verde. No se recorrió producción ni browser HTTP
nuevo; la validación de interfaz aquí es AppTest del renderer real, no prueba viva.

## Mínimo para pase interno posterior

1. Revisar PR/CI y autorizar merge/despliegue (esta entrega no los realiza).
2. En gestor seguro de AM Hub, configurar review_mail; valores SMTP del agente
   AM-Hub por transferencia segura a cargo del titular, sin exportar del preview.
   Mantener mode=disabled y clients_enabled=false hasta la prueba acordada.
3. Preparar cliente/tarjetas y cuenta exclusivamente ficticios. Vincular cuenta
   activa con permiso de ese cliente a alanmoreno@amconsultora.ar y ficha privada.
   Se necesita una cuenta de cliente ficticia para verificar también el enlace;
   un nombre/usuario interno no sustituye su autorización.
4. Autorizar separadamente una sola confirmación interna de la vista previa exacta;
   habilitar internal-test únicamente para esa prueba y volver a disabled después.
   Verificar recibo y bandeja sin reintentar si entrega incierta.

No hace falta DNS, compra, nuevo proveedor ni habilitar clientes. Este PR NO migra
la base ni amplía permisos. Usa la tabla editorial existente y sus PK/CAS.
No mezcla la rama del centro unificado ni modifica el piloto editorial.

## Publicación segura solicitada posteriormente

El host productivo NO pasa allow_internal_delivery=True: la factoría retorna
OFF antes de leer la sección SMTP, independientemente de Secrets existentes.
El renderer muestra el botón/expander a internos con envíos apagados. Los tests
usan opt-in explícito sólo en fixtures. La prueba única real se realiza en el
preview independiente, por el root. Activar SMTP en Hub requerirá una entrega
posterior autorizada del host; cambiar sólo Secrets no lo habilita.
