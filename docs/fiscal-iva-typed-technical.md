# IVA: candidato técnico tipificado, sin efectos fiscales

Este lector local independiente utiliza el expediente de captura V2 existente
(`AMHUB-IVA-ACQUIRED-INTAKE-2`) y el paquete de recurrencia ya revisado
(`AMHUB-IVA-RECURRENCE-1`). No modifica los originales, no accede a la base de
datos, ARCA, Zoho ni Drive, ni crea una tarjeta o mueve un estado. No se conecta
a la interfaz de la aplicación ni activa ningún escritor.

`review_typed_technical(case_dir, source_dir, policy_dir, request_bytes,
capture_bytes, recurrence_bytes, history_dir=..., drive_manifest_bytes=...,
drive_source_dir=...)` recibe tres documentos JSON privados. El primero es
`AMHUB-IVA-TYPED-TECHNICAL-1` y contiene exclusivamente `format`,
`capture_sha256`, `recurrence_sha256` y `drive_manifest_sha256` (nulo si no
corresponde). Los originales y referencias se leen mediante el lector privado
existente, nunca mediante rutas adivinadas o textos convertidos a un ZIP.

1. Valida el expediente V2 completo, período cerrado, tarjeta/agenda/perfil
   único y observación documental de no presentación. La observación no
   equivale a estado oficial comprobado en vivo. Requiere ambas fuentes
   oficiales tipificadas como completas con evidencia de consulta exacta.
2. Vincula el mismo cliente, perfil, período, titular, fuentes y revisiones
   a una única recurrencia. Utiliza el motor ya existente, con hechos de
   comprobantes originales y criterios vigentes o tratamientos históricos
   aceptados por renglón. No pide volver a clasificar cada categoría estable;
   los hechos nuevos, faltantes, contradicciones, notas de crédito, moneda
   extranjera, componentes sin conciliar y demás casos fuera del criterio
   quedan en revisión. No aplica una regla por semejanza superficial.
3. La política de compras se verifica por el expediente exacto. Para
   `official_only` se requiere la decisión explícita del registro. Para
   `drive`, no se completa la revisión sin el mismo ZIP oficial, revisión,
   fecha y una comparación documental independiente Drive completa por el
   lector ya existente; una copia de ARCA no sustituye los originales. La
   vía XLSX con política Drive permanece HOLD hasta contar con comparador
   independiente adecuado para ese formato. No se suman las compras Drive
   como una segunda fuente de facturas. Política pendiente/desconocida o
   ambigua, HOLD.
4. Solo cuando la cobertura declarada y las propuestas de cada fila están
   completas, devuelve dos magnitudes separadas: débito candidato y crédito
   de compra **potencial**, nunca saldo técnico neto, saldo a favor, saldo a
   pagar, deducciones aplicables, ni liquidación. Un archivo original
   legítimamente vacío requiere su encabezado y evidencia de consulta
   revisada; un faltante o un error no es cero. Una excepción retiene todo
   el importe técnico candidato y devuelve solo recuentos de excepciones.
5. Relee las referencias de recurrencia y el expediente original antes de
   devolver siquiera estas magnitudes. No persiste, muestra datos privados
   por comprobante o expone ni usa credenciales.

La evidencia de origen, la comprobación de no presentación, criterios y
clasificaciones históricas son observaciones vinculadas por huellas y no
certificación externa. Siguen HOLD el crédito fiscal computable, retenciones,
percepciones, usos previos, saldos disponibles, ajustes, presentación,
importación, VEP, pago y correo. Para diciembre de 2026 debe esperarse cierre
real y fuentes contemporáneas. No reemplaza el control de Rubén/Alan.

El lector requiere hechos de documento/recurrencia ya armados y verificados
por el flujo existente; no inventa comprobantes o clasificación a partir de
un listado. El paquete de captura debe dejar `prepare_request` nulo, pues
la preparación heredada V1 no admite todavía el manifiesto tipificado.
El lector se invoca privadamente, en memoria, sin salida a archivos ni a
servicios externos. Los casos de prueba usan fuentes sintéticas, no clientes.
