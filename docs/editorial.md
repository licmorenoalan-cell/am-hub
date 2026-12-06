# Piloto editorial y de informes mensuales

Los menús de Contenidos, Calendario, Aprobaciones e Informes incorporan el flujo v2
cuando el proceso de Streamlit tiene `AM_HUB_EDITORIAL_V2=1`. Sin la bandera, se
mantiene la experiencia anterior. No se publican piezas ni se envían emails,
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
operativa. Con inicio contractual el 01/12/2026, se aplica desde enero de 2027.
El aviso es interno y queda a criterio del equipo cuándo compartir.

## Datos y seguridad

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
  Los reportes editoriales nuevos requieren cerrar y después compartir.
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
3. Instalar `requirements.txt`, desplegar solamente en staging y habilitar la
   bandera. Probar aprobaciones, aislamiento, PDF y carga de videos; validar
   tamaños representativos ya que la previsualización transporta hasta 25 MB.
4. Antes de habilitarlo para clientes reales, inventariar el calendario anterior,
   confirmar qué piezas hay que volver a compartir y validar con el equipo.
   Cada cuenta editorial está aislada; la activación de los menús es global
   para la instancia, no por cliente. No hay migración masiva implícita.
5. Para deshabilitar, quitar la bandera y reiniciar. No borrar las tablas ni
   perder las versiones nuevas: no se muestran con la bandera desactivada.
   En instalaciones con una base externa la app no ejecuta DDL al arrancar.

## Pruebas

- `python -m pytest -q tests/test_editorial.py`: aislamiento, archivos,
  conflictos y cambios de versión, fechas, publicación, cuotas y reportes.
- Con Playwright y Chrome instalados: `python scripts/editorial_local_smoke.py`.
  Levanta el entrypoint real sobre loopback con dos clientes ficticios,
  verifica login, adjunto privado, acciones de aprobación, ancho móvil,
  publicación explícita del informe y descarga PDF. No usa cuentas externas.
