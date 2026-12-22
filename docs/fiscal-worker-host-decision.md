# Dónde ejecutar el worker fiscal sin depender de la Mac

## Estado comprobado

AM Hub usa Streamlit Community Cloud y PostgreSQL de Supabase. El repositorio
GitHub es público y tiene CI con PostgreSQL efímero. No se comprobó un host
privado ya provisionado para AM Hub, ni plan/región/cupo de la organización
Supabase. No se consultaron secretos, facturación privada ni registros de clientes.
Las plantillas systemd existentes son de preflight y no acreditan un host activo.

**Recomendación:** un job administrado aislado, sin entrada pública de
producción, en infraestructura que AM Consultora apruebe. Ejemplo concreto:
Cloud Run Jobs + Secret Manager + Cloud Scheduler, reutilizando PostgreSQL de
AM Hub como fuente autorizada de alcance solo cuando esté aprobado. No se
constató que ese host Google Cloud exista hoy. Si ya hay una cuenta/proyecto
privado y habilitado para este tratamiento, preferirlo a contratar otra
plataforma. La integración nativa Swift/macOS no se ejecuta en Linux; para
esa opción se reutiliza el contrato y el adaptador Python, no sus permisos
ni el token de la Mac. Queda por implementar el empaque, firmante y
persistencia productiva de idempotencia en el host elegido.

| Opción | Continuidad | Costo y gestión | Seguridad/auditoría |
| --- | --- | --- | --- |
| Cloud Run Jobs privado | No depende de Mac ni Streamlit; ejecución bajo demanda, después programada | Puede quedar dentro de cuotas para piloto breve; no garantizar USD 0: requiere facturación y pueden cobrar cómputo, red, artefactos, agenda y persistencia | Identidad de ejecución y de agenda separadas; acceso puntual a secretos, job sin tráfico entrante, eventos y diario durables |
| Supabase en el proyecto productivo actual | No depende de la Mac, pero un proyecto Free puede pausarse y una función Edge tiene límites | Si ya es Pro, sería de menor alta inicial; Pro parte de USD 25/mes; plan real no comprobado | No recomendado: funciones reciben variables de acceso amplio por defecto, y la agenda con pg_net puede poner la clave descifrada en la cola. Un proyecto aislado reduce el riesgo, pero exige nueva integración, aislamiento y manejo de costo |
| Mac dedicada con binario firmado | Automatizable solo con host despierto y Llavero accesible; tras reinicio hay que verificar el modelo de desbloqueo | Reutiliza hardware si se dedica; operación, energía y firma son adicionales | Solo el ejecutable firmado accede a las dos entradas; hoy no hay identidad válida en esta Mac. No abrir ACL a apps genéricas |
| Streamlit Community Cloud / Actions del repo público | Streamlit hiberna; las agendas de GitHub pueden demorarse o desactivarse | Ya en uso, útiles para tablero y pruebas, no para esta operación fiscal continuada | Ningún secreto, PDF ni tarea productiva se pone en el repositorio o CI |

Fuentes primarias: [Streamlit: hibernación](https://docs.streamlit.io/deploy/streamlit-community-cloud/manage-your-app),
[Supabase: variables y llaves de servicio](https://supabase.com/docs/guides/functions/secrets),
[agenda y cola de Supabase](https://supabase.com/docs/guides/functions/schedule-functions),
[precios de Supabase](https://supabase.com/pricing),
[límites de Edge](https://supabase.com/docs/guides/functions/limits),
[agenda de GitHub Actions](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule),
[Cloud Run: secretos por job](https://cloud.google.com/run/docs/configuring/jobs/secrets),
[Cloud Run: precios](https://cloud.google.com/run/pricing),
[Secret Manager](https://cloud.google.com/secret-manager/pricing)
y [Cloud Scheduler](https://cloud.google.com/scheduler/pricing).

## Autorizaciones y secuencia mínima

1. Confirmar **proyecto, región y tope de gasto** del host privado, y autorizar
   **solo un ensayo de staging con datos ficticios**, sin agenda real.
   No activar facturación ni crear recursos antes de esa decisión. El costo
   incremental se verifica en ese proyecto: los tramos gratuitos se comparten
   por cuenta y una alerta presupuestaria no es un freno automático.
2. Preparar una revisión fija del job, con arranque apagado e identidad sin
   roles genéricos. Crear por separado la identidad del invocador; en staging
   todavía no necesita un timer. En producción eventual, podrá ejecutar
   únicamente ese job, no desplegar imágenes ni leer secretos.
3. Pedir consentimiento separado para **una app OAuth nueva y revocable, del
   host**, con retorno HTTPS exacto y temporal, una cuenta Zoho verificada
   y únicamente los cuatro scopes ya probados: accounts.READ, folders.READ,
   messages.READ y messages.CREATE. CREATE técnicamente permite enviar;
   bloquear envío en el proceso y separar aprobación de la orden. Dejar los
   dos secretos nuevos en el gestor del host, accesibles únicamente a la
   identidad de ejecución, por recurso. No exportar los actuales del Llavero.
   Proteger el callback de alta con identidad operadora, state y ventana de
   un solo uso; intercambiar y guardar dentro del backend, sin logs de URL o
   cuerpos; retirar el callback tras la prueba. No reutilizar el localhost.
4. Primera verificación en el host: renovar y consultar solo metadatos de
   la cuenta esperada. Verificar que una identidad ajena no lee secretos ni
   ejecuta el job. Luego, si Alan autoriza por separado otra prueba real,
   crear un único borrador propio con PDF sintético, comprobar hash e ID y
   confirmar que la misma obligación no produce otro POST tras reinicio.
5. Antes de cualquier cliente real: usar un origen fiscal autorizado,
   identidad exacta por cliente/período/impuesto/jurisdicción y versión de
   aprobación; otorgar únicamente acceso al expediente aprobado (no
   service_role de Supabase ni tablas generales). Implementar diario durable,
   exclusivo y con bloqueo transaccional por obligación; Cloud Run no
   conserva el SQLite local entre ejecuciones. Conciliar estados antes de
   reintentar y nunca repetir el POST de Zoho si el resultado es incierto.
   Registrar referencia opaca, estado y fechas, no CUIT, URLs de adjuntos,
   cuerpos de correo ni tokens. Validar permisos de producción por separado
   del PR #77. Retirar el invocador y desactivar el job para revertir; mantener
   el historial y revocar solo la credencial de ese host si se autoriza.

Este diseño resuelve **preparación de borradores** sobre evidencia
disponible. No convierte un portal con MFA en acceso desatendido ni autoriza
consultar, presentar, emitir VEP, pagar o enviar. No instalar mientras no se
apruebe el host y el ensayo de staging.
