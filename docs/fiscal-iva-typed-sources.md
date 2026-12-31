# IVA: revisión de originales tipificados (admisión V2)

La versión `AMHUB-IVA-ACQUIRED-INTAKE-2` conserva intacta la admisión anterior.
Cada fuente de compras/ventas es `null` o un objeto con `source_kind`, `file`,
`review` y `query_evidence`. Los tres últimos son referencias exactas `{name,
sha256}` a archivos privados del expediente. Los únicos formatos admitidos son
`mis_comprobantes_csv_zip` y `mis_comprobantes_native_xlsx`; no se transforma
un Excel en un ZIP supuestamente original.

La revisión JSON `AMHUB-IVA-TYPED-SOURCE-REVIEW-1` vincula `source_kind`, `role`,
`owner`, `period`, `observed_on`, `source_sha256`, `query_evidence_sha256`,
`coverage: complete_exact_filter_reviewed` y `row_count`. Requiere conservar
la evidencia separada de consulta oficial exacta. La revisión constituye una
observación documental del operador, no una autenticación del portal.

Se valida titular, período cerrado, tipo de documento, identidad, columnas,
moneda, componentes aritméticos, filas y referencias. Una exportación original
realmente vacía, acompañada por la evidencia y revisión exactas
de cero filas, se informa como revisión documental vacía. En Mis
Comprobantes v2.2.7, el resultado nativo sin filas puede conservar el título,
encabezado y una única fila física final sin celdas (r=3). El lector tipificado
reutiliza el guard físico estricto de captura Mis Comprobantes solo con
`row_count: 0` revisado; verifica nuevamente título, encabezado, fila
completamente vacía y fin de la hoja. No tolera otra fila, celda
placeholder/oculta/estilo, dimensión contradictoria o cuenta positiva.
No cambia el original ni inventa un registro. El caso de dos filas
(título y encabezado) sigue aceptado. Jamás se presume cero por ausencia,
corte provisional o falta de consulta, ni se habilita cálculo. Los casos ambiguos y excepciones permanecen HOLD.

El inventario nativo tipificado permite a la recurrencia preservar huellas del
original, celdas, revisión y prueba de consulta. Los comprobantes y criterios
independientes no se reemplazan por esas huellas. La salida ordinaria solo
expone estados y recuentos; la revisión privada debe permanecer fuera de Git.
El nuevo formato de preliquidación tipificado aún no está habilitado, y la ruta
heredada no acepta una clasificación tipificada. No hay cambios a datos, flags,
permisos, credenciales, presentación, importación, VEP, pagos ni borradores.
