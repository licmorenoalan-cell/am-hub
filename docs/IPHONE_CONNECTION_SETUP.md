# HISTÓRICO: integración vigente en REVIEW_MAIL_PRODUCTION_READINESS.md; las variables de entorno de este archivo ya no activan el canal.

# Conexión desde iPhone — estado verificado 10/12/2026

Hosting existente: Streamlit Community Cloud, aplicación https://amconsultora.streamlit.app, repositorio licmorenoalan-cell/am-hub, rama main, entrypoint app.py (evidencia previa de administración). Rama manual de correo sigue LOCAL, no publicada. No se acreditó un entorno de ensayo alojado distinto; no crear uno ni almacenar secretos en otro proveedor por inferencia.

Comprobación actual: https://share.streamlit.io/ abrió Sign in / Continue to sign-in. No hay sesión de administración disponible para comprobar permisos actuales, aplicaciones ni nombres de secretos ya guardados. No se abrió Secrets, no se leyó portapapeles/archivos de credenciales y no se cambió configuración real. No se afirma que falten claves en el hosting: su presencia es desconocida. Evitar duplicarlas.

Ruta oficial comprobada en documentación: workspace → menú ⋮ de aplicación → Settings → Secrets. En iPhone es un flujo web sin Terminal; no se probó físicamente Safari/iPhone. No se inventa deep link a la pestaña Secrets, que depende de sesión/app. Entrada verificada: https://share.streamlit.io/ . Fuente: https://docs.streamlit.io/deploy/streamlit-community-cloud/manage-your-app/app-settings y https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management .

Paso mínimo ahora: el titular inicia sesión en ese panel con la cuenta administradora habitual. Antes de pedirle pegar una clave, confirmar allí la aplicación y si existe un entorno aislado habilitado para el ensayo. No hace falta contraseña por chat ni Terminal. No completar permisos OAuth/aceptar condiciones nuevas automáticamente.

Preparado (no aplicado): STREAMLIT_MAIL_SETUP.toml.example con parámetros no sensibles y modo disabled. Los nombres son los ya usados por el código, no otro sistema de configuración. No reemplazar el documento de secretos ni duplicar claves; TOML raíz antes de las tablas existentes. La credencial se introduce exclusivamente por el titular en el editor seguro del hosting, desde el canal CPaaS AM-Hub, nunca como campo de AM Hub o salida de herramientas. El backend SMTP necesariamente debe acceder a ella en memoria para AUTH: no debe mostrarse en interfaz, logs, capturas o modelo.

Se agregó check_connection(config): conexión TLS465 + AUTH + NOOP y cierre, sin MAIL FROM/RCPT TO/DATA/send_message. No muestra respuestas crudas del proveedor. Pruebas con dobles verifican cero entrega, rechazo de hosts Mail comunes y errores sin secretos. Es una función preparada y probada localmente; no está publicada ni invocada con credencial real. No demuestra conectividad desde Community Cloud.

El lanzador de envío anterior queda suspendido antes de pedir credenciales o cargar el ensayo. Nueva instrucción vigente: NO enviar en este turno. La prueba independiente por Plantillas de Zoho tiene resultado incierto según el padre, por lo que no debe repetirse. La prueba local anterior sigue preview, no debe confundirse con esa entrega externa.

No nuevos servicios, pagos, DNS, credenciales, envíos, despliegues ni cambios de permisos. No se probó autenticación SMTP real. Pendientes: sesión del dueño, identificación del destino de ensayo permitido, ingreso privado del secreto y ejecución del chequeo sin correo en ese entorno. Sólo después de reconciliar el envío incierto y recibir instrucción específica podría ensayarse otra entrega.
