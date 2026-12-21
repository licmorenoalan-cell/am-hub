# Versión vigente para publicar

Cambio encadenado al cierre interno, separado de arte congelado.

Calendario operativo de Equipo y administración: número de versión, estado y acción primaria «Abrir versión para publicar». Se reconsulta la última versión con cliente/ID/revisión exactos. Solo compartida, aprobada o cerrada con cambios (o programada internamente). Publicada/cancelada/borrador/revisión no ofrecen acción.

Prioridad: archivo adjunto creado en esa versión, nunca heredado ni importación histórica. Se abre dentro de la sesión como contenido inline, sin publicar bucket ni URL de media. No implica que una exportación anterior sea el final de una nueva versión.

Canva: el sistema no puede distinguir original/copia por la forma de la URL. Por eso exige una comprobación explícita administrativa de contenido/permisos y copia. En detalle → Verificar copia Canva para publicar → confirmar. Auditoría interna con actor/fecha/versión; no cambia Canva, roles ni estado. Equipo puede abrir la copia ya verificada. La etiqueta advierte que Canva sigue editable, no congelado. Una nueva versión no hereda esa verificación.

Si no hay fuente confiable, muestra aviso; no sustituye con versiones anteriores. Historial conserva enlaces/adjuntos históricos para consulta, nunca acción de publicación. Vista cliente sin controles adicionales.

No publicaciones/programaciones externas, envíos, migraciones ni modificaciones de piezas durante despliegue. Verificación de copias reales pendiente de revisión administrativa individual, sin automatizarla por nombre o enlace.

## Evidencia sintética

- Tests de permisos Equipo/admin/cliente/otro cliente, revocación, CAS, adjunto exacto, JPG heredado, enlace sin verificar, nueva versión y cierre con cambios.
- AppTest sobre calendar_view real: verificar copia como administración, abrir acción como Equipo y abrir PNG inline.
- Navegador loopback con SQLite en memoria, sin configuración productiva: cierre con motivo obligatorio, estado verde, copia verificada y acción primaria; detalle móvil 390×844 legible. No se navegó al Canva ficticio.
- Servidor temporal detenido y puerto 8527 sin listener al cerrar.
- No prueba PostgreSQL adicional ni publicación en Streamlit; las piezas reales no se modificaron.
