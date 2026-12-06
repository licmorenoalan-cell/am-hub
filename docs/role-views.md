# Vistas de AM Hub

- Clientes: Inicio usa la misma vista que «Vista cliente» del menú principal
  de administración, pero en la previsualización los botones de
  acción están deshabilitados y Cuenta corriente no permite registrar pagos.
- Pauta se reconoce por campañas activas o entregadas (o historial equivalente
  visible) de la cuenta. Si un cliente ya contrató pauta sin registros visibles,
  puede declararse en `AM_HUB_PAUTA_CLIENTES` (nombres separados por `|`).
  No se eliminan campañas ni se muestran borradores en el portal.
- Equipo: `AM_HUB_EQUIPO_CONTABLE` permite indicar usuarios de rol equipo con
  funciones contables (separados por `|`). Sin configurar, conserva el acceso
  previo de equipo asignado a clientes con servicio contable.
  `AM_HUB_EQUIPO_SOLO_CONTENIDOS` permite excluir explícitamente a uno o más
  usuarios de equipo de las funciones contables; prevalece sobre la lista de
  permitidos. Los flags no permiten acceder a clientes no asignados y no
  se aplican al rol Contador. No se modificó la configuración de producción.
