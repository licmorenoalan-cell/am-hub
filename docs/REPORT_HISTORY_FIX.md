# Reportes: calendario anterior

Base f7f0560f73242b746c1a15fb88da9e0fbced693d. Rama independiente codex/report-history-fix, sin commits del correo CPaaS.

Bug confirmado: report_snapshot recibía legacy pero el renderer/PDF no mostraban ese bloque. Sus contadores sólo usaban piezas editoriales nuevas. load_contenidos proyecta fecha de calendario, estado, canal y formato; no tiene fecha real de publicación. Por eso no es válido sumar un estado histórico Publicado a publicaciones reales del mes.

Corrección: resumen separado por canal/estado bajo «Calendario anterior · evidencia histórica», con fuente y advertencia de fecha de agenda/publicación no verificada. Sólo fechas ISO válidas del mes; duplicados por ID y piezas ya adoptadas se excluyen. Registros sin fecha válida se cuentan aparte sin atribuir mes. La fecha real de piezas nuevas sigue determinando publicaciones, aunque la agenda sea de otro mes. No se infieren fechas, métricas ni cambios de estado.

El resumen cliente respeta los mismos estados compartibles del calendario anterior; pendientes privados no se incluyen. No se cambian roles, accesos, almacenamiento de PDFs, ni save_report. Regenerar sólo actualiza auto del borrador, conserva notes/manual y closed. Informes cerrados no se regeneran automáticamente. Para ver el nuevo resumen en un borrador anterior hay que pulsar Regenerar datos automáticos; no cerrar ni compartir por esta corrección.

Pruebas aisladas: 398 passed, 1 skipped (constancia fiscal ausente), Python3.9.6; py_compile de app/Pocket/core/módulos/scripts y pip check aprobados. Cinco pruebas nuevas: fixture sintético 13 Publicado +4 Pendiente, PDF, filtros de cliente, deduplicación/adopción/fecha inválida, publicación real fuera del mes y AppTest del entrypoint report_view para dos actores staff (admin/equipo), selector diciembre→noviembre→diciembre, regeneración y preservación de notas/versiones compartidas. Estos actores no suplantan las cuentas reales de Alan/Lali.

Conteos productivos 13/4 fueron comunicados por el padre, no consultados en base ni copiados a fixtures; el fixture reproduce la cantidad con datos inventados. No está confirmado cuántas de esas filas son históricas frente a piezas nuevas. La pestaña de producción disponible mostró login; la revisión automática rechazó pulsar contraseña para comprobar autofill. No se reintentó ni se usaron credenciales. Validación visual autenticada y acceso real de Lali pendientes.

No se envían correos, no se cambian tarjetas ni se comparte un informe. No migraciones. Reversión de código: revertir únicamente este commit; los snapshots nuevos conservan campos extra que versiones anteriores simplemente ignoran.
