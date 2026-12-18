# Ficha del servicio al comienzo de Estrategia

Base: fe02f1abfe794b5e943410494ec08138129a4513 (PR #66).
Rama local: codex/service-card-strategy. Sin push, PR ni publicación.

Se retira de Inicio la ficha de cantidades contratadas y su desplegable de detalle. Se presenta una sola vez antes de la estrategia del mes en la sección Estrategia del cliente. El renderer HTML/CSS no cambia; actividad, cantidades, notas y recursos siguen procediendo de las mismas fuentes autorizadas y del snapshot compartido. No se muestra el borrador del equipo. Inicio conserva atención, solicitudes semanales y su acceso a Estrategia. No se cambian estados, servicios, permisos ni registros.

Pruebas nuevas con SQLite en memoria y rol cliente: Inicio → Estrategia → Inicio, ubicación y ausencia de duplicación, exclusión de borrador/no compartido y de otro cliente, y conservación del paso de actividad desde la función de aplicación. Se corrige también el mock de radio de test_review_contact para que se restaure al terminar y no contamine AppTest posteriores.

Navegador: HTTP local temporal, 1440×950 y 390×844; una tabla legible antes de Estrategia, sin tabla en Inicio. Se ejecutaron la función real extraída de Inicio y calendar_view real, con datos ficticios y dependencias de arranque sustituidas. No se ejecutó login/bootstrap productivo, PostgreSQL ni ninguna cuenta real. Servidor cerrado y puerto 8551 libre; Streamlit emitió un mensaje de event loop cerrado al terminar, sin proceso remanente.

No requiere migración ni configuración nueva. Publicación pendiente de aprobación.
