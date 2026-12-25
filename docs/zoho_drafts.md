# Zoho draft-only integration

AM Hub Liquidaciones > Preparar aviso de pago accepts PDFs, requires review, and exposes `Guardar borrador en Zoho (no enviar)` only with deployment secrets configured.

Configure a `[zoho_drafts]` block in Streamlit secrets (never Git) with `client_id`, `client_secret`, `refresh_token`, `account_id`, and `from_address`. Region currently restricted to Zoho US (`accounts.zoho.com`, `mail.zoho.com`). OAuth scopes used: `ZohoMail.messages.CREATE` and `ZohoMail.accounts.READ` for own-account discovery. Zoho CREATE also permits sending; the adapter intentionally has no send action and always sets `mode=draft`.

PDFs transfer only after the user checks review and clicks the explicit button. No task state is changed. Draft creation uses uploaded attachment references. A network timeout is ambiguous; the adapter never retries POST automatically and the UI blocks another attempt for the same reviewed data in that session. Reloading/opening another session can still duplicate a draft: inspect Zoho Borradores before retrying.

Verification: local unit suite; one synthetic PDF and test notice to own AM Consultora address was saved via API and observed in Zoho Borradores as an editable draft with attachment. No message was sent. Production hosting UI validation is recorded separately from this API check.

Fallback: .eml export is not a Zoho draft import guarantee. Copy text and attach original PDFs manually if integration unavailable. Calendar URL and ICS are explicit downloads/links, not automatic event creation.

## IVA worker handoff (not enabled in production)

The private adapter `am_hub_zoho_worker.private_worker_mailbox` is disabled unless
`AMHUB_FISCAL_ZOHO_WORKER=1`. It does not use the existing manual UI or SMTP
credentials. A private backend must supply an independently approved grant
pinned to the primary sender, account ID, one recipient, message fields and
attachment bytes. Before uploading or reading a draft it verifies the account
returned by Zoho. The queue's journal claims the obligation before requests;
after an uncertain POST, reconcile by exact draft ID, never recreate. No
production scheduler is connected to the adapter.

