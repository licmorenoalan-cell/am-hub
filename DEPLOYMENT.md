# Entrega de conexión aislada — 2026-12-10

Preview: https://am-mail-conexion-prueba.streamlit.app/
Hosting: Streamlit Community Cloud; workspace licmorenoalan-cell.
Repositorio: licmorenoalan-cell/am-hub; rama independiente preview-mail-connection.
Entrada: connection_preview.py; Python 3.11.
Código probado: 5194450bd7da8157aec17a4c8d48d56aa686d46a.

Antes de crear se verificaron los cinco ajustes Sharing existentes: públicos,
sin modificarlos. Documentación oficial permite una app privada gratuita:
https://docs.streamlit.io/deploy/streamlit-community-cloud/share-your-app

La nueva app fue desplegada sin secretos; por defecto fue pública e inerte.
Se restringió inmediatamente a Only specific people can view this app y se
verificó el valor persistido reabriendo Settings > Sharing. Sin invitados.
Los administradores existentes con push al repositorio conservan acceso según
la política de Community Cloud. No se configuraron cuentas ni permisos nuevos.

Pantalla alojada observada: connection-preview-1, servidor fijo TLS465,
validación desactivada, botón deshabilitado, sin colas ni función de envío.
En Secrets exclusivamente de la app NUEVA se guardó sección connection_preview
con private_preview_ready=true y comentarios sin claves. No se abrieron Secrets
de ninguna app existente. La credencial todavía falta.

Paso seguro pendiente del titular: https://share.streamlit.io/ > fila
am-mail-conexion-prueba.streamlit.app > menú > Settings > Secrets.
Agregar bajo [connection_preview] smtp_user y smtp_password, obtenidos del agente
AM-Hub mediante interfaz normal del proveedor, directamente al gestor seguro.
No enviar valores al chat. No usar Terminal ni copiar a archivos. No generar
credenciales nuevas ni alterar el agente en esta entrega.

Tras guardar, abrir el preview privado y pulsar Comprobar conexión sin enviar.
El proceso sólo admite TLS/AUTH/NOOP/QUIT. No confirma entrega, dominio/remitente
ni salida SMTP del hosting hasta ejecutar la comprobación real. Ninguna
comprobación real de credenciales ha ocurrido en esta entrega.

Pruebas repetidas tras commit: 7 aprobadas (captura SMTP + AppTest entrada real).
Main remoto verificado sin cambios a983121f81c6f1e89c35ae3aac71f3de61dc2ee0.
Sin cambio en piloto editorial ni envío previo incierto. Sin conexión productiva.
