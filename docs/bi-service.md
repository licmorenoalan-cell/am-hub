# Business Intelligence + IA

Entrada real: AM Hub, usuario y clave existentes. Demo independiente sin cambios.

## Asignación administrativa
Clientes → Servicio Business Intelligence + IA → elegir cliente → marcar Servicio contratado → elegir sede (Principal inicialmente) → seleccionar sus usuarios activos → Guardar servicio BI + IA. Agregar una sede usa un nombre estable nuevo; sus datos son independientes. Para retirar una sede de un usuario, quitarlo de su selección y guardar. Para revocar el servicio completo, desmarcarlo y guardar. Ningún cliente se asigna por desplegar este código.

El cliente encuentra Business Intelligence + IA en su menú habitual y elige entre las sedes habilitadas. Administración tiene el mismo menú para cargar y compartir información. Por ahora equipo/contador no obtienen acceso BI implícito: solo administradores y usuarios cliente expresamente asignados.

## Datos y permisos
Reutiliza amhub_editorial_documents/assets existentes, sin migración: registro bi_service por cliente y espacios bi:SHA256(cliente,sede) separados de Marketing digital y entre sedes. La configuración usa CAS y audita actor/hora/activación. Requiere esquema editorial existente; falla cerrado si no está disponible. No copia métricas ni tarjetas de demo. No modifica servicios digitales/contables/consultoría.

El host lee solo username/role/cliente/activo del usuario de sesión, sin cache ni contraseñas. Cada operación SQL revalida identidad/rol, servicio y membresía. Transacciones bloquean la configuración compartidamente en PostgreSQL y fallan completas ante rechazo capturado. Lectura, escritura, recursos y generación PDF atraviesan el mismo control. Un archivo ya descargado por un usuario autorizado no puede retirarse remotamente.

## Flujos
Calendario, versiones compartidas, aprobación, seguimiento/devoluciones/pedir cambios/autorizar, pedidos y reportes/PDF reutilizan servicios editoriales reales. Los datos de BI no aparecen en Marketing digital. Un cliente vacío ve estados vacíos. Pedidos se registran para el equipo, sin mail. Reportes usan piezas del espacio BI; no incorporan fuentes de otros servicios.

BI/análisis: administración carga indicador observado, valor, fuente HTTPS y recomendación fundamentada; debe compartir explícitamente. Cliente ve última versión compartida; escenarios porcentuales son cálculo matemático, no IA. Fuente, autor y fecha identifican procedencia. Análisis PDF de esa misma proyección. No hay scraping, API, correo, IA activa ni métricas inventadas. Integraciones requieren configuración y evaluación separadas.

## Verificación / reversión
Pruebas sintéticas con SQLite, AppTest del renderer y despacho real de main extraído sin ejecutar bootstrap productivo; clientes/sedes, revocación, CAS, identidad, rollback, PDF y decisiones. SQLite no acredita locks PostgreSQL. No prueba con cuentas reales ni cambios productivos de servicio. Revertir el commit retira UI; conserva documentos, sin borrar información. La tabla de autorización queda inerte hasta reinstalar el servicio. No mezclar rama experimental de seguridad ni cambios locales ajenos.
