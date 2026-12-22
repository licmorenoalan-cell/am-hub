# Importación fiscal: límites de cada ruta

| Ruta | Insumo listo offline | Portal | Presentación | Borrador |
| --- | --- | --- | --- | --- |
| IVA F.2051 | CSV de apertura tipo 3 y retenciones comunes, subconjuntos sintéticos; no son F.2051 final | Portal IVA según RG 5705; ninguna carga hecha | Un par histórico DDJJ + acuse conciliado en la Mac; el flujo nuevo usa acuses ficticios | Flujo probado localmente; Zoho en vivo pendiente de identidad y permisos |
| CM03 | XML de actividades, art. 2 sin ajustes, por jurisdicción, con control de base/alícuota; sin deducciones | SIFERE documenta importación; ninguna carga hecha | Dos DDJJ históricas con transacción y totales cotejados; no se verificó un nuevo acuse oficial | No integrado para CM03 |
| IIBB ARBA | No generado: ARBA publica lotes de deducciones y diseño actualizado; falta implementar el subconjunto y validar ancho, tipo y control del lote | DDJJ Web; no probado | Un R-606M histórico y su acuse conciliados | No integrado |
| IIBB AGIP | No generado: falta cotejar un diseño oficial aplicable y un ejemplo del mismo régimen | e-SICOL; no probado | Sin par real validado | No integrado |

Fuentes: [especificación de importaciones F.2051](https://www.arca.gob.ar/iva/documentos/F2051-IVA-especificacion-de-importaciones.pdf), [apertura IVA](https://www.arca.gob.ar/iva/documentos/LID-Ajustes-y-otros-conceptos-para-generar-la-DJ.pdf), [XML COMARB](https://www.ca.gob.ar/descargas/faqs/sifere/importacion_xml_sifereweb.pdf), [diseños de registro ARBA](https://web.arba.gov.ar/ingresos-brutos) y [AGIP e-SICOL](https://www.agip.gob.ar/tramites/81?categoria=3).

El ensayo `python -m scripts.fiscal_intake_smoke --work-dir <directorio-privado> --load-layouts` genera los tres insumos, compara bytes y separa archivo, destino, portal, acuse, pago y borrador. Los tests cotejan el hash de destino junto con CUIT ficticio, período, impuesto, régimen y jurisdicción; un acuse posterior debe concordar con un control independiente de saldo/crédito y secuencia. En CM03 se usa redondeo a centavos por línea, mitad hacia arriba, **solo como control de la fixture**, no como regla tributaria universal ni saldo final.

Siguiente bloqueo para aceptar una importación real: cotejar un archivo del subconjunto exacto con su expediente del mismo titular/período y una evidencia autorizada de aceptación del portal. El acuse de una DDJJ histórica no demuestra que se haya usado ni aceptado el archivo de importación. Mantener apagado el flujo productivo hasta ese contraste.
