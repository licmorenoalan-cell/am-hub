# Propuestas editoriales semanales

Ruta interna: Contenidos → Calendario → elegir una semana → Propuestas IA · internas.
El acceso usa la cuenta y el rol ya autorizados para Contenidos. No hay un generador,
proveedor, tarea programada ni endpoint público nuevos.

1. Completar rubro, público, pilares y redes en **Editar contexto**. Público y pilares
   pueden partir de la estrategia interna del mes; no se deducen de otras cuentas.
2. Agregar una propuesta manual o un pedido de cliente, o pegar un lote en **Importar
   lote IA**. Se admite hasta 3 propuestas de IA por semana y cliente; si no hay
   novedades confiables no hay que importar nada.
3. Revisar la fuente original y editar la bajada. Para Estudio Méndez la fuente citada
   debe ser oficial argentina, con fecha y jurisdicción; el paso al calendario exige
   confirmación de revisión profesional. Para otros rubros evitar afirmaciones que
   la fuente no sostiene, especialmente afirmaciones sanitarias.
4. **Pasar al calendario** crea una versión inicial privada. Ni las ideas ni sus
   referencias internas aparecen en el portal cliente. Compartir una pieza sigue
   siendo una acción separada del calendario.

El generador externo (si se decide integrarlo más adelante) debería recibir solo
un resumen de rubro y público que no identifique al cliente, criterios editoriales
genéricos y fuentes públicas. No pasar credenciales, conversaciones, adjuntos
ni documentos de cuenta. Para operación manual se puede preparar el lote con
Orfeo u otro asistente y pegarlo después de revisarlo. La plantilla de campos está
en el mismo panel. La URL se valida, pero AM Hub no la abre ni verifica el contenido
o la vigencia de lo que dice. El filtro de duplicado compara el título normalizado
en la misma cuenta y semana; el revisor controla temas equivalentes con títulos distintos.

Sin migración: se reutiliza el almacén editorial con tipos `idea_profile`
y `idea_week`. La conversión guarda la pieza y el estado en una sola transacción.
