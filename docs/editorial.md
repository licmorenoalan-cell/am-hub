# Espacio editorial e informes mensuales

Los menús de Contenidos, Calendario, Aprobaciones e Informes incorporan el flujo v2
para las cuentas con Ecosistema digital activo. `AM_HUB_EDITORIAL_V2=0` es
el interruptor de reversión. No se publican piezas ni se envían emails,
push o notificaciones a terceros. «Programado» registra una fecha interna y
«Publicado» registra retrospectivamente una publicación efectivamente realizada.

## Alcance por cuenta

No se activan cuotas ni se inicializa ningún cliente real de forma automática.
El perfil opcional debe habilitarse únicamente en la cuenta para la cual se
verificó el Anexo, con la fecha de inicio acordada. Instagram: 3 publicaciones
de feed por semana y 4 Reels/piezas audiovisuales al mes según disponibilidad;
historias aproximadas día por medio. Facebook: adaptación, no cuota adicional.
LinkedIn: 2 publicaciones/semana; circulares: hasta 4/mes; Web: actualización
mensual de Noticias/Novedades con material aprobado. No se atribuye pauta
contratada por activar este perfil. La semana contractual se aplica después
del primer mes y está sujeta a insumos/novedades; antes se muestra la anticipación
operativa. El inicio se configura según la fecha acordada.
El aviso es interno y queda a criterio del equipo cuándo compartir.

## Datos y seguridad

- **Seguimiento** reúne seguimientos editoriales elegidos por el equipo, sin
  importar Tareas internas ni requerir Consultoría. Se guarda primero como
  borrador privado. Compartir publica una copia del estado en el portal:
  las próximas ediciones siguen privadas hasta volver a compartir.
  El avance solo figura si se informa. El responsable puede quedar sin asignar,
  ser Alan, un integrante activo asignado a la cuenta o un perfil cliente activo
  de esa cuenta. Se guarda su identificador; se muestra su nombre y si es del
  equipo o del cliente. Asignar no comparte ni notifica. Un pedido admite una respuesta con observación,
  link HTTPS y/o adjunto privado (PDF, JPG, PNG de hasta 12 MB). El equipo
  puede volver a solicitarlo sin borrar las entregas previas. Los archivos
  se recuperan por cuenta e identificador solo al preparar la descarga.
  Usa las tablas editoriales existentes; no requiere una migración adicional.
  La lista usa la misma semana que la agenda. Los seguimientos pendientes sin
  vencimiento se muestran aparte y **Todas** recupera las demás fechas. Cada
  tarjeta abre su edición o historial en contexto; guardar no comparte.

- Una pantalla: Calendario (cliente) o Contenidos (equipo) reúne estrategia y
  agenda por día. Plan de trabajo enlaza a esa misma pantalla donde corresponde;
  Aprobaciones conserva el filtro de pendientes. La estrategia es una ficha
  mensual breve con foco por semana/canal; el resumen muestra solo el foco de la
  semana de la agenda que se está viendo. Guardar no comparte. Una edición mantiene la
  versión compartida anterior; responsables e insumos internos nunca se entregan
  al cliente. Las piezas pueden vincularse al mes sin saltarse la aprobación editorial.
- Jornada es un evento, no una publicación. Puede pasar de propuesta a
  confirmada, reprogramada o realizada. Solo realizada requiere fecha real;
  actualizar no reemplaza lo ya compartido hasta compartir la versión actual.
  La locación es interna salvo selección explícita. Usar la agenda compartible
  solo para información apta para el cliente. El evento puede enlazarse a la
  solicitud existente de Materiales sin mover ni copiar archivos; el informe
  usa ese vínculo para evitar duplicar la misma jornada.

- Los metadatos y archivos se guardan en tablas nuevas, con lectura por cuenta.
  La tabla de archivos es privada: nunca se crea un objeto público ni se sirve
  una URL de medios genérica de Streamlit. La previsualización carga el archivo
  bajo demanda en el navegador de la sesión autorizada. Los enlaces externos
  se abren sin insertarlos ni descargarlos desde el servidor; sus permisos son
  los del proveedor. No cargar fotos o videos que no se puedan compartir con el cliente.
- Un cambio de versión cierra la revisión anterior e invalida su aprobación.
  Un registro publicado es inmutable. Compartir/enviar en la aplicación significa
  hacerlo visible en el portal, sin contactar al cliente por otro canal.
