# Importación fiscal: límites de cada ruta

Con `AMHUB_FISCAL_ROUTE_READINESS_PREVIEW=1`, en
**Liquidaciones → Piloto fiscal → Comparar cobertura fiscal por obligación**,
los siete regímenes muestran el vencimiento exacto del catálogo para cada
período ficticio, la fuente documental, el instrumento de pago por separado
y el bloqueo de la operación definitiva. Cuando falta la fecha oficial o
hay más de una fila aplicable, ese régimen no ensaya entrega. Los cinco
archivos generados en memoria muestran extensión, tamaño y huella; no se
guardan ni se suben. El botón descarga solo la matriz sintética JSON.
Se distinguen DDJJ/acuse, constancia de cuota o anticipo y pago imputado.
El buzón ficticio y sus VEP simulados no prueban que el organismo emita un
VEP para toda ruta, en particular ARBA o AGIP.

Por defecto se conserva la comparación de cobertura anterior: no
aparecen el detalle de documentos ni la descarga de la matriz nueva.

La reconciliación local de períodos no espera a que alguien cierre el mes
previo. Con alcance, serie y período explícitos y una única fecha oficial,
propone una ocurrencia nueva por cuenta/régimen/jurisdicción/período. Una
recategorización no cuenta como cuota mensual. Si el período ya existe,
incluso como tarjeta cerrada o ad hoc, no lo recrea. El diario aislado
deduplica las corridas y una diferencia de fecha o expediente exige
revisión. La nueva tarjeta empieza sin acuse, VEP, QR, borrador, envío,
pago ni checklist heredado. Enviar un QR del período anterior no prueba
imputación ni modifica ese período. No está conectado a Tareas de producción.

