# Única prueba privada; ejecución exclusiva del root

Entrada: https://am-mail-conexion-prueba.streamlit.app/
Repo am-hub, rama preview-mail-connection; no main/PR50 ni piloto editorial.

La credencial existente no fue leída ni modificada. La app la consume sólo al
pulsar confirmar. Sin envíos de arranque ni reintentos automáticos.

La aprobación original corresponde al fragmento HTML con SHA256
5513b64e96b30d1d4d97499e0fe9ff0ba4bee75c98299c553ef877bbe1ce055f.
Se copió exactamente desde docs/REVIEW_DIGEST_PREVIEW.json verificando que es
el cuerpo de docs/REVIEW_DIGEST_PREVIEW.html; este último contiene además un
wrapper doctype/meta/title para previsualización, no presente en el runner.
Remitente, destino y asunto son constantes, sin campos editables ni cc/bcc.

## Esquema único: reservar → confirmar una vez → reconciliar

1. Root abre preview privado y verifica vista previa. Copia únicamente la
   Instancia (48 caracteres hex no secretos). No abre Secrets.
2. Root lee en GitHub `mail-trial-control:trial.json` y su blob SHA por el conector
   autorizado. Sólo si state=pending y trial/body_sha256 coinciden, actualiza
   ese MISMO archivo con compare-and-set usando el blob SHA, a:
   {trial: "review-digest-20261210-once", state: "reserved", instance: <Instancia>,
    body_sha256: <hash anterior>, expires_at: <UTC ISO8601 ahora + 10 minutos>}.
   Es reserva durable ANTES del transporte, no constancia de envío. No modificar
   preview-mail-connection al reservar: eso reiniciaría el proceso.
3. Root refresca la pantalla, verifica misma Instancia y reserva, marca confirmación
   exacta y pulsa «Enviar una única prueba interna» UNA vez.
4. Comprueba resultado y proveedor/bandeja. ID fijo:
   <review-digest-20261210-once@amconsultora.ar>.
   Aceptado SMTP no equivale a entregado. Nunca volver state a pending ni cambiar
   instance después de reservar, incluso si no se ve resultado, venció o reinició.

No realizar paso 2 si ya hay reserva: queda bloqueado y se revisa evidencia.
Si hubo reinicio, la instancia cambia: reserva vieja no habilita el nuevo proceso.
La memoria sólo serializa/consume en el proceso vinculado; GitHub conserva la
reserva. Así un disco efímero no habilita reenvío al reiniciar. El acceso previo
al repo se usa sólo por el root: app realiza lectura pública fija del marcador,
no tiene token GitHub ni crea permisos. No registra cuerpo ni credencial.
Un operador con escritura puede cambiar cualquier código/registro: no debe
rearmar el marcador. No se promete entrega exactamente una vez ni disponibilidad
si el proceso cae; se prioriza perder el intento antes que duplicarlo.

Estado entregado: pending, sin intento ni SMTP ejecutado por este agente.
Pruebas: 17 aprobadas, transporte ficticio; AppTest de entrada completa bloqueada,
render confirmado con transporte capturado, carreras, resultado incierto,
reinicio, vencimiento, contenido/versiones ajenos y falta de credencial.
