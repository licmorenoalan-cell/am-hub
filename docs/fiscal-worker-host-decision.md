# Dónde ejecutar el worker fiscal sin depender de la Mac

> Decisión vigente: **Mac existente, sin gasto adicional por servicios**.
> Evaluar nube solo si hace falta y existe un tope total real de USD 5
> mensuales. No activar Cloud Run, Cloudflare Paid ni cuentas/recursos
> nuevos. La comparación de opciones pagas abajo queda como antecedente.

### Oracle Always Free: respaldo eventual, no necesario

Oracle ofrece Ubuntu sobre Ampere A1 ARM en la región principal, sujeto
a capacidad. Allí es viable en principio construir la misma imagen para
`linux/arm64`; el fixture pasó en CI Linux, no en una VM A1. Playwright
documenta Ubuntu ARM64, pero el contenedor actual no lleva navegador.
Haría falta una prueba sintética independiente con Chromium y las
dependencias del sistema; no migrar perfiles ni copiar OAuth, cookies o
credenciales. Una VM agregaría operación, custodia, red y un diario
persistente, sin resolver MFA de portales.

El costo de servicio puede ser **USD 0** si la cuenta permanece solo en
Always Free y todos los recursos permanecen elegibles, sin pasar a un
plan pago. El alta verifica tarjeta y puede aplicar una retención
temporal: no asumir monto fijo para todas las cuentas. Oracle advierte
que puede no haber capacidad A1 en la región principal y que puede
recuperar instancias ociosas. No usarlo como único canal para
vencimientos críticos ni crear tráfico artificial. En Google Cloud
los topes cubren servicios elegibles y no garantizan un máximo total
facturado de USD 5, por demoras y cargos fuera del alcance.
[FAQ de Oracle](https://www.oracle.com/cloud/free/faq/) ·
[Always Free: capacidad y ociosidad](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm) ·
[Playwright en ARM64](https://playwright.dev/python/docs/intro#system-requirements) ·
[Límites de los topes de Google Cloud](https://docs.cloud.google.com/billing/docs/how-to/budgets-spend-caps).

## Operación local sin contratar

AM Hub sigue siendo el tablero. Una futura entrega local puede leer un
expediente explícitamente aprobado y pasarlo al ejecutor de la Mac solo
cuando el alcance esté habilitado; no requiere cambiar de hosting ni
copiar las credenciales. El diario existente de SQLite conserva estado
y revisión de agenda en directorio privado local no sincronizado.
El planificador de reanudación pasa a solo revisión si venció la
aprobación, no hay fecha oficial exacta, venció el VEP o ya hubo un
intento. Apagada, suspendida o sin red, la Mac no ejecuta nada; al
volver, el planificador puede clasificar pendientes, no dar por
ejecutadas las horas perdidas. No hay timer instalado.

Próximo paso sin contratar, aún con datos ficticios: validar manualmente
el retorno desde suspensión y, solo si se autoriza, configurar una
identidad local que ejecute el planificador privado al iniciar sesión y
en intervalos mientras la Mac esté despierta. En un primer corte, el
ejecutor prepara archivos locales y deja borrador interno para revisión.
No abrir ACL a Terminal/Python. La creación desatendida en Zoho sigue
bloqueada hasta validar la identidad del proceso con el Llavero ya
existente; una alternativa supervisada no se considera desatendida.
El inventario productivo sigue separado y no depende de instalar #77
sin autorización.

Prueba local del arranque en frío: crear un directorio privado 0700
dedicado, ejecutar `python -m scripts.fiscal_mac_resume_fixture stage
--dir <directorio> --at 2026-12-22T08:00:00-03:00` y, en otro proceso,
`python -m scripts.fiscal_mac_resume_fixture resume --dir <directorio>
--at 2026-12-22T15:00:00-03:00`. El único resultado esperado es
`ready_for_offline_review`, con cero acciones externas. La fecha del
caso es ficticia; no se suspende la Mac ni se instala un timer.

GitHub: se confirmó repositorio público y runners estándar de CI;
su cómputo para repositorios públicos es gratuito, pero no se verificó
el plan ni los consumos/presupuestos de la cuenta. No ejecutar tareas
fiscales reales en ese repo, ni usar almacenamiento medido o runners
pagos. No se cambiaron presupuestos ni se lanzan reintentos bajo una
configuración de costo incierto. [Facturación](https://docs.github.com/en/billing/concepts/product-billing/github-actions)
· [presupuestos](https://docs.github.com/en/billing/concepts/budgets-and-alerts).

Supabase y Cloudflare: no se verificó el consumo o plan particular
mediante una vista de facturación autorizada en esta revisión.
En Supabase Free la pausa por inactividad no da disponibilidad
garantizada. Cloudflare Free puede servir para pruebas públicas o
ficticias pequeñas, pero 10 ms CPU/Worker y 10 min/día de Browser Run
no resuelven el ejecutor actual. No se trasladarán clientes, credenciales
ni el diario fiscal a estos entornos. [Pausa de Supabase](https://supabase.com/kb/faqs/platform/free-project-pausing)
· [Workers](https://developers.cloudflare.com/workers/platform/limits/)
· [Browser Run](https://developers.cloudflare.com/browser-run/limits/).

## Estado comprobado

AM Hub usa Streamlit Community Cloud y PostgreSQL de Supabase. El repositorio
GitHub es público y tiene CI con PostgreSQL efímero. No se comprobó un host
privado ya provisionado para AM Hub, ni plan/región/cupo de la organización
Supabase. No se consultaron secretos, facturación privada ni registros de clientes.
Las plantillas systemd existentes son de preflight y no acreditan un host activo.
La cuenta Cloudflare propia existe según Alan; el sitio de Sites usa un
despliegue administrado separado. No se verificó un plan Workers Paid ni
recursos utilizables por AM Hub. La cuenta de Google Cloud revisada en el
perfil de AM Consultora aún requiere alta y aceptación de términos.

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
| Cloudflare Workers + Queues + Durable Objects | Desatendido, apropiado para tareas de API cortas, no es un host Linux | Free limitado; Paid desde USD 5/mes más consumos. Puerto del orquestador y pruebas de CPU/adjuntos agregan trabajo | Secretos por Worker y ejecución sin ruta pública; cola con entrega repetible, estado transaccional separado; revisar residencia |
| Cloudflare Containers | Ejecuta el mismo contenedor Linux a demanda si se valida compatibilidad | Requiere Workers Paid (desde USD 5/mes, cuotas y sobreconsumo de recursos de contenedor) | Alternativa si se desea un único proveedor ya usado; agrega Worker controlador y hay que resolver diario externo y secretos exclusivos. No equivale al despliegue de Sites |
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

## Por qué no portar hoy el orquestador a Workers

- **Privacidad y secretos.** Es posible un consumidor sin `workers.dev`,
  sin URLs de versión y sin rutas ni dominios; recibe eventos programados
  o de cola, o invocación privada por binding. Los secretos cifrados
  pertenecen al Worker/entorno dedicado, no al sitio ni a una variable
  pública. Cualquier código desplegado a ese Worker podría acceder a sus
  secretos: acotar identidad de despliegue, revisión, y ambientes. No
  compartir llaves de Cloudflare ni el service_role de Supabase.
  [Secrets](https://developers.cloudflare.com/workers/configuration/secrets/),
  [Service bindings](https://developers.cloudflare.com/workers/runtime-apis/bindings/service-bindings/),
  [URLs de versión](https://developers.cloudflare.com/workers/versions-and-deployments/version-urls/).
- **Obligaciones y auditoría.** Si se eligiera Workers, una cola enviaría
  solo un ID opaco y revisión; nunca CUIT, documentos, correos ni credenciales.
  Cada obligación tendría una clave estable y un único registro durable
  transaccional (Durable Object SQLite *o* PostgreSQL, no dos diarios que
  compitan). Reclamar antes del POST, relectura por ID si existe, revisión
  humana si quedó incierto, y alerta por referencia a cola de fallas.
  Queues entrega al menos una vez y en Free la retención es 24 h: no usar
  la cola como fuente de verdad ni dejar que su retry repita un POST.
  Revisar residencia antes de datos reales; límites de jurisdicción de
  almacenamiento no abarcan toda la ejecución ni los logs.
  [Entrega](https://developers.cloudflare.com/queues/reference/delivery-guarantees/),
  [límites](https://developers.cloudflare.com/queues/platform/limits/),
  [Durable Objects](https://developers.cloudflare.com/durable-objects/api/sqlite-storage-api/),
  [ubicación de Queues](https://developers.cloudflare.com/queues/configuration/data-location/).
- **Free no es la base para un vencimiento.** Workers Free tiene 10 ms de
  CPU por invocación (no confundir con espera de red), y Queues incluye
  10.000 operaciones/día. Browser Run Free tiene 10 minutos de navegador/día
  y tres sesiones concurrentes. En Paid Browser Run incluye 10 h/mes,
  luego USD 0,09/h, y tiene cargo por concurrencia adicional. El job
  nativo en Linux no necesita Browser Run para Zoho.
  [Workers](https://developers.cloudflare.com/workers/platform/pricing/),
  [Queues](https://developers.cloudflare.com/queues/platform/pricing/),
  [Browser Run](https://developers.cloudflare.com/browser-run/pricing/).
- **Compatibilidad.** El código actual usa Python CPython, archivos y
  SQLite local, psycopg y Playwright que lanza Chromium. Python Workers
  ejecuta Pyodide/Wasm, y Browser Run ofrece un Playwright adaptado;
  no son sustitutos directos. Cambiar transporte, persistencia y navegador
  para ese runtime duplicaría superficie de pruebas. Browser Run tampoco
  habilita logins desatendidos ni sustituye consentimiento de los portales.
  Cloudflare Containers sí ofrece un entorno Linux, pero requiere Paid
  y un Worker controlador. Si se prefiere Cloudflare, reutilizar **el mismo
  contenedor**, sin diseñar un orquestador paralelo ni activar Browser Run.
  [Python Workers](https://developers.cloudflare.com/workers/languages/python/how-python-workers-work/),
  [Playwright](https://developers.cloudflare.com/browser-run/playwright/),
  [Containers y costos](https://developers.cloudflare.com/containers/platform/pricing/).

**Camino elegido para presupuestar:** Cloud Run Jobs, sujeto a alta
voluntaria de Google Cloud. Preparar un contenedor Linux portable y un
solo diario, sin navegador ni Queue en el primer corte. Si Alan no desea
habilitar Google Cloud, el fallback es probar ese mismo contenedor en
Cloudflare Containers Paid, no abrir una segunda línea de orquestación.
No aceptar términos, contratar, crear recursos ni pedir OAuth como parte de
esta comparación.

## Autorizaciones y secuencia mínima

1. Confirmar **proyecto, región y tope de gasto** del host privado, y autorizar
   **solo un ensayo de staging con datos ficticios**, sin agenda real.
   No activar facturación ni crear recursos antes de esa decisión. El costo
   incremental se verifica en ese proyecto: los tramos gratuitos se comparten
   por cuenta y una alerta presupuestaria no es un freno automático.
   Referencia para presupuestar, no pronóstico: 30 ejecuciones al mes de
   dos minutos, con 1 vCPU y 512 MiB, consumen 3.600 vCPU-segundos y
   1.800 GiB-segundos del job antes de revisar cuotas, red, imágenes y
   diario. El primer ensayo es manual, sin Cloud Scheduler. Si se evalúa
   Cloudflare Containers, USD 5 mensuales es el mínimo de cuenta de
   Workers Paid; Browser Run y Queues no son requisitos del primer corte.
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