La vista previa se abre en **Liquidaciones → Piloto fiscal · simulación →
Simular próxima cuota y seguimiento de VEP** solo con
`AMHUB_FISCAL_PERIOD_PREVIEW=1` y rol de administración general. Por
defecto no aparece, y los flujos manuales quedan intactos. Simula una
segunda corrida contra su propio diario temporal; el inventario de
producción no se lee ni se escribe. Los escenarios muestran Banelco
sin QR y ARCA QR con y sin la imagen oficial verificada. Si el PDF
del volante no trae el QR, el seguimiento exige recuperar el del
mismo VEP en el detalle oficial; no solicita otra emisión. Las
fechas de vencimiento legal y expiración se muestran por separado:
una expiración posterior no modifica el vencimiento fiscal. Una
entrega solo se considera lista para revisión ficticia, nunca
correo enviado o pago acreditado. [Guía ARCA de detalle del VEP y QR](https://www.arca.gob.ar/guias/paso-a-paso/pagar-vep-cuenta-dni.pdf#page=2).

Para fechas nuevas, usar el período fiscal, régimen y terminación exactos:
[Agenda ARCA](https://arca.gob.ar/vencimientos/),
[SIFERE 2027, RG CA 14/2026](https://www.ca.gob.ar/resoluciones/resoluciones/gr/2026/2026-14.pdf#page=3),
[ARBA locales](https://web.arba.gov.ar/vencimientos-contribuyentes-locales)
y [agenda AGIP](https://imagenes.agip.gob.ar/vencimientos/ingresos-brutos).
El calendario no se amplía por inferencia mensual. Para cuotas y anticipos,
[CCMA](https://monotributo.arca.gob.ar/Public/Ayuda/Sitio/Pagos.aspx) y
[Cuentas Tributarias](https://www.arca.gob.ar/gananciasYBienes/ganancias/personas-humanas-sucesiones-indivisas/declaracion-jurada/determinativa/anticipos.asp)
son fuentes distintas de un acuse de DDJJ.

| Ruta | Insumo listo offline | Portal | Presentación | Borrador |
| --- | --- | --- | --- | --- |
| IVA F.2051 | CSV de apertura tipo 3 y retenciones comunes, subconjuntos sintéticos; no son F.2051 final | Portal IVA según RG 5705; ninguna carga hecha | Un par histórico DDJJ + acuse conciliado en la Mac; el flujo nuevo usa acuses ficticios | Simulación integrada; prueba API puntual de Zoho separada, no circuito desatendido |
| CM03 | XML de actividades, art. 2 sin ajustes, por jurisdicción, con control de base/alícuota; sin deducciones | SIFERE documenta importación; ninguna carga hecha | Dos DDJJ históricas con transacción y totales cotejados; no se verificó un nuevo acuse oficial | Solo ficticio, no conectado a producción |
| IIBB ARBA | ZIP/TXT mensual local: dos lotes sintéticos independientes, altas de retenciones (51) y percepciones (53); ver detalle abajo | DDJJ Web documentado; aceptación del ZIP no verificada | Un R-606M histórico y su acuse conciliados | Solo ficticio, no conectado a producción |
| IIBB AGIP | No generado: guía histórica e-SICOL, sin layout actual cotejado para DDJJ local | e-SICOL; ruta operativa documentada abajo, no probada | Sin par real validado | Solo ficticio, no conectado a producción |

Fuentes: [especificación de importaciones F.2051](https://www.arca.gob.ar/iva/documentos/F2051-IVA-especificacion-de-importaciones.pdf), [apertura IVA](https://www.arca.gob.ar/iva/documentos/LID-Ajustes-y-otros-conceptos-para-generar-la-DJ.pdf), [XML COMARB](https://www.ca.gob.ar/descargas/faqs/sifere/importacion_xml_sifereweb.pdf), [diseños de registro ARBA](https://web.arba.gov.ar/ingresos-brutos) y [AGIP e-SICOL](https://www.agip.gob.ar/tramites/81?categoria=3).

El ensayo `python -m scripts.fiscal_intake_smoke --work-dir <directorio-privado> --load-layouts` genera los cinco insumos, compara bytes y separa archivo, destino, portal, acuse, pago y borrador. Los tests cotejan el hash de destino junto con CUIT ficticio, período, impuesto, régimen y jurisdicción; un acuse posterior debe concordar con un control independiente de saldo/crédito y secuencia. En CM03 se usa redondeo a centavos por línea, mitad hacia arriba, **solo como control de la fixture**, no como regla tributaria universal ni saldo final.

Siguiente bloqueo para aceptar una importación real: cotejar un archivo del subconjunto exacto con su expediente del mismo titular/período y una evidencia autorizada de aceptación del portal. El acuse de una DDJJ histórica no demuestra que se haya usado ni aceptado el archivo de importación. Mantener apagado el flujo productivo hasta ese contraste.

## ARBA local mensual: deducciones R/P

- [Diseño ARBA](https://www.arba.gov.ar/archivos/Publicaciones/DISENIODEREGISTROiibbddjjweb.pdf) y [procedimiento de descarga y carga](https://www.arba.gov.ar/archivos/Publicaciones/ProcedimientoparadescargarlasdeduccionesimportarlasysubirelloteenlaDDJJdeIIBB.pdf). El TXT R contiene agente, fecha, sucursal, emisión, importe y operación; P incorpora tipo y letra antes de la sucursal. Importe de 14 posiciones con coma decimal y signo inicial para notas de crédito. El TXT se empaqueta solo, con nombre de lote; el MD5 del ZIP se usa para la nomenclatura de intercambio, no como prueba de aceptación.
- El piloto valida identidad 902/local/mensual, mes de imputación, duplicados intra-lote, importe y signo, y reconcilia cantidad/neto contra control independiente. Cuando la fuente no permite establecer base y alícuota, no se infieren: se escala. Redondeo a centavos mitad hacia arriba usado solo como control de consistencia. Se excluyen bajas/modificaciones, operaciones de otro período, otros tipos de deducción y pagos. La acreditación de pagos o anticipos requiere evidencia propia; no se descuenta en estos lotes.
- Revisión manual autorizada futura: descarga de Deducciones para importar del contribuyente y período exactos → separar CP y CR y conciliar cada grilla antes de cargar → DDJJ Web, DJ Anticipo, Deducciones, Carga por lote. Conservar nombre y huella del ZIP original, categoría, contribuyente/período y control de cantidad/importe; cotejar el resultado del procesamiento del mismo lote y grilla posterior. No reintentar si no se conoce el resultado. El acuse de DDJJ se archiva por separado. Búsqueda por nombre en archivos locales autorizados: no se encontró un par lote/respuesta de aceptación; ni hash de la herramienta oficial ni aceptación en portal fueron cotejados.
- En **Liquidaciones → Piloto fiscal → Verificar aceptación de lote ARBA (prueba)**, la recepción simulada exige el destino, ZIP/huella, tipo R/P, cantidad, importe neto, ausencia de rechazos y resultado inequívoco. Estos datos forman el contrato de evidencia interno: no suponen que ARBA emita un comprobante con todos esos campos; la huella la puede calcular el operador sobre el ZIP y debe ligar la respuesta visible al mismo lote. Un acuse de DDJJ no satisface ese control, ni un lote aceptado prueba presentación, pago o borrador.

## AGIP local general: e-SICOL

La [guía histórica de e-SICOL](https://www.agip.gob.ar/filemanager/source/Tutoriales/Presentaci%C3%B3n%20e-SICOL%20para%20CPCECBA%20-%20Version%20final%20v2.pdf#page=47) describe formatos y carga separada según deducción. No se verificó su vigencia para el período operativo ni un ejemplo aceptado actual. El [diseño e-ARCIBA](https://www.agip.gob.ar/filemanager/source/Agentes/RPnuevo.PDF) corresponde a agentes y no sirve para la DDJJ local del contribuyente. Sin generador ni API atribuida.

La [página vigente para locales](https://www.agip.gob.ar/tramites/81?categoria=3) confirma acceso con miBA y servicio e-Sicol. La muestra histórica de percepciones presenta 65 posiciones y permite editar los rangos; no es evidencia del diseño seleccionado en otra cuenta o del formato actual de retenciones. Para habilitar un generador, contrastar copia de la configuración de importación visible para ese tipo y régimen (campos, rangos, representación monetaria, codificación y política de reemplazo) y un archivo histórico con resultado y totales conciliados. Ninguna sesión fiscal se abrió para la verificación documental.

En una sesión autorizada, entrar por el [trámite e-SICOL](https://www.agip.gob.ar/tramites/81?categoria=3), cotejar titular/régimen/anticipo y conservar la grilla o descarga disponible antes de editar. Abrir Deducciones → Percepciones o Retenciones y obtener el formato ofrecido por el portal o confirmarlo con su mesa de ayuda. La guía advierte que al guardar una importación se pueden reemplazar filas manuales: hacer respaldo antes de probar. Conservar resultado individual del lote, conciliación contra grilla y una vista/PDF del borrador si está disponible; el acuse final solo acredita presentación. Antes de automatizar, hace falta especificación aplicable y un archivo con aceptación inequívoca del mismo tipo/titular/período.
