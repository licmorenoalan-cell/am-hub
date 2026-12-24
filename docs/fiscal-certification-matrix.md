# Certificación fiscal supervisada (automatización apagada)

No usar la existencia de una tarjeta, un saldo técnico, un VEP ni un
borrador como constancia de presentación o de pago. Cada avance exige una
obligación exacta (titular, impuesto, período, jurisdicción y revisión) y
evidencia independiente por etapa. Este plan no autoriza ninguna operación.

| Ruta | Evidencia ya disponible o ensayo | Evidencia pendiente y prueba de solo lectura |
|---|---|---|
| IVA | Caso de saldo a favor enlazado a tarjeta exacta y cotejado con F.2051/acuse archivado. También se concilió otro par histórico con saldo a pagar. El parser de doble panel distingue saldo técnico y final. | Para cerrar el caso a pagar: tarjeta exacta, comprobante del mismo VEP con impuesto/período/importe y fecha de expiración, e información independiente de estado e imputación. Verificar aviso previo antes de siquiera considerar un borrador. No volver a presentar ni emitir. |
| Convenio CM03 | Ensayo art. 2 por jurisdicción. Dos tickets 5866 archivados del mismo titular coinciden con período y transacción esperados; el ticket solo no acredita detalle, secuencia ni saldo. El par sintético válido exige CM03 y ticket del mismo alcance. | Recuperar, del archivo autorizado, la DDJJ correspondiente a uno de esos tickets y la proyección de la tarjeta; no abrir portal. Si se afirma aceptación XML/lote, exigir su comprobante propio. |
| ARBA local | Lote de deducciones y acuse separados en fixtures; bloqueo ante discrepancias. | R-606M y acuse de misma transacción/secuencia, y ticket de aceptación del lote exacto si se verifica importación. Conciliar saldo y movimiento de pago de forma independiente. |
| AGIP local | El patrón histórico reconoce el ticket F.5220 con coincidencia de transacción, pero no acredita secuencia ni presentación por sí solo. | Par F.5220 y ticket correlacionado, con secuencia y saldo verificables. Layout de carga integral vigente no certificado. |
| CCMA | Un VEP mensual archivado y su comprobante externo previamente verificado se pueden reconciliar en lectura local; no acredita imputación. En fixtures se recupera el QR del mismo VEP, se rechaza un QR ajeno y se concilia por ID tras un guardado incierto. | Lectura delegada que confirme período, componentes y movimiento de imputación; para un QR, observación que vincule su huella con el PDF del mismo volante. El caso con comprobante externo debe bloquear un nuevo VEP y todo nuevo aviso. |
| Zoho | Hubo prueba supervisada de un único borrador sintético sin envío y relectura semántica exacta del mismo ID. Los fixtures verifican HTML, enlaces, destinatario, adjuntos e idempotencia. | No repetir esa prueba. Antes de producción, aprobar un escritor de alcance exacto y verificar destinatario/orden vigente y ausencia de aviso. Ante timeout, solo reconciliar un ID conocido; jamás volver a guardar por incertidumbre. El PNG/QR del ensayo no está habilitado en un escritor real. |

## Puerta de CI

Los checks ARM64 de #92, #93 y #94 se cancelaron con cero pasos y sin
runner asignado. El mismo bloque pasó en Mac ARM64 local y en el runner
Intel de #94 (además de Linux). Eso sitúa la cancelación antes de ejecutar
el código del job; no prueba si la causa fue capacidad o la política del
servicio. Intel y la ejecución local son evidencia adicional, no un pase
del check ARM64. No bajar el gate ni relanzar en bucle.

En #95, el head anterior a la corrección del layout histórico corrió
Linux y ambos jobs macOS con éxito. Comprobar el head nuevo por separado;
el resultado de otro SHA no aprueba un gate.

## Último cotejo del archivo privado

- No hay pares completos F.2051/acuse, R-606M/acuse ni F.5220/ticket
  en el directorio privado revisado. No se repitieron cotejos de otros
  directorios. El caso F.2051 de saldo a favor ya cotejado conserva su
  resultado previo; el IVA con saldo a pagar no tiene VEP inequívoco.
