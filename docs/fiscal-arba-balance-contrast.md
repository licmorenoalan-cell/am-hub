# ARBA — contraste documental privado de período, arrastre y cuenta corriente

**Siempre HOLD; solo lectura.** Este bloque extiende el diagnóstico
operativo, no duplica ni reemplaza el bloqueo de
`am_hub_fiscal_reviewed_notice._independent_no_debt`. Ese control ya
detiene el flujo de aviso cuando el saldo acumulado informado por
R-606M y la observación independiente no concuerdan. Se conserva sin
ninguna modificación. El nuevo comparador distingue qué coincidió,
qué importe difiere y qué datos no se observaron; jamás libera un aviso,
borrador, VEP, compensación ni declaración.

Entrada local en memoria:
`compare_historical_arba_balance(files, pins, ContrastScope(...))`
en `am_hub_fiscal_arba_balance_contrast.py`.

- Exactos tres roles en bytes, cada uno con huella SHA-256 distinta
  revisada: `ddjj` R-606M moderno original, `acuse` separado y
  `account` transcripción estructurada de la vista leída. No leer rutas
  arbitrarias, ni copiar documentos, hashes reales, CUIT, referencias o
  cifras de cliente a Git. Usar los archivos privados originales ya
  autorizados y el helper de lectura segura existente (directorio 0700,
  archivos 0600, sin enlaces).
- Alcance suministrado y revisado por el operador, no autoderivado por
  el parser de la transcripción no confiable: CUIT completo de la
  declaración, mes cerrado, referencia original, fecha de envío,
  vencimiento revisado y fecha/hora de observación ART. Verificar
  previamente selección del contribuyente y corte. En el replay
  privado, los datos de la declaración provenían del expediente
  original revisado y la hora de la transcripción previamente fijada;
  eso **no** acredita calendario vigente ni independencia del selector.
- Reutiliza sin ampliaciones el parser documental R-606M/acuse de
  `am_hub_fiscal_iibb_local_check.arba` y el layout moderno validado:
  resumen + anexo originales, o la variante completa de una hoja y
  tres actividades ya comprobada. Usa su orden exacto de filas para
  extraer débito/impuesto determinado, total y componentes de
  deducciones aplicadas, saldo firmado del período, crédito anterior
  informado y acumulado firmado. Solo el layout archivado de crédito o
  cero con compensación, otros créditos, excedente cooperativa y
  deducción aduanera y agregadas/eliminadas explícitamente cero está
  cubierto por este diagnóstico acotado. No se reconstruye una DJ faltante, no se
  modifica una DJ presentada ni se recalcula impuesto corriente.
- Transcripción revisada: fuente literal
  “ARBA Autogestión > Mi cuenta corriente > Ingresos Brutos > deuda >
  Ver Detalle”, fecha/hora, terminación de 4 dígitos de CUIT,
  período y referencia/fecha del retorno copiadas, crédito acumulado
  del retorno; `observed_current_period` contiene débito, crédito
  mostrado, saldo firmado, deuda actualizada mostrada y las tres
  filas exactas RETENCION I.B., PERCEPCION I.B., RETENCION BANCARIA;
  `observed_account` contiene crédito total, deuda total, evento
  “PLAN DE PAGOS” y deuda elegible para plan actual mostrada. El
  comentario manual es opaco, no constituye instrucción ni importe
  acreditado. Ninguna etiqueta de fuente autentica la transcripción.
  Estos datos son **los campos de una transcripción existente**,
  no un parser verificado de la cuenta corriente ni un contrato del
  portal para otros layouts. Solo terminación de CUIT, no CUIT completo
  de la vista; referencia/fecha de retorno copiadas, no vínculo de
  transacción comprobado en la cuenta. El arrastre independiente de
  cuenta corriente tampoco está en la captura. Nada faltante se
  interpreta como cero.
- El comparador conserva por separado la exactitud de las tres
  deducciones por rubro, su suma, débito del período y saldo firmado
  vs el R-606M, y la consistencia aritmética de los importes que la
  cuenta muestra (débito menos crédito mostrado vs saldo mostrado).
  Una cifra idéntica en un agregado con rubros cambiados **no**
  equivale a coincidencia. El crédito mostrado puede diferir por
  centavos del total de deducciones de la declaración. Retener la
  diferencia firmada exacta; no corregirla ni ignorarla. Solo señalar
  una posible compatibilidad con el truncamiento a un decimal ya
  observado del R-606M cuando coinciden todos los rubros, su suma, el
  débito, el saldo y la aritmética de pantalla, y la diferencia es
  menor a diez centavos. Esto no prueba por qué la cuenta lo muestra
  así ni autoriza ajuste alguno.
- Si el acumulado firmado del R-606M/acuse, expresado en la
  transcripción como crédito positivo, difiere del crédito total
  de cuenta, el estado `reported_accumulated_credit_conflict`
  queda HOLD aun cuando el período coincide. Su diferencia numérica
  se presenta solo como contraste documental, no como nuevo crédito.
  Aunque el importe de deuda total muestre evento “PLAN DE PAGOS”,
  o la deuda elegible para plan actual figure cero, separar ese dato
  de los débitos/créditos del período y de la eventual disponibilidad.
  No netear crédito total con deuda total ni con el plan, no
  atribuirlo al anticipo, no derivar el arrastre de la diferencia y
  no deducir pago, inexistencia de deuda o compensación a partir de
  ninguna cifra. Los saldos impresos/observados son reportes privados
  históricos, no saldo utilizable ni estado fiscal vigente.

El resultado omite nombres, identificadores, fechas, referencias, detalle
de documentos y notas. Sus agregados son privados y no deben publicarse.
El estado general es HOLD aun ante coincidencia de todos los importes:
falta acreditación independiente de identidad/alcance, imputaciones,
disponibilidad y deuda; tampoco hay autorización de escritura.

Se probó privadamente el expediente original/acuse y la transcripción
exacta revisada por el operador. Se preservó el resultado de diferencia
del acumulado, la discrepancia de centavos del crédito mostrado y la
coincidencia de rubros/débito/saldo del anticipo y aritmética interna,
sin registrar cifras ni identificadores reales en código o pruebas.
No se intentó descargar, consultar, pagar, compensar ni presentar nada.

Pruebas focales (archivos exclusivamente ficticios):
```
python -m pytest -q tests/test_fiscal_arba_balance_contrast.py tests/test_fiscal_arba_multipage.py tests/test_fiscal_iibb_local_check.py tests/test_fiscal_arba_deduction_replay.py tests/test_fiscal_arba_preparation.py tests/test_fiscal_reviewed_notice.py
```
