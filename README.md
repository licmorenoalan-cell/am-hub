# AM Hub: preview privado de conexión

Aplicación independiente de AM Hub/Pocket/piloto editorial. Rama huérfana
`preview-mail-connection`: no contiene código productivo, datos ni configuración
heredada. Entrada `connection_preview.py`; Python 3.11; Streamlit 1.40.2.

Sólo usa TLS/AUTH/NOOP/QUIT a smtp.zeptomail.com:465. No tiene operaciones de
entrega, destinatarios, base de datos, colas ni importaciones de AM Hub. Reutiliza
el contrato de `check_connection` de la rama local 8cbd14e en un módulo reducido
sin `send_zoho`. No copia secretos de esa aplicación.

## Activación privada

Community Cloud admite una app privada. Antes de configurar credenciales,
Settings > Sharing debe mostrar Only specific people can view this app.
No invitar nuevos viewers. Los administradores con push al repo pueden gestionar
la aplicación: su privacidad no equivale a una cuenta personal nueva.

El propietario ingresa directamente en Settings > Secrets de ESTA app:

```toml
[connection_preview]
private_preview_ready = true
smtp_user = "VALOR SMTP DEL AGENTE AM-HUB"
smtp_password = "VALOR SMTP DEL AGENTE AM-HUB"
```

Estos textos son marcadores, no credenciales. No pegarlos en el chat/repo.
No leer ni copiar los Secrets de apps existentes. No usar Zoho Mail ordinario.
No habilitar el indicador hasta verificar privacidad. Los secretos nunca se
muestran en pantalla y no se escriben en logs por el código de la aplicación.
Después de guardarlos, abrir el preview y pulsar Comprobar conexión sin enviar.
El arranque y refresh no autentican automáticamente.

Autenticación exitosa no acredita autorización del remitente ni entrega.
Una conexión fallida puede reflejar red/puerto bloqueado del hosting; no rebajar
TLS ni cambiar proveedor. No repetir ninguna entrega previa incierta.

## Pruebas

`python -m pytest -q test_connection_preview.py`: 7 aprobadas con transporte
capturado y AppTest de la entrada exacta. Incluye sin configuración, marcador
inactivo, credencial faltante, certificado verificado, AUTH/NOOP sin envío,
error saneado y refresh sin conexión adicional. Un primer test comparaba la
representación interna de AppTest (incluye fixtures); se corrigió para revisar
los elementos realmente renderizados. No hubo secretos reales.

No se ha comprobado autenticación real: todavía no se cargaron credenciales.
No se modifica main ni se publica el botón de resumen en producción.
