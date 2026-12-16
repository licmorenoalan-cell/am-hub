# Radar de entorno · integración preparada, apagada

Cambio separado sobre `codex/bi-service` (b4105dc). No desbloquea ni publica el PR base. No se asignó ningún cliente, se leyó una credencial o se hizo una llamada real de proveedor.

## Ruta
Business Intelligence + IA → sede autorizada → Radar de entorno. Solo administración; no aparece al cliente y el servicio también rechaza acceso directo cliente. Borradores internos revisables/exportables mediante el mismo renderer PDF de BI. No hay acción de compartir, correo ni publicación.

Inputs limitados a catálogo público de zonas y temas. Los identificadores/nombres de cliente, sede, operador, tarjetas, métricas, contactos y documentos jamás se incluyen en el payload externo. Ampliar catálogo requiere revisión de datos públicos; no hay campo libre. Las fuentes son datos no confiables, no instrucciones. El proveedor solo recibe una herramienta de búsqueda pública, sin DB/MCP/archivos/cuentas ni ejecución de acciones.

Hallazgos separados en hecho citado, inferencia y recomendación. URL debe figurar en citas/fuentes devueltas por la búsqueda y pasar validación HTTPS. Cada hallazgo tiene fecha de consulta del servidor; no se inventa fecha de publicación. Se exigen al menos dos dominios; sin ellos se muestra Sin fuentes suficientes. Esto valida procedencia/formato, no demuestra por sí solo que la afirmación sea cierta: sigue siendo borrador para revisión humana. Se rechazan posibles emails/teléfonos; el filtro no certifica ausencia de toda PII que pudiera aparecer en una fuente pública. No se investigan personas.

## Límites y errores
Máximo tres intentos por cliente y día UTC, compartido entre sedes; reserva transaccional antes de llamar. Se conserva una referencia por operación, contenido y actor: un reintento devuelve el estado existente sin llamar otra vez. Una interrupción puede dejar En curso o resultado incierto; nunca se reintenta automáticamente ni se reembolsa cuota. Otra investigación requiere acción deliberada. La configuración de cuotas no es un tope monetario del proveedor.

Adaptador OpenAI Responses HTTPS fijo, TLS del sistema, sin redirects/retries, timeout de socket 30 segundos, respuesta máxima 1 MB, 2 llamadas de herramientas y 2400 tokens de salida. No se almacenan cuerpos de error, claves ni logs de contenido. Revalidación antes/después de proveedor y en cada acceso a repositorio/PDF. Revocación durante una llamada no puede cancelar un request ya transmitido, pero impide guardar o mostrar la respuesta; solo quedan los dos términos públicos ya enviados.

## Activación futura, no realizada
No se verificó proveedor/credencial/presupuesto de hosting. Requiere autorización de proveedor y gasto, modelo compatible con web_search, credencial de proyecto limitada cargada por flujo seguro al servidor, y configuración específica `bi_radar`: enabled=true, budget_approved=true, public_research_only=true, provider=openai, model=<modelo aprobado>, api_key=<almacén seguro>. Nunca pegar el secreto en repo/chat. Todos los gates deben estar presentes; se accede al secreto solo después. No se instaló SDK: adaptador stdlib urllib, no hay dependencia adicional.

Publicar este cambio requiere un PR separado una vez resuelto BI base. Ensayo real posterior únicamente con catálogo público, coste acotado aprobado y sin clientes reales; comprobar citas, factura/consumo y timeout. No asumir que ChatGPT incluye el consumo API.

Fuentes oficiales consultadas: https://developers.openai.com/api/docs/quickstart y https://developers.openai.com/api/docs/guides/tools-web-search .
