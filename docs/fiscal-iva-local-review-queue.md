# Cola local de revisión IVA de período cerrado (sin operación fiscal)

El operador puede revisar secuencialmente varios expedientes **ya capturados y autorizados individualmente** sin volver a escribir el mismo comando. Esta cola no hace una exportación múltiple desde AM Hub, no abre ARCA, no descarga documentos, no reutiliza una autorización previa y no obtiene acceso a otra tarjeta. La captura y el alcance vigente de cada tarjeta siguen dependiendo de la autorización y el flujo de una tarjeta. No transforma una revisión local en autoridad vigente.

1. Para cada tarjeta IVA mensual nacional del mismo período cerrado, obtener el alcance individual por el circuito supervisado existente. Conservar `alcance-preliquidacion.json`, su SHA-256 exacto, el índice privado de capturaV2 o selección revisada, originales y política individual en sus carpetas privadas existentes. El alcance no sustituye la observación actual de DDJJ presentadas, las pruebas de fechas/filtros, compras/ventas, deducciones, historia, saldos ni clasificación.
2. Crear localmente un manifiesto **privado** de revisión de hoy, con las filas en orden (máximo 50). Cada una requiere `case_dir`, `policy_dir` y `scope_sha256`; rutas absolutas canónicas. Opcionales: `source_dir`, `history_dir`, `drive_dir`, `archive_dir`, `capture_name` o `capture_selection_name`, `recurrence_name`, `drive_manifest_name`, `archive_index_name`. Los últimos tres nombres explícitos necesitan un selector de captura explícito. Sin selector se usa el índice de una tarjeta ya existente, nunca se crea otro. Mismos contratos y validadores del flujo individual; identidades y referencias no se reconstruyen ni se infieren. `reviewed_on` es la fecha local Argentina de esa revisión y `period` el período cerrado común, no la fecha de vencimiento. El archivo no debe quedar en un repositorio ni en un canal compartido.
3. Ejecutar desde el checkout aprobado, sin imprimir el manifiesto ni copiarlo a logs:

```sh
python -m scripts.fiscal_review_iva_queue < /ruta/privada/manifest-local.json
```

Formato (esquema ilustrativo; no usar estos valores como clientes, rutas, hashes ni autorización real):

```json
{
  "format": "AMHUB-IVA-LOCAL-REVIEW-QUEUE-1",
  "reviewed_on": "<YYYY-MM-DD local hoy>",
  "period": "<YYYY-MM cerrado>",
  "cases": [{
    "case_dir": "<ruta privada absoluta>",
    "policy_dir": "<ruta privada absoluta>",
    "source_dir": "<ruta privada absoluta>",
    "scope_sha256": "<hash exacto del alcance autorizado por separado>"
  }]
}
```

El programa no lee índices ni originales de casos que no superan el alcance local exacto y el período; comprueba todos los alcances primero y retiene todas las apariciones de un duplicado (hash o titular + período). Un caso faltante, caducado, duplicado o inconsistente no detiene otros alcances independientes. No busca carpetas, no modifica archivos y no imprime rutas, identidades, CUIT, hashes ni importes. El orden `slot` permite al operador localizar cada expediente en su manifiesto privado. La revisión utiliza las referencias existentes y vuelve a comprobar la huella del alcance. El revisor original valida la frescura de las observaciones y comprueba los documentos exactos; si cambia el día local, detener y recapturar antes de operar.

Cada salida tiene un estado, `checkpoint`, instrucciones del revisor individual cuando están disponibles, listado de faltantes y, si aplica, resultado documental técnico o archivo presentado revisado. Ningún estado es una liquidación final: incluso `technical_candidates_reviewed_independent_controls_pending` requiere comprobaciones tributarias independientes, comprobabilidad del crédito/deducciones, saldos/uso actuales y autorización de cualquier futura operación. `archived_pair_reviewed_no_repeat` no autoriza volver a presentar, pagar o enviar. La cola siempre devuelve código 2 (HOLD), con `external_actions=0`, sin escritores ni DDJJ/VEP/pagos/drafts/envíos; no altera permisos, tarjeta, calendario o datos productivos.
