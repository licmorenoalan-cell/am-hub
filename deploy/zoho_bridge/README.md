# Zoho: identidad dedicada en macOS

`Bridge.swift` y `Draft.swift` reúnen renovación y escritor dentro del
mismo proceso. No escuchan HTTP, no devuelven tokens ni aceptan rutas
por argumento. Solo devuelven un estado y, si se verificó, el ID del
borrador. El escritor permanece desactivado. En el ensayo local el
transporte, los secretos y la cuenta son ficticios. No instalar
`FixtureBinding.swift`.

## Aprobación e instalación, todavía pendientes

1. Elegir la Mac y la cuenta de sistema que ejecutarán el proceso. El
   Llavero de inicio de sesión actual pertenece a Alan; un daemon de otro
   usuario o un host Linux no hereda ese acceso. No copiar el Llavero, sus
   entradas ni las cookies. Si se elige otro host o identidad, provisionar
   allí un gestor de secretos privado mediante autorización separada.
2. Compilar `am-hub-zoho-bridge` con una vinculación privada que solo
   contiene datos no secretos: ruta del Llavero, etiquetas exactas de las
   dos entradas existentes (secreto del cliente OAuth y credencial
   renovable), ID de la app, ID del buzón y dirección principal esperada.
   Instalar el ejecutable firmado, con runtime reforzado, en ruta fija
   sin escritura para el proceso que lo ejecuta. Los binarios y la
   configuración aprobada deben estar fuera de carpetas de trabajo
   modificables por el operador. Verificar con
   `codesign --verify --strict` y registrar en el acta privada ruta,
   requisito designado, identidad de firma y SHA-256 del build revisado.
   No confiar solo en el nombre de archivo ni en una firma ad hoc.
3. Pedir confirmación puntual para autorizar **solo ese binario exacto**,
   únicamente a leer **esas dos entradas**. En el Llavero local, la
   autorización es por ACL de cada entrada, no de todo el Llavero.
   No usar «Permitir todas las aplicaciones», no autorizar Terminal,
   `security`, Python, el compilador ni un instalador genérico. Conservar
   propietarios y otros permisos existentes. Validar el diseño primero
   con un Llavero aislado y una aplicación firmada: binario permitido →
   lectura; otro ejecutable o binario sustituido → sin acceso automático.
   Si no hay identidad de firma, aislamiento verificable, o macOS
   solicita intervención, no instalar ni automatizar el diálogo.
   En esta Mac `security find-identity -v -p codesigning` no encontró
   identidades válidas. Alternativa para una prueba supervisada: usar
   el binario exacto revisado en una ruta fija de solo lectura, verificar
   su hash, y que Alan apruebe **una vez** la lectura de cada una de
   estas dos entradas en el diálogo del sistema. El build interactivo
   necesitaría revisión separada: el actual falla si el Llavero pide
   un diálogo. No usar esa opción para servicio desatendido. Para
   activarlo, traer una identidad de firma aprobada o provisionar
   credenciales nuevas en un almacén privado del host de servicio.
4. Ejecutar una prueba manual de `am-hub-zoho-bridge --check-renewal`
   con esa identidad. Solo hace POST a Zoho Accounts y GET a
   `/api/accounts`; no sigue redirecciones. Debe devolver
   `renewal_verified`. El chequeo mensual futuro repetirá esa operación;
   registrar fecha, identidad del build y estado, nunca respuesta HTTP ni
   tokens. Bloquear salida si la cuenta no coincide, la credencial fue
   revocada o el Llavero está bloqueado. No se instala ningún timer.

## Contrato del escritor local

