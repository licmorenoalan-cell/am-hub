# Tablero semanal cliente unificado

Base: ed1b4e2a892b57f1b610c18edb402ef3591cad64 (main, PR #64).
Rama: codex/unified-client-week. No incluye codex/fixed-approved-art.

## Cambio

En la vista semanal ya habilitada por la configuración existente, Calendario y la entrada de Aprobaciones conducen al mismo tablero. Siete días en escritorio; días apilados a ancho móvil. Se muestran las versiones que Editorial.pieces autoriza al cliente, excepto Cancelado. No se incluyen borradores privados, otras cuentas ni versiones nuevas internas.

Enviado se muestra como Listo para autorizar; Aprobado como Autorizado. Los estados de dominio no cambian. Cada tarjeta abre Ver detalle, nunca directamente Canva. El detalle conserva historial y versiones, muestra enlace y formulario antes del archivo, y elimina el bloque vacío cuando no hay archivo. Pedir cambios exige comentario mediante la transición existente. Las revisiones cerradas no tienen botones de decisión.

No se cambia la configuración de activación semanal de ningún cliente. Clientes sin esa vista habilitada conservan su agenda existente. Las mejoras del detalle se aplican también allí. No se modifican piezas existentes ni el flujo staff.

El enlace Canva conserva exactamente la URL y permisos guardados. La nota pide editar la copia, no el original, y solicitarla al equipo si el enlace no ofrece una copia. Este cambio NO crea una copia ni acredita permisos de edición o procedencia del documento. No se visitó Canva real. El congelado de arte aprobado continúa separado y pendiente; este PR no convierte un enlace editable en arte fijo.

## Validación

AppTest llama calendar_view de am_hub_editorial_workspace_tracking, el renderer real utilizado por la aplicación, con SQLite en memoria, dos piezas compartidas ficticias y un borrador privado. Incluye rutas Calendario/Aprobaciones, autorizar, comentario obligatorio, pedir cambios, canceladas, cliente ajeno, ausencia de archivo/enlace, cierre de revisión y escape HTML. La suite de dominio conserva pruebas de CAS, invalidación al crear versión, reapertura, historial y aislamiento de assets.

Navegador Chrome contra HTTP temporal 127.0.0.1:8549, sin app.py ni configuración productiva: siete columnas a 1440×950; días apilados a 390×844; Ver detalle, Autorizar, rechazo de comentario vacío, Pedir cambios y retorno al tablero con ambos estados. En automatización móvil el primer click posterior a fill conservó la validación vacía; tras blur y confirmación el cambio se registró una vez. Se comprobó el detalle final sin botones tras autorizar. Pestañas cerradas y viewport restablecido.

No probado: login completo app.py, PostgreSQL en este cambio UI, dispositivos físicos, permisos/copia Canva real ni despliegue productivo. No se accedió a piezas de Méndez ni a las 18 versiones reales. No correos, invitaciones, publicación de piezas o deploy.

Resultado final local: 529 passed, 1 skipped, 33 subtests passed (pytest, Python 3.12). Omitida tests/test_fiscal.py:287 por constancia local del piloto ausente. Compilación del conjunto de módulos exigido por CI aprobada; git diff --check limpio. Servidor de ensayo terminado, puerto 8549 sin listener; Streamlit emitió aviso de event loop cerrado al terminar sus hilos después de SIGTERM, sin proceso remanente.
