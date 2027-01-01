# Mis Comprobantes: entrega supervisada local y comprobación del paquete

Este comando es el puente de **adquisición documental**, no otro planificador
ni una simulación de login. Automatiza lo que se hacía entre la descarga
nativa y el revisor exacto: vincular tarjeta y período, elaborar las
referencias de captura a partir de bytes intactos, contrastar queries y
originales mediante el lector vigente, y, a pedido, retener un expediente
privado completo con recibo de etapa. No depende de BrowserJournal ni usa
sus identidades DEMO en producción.

**Límite importante:** el login oficial/MFA, la verificación del titular y
representado y la consulta/descarga nativa siguen siendo supervisados. Este
comando no entra en ARCA, no usa cookies, no ingresa credenciales, no instala
un navegador/servicio, no certifica la sesión o la autorización real por el
contenido de un JSON y no crea permisos. No usarlo como lector automático de
un portal cerrado. Si la sesión vence, detener y solicitar reanudación
manual a su operador; no volver a intentar contraseñas. No activar flags
del scheduler ni del registro de eventos.

## Operación con evidencia real, una sola tarjeta

1. Obtener mediante el circuito vigente el alcance protegido
   `alcance-preliquidacion.json` de una tarjeta IVA nacional pendiente,
   período cerrado, exacto administrador autorizado (no reconstruir desde
   pantalla ni desde un ejemplo). Mantenerlo en carpeta privada
   absoluta y canónica (0700, archivo 0600), fuera del repo, no compartida.
2. Con autorización explícita de consulta y descarga para esa obligación y
   una sesión fiscal oficial, comprobar el titular autenticado y el
   representado exacto. Confirmar la ventana por cada operación; el
   registro local exige ambas ventanas vigentes, máximo 15 minutos cada una.
   No es un grant de producción y no sustituye el control de acceso.
   Si falta sesión, registrar localmente la observación `expired` o
   `not_available` y no descargar, sin inventar identidades. Si se
   reautentica, revisar autorización/scope de nuevo.
3. En Mis Comprobantes v2.2.7, observar ambos filtros (Emitidos y
   Recibidos), titular, rango 1 a último día del mes cerrado, corte de
   disponibilidad hasta ayer, total completo y método Excel. Descargar
   originales nativos con sus nombres originales distintos. No reconstruir
   archivos desde HTML, no guardar como CSV, no ignorar filtros extra.
   Guardarlos en un directorio privado separado (0700, archivos 0600).
   Un resultado vacío sin original permanece pendiente; no sustituirlo por
   cero. La interfaz exacta debe comprobarse en la sesión vigente.
4. Registrar una única entrega privada JSON (sin campos adicionales):
   - `format: AMHUB-MC-SUPERVISED-HANDOFF-1`, `scope_sha256` de los bytes
     exportados, `period` AAAA-MM, `operator_role: admin_general`.
   - `approved_windows`: dos objetos exactos `read`, `download`, cada
     uno `from` y `until` ISO con zona. Son la constancia operativa local
     de la autorización previa, no otorgamiento de permiso.
   - `session_observation`: `state`, `observed_at` ISO con zona,
     `authenticated_owner` y `represented_owner` (CUIT normalizado).
     `authenticated_observed` requiere ambos y coincidencia exacta del
     representado con scope; una delegación no se acredita con esa nota.
     Para `expired`/`not_available` ambos son null y `sources` null.
   - `sources`: null si no se adquirió; de otro modo claves exactas
     `ventas` y `compras`, cada una null si falta o un objeto
     `name` (basename Excel original), `queried_at`, `downloaded_at`
     (ISO con zona, dentro de las respectivas ventanas después de verificar
     sesión), `query` (el objeto completo de observación
     AMHUB-MC-QUERY-1 descrito en
     [comprobación de capturas](fiscal-mis-comprobantes-capture-review.md)).
     No copiar una plantilla como observación: usar sólo lo visto de
     verdad y confirmar cantidad total, no la página visible.
5. Ejecutar mientras siguen vigentes las ventanas y es la misma fecha ART:

       python -B -m scripts.fiscal_capture_mc_handoff \
          --private-case-dir /ruta/privada/caso \
          --source-dir /ruta/privada/originales \
          --retain-private-bundle < /ruta/privada/entrega-revisada.json

   Sin `--retain-private-bundle`, sólo verifica, no conserva nuevas
   copias. El bridge genera los dos JSON de query y sus hashes, arma el
   AMHUB-MC-CAPTURE-1 en memoria, llama al revisor nativo ya existente y
   revalida scope y bytes originales antes de conservar. Una ejecución
   autorizada retiene una nueva subcarpeta 0700 `mc-capture-…` dentro
   del caso, los dos Excel originales byte a byte sin renombrar, ambos
   JSON de query, `capture-reviewed.json`, la entrega del operador y
   `stage-receipt.json` escrito al final. Archivos 0600. Si se repite
   exactamente la misma entrega mientras está vigente, sólo acepta un
   paquete completo e idéntico; nunca reemplaza uno existente. No
   usar una entrega con archivos parciales o cambiados. Conservarlos para
   auditoría sin borrar o modificar evidencia original.

### Resultado y tablero

La salida no contiene CUIT, cliente, rutas, archivo, huellas ni importes.
Estados acotados: `operator_approval_window_inactive`,
`session_paused_operator_reported`, `capture_missing`,
`capture_incomplete`, `native_capture_unverified`,
`invalid_or_unavailable_handoff` o `native_full_month_capture_reviewed`.
Este último significa exclusivamente que las dos consultas documentadas
correlacionan con los dos originales para el rango completo. La salida
contiene cantidades agregadas, cobertura y corte; no implica elegibilidad,
saldo, impuestos, ni DDJJ no presentada. Todos los estados salen con
disposición HOLD, sin operaciones externas, exit 2. El recibo de etapa
privado incorpora la clave de tarjeta V1, derivada únicamente del scope
validado:
`sha256(UTF8(JSON(["AMHUB_STAGE_CARD_V1", profile_id, card_id, tax,
obligation, jurisdiction, period], separators=(",",":"), ensure_ascii=False)))`.
Ese recibo local no es evento `authorized_reader` ni grant; no publicar
ni asociar a otro cliente. Una futura integración deberá verificar de
nuevo alcance y autorización de servidor, con el registro restringido
de eventos y permisos independientes. No se instala publicador ni se
cambia la base de datos, la tarjeta ni los flags.

Para avanzar a preliquidación, usar la evidencia nativa en el circuito
V2 con scope exacto, observación vigente de no presentación, perfil,
tratamiento documentado, política, deducciones y movimientos SCT
independientes. No fabricar esos campos del paquete MC; son gates distintos
del [revisor de tarjeta](fiscal-iva-one-card-pilot.md) y su [cola local](fiscal-iva-local-review-queue.md).
El conector ARCA automatizado no se certifica hasta verificar un navegador
dedicado real, sesión legítima y selectores/documentos reales; hoy no hay
sesión activa disponible del cliente piloto.

### Etiquetas de receptor observadas en originales nativos

En el inventario documental de recibidos únicamente, además de `CUIT` con
los dígitos exactos del titular, se admite `CUIL` con esos mismos once dígitos
como `owner_alias_unverified`; se mantiene el tratamiento estricto del DNI
con los dígitos embebidos coincidentes. Ninguno de esos dos alias demuestra
equivalencia fiscal, computabilidad de crédito ni clasificación. Cualquier
CUIL distinto del titular exacto queda en HOLD; no se amplía la regla para
emisores, ventas, importación ni cálculo. Se requiere clasificación
independiente antes de usar el original para preliquidación.
