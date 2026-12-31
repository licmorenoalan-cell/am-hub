# IVA mensual: de una captura sin ventas al piloto de período cerrado

**No es un cierre anticipado, una declaración ni una liquidación. HOLD.**
Checklist operativo para el caso acotado de un responsable inscripto cuyas
consultas de Mis Comprobantes muestran cero emitidos y comprobantes
recibidos. El volumen pequeño facilita revisar las excepciones, no
autoriza atribuir automáticamente crédito fiscal a una factura A.

## Qué se puede reutilizar antes del cierre

- Una captura genuina nativa de Mis Comprobantes puede verificarse hoy
  con `scripts.fiscal_review_mc_capture` y su manifiesto
  `AMHUB-MC-CAPTURE-1` en directorio privado. La fecha consultada y la
  cobertura provisional quedan fijadas a la observación real; el
  último día disponible es el anterior. Otra fecha de ejecución no
  amplía el rango observado. Un conteo 0 es un resultado del filtro
  observado, no una afirmación de ventas/generación cero de todo el
  período.
- El lector tipificado V2 de la tarjeta utiliza el mismo guard físico
  estricto para el formato nativo sin resultados (título + encabezado y
  posible última fila física vacía exacta r=3), con conteo revisado 0.
  El inventario documental y una prueba de compatibilidad de formato
  previa no crean el objeto de revisión de fuentes de un período
  cerrado. El XLSX original no se transforma a un ZIP ni se elimina su
  fila física. Ninguna captura anterior al último día se promueve a
  fuente final.
- Los F2051 y acuses originales aceptados de períodos anteriores son
  reutilizables sin volver a presentar si sus bytes, identidad,
  referencia, secuencia, fecha y totales concilian. Conservarlos, previa
  revisión, en el expediente privado 0700/0600 exigido; si un original
  existe fuera del legajo protegido, todavía no es admisible como
  archivo de la tarjeta. No recrear un acuse ni un período faltante.
  El saldo técnico/libre informado en un F2051 histórico sigue siendo
  sólo el saldo declarado allí; el acuse no verifica saldo actual,
  imputación ni disponibilidad. Tampoco acredita el tratamiento
  aceptado de cada nueva compra.

## Día del cierre: evidencia mínima y orden

1. **Desde el primer día posterior al cierre legal** (Argentina), no
   antes, verificar la única tarjeta pendiente IVA MENSUAL NACIONAL de
   ese titular/mes y su ficha/perfil exacto. Obtener sólo con su
   autorización la exportación protegida existente:
   Tareas internas → Centro de tareas → Tablero → tarjeta exacta →
   Preparación de período cerrado. Conservar original
   `alcance-preliquidacion.json`, sin reconstruirlo ni copiar el de
   otro anticipo. Debe existir también el registro de política de compras
   aprobado de ese titular: `official_only` si así consta; `drive`
   exige su cotejo independiente (hoy la vía exige ZIP exacto).
   No inferir la política del tamaño o del nombre del cliente. No
   activar permisos, flags o escritor fiscal como parte de este diagnóstico.
2. Generar el **plan de adquisición** existente con las referencias
   revisadas del alcance y política. El plan enumera lecturas; no es
   autorización para entrar en ARCA. En sesión propia/delegada ya
   autorizada, seleccionar inequívocamente el contribuyente
   representado, **no** la identidad del usuario administrador.
   Primer paso en **Portal IVA → DDJJ presentadas**: obtener la
   observación real del mes exacto y fecha actual; si consta
   presentada, seguir sólo el archivo de presentación previa. Si es
   incierto, detener. Si realmente no consta, capturar su evidencia de
   consulta y revisión `AMHUB-IVA-PRESENTATION-OBSERVATION-1`
   separadas y fijadas al alcance. Una lista o ausencia de botón
   anterior al cierre no satisface esta puerta. No abrir, confirmar,
   importar, guardar ni finalizar una nueva DJ para acceder a un dato.
3. Verificar la inscripción actual RI, actividades y criterios
   aplicables del caso, conservando los respaldos de registro y
   normativo; preparar el perfil revisado en el formato
   `AMHUB-IVA-RECURRENCE-PROFILE-1` existente. Usar luego Mis
   Comprobantes → Emitidos y Recibidos, filtros exactos del titular
   y del **mes entero**, consultar el último día cuando esté
   disponible y conservar **los dos originales nuevos** CSV ZIP o
   native XLSX más sus consultas separadas. Para cada original
   generar únicamente desde revisión real
   `AMHUB-IVA-TYPED-SOURCE-REVIEW-1`, con conteo revisado, período y
   fecha argentina de observación, formato y tres huellas distintas
   (original, revisión, consulta). Nada se declara cero por la ausencia
   de un archivo. Verificar si el perfil exige corroboraciones de
   otras fuentes o proveedores con liquidaciones mensuales tardías;
   el expediente no debe tomar como exhaustiva una consulta temprana
   si queda un comprobante aplicable razonablemente pendiente.
   Preparar lo comprobado y repetir sólo las fuentes afectadas antes
   de cierre definitivo, sin mover su período por conveniencia.