- Los registros CSV/Postgres anteriores siguen intactos. El equipo puede copiar
  una pieza anterior como borrador idempotente; jamás se hereda una aprobación.
  Cargas de PDF antiguas marcadas Disponible/Compartido siguen accesibles.
  Los reportes editoriales nuevos requieren guardar la edición, cerrar el
  borrador guardado y después compartir la versión cerrada.
- El informe separa fecha prevista de fecha real. Solo toma métricas globales
  de un reporte previo del mismo mes explícitamente disponible o compartido
  y sin otra versión competidora; no les atribuye un canal ni las agrega a
  métricas cargadas manualmente.
  Campañas sin mes no se imputan; una grabación requiere fecha real registrada.
  Los hitos se leen del plan digital y los reportes previos sirven de referencia.
  El archivo de respaldo de campañas de producción no tiene mes por defecto:
  ingresarlas a mano con fuente hasta contar con datos fechados. Tampoco se
  toma una publicación antigua como publicación comprobada sin validación.
- No se usan nombres, documentos, credenciales ni creatividades del cliente
  en las pruebas. El PDF reutiliza el logo institucional ya versionado.

## Activación y reversión

1. Trabajar sobre un entorno de staging, con su base propia, usuarios de prueba
   y sin las credenciales de producción. Sin `DATABASE_URL` el módulo usa SQLite
   local; se puede fijar `AM_HUB_EDITORIAL_LOCAL_DB` y `AM_HUB_DATA_DIR` a rutas
   temporales. No copiar secretos al worktree ni al repositorio.
2. Para Postgres, hacer copia de seguridad y ejecutar
   `migrations/001_editorial.sql` como el propietario de las tablas (o con una
   cuenta de migración que deje propiedad/accesos al rol de backend). El
   servicio Streamlit debe conectarse por SQL al backend, nunca como rol
   anónimo de PostgREST. No agregar políticas públicas. Comprobar permisos
   de lectura/escritura en staging con el mismo esquema de privilegios.
3. Instalar `requirements.txt` y probar primero en staging. Probar aprobaciones,
   aislamiento, PDF y carga de videos; validar
   tamaños representativos ya que la previsualización transporta hasta 25 MB.
4. Para un piloto limitado, fijar `AM_HUB_EDITORIAL_CLIENTS` al nombre exacto
   de la cuenta del portal (usar `|` para separar cuentas explícitas).
   Si falta la variable, la bandera habilita todas; con valor vacío no habilita
   ninguna. Usar una cuenta ficticia para staging y validar que una segunda
   quede en la experiencia anterior. Antes de habilitar una cuenta, revisar
   su calendario anterior y confirmar qué piezas se deben volver a compartir.
   No hay migración masiva implícita ni se cambian asignaciones o permisos.
5. Para deshabilitar, fijar `AM_HUB_EDITORIAL_V2=0` (o vaciar la lista) y reiniciar. No borrar las tablas ni
   perder las versiones nuevas: no se muestran con la bandera desactivada.
   En instalaciones con una base externa la app no ejecuta DDL al arrancar.

## Pruebas

- `python -m pytest -q tests/test_editorial.py`: aislamiento, archivos,
  conflictos y cambios de versión, fechas, publicación, cuotas y reportes.
- Con Playwright y Chrome instalados: `python scripts/editorial_local_smoke.py`.
  Levanta el entrypoint real sobre loopback con dos clientes ficticios,
  verifica login, llegada desde Plan de trabajo, estrategia, jornada, adjunto
  privado, aprobación, exclusión de otra cuenta, ancho móvil y descarga PDF.
  No usa cuentas externas. SQLite no verifica el DDL, RLS, permisos de PostgreSQL
  ni el comportamiento con archivos grandes: son condiciones de salida de staging.

## Pendientes del contrato (no implementados)

- **Cláusulas 6.1–6.5 y 7.1–7.4:** registrar referente autorizado y distinguir
  validación técnica de aprobación editorial. Registrar pedidos escritos de
  insumos/accesos, fecha, evidencia, respuesta, bloqueo y reprogramación vinculada
  a las piezas. Usar permisos delegados; no almacenar contraseñas. El reloj de
  siete días no resuelve por sí solo demoras ni urgencias.
- **Anexo I, alcance editorial:** congelar el calendario mensual aprobado por
  ambas partes como base. Medir el margen acumulado de hasta 20% sobre piezas
  principales, sin contar adaptaciones; no absorber cambios sustanciales,
  urgencias o mayor complejidad automáticamente. Registrar adicionales autorizados
  y arrastres al siguiente mes cuando sean imputables a AM. No aplicar redondeos
  ni aprobar cantidades sin criterio acordado.
