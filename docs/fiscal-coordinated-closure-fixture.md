# Cierre coordinado por cliente: ensayo sin escrituras externas

## Brecha que cubre

El piloto anterior ya tenía (a) calendario y reconciliación por tarjeta,
(b) revisión de fuente y permiso por obligación, (c) papeles de trabajo,
evidencia y borrador individual en fixture, y (d) un lote de correo de
prueba de un solo cliente. Faltaba coordinar esas comprobaciones en una
misma vista, sin convertir un estado de tarjeta en acuse ni realizar
seis tareas manuales independientes para ensayar cuatro clientes.

Este bloque reutiliza esos mismos contratos y el diario de lotes de
prueba. No agrega una base, cola real, permisos, rutas de portal,
autenticación ni transporte. El cálculo comparte el verificador de
insumos de la orquestación individual. Para el envío hipotético se
reutiliza el lote existente; no hay una segunda vía de creación.

**Todo dato del nuevo panel es ficticio.** No son acuses oficiales,
VEP, QR utilizables, liquidaciones ni autorizaciones reales. Los
ejemplos representan cuatro fichas distintas (IVA/CM, IVA/ARBA,
Monotributo y Autónomos), no la suposición de que todos esos regímenes
aplican simultáneamente a cualquier contribuyente. El corte y fechas
son de prueba; no constituyen indicación de cronograma productivo.

## Uso del piloto (solo ensayo)

El panel está apagado por defecto. En una instancia aislada de **prueba**,
con administración general, se requieren simultáneamente
`AMHUB_FISCAL_BATCH_PREVIEW=1` y `AMHUB_FISCAL_COORDINATED_CLOSURE_PREVIEW=1`.
Ninguno otorga acceso a un portal o activa ejecución.

1. **Liquidaciones → Piloto fiscal · simulación → Revisar lote de
   avisos por cliente (prueba) → Ensayar cierre coordinado por cliente.**
   La vista anterior de lote permanece disponible cuando se desactiva
   el nuevo panel.
2. La tabla conjunta enumera las seis obligaciones de cuatro clientes,
   cada una con permiso individual ficticio, fuente, vencimiento, acuse,
   resultado, VEP, pago y estado del aviso *separados*. La tabla por
   cliente conserva las tarjetas bloqueadas y no las omite para armar
   un lote parcial. Seleccionar explícitamente los clientes completos.
3. Cada expediente exige ficha, CUIT sintético, tarjeta, obligación,
   período, revisión de la tarjeta, fecha/fuente de agenda, y permiso
   de la fuente antes de leer. El acuse es una pieza separada de la
   declaración y su papel de trabajo: faltar uno de ellos bloquea
   aunque el otro exista. Las cuotas CCMA no se presentan como DDJJ.
   No se transforma una tarjeta cerrada, una línea de fecha o un VEP
   en evidencia de presentación.
4. Verificar importe y estado de un VEP preexistente, nunca generar otro;
   si es QR, recuperar solo el QR verificado del mismo VEP. Una
   imputación acreditada, débito pendiente, VEP vencido, respaldo
   cambiado, aviso previo o ausencia de revisión detiene el lote de
   esa cuenta. El circuito no hace pagos. Los agregados del ejercicio
   son ficticios; no se certifica el cálculo por jurisdicción de una
   declaración real ni aceptación independiente de un lote/XML.
5. Se muestra composición del borrador (impuestos, resultados,
   importes, fechas, número de VEP, adjuntos y huellas), sin destinatario
   real. Congelar una revisión coordinada para la selección elegida; si
   cambia tarjeta, fuente, importe, evidencia, corte, ventana o
   selección, se invalida la huella previa. No hay autorización real.
6. Ensayar guardado y reapertura. El diario efímero existente conserva
   el reclamo por obligación. Los lotes se crean en un buzón
   exclusivamente en memoria, uno por cliente; una respuesta perdida
   detiene solo ese lote y no permite guardarlo nuevamente. Al reabrir,
   el número de borradores ficticios no aumenta. Los archivos no se
   escriben en AM Hub, no se muestran QR reales ni se envían mensajes.

## Evidencia de aceptación y próximos pasos *reales*

| Etapa | Disponible en el código | Qué falta para operación real |
| --- | --- | --- |
| Cliente y obligación | Proyección explícita, calendario y controles de alcance; #99 consulta individual exacta para IVA/IIBB/Monotributo (no Autónomos ni anticipos) | Consentimiento individual de titular/servicio/período y estado actual de la tarjeta; inventario mínimo verificado, no inferido del nombre |
| Lectura IVA | Cotejo F.2051/acuse offline; #98 propone traspaso de descarga supervisada | Prueba autorizada de solo lectura y descarga del caso ya presentado, guardar acuse exacto; evidencia independiente de cargo/VEP/imputación cuando aplica |
| IIBB ARBA/CM03 | Validadores offline y propuesta separada de expediente privado ARBA/CM | Caso completo de DDJJ+acuse de misma identidad/secuencia/transacción y detalle correcto; evidencia de aceptación de importación cuando corresponda, cuenta corriente y medio de pago por jurisdicción |
| Monotributo/Autónomos | CCMA, permisos y componentes ensayados; constancia y VEP/QR no sustituyen imputación | Autorización de consulta exacta, saldo y componentes del período a fecha de corte, observar estado de VEP, QR y movimiento independientes; no sumar deuda histórica ni generar otro volante |
| Preparación de aviso | Revisión coordinada separa casos y arma lote únicamente en memoria | Destinatario autorizado, comprobación actual de ausencia en Borradores/Enviados y permiso separado de escritor; vincular con aprobación y diario transaccional vigente antes de crear nada |
| Escrituras reales | No habilitadas por este bloque | Evaluación y autorización explícita independientes. No se confirmó una API pública de presentación para IVA Simple, SIFERE, ARBA/AGIP mediante estas pruebas. No usar credenciales o endpoints ajenos; tampoco convertir la consulta en emisión o presentación. |

La primera prueba real continúa siendo una consulta de solo lectura
individual ya autorizada. Antes de coordinar cierres reales en bloque
hay que verificar cada ruta con respaldo oficial y controles de
vigencia, y resolver el diario único transaccional para prevenir
duplicados entre lectores, programadores y un escritor autorizado.
Nada de este ensayo acredita operación desatendida, presentación,
VEP nuevo, imputación, pago ni envío.

## Verificación local

```sh
python -m pytest -q tests/test_fiscal_coordinated_closure.py \
  tests/test_fiscal_coordinated_closure_ui.py tests/test_fiscal_batch_fixture.py \
  tests/test_fiscal_batch_ui.py tests/test_fiscal_orchestration_fixture.py \
  tests/test_fiscal_route_delivery.py
```

Los fixtures comprueban bloqueo antes de leer si falta permiso;
aislamiento de titular/ficha/período/transacción; vigencia de tarjeta,
agenda y corte; acuse faltante o rechazado; hash cambiado;
VEP duplicado, vencido, ajeno, importe no conciliado o QR faltante;
imputación/débito/aviso previo; no crear lote parcial; una sola
aprobación explicitada para la selección de clientes completos; una
sola copia por cliente tras reapertura; prevención de lote+aviso
individual duplicados; y resultado incierto sin reintento. Se recorre
el mismo despachador de Liquidaciones con Streamlit AppTest, sin
importar el app productivo ni consultar datos reales.

Sin cambios de configuración productiva ni dependencias nuevas.