Minimal cumulative OAuth consent for this flow: `ZohoMail.accounts.READ`
([account discovery](https://www.zoho.com/mail/help/api/get-all-users-accounts.html)
and [signature](https://www.zoho.com/mail/help/api/signature-api.html));
`ZohoMail.folders.READ` (locate Drafts); `ZohoMail.messages.READ`
(read the exact message and [attachment bytes](https://www.zoho.com/mail/help/api/get-attachment-content.html));
`ZohoMail.messages.CREATE` ([upload attachment](https://www.zoho.com/mail/help/api/post-upload-attachments.html)
and [save draft](https://www.zoho.com/mail/help/api/post-save-draft-template.html)).
No ALL, organization, SMTP, update or delete scope. CREATE permits sending at
the provider; this adapter only permits the draft form of the POST. Keep
credentials confined to the private backend and grant no mailbox permissions
until Alan explicitly approves each scope needed for the test.

Order: complete the already approved accounts.READ metadata check, then
register the private backend callback separately and present exact additional
scopes for approval on Zoho's consent screen. With approval, create one
uniquely titled draft to Alan's own approved address using one synthetic
PDF, not a customer. Reopen by exact ID, verify account, recipients, content
and bytes; inspect Sent for the unique subject without reading other messages.
Replay the same claim and require zero additional message POSTs. If the PDF
doesn't survive save/readback, do not enable production or retry blindly.

The local queue versions the scheduled execution time separately from approved
content and legal deadline. A time-only change records the old time, new time
and change timestamp, preserving reviewed PDFs and approval. A dispatcher must
carry the current agenda revision; a stale revision is rejected before mailbox
access. After dispatch is claimed, moving the job is blocked and any uncertain
result must be reconciled via the existing draft journal. No scheduler is
installed by this change.

`am_hub_fiscal_draft_pipeline.run` takes an explicitly approved profile/CUIT/period/mailbox/recipient and reviewed evidence for an already accepted IVA filing. It requires the accepted transaction, final balance, deadline and hashes of the exact DDJJ and receipt PDFs. A positive balance also requires independently verified unpaid status on the processing date, the official number and matching amount and future expiry of the existing VEP, plus the review timestamp for a reproducible calendar attachment. The worksheet renders Impuesto / Importe / N.º de VEP / Vencimiento / Calendario; there is no payment link or VEP number for a no-balance row. Readback verifies the actual calendar link targets, not just the labels. It does not calculate a tax return, file it, issue a VEP or infer that a payment is due.

The private SQLite journal persists the claim before making network calls. Retry reads by known ID and never automatically creates a second draft after an ambiguous response. For a historical case, use a confirmed existing ID for readback; inspect Drafts and Sent before approving any new creation. A missing ID is unresolved, not proof of absence. The real Zoho readback requires account access plus `ZohoMail.folders.READ` and `ZohoMail.messages.READ`; it checks Drafts membership, sender, recipient, subject, visible body, attachment filenames and attachment bytes against reviewed source PDFs. No live worker is wired. The admin **Liquidaciones → Piloto fiscal → Ensayar entrega de IVA a borrador** uses only a local fake mailbox; choose zero, taxpayer credit or balance payable. The last case tests a distinct legal deadline and VEP expiration (calendar uses the earlier date). Separate tests exercise the actual Zoho HTTP adapter with mocked responses.

Production gates still open: authoritative ingestion and balance calculation, authorized official filing/status channel, secure per-client artifact storage, scheduling approved scopes, and live Zoho read/write/readback with an explicitly approved mailbox and safe test recipient. Other regimes do not yet use this handoff.

`am_hub_fiscal_dispatch.Queue` adds a private SQLite spool of reviewed IVA evidence and PDFs. It waits for an explicit ART timestamp, checks exact approval again at each tick, and reuses the anti-duplicate draft journal on restart. No service is installed or enabled. Before deployment, bind the approval to AM Hub's server-side fiscal ficha and approved obligation IDs, use private managed storage with backup/retention, and complete a read-only portal handshake. The existing `avisos` ZeptoMail SMTP integration is send-only and cannot read or write drafts in the accounting mailbox. For the Zoho Mail API authorize the correct mailbox with `ZohoMail.accounts.READ`, `ZohoMail.folders.READ` and `ZohoMail.messages.READ` for discovery/readback; add `ZohoMail.messages.CREATE` only after explicitly approving draft creation. Zoho's CREATE also allows sending; keep the adapter draft-only and do not reuse SMTP credentials.

Consent checklist ([Zoho OAuth guide](https://www.zoho.com/mail/help/api/using-oauth-2.html)): in the US [Zoho API Console](https://api-console.zoho.com/), an authorized administrator selects/registers the dedicated **Server-based Application** and registers the exact HTTPS callback of the private worker. Once that callback exists, the worker opens Zoho Accounts' consent page using authorization code flow with state, PKCE and offline access. Alan signs in as `alanmoreno@amconsultora.ar`, checks the requested read scopes and clicks **Accept on the Zoho consent screen**. The backend exchanges the code, pins the returned account ID and stores the refresh token in its secret store. Never send client secret, code or token in chat. No app registration, callback deployment or consent change is performed by this PR; request CREATE separately only for an approved draft-only test.

## Un ensayo web aislado, no una prueba de API

Antes de escribir, obtener autorización puntual para guardar **un** borrador en el buzón de Alan, sin destinatario, con asunto de prueba único y un PDF sintético sin datos reales. La sesión web abierta no equivale a un token OAuth. No iniciar el compositor hasta contar con autorización: [Zoho guarda automáticamente los mensajes en composición](https://www.zoho.com/mail/help/using-drafts.html).

Con autorización, buscar primero el asunto exacto en Borradores y Enviados; si aparece un borrador, reabrirlo, no crear otro. Si no aparece nada, componer una vez en el buzón correcto, dejar Para/CC/CCO vacíos, adjuntar el PDF sintético y elegir **Guardar borrador**, nunca Enviar. Reabrir por asunto, confirmar que sigue sin destinatario, comprobar el adjunto con la descarga oficial y buscar el asunto exacto en Enviados. Ante una respuesta incierta, verificar el estado antes de intentar de nuevo. No tocar correos de clientes ni limpiar el borrador sin autorización. El resultado acredita solo la vía web operada con sesión, no el worker desatendido.

El contrato alternativo se prueba con un compositor ficticio que solo puede guardar, buscar y releer. No está conectado a la interfaz real de Zoho. El transporte REST admite POST únicamente para OAuth, [subir adjuntos](https://www.zoho.com/mail/help/api/post-upload-attachments.html) y [guardar mensajes con modo draft](https://www.zoho.com/mail/help/api/post-save-draft-template.html); no admite envío, plantillas ni otras rutas de escritura. El esquema público de guardado no garantiza adjuntos: conservar como condición de activación la relectura íntegra con bytes del PDF en la cuenta autorizada.


### Cotejo REST estricto (ensayos sin credenciales)

La relectura del ID exacto no equivale a autorización de crear otro borrador. El transporte REST coteja ahora destinatario único sin normalización ambigua, remitente, carpeta/asunto, nombres e identificadores únicos, bytes PDF/ICS y HTML íntegro **con la firma Contable actual**. No se acepta texto extra, oculto, imagen/enlace adicional, importe duplicado ni firma faltante. La firma se relee por el endpoint de firma ya documentado. Una respuesta de adjunto con nombre distinto o referencia repetida no permite guardar el borrador; una respuesta de guardado sin ID numérico exacto queda incierta. Solo se permiten las envolturas documentadas de Zoho (meta UTF-8, div del cuerpo completo, span inline con tipografía acotada; no se ignoran IDs/clases ni autocierres no válidos en HTML; si hay CSS por selectores o contenido activo se exigen los bytes exactos), conservando textos, filas y atributos; otro HTML reserializado por el proveedor, firma cambiada o ausencia de respuesta completa queda en revisión manual: no asumimos equivalencia ni reintentamos crear.

Los ensayos simulados abarcan cero/crédito/a pagar para IVA/ARBA/Convenio, sin habilitar los escritores de estas últimas rutas. No validan la forma HTTP real de dichas rutas; las pruebas no usan OAuth real, red, correo de clientes, ni envían o crean un borrador externo. El puente nativo Mac previo conserva su comparación y permisos propios. El antecedente de duplicación del compositor manual entre sesiones permanece pendiente; el diario privado fiscal conserva su claim pre-POST y no reintenta.

### Ensayo de prevención de duplicados entre sesiones (solo fixture)

`am_hub_fiscal_manual_draft_fixture` utiliza el contrato existente `draft_claim` (clave fiscal estable, revisión de contenido inmutable, estado `pending`/`uncertain`/`created`) en un almacén desechable de prueba. No está enlazado al compositor de Streamlit, al worker real ni a una base productiva. La aprobación sintética vence dentro de 15 minutos, vincula una sola ficha IVA/CUIT/período, destinatario único, sender/account, asunto, HTML y hash de los PDF/ICS de un paquete documental ya cotejado; no constituye autorización de correo. Antes de reservar, relee el expediente sintético con el validador documental existente y exige la misma revisión vigente; si el PDF, alcance o destinatario cambió, se detiene. No se aceptan cuentas ni expedientes reales. El mock inventaría por obligación, no representa una API de búsqueda de Zoho.

- Antes de reservar: cotejo completo de Borradores y Enviados para la obligación, nunca solo asunto. Enviados, duplicados, búsqueda parcial o documento distinto detienen y no crean reserva nueva.
- Reserva compartida antes de guardar (transacción existente, independiente de la sesión): una sola sesión gana; después se vuelve a cotejar la carpeta. Si la reserva ya existía, aunque no haya mensajes visibles y hayan transcurrido horas, nunca se vuelve a guardar. La reserva de otra revisión no se reemplaza.
- Tras respuesta incierta, corte o ID inválido: solo una coincidencia única en Borradores, ausencia de Enviados y cotejo exacto de cuenta/remitente/destinatario/asunto/HTML/adjuntos permite asociar el ID por actualización condicional; un ID distinto de uno ya registrado queda en revisión. Carrera de recuperación e ID original idéntico: no segundo POST. No hay envío.

**Dependencias necesarias antes de cualquier conexión real.** El compositor manual actual permite varios impuestos/destinatarios y el guardado depende de `st.session_state`; no se modifica en este ensayo. No hay almacén productivo compartido `draft_claim` verificado. Para el primer piloto se propone un IVA único, cliente/ficha/card vinculados al servidor, destinatario único confirmado, permiso de creación específico y vigente, mismo registro duradero que cualquier futuro worker (clave fiscal estable por ficha/período/ruta). Se precisa revisar esquema/roles/migración/retención y cubrir avisos históricos antes de activar; ninguna reserva debe resetearse por fecha, logout, modificación de PDF ni rollbacks de despliegue. Los avisos combinados requieren una reserva atómica de cada obligación para evitar solapamientos; no habilitarlos usando un hash solo del conjunto. Los posibles borradores/enviados de otro cliente/periodo, destinatarios alternativos o asuntos históricos necesitan inventario real revisado con la cuenta autorizada, paginación completa/alcance, sin suponer que la ausencia por un único filtro prueba ausencia. No se inventa endpoint de consulta: por ahora es un mock de búsqueda y verificación, con un resultado operatorio real pendiente. Una escritura manual simultánea en Zoho no puede ser bloqueada por esta reserva local: el piloto debe controlar ese canal o mantener revisión manual. La prueba PostgreSQL usa exclusivamente el servicio efímero de Calidad, con un esquema único desechable; si no está disponible, se omite expresamente, no se utiliza ningún DSN de producción.
