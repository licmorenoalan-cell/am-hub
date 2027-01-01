# ARCA: comprobación documental de exportaciones nativas

Esta herramienta compara dos originales Excel **Mis Comprobantes** con
la observación de cada consulta realizada por un operador autorizado. Es
una prueba operativa de adquisición y formato, aplicable a contribuyentes
de distintos regímenes. No entra al portal, no inicia una sesión, no pide
permisos, no prepara un IVA, no repite DDJJ ni habilita presentación,
VEP, pago o correo. Una coincidencia no es autorización ni prueba de
elegibilidad de los importes, de la disponibilidad de saldos o de todas
las fuentes del período.

## Adquirir una vez, en lectura

En una sesión fiscal previamente autorizada, comprobar titular autenticado y el CUIT exacto del representado; entrar a
**Mis Comprobantes**. Una delegación preexistente requiere comprobar y
registrar por separado la identidad del titular autenticado y el
representado. El campo owner de este paquete designa al sujeto fiscal
consultado, no al usuario que inició sesión; represented_owner debe
coincidir con el sujeto consultado. Este lector no valida la sesión ni
la delegación.
La interfaz v2.2.7 observada advierte que la información está disponible
hasta el día de ayer inclusive. Por ello el final de la consulta debe
ser el menor entre el último día del mes y el día anterior a la
observación argentina.

1. Emitidos: seleccionar el primer día del mes hasta ese corte, CUIT
   del Emisor exacto, sin otros filtros. Confirmar el rango aplicado y
   titular en **Resultados** y el total de registros de la consulta (no
   la cantidad de la página visible). Descargar mediante el botón
   **Excel** de esa vista, manteniendo bytes y nombre originales.
2. Recibidos: repetir con idéntico rango, CUIT del Receptor exacto,
   confirmar el filtro aplicado y total y descargar **Excel**. No
   extender las consultas a otro titular o a otro período. No usar
   “Importar”, “Presentar”, “Confirmar”, “Rectificar” ni comandos de pago.
3. En caso de bloqueo del navegador, no alterar seguridad, copiar
   cookies ni extraer sesión. Si una exportación legítima no está
   disponible, conservar el bloqueo y usar solo otra opción nativa
   explícitamente disponible si corresponde. Conservar ambos originales
   en carpeta privada, no reconstruir a partir de la tabla ni cambiar
   su formato para hacerlos pasar por CSV.
4. Registrar, por separado, lo observado en cada filtro. Un registro
   escrito por el operador documenta lo que éste vio; no es una prueba
   criptográfica del emisor. Guardar directorio 0700 y archivos 0600,
   fuera del repositorio.

Si el mes sigue abierto, el resultado permanece provisional aunque se
ejecute otra vez en enero. Por ejemplo, una consulta el día 29 puede
abarcar hasta el 28. Tras cierre, repetir ambas capturas de todo el mes
y registrar **nuevos originales y consultas**, sin reemplazar el corte
anterior. El estado de cobertura full_month_query_snapshot significa
que se verificó el rango completo de esa consulta según lo observado,
no que no puedan aparecer comprobantes tardíos ni que todas las fuentes
independientes (retenciones, percepciones, saldos, bancos, Drive, etc.)
estén completas.

## Entradas

El pedido privado JSON (por stdin) tiene exclusivamente:

- format: AMHUB-MC-CAPTURE-1, owner (CUIT sin guiones),
  period (AAAA-MM), observed_on (AAAA-MM-DD, fecha de la consulta).
- captures: exactamente las claves ventas y compras, con
  workbook y query. Cada referencia es
  {"name":"<basename original>","sha256":"<hash exacto revisado>"}.
  Los cuatro archivos deben ser distintos.

Cada archivo de consulta consta exclusivamente de:

- format: AMHUB-MC-QUERY-1, owner, represented_owner, period,
  observed_on, from_date, through_date (ISO), row_count (total
  exacto observado, como entero no negativo).
- source: Mis Comprobantes, version: 2.2.7,
  availability: hasta_el_dia_de_ayer_inclusive,
  export_method: native_excel, extra_filters: false.