`--process-approved-draft` acepta por stdin un sobre JSON de tamaño
acotado con `payload` y `signature` en base64. El backend de aprobación
privado debe firmar los bytes exactos del payload con Ed25519; solo la
clave pública va compilada. El propósito es `amhub-fiscal-draft-v1`.
En el ensayo aislado, el registro de aprobaciones elige los bytes
autorizados a partir de obligación/revisión/agenda, vuelve a comprobar
la aprobación antes de usar el sobre y conserva revocaciones al
reiniciar. Este chequeo no elimina una carrera con un POST ya iniciado:
para producción falta ligar la autorización al reclamo transaccional
del trabajo con un solicitante autenticado.
El contrato incluye la clave estable de obligación, revisión vigente,
expiración Unix (máximo 15 minutos), remitente, ID de buzón, un solo
destinatario, asunto, HTML y PDFs (nombre, bytes base64, SHA-256).
El backend debe obtener obligación/revisión del control fiscal ya
existente y verificar el destinatario y ausencia de un borrador previo
antes de firmar; no emitir firmas a partir de una tarjeta o pedido del
navegador. Ese firmante privado todavía no está conectado. La firma
de prueba se genera solo en memoria y no se reutiliza.

El proceso comprueba la cuenta renovada, solo guarda con `mode=draft`,
sin CC/CCO, y relee ID, carpeta, destinatario, HTML y SHA-256 de cada PDF.
Si reaparece el mismo job y hay ID, solo relee. Si la llamada quedó
incierta sin ID, bloquea la recreación y requiere conciliación humana.
No se envía correo ni se busca en carpetas. Si Zoho normaliza el HTML,
cambia el nombre de un PDF o no conserva el adjunto, el resultado queda
sin verificar y no se crea otro borrador. No se verificó la forma del
HTML de este nuevo escritor con la API real; el ensayo real previo
usó otro adaptador.

El diario requiere un directorio privado 0700, persistente, de una
identidad de sistema dedicada y no compartida con el solicitante.
No borrar, restaurar a un punto anterior ni iniciar un diario vacío en
otro host sin reconciliar IDs y estados: se perdería la deduplicación.
El protocolo nativo v1 admite PDF, no ICS; el texto o enlace de
calendario puede viajar en el HTML aprobado. No se cambia el
adaptador Python existente.

Para revertir: deshabilitar el proceso y cualquier timer futuro, quitar
solo el binario de las dos ACL específicas y, si se autoriza, revocar
en Zoho la credencial renovable. No borrar ni modificar otros ítems.

## Resultado del Llavero aislado, sin certificado ni costo

`bash deploy/zoho_bridge/test-keychain-acl.sh` crea y elimina un Llavero
de archivo descartable y dos entradas sintéticas. Probó, desde un proceso
nuevo sin stdin y con entorno mínimo, que la ACL acepta un binario
específico con firma ad hoc. Rechaza otra identidad, la entrada vecina,
el mismo binario con Llavero bloqueado y el binario vuelto a firmar con
otra identidad. No toca la ACL ni los secretos reales. No es una prueba
de un daemon, ni demuestra custodia al arranque con el Llavero bloqueado.

Alternativa local sin certificado comercial: si Alan acepta una
autorización por **build exacto**, preparar el puente revisado con
firma ad hoc y proteger la ruta y configuración contra escritura
del usuario de ejecución; registrar SHA-256, CDHash y ruta. Antes de
conceder acceso real, comprobar que el ACL identifica ese artefacto
con las pruebas positivas y negativas, y aprobar **solo lectura de
las dos entradas OAuth de Zoho** para ese binario. Con OAuth vigente,
necesita la credencial renovable **y** el secreto del cliente; autorizar
solo el refresh token no permite renovar con la app actual. No ampliar
la lista de confianza de ninguna otra entrada. Cada actualización del
binario requiere nueva revisión y, si corresponde, nueva autorización
por build. Esto no sustituye la firma organizacional estable, ni prueba
aislamiento frente a un administrador del sistema.

Sin Alan presente: solo después de esa prueba real podrá funcionar
mientras la Mac esté despierta, con sesión iniciada y Llavero
desbloqueado. Si el Llavero se bloquea o falta permiso, conservar el
pendiente; no almacenar una clave de desbloqueo ni modificar la
política del sistema. Aún falta el firmante privado de órdenes, el
diario/control de alcance autorizado y, por separado, el mecanismo
de arranque. El catálogo y la vista previa sin conectores son los
únicos candidatos a despliegue con banderas apagadas tras revisión;
no habilitan el ejecutor, borradores ni operaciones fiscales.

