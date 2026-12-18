# AM Hub

Portal de gestión para clientes y equipo AM, construido con Streamlit. La app
principal vive en `app.py`; `pocket_app.py` ofrece una interfaz móvil enfocada
en tareas. PostgreSQL es el almacenamiento recomendado y los CSV de `data/`
funcionan como modo local.

## Desarrollo local

Requiere Python 3.11.

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
./scripts/run_local.sh
```

La aplicación toma `DATABASE_URL` primero del entorno y luego de
`.streamlit/secrets.toml`. Sin esa configuración utiliza los CSV locales.

## Verificación

Antes de desplegar:

```bash
python -m py_compile app.py pocket_app.py am_hub_core.py scripts/*.py
python -m unittest discover -s tests -v
python -m pip check
```

Cada push a `main` y cada pull request ejecutan las mismas verificaciones en
GitHub Actions mediante `.github/workflows/quality.yml`.

## Rendimiento

El Centro de tareas limita por defecto la cantidad de tarjetas renderizadas en
cada columna. Los filtros y conteos consideran el conjunto completo; el usuario
puede ampliar el límite desde el tablero cuando necesita ver más resultados.

El dashboard obtiene sus alertas operativas mediante una única consulta de
conteos con caché de dos minutos. No descarga las tablas completas para mostrar
ese resumen.

## Actividad y experiencia móvil

El módulo `Actividad` consulta bajo demanda los últimos eventos de guardado,
actualización y eliminación. En PostgreSQL se crea un índice cronológico para
que el historial siga siendo rápido al crecer.

La interfaz incluye reglas responsive para pantallas de hasta 768 px: tarjetas
apiladas, controles táctiles de al menos 44 px, campos con tipografía móvil y
tablas con desplazamiento horizontal controlado.

## Persistencia

- Los CSV se escriben mediante reemplazo atómico para evitar archivos parciales.
- Las tablas PostgreSQL permitidas están declaradas en `POSTGRES_TABLE_MAP`.
- Los guardados PostgreSQL se ejecutan dentro de una transacción y propagan el
  error: no se intenta borrar o recrear una tabla como recuperación automática.
- Antes de migraciones o cambios masivos, generar un backup verificable de la
  base de datos. Los scripts de migración deben probarse primero con datos no
  productivos.

## Despliegue

`scripts/deploy_code.sh` valida sintaxis y pruebas antes de preparar el commit.
El script no incluye archivos de datos ni secretos en el commit.

## Áreas del Plan de trabajo

Cada frente admite un área: Contable e impositiva, Administrativa y financiera,
Gestión y tablero, Legal y societaria o Coordinación. Los frentes existentes
sin clasificación se muestran como «Sin área» y no se clasifican automáticamente.
El área se selecciona al crear o editar, aparece como etiqueta y permite filtrar;
en la vista principal también permite organizar las columnas del tablero.
Pocket permite verla, filtrarla y editarla. Se conservan los permisos de edición.
La columna nullable `objetivos.area` se agrega de forma idempotente al iniciar
el módulo en PostgreSQL; el modo CSV admite también archivos anteriores.

### Piloto editorial: vista semanal y carga múltiple

La vista semanal compacta del calendario del cliente y la carga múltiple interna están
desactivadas por defecto. Para habilitarlas, configurar la variable
`AM_HUB_EDITORIAL_WEEKLY_CLIENTS` con los nombres exactos de las cuentas del piloto
(separar varias cuentas con `|`), o usar el ajuste privado de la ficha del servicio:
Administración general → Marketing digital → seleccionar cuenta → Inicio → Servicio contratado.
La preferencia guardada desde la ficha puede apagar o encender el piloto para esa sola
cuenta, prevalece sobre el valor del entorno y registra quién y cuándo. El cliente
no ve el ajuste ni su auditoría. No agregar nombres reales al repositorio.
El ajuste no concede permisos ni activa un servicio deshabilitado.

La carga múltiple guarda borradores privados, no envía ni publica. La revisión por
pieza y las versiones mantienen los permisos existentes; el calendario muestra el
enlace directo solo para la versión aprobada vigente.