4. **Hechos de compras.** Para cada registro recibido recuperar el
   documento original (PDF/foto original o fuente autorizada), no
   basta la fila de Mis Comprobantes. Cotejar identidad/documento,
   componentes fiscales y actividad, concepto y vínculo comercial;
   documentar el contexto de tratamiento y posibles excepciones
   con el contrato de hechos/recurrencia existente. Buscar
   criterio estable explícito revisado o patrón por ítem aceptado
   previamente y verificable (titular, perfil, actividad, proveedor,
   concepto, operación y componentes relevantes), no simplemente
   que el proveedor apareció en otro mes. Si falta el original,
   contexto, historial por ítem o regla válida, ese renglón queda
   excepción; un tipo factura A o IVA visible no prueba crédito
   computable. Si la adquisición realmente confirmó cero ventas,
   no crear una factura, hecho ni regla artificial para satisfacer
   esa rama.
5. **Deducciones vigentes.** En **Mis Retenciones Impositivas** de la
   misma persona representada, impuesto IVA y filtros exactos de
   retenciones y percepciones, conservar exportaciones originales
   separadas admitidas y las dos pruebas de consulta/revisión
   `AMHUB-IVA-CURRENT-DEDUCTION-QUERY-1`. Si esa cuenta delegada
   no dispone del servicio para la sociedad o sólo ofrece datos del
   administrador, falta la autorización de lectura exacta; no
   consultar otra identidad ni concluir cero. Si el portal no ofrece
   exportación vacía genuina, mantener `no_rows_observed` o falta
   evidencia como HOLD, no fabricar encabezados. La cobertura ordinaria
   no prueba otras fuentes, aduaneras, restituciones, extemporáneas
   o elegibilidad de percepciones de otros meses.
6. **Historial y disponibilidad.** La puerta
   `am_hub_fiscal_iva_prior_history` exige los cinco meses
   consecutivos anteriores: por cada uno, F2051 original y acuse,
   exportaciones de retenciones/percepciones aplicadas y fuente
   independiente de percepciones para contrastar usos, en sus
   formatos observados. Un par de un solo mes o un saldo arrastrado
   no satisface la puerta. Si el contribuyente no estaba obligado
   en alguno, no hubo filas históricas, faltan originales o el
   formato histórico no está admitido, documentar el hecho y dejar
   HOLD hasta una revisión específica del contrato; no inventar
   meses, partidas o archivos para satisfacer el inventario.
   En **Sistema de Cuentas Tributarias** de ese mismo titular
   obtener por separado saldo por origen (IVA 30, establecimiento 0,
   hasta mes anterior, al menos el intervalo de cinco meses) y
   usos/ajustes/imputaciones/pagos hasta fecha observada, con sus dos
   pruebas independientes y manifiesto
   `AMHUB-IVA-CURRENT-SCT-QUERY-1`. Si la cuenta consultada no
   corresponde a la sociedad, está incompleta, muestra consulta sin
   filas o no se puede verificar disponibilidad, el saldo histórico
   no se convierte en crédito disponible.
7. Ensamblar los archivos ya seleccionados con
   [el CLI real de una tarjeta](fiscal-iva-one-card-pilot.md):
   `fiscal_review_iva_one_card --capture-selection-name ...`.
   Conserva referencias originales y aplica sus controles en orden;
   no genera revisión o documento nuevo. Un período sin ventas
   todavía exige el **original real de cero filas** y consulta
   revisada; el cálculo no es cero por un faltante. Los candidatos
   técnicos sólo se obtienen cuando todas las propuestas tienen
   respaldo. Completar triage independiente de deducciones, usos y
   saldos; cualquier fuente faltante se enuncia por su rol.

## Límite explícito del piloto actual

El CLI de una tarjeta y su triage son diagnósticos documentales; no
generan una preliquidación fiscal real ni habilitan presentación. El
ensayo integrado con segunda fuente de inventario y controles
independientes (`fiscal-iva-readiness-rehearsal`) sigue siendo DEMO:
un titular real no atraviesa ese gate. La evidencia real de período
cerrado, alcance, clasificación exacta, deducciones y disponibilidad
es condición necesaria, no suficiente, para un futuro proveedor real
de preliquidación revisado independientemente. No usar el mismo XLSX
para fabricar una supuesta segunda fuente, sustituir DEMO por un
titular real ni trasladar automáticamente el arrastre informado.
Planificar la verificación y ruta habitual de respaldo con tiempo
suficiente antes del vencimiento oficial, sin esperar al último día
si falta acceso autorizado o un respaldo indispensable. No efectuar
presentación, VEP, pago, cambio de registros o aviso sin su propia
revisión/autorización.
