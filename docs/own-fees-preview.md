# Honorarios propios: revisión mensual sin emisión

Entrada: administración general → Cuenta corriente → Previsión mensual de honorarios.
Se reutiliza el maestro comercial para editar la nómina; al previsualizar se
relee en una transacción consistente de solo lectura el inventario mínimo
cliente/estado/fecha de alta y cliente/mes/estado de movimientos, sin caché.
Una lectura fallida, RLS que oculte registros o nómina cambiada bloquea el lote. No se lee el
contenido de comprobantes, contactos, credenciales ni otros datos para esta vista.
No se agregan tablas, tarjetas, facturas, correos ni movimientos.

El mes de servicio es distinto a la fecha de emisión futura (hoy, solo propuesta).
Por defecto se revisa el mes calendario cerrado anterior. No se deducen términos
de una fila de diciembre, un pago o texto libre de acuerdo. Para cada cliente
activo se requiere abono activo, contrato/referencia revisado, primer y último
mes facturable (último vacío solo si indefinido), importe
base y mes de vigencia, moneda, redondeo y regla explícita. Un cliente nuevo
debe existir ya en el maestro con alta exacta; no se crea ni se factura antes
del inicio. Si su primer mes fue parcial, el importe completo debe estar
expresamente confirmado; no se calcula prorrateo sin acuerdo.

Ajuste soportado: fijo o trimestral compuesto ARS sobre variaciones mensuales
nivel general nacional INDEC sin piso/tope e incluyendo variaciones negativas.
Si el contrato usa otra fórmula, queda HOLD. Primer ajuste = mes base + 3. El rezago de
1 o 2 meses debe ser contractual, no supuesto. Se usan los tres meses
exactos que terminan en mes de ajuste menos rezago; se compone cada trimestre
y redondea HALF_UP según centavo/peso contractual. No se proyecta IPC ni se
mezclan fuentes; ausencia, duplicados, fecha futura, layout no reconocido = HOLD.
La fuente se obtiene por URL oficial PDF pública específica, TLS normal sin
redirect, tamaño limitado, fecha de referencia y publicación verificadas por
el texto del informe. Este adaptador admite solo el layout nacional observado,
no acepta valores arbitrarios ingresados. Si el formato cambia, queda HOLD.
Fuentes oficiales de formato: https://www.indec.gob.ar/uploads/informesdeprensa/ipc_12_26B18011914A.pdf
y https://www.indec.gob.ar/uploads/informesdeprensa/ipc_11_269335F5BA6B.pdf
(API oficial https://api.indec.gob.ar/docs requiere token, no se configura).
Los informes son públicos; no se envía información de clientes a INDEC.

Cuenta corriente es un registro administrativo, no prueba oficial de factura
o pago. Cualquier movimiento del mes, aunque se haya emitido en el mes siguiente,
bloquea nueva emisión hasta conciliar; alias/período inválido se bloquean.
Una consulta declarada hoy de comprobantes propios exige referencia; original
emitido se excluye y NC exige conciliar original. La declaración no autentica
ARCA. Un cliente con importe correcto y sin comprobante previo confirmado queda
solo "Lista para revisión". No se concede permiso de emisión. Clave determinista
privada exacta cliente + período servicio evita identidad duplicada de la
previsión, pero no es una reserva durable ni garantiza idempotencia de emisión.

## Siguiente paso durable (diseño, no DDL propuesto/ejecutado)

Una tabla privada de acuerdos aprobados por cliente/contrato con ID estable y
revisión, vigencia desde/hasta, importe Decimal y moneda, regla exacta de IPC,
mes base/primer ajuste/rezago/rounding, evidencia fuente y actor/fecha aprobados.
Alta comercial existente se vincula por identidad única; nunca se infiere de
cuenta corriente o de alias. Un único acuerdo vigente de abono por cliente;
múltiples servicios requieren agregación contractual revisada, no sumatoria
automática. Ajuste revisado conservado por revisión/periodo y fuente cada mes.

Una tabla privada de reserva de lote por emisor/cliente estable/mes servicio:
único key canónico, revisión exacta del acuerdo, fecha planeada independiente
de emisión real, evidencia última consulta oficial y separadas original/NC,
estado de preparación/approved/issued/uncertain, CAE/comprobante solo si
confirmado, envío y pago separados. Durable CAS/unique index/locks; caída de
red antes/después de emisión = reconciliar ARCA, nunca reintentar a ciegas.
Cuenta corriente referencia el comprobante confirmado una sola vez, no duplica
movimientos existentes. No se sobrescribe historial ni mapea cliente por nombre
sin identidad verificada. Roles de cliente/equipo sin acceso; escritor y lector
separados, RLS/tenant y permisos verificados antes de desplegar. Ensayar doble
ejecutor/concurrente, revisión de tarifa, alias, cobro sin factura, NC, período
anterior emitido después, y caída post-CAE. La aprobación de lote debe vincular
exacta revisión y cantidad; emitir y enviar son acciones separadas, con
evidencia/consentimiento propios. Ninguna de esas tablas ni conectores existe
en esta vista previa. Sin registro durable ni fuente oficial propia comisionada
no se programa automáticamente la emisión. La configuración de esta vista se
pierde al cambiar sesión o período; no es un programador activo.
