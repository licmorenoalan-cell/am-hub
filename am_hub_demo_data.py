"""Fictional education demo fixtures. No imports or external sources."""
SCHOOLS = ("Colegio Demo Norte", "Colegio Demo Sur")
PERIOD = "2027-03"
PIECES = (
    (0, 2, "Web", "Novedad", "Cómo elegir jardín: horarios, adaptación y visitas", "Publicado"),
    (1, 4, "Instagram", "Reel", "Qué preguntar en una visita de primaria", "Publicado"),
    (0, 10, "Instagram", "Carrusel", "Cómo es el ingreso a secundaria", "Programado"),
    (1, 12, "Web", "Novedad", "Preguntas frecuentes sobre el pase de colegio", "Enviado"),
    (0, 16, "Mailing", "Circular", "Invitación a conocer el nivel inicial", "Programado"),
    (1, 19, "LinkedIn", "Publicación", "Del trabajo de prensa a la web institucional", "Aprobado"),
)
TRACKS = (
    (0, 6, "Mapa de consultas de admisión en la zona", "En curso", 60, "Cruzar preguntas de familias con búsquedas por nivel y barrio."),
    (1, 12, "Preguntas frecuentes para el pase de colegio", "En revisión", 85, "Revisar lenguaje, datos de contacto y llamado a agendar una visita."),
    (0, 19, "Inventario de notas de prensa", "Autorizado", 100, "Identificar notas que ameriten enlace desde la web institucional."),
    (1, 24, "Medición de consultas y visitas", "Pendiente", 0, "Acordar definiciones y fuente para los indicadores de admisiones."),
)
SOURCES = (
    ("Admisiones", "Interna · CSV de muestra", "Consultas, visitas y solicitudes", "Simulada"),
    ("Agencia de pauta", "Proveedor · archivo de muestra", "Inversión y contactos por campaña", "Simulada"),
    ("Web / Search Console", "Externa · conector propuesto", "Consultas, clics y páginas", "No conectado"),
    ("Notas de prensa", "Externa · registro de muestra", "Temas, medios y enlaces", "Simulada"),
)
INSIGHTS = (
    (0, "Jardín · Zona Norte", "Familias en etapa de ingreso", "Horarios y adaptación", "Ficha de nivel inicial + guía de primera visita", "Consultas / visitas agendadas"),
    (1, "Primaria · Zona Sur", "Familias que evalúan un pase", "Vacantes y entrevistas", "FAQ de pases + formulario de consultas", "Solicitudes de entrevista"),
    (0, "Secundaria · Zona Norte", "Familias cerca del cambio de nivel", "Orientación y continuidad", "Página de propuesta académica + notas de prensa relacionadas", "Consultas por nivel"),
)
SIGNALS = ((82, 23, 9), (56, 17, 7))
