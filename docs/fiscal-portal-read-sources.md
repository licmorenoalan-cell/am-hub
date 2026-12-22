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
