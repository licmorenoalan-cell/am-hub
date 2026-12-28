# IVA: revisión privada del ciclo documental

`am_hub_fiscal_iva_documentary_lifecycle.review_documentary_lifecycle` es un
puente offline, sin integración operativa ni autorización. Mantiene separados:

* Captura contemporánea de período cerrado, registro de alcance, plan y política.
  Si el operador informó que no está presentada y no hay un archivo contradictorio,
  vuelve a ejecutar el validador técnico tipificado con sus datos originales.
  Sus candidatos de débito y crédito no son una DDJJ ni un saldo exigible.
* Si el operador informó que está presentada, no sigue leyendo las fuentes de
  liquidación. Requiere un archivo separado, anclado al mismo alcance, con F2051
  y acuse y, si existen, VEP y comprobante de pago nativos. Los documentos del
  par se cotejan independientemente de los documentos opcionales; una discrepancia
  de estos no borra el indicio documental de una presentación previa.
* Un archivo EML positivo, opcional, con revisión de carpeta separada, puede
  indicar que el mismo PDF F2051 apareció en un borrador o copia archivada como
  enviada. Se cotejan destinatario/remitente declarados, fecha, identidad del
  mensaje, hashes exactos de adjuntos PDF y ausencia de duplicados. Los otros
  PDFs se cuentan, no se atribuyen. No se valida contenido, destinatario vigente,
  origen de la carpeta, entrega, ni inventario completo del buzón. Un EML ausente
  jamás prueba que no se envió el aviso. El resultado no habilita recrearlo.
* Una observación contradictoria, alcance/pin incorrecto, fuente incompleta,
  evidencia reutilizada o modificación durante la lectura se retiene. El
  VEP generado no demuestra pago; un recibo de otro VEP no paga el VEP archivado.
  Un saldo declarado cero tampoco prueba que la cuenta corriente actual sea cero.

El manifiesto JSON `AMHUB-IVA-DOCUMENTARY-LIFECYCLE-1` contiene exactamente
`format`, `capture_sha256`, `scope_sha256`, `technical_sha256`, `archive`.
Para preparación, `archive=null` y se pasan los bytes originales de pedido
técnico y recurrencia. Para revisión histórica, `technical_sha256=null` y
`archive` contiene `scope_sha256`, `reference`, `observed_on`, `files`, `mail`.
Cada documento lleva nombre local y SHA-256; los roles son ddjj/acuse y, opcional,
payment/vep. Si `mail` no es nulo, el operador aporta `folder` (drafts/sent),
`sender`, `recipient`, `file` (EML) y `folder_review` (evidencia separada),
con las mismas referencias de archivo exactas. La evidencia privada no se sube
al repositorio ni se guarda en esta función. Se devuelve un diagnóstico sin
CUIT, referencia, direcciones ni bytes originales. No se lee el correo por
red ni se generan mensajes, calendario, VEP, presentación o alta/cierre de
tarjeta.

La revisión de aviso vigente sigue siendo independiente y requiere los
controles existentes de SCT, saldo, destinatario y buzón; los datos de este
ciclo no sustituyen esos controles. Toda salida permanece HOLD, incluyendo
la documentación positiva, y ninguna acción externa está habilitada.
