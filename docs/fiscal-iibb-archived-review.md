# IIBB local ARBA y Convenio: expediente documental privado

Estado: **revisión offline; ejecución fiscal y correo no habilitados**.
Este bloque agrupa dos rutas que ya tenían verificadores documentales,
pero no podían descargar su expediente desde Liquidaciones.

La vista exclusiva de administración, en una instancia privada ligada
a `127.0.0.1`, continúa funcionando como revisión de IVA. El soporte de
IIBB exige una sesión administrativa autenticada (no solo un rol en
memoria) y requiere **además** `AMHUB_FISCAL_LOCAL_IIBB_REVIEW=1`; ausente o
distinto de `1`, no admite un expediente IIBB. No habilitar esa variable
en producción, ni en un servicio publicado mediante proxy o túnel.

## Procedimiento de revisión de una obligación ya presentada

1. Preparar fuera de Git un directorio privado (modo 0700, propiedad
   del operador), con el mismo `alcance.json` de la
   [revisión fiscal supervisada](fiscal-supervised-release.md), y los
   dos PDF separados `ddjj.pdf` y `acuse.pdf`, modo 0600. Para ARBA
   la ruta es `["IIBB","BUENOS AIRES"]`, R-606M **original**; para
   Convenio Multilateral `["IIBB","COMARB"]`, CM03 y ticket 5866.
   La proyección debe ser la mínima autorizada e incluir todas las
   coincidencias de esa obligación en esa cuenta. No introducir otro
   contribuyente ni descargar el inventario general para completarla.
2. Revalidar la identidad, el ID de ficha y tarjeta activos, período,
   jurisdicción, secuencia, transacción, fecha y su fuente revisada.
   Si la proyección contiene otra tarjeta de la misma cuenta y
   obligación/período (aunque esté cerrada), detener; no seleccionar
   la primera ni borrar duplicados. Una proyección incompleta no
   acredita unicidad efectiva en el servidor.
3. En una instancia **local de revisión**, apuntar
   `AMHUB_FISCAL_LOCAL_CASE_DIR` al único expediente autorizado y
   `AMHUB_FISCAL_LOCAL_IIBB_REVIEW=1` únicamente para la duración
   de la revisión. Usar Administración general → Liquidaciones →
   Piloto fiscal · simulación → Revisar expediente archivado en
   esta Mac → Cotejar DDJJ y acuse de la tarjeta seleccionada.
   No se permite ingresar una ruta arbitraria desde el navegador.
4. El cotejo de ARBA exige el detalle, acuse y saldo informado del
   mismo R-606M original. El de Convenio exige detalle jurisdiccional
   y ticket separado de la misma transacción, secuencia en el CM03 y
   conciliación de los seis agregados monetarios impresos. Un renglón
   monetario cuya estructura no se reconoce, un rechazo/anulación,
   identidad distinta, duplicación de documento o una discrepancia
   bloquea la entrega. Solo se admite el layout de una página en
   ambas constancias; documentos paginados o de otra estructura
   requieren revisión humana. Esto no valida layouts distintos, ni
   certifica el cálculo de cada impuesto, ni acredita aceptación de
   un XML, lote de retenciones, VEP, cuenta corriente o pago.
5. Solo con par conciliado descargar ZIP privado
   `expediente-iibb-arba-revision.zip` o
   `expediente-iibb-cm03-revision.zip`. Contiene los bytes exactos de
   ambos PDF y `revision-iibb-arba.json` o `revision-iibb-cm03.json`,
   con huellas, revisión, fecha de corte y estado de correlación.
   No se incluye HTML de aviso, .eml, destinatario, enlace de pago ni
   instrucción para enviar/promover un borrador; no se consulta Zoho.
   El manifiesto no imprime CUIT, importes, números de transacción o
   IDs de tarjetas. Los PDF sí son sensibles: no compartir el ZIP.
   La vista recomputa el expediente sin cachear los PDF; el mismo par
   y corte produce los mismos bytes. Si cambian los documentos o
   alcance, no reutilizar una descarga anterior como aprobación.
6. Al terminar, retirar la configuración de la instancia de revisión
   (no de la app pública). La evidencia histórica no autoriza ninguna
   nueva operación.

## Verificación reproducible

Usar solo identidades `DEMO`, CUIT ficticio y PDFs generados en una
carpeta temporal. No se necesita clave fiscal, acceso a ARBA/SIFERE,
base de datos, archivo real, credencial Zoho o programación:

```sh
python -m pytest -q tests/test_fiscal_iibb_review_bundle.py \
  tests/test_fiscal_iibb_local_check.py tests/test_fiscal_supervised_intake.py \
  tests/test_fiscal_intake_ui.py
```

El ensayo atraviesa el control real del piloto en Streamlit AppTest y
captura los mismos bytes de la descarga; verifica el modo apagado,
rol, binding, repetición, huellas, duplicados/otra cuenta, secuencia,
fecha revisada, transacción, CUIT, período y estado. También verifica
que IIBB nunca cree una vista de correo o informe un pago/importación
como acreditado. Conserva la vista anterior IVA. No se probó una
instancia de producción ni un documento nuevo real: hace falta una
autorización independiente para el próximo caso archivado.

## Siguiente puerta

La documentación ya cotejada tampoco demuestra aceptación del lote
importado, estado de pago, ausencia de aviso previo ni mandato de
presentación. La siguiente prueba supervisada debe reunir por tarjeta
la constancia separada de importación (si se pretende certificarla),
el saldo/cuenta corriente e imputación o instrumento de pago aplicable,
y el estado del aviso, sin repetir trámites. AGIP/e-SICOL continúa sin
par suficiente para entrar en este bloque. La activación de un lector
de portal o de un escritor Zoho requiere su propia autorización, un
alcance fresco y un control transaccional; no forma parte del ZIP.