## Reproducir sin tocar cuentas ni Llavero

### Arranque manual en la Mac

El comando de preparación local `python -m scripts.fiscal_local_review
--fixture-dir <directorio-0700>` usa el mismo diario al cerrar y volver a
abrir el proceso. Con `--fixture-qr-recovered`, prueba recuperar únicamente
el QR del VEP ficticio ya registrado. No carga el Llavero, no llama la API
y no instala LaunchAgent/daemon.

Para el siguiente ensayo **solo de renovación**, el operador ejecutaría
directamente el binario nativo exacto con `--check-renewal`, previa
verificación de firma, hash y ubicación de solo lectura. Python/Terminal
no necesitan leer entradas. Primero verificar que el build ficticio
produce `keychain_unavailable` sin acceso. La lectura del secreto OAuth y
credencial renovable requiere acceso **solo para ese binario**, a **esas
dos entradas**, y aprobación puntual de Alan. En esta Mac no se verificó
todavía esa ACL con un binario firmado. Si macOS exige interacción, no
otorgar «Permitir siempre» a herramientas genéricas. El escritor real,
timer y conexión al inventario siguen apagados. No se renovó Zoho en
esta prueba.

```sh
swiftc -D FIXTURE deploy/zoho_bridge/{Bridge,Draft,DraftApproval,FixtureApprovalBackend,FixtureBinding,FixtureCheck,ReadbackOnly}.swift -lsqlite3 -o "$directorio_de_prueba/fixture"
"$directorio_de_prueba/fixture"
```

Referencias: [ACL del Llavero](https://developer.apple.com/documentation/security/access-control-lists),
[modelos de Llavero en macOS](https://developer.apple.com/documentation/technotes/tn3137-on-mac-keychains)
y [renovación OAuth oficial de Zoho](https://www.zoho.com/developer/oauth/web-server-apps/refresh-access-token.html).
### Diagnóstico de lectura del cuerpo

`readback_unverified_html` indica que la lectura llegó a comparar
`data.content`; las comprobaciones anteriores de carpeta, metadatos y SHA
del PDF pasaron. No distingue por sí solo un campo faltante, contenido
distinto o una diferencia de representación.

El [ejemplo oficial de Get Email Content](https://www.zoho.com/mail/help/api/get-email-content.html)
muestra el cuerpo dentro de `data.content` e incluye un prefijo de metadatos y
contenedores HTML. No documenta una regla completa de sanitización ni
garantiza que devuelva los mismos bytes enviados. No se inspeccionó la
respuesta real de este borrador después del único intento autorizado.

El código nuevo conserva la coincidencia exacta y, en segundo lugar,
compara el cuerpo completo en un subconjunto estricto. Solo tolera
contenedores externos balanceados, spans tipográficos de alcance acotado y
representaciones equivalentes de entidades. Conserva texto, separaciones,
estructura de tabla y valores exactos de los enlaces. No elimina saltos,
firmas, párrafos ni contenido adicional para forzar una coincidencia.
Si el HTML no entra en el subconjunto, queda sin verificar.

Ensayo local sin acceso al Llavero ni red:

```sh
test_dir=$(mktemp -d)
swiftc -D FIXTURE deploy/zoho_bridge/{Bridge,Draft,FixtureBinding,ReadbackOnly,ReadbackFixture}.swift -lsqlite3 -o "$test_dir/readback-fixture"
"$test_dir/readback-fixture"
```

El ejecutable instalado no cambia. Para probar esta revisión con el borrador
existente habría que compilar y verificar un candidato nuevo, identificar
firma y huella, y autorizar una sola lectura supervisada del mismo ID con
el acceso puntual a las mismas dos entradas OAuth. No registrar cuerpo,
adjuntos ni respuestas crudas. No mover el diario a verificado si falla.