- Ventas: role: ventas, view: Comprobantes Emitidos,
  owner_filter: Emisor. Compras: role: compras,
  view: Comprobantes Recibidos, owner_filter: Receptor.

No convertir un resultado vacío sin archivo en un total de cero.
Un original físicamente vacío de filas, con título, encabezado exacto
y consulta revisada de cero filas, significa exclusivamente cero filas
documentales en esa consulta. El exportador v2.2.7 observado en una
consulta sin emitidos agrega una única fila XML final explícitamente
vacía (`<row  r="3"/>`), sin ninguna celda ni metadato. Se acepta
únicamente esa forma exacta con título/encabezado intactos y recuento
observado cero. No se aceptan celdas vacías estilizadas, el mensaje
visual de ausencia de resultados, filas ocultas, comentarios, atributos
extra ni filas físicas adicionales. Las demás rutas XLSX mantienen
el control de filas estricto.

## Ejecución

    python -B -m scripts.fiscal_review_mc_capture --private-dir /ruta/privada \
       < /ruta/privada/captura-revisada.json

El lector exige título exacto del titular, encabezados de la dirección
correcta, estructura física XLSX completa (sin filas ocultas por el
rango declarado, duplicados, fórmulas o errores), fecha de cada documento
dentro del filtro, número/punto positivos y únicos, tipos observados,
CUIT de contraparte, receptor propio de compras y cantidad exacta según
la consulta revisada. DNI con los dígitos embebidos del CUIT se cuenta
como **alias no acreditado**, nunca se convierte automáticamente en
CUIT. Este lector exige CUIT válido de la contraparte, salvo la excepción
documental estricta observada en Factura B emitida (tipo 6): receptor
con código numérico 99, número de documento numérico cero o vacío y
denominación vacía. Se informa por separado la cantidad
`anonymous_receiver_unverified`; no se crea un CUIT, no se atribuye una
identidad ni se presume cumplimiento de los requisitos de identificación,
computabilidad o tratamiento fiscal. La excepción no se aplica a otros
tipos de comprobante, notas de crédito o compras; código textual, número
no cero o denominación contradictoria siguen en HOLD. La tabla oficial ARCA de [tipos de documento, p.7](https://www.arca.gob.ar/iva/documentos/Libro-IVA-Digital-Tablas-del-Sistema.pdf)
incluye el código 99 para receptores sin identificar/venta global diaria,
y las [especificaciones del Libro IVA Digital, p.8](https://www.afip.gob.ar/iva/documentos/libro-iva-digital-especificaciones.pdf)
admiten número cero bajo dicho código. Es una referencia documental,
no una verificación de los umbrales o requisitos legales de esta venta.
Un tipo de comprobante desconocido se conserva únicamente como
excepción agregada. Se validan celdas numéricas presentes, no su
computabilidad fiscal, signo, alícuota ni conciliación de los
componentes.

La salida normal tiene recuentos agregados por código documental,
cantidad de alias no acreditados, cobertura y estado, sin CUIT, nombre,
importes, comprobantes, rutas ni hashes. Distinto de una declaración
jurada o papel de trabajo: **todas las operaciones fiscales en false,
calculation HOLD**. Un archivo modificado, faltante, ambiguo, con otro
titular o cobertura, o un formato no verificado produce HOLD (salida 2).
El modo actual contrasta lo observado, no acredita sesión o permisos.

Para IVA, posteriormente usar la proyección protegida de una tarjeta
exacta, verificación vigente de no-presentación, fuentes oficiales
completas y los lectores y clasificadores de IVA existentes, según
[fiscal-iva-acquisition-plan.md](fiscal-iva-acquisition-plan.md) y
[fiscal-iva-current-triage.md](fiscal-iva-current-triage.md). El presente
lector no cambia su restricción de período cerrado ni inventa una
proyección de AM Hub. Un resultado operativo de Monotributo no lo
convierte en contribuyente de IVA. No usar este informe como valor de
pago, saldo, base imponible o liquidación.
