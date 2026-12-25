# Revisión histórica IVA unificada (sólo lectura local)

Este comando amplía `scripts/fiscal_supervised_intake.py` sin activar ningún flujo de ejecución ni alterar modos ya existentes. Reúne en una operación la proyección archivada de una tarjeta, F2051/acuse existentes, los cuatro exportados de Libro IVA/Mis Comprobantes y los cuatro archivos de deducciones históricas. Se comprueban bytes originales por SHA256 y se usan los lectores estrictos ya revisados. La proyección y los hashes no son una autorización, no prueban autenticidad de emisor ni disponibilidad actual. Nunca toma CUIT o tarjeta de los archivos de origen para asignarlos a un cliente.

## Operación

Desde el checkout revisado (sin mover los documentos al repositorio):

```sh
PYTHONDONTWRITEBYTECODE=1 python -B -m scripts.fiscal_supervised_intake \
  --private-dir /ruta/absoluta/expediente-privado \
  --iva-historical-replay --replay-source-dir /ruta/absoluta/fuentes-privadas < revision-privada.json
```

El JSON de revisión se entrega por stdin (también puede construirse en memoria por un operador autorizado, no necesita persistirse). Sólo la carpeta de expediente contiene el `alcance.json` previamente aprobado y la pareja DDJJ/acuse. La carpeta de fuentes contiene ocho originales. Ambas carpetas tienen permisos `0700`, cada archivo regular `0600` del usuario, sin symlinks/hardlinks. No se crea archivo de resultado, no se permite mezclar modos del CLI. El formato de revisión contiene exclusivamente:

- `format`: `AMHUB-IVA-HISTORICAL-REPLAY-1`; `scope_sha256`: huella del `alcance.json` ya revisado; `period`: AAAA-MM del expediente; `observed_on`: fecha histórica de revisión de las fuentes (AAAA-MM-DD, no anterior a la presentación acreditada, no futura ni período abierto).
- `files`: claves exactas `ventas_libro`, `compras_libro`, `ventas_raw`, `compras_raw`, `source_ret`, `source_perc`, `applied_ret`, `applied_perc`, `ddjj`, `acuse`. Cada una lleva exactamente `name` (basename original local; XLSX/ZIP/CSV/PDF según rol) y `sha256` (64 hex de los bytes revisados). No rutas en nombres, reutilización de archivo o huella entre roles. Un hash tomado al momento sólo prueba integridad posterior a ese punto, no reemplaza la captura autorizada ni una firma de origen. Las fuentes de deducciones no llevan titular en su cuerpo: la vinculación externa al caso sigue siendo requisito.

## Qué significa el resultado

- `file_integrity` y `filed_pair_match`: se comprobó la revisión archivada exacta, el par F2051/acuse y las diez huellas. No son permisos activos.
- `source_comparison`: coincidencia de filas registradas frente a inventario total, alias de receptor no verificados y residual documental por moneda/tipo. Un comprobante B/C con IVA cero no es un comprobante automáticamente excluible. Diferencias de componentes no se corrigen ni se toleran para liquidar.
- `debit_credit_control` y `declared_deduction_control`: comparación numérica de los rubros históricos contra el F2051 efectivamente presentado; coincidencia no prueba computabilidad, cobertura, no doble uso ni deducibilidad actual. Deducciones históricas comparadas por contenido y multiplicidad, no por suma solamente.
- `reported_position_arithmetic`: si el par, acumulados documentales y deducciones concilian, se invoca `calcular_iva` con débito, crédito y montos previos **expresamente declarados** en ese F2051. El saldo libre previo ya neto de usos se conserva como tal: no se inventan bruto ni usos. La aplicación al saldo técnico es aritmética, no pago/compensación acreditados. No se deduce ausencia de ajustes/pagos de la igualdad numérica del rubro neto. La posición histórica está separada de la disponibilidad independiente. Si no hay panel explícito o control exacto, no se produce una posición de cálculo.
- `coverage_holds` y `deduction_comparison.holds`: siguen bloqueadas autorización de origen, computabilidad, saldo disponible/usos anteriores independientes, fuente actual, previa aplicación de percepciones/retenciones y cualquier diferencia de inventario. No se permite inferir que una deducción anterior no se usó por no hallar su clave en estos archivos; un archivo histórico sin pareja y alcance exactos no constituye prueba verificable para un mes nuevo.

El resultado no contiene nombres de cliente, identificadores fiscales, números de comprobante, rutas de archivo, registros ni huellas. Los importes y recuentos agregados pertenecen al expediente privado, no deben publicarse. Todas las acciones son `False`, `calculation=HOLD`; no escribe DB, no consulta portales, no emite, presenta, paga o prepara correo. La vía real de cálculo previo requiere evidencia contemporánea de todos los insumos, identidad, inventario, computabilidad y deducciones/arrastres/uso previo, además del alcance de operación separado.
