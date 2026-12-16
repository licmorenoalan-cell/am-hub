# Demo interactiva aislada de AM Hub

URL: https://amconsultora.streamlit.app/?demo=interactive
Usuario exclusivo: `demo`. No existe como usuario en la base. La clave aleatoria se entrega privadamente a Alan; nunca se incluye en URL, repo, logs o tests. `am_hub_demo_interactive_access.json` contiene solo usuario demo, SHA256 de una clave aleatoria de 32 bytes y vencimiento de 14 días. Su retiro/cambio invalida la sesión en la siguiente interacción. No se usa ninguna credencial operativa.

La entrada se resuelve antes de importar módulos productivos, crear motores, cargar cuentas o restaurar cookies. El modo queda fijado en session_state: quitar parámetros o agregar enlaces de tarjetas reales no abandona el simulador. No genera `auth`, `logged_in`, `username` o `role` del portal. Entrar limpia el estado previo del websocket. Salir limpia datos y acceso pero conserva el modo demo. Una conexión nueva requiere ingreso; no se emiten cookies ni cuentas. Las cuentas reales conservan su entrada habitual sin el parámetro demo.

## Flujos simulados
- Calendario: selección de escuela, edición de título/día/estado; «Publicado» es solo una etiqueta simulada.
- Tarjetas: devolución, pedir cambios, autorizar, nueva revisión e historial de sesión.
- Pedidos: creación de hasta 50 pedidos ficticios, visibles por escuela.
- Reportes: estados del momento, conclusiones editables y PDF generado en memoria con filtro de escuela y marca DEMO.
- BI: consultas/visitas/solicitudes ficticias, escenario de variación y propuestas de acción por nivel.
- Fuentes: muestra explícitamente fuentes simuladas y conectores no conectados.
- Reinicio: restaura fixtures; salida/reconexión no conserva las modificaciones.

No se simulan ni ejecutan: envíos de correo/WhatsApp, publicación real de redes, pagos, contabilidad/fiscal, carga de documentos privados, llamadas a APIs, inteligencia de mercado en vivo o decisiones sobre personas. No importa datos de Red Itínere ni de clientes. Los usuarios deben evitar introducir datos reales; entradas permanecen únicamente en RAM de su sesión y en un PDF si lo descargan.

## Validación
`tests/test_demo_interactive.py` recorre app.py mediante AppTest, bloquea importación productiva, creación de motores y SMTP, verifica edición, ambas decisiones, pedidos, BI, PDF, revocación, sesión nueva y manipulación de query params. La prueba de ruta verifica que sin modo demo el flujo normal permanece alcanzable; `tests/test_auth.py` cubre autenticación existente. No iniciar app.py sin query demo durante ensayos locales conectados al checkout.

Publicar únicamente los nuevos módulos/configuración demo/tests/documentación y el guard inicial de app.py. No incorporar los cambios locales del checkout principal. El demo anterior `?demo=read-only` se conserva. El marcador `interactive-demo-v1` y huella del módulo permiten verificar la versión servida en la URL real. Reversión: revertir este commit; no hay migraciones, datos ni cuentas a revertir.
