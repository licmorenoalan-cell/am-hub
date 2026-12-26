# Preparación IVA unificada, local y sin escritura fiscal

Para un expediente de un período cerrado, el nuevo comando encadena el lector de
originales nativos de ventas y compras, el motor de recurrencia con antecedentes
de ítem o criterios permanentes ya aprobados, y el manifiesto de preliquidación.
No hay que exportar, editar y volver a ingresar los hechos normalizados, las
reglas de venta derivadas ni las clasificaciones de cada fila. Los registros
derivados se construyen y verifican en memoria, con sus SHA-256 reales.
El mismo control de compras (política fija y, si corresponde, captura Drive)
se ejecuta antes y después de la combinación.

La entrada es un pequeño índice privado **de archivos ya adquiridos**. Usa las
referencias idénticas `{name,sha256}` de los otros lectores:

- `format: AMHUB-IVA-PREPARE-1`
- `sale_packet`, `purchase_packet`: referencias a los paquetes del adaptador
  nativo de ventas y compras. Ambos deben corresponder al mismo alcance,
  registro vigente y ZIP oficiales.
- `history`, `rules`: listas de antecedentes de ítem y referencias de criterios
  ya verificados según el circuito de recurrencia. Pueden estar vacías; no se
  inventa crédito de compras. No se transcriben nuevas reglas por factura.

Ejecutar:

```sh
python -m scripts.fiscal_prepare_iva \
  --private-dir /ruta/privada/fuentes \
  --prefiling-case-dir /ruta/privada/caso \
  --prefiling-manifest manifiesto.json \
  --drive-policy-dir /ruta/privada/politicas \
  < /ruta/privada/preparar.json
```

La política estable es obligatoria. Para un cliente Drive con captura en otra
carpeta, añadir `--drive-capture-dir /ruta/privada/captura` (lee el manifiesto
Drive de nombre fijo del caso y los archivos de captura en la carpeta separada).
Para captura en la carpeta de fuentes habitual, usar `--drive-manifest`.
El cliente explícitamente oficial-only no requiere captura mensual Drive. Un
cliente sin política definida o con cotejo Drive obligatorio incompleto queda
HOLD, nunca se interpreta como oficial-only.

Por defecto devuelve un resumen sin CUIT, importes, conceptos, nombres ni
archivos, con conteos de propuestas, excepciones concretas, duplicados ignorados,
decisiones explícitas ya conservadas, y resultado del gate de compras. No escribe
ningún archivo. Para conservar la trazabilidad, ejecutar el mismo comando con
`--emit-private-lineage`, redirigiendo la salida **únicamente** a un archivo nuevo
de una carpeta privada 0700 (por ejemplo, usando `umask 077; set -C` en el shell
y `> /ruta/privada/lineage-nuevo.json`). No imprimir ni compartir este modo:
incluye datos fiscales del caso, el índice exacto, hechos originales normalizados,
reglas derivadas, propuesta de manifiesto, excepciones y linaje.
El hash de ese artefacto se reporta también en el resumen normal; su versión
canónica excluye el envoltorio del resumen.

No se pisan decisiones o HOLD explícitos; una incompatibilidad con una decisión
vigente detiene el parche. Las compras con original y operación comprobada solo
reciben candidato de crédito si existe tratamiento fiscal de ítem histórico o
criterio fiscal independiente válido; una factura A no basta. Solo se propone
el monto nativo actual, no el histórico. El conjunto de filas en el manifiesto
propuesto coincide exactamente con el inventario oficial y cada fila aparece
una sola vez. Los comprobantes fuera de inventario quedan como excepción
documental, no se agregan a IVA. Los documentos físicos repetidos no crean filas
nuevas. Un paquete mal formado, un ámbito distinto, fuentes cambiadas o historia
inconsistente detienen la preparación. Los escritores fiscales permanecen
apagados: incluso con cero excepciones documentales no hay autorización de
cálculo, importación, presentación, VEP, pago o borrador de correo.

El comando no adquiere fuentes de portales, no verifica externamente CAE ni
sustituye la prueba vigente de no presentación, elegibilidad, deducciones y
saldos. Sus entradas deben provenir de la captura autorizada y verificaciones
reales. Las pruebas usan comprobantes y criterios sintéticos.
