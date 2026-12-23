# Circuito fiscal: revisión integrada con operación apagada

Base: `2c48fc0` (#91). Esta rama no activa banderas, agenda, credenciales,
portales ni envíos. No incluye el PDF editorial ni otros cambios de producto.

| Tramo | Funciona | Límite |
|---|---|---|
| Alcance individual (#90/#91) | Admin resuelve una tarjeta IVA exacta por cuenta y período; el PIN fija la tarjeta y la revisión obliga a reconfirmar cambios. | En producción falta configuración individual por el operador y cotejo de la descarga. No es una autorización vigente de despacho. |
| IVA archivado (2e73487) | Panel local por loopback: concilia F.2051/acuse y arma ZIP privado con fuentes exactas y manifest. Para saldo a favor agrega una vista interna sin destinatario. | Para saldo a pagar bloquea la vista hasta acreditar VEP/pago por separado. No consulta portales, historial de correo o destinatario real. |
| CCMA archivado (26c44ae) | Une tarjeta, observación transcripta, componentes, PDF y QR del mismo volante; distingue vencimiento, expiración y pago. | Es una función local de revisión, no un lector ARCA ni un selector de archivos en portal. No prueba autenticidad de la observación. |
| Lote (c602904 y dependencias) | Piloto UI, versión congelada, bloqueo de duplicados y correcciones; solo casos ficticios. | No consume automáticamente archivos reales ni crea avales válidos de producción. |
| Despacho (6717d79 y control SQLite) | Claim transaccional con lectura fresca de tarjeta/aprobación en base aislada de prueba. | Faltan el contrato y los permisos mínimos sobre servidor real. El worker portátil en producción no se configura con estas tablas de fixture. |
| Zoho (a01da10 y dependencias) | Comparación estricta posterior al guardado; comprobar ID, buzón, destinatario, enlaces y huellas. Se verificó por separado un borrador ficticio del buzón propio con un binario supervisado. | En esta rama la combinación con la cola es de prueba. La constancia local no es una autorización reutilizable ni permite reemitir. El ejecutable instalado no se reemplaza. |

## Orden mínimo de aceptación real

1. **IVA saldo a favor.** El operador del host configura solo exportación
   admin para la cuenta y el período acordados, y luego el PIN de tarjeta única.
   Descargar solo el alcance exacto y releer en la Mac el F.2051 y el
   acuse archivados. Cotejar misma secuencia, transacción y saldos de la
   DDJJ. No generar VEP. Hay evidencia de un aviso previo: no crear otro.
2. **IVA a pagar.** Sobre otro caso ya presentado y autorizado: cotejar
   titular, período, secuencia, transacción, DDJJ y acuse. Revisar aparte
   importe final, VEP ya emitido y su expiración, observación vigente de
   pago/imputación y existencia de aviso. Si falta uno, detener; no
   presentar, reemitir o generar un borrador para forzar un resultado.
3. **CCMA.** Autorizar una tarjeta, CUIT, régimen y período en sesión
   delegada. Leer cargo, componentes, saldo e imputación. Recuperar solo
   el VEP existente y su QR oficial si corresponde. Conservar comprobante
   externo y acreditación CCMA como evidencias distintas. No reemitir por
   falta de PDF/QR, ni tratar deuda histórica como cuota corriente.
4. **Convenio/local.** Un caso por organismo ya presentado, exacto por
   secuencia e identificador. SIFERE: CM03, detalle de jurisdicciones y su
   propio acuse. ARBA/AGIP: declaración y acuse del mismo identificador;
   en AGIP acreditar secuencia vigente por separado cuando no conste.
   Un archivo importable no acredita que el portal lo aceptó ni que
   presentó la declaración. Conciliar saldo, VEP y pago por separado.
5. **Despacho y reconciliación.** Solo tras las lecturas anteriores,
   autorizar el adaptador transaccional de mínimo privilegio para
   consultar la tarjeta y la aprobación exactas, revocables y vigentes.
   Usar una orden supervisada concreta que no pueda duplicar un aviso.
   Habilitar escritor solo con autorización separada de destinatario y
   adjuntos; ante resultado incierto, conciliar por ID sin segundo POST.
   Nunca habilitar envío o pago con la autorización de revisar un borrador.

Los casos reales son controles documentales/de lectura; no prueban que
esté activa la automatización ni autorizan el siguiente caso. Dejar fiscal
OFF y no aplicar los esquemas de prueba.

## Ensayo integrado de IIBB

Con `AMHUB_FISCAL_IIBB_CHAIN_PREVIEW=1` en local: **Liquidaciones →
Piloto fiscal → Comparar cobertura fiscal por obligación → Ensayar circuito
IIBB completo**. Conecta tarjeta ficticia, insumo validado, control
aritmético, acuse independiente, documento del VEP existente y cola de
borrador con reapertura idempotente. En CM03 el ensayo usa dos jurisdicciones,
un XML por destino y el subconjunto de actividades de art. 2. Contrasta
alícuotas suministradas, suma de coeficientes, facturación común, suma de bases
y saldos por jurisdicción con un único acuse ficticio que identifica el conjunto.
No compensa crédito de una jurisdicción contra deuda de otra: si coexisten o
hay más de una jurisdicción con saldo a pagar, no prepara un borrador de una
sola fila. No determina tasas ni valida una presentación real.
ARBA usa un lote de percepciones ficticio,
cuya aceptación no prueba que la DDJJ se presentó. El nombre impreso
R-606M se comprueba antes de alinearlo al identificador interno ARBA-DDJJ.

**AGIP local:** la [ficha oficial de e-SICOL](https://www.agip.gob.ar/grandes-contribuyentes/aplicativos/aplicativo-esicol)
indica acceso por miBA. El [instructivo enlazado por AGIP](https://www.agip.gob.ar/filemanager/source/Grandes%20contribuyentes/Instructivo%20e-SICOL.pdf#page=15)
distingue el F.5220 del Ticket de Presentación y describe ambos como
constancia de una declaración presentada. El ensayo contrasta únicamente el
patrón histórico del ticket (CUIT, período y transacción). Un ticket que coincide
no identifica por sí solo la secuencia; uno ausente o distinto queda en revisión.
Sin un par oficial correlacionado con secuencia y saldo verificables no se
acredita presentación ni se prepara aviso. No se verificó un layout vigente
de carga integral, aceptación de archivos ni la interfaz autenticada actual.
No se usa evidencia de clientes ni conectores.

## Permiso temporal de operador (candidato local; OFF)

La tabla fiscal de eventos instalada no se reutiliza: registra observaciones
del worker, y no distingue estado vigente, expiración, login ni consumo
concurrente. El registro aditivo `deploy/fiscal_operator_permits.sql` solo
contiene huellas, tiempos de PostgreSQL y resultado. No toca tablas existentes.
Candidato de puesta en marcha (requiere aprobación independiente):

1. Mantener ambos interruptores apagados. Revisar que no exista una colisión
   de esquema. Aplicar el SQL como propietario dedicado sin login (no como app).
   No agregar el esquema a PostgREST ni a roles de API.
2. Crear un login técnico sin roles heredados, privilegio de superusuario,
   BYPASSRLS, CREATE ni acceso a otras tablas. Conceder solo CONNECT,
   `USAGE ON SCHEMA fiscal_operator_private` y
   `EXECUTE ON FUNCTION fiscal_operator_private.transition(text,text,text,text,text)`.
   Verificar grants efectivos, incluidas membresías/PUBLIC, y prueba negativa
   de SELECT/INSERT sobre la tabla y de ejecución de la función desde los roles de API.
   Reservar inspección y retención/borrado de auditoría al propietario autorizado.
3. Configurar **una vez** `AMHUB_FISCAL_OPERATOR_DATABASE_URL` con identidad
   acotada y PostgreSQL con TLS verificado. No reutilizar el DSN propietario.
   Validar topología sin split-brain (misma base primaria para cada instancia),
   parámetros ocultos en logs, y política de acceso y retención del registro.
   La consulta de rol activo usa el backend PostgreSQL normal (sin contraseñas);
   con CSV no se habilita.
4. Tras la validación local/aislada y la aprobación, activar en AM Hub únicamente
   `AMHUB_FISCAL_OPERATOR_EXPORT=1`; dejar el flag anterior apagado. No configurar
   cliente, período, PIN ni credencial por caso. Reversión: apagar el flag,
   revocar EXECUTE y cerrar las autorizaciones activas en la DB; no borrar
   la auditoría ni tocar los eventos fiscales.

En **Tareas internas → tarjeta IVA mensual → Permiso temporal de exportación
IVA**, entrar con usuario y contraseña (la cookie restaurada sola no alcanza).
En los primeros cinco minutos se puede habilitar un solo permiso, por hasta
tres minutos y nunca más allá del plazo de autenticación reciente. Elegir la
tarjeta existente, habilitar, cotejar referencia y secuencia, confirmar y
exportar. El permiso queda unido a usuario, sesión, tarjeta única, período,
revisión y foto de la ficha mínima; no habilita archivo de múltiples tarjetas
ni autoriza despacho.
Cierre de sesión, revocación, vencimiento, consumo o un nuevo login invalidan
el permiso en PostgreSQL; si se pierde la sesión al reiniciar, no hay forma de
recuperarlo desde el navegador. Si falla PostgreSQL, no se permite exportar;
si el cierre no pudo registrarse, la sesión local se borra de todos modos y
el lease queda limitado por su TTL o un nuevo login. Si cambia tarjeta, ficha
o rol, no se entrega el archivo.

No hay logs de aplicación con contenido fiscal. Auditoría: huella seudónima
del operador (no anónima), huella del login, ID aleatorio, alcance salado
por el login de alta entropía, tiempos y resultado. No se guarda el login
original, CUIT, contraseña, tarjeta ni archivo. El cierre por vencimiento
es efectivo según reloj de la base; se materializa al consultar el operador
por última vez o en la siguiente interacción. Emisión, revocación y consumo
se serializan en PostgreSQL y un ID de login usado no se puede renovar.
No es un registro forense ni una transacción distribuida con los datos de
tarjeta: estos y el rol se vuelven a cotejar antes de redimir, sin congelar
ediciones externas de la ficha. El sistema no despacha operaciones fiscales.
La descarga solo se entrega a la sesión autenticada, sin URL de medios del
servidor: presionar **Guardar alcance.json** dentro de esa respuesta.
La entrega falla cerrada fuera de Streamlit 1.40.2 o si puede entrar en su
caché de mensajes. No se puede revocar un archivo ya recibido por el navegador.

**Piloto siguiente, solo documental:** usar exclusivamente el par F.2051 y
acuse histórico ya cotejado y descrito en [la aceptación del worker](fiscal-worker-acceptance.md).
Comparar una tarjeta exacta (cuando se autorice su exportación) con identidad,
período, secuencia, transacción y total final a ingresar de ese mismo juego.
La salida esperada es `document_match`, totales conciliados y saldo a pagar
informado, con VEP/pago no verificados y aviso bloqueado; el saldo técnico
no sustituye el importe a ingresar. Si no están ambos documentos o difieren,
no sustituir por un caso distinto ni consultar el portal para completarlo.
