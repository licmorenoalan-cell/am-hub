# IVA ya presentado: saldo a pagar y VEP existente (revisión offline)

Este paso complementa el primer cotejo de IVA Simple, **no** lo sustituye.
No habilita la lectura de ARCA, escritura, automatización, generación de
volantes ni borradores. Primero seleccionar y aprobar un expediente preciso,
con el mismo alcance mínimo de `fiscal_supervised_intake`, sin otras fichas.

## Revisión supervisada

1. Aprobar expresamente un CUIT, ficha/tarjeta IVA nacional mensual, período,
   secuencia original y transacción de F.2051 ya presentada. Seleccionar un
   caso con saldo a pagar y, preferiblemente, un volante vigente. Confirmar
   por separado autorización para consultar SCT y recuperar sólo los PDFs
   existentes del mismo caso, no emitir ni descargar otra obligación.
2. En sesión delegada, comprobar identidad/período en Portal IVA y SCT. Cotejar
   saldo final (no saldo técnico), deuda actual, movimientos e imputación,
   y VEP existente: número propio, CUIT, impuesto, período, importe y fecha de
   expiración. La transacción de la DDJJ y el número VEP son referencias
   diferentes. Si falta el propio VEP, hay pagos, débito en curso, estado
   desconocido, una rectificativa, saldo alterado, fecha vencida o diferencia,
   mantener revisión humana. No reemitir/rectificar.
3. En la carpeta privada 0700 fuera de Git, con documentos 0600 del operador
   (sin enlaces ni copias a CI), guardar los archivos ya autorizados:
   `alcance.json`, `ddjj.pdf`, `acuse.pdf`, `sct.pdf`, `vep.pdf`.
   El SCT debe ser una evidencia PDF del saldo/movimientos observados,
   no el VEP, una DDJJ ni otro período.
4. Preparar `iva-pago.json` 0600, revisado por el operador en su
   expediente privado. Campos exactos: `source` = SCT, `tax` = IVA, `cuit`,
   `period`, `transaction`, `sequence` = original, `agenda_revision`,
   `legal_due`, `observed_on`, `balance` (decimal de dos posiciones en
   formato 123.45, sin moneda ni separadores de millares), `payment_status`
   = no_imputation_observed / imputed / bank_pending / unknown,
   `ddjj_sha256`, `acuse_sha256`, `sct_sha256`, `vep` (null si no hay uno,
   o reference / status / expires_on / sha256). Fechas AAAA-MM-DD. Los estados
   son observaciones del responsable, no una prueba de pago ni de conexión.
5. Ejecutar localmente, con el corte explícito de la consulta:

```sh
python -m scripts.fiscal_supervised_intake \
  --private-dir /ruta/autorizada \
  --iva-payable-as-of AAAA-MM-DD
```

   El revisor comprueba en los PDF la conciliación de F.2051/acuse original y
   su posición final, vincula el SCT a sus bytes y a una transcripción exacta
   del operador (no analiza un layout SCT oficial), y exige que coincidan saldo
   final, deuda actual y los campos explícitos del VEP. No se presume que
   ausencia de una imputación observada equivalga a pago pendiente confirmado.
   El parser VEP acepta un layout estrecho con impuesto, CUIT, período, total,
   número VEP y **fecha de expiración** expresos y sin ambigüedades. No
   sustituye la expiración por la fecha legal; formato desconocido = revisar.
   Se bloquea la ventana vencida o la expiración del volante en el día del
   corte, conservadoramente. No se ensayó aún con un VEP IVA de un cliente.

6. Resultado `review_mailbox_before_separate_draft_approval` indica que el
   expediente documental pudo vincularse; **no** autoriza crear el borrador.
   El reporte no muestra CUIT, importes o referencias; el sello
   identifica la revisión privada para cotejar una repetición. Mismos bytes
   y corte producen mismo resultado, sin escritura, DDJJ, VEP o borrador nuevo.
   Un corte histórico no acredita situación vigente.

## Borrador real: autorización separada

Después de esta revisión hay que autorizar expresamente la consulta de
Borradores y Enviados Zoho para ese cliente, destinatario, obligación,
período y referencia. Si ya existe un borrador o aviso, verificar el ID y
no duplicar. No se permite reutilizar una autorización de prueba sintética.
Sujeto, HTML, destinatario único, buzón, revisión exacta y huellas de los
PDF se fijan en la orden separada de borrador y en el escritor autorizado;
si falta una aprobación, la firma, el control de ausencia vigente o la
relectura de adjuntos, el caso permanece detenido.
El primer envío real, pago o cierre de tarjeta queda fuera de alcance.

La prueba actual termina antes de cualquier acción de correo, y conserva
el estado `new_draft_allowed: false` incluso en el mejor caso. No implica que
el escritor de Zoho esté listo para casos reales ni que el saldo esté pagado.

La siguiente etapa de aviso (sin permiso de correo) se detalla en
[expediente → revisión privada de aviso](fiscal-reviewed-notice.md):
alcance, destinatario/buzón, contenido y adjuntos vinculados, y observación
independiente de Borradores/Enviados antes de una autorización de escritor.