- El PDF del VEP mensual coincide en número, período y total con el
  comprobante externo previamente verificado. El VEP es unificado:
  los tres renglones nacionales no suman el total por sí solos. El total
  concilia al incluir el renglón separado de IIBB simplificado ARBA.
  La revisión local admite ese componente explícito, sin tratarlo como
  una DDJJ provincial ni inventar un saldo separado. No se cotejó contra
  una ficha de AM Hub en esta pasada; faltan imputación CCMA y QR oficial.
- No hay un expediente nuevo completo para correr con datos reales hasta
  la entrega. La prueba de expedientes, ZIP, borrador, reapertura y
  deduplicación se ejecuta con fixtures; no crea avisos para el caso real.

## Próximo ensayo

### Cotejo de respaldos adicionales, sin portal

- Dos pares nuevos F.2051/acuse del período revisado concilian identidad,
  período, transacción, huella declarada y saldo. El formato muestra saldo
  técnico a favor del contribuyente, ARCA en cero y, por separado, crédito
  final de libre disponibilidad. No sumar el saldo técnico al crédito libre.
- Los dos PDFs AGIP seleccionados son copias byte por byte de la misma DDJJ
  F.5220 del período esperado, no un par. Falta el ticket independiente.
- Una F.2051 con saldo a pagar y la impresión de remisión del VEP coinciden
  en titular e importe de IVA, y el total de la remisión coincide con el del
  volante enviado a la red. Esa impresión no muestra período ni expiración
  del volante, ni acredita pago o QR. Falta el acuse F.2051 separado y un
  respaldo del VEP que fije período y vigencia; no autoriza un borrador real.

### Procedimiento

1. Mantener automatización, correo y escrituras OFF. Usar un solo caso
   archivado cuyo alcance esté autorizado y un directorio privado, sin
   copiar documentos a Git/CI.
2. Cotejar la tarjeta y los respaldos; informar presentación, VEP,
   imputación y aviso en campos separados. Si falta una constancia,
   dejar explícitamente el estado sin verificar. No sustituir con otro
   contribuyente ni un volante de otro período.
3. Probar únicamente con un buzón ficticio un corte tras guardar:

   ```sh
   python -m pytest -q tests/test_fiscal_orchestration_fixture.py -k ccma_qr
   ```

   Debe haber un único intento de guardado, ningún envío, rechazo de otro
   titular y relectura por ID con el QR exacto.
4. Aunque se complete la lectura documental, no activar despachos hasta
   acreditar aprobación vigente en servidor y autorización específica
   del adaptador. La matriz no certifica operación desatendida.

## Habilitación por etapas

Primero certificar un caso por ruta en lectura, no una tanda: IVA a pagar
requiere el acuse y el VEP exactos con estado vigente; CM03, el cuerpo
jurisdiccional del mismo ticket; ARBA, el par R-606M/acuse, y su ticket de
lote si se quiere certificar esa importación; AGIP, el ticket separado
del F.5220 y la secuencia; CCMA, el movimiento de imputación o la deuda
observada del período exacto, con PDF y QR vinculados si corresponde.
La evidencia externa de pago frena la preparación aunque falte imputación.

Solo después de una autorización independiente: probar la consulta
oficial de una obligación ya presentada, activar el registro de permisos
exactos (PostgreSQL primario, rol acotado y TLS) y verificar el bloqueo
transaccional antes del despacho. Para Zoho, validar el escritor en un
único expediente autorizado con destinatario validado, documentación
revisada y ausencia de aviso demostrada; reconciliar por ID, sin envío.
Certificar ese camino no autoriza presentar, emitir volantes ni pagar.

## Protocolo de aceptación de un expediente histórico a pagar

El archivo ampliado contiene un F.2051 y su acuse independiente que
concilian por titular, período, transacción, fecha y huella declarada.
El VEP archivado coincide por titular, impuesto, período y monto; imprime
expiración y está vencido al corte de la revisión. No contiene referencia
a la transacción del F.2051. Esto no establece vínculo transaccional ni
imputación: conservarlo como evidencia histórica, no reutilizarlo.
En CM03 se halló detalle jurisdiccional conciliado para otro caso, pero
no su ticket de la misma transacción. Las copias de los tickets de las
rectificativas no agregan el cuerpo de esas declaraciones.

