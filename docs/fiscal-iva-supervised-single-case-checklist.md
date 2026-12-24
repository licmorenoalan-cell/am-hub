# Primera prueba real supervisada de lectura IVA — una sola tarjeta
**Lista previa a autorización. No ejecutar este procedimiento por aprobación de
despliegue.** Nunca se presenta ni rectifica una DDJJ, emite un VEP, paga,
escribe una tarjeta o crea/edita/envía correo. No se automatiza una sesión real.
La consulta y la descarga efectiva se aprueban por separado.

## Selección y alcance exacto (privado; no publicar)
- [ ] Una sola ficha/cliente ya activo, un único CUIT representado documentado,
  una tarjeta recurrente existente, obligación IVA/MENSUAL/NACIONAL y período
  YYYY-MM específico; una F.2051 original previamente presentada.
- [ ] Confirmar con Alan/operador la autorización expresa para consultar esa
  declaración ya presentada; confirmar por separado si se pueden descargar
  únicamente sus dos PDFs (DDJJ y acuse). No guardar otras declaraciones.
- [ ] Verificar una coincidencia exacta en AM Hub, tarjeta y revisión vigente de
  agenda. Confirmar también histórico; si existen dos coincidencias, suspender,
  no elegir la primera. No buscar por alias ni inventar ID. Usar el contexto
  ya aprobado de AM Hub en lectura o alcance documental existente. El lookup
  #99 exige, además, flag, compromiso de una sola consulta y registro privado
  existente; consume un permiso (escritura del registro). No forma parte de
  esta autorización de solo lectura y no se usa si requiere modificar Secrets,
  configurar un registro o acudir a credenciales ajenas.
- [ ] Si cualquiera de estos datos o el permiso faltan, mantener NO-GO; no
  consultar otro contribuyente, otro período o una sola parte del par.

## Consulta del portal
- [ ] Usar navegador/perfil dedicado ya delegado, titular visible en el portal
  oficial. El operador inicia sesión y resuelve MFA/CAPTCHA directamente;
  sin extracción de cookies, contraseñas ni códigos.
- [ ] Portal IVA → DDJJ presentadas; corroborar titular, período, formulario
  F.2051, número de transacción y secuencia original única; si cambia contexto,
  aparece sesión vencida, captcha o pantalla dudosa, suspender. No abrir
  Nueva DDJJ, Rectificar, VEP, Pago ni carga de información.
- [ ] Comparar resultado y estado de presentación. Si el permiso sólo era de
  consulta, detener aquí; informar el estado observado sin certificar nueva
  descarga. Si se aprobó descargar, obtener sólo el par existente de la misma
  transacción. No crear un acuse si no se encuentra.

## Verificación documental local #98 (sólo si descarga autorizada)
- [ ] Carpeta privada absoluta modo 0700 fuera de Git, propiedad del operador;
  archivos 0600, sin enlaces ni copias a CI. No copiar a chat. Preparar
  `alcance.json` conforme al expediente supervisado con proyección completa
  de coincidencias autorizadas de esa única obligación/ficha, únicamente las
  tarjetas necesarias y revisión exacta. No expandir el inventario.
- [ ] `ddjj.pdf` y `acuse.pdf` separados; verificar que ambos pertenecen al
  mismo CUIT/período/transacción y que la DDJJ dice original.
- [ ] Registrar `consulta-iva.json` local en el formato exacto de #98:
  vista literal `Portal IVA / DDJJ presentadas`, estado `presentada`, CUIT,
  período, referencia, secuencia, observación ISO con zona y ambos SHA-256.
  Ésta es declaración del operador, no prueba criptográfica de conexión.
- [ ] Activar sólo el flag **en el proceso local de revisión**, no Streamlit
  Cloud ni Secrets:
  `AMHUB_FISCAL_IVA_PORTAL_HANDOFF=1 python -m scripts.fiscal_supervised_intake --private-dir /ruta/autorizada --iva-portal-handoff`.
  Presentar observación dentro de 15 minutos. Esperar
  `portal_pair_reviewed`, `document_match`, `totals_correlated: true`.
  No ejecutar si hay discrepancia, permiso vencido o carpeta ajena al
  caso confirmado. Al terminar, se extingue el flag del proceso.
- [ ] Cotejar con el expediente previamente conciliado, si fue autorizado
  expresamente: no sustituir archivos si difieren; verificar la variación
  de los dos pares. Conservar hashes y referencias en expediente privado,
  nunca imprimir datos fiscales en el reporte de aceptación público.

## Resultado y cierre
- [ ] Una constancia de presentación no acredita cálculo completo ni pago.
  VEP, cuenta corriente e imputación quedan no verificados si no hubo
  autorización separada. NO crear VEP nuevo ni repetir presentación.
- [ ] Repetición offline sobre mismos bytes: no produce nueva presentación,
  nuevo VEP, escritura AM Hub ni borrador. Cambiar en *fixture* el hash,
  fecha, identidad, secuencia o referencia: bloquea, no ensayar cambios en
  expediente real.
- [ ] Registrar sólo resultado, hora, responsable y salvedades, sin CUIT,
  referencias ni huellas en el repositorio. Discrepancia = NO-GO. Registrar
  que la automatización real, pago, generación VEP, importación y correo
  siguen deshabilitados. No llamar a Zoho. Si ya existe un aviso o borrador,
  conservarlo; cualquier relectura de correo requiere otro alcance.
- [ ] No extender el permiso a otros contribuyentes o regímenes; una posible
  lectura ARBA, SIFERE o CCMA exige un caso y consentimiento separados.

Fuentes de procedimiento: [fiscal-portal-read-sources.md](fiscal-portal-read-sources.md),
[fiscal-exact-card-link.md](fiscal-exact-card-link.md),
[fiscal-first-client-go-no-go.md](fiscal-first-client-go-no-go.md).
