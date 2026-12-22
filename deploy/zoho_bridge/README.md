# Zoho: identidad dedicada en macOS

`Bridge.swift` prepara el primer paso: renovación y comprobación del buzón
sin leer mensajes, sin crear borradores y sin devolver tokens. No escucha
HTTP, no acepta rutas ni cuentas por argumento y solo responde con un
código de estado. En el ensayo local el transporte, los secretos y la
cuenta son ficticios. No instalar `FixtureBinding.swift`.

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
   sin escritura para el proceso que lo ejecuta. Verificar con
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
4. Ejecutar una prueba manual de `am-hub-zoho-bridge --check-renewal`
   con esa identidad. Solo hace POST a Zoho Accounts y GET a
   `/api/accounts`; no sigue redirecciones. Debe devolver
   `renewal_verified`. El chequeo mensual futuro repetirá esa operación;
   registrar fecha, identidad del build y estado, nunca respuesta HTTP ni
   tokens. Bloquear salida si la cuenta no coincide, la credencial fue
   revocada o el Llavero está bloqueado. No se instala ningún timer.

## Frontera del futuro escritor de borradores

El binario actual **no escribe borradores** y no transfiere el token a
Python. Para usar la misma custodia en una operación de borrador, mover
también el transporte de esa operación al proceso que lee el Llavero. Una
interfaz privada futura deberá autenticar al invocante (identidad separada
y alcance de backend), aceptar solo una obligación y revisión aprobadas,
sin modo de transporte genérico, sin consultar listados de correo, sin
aceptar URL de destino y sin devolver credenciales. No es suficiente
permitir que cualquier programa del mismo usuario invoque «crear».

La rama local ya ensaya en Python el contrato del escritor: buzón e
identidad verificados, remitente y un solo destinatario vinculados a la
revisión, PDF sellado, POST exclusivamente `mode=draft`, sin CC/CCO,
relectura exacta y diario sin reintento ante resultado incierto. Esto
no sustituye la implementación y autorización del escritor en el
binario dedicado. El scope OAuth CREATE permite técnicamente enviar;
no incorporar modo de envío ni puentearlo por SMTP.

Para revertir: deshabilitar el proceso y cualquier timer futuro, quitar
solo el binario de las dos ACL específicas y, si se autoriza, revocar
en Zoho la credencial renovable. No borrar ni modificar otros ítems.

## Reproducir sin tocar cuentas ni Llavero

```sh
swiftc -D FIXTURE deploy/zoho_bridge/{Bridge,FixtureBinding,FixtureCheck}.swift -o "$directorio_de_prueba/fixture"
"$directorio_de_prueba/fixture"
```

Referencias: [ACL del Llavero](https://developer.apple.com/documentation/security/access-control-lists),
[modelos de Llavero en macOS](https://developer.apple.com/documentation/technotes/tn3137-on-mac-keychains)
y [renovación OAuth oficial de Zoho](https://www.zoho.com/developer/oauth/web-server-apps/refresh-access-token.html).
