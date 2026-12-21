# Inactividad en AM Hub

El ingreso normal (sin «Mantener sesión iniciada») tiene una ventana de 600 segundos desde el último uso en la página. Teclado, clic, entrada y desplazamiento reales en la interfaz principal emiten una señal mínima, sin texto ni datos del cliente. Los reruns, el temporizador y la reconexión no renuevan el reloj por sí solos.

El servidor usa un reloj monotónico, comprueba la expiración antes de procesar callbacks de widgets y no permite reactivar una sesión vencida con un clic posterior. El adaptador usa el orden de callbacks de Streamlit 1.40.2; correr las pruebas al actualizar la dependencia. No se modifica el token persistente, su expiración ni los controles de cuenta y roles.

La ventana no garantiza 10 minutos de conectividad: el servidor puede perder el estado después de una desconexión, un reinicio o una recarga completa. No modifica configuración de Streamlit ni de AM Pocket. La actividad que quede dentro de un iframe externo (por ejemplo, Canva en otra pestaña) no renueva la sesión de AM Hub.

Prueba local: `python scripts/editorial_local_smoke.py --idle-session` ingresa en app.py con datos ficticios y ejecuta el reloj acelerado solo en el proceso de prueba. Las pruebas unitarias verifican los 600 segundos, y AppTest cubre cierre manual y prevención del envío tras el vencimiento.
