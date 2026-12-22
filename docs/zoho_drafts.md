# Zoho draft-only integration

AM Hub Liquidaciones > Preparar aviso de pago accepts PDFs, requires review, and exposes `Guardar borrador en Zoho (no enviar)` only with deployment secrets configured.

Configure a `[zoho_drafts]` block in Streamlit secrets (never Git) with `client_id`, `client_secret`, `refresh_token`, `account_id`, and `from_address`. Region currently restricted to Zoho US (`accounts.zoho.com`, `mail.zoho.com`). OAuth scopes used: `ZohoMail.messages.CREATE` and `ZohoMail.accounts.READ` for own-account discovery. Zoho CREATE also permits sending; the adapter intentionally has no send action and always sets `mode=draft`.

PDFs transfer only after the user checks review and clicks the explicit button. No task state is changed. Draft creation uses uploaded attachment references. A network timeout is ambiguous; the adapter never retries POST automatically and the UI blocks another attempt for the same reviewed data in that session. Reloading/opening another session can still duplicate a draft: inspect Zoho Borradores before retrying.

Verification: local unit suite; one synthetic PDF and test notice to own AM Consultora address was saved via API and observed in Zoho Borradores as an editable draft with attachment. No message was sent. Production hosting UI validation is recorded separately from this API check.

Fallback: .eml export is not a Zoho draft import guarantee. Copy text and attach original PDFs manually if integration unavailable. Calendar URL and ICS are explicit downloads/links, not automatic event creation.

## IVA worker handoff (not enabled in production)

`am_hub_fiscal_draft_pipeline.run` takes an explicitly approved profile/CUIT/period/mailbox/recipient and reviewed evidence for an already accepted IVA filing. It requires the accepted transaction, final balance, deadline and hashes of the exact DDJJ and receipt PDFs. A positive balance also requires independently verified unpaid status on the processing date and an existing, matching VEP with unambiguous future expiry. It does not calculate a tax return, file it, issue a VEP or infer that a payment is due.

The private SQLite journal persists the claim before making network calls. Retry reads by known ID and never automatically creates a second draft after an ambiguous response. For a historical case, use a confirmed existing ID for readback; inspect Drafts and Sent before approving any new creation. A missing ID is unresolved, not proof of absence. The real Zoho readback requires account access plus `ZohoMail.folders.READ` and `ZohoMail.messages.READ`; it checks Drafts membership, sender, recipient, subject, visible body and attachment filenames. Byte-level validation happens on reviewed source PDFs before upload; readback does not check attachment bytes. No live worker is wired. The admin **Liquidaciones → Piloto fiscal → Ensayar entrega de IVA a borrador** uses only a local fake mailbox; separate tests exercise the actual Zoho HTTP adapter with mocked responses.

Production gates still open: authoritative ingestion and balance calculation, authorized official filing/status channel, secure per-client artifact storage, scheduling approved scopes, and live Zoho read/write/readback with an explicitly approved mailbox and safe test recipient. Other regimes do not yet use this handoff.