- **Anexo I, seguimiento y entregables:** calendarizar reunión mensual y enlazar
  la minuta ya disponible en Plan de trabajo. Definir flujos de revisión,
  evidencia y entrega para circulares y Novedades web; documentar métricas por canal.
  La producción presencial puede ser media jornada de 3–4 h cuando haga falta,
  o concentrarse cada dos/tres meses. La agenda no promete una jornada mensual.
- **Cláusulas 8.6 y 11:** preparar exportación verificada por cuenta y checklist
  de salida en 10 días corridos: archivos fuente abonados, devolución de activos
  y permisos, entrega de datos de AM Hub y retiro de accesos. Acordar inventario,
  documentación administrativa, retención, eliminación, copias y manejo de datos;
  no remitir datos confidenciales a IA o terceros sin autorización escrita.
## Servicio contratado

Desde **Contenidos** (equipo/admin) o **Calendario** (cliente), la ficha vive en
el mismo espacio editorial. Es editable por el equipo autorizado para la cuenta;
el portal del cliente solo muestra la última copia compartida. Guardar no reemplaza
esa copia. Las observaciones internas nunca forman parte de la copia compartida.
Retirar la ficha no borra su borrador. Los enlaces HTTPS se abren sin pedirlos al
servidor y mantienen los permisos del proveedor: no se publican ni se conceden accesos.

El editor reúne **Resumen**, **Metas** y **Enlaces de marca**. Los cambios sin
guardar se conservan al volver a la ficha en la misma sesión. **Listo** termina
de editar una fila; **Guardar borrador** guarda toda la ficha. Para que el cliente
la vea hay que usar **Compartir con el cliente**, fuera del editor.

En **Contenidos** (equipo) o **Calendario** (cliente), las cuatro pestañas
separan la agenda, la estrategia, el seguimiento y los informes. **Todas las
fechas** es el punto de partida; al elegir una semana, estrategia e informes
usan el mes de su jueves. Los filtros de la agenda no afectan el seguimiento.
**Servicio contratado** abre la ficha en el mismo espacio.

El PDF mensual presenta cantidades por red y formato. Las previstas y pendientes
usan la fecha de agenda; las publicadas, la fecha real que registró el equipo.
Los borradores nuevos eligen hasta seis muestras, primero publicaciones reales
y luego aprobaciones sin publicar. Solo se muestran versiones aún autorizadas
de la cuenta; si no hay vista previa compatible se ofrece el enlace guardado.
El equipo puede agregar referencias manuales con enlaces ya públicos, que no
se cuentan como publicaciones verificadas. No se consultan redes ni se cambian
permisos de los enlaces. En informes cerrados anteriores, el PDF adopta la tabla
sin regenerar ni añadir muestras a la versión existente.

El avance usa versiones vigentes e IDs únicos. Las aprobaciones y la programación
se imputan por fecha de agenda, las publicaciones por fecha real registrada, en
horario argentino. Una cancelación anterior a la publicación queda en el historial
pero deja de sumar. El mes muestra sus ventanas semanales individualmente y no
prorratea límites cortados. Una condición se muestra junto a la cantidad y no se
infiere un incumplimiento; un tope es una referencia, no un mínimo. El borrador de
informe toma las metas de la copia compartida; informes ya cerrados no se actualizan.
Las copias anteriores continúan funcionando. No hace falta una migración adicional:
se usa la misma tabla editorial por cuenta, con un tipo de registro separado.
# PDF de revisión en una pieza

En **Marketing digital → Calendario → Ver detalle**, abrir **Documentos de revisión
(PDF)** y guardar el archivo como privado. El mismo bloque está disponible al
editar una pieza. En una versión ya compartida y todavía en revisión, la
persona que puede compartir la pieza puede usar **Compartir este PDF con el
cliente**. Agregar o compartir un PDF no altera el estado, la aprobación,
la creatividad ni el copy. Una versión nueva no hereda estos documentos;
los ya compartidos se pueden consultar en la versión histórica correspondiente.

Se reutilizan las tablas privadas de Contenidos sin migración. Hasta tres
documentos por versión, 12 MB y 30 páginas por archivo. Se rechazan los PDF
cifrados o con acciones y formularios. Las vistas previas son imágenes de una
página generadas con Poppler; se declara `poppler-utils` para Streamlit.
Si Poppler no está disponible o no puede generar la página, se conserva la
descarga privada desde el detalle. Los PDF no aparecen en el material para
publicar ni se incrustan en un visor de PDF.

Ensayo local: `python scripts/editorial_local_smoke.py --review-pdf`.
