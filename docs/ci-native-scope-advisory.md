# Cotejo adicional de evidencia ARM anterior (no sustituye CI)

Este auditor documenta únicamente si el alcance nativo del candidato fiscal
exacto coincide con un control ARM hospedado y exitoso del ancestro exacto de
`main`. No ejecuta las pruebas de ARM del candidato, ni genera una autorización
de publicación, un check requerido de ARM o una excepción a protección de ramas.
**El job original `zoho-native-fixtures` de Calidad sigue intacto y requerido.**

## Alcance fijo de esta revisión

- Repositorio `licmorenoalan-cell/am-hub`, ancestro `main`
  `912477d9603b04c8c9a5f29da8758ba1ac76743f`, candidato fiscal #137
  `fd3584da2cfcece246c7c577b5973cec2bf38caa`.
- Se comprueban ambos objetos commit, sus árboles raíz exactos, que el candidato
  tenga solo ese padre, y el árbol completo y blob de `deploy/zoho_bridge` y
  `.github/workflows/quality.yml`, respectivamente.
- La diferencia debe ser exactamente las seis adiciones fiscales previamente
  revisadas, con blob y modo de archivo regular exactos. Cambios no clasificados,
  eliminaciones, renombres, permisos ejecutables, archivos/enlaces especiales,
  nuevos directorios no previstos o metadatos de árbol truncados dan HOLD.
- Se exige que el SHA de `main` continúe siendo el ancestro exacto antes y
  después del cotejo. No se deduce un nuevo alcance para revisiones posteriores.
  Si cambia `main` o el candidato, no usar esta auditoría para ese cambio.

## Evidencia oficial, no una captura aportada por el PR

El auditor hace únicamente solicitudes GET autenticadas a la API oficial
`api.github.com`, con rutas fijas, sin reenvío de credenciales a redirecciones.
No solicita secretos, datos de clientes, código fuente del candidato, logs del
job ni endpoints de escritura. Lee metadatos de repositorio, commits/árboles,
rama, workflow, ejecución, intento y jobs.

Valida el workflow Calidad ID 321853841, run 52266526287 número 486, evento
`push` de `main`, repositorio y repositorio de cabecera con los mismos ID y
nombre, SHA exacto, intento explícito y estado completo exitoso. Exige el
job anterior `zoho-native-fixtures` ID 161632814541 en la lista de jobs de ese
mismo intento y en su endpoint específico; los dos registros deben concordar.
Los otros dos jobs del run también deben figurar exitosos. El runner anterior
debe registrar label exacta `macos-15` (sin label de self-hosted ni Intel),
grupo de runner GitHub Actions con ID exacto 0 (centinela del grupo hospedado
predeterminado observado por API autenticada) y metadatos de runner e intento presentes,
con todos sus pasos exitosos, incluidos checkout y ensayo nativo, en orden.
Si la API omite atributos o fechas obligatorios, o devuelve otro grupo de
runner, **no** se presume que la evidencia es válida. No se toma el estado de
un run cancelado, de un job Intel, un resultado local o de un JSON del PR.

La ventana máxima de vigencia es 24 horas, calculada en UTC sobre las fechas
oficiales de ejecución y finalización. El auditor revisa también el estado del
run y de la rama al terminar. El label validado es el de la instancia hospedada
del workflow original, no una nueva ejecución ni la salida de arquitectura
de un runner del candidato. Ver API oficial de
[runs](https://docs.github.com/en/rest/actions/workflow-runs) y
[jobs](https://docs.github.com/en/rest/actions/workflow-jobs).

## Ejecución independiente

1. Inspeccionar el commit y su diff con los cambios de auditoría.
2. Solo después de aprobar ese código, realizar un push de **la rama exclusiva
   `codex/ci-native-scope-audit`**. El workflow
   `ci-native-scope-advisory.yml` se ejecuta en Linux, comprueba su propio
   auditor con fixtures sintéticos y luego consulta los metadatos.
3. El checkout es únicamente del SHA del push revisado; no descarga/ejecuta
   el código del candidato fiscal. La lectura de objetos Git se hace por API,
   sin checkout del PR ni `pull_request_target`.
4. El token automático del job tiene exclusivamente `actions: read` y
   `contents: read` y se ofrece solo al paso de lectura; no se persisten
   credenciales. No hay estado/check escrito manualmente, despliegue ni
   cambio de rama principal, reglas o protecciones. No convertir este job
   en un check sustituto de Calidad/ARM. Un push distinto de la revisión
   aprobada requiere revisión independiente de su código.

Ensayo local sin credenciales, desde el repositorio que contiene ambos objetos:

```sh
python3 -m unittest discover -s tests -p 'test_ci_native_scope_audit.py'
python3 -m scripts.ci_native_scope_audit --offline-scope
```

La inspección offline verifica identidad y diferencias del alcance pero debe
terminar en HOLD (código 2), incluso si coincide. No puede verificar el
recibo hospedado oficial y no tiene modalidad de importar un recibo local.
El modo online solo se admite en el contexto del push del workflow anterior.

La salida positiva online tiene `advisory_status:historical_evidence_review_only`
y exit 0 para **la auditoría documental**. Siempre conserva
`ci_success:false`, `publication_authorized:false`,
`target_hosted_arm_execution_verified:false` y
`original_arm_control_required:true`. Un dato faltante/discrepante o un error
de API devuelve HOLD (exit 2) con una etapa fija; no imprime cabeceras,
tokens, excepciones ni respuestas del servicio. Incluso el cotejo positivo
requiere por separado CI fiscal Linux completo, Intel hospedado y ensayo
ARM nativo local del candidato, y revisión explícita de la política de
publicación. No habilita un merge ni altera ningún control de publicación.
