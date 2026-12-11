# Resumen autorizado desde un host, independiente del navegador

## Implementado, todavía no conectado

`am_hub_review_gateway.ReviewGateway` es una aplicación WSGI acotada. Reutiliza
Editorial y el servicio del resumen de Seguimiento; no importa app.py, no recibe
SQL, URLs de base, nombres de usuario, destinatarios o cuerpos desde el solicitante.
No se monta en Streamlit ni abre un puerto al importarse. Sin proveedores confiables
rechaza todo. No hay secretos, usuarios, grants ni servicios nuevos configurados.

La fuente es `amhub_editorial_documents`, particionada por cliente, a través del
repositorio existente. Lee versiones compartidas actualmente En revisión y excluye
versiones ya reclamadas, enviadas o inciertas; nunca procesa colas automáticas.
Construye el mismo HTML/texto de Seguimiento con descripción pública y enlaces
permitidos. No lee borradores para obtener contenido del correo; comprueba su estado
actual para excluir tarjetas retiradas de revisión. Mantiene los controles de ficha,
cuenta activa vinculada y acceso del destinatario. Direcciones ambiguas se rechazan.
No necesita tablas nuevas: persiste preview y resultado en los documentos existentes.

**Sólo prueba interna:** se conservan la restricción exacta a alanmoreno@amconsultora.ar,
el remitente avisos@amconsultora.ar y la configuración productiva apagada. No habilita
correos a clientes. Tampoco cambia compartir tarjetas ni el preview de prueba única.

## Contrato de entrada

El host crea ReviewGateway con tres capacidades exclusivamente de servidor:

- authenticate(credential): valida una identidad autenticada vigente y revocación;
  devuelve Operator(subject, expires) o deniega. No acepta verified=true ni un ID
  declarado por el llamador. La credencial opaca no se guarda ni se registra.
- permitted(subject, client_id, action): concesión actual y explícita por cliente y
  operación review.preview/review.send/review.outcome; True exacto o denegación.
- repository(subject, client_id): registro confiable de UUID canónico a una única
  partición existente; devuelve Editorial con el actor técnico, permisos de cliente,
  review_actor_check, ficha y transporte existentes. Nunca inferir cliente por nombre.

El gateway vuelve a verificar identidad, vigencia y permisos durante la construcción
y confirmación. El host debe impedir modificar callbacks/registro desde la petición.
No se crean mappings reales. La conexión DB no acredita identidad de operador.

POST JSON (máximo 4096 bytes; HTTPS en el futuro host confiable):

1. /review/preview: client_id, request_id (16–80 caracteres alfanuméricos, _ o -).
   Selecciona todas las versiones elegibles no notificadas, hasta 50; vacío deniega.
   Devuelve preview_id, client_id, expires, fingerprint y preview exacta.
   La clave se limita por actor y cliente; un reintento recupera la misma propuesta.
2. /review/confirm: client_id, preview_id, fingerprint, confirm: true.
   Sólo el mismo actor, con permiso actual de envío, puede confirmar el contenido
   exacto. Vence a los 15 minutos. Se revalidan destinatario, versiones, contenido y
   acceso dentro del servicio; si cambian se necesita una nueva vista previa.
3. /review/outcome: client_id, preview_id. Consulta sólo el resultado de esa operación
   propia con permiso actual. No ejecuta ni ofrece un listado de comandos.

No se aceptan campos adicionales. El hash se comprueba en la transacción de reclamo.
Reintentos concurrentes de confirmación no generan otra entrega. Una interrupción
tras el reclamo deja sending; un error SMTP deja uncertain. Nunca reenvía esos casos.
Un 503 exige consultar outcome y reconciliar: no significa que no se haya enviado.
La auditoría mínima durable registra actor técnico, cliente, selección/versiones,
contenido aprobado, estado y horas de preparación, confirmación y finalización. No
almacena autorización HTTP. Los contenidos del preview son datos privados y requieren
la misma protección y retención que los documentos; no se inventó una política nueva.

El booleano confirm y el hash son una orden del operador autenticado, **no prueban por
sí mismos un mensaje de Alan**. El futuro adaptador del chat debe verificar la aprobación
real y conservar su evidencia antes de invocar confirm; no está conectado en este PR.

## Pasos concretos aún necesarios (sin ejecutar)

1. Revisar/aprobar este PR. No fusionar ni desplegar por la creación del PR.
2. Elegir un host autorizado ejecutable sin Mac que monte este callable con HTTPS.
   El repositorio no tiene hoy ese montaje ni un conector de chat a esta ruta. La
   aplicación Streamlit publicada no se transforma en API automáticamente.
3. Integrar el verificador de identidad del host, revocación y permisos mínimos de
   operador; registrar el UUID inequívoco del cliente con su partición. Configurar
   una conexión de servicio limitada, nunca reutilizar la cuenta administrativa
   como autorización. Revisar aislamiento en DB/roles además del control de app:
   el PR no crea RLS ni grants. Los kinds necesarios son tracking/contacto (lectura)
   y review_digest/digest_mark (lectura y escritura acotadas), según el proveedor
   real de ficha. Confirmar tablas y permisos exactos antes de otorgarlos.
4. Conectar el llamador del chat autenticado a preview y mostrar texto/destinatario
   exactos a Alan; sólo después de su decisión correspondiente invocar confirm.
   Guardar la referencia verificable a esa decisión en el host, no confiar en JSON
   que diga estar aprobado. Si cambia la vista previa, pedir nueva confirmación.
5. Configurar en el host referencias seguras a DB/Zoho y verificar canal sin enviar.
   No copiar Secrets del preview ni exponer valores al modelo. Esto requiere una
   aprobación de infraestructura/acceso específica; no se aprovisionó nada aquí.
6. Validación vigente sin Mac: primero preview de un cliente autorizado mediante
   el host, sólo lectura de tarjetas (escribe registro de preview), contrastar con
   Seguimiento y verificar destinatario/ficha. Luego una prueba interna separada
   explícitamente autorizada, con cliente/tarjetas ficticios y allowlist Alan.
   Activar destinatarios de clientes sería otro cambio y aprobación, no este PR.

No se consultaron filas productivas, no se modificaron tarjetas, no se enviaron mails.

## Evidencia local

Las pruebas recorren el callable WSGI y HTTP loopback real temporal con autenticación,
base SQLite y transporte ficticios: preview, confirm, resultado, revocación, actor o
cliente ajeno, contenido/enlace/contacto/estado/vigencia cambiado, recuperación desde
nueva instancia, concurrencia, error antes del reclamo y entrega incierta. El servidor
HTTP de la prueba se apaga en finally. No se usa configuración real ni red de correo.

La validación no acredita PostgreSQL/locks productivos, TLS, identidad del host real,
conector de chat, entrega Zoho ni despliegue. Esas integraciones permanecen pendientes.
