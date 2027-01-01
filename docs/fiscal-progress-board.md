# Seguimiento fiscal por cliente y período (administración general)

Liquidaciones → Seguimiento fiscal por cliente y período muestra las tarjetas
existentes del inventario compartido PostgreSQL, en transacción de solo lectura.
El período por defecto es el último mes cerrado; otros períodos existentes se
pueden consultar por separado. No crea tarjetas, no cambia estados, no abre
portales, no ejecuta liquidaciones y no presenta ni paga obligaciones.

Solo cuentas activas y visibles para administración general; identidad de ficha
única, CUIT validado internamente (no expuesto), metadatos `fiscal:v1` explícitos,
ruta admitida y referencia única. Los datos faltantes, ambiguos o duplicados se
muestran como bloqueos sin texto libre ni archivos. El vencimiento almacenado
se etiqueta como no validado. Una tarjeta anterior abierta sin tarjeta actual
verificable es un aviso de revisión, no un sucesor ni una liquidación.

## Contrato privado de observaciones V1

La tabla `fiscal_worker_events` conserva sus columnas y operaciones. El nuevo
contrato no interpreta ni migra claves opacas anteriores; solo las claves de
etapa derivadas de una ficha y tarjeta únicas del inventario vigente. La
representación exacta es SHA-256 de los bytes UTF-8 de:

```python
json.dumps(["AMHUB_STAGE_CARD_V1", profile_id, card_id, tax, obligation,
            jurisdiction, period], ensure_ascii=False, separators=(",", ":"))
```

No hay normalización de identificadores, espacios, sustitución por CUIT,
truncado ni conversión implícita de período. `stage_card_key` define el formato;
`am_hub_fiscal_progress.verified_stage_card_key` valida el alcance exacto
contra el inventario privado completo (cliente activo y permitido, ficha
única, tarjeta única y metadatos canónicos, sin alias ni posible duplicado
por datos fiscales incompletos). Esta comprobación no otorga permiso para
consultar, descargar o publicar; el lector futuro debe tener un permiso
independiente para la operación y su vigencia.

El tablero solo consulta los eventos con `source=authorized_reader` y las
claves V1 exactas que derivó en servidor, usando la autorización y bandera
existentes `AMHUB_FISCAL_STATUS_LEDGER=1`. Si está desactivada, no hace ninguna
consulta al registro. Si faltan permisos, tabla o conexión, mantiene No
verificado; no instala nada ni aplica migraciones. Las claves, CUIT, IDs de
ficha/tarjeta, hashes de prueba y documentos no aparecen en pantalla.

Se valida operación read/download, estado admitido, hash de evidencia cuando
corresponde, identificador de evento según serialización ya existente del
publicador y fecha UTC canónica con zona; se rechazan eventos previos al
período, futuros, inconsistentes o con conflictos a igual hora. Los eventos
idénticos son idempotentes. `evidencia_descargada` solo significa evidencia
parcial descargada, no adquisición terminada; `acuse_verificado`,
`vep_verificado`, `pago_verificado` se presentan por separado como observaciones,
no como ejecución nueva ni prueba de saldo actual. Nunca se infiere
preliquidación completa, nueva presentación, creación de VEP ni borrador.
Los eventos de prueba y las claves históricas no vinculadas quedan excluidos.
El resumen de eventos existente, banderas, permisos y publicador se conservan.
No se ha emitido ningún evento nuevo para este contrato en producción.

## Siguiente incremento real, separado

1. Resolver identidad exacta y existencia de la tarjeta del mes cerrado; no
   recrear ni cerrar tarjetas por inferencia, validar recurrencias separadamente.
2. El backend privado debe usar `verified_stage_card_key` con el inventario
   completo y alcance previamente autorizado, y una credencial/permiso vigente.
   Nunca reutilizar una clave después de que cambie la ficha, tarjeta o período.
3. Adquirir fuentes oficiales del período cerrado bajo permisos separados de
   lectura/descarga. Registrar evidencia/fecha de observación y excepciones;
   aplicar el lector de recurrencia, conciliación y preparación ya probado.
4. Publicar únicamente eventos autorizados del alcance, con idempotencia,
   procedencia y sello de revisión; mantener DDJJ/acuse, VEP, pago y borrador
   como pruebas independientes. No inferir estado a partir de la tarjeta.
5. Probar con un contribuyente/periodo y datos reales autorizados antes de
   ampliar. Presentación, pago, credenciales renovables y borrador productivo
   siguen sujetos a sus controles respectivos. Ninguna bandera se activa aquí.

Las pruebas locales usan datos ficticios aislados; no se verificó la base
productiva en esta implementación y no se modifica su esquema.