Un acuse archivado adicional de noviembre se cotejó por titular,
período y transacción. Su impresión parte los rótulos del organismo y
el formulario en dos líneas. La DDJJ CM03 con el detalle jurisdiccional
no estaba en ese archivo local: el estado sigue pendiente de detalle.
El par IVA del mismo expediente se concilió por separado como saldo a
favor, sin acreditar VEP ni imputación.

1. Fijar una ficha y una sola tarjeta revisada; registrar en local
   titular/CUIT, impuesto/jurisdicción, período, secuencia, transacción
   y fecha de corte. Si no hay coincidencia única, cerrar como incompleto.
2. Cotejar el par documental con ese alcance. Para CM03 exigir detalle
   y ticket de la misma transacción. Para IVA exigir saldo final y una
   evidencia oficial que vincule DDJJ y VEP por transacción; no basta
   que los montos coincidan. Separar expiración, estado e imputación.
3. Conservar los bytes y el resultado solo en expediente privado. Guardar
   la decisión de no repetir: una DDJJ acreditada no se vuelve a presentar;
   un VEP histórico, incierto o vencido no se reemite en el piloto. No
   preparar un aviso si existe uno previo, evidencia de pago o incertidumbre.
4. Reproducir el flujo con identidades y PDFs ficticios. Al reiniciar, la
   misma revisión produce el mismo resultado y no duplica borrador. Ante
   un guardado incierto, verificar solo el ID conocido y los hashes de
   adjuntos; si falta el ID, dejarlo pendiente de revisión humana.
5. Próximo acceso real, solo con autorización individual de lectura:
   pedir el detalle o movimiento oficial que falta, sin usar botones de
   carga, emisión, presentación, pago o correo. Si no está disponible
   no ampliar el alcance. La prueba termina sin ninguna de esas operaciones.

### Criterios de salida para el operador

- **Común:** una sola tarjeta y revisión; fuente y corte explícitos;
  discordancia o falta de evidencia registrada como pendiente. Cero
  escrituras en portal, tarjetas, correo y pago durante este piloto.
- **IVA:** F.2051 y acuse original/rectificativa enlazados, saldo final
  recalculado; si hay deuda, constancia del vínculo con el VEP exacto y
  observación separada de vigencia e imputación. Un VEP vencido solo
  acredita historia, nunca habilita ejecución.
- **CM03 / ARBA / AGIP:** misma identidad, período, transacción y
  secuencia; detalle y ticket independientes, saldo conciliado. Si se
  prueba una importación, anexar su aceptación independiente.
- **CCMA:** período y componentes conciliados; mismo PDF/QR observado
  y consulta de imputación separada. Un comprobante de pago externo
  bloquea otro aviso, incluso sin imputación fiscal confirmada.
- **Zoho:** en el piloto de lectura, cotejar únicamente evidencia existente
  autorizada. Para una posterior prueba de escritor separada, exigir
  destinatario exacto, asunto/HTML y huellas de adjuntos coincidentes
  en un solo ID; cero envíos. Un resultado incierto nunca habilita repetir POST.

### Diagnóstico offline de cobertura de la tarjeta

El inventario de Onboarding permite ver fichas o tareas huérfanas, pero
no compara un legajo externo con una obligación mensual. Para hacerlo
sin lecturas de servidor, ejecutar
`python -m scripts.fiscal_documented_coverage --private-input /ruta/privada/alcance.json`.
El JSON de modo 0600 contiene `name`, `cuit`, `tax` (etiqueta de
Onboarding), `period` (AAAA-MM) y las listas de la proyección previamente
autorizada `clients`, `profiles` y `tasks`. No exportar ni adjuntar el JSON
a Git. Tomar nombre y CUIT del legajo, no de un contacto de la sociedad.

Un CUIT exacto bajo otro nombre es una alerta para revisión; no genera
una unión. Sin ficha exacta, régimen explícito y tarjeta única activa
del período con serie, no hay cobertura confirmada. Una tarjeta cerrada
o de otro mes no habilita el período solicitado. La salida contiene solo
estado y cantidad de alternativas, sin identidades, y nunca es permiso
de ejecución. Si la proyección no está disponible o es parcial, el
resultado solo describe esa proyección; no prueba ausencia en producción.
