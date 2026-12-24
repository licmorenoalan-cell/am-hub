# Fuentes de lectura y primera prueba de portal

| Ruta | Fuente oficial | Alcance inicial |
| --- | --- | --- |
| IVA | [Portal IVA / IVA Simple](https://www.arca.gob.ar/iva/iva-simple/especificaciones-especiales.asp) | DDJJ F.2051 ya presentada y su acuse; no abrir preparación ni guardar cambios. |
| Convenio | [SIFERE Web – Consultas](https://www.ca.gob.ar/preguntas-frecuentes/sistemas/sifere/que-es-el-sistema-sifere) | DDJJ mensual; consultar pago por jurisdicción como evidencia separada. |
| ARBA local | [DDJJ Web IIBB](https://www.arba.gov.ar/archivos/Publicaciones/Instructivo%20Presentacion%20Web%20DDJJ%20IIBB%20Periodicas%20y%20Anuales.pdf) | Período presentado y constancia; la aceptación de un lote es otra evidencia. |
| AGIP local | [e-SICOL con miBA](https://www.agip.gob.ar/tramites/81?categoria=3) | DDJJ presentada de Contribuyente Local; no VEP ni importación de prueba. |
| Autónomos y Monotributo | [CCMA](https://serviciosweb.arca.gob.ar/genericos/guiasPasoPaso/VerGuia.aspx?id=100) | Saldo, componentes e imputaciones por período; constancia y VEP no son acuse ni sustituto de pago. |

Inventario: `BrowserJournal` conserva pausa y reanudación con perfiles de
prueba; `OfflineAcquisition` valida el permiso sintético de cada fuente;
`PortalRead` es el contrato IVA para entregar un expediente, no un conector.
Los verificadores documentales locales pueden conciliar un subconjunto de
PDF por separado. Ninguno reutiliza sesiones reales. [WSAA](https://www.arca.gob.ar/ws/documentacion/wsaa.asp)
requiere autorización de cada servicio de negocio y no habilita estos
portales automáticamente. No inspeccionar ni reutilizar credenciales
de otros flujos ni copiar cookies.

`FixtureBrowserDocuments` implementa lectura/descarga con Chromium y
capturas HTML sintéticas interceptadas sin red. Verifica permiso por tipo
de documento y compara CUIT, período, servicio y referencia en la pantalla
antes de descargar; además valida el alcance dentro del archivo de prueba.
El sobre sintético no es un parser oficial. No enlaza orquestador ni
consume registros reales. El comando de prueba es
`python -m pytest -q tests/test_fiscal_document_browser.py`.

Primera prueba real: elegir una única DDJJ IVA ya presentada y confirmar
titular, período, secuencia, referencia, permiso de consulta y permiso
de descarga por separado. En navegador dedicado, el operador inicia
sesión y resuelve MFA o CAPTCHA directamente; el worker no ingresa
credenciales, lee códigos ni resuelve desafíos. Ante expiración o cambio
de interfaz, parar y pedir reanudación manual. Con la sesión habilitada,
confirmar los selectores y los formatos verdaderos bajo supervisión,
comparar los comprobantes en almacenamiento privado (sin imprimir datos);
si falta identificación o el formato no concilia, no acreditar ni repetir
el trámite. La primera prueba no presenta, genera VEP, paga, escribe AM Hub
ni crea borradores. La integración de Zoho se valida aparte.

## Handoff supervisado de IVA

ARCA documenta [IVA Simple / F.2051 en Portal IVA](https://www.arca.gob.ar/iva/iva-simple/confeccion-declaracion.asp)
y la [consulta de declaraciones presentadas y descarga de comprobantes](https://www.arca.gob.ar/iva/documentos/libro-de-iva-digita-manual-del-usuario.pdf#page=33).
No se verificó en el [catálogo público](https://www.arca.gob.ar/ws/documentacion/catalogo.asp)
una API de consulta y descarga del par F.2051/acuse para este estudio.
El [WS de presentación publicado](https://www.arca.gob.ar/ws/wsddjj/WSPresentaciondeDDJJManualparaelDesarrollador.pdf#page=5)
no documenta esa lectura y no se usa aquí. En [SIFERE Consultas](https://www.ca.gob.ar/preguntas-frecuentes/sistemas/sifere/sifere-web-consultas),
separado de DDJJ, se documenta el acceso por navegador; en [ARBA](https://web.arba.gov.ar/sites/default/files/2023-12/instructivo_iibbddjjweb.pdf#page=124)
y [AGIP](https://www.agip.gob.ar/filemanager/source/Tutoriales/Presentaci%C3%B3n%20e-SICOL%20para%20CPCECBA%20-%20Version%20final%20v2.pdf#page=44)
se documentan reimpresiones por portal. Ninguna de esas tres rutas tiene
descarga automática certificada en AM Hub. Zoho sí documenta [GET de contenido y adjuntos](https://www.zoho.com/mail/help/api/);
el lector supervisado ya probado es independiente y no recibe llamadas de este flujo.

1. Confirmar autorización de consulta y descarga para una única declaración
   existente: titular, período, transacción y secuencia. Revisar el alcance
   local `alcance.json` por la vía existente; no es una credencial de ARCA.
2. En una sesión oficial ya delegada, el operador verifica esos cuatro datos
   en DDJJ presentadas. No usar «Nueva DDJJ», «Rectificar» ni «VEP». Si el
   portal no muestra una coincidencia única y ambos controles de consulta o
   descarga, parar. Si la sesión vence, solo el operador puede reautenticarse.
3. Descargar únicamente el F.2051 y el acuse. Usar carpeta privada fuera del
   repo (0700); colocar `ddjj.pdf` y `acuse.pdf` con permisos 0600. Registrar
   `consulta-iva.json` (0600) con `view` = `Portal IVA / DDJJ presentadas`,
   `status` = `presentada`, `cuit`, `period`, `reference`, `sequence`,
   `observed_at` (ISO con zona), `ddjj_sha256` y `acuse_sha256`.
4. Solo para el proceso local, ejecutar
   `AMHUB_FISCAL_IVA_PORTAL_HANDOFF=1 python -m scripts.fiscal_supervised_intake --private-dir /ruta/privada --iva-portal-handoff`.
   Exige observación de hasta 15 minutos, los bytes exactos de cada PDF, y
   conciliación con el alcance fijado. Apagado por defecto. No guarda, reenvía
   ni retorna datos identificatorios. Presentación documental no equivale a
   pago acreditado. El operador declara qué vio; el verificador no certifica
   que haya accedido en vivo ni la procedencia criptográfica de los PDFs.

### Aceptación supervisada: una sola DDJJ original ya presentada

Elegir un IVA histórico previamente conciliado cuya descarga de ambos
documentos haya sido autorizada. Tener el par archivado disponible para el
cotejo local, sin adjuntarlo a un PR. Si falta la autorización específica,
la identidad delegada visible, la fila única o el botón inequívoco de
descarga, registrar «no verificado» y terminar la prueba.

- Antes de descargar, comparar la fila con el alcance revisado. No usar
  botones de presentación, rectificación, VEP ni pago. No extraer sesión ni
  extender el ensayo a otras filas o titulares.
- Cotejar los archivos recién descargados con el par archivado por CUIT,
  período, transacción y secuencia. Coincidencia byte a byte es útil si el
  portal sirve los mismos archivos; si difieren, documentar la diferencia
  y comprobar ambos pares localmente, sin reemplazar los respaldos.
- Ejecutar el comando anterior. Aceptar solo `portal_pair_reviewed` +
  `document_match` + `totals_correlated: true`, con pago/VEP no verificados
  y borrador no autorizado. En cuanto al repositorio, registrar solo el
  resultado y los pasos, no la observación, PDFs, identificadores ni huellas.

**Enlace posterior, no parte de esta prueba.** Cuando la consulta de tarjeta
restringida del PR #99 esté disponible y expresamente habilitada, confirmar el mismo
CUIT, régimen, período y obligación y comparar el ID/revisión única con
el alcance revisado. Una respuesta no única o revisión distinta bloquea la
vinculación. #99 no produce `alcance.json`, no otorga autorización de
despacho y no habilita este modo local. Para un aviso posterior, primero
reconciliar evidencia de un aviso previo contra la misma obligación: si ya
fue enviado, no crear otro; si hay un ID exacto de borrador autorizado para
lectura, verificar solamente ese ID, destinatario, HTML y adjuntos con el
lector existente. Estado desconocido o dudoso bloquea cualquier POST.
Este ensayo no consulta Zoho, no crea ni modifica borradores y no envía.

### Cotejo histórico de Convenio con #99 (sin portal)

Para el expediente CM03 de noviembre de 2026 ya conciliado, usar el CUIT
de la sociedad que figura en el acuse archivado; no el de su representante.
Mantener en la carpeta privada el identificador de la transacción y los dos
documentos. Esta comprobación no usa el comando de IVA ni vuelve a descargar
o presentar el CM03.

1. Confirmar primero que la conexión existente de AM Hub tiene los permisos
   mínimos detallados en la [guía de vinculación](fiscal-exact-card-link.md).
   Si no se puede comprobar, suspender. No agregar roles, permisos o secretos.
2. Solo tras aprobación explícita, y si existe una vía ya autorizada para
   el registro restringido de permisos de operador, preparar una consulta
   única según la guía de vinculación. `AMHUB_FISCAL_CARD_LINK` no basta:
   `AMHUB_FISCAL_CARD_READ_COMMITMENT` vincula operador, CUIT, impuesto,
   obligación, jurisdicción, período, nonce y ventana máxima de 15 minutos.
   Exige sesión administrativa activa, login fresco, permiso emitido y
   consumido una vez antes de leer. Si no hay registro existente o una vía
   aislada autorizada para el compromiso, mantener OFF: no agregar permisos,
   SQL, roles, Secrets ni utilizar la conexión general como sustituto.
3. En **Liquidaciones → Vincular tarjeta fiscal existente**, ingresar el CUIT
   de la sociedad, «Convenio Multilateral (CM03)», `2026-11` y `CM03`, usando
   únicamente el permiso exacto independiente. Solo `unica` o `historica`
   con ID y revisión permiten cotejo documental. Guardar únicamente
   resultado/ID/revisión en el expediente privado. Ante `sin_coincidencia`
   o `ambigua`, detener; no probar alias, otro CUIT ni crear una tarjeta.
   El permiso se consume incluso si la consulta falla; no reintentar con el
   mismo permiso ni emitir otro sin consentimiento.

No hay valores de cliente, período o PIN que editar en Secrets para cada
consulta. La expiración y el consumo cierran el acceso de un solo uso.
No habilitar el exportador anterior, el programador o un flag de producción
como parte de este cotejo. Si no se puede verificar la configuración acotada
sin acceder a Secrets, mantener OFF y conservar el cotejo offline. Ver
[fiscal-exact-card-link.md](fiscal-exact-card-link.md) como guía vigente.
