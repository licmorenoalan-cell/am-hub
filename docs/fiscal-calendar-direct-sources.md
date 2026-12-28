# Revisión directa de fuentes públicas del calendario (solo lectura)

El lector COMARB obtiene y verifica el anexo anual PDF de SIFERE mediante una
URL pública exacta, HTTPS del dominio oficial, sin redirecciones y con tamaño
acotado. Extrae las 48 filas CM03 por período/grupo de terminación, e identifica
la fecha anual CM05 por separado. No incorpora CM04 ni asigna obligaciones a
clientes. La fecha de publicación oficial debe corroborarse independientemente
de la fecha de la resolución. `PYTHONPATH=. python scripts/fiscal_watch_comarb_public.py --source-url URL_OFICIAL` compara sin escribir.

ARBA extrae exclusivamente la tabla ordinaria mensual del calendario público
local, sin mezclar la anual o regímenes optativos. Valida el contexto anual y
las 60 filas por grupos/períodos, incluida la fecha explícita del siguiente año
cuando corresponda. Una página antigua no acredita fechas nuevas.

La extracción directa es documental y las diferencias requieren revisión.
No incluye búsqueda automática de nuevos documentos, ejecución programada,
servicios pagos, permisos nuevos ni modificación de tarjetas. Un vencimiento
manual previo sin fecha oficial corroborable se conserva para revisión.
