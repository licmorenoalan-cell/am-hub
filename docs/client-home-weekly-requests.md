# Inicio cliente y solicitudes editoriales semanales

Entrega local, no publicada. Base: main / PR #65, 7f2aa19b2f8f1a5d12cecd93a7f988feba33fee9.
Rama: codex/client-home-requests. No incluye arte congelado.

## Recorrido

Portal cliente → Inicio → ¿Qué necesita tu atención?:
- Piezas por aprobar: usa review_open de la proyección editorial autorizada; abre Aprobaciones (tablero semanal existente).
- Tarjetas en revisión: sólo snapshots compartidos En revisión; abre Seguimiento con cliente e ID de la tarjeta.
- Insumos pendientes permanece separado. No se convierte una solicitud de material en una aprobación.

Inicio → ¿Qué te gustaría comunicar esta semana? → semana, categoría, texto → Enviar solicitud.
La primera semana disponible es el lunes de la semana actual ART + 14 días, dejando una semana completa de anticipación. El viernes 18/12/2026 ofrece 28/12/2026–03/01/2027. Se ofrecen 52 semanas, validación también en servidor.

Categorías: Novedad tributaria, Novedad interna, Novedad institucional y Otra. Texto obligatorio, máximo 2.000 caracteres. Después del envío se muestra confirmación y la solicitud agrupada por semana; otra solicitud exige el botón explícito correspondiente.

El equipo encuentra el pedido en Marketing digital → cliente → Seguimiento → Pedidos de contenido para revisar. Puede gestionarlo con Editar y el circuito existente de compartir; se conserva semana, categoría y autor. El cliente ve en Inicio sólo sus propias solicitudes; Seguimiento conserva su política existente de colaboración dentro del mismo cliente.

## Persistencia y límites

Reutiliza documentos tracking existentes (content_request con week/category/author), estado Pendiente e historial. Sin migración, nuevas tablas, transporte o eventos externos. El guardado y el historial ocurren en la misma transacción. ID determinista por cliente, actor y token de formulario: reintentar el mismo contenido recupera el pedido; reutilizar el token con otro contenido se rechaza. No crea piezas ni programa publicaciones.

Requiere repositorio editorial habilitado y la cuenta cliente activa verificada por tracking_actor_check de la factoría existente. Revalida antes del guardado. Vista previa administrativa sólo lectura. No se habilitan servicios ni se asignan permisos por este cambio. Para clientes fuera del circuito editorial se mantiene la ruta existente sin este formulario.

## Evidencia

- 8 pruebas nuevas: AppTest del nodo exacto render_inicio_cliente_ejecutivo de app.py (sin importar bootstrap), render real de Seguimiento del equipo, servicio con SQLite temporal en disco.
- Validación obligatoria, escape HTML, Año Nuevo y cambio de lunes ART, permisos/revocación, separación por cliente/autor, recuperación con nueva instancia, reintento, rechazo de contenido diferente y rollback tras fallo.
- Navegador Chrome sobre HTTP temporal 127.0.0.1:8550: función normal de Inicio con dependencias sintéticas, escritorio 1440×950 y móvil 390×844. Se observó validación vacía, envío, confirmación y una solicitud agrupada; sin desbordamiento horizontal en el formulario móvil. AppTest verificó destinos de ambos botones de atención.
- Suite completa: 537 aprobadas, 33 subpruebas aprobadas, 1 omitida. Compilación de archivos afectados/app/Pocket y git diff --check aprobados.
- El servidor temporal fue detenido, puerto 8550 sin listener; Streamlit emitió un error de cierre de event loop durante la terminación, sin proceso remanente.

No se probó login/bootstrap completo, PostgreSQL, carrera real entre conexiones ni producción. El navegador ejecutó la función real extraída con fixture, no la aplicación productiva completa. No se leyeron ni cambiaron tarjetas reales, no se enviaron avisos. La publicación requiere autorización separada.
