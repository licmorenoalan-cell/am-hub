# Route the simulator before any production module, bootstrap or account loading.
import streamlit as _demo_st
if not _demo_st.session_state.get("_am_mono_demo_mode") and (
    _demo_st.query_params.get("demo") == "interactive" or _demo_st.session_state.get("_am_demo_mode")
):
    _demo_st.set_page_config(page_title="AM Hub | Demo interactiva", layout="wide")
    from am_hub_demo_interactive import render as _render_demo
    _render_demo()
    _demo_st.stop()
if _demo_st.query_params.get("demo") == "monotributo" or _demo_st.session_state.get("_am_mono_demo_mode"):
    _demo_st.set_page_config(page_title="AM Hub | Demo Monotributo", layout="wide")
    from am_hub_demo_monotributo import render as _render_mono_demo
    _render_mono_demo()
    _demo_st.stop()

from am_hub_core import AREAS_PLAN, normalizar_area_plan, opciones_area_plan
from am_hub_idle_session import EXPIRED as IDLE_EXPIRED, LAST as IDLE_LAST, render as enforce_idle_session
import am_hub_fiscal_operator_scope as fiscal_operator_scope
from pathlib import Path
import os
import time
import base64
from PIL import Image
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import pandas as pd
import altair as alt
import streamlit as st
import extra_streamlit_components as stx
from sqlalchemy import bindparam, create_engine, text as sql_text
import re
import logging
import html
import uuid
import hashlib
import json

from am_hub_fiscal import (
    MOVIMIENTO_COLUMNAS,
    analizar_archivo_fiscal,
    calcular_iibb,
    calcular_iibb_local_actividades,
    calcular_iibb_convenio,
    calcular_iva,
    decimal_ar,
    evaluar_expediente_fiscal,
    id_periodo_fiscal,
    periodo_aplicacion_cm05,
    resumir_movimientos,
    seleccionar_fuentes_calculo,
)

from am_hub_core import (
    buscar_dataframe,
    clientes_asignados_activos,
    crear_evento_actividad,
    escribir_csv_atomico,
    filtrar_por_clientes_permitidos,
    normalizar_dataframe,
    validar_identificador_sql,
)
from am_hub_i18n import LANGUAGES, normalize_language, translate
from am_hub_user_metadata import user_metadata_view
# Separate module name so a live process can import the new workspace without
# reusing the old editorial module or reloading it under concurrent sessions.
from am_hub_editorial_workspace_requests import editorial_enabled, open_editorial, calendar_view, EditorialUnavailable
from am_hub_editorial_tracking_resources import tracking_people
from am_hub_editorial_tracking_resources import list_tracking
from am_hub_editorial_service_plan import service_card
from am_hub_service_summary import service_summary_html
from am_hub_editorial import now as editorial_now
from am_hub_role_views import (
    ACCOUNTING_PAGES, ADMIN_PAGES, attention, configured, pending_material, team_accounting, visible_campaign,
)
from am_hub_auth import crear_token_sesion, validar_token_sesion
from am_hub_team_portal import assigned_team_portal_tasks, owns_team_internal_task, team_portal_due_label
from am_hub_tax_calendar import announce_release
from am_hub_verified_iva import (eligible as iva_legacy_eligible,
                                inspect_or_apply as verified_iva_close, preventive_reference as iva_control_period)
from am_hub_tasks import (
    RecurrenceDateError,
    actualizar_estado_tarea_postgres,
    guardar_detalle_tarea_postgres,
    construir_siguiente_ocurrencia,
    pending_label,
    fiscal_period_label,
    validate_completion,
    preparar_nueva_tarea_fiscal,
    categoria_visual_tarea,
    opciones_categorias_tareas,
    resolver_categoria_tarea,
    es_categoria_impositiva,
    titulo_visual_tarea,
)
from am_hub_personal_finance import (
    CUENTA_PERSONAL_COLUMNAS,
    TARJETA_PERSONAL_COLUMNAS,
    resumen_finanzas_personales,
)
from am_hub_accounting import (
    ARCHIVO_CONTABLE_COLUMNAS,
    ASIENTO_COLUMNAS,
    ASIENTO_LINEA_COLUMNAS,
    BANCO_MOVIMIENTO_COLUMNAS,
    CONFIG_GESTION_COLUMNAS,
    CUENTA_COLUMNAS,
    EJERCICIO_CONTABLE_COLUMNAS,
    PERIODO_CONTABLE_COLUMNAS,
    SUELDO_COLUMNAS,
    TERCERO_COLUMNAS,
    OPERACION_COLUMNAS,
    balance_sumas_saldos,
    libro_mayor,
    crear_asiento_manual,
    generar_asiento_banco,
    generar_asiento_operacion,
    generar_asiento_sueldos,
    generar_asientos_comprobantes,
    generar_asientos_impuestos,
    extraer_totales_f931,
    parsear_extracto_bancario,
    plan_cuentas_inicial,
    proponer_conciliacion_bancaria,
    validar_asientos,
)

# Compatibilidad durante despliegues de Streamlit: app.py y el motor pueden
# quedar unos segundos en revisiones distintas mientras se reinicia el worker.
try:
    from am_hub_accounting import filtrar_comprobantes_ya_registrados
except ImportError:
    def filtrar_comprobantes_ya_registrados(movimientos, operaciones):
        """Fallback conservador: nunca oculta comprobantes ante un deploy parcial."""
        if movimientos is None:
            return pd.DataFrame(), 0
        return movimientos.copy(), 0


def current_language() -> str:
    return normalize_language(st.session_state.get("language", "es"))


def ui(text: str) -> str:
    return translate(text, current_language())

# ============================================================
# Configuración general
# ============================================================

st.set_page_config(
    page_title="AM Hub | Portal de gestión digital",
    page_icon="AM",
    layout="wide",
)

announce_release("app.py")

AUTH_COOKIE_NAME = "am_hub_session_v2"
AUTH_LEGACY_COOKIE_NAMES = ("am_hub_session_v1",)
AUTH_SESSION_DAYS = 30
AUTH_RENEW_BEFORE_DAYS = 7
AUTH_COOKIE_MANAGER = stx.CookieManager(key="am_hub_cookie_manager")

BASE_DIR = Path(__file__).parent
DATA_DIR = Path(os.environ["AM_HUB_DATA_DIR"]) if os.environ.get("AM_HUB_DATA_DIR") else BASE_DIR / "data"
ASSETS_DIR = BASE_DIR / "assets"

CLIENTES_PATH = DATA_DIR / "clientes.csv"
CONTENIDOS_PATH = DATA_DIR / "contenidos.csv"
MATERIALES_PATH = DATA_DIR / "materiales.csv"
CAMPANIAS_PATH = DATA_DIR / "campanias.csv"
REPORTES_PATH = DATA_DIR / "reportes.csv"
TAREAS_PATH = DATA_DIR / "tareas.csv"
USUARIOS_PATH = DATA_DIR / "usuarios.csv"
ASIGNACIONES_EQUIPO_PATH = DATA_DIR / "asignaciones_equipo.csv"
OBJETIVOS_PATH = DATA_DIR / "objetivos.csv"
MINUTAS_PATH = DATA_DIR / "minutas.csv"
DOCUMENTOS_PATH = DATA_DIR / "documentos.csv"
INDICADORES_PATH = DATA_DIR / "indicadores.csv"
INDICADORES_MOVIMIENTOS_PATH = DATA_DIR / "indicadores_movimientos.csv"
FINANZAS_CUENTAS_PATH = DATA_DIR / "finanzas_personales_cuentas.csv"
FINANZAS_TARJETAS_PATH = DATA_DIR / "finanzas_personales_tarjetas.csv"
CUENTA_CORRIENTE_PATH = DATA_DIR / "cuenta_corriente.csv"
ACTIVIDAD_PATH = DATA_DIR / "actividad.csv"
TAREA_ARCHIVOS_PATH = DATA_DIR / "tarea_archivos.csv"
MATERIAL_ARCHIVOS_PATH = DATA_DIR / "material_archivos.csv"
FISCAL_CLIENTES_PATH = DATA_DIR / "fiscal_clientes.csv"
FISCAL_PERIODOS_PATH = DATA_DIR / "fiscal_periodos.csv"
FISCAL_MOVIMIENTOS_PATH = DATA_DIR / "fiscal_movimientos.csv"
FISCAL_ARCHIVOS_PATH = DATA_DIR / "fiscal_archivos.csv"
FISCAL_AJUSTES_PATH = DATA_DIR / "fiscal_ajustes.csv"
FISCAL_IIBB_JURISDICCIONES_PATH = DATA_DIR / "fiscal_iibb_jurisdicciones.csv"
FISCAL_IIBB_ACTIVIDADES_PATH = DATA_DIR / "fiscal_iibb_actividades.csv"
FISCAL_CM05_COEFICIENTES_PATH = DATA_DIR / "fiscal_cm05_coeficientes.csv"
FISCAL_PAPELES_PATH = DATA_DIR / "fiscal_papeles.csv"
CONTABLE_CUENTAS_PATH = DATA_DIR / "contable_cuentas.csv"
CONTABLE_ASIENTOS_PATH = DATA_DIR / "contable_asientos.csv"
CONTABLE_LINEAS_PATH = DATA_DIR / "contable_asiento_lineas.csv"
CONTABLE_BANCOS_PATH = DATA_DIR / "contable_banco_movimientos.csv"
CONTABLE_SUELDOS_PATH = DATA_DIR / "contable_sueldos.csv"
CONTABLE_PERIODOS_PATH = DATA_DIR / "contable_periodos.csv"
CONTABLE_EJERCICIOS_PATH = DATA_DIR / "contable_ejercicios.csv"
CONTABLE_ARCHIVOS_PATH = DATA_DIR / "contable_archivos.csv"
CONTABLE_TERCEROS_PATH = DATA_DIR / "contable_terceros.csv"
CONTABLE_OPERACIONES_PATH = DATA_DIR / "contable_operaciones.csv"
CONTABLE_CONFIG_GESTION_PATH = DATA_DIR / "contable_config_gestion.csv"

ACTIVIDAD_COLUMNS = [
    "id",
    "fecha_hora",
    "usuario",
    "nombre",
    "role",
    "cliente",
    "accion",
    "recurso",
    "registro_id",
    "detalle",
]

# ============================================================
# Base de datos opcional PostgreSQL / Supabase
# ============================================================

POSTGRES_TABLE_MAP = {
    "clientes.csv": "clientes",
    "contenidos.csv": "contenidos",
    "materiales.csv": "materiales",
    "campanias.csv": "campanias",
    "reportes.csv": "reportes",
    "tareas.csv": "tareas",
    "usuarios.csv": "usuarios",
    "asignaciones_equipo.csv": "asignaciones_equipo",
    "objetivos.csv": "objetivos",
    "minutas.csv": "minutas",
    "documentos.csv": "documentos",
    "indicadores.csv": "indicadores",
    "indicadores_movimientos.csv": "indicadores_movimientos",
    "finanzas_personales_cuentas.csv": "finanzas_personales_cuentas",
    "finanzas_personales_tarjetas.csv": "finanzas_personales_tarjetas",
    "cuenta_corriente.csv": "cuenta_corriente",
    "fiscal_clientes.csv": "fiscal_clientes",
    "fiscal_periodos.csv": "fiscal_periodos",
    "fiscal_movimientos.csv": "fiscal_movimientos",
    "fiscal_archivos.csv": "fiscal_archivos",
    "fiscal_ajustes.csv": "fiscal_ajustes",
    "fiscal_iibb_jurisdicciones.csv": "fiscal_iibb_jurisdicciones",
    "fiscal_cm05_coeficientes.csv": "fiscal_cm05_coeficientes",
    "fiscal_papeles.csv": "fiscal_papeles",
    "contable_cuentas.csv": "contable_cuentas",
    "contable_asientos.csv": "contable_asientos",
    "contable_asiento_lineas.csv": "contable_asiento_lineas",
    "contable_banco_movimientos.csv": "contable_banco_movimientos",
    "contable_sueldos.csv": "contable_sueldos",
    "contable_periodos.csv": "contable_periodos",
    "contable_ejercicios.csv": "contable_ejercicios",
    "contable_archivos.csv": "contable_archivos",
}

POSTGRES_KEY_MAP = {
    "clientes": "cliente",
    "usuarios": "username",
    "asignaciones_equipo": "id",
    "contenidos": "id",
    "materiales": "id",
    "campanias": "id",
    "reportes": "id",
    "tareas": "id",
    "objetivos": "id",
    "minutas": "id",
    "documentos": "id",
    "indicadores": "id",
    "indicadores_movimientos": "id",
    "finanzas_personales_cuentas": "id",
    "finanzas_personales_tarjetas": "id",
    "cuenta_corriente": "id",
    "fiscal_clientes": "id",
    "fiscal_periodos": "id",
    "fiscal_movimientos": "id",
    "fiscal_archivos": "id",
    "fiscal_ajustes": "id",
    "fiscal_iibb_jurisdicciones": "id",
    "fiscal_cm05_coeficientes": "id",
    "fiscal_papeles": "id",
    "contable_cuentas": "id",
    "contable_asientos": "id",
    "contable_asiento_lineas": "id",
    "contable_banco_movimientos": "id",
    "contable_sueldos": "id",
    "contable_periodos": "id",
    "contable_ejercicios": "id",
    "contable_archivos": "id",
}

POSTGRES_CORE_TABLES = [
    "clientes",
    "usuarios",
    "asignaciones_equipo",
    "contenidos",
    "materiales",
    "campanias",
    "reportes",
    "tareas",
    "objetivos",
    "minutas",
    "indicadores_movimientos",
    "cuenta_corriente",
]

_ACTIVIDAD_TABLE_READY = False
LOGGER = logging.getLogger("am_hub")


def get_database_url():
    # Primero variable de entorno: no dispara errores visuales en Streamlit.
    env_url = os.getenv("DATABASE_URL")
    if env_url:
        return env_url

    # Solo intentamos leer st.secrets si existe un archivo secrets.toml.
    posibles_secrets = [
        BASE_DIR / ".streamlit" / "secrets.toml",
        Path.home() / ".streamlit" / "secrets.toml",
    ]

    if not any(p.exists() for p in posibles_secrets):
        return ""

    try:
        return st.secrets.get("DATABASE_URL", "")
    except Exception:
        return ""


def normalizar_database_url(database_url: str) -> str:
    if not database_url:
        return ""

    # Supabase suele entregar postgresql://...
    # Para psycopg v3 usamos explícitamente postgresql+psycopg://...
    if database_url.startswith("postgresql://"):
        return database_url.replace("postgresql://", "postgresql+psycopg://", 1)

    if database_url.startswith("postgres://"):
        return database_url.replace("postgres://", "postgresql+psycopg://", 1)

    return database_url


def usar_postgres():
    return bool(get_database_url())


@st.cache_resource(show_spinner=False)
def get_postgres_engine():
    """Mantiene un único pool PostgreSQL durante toda la vida del proceso."""
    database_url = normalizar_database_url(get_database_url())

    if not database_url:
        raise ValueError("DATABASE_URL no está configurada.")

    return create_engine(
        database_url,
        pool_pre_ping=True,
        pool_recycle=1800,
        pool_size=5,
        max_overflow=5,
        # El pooler de PostgreSQL reutiliza conexiones de servidor entre
        # sesiones. Los prepared statements automáticos de psycopg pueden
        # colisionar allí (DuplicatePreparedStatement), especialmente en
        # cargas por lote como la creación inicial del plan de cuentas.
        connect_args={"connect_timeout": 10, "prepare_threshold": None},
    )


@st.cache_resource
def asegurar_columnas_objetivos_postgres():
    engine = get_postgres_engine()

    with engine.begin() as conn:
        conn.execute(
            sql_text(
                'ALTER TABLE "objetivos" '
                'ADD COLUMN IF NOT EXISTS '
                '"responsable_am" TEXT, '
                'ADD COLUMN IF NOT EXISTS '
                '"responsable_cliente" TEXT, '
                'ADD COLUMN IF NOT EXISTS '
                '"responsable_tipo" TEXT, '
                'ADD COLUMN IF NOT EXISTS "area" TEXT'
            )
        )

    return True


@st.cache_resource
def asegurar_tabla_minutas_postgres():
    if not usar_postgres():
        return True
    with get_postgres_engine().begin() as conn:
        conn.execute(
            sql_text(
                'CREATE TABLE IF NOT EXISTS "minutas" ('
                '"id" TEXT PRIMARY KEY, "cliente" TEXT NOT NULL, '
                '"fecha" TEXT, "tipo" TEXT, "titulo" TEXT NOT NULL, '
                '"participantes" TEXT, "resumen" TEXT, "decisiones" TEXT, '
                '"proximos_pasos" TEXT, "links" TEXT, '
                '"visible_cliente" TEXT, "objetivos_generados" TEXT, '
                '"fecha_carga" TEXT, "creado_por" TEXT, '
                '"fecha_actualizacion" TEXT, "actualizado_por" TEXT)'
            )
        )
        conn.execute(
            sql_text(
                'CREATE INDEX IF NOT EXISTS "idx_minutas_cliente_fecha" '
                'ON "minutas" ("cliente", "fecha")'
            )
        )
    return True


@st.cache_resource
def asegurar_columnas_tareas_postgres():
    with get_postgres_engine().begin() as conn:
        conn.execute(
            sql_text(
                'ALTER TABLE "tareas" ADD COLUMN IF NOT EXISTS '
                '"archivos_habilitados" TEXT, '
                'ADD COLUMN IF NOT EXISTS "posicion_manual" TEXT'
            )
        )
    return True


@st.cache_resource
def asegurar_columnas_cuenta_corriente_postgres():
    if not usar_postgres():
        return True
    with get_postgres_engine().begin() as conn:
        conn.execute(
            sql_text(
                'ALTER TABLE "cuenta_corriente" '
                'ADD COLUMN IF NOT EXISTS "moneda" TEXT'
            )
        )
        conn.execute(
            sql_text(
                'UPDATE "cuenta_corriente" SET "moneda" = \'ARS\' '
                'WHERE TRIM(COALESCE("moneda", \'\')) = \'\''
            )
        )
    return True


@st.cache_resource(show_spinner=False)
def asegurar_tablas_finanzas_personales():
    """Crea el módulo sólo al abrirlo para no afectar la carga general."""
    if not usar_postgres():
        return True
    definiciones = {
        "finanzas_personales_cuentas": CUENTA_PERSONAL_COLUMNAS,
        "finanzas_personales_tarjetas": TARJETA_PERSONAL_COLUMNAS,
    }
    with get_postgres_engine().begin() as conn:
        for tabla, columnas in definiciones.items():
            partes = [
                f'"{columna}" TEXT{" PRIMARY KEY" if columna == "id" else ""}'
                for columna in columnas
            ]
            conn.execute(sql_text(
                f'CREATE TABLE IF NOT EXISTS "{tabla}" ({", ".join(partes)})'
            ))
            conn.execute(sql_text(
                f'CREATE INDEX IF NOT EXISTS "idx_{tabla}_cliente_periodo" '
                f'ON "{tabla}" ("cliente", "periodo")'
            ))
    return True


def guardar_finanzas_personales_cliente(
    path: Path,
    columnas: list[str],
    cliente: str,
    datos_cliente: pd.DataFrame,
):
    """Reemplaza únicamente los registros del cliente activo."""
    cliente = str(cliente or "").strip()
    if not cliente:
        raise ValueError("No se pudo identificar el cliente.")
    limpio = normalizar_dataframe(datos_cliente, columnas).fillna("")
    limpio["cliente"] = cliente
    limpio = limpio[limpio["id"].astype(str).str.strip().ne("")].copy()

    tabla = tabla_postgres_para_path(path)
    if usar_postgres() and tabla:
        asegurar_tablas_finanzas_personales()
        cols_sql = _sql_cols(columnas)
        values_sql = ", ".join(f":{col}" for col in columnas)
        with get_postgres_engine().begin() as conn:
            conn.execute(
                sql_text(f'DELETE FROM "{tabla}" WHERE "cliente" = :cliente'),
                {"cliente": cliente},
            )
            if not limpio.empty:
                conn.execute(
                    sql_text(
                        f'INSERT INTO "{tabla}" ({cols_sql}) VALUES ({values_sql})'
                    ),
                    [
                        {
                            col: _normalizar_valor_postgres(row.get(col, ""))
                            for col in columnas
                        }
                        for _, row in limpio.iterrows()
                    ],
                )
        _limpiar_cache_postgres()
    else:
        todos = read_csv(path, columnas)
        otros = todos[
            todos["cliente"].fillna("").astype(str).str.strip().ne(cliente)
        ].copy()
        escribir_csv_atomico(
            pd.concat([otros, limpio], ignore_index=True),
            path,
        )
    registrar_actividad(
        "guardar",
        tabla or Path(path).stem,
        detalle=f"Finanzas personales: {len(limpio)} fila(s)",
    )


def tabla_postgres_para_path(path):
    try:
        filename = Path(path).name
    except Exception:
        filename = str(path)

    return POSTGRES_TABLE_MAP.get(filename)


def normalizar_df_para_columnas(df: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    return normalizar_dataframe(df, columns)


@st.cache_data(ttl=600, show_spinner=False)
def leer_postgres_core_tabla_cacheada(
    tabla: str,
    columns_tuple: tuple,
) -> pd.DataFrame:
    inicio_perf = perf_start()
    engine = get_postgres_engine()
    columns = list(columns_tuple) if columns_tuple else []
    seleccion = _sql_cols(columns) if tabla == "reportes" and columns else "*"

    try:
        with engine.connect() as conn:
            df = pd.read_sql(
                sql_text(
                    f'SELECT {seleccion} FROM "{tabla}"'
                ),
                conn,
            ).fillna("")
    except Exception:
        LOGGER.exception(
            "No se pudo leer la tabla PostgreSQL %s",
            tabla,
        )
        df = pd.DataFrame()

    perf_log(
        f"CORE postgres tabla={tabla} filas={len(df)}",
        inicio_perf,
    )
    return df


def leer_postgres_core_tabla(tabla: str, columns: list[str]) -> pd.DataFrame:
    df = leer_postgres_core_tabla_cacheada(
        tabla,
        tuple(columns) if columns else tuple(),
    ).copy()
    return normalizar_df_para_columnas(df, columns)



@st.cache_data(ttl=600, show_spinner=False)
def leer_postgres_cacheada(tabla: str, columns_tuple: tuple) -> pd.DataFrame:
    columns = list(columns_tuple) if columns_tuple else []

    if tabla in POSTGRES_CORE_TABLES:
        return leer_postgres_core_tabla(tabla, columns)

    engine = get_postgres_engine()
    seleccion = _sql_cols(columns) if tabla == "reportes" and columns else "*"

    with engine.connect() as conn:
        df = pd.read_sql(sql_text(f'SELECT {seleccion} FROM "{tabla}"'), conn)

    return normalizar_df_para_columnas(df, columns)


def leer_postgres(tabla: str, columns: list[str]) -> pd.DataFrame:
    inicio_perf = perf_start()
    try:
        columns_tuple = tuple(columns) if columns is not None else tuple()
        df = leer_postgres_cacheada(tabla, columns_tuple)
        perf_log(f"leer_postgres {tabla} filas={len(df)}", inicio_perf)
        return df
    except Exception:
        LOGGER.exception(
            "No se pudo leer PostgreSQL tabla=%s",
            tabla,
        )
        perf_log(f"leer_postgres ERROR {tabla}", inicio_perf)
        return pd.DataFrame(columns=columns)


@st.cache_data(ttl=600, show_spinner=False)
def leer_postgres_cliente_cacheada(tabla: str, columns_tuple: tuple, cliente: str) -> pd.DataFrame:
    return leer_postgres_cliente_actual(tabla, columns_tuple, cliente)


def leer_postgres_cliente_actual(tabla: str, columns_tuple: tuple, cliente: str) -> pd.DataFrame:
    columns = list(columns_tuple) if columns_tuple else []

    engine = get_postgres_engine()
    seleccion = _sql_cols(columns) if tabla == "reportes" and columns else "*"

    with engine.connect() as conn:
        df = pd.read_sql(
            sql_text(
                f'SELECT {seleccion} FROM "{tabla}" WHERE cliente = :cliente'
            ),
            conn,
            params={"cliente": cliente},
        )

    return normalizar_df_para_columnas(df, columns)


def leer_postgres_cliente(tabla: str, columns: list[str], cliente: str) -> pd.DataFrame:
    if not cliente:
        return leer_postgres(tabla, columns)

    inicio_perf = perf_start()
    try:
        columns_tuple = tuple(columns) if columns is not None else tuple()
        df = leer_postgres_cliente_cacheada(tabla, columns_tuple, str(cliente))
        perf_log(f"leer_postgres_cliente {tabla} cliente={cliente} filas={len(df)}", inicio_perf)
        return df
    except Exception:
        LOGGER.exception(
            "No se pudo leer PostgreSQL tabla=%s cliente=%s",
            tabla,
            cliente,
        )
        perf_log(f"leer_postgres_cliente ERROR {tabla} cliente={cliente}", inicio_perf)
        return pd.DataFrame(columns=columns)


@st.cache_data(ttl=600, show_spinner=False)
def leer_postgres_clientes_cacheada(
    tabla: str,
    columns_tuple: tuple,
    clientes_tuple: tuple,
) -> pd.DataFrame:
    columns = list(columns_tuple) if columns_tuple else []
    seleccion = _sql_cols(columns) if tabla == "reportes" and columns else "*"
    consulta = sql_text(
        f'SELECT {seleccion} FROM "{tabla}" '
        'WHERE TRIM("cliente") IN :clientes'
    ).bindparams(bindparam("clientes", expanding=True))
    with get_postgres_engine().connect() as conn:
        df = pd.read_sql(
            consulta,
            conn,
            params={"clientes": list(clientes_tuple)},
        )
    return normalizar_df_para_columnas(df, columns)


def read_csv_clientes(
    path: Path,
    columns: list[str],
    clientes: list[str],
) -> pd.DataFrame:
    clientes_limpios = tuple(sorted({
        str(cliente).strip()
        for cliente in (clientes or [])
        if str(cliente).strip()
    }, key=str.casefold))
    if not clientes_limpios:
        return pd.DataFrame(columns=columns)

    tabla = tabla_postgres_para_path(path)
    if usar_postgres() and tabla:
        try:
            return leer_postgres_clientes_cacheada(
                tabla,
                tuple(columns or []),
                clientes_limpios,
            )
        except Exception:
            LOGGER.exception(
                "No se pudo leer PostgreSQL tabla=%s para clientes asignados",
                tabla,
            )
            return pd.DataFrame(columns=columns)

    return filtrar_por_clientes_permitidos(
        read_csv(path, columns),
        clientes_limpios,
    )


def _sql_cols(cols):
    return ", ".join([f'"{validar_identificador_sql(c)}"' for c in cols])


def _normalizar_valor_postgres(value):
    if pd.isna(value):
        return ""
    return str(value)


def _filas_distintas(row_nueva, row_actual, columnas):
    for col in columnas:
        nuevo = _normalizar_valor_postgres(row_nueva.get(col, ""))
        actual = _normalizar_valor_postgres(row_actual.get(col, ""))
        if nuevo != actual:
            return True
    return False


def _limpiar_cache_postgres():
    for cache_func_name in [
        "leer_postgres_core_tabla_cacheada",
        "leer_postgres_cacheada",
        "leer_postgres_cliente_cacheada",
        "leer_postgres_clientes_cacheada",
        "leer_postgres_fiscal_filtrado_cacheada",
        "cargar_contexto_fiscal_postgres_cacheado",
        "cargar_contexto_contable_postgres_cacheado",
        "leer_postgres_preview_cacheada",
        "contar_postgres_cacheada",
        "cargar_archivo_reporte",
        "cargar_dashboard_admin",
        "cargar_adjuntos_tarea",
        "cargar_archivo_tarea",
        "cargar_adjuntos_material",
        "cargar_archivo_material",
    ]:
        try:
            globals()[cache_func_name].clear()
        except Exception:
            pass


TAREA_ARCHIVOS_COLUMNAS = [
    "id",
    "tarea_id",
    "nombre",
    "tipo",
    "tamano",
    "contenido_base64",
    "fecha_carga",
    "cargado_por",
]
TAREA_ARCHIVO_MAX_BYTES = 8 * 1024 * 1024
TAREA_ARCHIVOS_MAX_POR_CARGA = 5
TAREA_ARCHIVOS_MAX_POR_TAREA = 20
TAREA_ARCHIVOS_MAX_TOTAL_BYTES = 40 * 1024 * 1024

MATERIAL_ARCHIVOS_COLUMNAS = [
    "id", "material_id", "nombre", "tipo", "tamano",
    "contenido_base64", "fecha_carga", "cargado_por",
]
MATERIAL_ARCHIVO_MAX_BYTES = 15 * 1024 * 1024
MATERIAL_ARCHIVOS_MAX_POR_CARGA = 5
MATERIAL_ARCHIVOS_MAX_POR_PEDIDO = 20
MATERIAL_ARCHIVOS_MAX_TOTAL_BYTES = 80 * 1024 * 1024

FISCAL_CLIENTE_COLUMNAS = [
    "id", "cliente", "cuit", "razon_social", "condicion_iva",
    "iibb_regimen", "iibb_jurisdiccion", "iibb_inscripcion",
    "actividad_principal", "actividades", "alicuota_iibb",
    "email_destinatarios", "mes_cierre_ejercicio", "observaciones", "fecha_actualizacion",
    "actualizado_por",
]
FISCAL_PERIODO_COLUMNAS = [
    "id", "cliente", "periodo", "estado", "responsable", "fecha_vencimiento_iva",
    "fecha_vencimiento_iibb", "ventas_neto", "iva_debito", "compras_neto",
    "iva_credito", "iva_saldo_tecnico_anterior", "iva_saldo_libre_anterior",
    "iva_deducciones", "iva_ajustes", "iva_uso_libre", "iva_saldo_tecnico_favor",
    "iva_saldo_libre_favor", "iva_saldo_pagar", "iibb_base", "iibb_alicuota",
    "iibb_determinado", "iibb_retenciones", "iibb_percepciones",
    "iibb_saldo_favor_anterior", "iibb_otros_creditos", "iibb_ajustes",
    "iibb_saldo_favor", "iibb_saldo_pagar", "observaciones", "fecha_actualizacion",
    "actualizado_por", "fecha_confirmacion", "confirmado_por",
    "sin_ventas", "sin_compras", "sin_deducciones_iva",
    "sin_deducciones_iibb",
    "iva_estado_presentacion", "iva_fecha_presentacion",
    "iibb_estado_presentacion", "iibb_fecha_presentacion",
]
FISCAL_ARCHIVO_COLUMNAS = [
    "id", "periodo_id", "cliente", "periodo", "categoria", "familia", "nombre",
    "tipo", "tamano", "sha256", "contenido_base64", "visible_cliente",
    "fecha_carga", "cargado_por", "advertencias", "resumen_json",
]
FISCAL_AJUSTE_COLUMNAS = [
    "id", "periodo_id", "cliente", "periodo", "impuesto", "concepto",
    "importe", "observacion", "fecha_carga", "cargado_por",
]
FISCAL_IIBB_JURISDICCION_COLUMNAS = [
    "id", "periodo_id", "cliente", "periodo", "codigo", "jurisdiccion",
    "actividad", "base_actividad", "coeficiente", "alicuota",
    "base_atribuida", "impuesto_determinado", "retenciones", "percepciones",
    "recaudaciones_bancarias", "saldo_favor_anterior", "otros_creditos",
    "valores_suman", "creditos", "saldo_pagar", "saldo_favor",
    "fecha_actualizacion", "actualizado_por",
]
FISCAL_IIBB_ACTIVIDAD_COLUMNAS = [
    "id", "periodo_id", "cliente", "periodo", "codigo", "actividad",
    "tratamiento", "base_imponible", "alicuota", "impuesto_determinado",
    "fecha_actualizacion", "actualizado_por",
]
FISCAL_CM05_COEFICIENTE_COLUMNAS = [
    "id", "cliente", "cuit", "ejercicio", "periodo_aplicacion", "codigo",
    "jurisdiccion", "coeficiente_ingresos", "coeficiente_gastos",
    "coeficiente_unificado", "archivo_id", "fecha_carga", "cargado_por",
]
FISCAL_PAPEL_COLUMNAS = [
    "id", "periodo_id", "cliente", "periodo", "impuesto", "version",
    "estado", "datos_json", "fuente_oficial_json", "fecha_guardado",
    "guardado_por", "fecha_autorizacion", "autorizado_por", "observaciones",
]
FISCAL_ARCHIVO_MAX_BYTES = 15 * 1024 * 1024
FISCAL_ARCHIVOS_MAX_POR_CARGA = 24
FISCAL_ARCHIVOS_MAX_TOTAL_BYTES = 80 * 1024 * 1024


@st.cache_resource(show_spinner=False)
def asegurar_tablas_fiscales():
    """Crea el módulo en tablas separadas y fuera de la carga inicial del Hub."""
    if not usar_postgres():
        return True

    definiciones = {
        "fiscal_clientes": FISCAL_CLIENTE_COLUMNAS,
        "fiscal_periodos": FISCAL_PERIODO_COLUMNAS,
        "fiscal_movimientos": MOVIMIENTO_COLUMNAS,
        "fiscal_archivos": FISCAL_ARCHIVO_COLUMNAS,
        "fiscal_ajustes": FISCAL_AJUSTE_COLUMNAS,
        "fiscal_iibb_jurisdicciones": FISCAL_IIBB_JURISDICCION_COLUMNAS,
        "fiscal_iibb_actividades": FISCAL_IIBB_ACTIVIDAD_COLUMNAS,
        "fiscal_cm05_coeficientes": FISCAL_CM05_COEFICIENTE_COLUMNAS,
        "fiscal_papeles": FISCAL_PAPEL_COLUMNAS,
    }
    with get_postgres_engine().begin() as conn:
        for tabla, columnas in definiciones.items():
            partes = []
            for columna in columnas:
                tipo = "BIGINT" if columna == "tamano" else "TEXT"
                restriccion = " PRIMARY KEY" if columna == "id" else ""
                partes.append(f'"{columna}" {tipo}{restriccion}')
            conn.execute(sql_text(
                f'CREATE TABLE IF NOT EXISTS "{tabla}" ({", ".join(partes)})'
            ))
        for columna in [
            "sin_ventas", "sin_compras", "sin_deducciones_iva",
            "sin_deducciones_iibb", "iva_estado_presentacion",
            "iva_fecha_presentacion", "iibb_estado_presentacion",
            "iibb_fecha_presentacion",
        ]:
            conn.execute(sql_text(
                f'ALTER TABLE "fiscal_periodos" '
                f'ADD COLUMN IF NOT EXISTS "{columna}" TEXT'
            ))
        conn.execute(sql_text(
            'ALTER TABLE "fiscal_clientes" '
            'ADD COLUMN IF NOT EXISTS "mes_cierre_ejercicio" TEXT'
        ))
        conn.execute(sql_text(
            'ALTER TABLE "fiscal_archivos" '
            'ADD COLUMN IF NOT EXISTS "resumen_json" TEXT'
        ))
        conn.execute(sql_text(
            'CREATE INDEX IF NOT EXISTS "idx_fiscal_periodos_cliente" '
            'ON "fiscal_periodos" ("cliente", "periodo")'
        ))
        conn.execute(sql_text(
            'CREATE INDEX IF NOT EXISTS "idx_fiscal_movimientos_periodo" '
            'ON "fiscal_movimientos" ("periodo_id")'
        ))
        conn.execute(sql_text(
            'CREATE INDEX IF NOT EXISTS "idx_fiscal_archivos_periodo" '
            'ON "fiscal_archivos" ("periodo_id")'
        ))
        conn.execute(sql_text(
            'CREATE INDEX IF NOT EXISTS "idx_fiscal_iibb_jur_periodo" '
            'ON "fiscal_iibb_jurisdicciones" ("periodo_id")'
        ))
        conn.execute(sql_text(
            'CREATE INDEX IF NOT EXISTS "idx_fiscal_iibb_act_periodo" '
            'ON "fiscal_iibb_actividades" ("periodo_id")'
        ))
        conn.execute(sql_text(
            'CREATE INDEX IF NOT EXISTS "idx_fiscal_cm05_cliente_ejercicio" '
            'ON "fiscal_cm05_coeficientes" ("cliente", "ejercicio")'
        ))
        conn.execute(sql_text(
            'CREATE INDEX IF NOT EXISTS "idx_fiscal_papeles_periodo" '
            'ON "fiscal_papeles" ("periodo_id", "impuesto", "version")'
        ))
    return True


@st.cache_resource(show_spinner=False)
def asegurar_tablas_contables():
    """Crea las tablas del piloto sólo al abrir Contabilidad."""
    if not usar_postgres():
        return True
    columnas_archivo_extra = [
        "source_tipo", "source_id", "estado_procesamiento", "tipo_detectado",
        "periodo_detectado", "confianza", "accion_sugerida", "resumen_json",
        "error_procesamiento",
    ]
    columnas_banco_extra = [
        "estado_conciliacion", "match_operacion_id", "match_confianza",
        "match_motivo",
    ]
    definiciones = {
        "contable_cuentas": CUENTA_COLUMNAS,
        "contable_asientos": ASIENTO_COLUMNAS,
        "contable_asiento_lineas": ASIENTO_LINEA_COLUMNAS,
        "contable_banco_movimientos": BANCO_MOVIMIENTO_COLUMNAS,
        "contable_sueldos": SUELDO_COLUMNAS,
        "contable_periodos": PERIODO_CONTABLE_COLUMNAS,
        "contable_ejercicios": EJERCICIO_CONTABLE_COLUMNAS,
        "contable_archivos": ARCHIVO_CONTABLE_COLUMNAS,
        "contable_terceros": TERCERO_COLUMNAS,
        "contable_operaciones": OPERACION_COLUMNAS,
        "contable_config_gestion": CONFIG_GESTION_COLUMNAS,
    }
    nombres = list(definiciones)
    consulta_existentes = sql_text(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = current_schema() AND table_name IN :tablas"
    ).bindparams(bindparam("tablas", expanding=True))
    with get_postgres_engine().connect() as conn:
        existentes = set(conn.execute(consulta_existentes, {"tablas": nombres}).scalars())
    if existentes == set(nombres):
        with get_postgres_engine().begin() as conn:
            conn.execute(sql_text(
                'ALTER TABLE "contable_cuentas" ADD COLUMN IF NOT EXISTS "uso_automatico" TEXT'
            ))
            conn.execute(sql_text(
                'ALTER TABLE "contable_cuentas" ADD COLUMN IF NOT EXISTS "clave_origen" TEXT'
            ))
            for columna in columnas_archivo_extra:
                conn.execute(sql_text(
                    f'ALTER TABLE "contable_archivos" ADD COLUMN IF NOT EXISTS "{columna}" TEXT'
                ))
            for columna in columnas_banco_extra:
                conn.execute(sql_text(
                    f'ALTER TABLE "contable_banco_movimientos" ADD COLUMN IF NOT EXISTS "{columna}" TEXT'
                ))
        return True
    with get_postgres_engine().begin() as conn:
        for tabla, columnas in definiciones.items():
            partes = [
                f'"{columna}" TEXT{" PRIMARY KEY" if columna == "id" else ""}'
                for columna in columnas
            ]
            conn.execute(sql_text(
                f'CREATE TABLE IF NOT EXISTS "{tabla}" ({", ".join(partes)})'
            ))
        for columna in columnas_archivo_extra:
            conn.execute(sql_text(
                f'ALTER TABLE "contable_archivos" ADD COLUMN IF NOT EXISTS "{columna}" TEXT'
            ))
        for columna in columnas_banco_extra:
            conn.execute(sql_text(
                f'ALTER TABLE "contable_banco_movimientos" ADD COLUMN IF NOT EXISTS "{columna}" TEXT'
            ))
        for tabla, columnas in {
            "contable_cuentas": '("cliente", "codigo")',
            "contable_asientos": '("cliente", "periodo")',
            "contable_asiento_lineas": '("asiento_id")',
            "contable_banco_movimientos": '("cliente", "periodo")',
            "contable_sueldos": '("cliente", "periodo")',
            "contable_periodos": '("cliente", "periodo")',
            "contable_ejercicios": '("cliente", "ejercicio")',
            "contable_terceros": '("cliente", "tipo")',
            "contable_operaciones": '("cliente", "periodo", "estado_revision")',
            "contable_archivos": '("cliente", "periodo")',
        }.items():
            conn.execute(sql_text(
                f'CREATE INDEX IF NOT EXISTS "idx_{tabla}_busqueda" '
                f'ON "{tabla}" {columnas}'
            ))
        conn.execute(sql_text(
            'ALTER TABLE "contable_cuentas" ADD COLUMN IF NOT EXISTS "uso_automatico" TEXT'
        ))
        conn.execute(sql_text(
            'ALTER TABLE "contable_cuentas" ADD COLUMN IF NOT EXISTS "clave_origen" TEXT'
        ))
    return True


@st.cache_resource(show_spinner=False)
def asegurar_tabla_tarea_archivos():
    """Crea el depósito separado de adjuntos sin afectar la tabla de tareas."""
    if not usar_postgres():
        return True

    with get_postgres_engine().begin() as conn:
        conn.execute(
            sql_text(
                'CREATE TABLE IF NOT EXISTS "tarea_archivos" ('
                '"id" TEXT PRIMARY KEY, "tarea_id" TEXT NOT NULL, '
                '"nombre" TEXT NOT NULL, "tipo" TEXT, "tamano" BIGINT, '
                '"contenido_base64" TEXT NOT NULL, "fecha_carga" TEXT, '
                '"cargado_por" TEXT)'
            )
        )
        conn.execute(
            sql_text(
                'CREATE INDEX IF NOT EXISTS "idx_tarea_archivos_tarea" '
                'ON "tarea_archivos" ("tarea_id")'
            )
        )
    return True


@st.cache_data(ttl=120, show_spinner=False)
def cargar_adjuntos_tarea(tarea_id: str) -> pd.DataFrame:
    """Carga sólo metadatos; nunca trae el contenido al abrir el tablero."""
    tarea_id = str(tarea_id).strip()
    columnas = [col for col in TAREA_ARCHIVOS_COLUMNAS if col != "contenido_base64"]
    if not tarea_id:
        return pd.DataFrame(columns=columnas)

    if usar_postgres():
        asegurar_tabla_tarea_archivos()
        with get_postgres_engine().connect() as conn:
            return pd.read_sql(
                sql_text(
                    'SELECT "id", "tarea_id", "nombre", "tipo", "tamano", '
                    '"fecha_carga", "cargado_por" FROM "tarea_archivos" '
                    'WHERE "tarea_id" = :tarea_id ORDER BY "fecha_carga" DESC'
                ),
                conn,
                params={"tarea_id": tarea_id},
            ).fillna("")

    archivos = read_csv(TAREA_ARCHIVOS_PATH, TAREA_ARCHIVOS_COLUMNAS)
    if archivos.empty:
        return pd.DataFrame(columns=columnas)
    vista = archivos[archivos["tarea_id"].astype(str) == tarea_id].copy()
    return vista[columnas].sort_values("fecha_carga", ascending=False)


@st.cache_data(ttl=600, show_spinner=False)
def cargar_archivo_tarea(archivo_id: str, tarea_id: str) -> dict:
    """Trae un único binario cuando el usuario solicita descargarlo."""
    archivo_id = str(archivo_id).strip()
    tarea_id = str(tarea_id).strip()
    if not archivo_id or not tarea_id:
        return {}

    if usar_postgres():
        asegurar_tabla_tarea_archivos()
        with get_postgres_engine().connect() as conn:
            fila = conn.execute(
                sql_text(
                    'SELECT "id", "nombre", "tipo", "contenido_base64" '
                    'FROM "tarea_archivos" WHERE "id" = :archivo_id '
                    'AND "tarea_id" = :tarea_id LIMIT 1'
                ),
                {"archivo_id": archivo_id, "tarea_id": tarea_id},
            ).mappings().first()
        return dict(fila) if fila else {}

    archivos = read_csv(TAREA_ARCHIVOS_PATH, TAREA_ARCHIVOS_COLUMNAS)
    encontrados = archivos[
        (archivos["id"].astype(str) == archivo_id)
        & (archivos["tarea_id"].astype(str) == tarea_id)
    ]
    return encontrados.iloc[0].to_dict() if not encontrados.empty else {}


def guardar_adjuntos_tarea(tarea_id: str, archivos, cargado_por: str) -> int:
    archivos = list(archivos or [])
    if not archivos:
        raise ValueError("Seleccioná al menos un archivo.")
    if len(archivos) > TAREA_ARCHIVOS_MAX_POR_CARGA:
        raise ValueError(
            f"Podés cargar hasta {TAREA_ARCHIVOS_MAX_POR_CARGA} archivos por vez."
        )

    existentes = cargar_adjuntos_tarea(str(tarea_id))
    if len(existentes) + len(archivos) > TAREA_ARCHIVOS_MAX_POR_TAREA:
        raise ValueError(
            f"Cada tarjeta admite hasta {TAREA_ARCHIVOS_MAX_POR_TAREA} archivos."
        )

    registros = []
    total_nuevo = 0
    for archivo in archivos:
        contenido = archivo.getvalue()
        if len(contenido) > TAREA_ARCHIVO_MAX_BYTES:
            raise ValueError(f'"{archivo.name}" supera el límite de 8 MB.')
        total_nuevo += len(contenido)
        registros.append({
            "id": f"ADJ-{uuid.uuid4().hex}",
            "tarea_id": str(tarea_id),
            "nombre": str(archivo.name),
            "tipo": str(archivo.type or "application/octet-stream"),
            "tamano": len(contenido),
            "contenido_base64": base64.b64encode(contenido).decode("ascii"),
            "fecha_carga": pd.Timestamp.now(tz="America/Argentina/Buenos_Aires").isoformat(),
            "cargado_por": str(cargado_por),
        })

    total_existente = pd.to_numeric(
        existentes.get("tamano", pd.Series(dtype="float64")),
        errors="coerce",
    ).fillna(0).sum()
    if total_existente + total_nuevo > TAREA_ARCHIVOS_MAX_TOTAL_BYTES:
        raise ValueError("Los adjuntos de la tarjeta no pueden superar 40 MB en total.")

    if usar_postgres():
        asegurar_tabla_tarea_archivos()
        sentencia = sql_text(
            'INSERT INTO "tarea_archivos" ('
            '"id", "tarea_id", "nombre", "tipo", "tamano", '
            '"contenido_base64", "fecha_carga", "cargado_por") VALUES ('
            ':id, :tarea_id, :nombre, :tipo, :tamano, '
            ':contenido_base64, :fecha_carga, :cargado_por)'
        )
        with get_postgres_engine().begin() as conn:
            conn.execute(sentencia, registros)
    else:
        actuales = read_csv(TAREA_ARCHIVOS_PATH, TAREA_ARCHIVOS_COLUMNAS)
        save_csv(
            pd.concat([actuales, pd.DataFrame(registros)], ignore_index=True),
            TAREA_ARCHIVOS_PATH,
        )

    cargar_adjuntos_tarea.clear()
    cargar_archivo_tarea.clear()
    registrar_actividad(
        "crear",
        "tarea_archivos",
        str(tarea_id),
        f"{len(registros)} archivo(s)",
    )
    return len(registros)


def eliminar_adjunto_tarea(archivo_id: str, tarea_id: str):
    if usar_postgres():
        asegurar_tabla_tarea_archivos()
        with get_postgres_engine().begin() as conn:
            resultado = conn.execute(
                sql_text(
                    'DELETE FROM "tarea_archivos" WHERE "id" = :archivo_id '
                    'AND "tarea_id" = :tarea_id'
                ),
                {"archivo_id": str(archivo_id), "tarea_id": str(tarea_id)},
            )
        if not resultado.rowcount:
            raise ValueError("No se encontró el archivo.")
    else:
        archivos = read_csv(TAREA_ARCHIVOS_PATH, TAREA_ARCHIVOS_COLUMNAS)
        mascara = (
            (archivos["id"].astype(str) == str(archivo_id))
            & (archivos["tarea_id"].astype(str) == str(tarea_id))
        )
        if not mascara.any():
            raise ValueError("No se encontró el archivo.")
        save_csv(archivos[~mascara].copy(), TAREA_ARCHIVOS_PATH)

    cargar_adjuntos_tarea.clear()
    cargar_archivo_tarea.clear()
    registrar_actividad("eliminar", "tarea_archivos", str(archivo_id))


def eliminar_adjuntos_de_tarea(tarea_id: str):
    """Limpia los adjuntos cuando se elimina su tarjeta."""
    if usar_postgres():
        asegurar_tabla_tarea_archivos()
        with get_postgres_engine().begin() as conn:
            conn.execute(
                sql_text(
                    'DELETE FROM "tarea_archivos" WHERE "tarea_id" = :tarea_id'
                ),
                {"tarea_id": str(tarea_id)},
            )
    else:
        archivos = read_csv(TAREA_ARCHIVOS_PATH, TAREA_ARCHIVOS_COLUMNAS)
        if not archivos.empty:
            restantes = archivos[
                archivos["tarea_id"].astype(str) != str(tarea_id)
            ].copy()
            save_csv(restantes, TAREA_ARCHIVOS_PATH)

    cargar_adjuntos_tarea.clear()
    cargar_archivo_tarea.clear()


def duplicar_adjuntos_de_tarea(
    tarea_origen_id: str,
    tarea_destino_id: str,
    cargado_por: str,
) -> int:
    """Copia adjuntos sólo al duplicar; no afecta la carga normal del tablero."""
    origen = str(tarea_origen_id).strip()
    destino = str(tarea_destino_id).strip()
    if not origen or not destino:
        return 0

    if usar_postgres():
        asegurar_tabla_tarea_archivos()
        with get_postgres_engine().begin() as conn:
            archivos = conn.execute(
                sql_text(
                    'SELECT "nombre", "tipo", "tamano", "contenido_base64" '
                    'FROM "tarea_archivos" WHERE "tarea_id" = :tarea_id'
                ),
                {"tarea_id": origen},
            ).mappings().all()
            registros = [
                {
                    "id": f"ADJ-{uuid.uuid4().hex}",
                    "tarea_id": destino,
                    "nombre": str(archivo.get("nombre", "")),
                    "tipo": str(archivo.get("tipo", "")),
                    "tamano": int(archivo.get("tamano", 0) or 0),
                    "contenido_base64": str(
                        archivo.get("contenido_base64", "")
                    ),
                    "fecha_carga": pd.Timestamp.now(
                        tz="America/Argentina/Buenos_Aires"
                    ).isoformat(),
                    "cargado_por": str(cargado_por),
                }
                for archivo in archivos
            ]
            if registros:
                conn.execute(
                    sql_text(
                        'INSERT INTO "tarea_archivos" ('
                        '"id", "tarea_id", "nombre", "tipo", "tamano", '
                        '"contenido_base64", "fecha_carga", "cargado_por") '
                        'VALUES (:id, :tarea_id, :nombre, :tipo, :tamano, '
                        ':contenido_base64, :fecha_carga, :cargado_por)'
                    ),
                    registros,
                )
    else:
        archivos = read_csv(TAREA_ARCHIVOS_PATH, TAREA_ARCHIVOS_COLUMNAS)
        originales = archivos[
            archivos["tarea_id"].astype(str).eq(origen)
        ].copy()
        registros = []
        for _, archivo in originales.iterrows():
            copia = archivo.to_dict()
            copia["id"] = f"ADJ-{uuid.uuid4().hex}"
            copia["tarea_id"] = destino
            copia["fecha_carga"] = pd.Timestamp.now(
                tz="America/Argentina/Buenos_Aires"
            ).isoformat()
            copia["cargado_por"] = str(cargado_por)
            registros.append(copia)
        if registros:
            save_csv(
                pd.concat(
                    [archivos, pd.DataFrame(registros)],
                    ignore_index=True,
                ),
                TAREA_ARCHIVOS_PATH,
            )

    cargar_adjuntos_tarea.clear()
    cargar_archivo_tarea.clear()
    return len(registros)


@st.cache_resource(show_spinner=False)
def asegurar_tabla_material_archivos():
    if not usar_postgres():
        return True
    with get_postgres_engine().begin() as conn:
        conn.execute(
            sql_text(
                'CREATE TABLE IF NOT EXISTS "material_archivos" ('
                '"id" TEXT PRIMARY KEY, "material_id" TEXT NOT NULL, '
                '"nombre" TEXT NOT NULL, "tipo" TEXT, "tamano" BIGINT, '
                '"contenido_base64" TEXT NOT NULL, "fecha_carga" TEXT, '
                '"cargado_por" TEXT)'
            )
        )
        conn.execute(
            sql_text(
                'CREATE INDEX IF NOT EXISTS "idx_material_archivos_material" '
                'ON "material_archivos" ("material_id")'
            )
        )
    return True


@st.cache_data(ttl=120, show_spinner=False)
def cargar_adjuntos_material(material_id):
    material_id = str(material_id).strip()
    columnas = [
        columna
        for columna in MATERIAL_ARCHIVOS_COLUMNAS
        if columna != "contenido_base64"
    ]
    if usar_postgres():
        asegurar_tabla_material_archivos()
        with get_postgres_engine().connect() as conn:
            return pd.read_sql(
                sql_text(
                    'SELECT "id", "material_id", "nombre", "tipo", '
                    '"tamano", "fecha_carga", "cargado_por" '
                    'FROM "material_archivos" '
                    'WHERE "material_id" = :material_id '
                    'ORDER BY "fecha_carga" DESC'
                ),
                conn,
                params={"material_id": material_id},
            ).fillna("")
    archivos = read_csv(
        MATERIAL_ARCHIVOS_PATH,
        MATERIAL_ARCHIVOS_COLUMNAS,
    )
    if archivos.empty:
        return pd.DataFrame(columns=columnas)
    vista = archivos[
        archivos["material_id"].astype(str).eq(material_id)
    ].copy()
    return vista[columnas].sort_values("fecha_carga", ascending=False)


@st.cache_data(ttl=600, show_spinner=False)
def cargar_archivo_material(archivo_id, material_id):
    if usar_postgres():
        asegurar_tabla_material_archivos()
        with get_postgres_engine().connect() as conn:
            fila = conn.execute(
                sql_text(
                    'SELECT "nombre", "tipo", "contenido_base64" '
                    'FROM "material_archivos" WHERE "id" = :archivo_id '
                    'AND "material_id" = :material_id'
                ),
                {
                    "archivo_id": str(archivo_id),
                    "material_id": str(material_id),
                },
            ).mappings().first()
        return dict(fila) if fila else {}
    archivos = read_csv(
        MATERIAL_ARCHIVOS_PATH,
        MATERIAL_ARCHIVOS_COLUMNAS,
    )
    encontrados = archivos[
        archivos["id"].astype(str).eq(str(archivo_id))
        & archivos["material_id"].astype(str).eq(str(material_id))
    ]
    return encontrados.iloc[0].to_dict() if not encontrados.empty else {}


def guardar_adjuntos_material(material_id, archivos, cargado_por):
    archivos = list(archivos or [])
    if not archivos:
        raise ValueError("Seleccioná al menos un archivo.")
    if len(archivos) > MATERIAL_ARCHIVOS_MAX_POR_CARGA:
        raise ValueError("Podés cargar hasta 5 archivos por vez.")

    existentes = cargar_adjuntos_material(str(material_id))
    if len(existentes) + len(archivos) > MATERIAL_ARCHIVOS_MAX_POR_PEDIDO:
        raise ValueError("Cada pedido admite hasta 20 archivos.")

    registros = []
    for archivo in archivos:
        contenido = archivo.getvalue()
        if len(contenido) > MATERIAL_ARCHIVO_MAX_BYTES:
            raise ValueError(f'"{archivo.name}" supera el límite de 15 MB.')
        registros.append({
            "id": f"MADJ-{uuid.uuid4().hex}",
            "material_id": str(material_id),
            "nombre": str(archivo.name),
            "tipo": str(archivo.type or "application/octet-stream"),
            "tamano": len(contenido),
            "contenido_base64": base64.b64encode(contenido).decode("ascii"),
            "fecha_carga": pd.Timestamp.now(
                tz="America/Argentina/Buenos_Aires"
            ).isoformat(),
            "cargado_por": str(cargado_por),
        })

    total_existente = pd.to_numeric(
        existentes.get("tamano", pd.Series(dtype="float64")),
        errors="coerce",
    ).fillna(0).sum()
    if (
        total_existente + sum(item["tamano"] for item in registros)
        > MATERIAL_ARCHIVOS_MAX_TOTAL_BYTES
    ):
        raise ValueError("Los archivos no pueden superar 80 MB por pedido.")

    if usar_postgres():
        asegurar_tabla_material_archivos()
        with get_postgres_engine().begin() as conn:
            conn.execute(
                sql_text(
                    'INSERT INTO "material_archivos" ('
                    '"id", "material_id", "nombre", "tipo", "tamano", '
                    '"contenido_base64", "fecha_carga", "cargado_por") '
                    'VALUES (:id, :material_id, :nombre, :tipo, :tamano, '
                    ':contenido_base64, :fecha_carga, :cargado_por)'
                ),
                registros,
            )
    else:
        actuales = read_csv(
            MATERIAL_ARCHIVOS_PATH,
            MATERIAL_ARCHIVOS_COLUMNAS,
        )
        save_csv(
            pd.concat([actuales, pd.DataFrame(registros)], ignore_index=True),
            MATERIAL_ARCHIVOS_PATH,
        )
    cargar_adjuntos_material.clear()
    cargar_archivo_material.clear()
    return len(registros)


def eliminar_adjunto_material(archivo_id, material_id):
    if usar_postgres():
        asegurar_tabla_material_archivos()
        with get_postgres_engine().begin() as conn:
            resultado = conn.execute(
                sql_text(
                    'DELETE FROM "material_archivos" '
                    'WHERE "id" = :archivo_id '
                    'AND "material_id" = :material_id'
                ),
                {
                    "archivo_id": str(archivo_id),
                    "material_id": str(material_id),
                },
            )
        if not resultado.rowcount:
            raise ValueError("No se encontró el archivo.")
    else:
        archivos = read_csv(
            MATERIAL_ARCHIVOS_PATH,
            MATERIAL_ARCHIVOS_COLUMNAS,
        )
        mascara = (
            archivos["id"].astype(str).eq(str(archivo_id))
            & archivos["material_id"].astype(str).eq(str(material_id))
        )
        if not mascara.any():
            raise ValueError("No se encontró el archivo.")
        save_csv(archivos[~mascara].copy(), MATERIAL_ARCHIVOS_PATH)
    cargar_adjuntos_material.clear()
    cargar_archivo_material.clear()


def actualizar_postgres_por_id(tabla: str, registro_id: str, cambios: dict):
    """Actualiza una sola fila sin sincronizar ni borrar el resto de la tabla."""
    engine = get_postgres_engine()
    key_col = POSTGRES_KEY_MAP.get(tabla)

    if not key_col:
        raise ValueError(f'La tabla "{tabla}" no tiene una clave configurada.')

    cambios_limpios = {
        str(campo): _normalizar_valor_postgres(valor)
        for campo, valor in cambios.items()
        if str(campo) != key_col
    }

    if not cambios_limpios:
        return

    asignaciones = ", ".join(
        f'"{campo}" = :{campo}' for campo in cambios_limpios
    )
    parametros = dict(cambios_limpios)
    parametros["_registro_id"] = str(registro_id)

    with engine.begin() as conn:
        resultado = conn.execute(
            sql_text(
                f'UPDATE "{tabla}" SET {asignaciones} '
                f'WHERE "{key_col}" = :_registro_id'
            ),
            parametros,
        )

    _limpiar_cache_postgres()

    if not resultado.rowcount:
        raise ValueError("No se encontró el registro.")

    registrar_actividad(
        "actualizar",
        tabla,
        registro_id,
        f"Campos: {', '.join(sorted(cambios_limpios))}",
    )


def eliminar_postgres_por_id(tabla: str, registro_id: str):
    """Elimina una sola fila mediante la clave configurada de la tabla."""
    engine = get_postgres_engine()
    key_col = POSTGRES_KEY_MAP.get(tabla)

    if not key_col:
        raise ValueError(f'La tabla "{tabla}" no tiene una clave configurada.')

    with engine.begin() as conn:
        resultado = conn.execute(
            sql_text(
                f'DELETE FROM "{tabla}" '
                f'WHERE "{key_col}" = :_registro_id'
            ),
            {"_registro_id": str(registro_id)},
        )

    _limpiar_cache_postgres()

    if not resultado.rowcount:
        raise ValueError("No se encontró el registro.")

    registrar_actividad("eliminar", tabla, registro_id)


def insertar_postgres_registros(
    tabla: str, registros: list[dict], ignorar_conflictos: bool = False,
):
    """Inserta filas nuevas sin leer ni reescribir la tabla completa."""
    validar_identificador_sql(tabla)
    if tabla not in set(POSTGRES_TABLE_MAP.values()):
        raise ValueError(f'Tabla no permitida: "{tabla}".')
    if not registros:
        return

    columnas = list(registros[0].keys())
    for columna in columnas:
        validar_identificador_sql(columna)
    if any(set(registro.keys()) != set(columnas) for registro in registros):
        raise ValueError("Todos los registros deben tener las mismas columnas.")

    columnas_sql = _sql_cols(columnas)
    valores_sql = ", ".join(f":{columna}" for columna in columnas)
    conflicto = (
        ' ON CONFLICT ("id") DO NOTHING'
        if ignorar_conflictos and "id" in columnas else ""
    )
    sentencia = sql_text(
        f'INSERT INTO "{tabla}" ({columnas_sql}) VALUES ({valores_sql}){conflicto}'
    )
    parametros = [
        {
            columna: _normalizar_valor_postgres(registro.get(columna, ""))
            for columna in columnas
        }
        for registro in registros
    ]

    with get_postgres_engine().begin() as conn:
        resultado = conn.execute(sentencia, parametros)

    _limpiar_cache_postgres()
    registrar_actividad(
        "crear",
        tabla,
        detalle=f"{len(registros)} fila(s)",
    )
    return max(0, int(resultado.rowcount or 0))


def guardar_postgres(df: pd.DataFrame, tabla: str):
    validar_identificador_sql(tabla)
    if tabla not in set(POSTGRES_TABLE_MAP.values()):
        raise ValueError(f'Tabla no permitida: "{tabla}".')

    engine = get_postgres_engine()

    clean = df.copy().fillna("")
    clean.columns = [str(c) for c in clean.columns]

    key_col = POSTGRES_KEY_MAP.get(tabla)

    if clean.empty:
        with engine.begin() as conn:
            conn.execute(sql_text(f'DELETE FROM "{tabla}"'))
        _limpiar_cache_postgres()
        return

    # Si no tenemos clave confiable, hacemos reemplazo preservando estructura/índices:
    # DELETE + append, en vez de DROP/CREATE con if_exists="replace".
    if not key_col or key_col not in clean.columns:
        raise ValueError(f'No se puede guardar "{tabla}" sin su clave primaria configurada.')

    clean[key_col] = clean[key_col].astype(str).str.strip()
    clean = clean[clean[key_col] != ""].copy()
    clean = clean.drop_duplicates(subset=[key_col], keep="last")

    columnas = list(clean.columns)

    try:
        with engine.begin() as conn:
            try:
                actual = pd.read_sql(sql_text(f'SELECT * FROM "{tabla}"'), conn).fillna("")
            except Exception:
                # Tabla inexistente: crearla una sola vez.
                clean.to_sql(tabla, conn, if_exists="replace", index=False, method="multi", chunksize=500)
                _limpiar_cache_postgres()
                return

            if key_col not in actual.columns:
                raise ValueError(f'La tabla "{tabla}" no contiene la clave "{key_col}".')

            actual = actual.copy().fillna("")
            actual.columns = [str(c) for c in actual.columns]
            actual[key_col] = actual[key_col].astype(str).str.strip()

            # Asegurar columnas nuevas si aparecieron en la app.
            for col in columnas:
                if col not in actual.columns:
                    validar_identificador_sql(col)
                    conn.execute(sql_text(f'ALTER TABLE "{tabla}" ADD COLUMN "{col}" TEXT'))
                    actual[col] = ""

            actual_idx = actual.drop_duplicates(subset=[key_col], keep="last").set_index(key_col, drop=False)
            claves_nuevas = set(clean[key_col].astype(str).tolist())
            claves_actuales = set(actual_idx.index.astype(str).tolist())

            # Deletes: necesario para que baja de clientes/usuarios funcione sin reescribir todo.
            claves_a_borrar = claves_actuales - claves_nuevas
            for clave in claves_a_borrar:
                conn.execute(
                    sql_text(f'DELETE FROM "{tabla}" WHERE "{key_col}" = :key_value'),
                    {"key_value": clave},
                )

            insert_cols_sql = _sql_cols(columnas)
            insert_vals_sql = ", ".join([f":{c}" for c in columnas])
            insert_sql = sql_text(
                f'INSERT INTO "{tabla}" ({insert_cols_sql}) VALUES ({insert_vals_sql})'
            )

            update_cols = [c for c in columnas if c != key_col]
            update_set_sql = ", ".join([f'"{c}" = :{c}' for c in update_cols])
            update_sql = sql_text(
                f'UPDATE "{tabla}" SET {update_set_sql} WHERE "{key_col}" = :{key_col}'
            )

            inserts = 0
            updates = 0

            for _, row in clean.iterrows():
                params = {col: _normalizar_valor_postgres(row.get(col, "")) for col in columnas}
                clave = params[key_col]

                if clave not in claves_actuales:
                    conn.execute(insert_sql, params)
                    inserts += 1
                else:
                    row_actual = actual_idx.loc[clave]
                    if _filas_distintas(params, row_actual, columnas):
                        conn.execute(update_sql, params)
                        updates += 1

            # print útil en terminal local, no molesta en Streamlit Cloud.
            print(f"[Postgres smart save] {tabla}: inserts={inserts}, updates={updates}, deletes={len(claves_a_borrar)}")

    except Exception:
        LOGGER.exception("Falló el guardado transaccional de la tabla %s", tabla)
        raise

    _limpiar_cache_postgres()


COLOR_NAVY = "#244777"
COLOR_BLUE = "#234579"
COLOR_TEAL = "#0788A6"
COLOR_TEAL_DARK = "#066478"
COLOR_BG = "#F6F8FB"
COLOR_CARD = "#FFFFFF"
COLOR_TEXT = "#172033"
COLOR_MUTED = "#667085"

USERS = {
    "alan": {
        "password": "alan_admin_2026",
        "role": "admin_general",
        "name": "Alan Moreno",
        "cliente": "",
    },
    "equipo": {
        "password": "equipo_am_2026",
        "role": "equipo",
        "name": "Equipo AM",
        "cliente": "",
    },
    "cliente_ritual": {
        "password": "ritual_2026",
        "role": "cliente",
        "name": "Ritual",
        "cliente": "Ritual Medicina Estética",
    },
    "cliente_ezca": {
        "password": "ezca_2026",
        "role": "cliente",
        "name": "EZCA",
        "cliente": "EZCA Premoldeados",
    },
}


def logo_sidebar_path():
    p = ASSETS_DIR / "isologo B.png"
    return p if p.exists() else None



def img_to_base64(path):
    try:
        data = Path(path).read_bytes()
        return base64.b64encode(data).decode("utf-8")
    except Exception:
        return ""


# ============================================================
# Estilos
# ============================================================

st.markdown(
    f"""
    <style>
        .stApp {{
            background: {COLOR_BG};
        }}

        section[data-testid="stSidebar"] {{
            background: linear-gradient(180deg, {COLOR_NAVY} 0%, #14315B 100%);
        }}

        section[data-testid="stSidebar"] * {{
            color: white !important;
        }}

        section[data-testid="stSidebar"] div[data-baseweb="select"] > div {{
            background: rgba(255, 255, 255, 0.12) !important;
            border-color: rgba(255, 255, 255, 0.34) !important;
        }}

        section[data-testid="stSidebar"] div[data-baseweb="select"] > div:hover {{
            background: rgba(255, 255, 255, 0.18) !important;
            border-color: rgba(255, 255, 255, 0.52) !important;
        }}

        .main-title {{
            font-size: 2.1rem;
            font-weight: 800;
            color: {COLOR_BLUE};
            margin-bottom: 0;
        }}

        .subtitle {{
            color: {COLOR_MUTED};
            font-size: 1rem;
            margin-top: -0.35rem;
            margin-bottom: 1.5rem;
        }}

        .am-card {{
            background: {COLOR_CARD};
            border: 1px solid #E5E7EB;
            border-radius: 18px;
            padding: 22px 24px;
            box-shadow: 0 8px 24px rgba(16, 24, 40, 0.04);
        }}

        .metric-card {{
            background: {COLOR_CARD};
            border: 1px solid #E5E7EB;
            border-radius: 18px;
            padding: 20px 22px;
            min-height: 130px;
            box-shadow: 0 8px 24px rgba(16, 24, 40, 0.04);
        }}

        .metric-label {{
            font-size: 0.9rem;
            color: {COLOR_MUTED};
            font-weight: 600;
        }}

        .metric-value {{
            font-size: 2.1rem;
            line-height: 1.1;
            color: {COLOR_TEXT};
            font-weight: 800;
        }}

        .metric-foot {{
            font-size: 0.85rem;
            color: {COLOR_TEAL};
            font-weight: 600;
        }}

        .status {{
            display: inline-block;
            padding: 4px 10px;
            border-radius: 999px;
            font-size: 0.78rem;
            font-weight: 700;
        }}

        .status-pendiente {{
            background: #FFF4D6;
            color: #B7791F;
        }}

        .status-aprobado {{
            background: #DFF7E8;
            color: #177245;
        }}

        .status-revision {{
            background: #E0F2FE;
            color: #075985;
        }}

        .status-programado {{
            background: #EEF2FF;
            color: #3730A3;
        }}

        .status-publicado {{
            background: #E8F5E9;
            color: #1B5E20;
        }}

        .small-note {{
            font-size: 0.85rem;
            color: {COLOR_MUTED};
        }}

        div[data-testid="stMetric"] {{
            background: white;
            border: 1px solid #E5E7EB;
            border-radius: 16px;
            padding: 16px;
            box-shadow: 0 8px 24px rgba(16, 24, 40, 0.04);
        }}

        div.stButton > button {{
            border-radius: 12px;
            border: 1px solid {COLOR_TEAL};
            color: white;
            background: {COLOR_TEAL};
            font-weight: 700;
        }}

        div.stButton > button:hover {{
            background: {COLOR_TEAL_DARK};
            border: 1px solid {COLOR_TEAL_DARK};
            color: white;
        }}

        .module-hero {{
            position: relative;
            overflow: hidden;
            margin: 0 0 28px 0;
            padding: 28px 32px;
            border-radius: 24px;
            color: #FFFFFF;
            background:
                radial-gradient(circle at 92% 18%, rgba(255,255,255,.18), transparent 24%),
                linear-gradient(135deg, #244777 0%, #087f9c 72%, #09a2a7 100%);
            box-shadow: 0 18px 45px rgba(36, 71, 119, 0.18);
        }}

        .module-hero-eyebrow {{
            margin-bottom: 7px;
            color: rgba(255,255,255,.76);
            font-size: .76rem;
            font-weight: 800;
            letter-spacing: .11em;
            text-transform: uppercase;
        }}

        .module-hero-title {{
            max-width: 780px;
            font-size: 1.9rem;
            line-height: 1.08;
            font-weight: 900;
            letter-spacing: -.035em;
        }}

        .module-hero-description {{
            max-width: 760px;
            margin-top: 9px;
            color: rgba(255,255,255,.86);
            font-size: .98rem;
            line-height: 1.5;
        }}

        .module-hero-chips {{
            display: flex;
            flex-wrap: wrap;
            gap: 8px;
            margin-top: 20px;
        }}

        .module-hero-chip {{
            padding: 7px 11px;
            border: 1px solid rgba(255,255,255,.26);
            border-radius: 999px;
            background: rgba(255,255,255,.12);
            color: #FFFFFF;
            font-size: .78rem;
            font-weight: 750;
            backdrop-filter: blur(6px);
        }}

        /* Checklist interno: filas compactas sin afectar otros botones. */
        div[class*="st-key-abrir_edicion_check_"] {{
            margin-bottom: -0.65rem;
        }}

        div[class*="st-key-abrir_edicion_check_"] button {{
            min-height: 2rem !important;
            padding: 0.15rem 0.55rem !important;
            justify-content: flex-start;
            text-align: left;
        }}

        div[class*="st-key-check_detalle_"],
        div[class*="st-key-texto_check_detalle_"],
        div[class*="st-key-eliminar_check_"] {{
            margin-bottom: -0.65rem;
        }}

        div[class*="st-key-eliminar_check_"] button {{
            min-height: 2rem !important;
            padding: 0.15rem 0.35rem !important;
        }}

        @media (max-width: 768px) {{
            .block-container {{
                padding-top: 1rem;
                padding-left: 0.75rem;
                padding-right: 0.75rem;
                padding-bottom: 3rem;
            }}

            .main-title {{
                font-size: 1.65rem;
                line-height: 1.15;
            }}

            .subtitle {{
                font-size: 0.92rem;
                margin-bottom: 1rem;
            }}

            .am-card, .metric-card {{
                padding: 14px 15px;
                border-radius: 14px;
            }}

            .module-hero {{
                padding: 22px 20px;
                border-radius: 18px;
            }}

            .module-hero-title {{
                font-size: 1.55rem;
            }}

            div.stButton > button {{
                min-height: 44px;
                width: 100%;
            }}

            div[data-testid="stMetric"] {{
                padding: 12px;
            }}

            div[data-testid="stDataFrame"] {{
                max-width: 100%;
                overflow-x: auto;
            }}

            textarea, input {{
                font-size: 16px !important;
            }}
        }}
    </style>
    """,
    unsafe_allow_html=True,
)

# ============================================================
# Utilidades de datos
# ============================================================

def ensure_data_dir():
    DATA_DIR.mkdir(exist_ok=True)
    ASSETS_DIR.mkdir(exist_ok=True)


def perf_log(nombre, inicio):
    try:
        duracion = time.perf_counter() - inicio
        limite = float(os.getenv("SLOW_OPERATION_SECONDS", "1.0"))
        if duracion >= limite:
            LOGGER.warning("Operación lenta %s: %.3fs", nombre, duracion)
        elif os.getenv("PERF_DEBUG", "0") == "1":
            LOGGER.info("[PERF] %s: %.3fs", nombre, duracion)
    except Exception:
        pass


def perf_start():
    try:
        return time.perf_counter()
    except Exception:
        return 0


def registrar_actividad(
    accion: str,
    recurso: str,
    registro_id: str = "",
    detalle: str = "",
):
    """Registra acciones de negocio sin cargar el historial en memoria."""
    username = str(st.session_state.get("username", "")).strip()
    if not username:
        return

    evento = crear_evento_actividad(
        usuario=username,
        nombre=st.session_state.get("name", ""),
        role=st.session_state.get("role", ""),
        cliente=st.session_state.get("cliente", ""),
        accion=accion,
        recurso=recurso,
        registro_id=registro_id,
        detalle=detalle,
    )

    try:
        if usar_postgres():
            global _ACTIVIDAD_TABLE_READY
            engine = get_postgres_engine()
            with engine.begin() as conn:
                if not _ACTIVIDAD_TABLE_READY:
                    conn.execute(sql_text(
                        'CREATE TABLE IF NOT EXISTS "actividad" ('
                        '"id" TEXT PRIMARY KEY, "fecha_hora" TEXT, '
                        '"usuario" TEXT, "nombre" TEXT, "role" TEXT, '
                        '"cliente" TEXT, "accion" TEXT, "recurso" TEXT, '
                        '"registro_id" TEXT, "detalle" TEXT)'
                    ))
                    conn.execute(sql_text(
                        'CREATE INDEX IF NOT EXISTS "idx_actividad_fecha" '
                        'ON "actividad" ("fecha_hora" DESC)'
                    ))
                    _ACTIVIDAD_TABLE_READY = True
                conn.execute(sql_text(
                    'INSERT INTO "actividad" ('
                    '"id", "fecha_hora", "usuario", "nombre", "role", '
                    '"cliente", "accion", "recurso", "registro_id", "detalle"'
                    ') VALUES ('
                    ':id, :fecha_hora, :usuario, :nombre, :role, :cliente, '
                    ':accion, :recurso, :registro_id, :detalle)'
                ), evento)
        else:
            if ACTIVIDAD_PATH.exists():
                actual = pd.read_csv(ACTIVIDAD_PATH, dtype=str).fillna("")
            else:
                actual = pd.DataFrame(columns=ACTIVIDAD_COLUMNS)
            escribir_csv_atomico(
                pd.concat([actual, pd.DataFrame([evento])], ignore_index=True),
                ACTIVIDAD_PATH,
            )
    except Exception:
        LOGGER.exception("No se pudo registrar actividad: %s %s", accion, recurso)


def cargar_actividad(limit: int = 200) -> pd.DataFrame:
    limit = max(1, min(int(limit), 500))
    if usar_postgres():
        try:
            with get_postgres_engine().connect() as conn:
                df = pd.read_sql(
                    sql_text(
                        'SELECT * FROM "actividad" '
                        'ORDER BY "fecha_hora" DESC LIMIT :limit'
                    ),
                    conn,
                    params={"limit": limit},
                )
            return normalizar_df_para_columnas(df.fillna(""), ACTIVIDAD_COLUMNS)
        except Exception:
            return pd.DataFrame(columns=ACTIVIDAD_COLUMNS)

    if not ACTIVIDAD_PATH.exists():
        return pd.DataFrame(columns=ACTIVIDAD_COLUMNS)

    try:
        df = pd.read_csv(ACTIVIDAD_PATH, dtype=str).fillna("")
        return normalizar_df_para_columnas(
            df.tail(limit).iloc[::-1].reset_index(drop=True),
            ACTIVIDAD_COLUMNS,
        )
    except Exception:
        LOGGER.exception("No se pudo cargar el historial local")
        return pd.DataFrame(columns=ACTIVIDAD_COLUMNS)


@st.cache_data(ttl=120, show_spinner=False)
def cargar_alertas_operativas() -> dict:
    alertas = {
        "tareas_vencidas": 0,
        "aprobaciones_pendientes": 0,
        "materiales_pendientes": 0,
    }

    if usar_postgres():
        try:
            consulta = sql_text(
                "SELECT "
                "(SELECT COUNT(*) FROM \"tareas\" "
                " WHERE COALESCE(\"estado\", '') <> 'Finalizada' "
                " AND COALESCE(\"fecha_limite\", '') <> '' "
                " AND \"fecha_limite\" < TO_CHAR(CURRENT_DATE, 'YYYY-MM-DD')) "
                "AS tareas_vencidas, "
                "(SELECT COUNT(*) FROM \"contenidos\" "
                " WHERE LOWER(COALESCE(\"estado\", '')) IN "
                " ('pendiente', 'pendiente de aprobación', 'en revisión', 'a aprobar')) "
                "AS aprobaciones_pendientes, "
                "(SELECT COUNT(*) FROM \"materiales\" "
                " WHERE LOWER(COALESCE(\"estado\", '')) IN "
                " ('pendiente', 'solicitado', 'faltante', 'a enviar')) "
                "AS materiales_pendientes"
            )
            with get_postgres_engine().connect() as conn:
                fila = conn.execute(consulta).mappings().one()
            return {clave: int(fila.get(clave, 0) or 0) for clave in alertas}
        except Exception:
            LOGGER.exception("No se pudieron cargar las alertas operativas")
            return alertas

    tareas = read_csv(TAREAS_PATH, columnas_tareas_internas())
    contenidos = load_contenidos()
    materiales = load_materiales()

    if not tareas.empty:
        fechas = pd.to_datetime(tareas.get("fecha_limite", ""), errors="coerce")
        estados = tareas.get("estado", "").astype(str)
        alertas["tareas_vencidas"] = int(
            ((fechas.dt.date < date.today()) & estados.ne("Finalizada")).sum()
        )

    for df, clave, estados_alerta in [
        (
            contenidos,
            "aprobaciones_pendientes",
            {"pendiente", "pendiente de aprobación", "en revisión", "a aprobar"},
        ),
        (
            materiales,
            "materiales_pendientes",
            {"pendiente", "solicitado", "faltante", "a enviar"},
        ),
    ]:
        if df is not None and not df.empty and "estado" in df.columns:
            alertas[clave] = int(
                df["estado"].astype(str).str.lower().isin(estados_alerta).sum()
            )

    return alertas


@st.cache_data(ttl=120, show_spinner=False)
def cargar_dashboard_admin() -> tuple[pd.DataFrame, dict]:
    """Carga clientes y alertas del inicio en un solo viaje a PostgreSQL."""
    if not usar_postgres():
        return load_clientes(), cargar_alertas_operativas()

    consulta = sql_text(
        "WITH alertas AS (SELECT "
        "(SELECT COUNT(*) FROM \"tareas\" "
        " WHERE COALESCE(\"estado\", '') <> 'Finalizada' "
        " AND COALESCE(\"fecha_limite\", '') <> '' "
        " AND \"fecha_limite\" < TO_CHAR(CURRENT_DATE, 'YYYY-MM-DD')) "
        "AS _tareas_vencidas, "
        "(SELECT COUNT(*) FROM \"contenidos\" "
        " WHERE LOWER(COALESCE(\"estado\", '')) IN "
        " ('pendiente', 'pendiente de aprobación', 'en revisión', 'a aprobar')) "
        "AS _aprobaciones_pendientes, "
        "(SELECT COUNT(*) FROM \"materiales\" "
        " WHERE LOWER(COALESCE(\"estado\", '')) IN "
        " ('pendiente', 'solicitado', 'faltante', 'a enviar')) "
        "AS _materiales_pendientes) "
        "SELECT c.*, a.* FROM alertas a LEFT JOIN \"clientes\" c ON TRUE"
    )
    with get_postgres_engine().connect() as conn:
        combinado = pd.read_sql(consulta, conn).fillna("")

    alertas = {
        "tareas_vencidas": 0,
        "aprobaciones_pendientes": 0,
        "materiales_pendientes": 0,
    }
    if not combinado.empty:
        primera = combinado.iloc[0]
        alertas = {
            "tareas_vencidas": int(primera.get("_tareas_vencidas", 0) or 0),
            "aprobaciones_pendientes": int(
                primera.get("_aprobaciones_pendientes", 0) or 0
            ),
            "materiales_pendientes": int(
                primera.get("_materiales_pendientes", 0) or 0
            ),
        }

    columnas_alerta = [col for col in combinado.columns if col.startswith("_")]
    clientes = combinado.drop(columns=columnas_alerta, errors="ignore")
    if "cliente" in clientes.columns:
        clientes = clientes[clientes["cliente"].astype(str).str.strip() != ""]
    return clientes.reset_index(drop=True), alertas


def read_csv(path: Path, columns: list[str]) -> pd.DataFrame:
    ensure_data_dir()

    tabla = tabla_postgres_para_path(path)

    if usar_postgres() and tabla:
        return leer_postgres(tabla, columns)

    if not path.exists():
        return pd.DataFrame(columns=columns)

    try:
        df = pd.read_csv(path, dtype=str).fillna("")
    except Exception:
        LOGGER.exception("No se pudo leer el CSV %s", path)
        return pd.DataFrame(columns=columns)

    return normalizar_df_para_columnas(df, columns)


def read_csv_cliente(path: Path, columns: list[str], cliente: str) -> pd.DataFrame:
    ensure_data_dir()

    if not cliente:
        return read_csv(path, columns)

    tabla = tabla_postgres_para_path(path)

    if usar_postgres() and tabla:
        return leer_postgres_cliente(tabla, columns, cliente)

    df = read_csv(path, columns)

    if df.empty or "cliente" not in df.columns:
        return df

    return df[df["cliente"].astype(str) == str(cliente)].copy()


@st.cache_data(ttl=600, show_spinner=False)
def contar_postgres_cacheada(tabla: str) -> int:
    engine = get_postgres_engine()

    with engine.connect() as conn:
        result = conn.execute(sql_text(f'SELECT COUNT(*) FROM "{tabla}"')).scalar()

    try:
        return int(result or 0)
    except Exception:
        return 0


def contar_registros(path: Path, columns=None) -> int:
    tabla = tabla_postgres_para_path(path)

    if usar_postgres() and tabla:
        try:
            return contar_postgres_cacheada(tabla)
        except Exception:
            LOGGER.exception(
                "No se pudo contar la tabla PostgreSQL %s",
                tabla,
            )
            return 0

    try:
        df = read_csv(path, columns or [])
        return len(df)
    except Exception:
        LOGGER.exception("No se pudo contar registros de %s", path)
        return 0


@st.cache_data(ttl=600, show_spinner=False)
def leer_postgres_preview_cacheada(tabla: str, columns_tuple: tuple, limit: int, cliente: str = "") -> pd.DataFrame:
    columns = list(columns_tuple) if columns_tuple else []
    limit = int(limit or 80)

    if tabla in POSTGRES_CORE_TABLES and not cliente:
        df = leer_postgres_core_tabla(tabla, columns)
        return df.head(limit).copy()

    engine = get_postgres_engine()
    seleccion = _sql_cols(columns) if tabla == "reportes" and columns else "*"

    with engine.connect() as conn:
        if cliente:
            df = pd.read_sql(
                sql_text(
                    f'SELECT {seleccion} FROM "{tabla}" '
                    'WHERE cliente = :cliente LIMIT :limit'
                ),
                conn,
                params={"cliente": cliente, "limit": limit},
            )
        else:
            df = pd.read_sql(
                sql_text(f'SELECT {seleccion} FROM "{tabla}" LIMIT :limit'),
                conn,
                params={"limit": limit},
            )

    return normalizar_df_para_columnas(df, columns)


def read_csv_preview(path: Path, columns: list[str], limit: int = 80, cliente: str = "") -> pd.DataFrame:
    inicio_perf = perf_start()
    tabla = tabla_postgres_para_path(path)

    if usar_postgres() and tabla:
        try:
            df = leer_postgres_preview_cacheada(tabla, tuple(columns or []), int(limit), str(cliente or ""))
            perf_log(f"preview {tabla} cliente={cliente or '-'} filas={len(df)}", inicio_perf)
            return df
        except Exception:
            LOGGER.exception(
                "No se pudo obtener preview tabla=%s cliente=%s",
                tabla,
                cliente,
            )
            perf_log(f"preview ERROR {tabla} cliente={cliente or '-'}", inicio_perf)
            return pd.DataFrame(columns=columns)

    df = read_csv_cliente(path, columns, cliente) if cliente else read_csv(path, columns)
    df = df.head(limit).copy()
    perf_log(f"preview CSV {Path(path).name} cliente={cliente or '-'} filas={len(df)}", inicio_perf)
    return df


def save_csv(df: pd.DataFrame, path: Path):
    ensure_data_dir()

    tabla = tabla_postgres_para_path(path)

    if usar_postgres() and tabla:
        guardar_postgres(df, tabla)
        registrar_actividad(
            "guardar",
            tabla,
            detalle=f"{len(df)} fila(s)",
        )
        return

    escribir_csv_atomico(df, path)
    registrar_actividad(
        "guardar",
        Path(path).stem,
        detalle=f"{len(df)} fila(s)",
    )


def seed_data():
    ensure_data_dir()

    if not CLIENTES_PATH.exists():
        clientes = pd.DataFrame([
            {
                "cliente": "Ritual Medicina Estética",
                "rubro": "Medicina estética",
                "estado": "Activo",
                "plan": "Gestión digital + pauta",
                "responsable_am": "Alan",
                "fecha_inicio": "2026-07-01",
                "notas": "Foco en cosmiatría, tratamientos, jornadas y contenido humano.",
            },
            {
                "cliente": "EZCA Premoldeados",
                "rubro": "Construcción / premoldeados",
                "estado": "Activo",
                "plan": "Contenido + branding",
                "responsable_am": "Alan",
                "fecha_inicio": "2026-07-01",
                "notas": "Foco en autoridad técnica, escaleras premoldeadas y humanización.",
            },
        ])
        save_csv(clientes, CLIENTES_PATH)

    if not CONTENIDOS_PATH.exists():
        contenidos = pd.DataFrame([
            {
                "id": "CON-001",
                "cliente": "Ritual Medicina Estética",
                "fecha": "2026-08-05",
                "canal": "Instagram",
                "formato": "Reel",
                "tema": "Beneficios de limpieza facial profunda",
                "objetivo": "Educar y generar consultas",
                "copy": "Una piel luminosa empieza con una limpieza profesional. En Ritual cuidamos tu piel con protocolos personalizados.",
                "link_canva": "https://www.canva.com/",
                "estado": "Pendiente de aprobación",
                "comentario_cliente": "",
            },
            {
                "id": "CON-002",
                "cliente": "Ritual Medicina Estética",
                "fecha": "2026-08-08",
                "canal": "Instagram",
                "formato": "Historia",
                "tema": "Turnos disponibles",
                "objetivo": "Conversión suave",
                "copy": "Esta semana abrimos nuevos turnos para tratamientos faciales. Escribinos y te asesoramos.",
                "link_canva": "https://www.canva.com/",
                "estado": "En diseño",
                "comentario_cliente": "",
            },
            {
                "id": "CON-003",
                "cliente": "EZCA Premoldeados",
                "fecha": "2026-08-06",
                "canal": "Instagram",
                "formato": "Carrusel",
                "tema": "¿Por qué elegir escaleras premoldeadas?",
                "objetivo": "Autoridad técnica",
                "copy": "Menos tiempo de obra, precisión dimensional y calidad constante.",
                "link_canva": "https://www.canva.com/",
                "estado": "Aprobado",
                "comentario_cliente": "",
            },
        ])
        save_csv(contenidos, CONTENIDOS_PATH)

    if not MATERIALES_PATH.exists():
        materiales = pd.DataFrame([
            {
                "id": "MAT-001",
                "cliente": "Ritual Medicina Estética",
                "solicitud": "Grabar video corto explicando qué es la cosmiatría",
                "responsable_cliente": "Leyla",
                "fecha_limite": "2026-08-04",
                "estado": "Solicitado",
                "observacion": "Formato vertical, 30 segundos, hablando a cámara.",
            },
            {
                "id": "MAT-002",
                "cliente": "EZCA Premoldeados",
                "solicitud": "Enviar fotos de obra y proceso de instalación",
                "responsable_cliente": "Equipo EZCA",
                "fecha_limite": "2026-08-07",
                "estado": "Pendiente",
                "observacion": "Ideal fotos horizontales y verticales.",
            },
        ])
        save_csv(materiales, MATERIALES_PATH)

    if not CAMPANIAS_PATH.exists():
        campanias = pd.DataFrame([
            {
                "id": "ADS-001",
                "cliente": "Ritual Medicina Estética",
                "campania": "Jornada estética agosto",
                "plataforma": "Meta Ads",
                "objetivo": "Mensajes",
                "presupuesto": 150000,
                "estado": "Activa",
                "leads": 28,
                "costo_por_lead": 5357,
                "observacion": "Campaña orientada a consultas por WhatsApp.",
            },
            {
                "id": "ADS-002",
                "cliente": "EZCA Premoldeados",
                "campania": "Reconocimiento de marca",
                "plataforma": "Meta Ads",
                "objetivo": "Alcance",
                "presupuesto": 80000,
                "estado": "Planificada",
                "leads": 0,
                "costo_por_lead": 0,
                "observacion": "Pendiente aprobación de creatividades.",
            },
        ])
        save_csv(campanias, CAMPANIAS_PATH)

    if not REPORTES_PATH.exists():
        reportes = pd.DataFrame([
            {
                "id": "REP-001",
                "cliente": "Ritual Medicina Estética",
                "mes": "Julio 2026",
                "alcance": 24800,
                "interacciones": 3200,
                "consultas": 76,
                "inversion": 150000,
                "estado": "Disponible",
                "que_funciono": "Contenido educativo y videos humanos tuvieron mejor respuesta.",
                "proximo_foco": "Reforzar jornadas, testimonios y llamados suaves a consulta.",
            },
            {
                "id": "REP-002",
                "cliente": "EZCA Premoldeados",
                "mes": "Julio 2026",
                "alcance": 9300,
                "interacciones": 840,
                "consultas": 11,
                "inversion": 0,
                "estado": "En armado",
                "que_funciono": "Contenido técnico e institucional.",
                "proximo_foco": "Mostrar obras, procesos y ventajas diferenciales.",
            },
        ])
        save_csv(reportes, REPORTES_PATH)

    if not TAREAS_PATH.exists():
        tareas = pd.DataFrame([
            {
                "id": "TAR-001",
                "cliente": "Ritual Medicina Estética",
                "tarea": "Diseñar carrusel de limpieza facial",
                "responsable_am": "Diseño",
                "prioridad": "Alta",
                "estado": "En diseño",
                "fecha_limite": "2026-08-03",
            },
            {
                "id": "TAR-002",
                "cliente": "EZCA Premoldeados",
                "tarea": "Armar calendario de contenidos de agosto",
                "responsable_am": "Alan",
                "prioridad": "Media",
                "estado": "Pendiente",
                "fecha_limite": "2026-08-05",
            },
        ])
        save_csv(tareas, TAREAS_PATH)


def load_clientes():
    return read_csv(
        CLIENTES_PATH,
        [
            "cliente",
            "rubro",
            "estado",
            "plan",
            "responsable_am",
            "fecha_inicio",
            "servicio_digital",
            "servicio_consultoria",
            "servicio_contabilidad",
            "notas",
        ],
    )


def load_contenidos(cliente=""):
    columns = [
        "id",
        "cliente",
        "fecha",
        "canal",
        "formato",
        "tema",
        "objetivo",
        "copy",
        "link_canva",
        "estado",
        "comentario_cliente",
    ]

    if cliente:
        return read_csv_cliente(CONTENIDOS_PATH, columns, cliente)

    return read_csv(CONTENIDOS_PATH, columns)


def columnas_materiales_completas():
    return [
        "id",
        "cliente",
        "solicitud",
        "responsable_cliente",
        "fecha_limite",
        "estado",
        "observacion",
        "formato_sugerido",
        "referencia",
        "link_entrega",
        "medio_envio",
        "comentario_cliente",
        "fecha_envio_cliente",
        "observacion_am",
        "fecha_carga",
        "creado_por",
        "fecha_actualizacion",
        "actualizado_por",
    ]


def load_materiales(cliente=""):
    columns = columnas_materiales_completas()

    if cliente:
        return read_csv_cliente(MATERIALES_PATH, columns, cliente)

    return read_csv(MATERIALES_PATH, columns)



def load_campanias(cliente=""):
    columns = [
        "id",
        "cliente",
        "campania",
        "plataforma",
        "objetivo",
        "presupuesto",
        "estado",
        "leads",
        "costo_por_lead",
        "observacion",
    ]

    if cliente:
        return read_csv_cliente(CAMPANIAS_PATH, columns, cliente)

    return read_csv(CAMPANIAS_PATH, columns)


def load_reportes(cliente=""):
    columns = [
        "id",
        "cliente",
        "mes",
        "alcance",
        "interacciones",
        "consultas",
        "inversion",
        "estado",
        "que_funciono",
        "proximo_foco",
        "pdf_nombre",
        "pdf_tipo",
        "fecha_carga",
        "cargado_por",
    ]

    if cliente:
        return read_csv_cliente(REPORTES_PATH, columns, cliente)

    return read_csv(REPORTES_PATH, columns)


@st.cache_data(ttl=600, show_spinner=False)
def cargar_archivo_reporte(reporte_id: str) -> dict:
    """Obtiene el PDF únicamente cuando el usuario prepara su descarga."""
    reporte_id = str(reporte_id).strip()
    if not reporte_id:
        return {}

    if usar_postgres():
        with get_postgres_engine().connect() as conn:
            row = conn.execute(
                sql_text(
                    'SELECT "pdf_nombre", "pdf_tipo", "pdf_base64" '
                    'FROM "reportes" WHERE "id" = :reporte_id LIMIT 1'
                ),
                {"reporte_id": reporte_id},
            ).mappings().first()
        return dict(row) if row else {}

    reportes = read_csv(REPORTES_PATH, columnas_reportes_completas())
    if reportes.empty or "id" not in reportes.columns:
        return {}
    encontrados = reportes[reportes["id"].astype(str) == reporte_id]
    return encontrados.iloc[0].to_dict() if not encontrados.empty else {}



def load_tareas(cliente=""):
    columns = [
        "id",
        "cliente",
        "tarea",
        "descripcion",
        "responsable_am",
        "prioridad",
        "estado",
        "fecha_limite",
        "comentarios",
        "fecha_carga",
        "creado_por",
        "fecha_actualizacion",
        "actualizado_por",
    ]

    if cliente:
        return read_csv_cliente(TAREAS_PATH, columns, cliente)

    return read_csv(TAREAS_PATH, columns)



def load_data():
    return (
        load_clientes(),
        load_contenidos(),
        load_materiales(),
        load_campanias(),
        load_reportes(),
        load_tareas(),
    )


def filter_cliente(df: pd.DataFrame, cliente: str) -> pd.DataFrame:
    if not cliente or df.empty or "cliente" not in df.columns:
        return df.copy()
    return df[df["cliente"].astype(str) == cliente].copy()


def money(x):
    try:
        return f"${float(x):,.0f}".replace(",", ".")
    except Exception:
        return "$0"


def status_badge(status: str):
    s = str(status)
    cls = "status-revision"
    if "Pendiente" in s or "Solicitado" in s:
        cls = "status-pendiente"
    elif "Aprobado" in s or "Disponible" in s:
        cls = "status-aprobado"
    elif "Programado" in s:
        cls = "status-programado"
    elif "Publicado" in s:
        cls = "status-publicado"
    elif "diseño" in s.lower() or "revisión" in s.lower() or "armado" in s.lower():
        cls = "status-revision"

    return f'<span class="status {cls}">{html.escape(s)}</span>'


# ============================================================
# Login
# ============================================================


def ensure_users_file():
    DATA_DIR.mkdir(exist_ok=True)

    if USUARIOS_PATH.exists():
        return

    rows = [
        {
            "username": "alan",
            "password": "alan_admin_2026",
            "role": "admin",
            "name": "Alan Moreno",
            "cliente": "",
            "activo": "Sí",
        },
        {
            "username": "equipo",
            "password": "equipo_am_2026",
            "role": "equipo",
            "name": "Equipo AM",
            "cliente": "",
            "activo": "Sí",
        },
        {
            "username": "cliente_ritual",
            "password": "ritual_2026",
            "role": "cliente",
            "name": "Ritual",
            "cliente": "Ritual Medicina Estética",
            "activo": "Sí",
        },
        {
            "username": "cliente_ezca",
            "password": "ezca_2026",
            "role": "cliente",
            "name": "EZCA",
            "cliente": "EZCA Premoldeados",
            "activo": "Sí",
        },
    ]

    escribir_csv_atomico(pd.DataFrame(rows), USUARIOS_PATH)


@st.cache_resource
def asegurar_idioma_usuarios_postgres():
    if not usar_postgres():
        return

    with get_postgres_engine().begin() as conn:
        conn.execute(
            sql_text(
                'ALTER TABLE "usuarios" '
                'ADD COLUMN IF NOT EXISTS "idioma" text'
            )
        )


def load_users_df():
    ensure_users_file()

    asegurar_idioma_usuarios_postgres()

    required_cols = ["username", "password", "role", "name", "cliente", "activo", "idioma"]
    df = read_csv(USUARIOS_PATH, required_cols).fillna("")

    for col in required_cols:
        if col not in df.columns:
            df[col] = ""

    df["activo"] = df["activo"].replace({"": "Sí"})
    df["idioma"] = df["idioma"].apply(normalize_language)

    return df[required_cols]


def save_users_df(df):
    required_cols = ["username", "password", "role", "name", "cliente", "activo", "idioma"]

    clean = df.copy().fillna("")

    for col in required_cols:
        if col not in clean.columns:
            clean[col] = ""

    clean = clean[required_cols]
    clean["username"] = clean["username"].astype(str).str.strip()
    clean["role"] = clean["role"].astype(str).str.strip()
    clean["activo"] = clean["activo"].astype(str).str.strip()
    clean["idioma"] = clean["idioma"].apply(normalize_language)

    clean = clean[clean["username"] != ""]
    clean = clean.drop_duplicates(subset=["username"], keep="last")

    save_csv(clean, USUARIOS_PATH)


def load_users():
    df = load_users_df()

    users = {}

    for _, row in df.iterrows():
        username = str(row.get("username", "")).strip()
        if not username:
            continue

        activo = str(row.get("activo", "Sí")).strip().lower()
        if activo not in ["sí", "si", "yes", "true", "1", "activo"]:
            continue

        users[username] = {
            "password": str(row.get("password", "")),
            "role": str(row.get("role", "")),
            "name": str(row.get("name", "")),
            "cliente": str(row.get("cliente", "")),
            "idioma": normalize_language(row.get("idioma", "es")),
        }

    return users


def _auth_signing_secret() -> bytes:
    """Clave estable para firmar sesiones sin guardar contraseñas en el navegador."""
    secreto = os.getenv("AUTH_SESSION_SECRET", "").strip()
    if not secreto:
        try:
            secreto = str(st.secrets.get("AUTH_SESSION_SECRET", "")).strip()
        except Exception:
            secreto = ""
    if not secreto:
        secreto = get_database_url() or f"am-hub-local-{BASE_DIR.resolve()}"
    return hashlib.sha256(secreto.encode("utf-8")).digest()


def _crear_token_sesion(username: str, password: str, ahora=None) -> str:
    return crear_token_sesion(
        username,
        password,
        _auth_signing_secret(),
        dias=AUTH_SESSION_DAYS,
        ahora=ahora,
    )


def _validar_token_sesion(token: str, users=None, ahora=None):
    users = users if users is not None else load_users()
    return validar_token_sesion(
        token, users, _auth_signing_secret(), ahora=ahora,
    )


def _establecer_usuario_en_sesion(username, user):
    fiscal_operator_scope.end_login(st.session_state)
    st.session_state["logged_in"] = True
    st.session_state["auth"] = True
    st.session_state["username"] = str(username).strip()
    st.session_state["role"] = str(user.get("role", "")).strip()
    st.session_state["name"] = str(user.get("name", "")).strip()
    st.session_state["cliente"] = str(user.get("cliente", "")).strip()
    st.session_state["language"] = normalize_language(user.get("idioma", "es"))
    st.session_state.pop("language_selector", None)


@st.cache_resource(show_spinner=False)
def _fiscal_operator_permit_engine():
    # No fallback to the application owner or generic API role.
    dsn = os.getenv("AMHUB_FISCAL_OPERATOR_DATABASE_URL", "")
    if not dsn:
        raise RuntimeError("Registro de permisos no configurado.")
    return create_engine(normalizar_database_url(dsn), pool_pre_ping=True, hide_parameters=True,
                         connect_args={"connect_timeout": 3, "sslmode": "verify-full",
                                       "options": "-c statement_timeout=3000"})


@st.cache_resource(show_spinner=False)
def _fiscal_stage_ingest_engine():
    # Separate function-only role. Never fallback to the app or registry DSN.
    dsn = os.getenv("AMHUB_FISCAL_STAGE_INGEST_DATABASE_URL", "")
    if not dsn:
        raise RuntimeError("Registro de etapa no configurado.")
    return create_engine(normalizar_database_url(dsn), pool_pre_ping=True, hide_parameters=True,
                         connect_args={"connect_timeout": 3, "sslmode": "verify-full",
                                       "options": "-c statement_timeout=3000"})


@st.cache_resource(show_spinner=False)
def _fiscal_status_reader_engine():
    # Exact dedicated reader only. Never fall back to shared app/registry/ingest.
    dsn = os.getenv("AMHUB_FISCAL_STATUS_READ_DATABASE_URL", "")
    if not dsn:
        raise RuntimeError("Lector fiscal no configurado.")
    return create_engine(normalizar_database_url(dsn), pool_pre_ping=True, hide_parameters=True,
                         connect_args={"connect_timeout": 3, "sslmode": "verify-full",
                                       "options": "-c statement_timeout=3000"})


def _append_fiscal_stage_hold(actor, session, intent, binding):
    from am_hub_fiscal_stage_ingest import append_hold
    return append_hold(_fiscal_stage_ingest_engine(), actor, session, intent, binding)


def _guardar_cookie_sesion(username, user):
    token = _crear_token_sesion(username, user.get("password", ""))
    AUTH_COOKIE_MANAGER.set(
        AUTH_COOKIE_NAME,
        token,
        key="am_hub_session_cookie",
        path="/",
        expires_at=datetime.now() + timedelta(days=AUTH_SESSION_DAYS),
        max_age=AUTH_SESSION_DAYS * 24 * 60 * 60,
        secure=True,
        same_site="strict",
    )
    st.session_state["auth_cookie_exp"] = int(
        (datetime.now(timezone.utc) + timedelta(days=AUTH_SESSION_DAYS)).timestamp()
    )


def _borrar_cookies_sesion():
    nombres = (AUTH_COOKIE_NAME, *AUTH_LEGACY_COOKIE_NAMES)
    for indice, nombre_cookie in enumerate(dict.fromkeys(nombres)):
        try:
            if AUTH_COOKIE_MANAGER.get(nombre_cookie):
                AUTH_COOKIE_MANAGER.delete(
                    nombre_cookie,
                    key=f"am_hub_session_cookie_delete_{indice}",
                )
        except (KeyError, ValueError):
            continue


def restaurar_sesion_persistente():
    if st.session_state.get("logged_in") or st.session_state.get("auth"):
        return True
    token = AUTH_COOKIE_MANAGER.get(AUTH_COOKIE_NAME)
    if not token:
        return False
    users = load_users()
    validado = _validar_token_sesion(token, users)
    if not validado:
        try:
            AUTH_COOKIE_MANAGER.delete(
                AUTH_COOKIE_NAME, key="am_hub_session_cookie",
            )
        except (KeyError, ValueError):
            pass
        return False
    payload, user = validado
    username = str(payload["u"])
    _establecer_usuario_en_sesion(username, user)
    st.session_state["auth_persistent"] = True
    st.session_state["auth_cookie_exp"] = int(payload["exp"])
    segundos_restantes = int(payload["exp"]) - int(
        datetime.now(timezone.utc).timestamp()
    )
    if segundos_restantes <= AUTH_RENEW_BEFORE_DAYS * 24 * 60 * 60:
        _guardar_cookie_sesion(username, user)
    return True










def login():
    brand_path = ASSETS_DIR / "login_brand_lockup.png"

    st.markdown("<div style='height: 78px;'></div>", unsafe_allow_html=True)

    left_pad, brand_col, login_col, right_pad = st.columns([0.05, 0.42, 0.48, 0.05], gap="large")

    with brand_col:
        st.markdown("<div style='height: 36px;'></div>", unsafe_allow_html=True)

        if brand_path.exists():
            st.image(str(brand_path), width=430)
        else:
            st.markdown(
                """
                <div style="
                    font-size: 3.15rem;
                    font-weight: 900;
                    color: #244777;
                    letter-spacing: -0.055em;
                    line-height: 1;
                    margin-bottom: 16px;
                ">
                    AM Hub
                </div>
                <div style="
                    font-size: 1.05rem;
                    color: #667085;
                    line-height: 1.45;
                ">
                    Portal de gestión digital | AM Consultora
                </div>
                """,
                unsafe_allow_html=True,
            )

    with login_col:
        st.markdown(
            """
            <div style="
                background: #FFFFFF;
                border: 1px solid #E5E7EB;
                border-radius: 24px;
                padding: 28px 32px 8px 32px;
                box-shadow: 0 18px 45px rgba(16, 24, 40, 0.08);
            ">
                <div style="
                    font-size: 1.65rem;
                    font-weight: 850;
                    color: #172033;
                    margin-bottom: 6px;
                    letter-spacing: -0.035em;
                ">
                    Acceso
                </div>
                <div style="
                    font-size: 0.96rem;
                    color: #667085;
                    margin-bottom: 18px;
                ">
                    Ingresá con tu usuario para ver el portal correspondiente.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        username = st.text_input("Usuario", key="login_username")
        password = st.text_input("Contraseña", type="password", key="login_password")
        mantener_sesion = st.checkbox(
            "Mantener sesión iniciada en este dispositivo",
            value=False,
            help=(
                "Es opcional. Si no lo activás, al abrir AM HUB en una nueva "
                "sesión podrás ingresar con otro usuario."
            ),
            key="login_remember_me",
        )

        if st.button("Ingresar", key="login_button", use_container_width=True):
            username_clean = str(username).strip()
            password_clean = str(password).strip()

            # Reserve the retired synthetic identifier and the exact public pair.
            # The shorter example alias alone must not block a real user's login.
            from am_hub_demo_monotributo import RETIRED_USERNAME, example_matches
            if username_clean == RETIRED_USERNAME or example_matches(username_clean, password_clean):
                st.error("Las credenciales de demostración no corresponden al ingreso de clientes.")
                return
            users = load_users() if "load_users" in globals() else USERS
            user = users.get(username_clean)

            if user and str(user.get("password", "")).strip() == password_clean:
                _establecer_usuario_en_sesion(username_clean, user)
                from am_hub_fiscal_card_link import login_required as fiscal_card_link_login_required
                from am_hub_fiscal_stage_ingest import enabled as fiscal_stage_ingest_enabled
                if user.get("role") == "admin_general" and (
                    fiscal_operator_scope.enabled() or fiscal_card_link_login_required(st.session_state) or fiscal_stage_ingest_enabled()
                ):
                    from am_hub_fiscal_operator_pg import PostgresPermits
                    fiscal_operator_scope.note_login(st.session_state, username_clean,
                                                     PostgresPermits(_fiscal_operator_permit_engine))
                st.session_state["auth_persistent"] = bool(mantener_sesion)
                st.session_state[IDLE_LAST] = time.monotonic()
                st.session_state.pop(IDLE_EXPIRED, None)
                if mantener_sesion:
                    _guardar_cookie_sesion(username_clean, user)
                else:
                    _borrar_cookies_sesion()
                st.rerun()
            else:
                st.error("Usuario o contraseña incorrectos, o usuario inactivo.")



def logout_button():
    if st.sidebar.button(ui("Cerrar sesión"), use_container_width=True):
        fiscal_operator_scope.end_login(st.session_state)
        _borrar_cookies_sesion()
        for k in [
            "logged_in",
            "auth",
            "username",
            "role",
            "name",
            "cliente",
            "language",
            "language_selector",
            "menu",
            "auth_cookie_exp",
            "auth_persistent",
            IDLE_LAST,
            "login_username",
            "login_password",
            "login_remember_me",
        ]:
            st.session_state.pop(k, None)

        st.rerun()



def preparar_logo_sidebar(ruta_logo):
    """
    Toma el logo, usa el color de la esquina superior izquierda como fondo,
    lo vuelve transparente y recorta márgenes sobrantes.
    """
    try:
        img = Image.open(ruta_logo).convert("RGBA")
        bg = img.getpixel((0, 0))  # color de fondo estimado

        datas = img.getdata()
        new_data = []

        for item in datas:
            # tolerancia para quitar el fondo aunque no sea exactamente igual
            if (
                abs(item[0] - bg[0]) < 20 and
                abs(item[1] - bg[1]) < 20 and
                abs(item[2] - bg[2]) < 20
            ):
                new_data.append((255, 255, 255, 0))
            else:
                new_data.append(item)

        img.putdata(new_data)

        bbox = img.getbbox()
        if bbox:
            img = img.crop(bbox)

        return img
    except Exception:
        return None


def valor_si(valor):
    return str(valor).strip().lower() in ["sí", "si", "true", "1", "activo", "x"]


def bi_service(cliente):
    from am_hub_bi import BI
    if not usar_postgres():
        raise PermissionError("BI requiere la conexión persistente configurada del servidor.")
    def identity():
        if not (st.session_state.get("logged_in") or st.session_state.get("auth")):
            return None
        username = st.session_state.get("username", "")
        from sqlalchemy import text
        with get_postgres_engine().connect() as conn:
            rows = conn.execute(text("SELECT username, role, cliente, activo FROM usuarios WHERE username = :username"), {"username": username}).mappings().all()
        current = dict(rows[0]) if len(rows) == 1 and valor_si(rows[0]["activo"]) else None
        if not current or current.get("role") != st.session_state.get("role"):
            return None
        if current.get("role") == "cliente" and current.get("cliente") != st.session_state.get("cliente"):
            return None
        return dict(username=username, role=current["role"], cliente=current.get("cliente", ""))
    return BI(get_postgres_engine(), identity, cliente)


def render_bi_portal():
    from sqlalchemy.exc import SQLAlchemyError
    from am_hub_bi_ui import render
    role = st.session_state.get("role")
    try:
        if role == "cliente":
            cliente = st.session_state.get("cliente", "")
        elif role in ("admin", "admin_general"):
            cliente = st.selectbox("Cliente BI + IA", clientes_visibles_para_usuario(), index=None, placeholder="Seleccioná un cliente", key="bi_client")
            if not cliente:
                st.info("Elegí un cliente para abrir su servicio BI + IA.")
                return
        else:
            st.warning("Servicio reservado a administración y usuarios cliente habilitados.")
            return
        render(bi_service(cliente))
    except (PermissionError, ValueError) as exc:
        st.warning(str(exc))
    except SQLAlchemyError:
        st.warning("BI no está disponible: verificá el esquema editorial y la conexión del servidor.")


def servicios_activos_cliente(cliente_nombre):
    clientes_df = read_csv(
        CLIENTES_PATH,
        [
            "cliente",
            "servicio_digital",
            "servicio_consultoria",
            "servicio_contabilidad",
        ],
    )

    servicios = {
        "digital": False,
        "consultoria": False,
        "contabilidad": False,
    }

    if clientes_df is None or clientes_df.empty or "cliente" not in clientes_df.columns:
        return servicios

    fila = clientes_df[
        clientes_df["cliente"].astype(str).str.strip() == str(cliente_nombre).strip()
    ]

    if fila.empty:
        return servicios

    row = fila.iloc[0]

    servicios["digital"] = valor_si(row.get("servicio_digital", "No"))
    servicios["consultoria"] = valor_si(row.get("servicio_consultoria", "No"))
    servicios["contabilidad"] = valor_si(row.get("servicio_contabilidad", "No"))

    return servicios


def menu_cliente_por_servicios(cliente_nombre):
    servicios = servicios_activos_cliente(cliente_nombre)

    opciones = ["Inicio", "Cuenta corriente"]

    if servicios["digital"]:
        opciones += [
            "Calendario",
            "Aprobaciones",
            "Materiales",
            "Reportes",
        ]
        if editorial_enabled(cliente_nombre):
            opciones[opciones.index("Calendario")+1:opciones.index("Calendario")+1] = ["Estrategia", "Seguimiento"]
        if tiene_pauta_cliente(cliente_nombre):
            opciones.insert(opciones.index("Reportes"), "Campañas")

    from sqlalchemy.exc import SQLAlchemyError
    try:
        if bi_service(cliente_nombre).sites():
            opciones += ["Business Intelligence + IA"]
    except (PermissionError, ValueError, SQLAlchemyError):
        pass

    if servicios["consultoria"]:
        opciones += [
            "Plan de trabajo",
            ]

    if servicios["contabilidad"]:
        opciones += [
            "Gestión contable",
            "Cash Flow",
            "Plan de trabajo",
            "Impuestos",
            ]

    limpio = []
    for opcion in opciones:
        if opcion not in limpio:
            limpio.append(opcion)

    return limpio


def tiene_pauta_cliente(cliente):
    if not cliente:
        return False
    if configured(os.getenv("AM_HUB_PAUTA_CLIENTES", ""), cliente):
        return True
    return any(visible_campaign(r) for r in load_campanias(cliente).fillna("").to_dict("records"))


def equipo_contable_habilitado(cliente):
    return servicios_activos_cliente(cliente)["contabilidad"] and team_accounting(
        st.session_state.get("username", ""), allow=os.getenv("AM_HUB_EQUIPO_CONTABLE"),
        deny=os.getenv("AM_HUB_EQUIPO_SOLO_CONTENIDOS", ""),
    )


def menu_label(value):
    return ui("Tareas internas" if value == "Tareas" else value)


def marketing_destination(widget, destination):
    old = destination or st.session_state.get(widget)
    if old in ("Contenidos", "Reportes"):
        if old == "Reportes":
            st.session_state["marketing_open_reports"] = True
        return "Marketing digital"
    return destination


def usuarios_equipo_disponibles():
    usuarios_df = load_users_df()

    if usuarios_df is None or usuarios_df.empty or "role" not in usuarios_df.columns:
        return []

    equipos = usuarios_df[
        usuarios_df["role"].astype(str).isin(["contador", "equipo", "admin", "admin_general"])
    ].copy()

    if "activo" in equipos.columns:
        equipos = equipos[equipos["activo"].astype(str).str.lower().isin(["sí", "si", "true", "1", "activo"])]

    if "username" not in equipos.columns:
        return []

    return sorted(equipos["username"].dropna().astype(str).unique().tolist())


def cargar_asignaciones_equipo():
    return read_csv(
        ASIGNACIONES_EQUIPO_PATH,
        ["id", "username", "cliente", "activo"],
    )


def siguiente_id_asignacion(df):
    if df is None or df.empty or "id" not in df.columns:
        return 1

    ids = pd.to_numeric(df["id"], errors="coerce").fillna(0)
    return int(ids.max()) + 1


def clientes_visibles_para_usuario():
    role = st.session_state.get("role", "")
    username = st.session_state.get("username", "")

    clientes_df = read_csv(
        CLIENTES_PATH,
        [
            "cliente",
            "estado",
            "servicio_digital",
            "servicio_consultoria",
            "servicio_contabilidad",
        ],
    )

    if clientes_df is None or clientes_df.empty or "cliente" not in clientes_df.columns:
        return []

    if role in ["admin_general", "admin"]:
        return sorted(clientes_df["cliente"].dropna().astype(str).unique().tolist())

    if role == "contador":
        contables = clientes_df[
            clientes_df.get(
                "servicio_contabilidad",
                pd.Series("No", index=clientes_df.index),
            ).apply(valor_si)
        ]
        asignaciones = cargar_asignaciones_equipo()
        return clientes_asignados_activos(
            asignaciones,
            username,
            contables["cliente"].dropna().astype(str).tolist(),
        )

    if role == "cliente":
        cliente_actual = st.session_state.get("cliente", "")
        return [cliente_actual] if cliente_actual else []

    asignaciones = cargar_asignaciones_equipo()

    if asignaciones is None or asignaciones.empty:
        return []

    return clientes_asignados_activos(
        asignaciones,
        username,
        clientes_df["cliente"].dropna().astype(str).tolist(),
    )


def servicios_habilitados_para_equipo():
    role = st.session_state.get("role", "")

    if role in ["admin_general", "admin"]:
        return {
            "digital": True,
            "consultoria": True,
            "contabilidad": True,
        }

    clientes_visibles = clientes_visibles_para_usuario()

    clientes_df = read_csv(
        CLIENTES_PATH,
        [
            "cliente",
            "servicio_digital",
            "servicio_consultoria",
            "servicio_contabilidad",
        ],
    )

    servicios = {
        "digital": False,
        "consultoria": False,
        "contabilidad": False,
    }

    if clientes_df is None or clientes_df.empty or not clientes_visibles:
        return servicios

    base = clientes_df[clientes_df["cliente"].astype(str).isin(clientes_visibles)]

    if "servicio_digital" in base.columns:
        servicios["digital"] = base["servicio_digital"].apply(valor_si).any()

    if "servicio_consultoria" in base.columns:
        servicios["consultoria"] = base["servicio_consultoria"].apply(valor_si).any()

    if "servicio_contabilidad" in base.columns:
        servicios["contabilidad"] = base["servicio_contabilidad"].apply(valor_si).any()

    return servicios


def menu_equipo_por_permisos():
    servicios = servicios_habilitados_para_equipo()

    opciones = ["Dashboard AM"]

    if servicios.get("consultoria"):
        opciones += ["Plan de trabajo"]

    if servicios.get("contabilidad"):
        opciones += ["Cash Flow", "Plan de trabajo", "Ficha cliente", "Liquidaciones", "Contabilidad"]

    if servicios.get("digital"):
        opciones += ["Contenidos", "Materiales", "Campañas", "Reportes"]

    opciones += ["Tareas"]

    opciones = [op for op in opciones if op != "Cuenta corriente"]

    limpio = []
    for opcion in opciones:
        if opcion not in limpio:
            limpio.append(opcion)

    return limpio



def menu_por_servicios_cliente_para_equipo(cliente_nombre):
    servicios = servicios_activos_cliente(cliente_nombre)

    opciones = ["Portal cliente"]

    if servicios.get("digital"):
        opciones += ["Marketing digital", "Materiales", "Campañas"]

    if servicios.get("consultoria"):
        opciones += ["Plan de trabajo"]

    if equipo_contable_habilitado(cliente_nombre):
        opciones += ["Cash Flow", "Plan de trabajo", "Ficha cliente", "Liquidaciones", "Contabilidad"]

    opciones += ["Tareas"]

    opciones = [op for op in opciones if op != "Cuenta corriente"]

    limpio = []
    for opcion in opciones:
        if opcion not in limpio:
            limpio.append(opcion)

    return limpio


def guardar_idioma_usuario(username: str, idioma: str):
    username = str(username or "").strip()
    idioma = normalize_language(idioma)

    if not username:
        return

    if usar_postgres():
        asegurar_idioma_usuarios_postgres()
        with get_postgres_engine().begin() as conn:
            conn.execute(
                sql_text(
                    'UPDATE "usuarios" SET "idioma" = :idioma '
                    'WHERE "username" = :username'
                ),
                {"idioma": idioma, "username": username},
            )
        _limpiar_cache_postgres()
        return

    usuarios = load_users_df()
    mask = usuarios["username"].astype(str).eq(username)
    usuarios.loc[mask, "idioma"] = idioma
    save_users_df(usuarios)


CONTABLE_SECCIONES = [
    "Resumen",
    "Operaciones cliente",
    "Ejercicio",
    "Preparar asientos",
    "Conciliación bancaria",
    "Cierre mensual",
    "Reportes",
]

GESTION_CONTABLE_SECCIONES_CLIENTE = [
    "Resumen",
    "Registrar operación",
    "Corregir observadas",
    "Clientes y proveedores",
    "Documentación",
]

GESTION_CONTABLE_SECCIONES_EQUIPO = [
    *GESTION_CONTABLE_SECCIONES_CLIENTE,
    "Revisión AM",
    "Configuración",
]

FISCAL_SECCIONES = [
    "Expediente",
    "Documentación",
    "Papel de trabajo",
    "Cierre mensual",
]

FISCAL_PAPEL_SECCIONES = [
    "IVA",
    "Ingresos Brutos",
    "Revisar y autorizar",
]


def render_submenu_contable_sidebar(menu, role):
    """Muestra la navegación contable debajo del módulo activo."""
    if menu == "Contabilidad":
        st.sidebar.markdown("#### Contabilidad")
        if st.session_state.get("contable_seccion_sidebar") not in CONTABLE_SECCIONES:
            st.session_state["contable_seccion_sidebar"] = "Resumen"
        seccion = st.sidebar.radio(
            "Sección contable",
            CONTABLE_SECCIONES,
            format_func=ui,
            key="contable_seccion_sidebar",
            label_visibility="collapsed",
        )
        if seccion == "Operaciones cliente":
            opciones = GESTION_CONTABLE_SECCIONES_EQUIPO
            if st.session_state.get("contable_operaciones_seccion_sidebar") not in opciones:
                st.session_state["contable_operaciones_seccion_sidebar"] = "Resumen"
            st.sidebar.caption("OPERACIONES DEL CLIENTE")
            st.sidebar.radio(
                "Operaciones del cliente",
                opciones,
                format_func=ui,
                key="contable_operaciones_seccion_sidebar",
                label_visibility="collapsed",
            )
        return

    if menu == "Gestión contable":
        opciones = (
            GESTION_CONTABLE_SECCIONES_CLIENTE
            if role == "cliente"
            else GESTION_CONTABLE_SECCIONES_EQUIPO
        )
        if st.session_state.get("gestion_contable_seccion_sidebar") not in opciones:
            st.session_state["gestion_contable_seccion_sidebar"] = "Resumen"
        st.sidebar.markdown("#### Gestión contable")
        st.sidebar.radio(
            "Gestión contable",
            opciones,
            format_func=ui,
            key="gestion_contable_seccion_sidebar",
            label_visibility="collapsed",
        )
        return

    if menu == "Liquidaciones":
        if st.session_state.get("fiscal_seccion_sidebar") not in FISCAL_SECCIONES:
            st.session_state["fiscal_seccion_sidebar"] = "Expediente"
        st.sidebar.markdown("#### Liquidaciones")
        seccion = st.sidebar.radio(
            "Sección fiscal",
            FISCAL_SECCIONES,
            format_func=ui,
            key="fiscal_seccion_sidebar",
            label_visibility="collapsed",
        )
        if seccion == "Papel de trabajo":
            if st.session_state.get("fiscal_papel_seccion_sidebar") not in FISCAL_PAPEL_SECCIONES:
                st.session_state["fiscal_papel_seccion_sidebar"] = "IVA"
            st.sidebar.caption("IMPUESTO")
            st.sidebar.radio(
                "Impuesto",
                FISCAL_PAPEL_SECCIONES,
                format_func=ui,
                key="fiscal_papel_seccion_sidebar",
                label_visibility="collapsed",
            )


def sidebar():
    logo_path = ASSETS_DIR / "isologo_sidebar_limpio.png"
    if not logo_path.exists():
        logo_path = ASSETS_DIR / "isologo B.png"

    st.sidebar.markdown("<div style='height: 4px;'></div>", unsafe_allow_html=True)

    if logo_path.exists():
        st.sidebar.image(str(logo_path), width=112)
    else:
        st.sidebar.markdown("## AM Consultora")

    st.sidebar.markdown(
        """
        <div style="margin-top: 10px; margin-bottom: 24px;">
            <div style="font-size: 1.35rem; font-weight: 800; color: white;">
                AM Hub
            </div>
            <div style="font-size: 0.9rem; color: rgba(255,255,255,0.78); margin-top: 2px;">
                Portal de gestión digital
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    role = st.session_state.get("role")

    if role in ["admin_general", "admin", "equipo", "contador"]:
        idioma_actual = current_language()
        if "language_selector" not in st.session_state:
            st.session_state["language_selector"] = idioma_actual

        idioma_elegido = st.sidebar.selectbox(
            "Language / Idioma",
            list(LANGUAGES.keys()),
            format_func=lambda value: LANGUAGES[value],
            key="language_selector",
        )

        if idioma_elegido != idioma_actual:
            guardar_idioma_usuario(
                st.session_state.get("username", ""),
                idioma_elegido,
            )
            st.session_state["language"] = idioma_elegido
            st.rerun()

    # Migra la selección guardada de sesiones abiertas antes del cambio de nombre.
    for menu_key in ["menu_cliente_v2", "menu_admin", "menu_equipo_cliente"]:
        if st.session_state.get(menu_key) == "Objetivos":
            st.session_state[menu_key] = "Plan de trabajo"

    if role == "cliente":
        cliente_actual = st.session_state.get("cliente", "")
        opciones_cliente = menu_cliente_por_servicios(cliente_actual)

        # Cuenta corriente debe estar disponible para todos los usuarios cliente,
        # actuales y nuevos, independientemente de los servicios contratados.
        if "Cuenta corriente" not in opciones_cliente:
            opciones_cliente = ["Inicio", "Cuenta corriente"] + [
                op for op in opciones_cliente if op not in ["Inicio", "Cuenta corriente", "Documentos"]
            ]
        else:
            opciones_cliente = [op for op in opciones_cliente if op != "Documentos"]

        destino_menu_cliente = st.session_state.pop("menu_cliente_destino", None)

        if destino_menu_cliente in opciones_cliente:
            st.session_state["menu_cliente_v2"] = destino_menu_cliente

        menu = st.sidebar.radio(
            ui("Menú"),
            opciones_cliente,
            format_func=ui,
            key="menu_cliente_v2",
        )
    elif role in ["admin_general", "admin"]:
        opciones_admin = [
            "Dashboard AM", "Clientes",
            "Ficha cliente", "Plan de trabajo", "Cash Flow", "Cuenta corriente",
            "Liquidaciones", "Contabilidad", "Marketing digital", "Business Intelligence + IA", "Materiales", "Campañas",
            "Tareas", "Vista cliente", "Administración",
        ]
        destino_admin = st.session_state.pop("menu_admin_destino", None)
        destino_admin = marketing_destination("menu_admin", destino_admin)
        if not destino_admin and st.session_state.get("menu_admin") in ADMIN_PAGES:
            destino_admin = st.session_state.get("menu_admin")
        if destino_admin in ADMIN_PAGES:
            st.session_state["menu_admin_section"] = destino_admin
            destino_admin = "Administración"
        if destino_admin in opciones_admin:
            st.session_state["menu_admin"] = destino_admin
        menu = st.sidebar.radio(
            ui("Menú"),
            opciones_admin,
            format_func=menu_label,
            key="menu_admin",
        )
        if menu == "Administración":
            menu = st.sidebar.radio("Administración", ADMIN_PAGES, format_func=ui, key="menu_admin_section")
    elif role == "contador":
        clientes_contables = clientes_visibles_para_usuario()
        if not clientes_contables:
            st.sidebar.warning("No hay clientes con servicio contable activo.")
            menu = "Sin clientes asignados"
        else:
            clientes_contables = sorted(
                clientes_contables,
                key=lambda valor: (
                    0 if str(valor) == "DEMO — Contabilidad" else 1,
                    str(valor).casefold(),
                ),
            )
            if (
                "DEMO — Contabilidad" in clientes_contables
                and not st.session_state.get("contador_demo_default_applied")
            ):
                st.session_state["cliente_equipo_activo"] = "DEMO — Contabilidad"
                st.session_state["contador_demo_default_applied"] = True
            cliente_contador = st.sidebar.selectbox(
                "Cliente contable",
                clientes_contables,
                format_func=lambda valor: (
                    "🧪 EMPRESA MODELO SRL — entorno de prueba"
                    if str(valor) == "DEMO — Contabilidad"
                    else str(valor)
                ),
                key="cliente_equipo_activo",
            )
            st.session_state["cliente_equipo_visible"] = cliente_contador
            st.sidebar.markdown(
                f"**Cliente activo:** {html.escape(str(cliente_contador))}"
            )
            opciones_contador = ["Ficha cliente", "Liquidaciones", "Contabilidad"]
            destino_contador = st.session_state.pop("menu_contador_destino", None)
            if destino_contador in opciones_contador:
                st.session_state["menu_contador"] = destino_contador
            menu = st.sidebar.radio(
                "Contabilidad", opciones_contador,
                key="menu_contador",
            )
    else:
        clientes_asignados = clientes_visibles_para_usuario()

        if not clientes_asignados:
            st.sidebar.warning("No tenés clientes asignados.")
            menu = "Sin clientes asignados"
        else:
            destino_cliente = st.session_state.pop("portal_tareas_cliente_destino", None)
            if role == "equipo" and destino_cliente == "":
                # Internal work does not switch the operational client context.
                st.session_state["portal_tareas_filtro_destino"] = ""
            elif role == "equipo" and destino_cliente in clientes_asignados:
                st.session_state["cliente_equipo_activo"] = destino_cliente
                st.session_state["portal_tareas_filtro_destino"] = destino_cliente
            target_piece = st.session_state.get("tarea_creativa_destino")
            if (
                role == "equipo" and target_piece and target_piece[0] in clientes_asignados
                and st.session_state.get("menu_equipo_destino") == "Marketing digital"
            ):
                st.session_state["cliente_equipo_activo"] = target_piece[0]
            cliente_equipo = st.sidebar.selectbox(
                ui("Cliente asignado"),
                clientes_asignados,
                key="cliente_equipo_activo",
            )

            st.session_state["cliente_equipo_visible"] = cliente_equipo

            cliente_equipo_html = html.escape(
                str(cliente_equipo)
            )

            st.sidebar.markdown(
                f"""
                <div style="
                    margin-top: 12px;
                    margin-bottom: 14px;
                    padding: 12px 14px;
                    border-radius: 14px;
                    background: rgba(255,255,255,0.10);
                    border: 1px solid rgba(255,255,255,0.18);
                ">
                    <div style="font-size: 0.72rem; text-transform: uppercase; letter-spacing: .08em; color: rgba(255,255,255,0.72);">
                        {ui("Cliente activo")}
                    </div>
                    <div style="font-size: 1.02rem; font-weight: 800; color: white; margin-top: 3px; line-height: 1.2;">
                        {cliente_equipo_html}
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

            opciones_equipo = menu_por_servicios_cliente_para_equipo(cliente_equipo)
            destino_equipo = st.session_state.pop("menu_equipo_destino", None)
            destino_equipo = marketing_destination("menu_equipo_cliente", destino_equipo)
            if destino_equipo in opciones_equipo:
                st.session_state["menu_equipo_cliente"] = destino_equipo
            menu = st.sidebar.radio(
                ui("Portal del cliente"),
                opciones_equipo,
                format_func=menu_label,
                key="menu_equipo_cliente",
            )

    render_submenu_contable_sidebar(menu, role)

    st.sidebar.markdown("<div style='height: 34px;'></div>", unsafe_allow_html=True)
    st.sidebar.markdown("---")

    nombre_sidebar = html.escape(
        str(st.session_state.get("name", ""))
    )
    role_sidebar = html.escape(str(role or ""))

    st.sidebar.markdown(
        f"""
        <div style="font-size: 0.9rem; line-height: 1.6;">
            <strong>{ui("Usuario")}:</strong> {nombre_sidebar}<br>
            <strong>{ui("Rol")}:</strong> {role_sidebar}
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.sidebar.markdown("<div style='height: 10px;'></div>", unsafe_allow_html=True)
    logout_button()

    return menu

# ============================================================
# Vista interna
# ============================================================


def header(title, subtitle=""):
    title = ui(title)
    subtitle = ui(subtitle)
    st.markdown(
        f"""
        <div style="margin-bottom: 26px;">
            <h1 style="
                margin: 0 0 6px 0;
                color: #244777;
                font-size: 2.25rem;
                font-weight: 850;
                letter-spacing: -0.035em;
            ">
                {title}
            </h1>
            <p style="
                margin: 0;
                color: #667085;
                font-size: 1rem;
                line-height: 1.45;
            ">
                {subtitle}
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )




def kpi_card(label, value, foot=""):
    st.markdown(
        f"""
        <div class="metric-card">
            <div class="metric-label">{label}</div>
            <div class="metric-value">{value}</div>
            <div class="metric-foot">{foot}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def module_hero(eyebrow, title, description, highlights=None):
    """Cabecera visual compartida para los módulos operativos de AM Hub."""
    eyebrow_safe = html.escape(str(eyebrow))
    title_safe = html.escape(str(title))
    description_safe = html.escape(str(description))
    chips = "".join(
        f'<span class="module-hero-chip">{html.escape(str(item))}</span>'
        for item in (highlights or [])
    )
    st.markdown(
        f"""
        <section class="module-hero">
            <div class="module-hero-eyebrow">{eyebrow_safe}</div>
            <div class="module-hero-title">{title_safe}</div>
            <div class="module-hero-description">{description_safe}</div>
            <div class="module-hero-chips">{chips}</div>
        </section>
        """,
        unsafe_allow_html=True,
    )


def render_inicio_cliente(cliente, contenidos, materiales, campanias, reportes):
    header("AM Hub", f"Portal de gestión digital | {cliente}")

    from am_hub_editorial_period import is_cancelled
    contenidos_c = filter_cliente(contenidos, cliente)
    if "estado" in contenidos_c.columns:
        contenidos_c = contenidos_c[~contenidos_c["estado"].map(is_cancelled)]
    materiales_c = filter_cliente(materiales, cliente)
    campanias_c = filter_cliente(campanias, cliente)
    reportes_c = filter_cliente(reportes, cliente)

    pendientes_aprobacion = contenidos_c[
        contenidos_c["estado"].astype(str).str.contains(
            "Pendiente|revisión|aprobación|Correcciones",
            case=False,
            na=False,
        )
    ].copy() if not contenidos_c.empty else contenidos_c.copy()

    materiales_pend = materiales_c[
        ~materiales_c["estado"].astype(str).str.contains(
            "Recibido|Publicado|Usado",
            case=False,
            na=False,
        )
    ].copy() if not materiales_c.empty else materiales_c.copy()

    camp_act = campanias_c[
        campanias_c["estado"].astype(str).str.contains(
            "Activa",
            case=False,
            na=False,
        )
    ].copy() if not campanias_c.empty else campanias_c.copy()

    rep_disp = reportes_c[
        reportes_c["estado"].astype(str).str.contains(
            "Disponible",
            case=False,
            na=False,
        )
    ].copy() if not reportes_c.empty else reportes_c.copy()

    st.markdown(
        f"""
        <div style="
            background: linear-gradient(135deg, #244777 0%, #0788A6 100%);
            border-radius: 24px;
            padding: 28px 32px;
            margin-bottom: 28px;
            color: white;
            box-shadow: 0 18px 45px rgba(36, 71, 119, 0.18);
        ">
            <div style="font-size: 0.95rem; opacity: 0.82; margin-bottom: 6px;">
                Resumen de gestión
            </div>
            <div style="font-size: 2rem; font-weight: 850; letter-spacing: -0.035em; margin-bottom: 8px;">
                {cliente}
            </div>        </div>
        """,
        unsafe_allow_html=True,
    )

    c1, c2, c3, c4 = st.columns(4)

    with c1:
        kpi_card("Contenidos del mes", len(contenidos_c), "Calendario vigente")
    with c2:
        kpi_card("Pendientes de aprobación", len(pendientes_aprobacion), "Requieren revisión")
    with c3:
        kpi_card("Campañas activas", len(camp_act), "Pauta en curso")
    with c4:
        kpi_card("Reportes disponibles", len(rep_disp), "Últimos informes")

    st.markdown("<div style='height: 16px;'></div>", unsafe_allow_html=True)

    col_left, col_right = st.columns([0.58, 0.42], gap="large")

    with col_left:
        st.markdown("### Calendario próximo")

        if contenidos_c.empty:
            st.info("Todavía no hay contenidos cargados.")
        else:
            cols = ["fecha", "canal", "formato", "tema", "estado"]
            cols = [c for c in cols if c in contenidos_c.columns]
            st.dataframe(contenidos_c[cols].head(8), use_container_width=True, hide_index=True)

        st.markdown("### Pendientes de aprobación")

        if pendientes_aprobacion.empty:
            st.success("No hay contenidos pendientes de aprobación.")
        else:
            for _, row in pendientes_aprobacion.head(4).iterrows():
                with st.container(border=True):
                    st.write(f"**{row.get('formato', '')} — {row.get('tema', '')}**")
                    st.caption(
                        f"{row.get('fecha', '')} | {row.get('canal', '')} | Objetivo: {row.get('objetivo', '')}"
                    )
                    st.markdown(status_badge(row.get("estado", "")), unsafe_allow_html=True)

                    if str(row.get("copy", "")).strip():
                        st.markdown("**Copy propuesto**")
                        st.write(row.get("copy", ""))

                    if str(row.get("link_canva", "")).strip():
                        st.link_button("Ver diseño en Canva", row.get("link_canva", ""))

    with col_right:
        st.markdown("### Materiales pendientes")

        if materiales_pend.empty:
            st.success("No hay materiales pendientes.")
        else:
            for _, row in materiales_pend.head(5).iterrows():
                with st.container(border=True):
                    st.write(f"**{row.get('solicitud', '')}**")
                    st.caption(
                        f"Responsable: {row.get('responsable_cliente', '')} | Límite: {row.get('fecha_limite', '')}"
                    )
                    st.markdown(status_badge(row.get("estado", "")), unsafe_allow_html=True)

        st.markdown("### Campañas activas")

        if campanias_c.empty:
            st.info("No hay campañas cargadas.")
        else:
            for _, row in campanias_c.head(4).iterrows():
                with st.container(border=True):
                    st.write(f"**{row.get('campania', '')}**")
                    st.caption(f"{row.get('plataforma', '')} | Objetivo: {row.get('objetivo', '')}")

                    ca, cb = st.columns(2)
                    ca.metric("Presupuesto", money(row.get("presupuesto", 0)))
                    cb.metric("Consultas", row.get("leads", 0))

                    st.markdown(status_badge(row.get("estado", "")), unsafe_allow_html=True)

        st.markdown("### Último reporte")

        if rep_disp.empty:
            st.info("Todavía no hay reportes disponibles.")
        else:
            row = rep_disp.iloc[-1]
            with st.container(border=True):
                st.write(f"**{row.get('mes', '')}**")

                ca, cb = st.columns(2)
                ca.metric("Alcance", f"{int(float(row.get('alcance', 0))):,}".replace(",", "."))
                cb.metric("Consultas", int(float(row.get("consultas", 0))))

                st.markdown("**Qué funcionó**")
                st.write(row.get("que_funciono", ""))

                st.markdown("**Próximo foco**")
                st.write(row.get("proximo_foco", ""))





def render_contenidos_equipo(cliente, *, reports=False):
    if editorial_para_cliente(cliente):
        render_editorial_module(cliente, "reports" if reports else "calendar")
        return
    if reports:
        render_reportes_gestion_legacy(cliente, "equipo")
        return
    header("Contenidos", f"Planificación digital | {cliente}")

    contenidos_all = read_csv(
        CONTENIDOS_PATH,
        [
            "id",
            "cliente",
            "fecha",
            "canal",
            "formato",
            "tema",
            "objetivo",
            "copy",
            "link_canva",
            "estado",
            "comentario_cliente",
        ],
    )

    def next_contenido_id(df):
        if df is None or df.empty or "id" not in df.columns:
            return "CON-001"

        nums = []

        for value in df["id"].dropna().astype(str).tolist():
            value = value.strip()

            if value.upper().startswith("CON-"):
                try:
                    nums.append(int(value.split("-")[-1]))
                except Exception:
                    pass
            else:
                try:
                    nums.append(int(value))
                except Exception:
                    pass

        siguiente = max(nums) + 1 if nums else 1
        return f"CON-{siguiente:03d}"

    if contenidos_all is None:
        contenidos_all = pd.DataFrame(columns=[
            "id",
            "cliente",
            "fecha",
            "canal",
            "formato",
            "tema",
            "objetivo",
            "copy",
            "link_canva",
            "estado",
            "comentario_cliente",
        ])

    for col in [
        "id",
        "cliente",
        "fecha",
        "canal",
        "formato",
        "tema",
        "objetivo",
        "copy",
        "link_canva",
        "estado",
        "comentario_cliente",
    ]:
        if col not in contenidos_all.columns:
            contenidos_all[col] = ""

    df = filter_cliente(contenidos_all, cliente)

    # --------------------------------------------------------
    # Alta de contenido
    # --------------------------------------------------------
    st.markdown("### Nuevo contenido")

    with st.form(f"form_contenido_equipo_{cliente}"):
        c1, c2, c3 = st.columns(3)

        with c1:
            st.text_input("Cliente", value=cliente, disabled=True)
            fecha = st.date_input("Fecha propuesta")

        with c2:
            canal = st.selectbox(
                "Canal",
                ["Instagram", "Facebook", "LinkedIn", "TikTok", "YouTube", "Email", "Web", "Otro"],
            )
            formato = st.selectbox(
                "Formato",
                ["Post", "Carrusel", "Reel", "Historia", "Video", "Newsletter", "Landing", "Otro"],
            )

        with c3:
            estado = st.selectbox(
                "Estado",
                [
                    "En diseño",
                    "Pendiente de aprobación",
                    "Correcciones",
                    "Aprobado",
                    "Programado",
                    "Publicado",
                ],
                index=1,
            )
            link_canva = st.text_input("Link Canva / diseño")

        tema = st.text_input("Tema")
        objetivo = st.text_input("Objetivo")
        copy_text = st.text_area("Copy propuesto")

        guardar = st.form_submit_button("Guardar contenido", use_container_width=True)

        if guardar:
            if not tema.strip():
                st.error("El tema es obligatorio.")
            else:
                nuevo = {
                    "id": next_contenido_id(contenidos_all),
                    "cliente": cliente,
                    "fecha": fecha.strftime("%Y-%m-%d"),
                    "canal": canal,
                    "formato": formato,
                    "tema": tema.strip(),
                    "objetivo": objetivo,
                    "copy": copy_text,
                    "link_canva": link_canva,
                    "estado": estado,
                    "comentario_cliente": "",
                }

                actualizado = pd.concat(
                    [contenidos_all, pd.DataFrame([nuevo])],
                    ignore_index=True,
                )

                save_csv(actualizado, CONTENIDOS_PATH)
                st.success("Contenido cargado correctamente.")
                st.rerun()

    # --------------------------------------------------------
    # Resumen
    # --------------------------------------------------------
    df = filter_cliente(read_csv(
        CONTENIDOS_PATH,
        [
            "id",
            "cliente",
            "fecha",
            "canal",
            "formato",
            "tema",
            "objetivo",
            "copy",
            "link_canva",
            "estado",
            "comentario_cliente",
        ],
    ), cliente)

    if df.empty:
        st.info("Todavía no hay contenidos cargados para este cliente.")
        return

    df = df.copy()
    from am_hub_editorial_period import is_cancelled
    active_df = df[~df["estado"].map(is_cancelled)]

    pendientes = active_df["estado"].astype(str).str.contains(
        "Pendiente|revisión|aprobación|Correcciones|En diseño",
        case=False,
        na=False,
    ).sum()

    aprobados = active_df["estado"].astype(str).str.contains(
        "Aprobado|Programado|Publicado",
        case=False,
        na=False,
    ).sum()

    c1, c2, c3 = st.columns(3)
    c1.metric("Total contenidos", len(active_df))
    c2.metric("Pendientes / revisión", int(pendientes))
    c3.metric("Aprobados / programados", int(aprobados))

    # --------------------------------------------------------
    # Filtros
    # --------------------------------------------------------
    st.markdown("### Calendario de contenidos")

    f1, f2, f3 = st.columns(3)

    with f1:
        estados = ["Todos"] + sorted(df["estado"].dropna().astype(str).unique().tolist())
        filtro_estado = st.selectbox("Estado", estados, key=f"cont_equipo_estado_{cliente}")

    with f2:
        formatos = ["Todos"] + sorted(df["formato"].dropna().astype(str).unique().tolist())
        filtro_formato = st.selectbox("Formato", formatos, key=f"cont_equipo_formato_{cliente}")

    with f3:
        canales = ["Todos"] + sorted(df["canal"].dropna().astype(str).unique().tolist())
        filtro_canal = st.selectbox("Canal", canales, key=f"cont_equipo_canal_{cliente}")

    # The archived row is still available through an explicit state filter.
    vista = df.copy() if is_cancelled(filtro_estado) else active_df.copy()

    if filtro_estado != "Todos":
        vista = vista[vista["estado"].astype(str) == filtro_estado]

    if filtro_formato != "Todos":
        vista = vista[vista["formato"].astype(str) == filtro_formato]

    if filtro_canal != "Todos":
        vista = vista[vista["canal"].astype(str) == filtro_canal]

    if "fecha" in vista.columns:
        vista = vista.sort_values("fecha")

    if vista.empty:
        st.info("No hay contenidos para los filtros seleccionados.")
        return

    canales_base = [
        "Instagram", "Facebook", "LinkedIn", "TikTok",
        "YouTube", "Email", "Web", "Otro",
    ]
    formatos_base = [
        "Post", "Carrusel", "Reel", "Historia", "Video",
        "Newsletter", "Landing", "Otro",
    ]
    estados_base = [
        "En diseño", "Pendiente de aprobación", "Correcciones",
        "Aprobado", "Programado", "Publicado",
    ]

    for idx, row in vista.iterrows():
        contenido_id = str(row.get("id", idx))
        tema_actual = str(row.get("tema", "") or "Sin título")
        formato_actual = str(row.get("formato", "") or "")
        canal_actual = str(row.get("canal", "") or "")
        estado_actual = str(row.get("estado", "") or "En diseño")

        with st.container(border=True):
            titulo_col, estado_col = st.columns([3, 1])

            with titulo_col:
                st.markdown(f"### {tema_actual}")
                st.caption(
                    f"{row.get('fecha', '')} · {canal_actual} · "
                    f"{formato_actual}"
                )

            with estado_col:
                if estado_actual in ["Aprobado", "Programado", "Publicado"]:
                    st.success(estado_actual)
                elif estado_actual == "Correcciones":
                    st.warning(estado_actual)
                else:
                    st.info(estado_actual)

            if str(row.get("objetivo", "")).strip():
                st.markdown("**Objetivo**")
                st.write(row.get("objetivo", ""))

            if str(row.get("copy", "")).strip():
                st.markdown("**Copy**")
                st.write(row.get("copy", ""))

            if str(row.get("comentario_cliente", "")).strip():
                st.markdown("**Comentario del cliente**")
                st.warning(row.get("comentario_cliente", ""))

            link_actual = str(row.get("link_canva", "") or "").strip()
            if link_actual.startswith(("http://", "https://")):
                st.link_button("Abrir diseño", link_actual)

            with st.expander("Editar este contenido"):
                fecha_actual = pd.to_datetime(
                    row.get("fecha", ""), errors="coerce"
                )
                if pd.isna(fecha_actual):
                    fecha_actual = pd.Timestamp(date.today())

                canales = canales_base.copy()
                formatos = formatos_base.copy()
                estados_edicion = estados_base.copy()

                if canal_actual and canal_actual not in canales:
                    canales.append(canal_actual)
                if formato_actual and formato_actual not in formatos:
                    formatos.append(formato_actual)
                if estado_actual and estado_actual not in estados_edicion:
                    estados_edicion.append(estado_actual)

                with st.form(f"editar_contenido_{cliente}_{contenido_id}"):
                    nueva_fecha = st.date_input(
                        "Fecha",
                        value=fecha_actual.date(),
                    )

                    e1, e2, e3 = st.columns(3)
                    with e1:
                        nuevo_canal = st.selectbox(
                            "Canal",
                            canales,
                            index=canales.index(canal_actual) if canal_actual in canales else 0,
                        )
                    with e2:
                        nuevo_formato = st.selectbox(
                            "Formato",
                            formatos,
                            index=formatos.index(formato_actual) if formato_actual in formatos else 0,
                        )
                    with e3:
                        nuevo_estado = st.selectbox(
                            "Estado",
                            estados_edicion,
                            index=estados_edicion.index(estado_actual),
                        )

                    nuevo_tema = st.text_input(
                        "Título / tema",
                        value=str(row.get("tema", "") or ""),
                    )
                    nuevo_objetivo = st.text_input(
                        "Objetivo",
                        value=str(row.get("objetivo", "") or ""),
                    )
                    nuevo_copy = st.text_area(
                        "Copy propuesto",
                        value=str(row.get("copy", "") or ""),
                        height=180,
                    )
                    nuevo_link = st.text_input(
                        "Link Canva / diseño",
                        value=link_actual,
                    )
                    nuevo_comentario = st.text_area(
                        "Comentario del cliente",
                        value=str(row.get("comentario_cliente", "") or ""),
                        height=100,
                    )

                    guardar_cambios = st.form_submit_button(
                        "Guardar cambios",
                        use_container_width=True,
                    )

                if guardar_cambios:
                    if not nuevo_tema.strip():
                        st.error("El título o tema es obligatorio.")
                    else:
                        cambios = {
                            "fecha": nueva_fecha.strftime("%Y-%m-%d"),
                            "canal": nuevo_canal,
                            "formato": nuevo_formato,
                            "tema": nuevo_tema.strip(),
                            "objetivo": nuevo_objetivo.strip(),
                            "copy": nuevo_copy.strip(),
                            "link_canva": nuevo_link.strip(),
                            "estado": nuevo_estado,
                            "comentario_cliente": nuevo_comentario.strip(),
                        }

                        try:
                            if usar_postgres():
                                actualizar_postgres_por_id(
                                    "contenidos", contenido_id, cambios
                                )
                            else:
                                full = read_csv(CONTENIDOS_PATH, list(df.columns))
                                mask = full["id"].astype(str) == contenido_id

                                if not mask.any():
                                    raise ValueError("No se encontró el contenido.")

                                for campo, valor in cambios.items():
                                    full.loc[mask, campo] = valor

                                save_csv(full, CONTENIDOS_PATH)

                            st.success("Contenido actualizado correctamente.")
                            st.rerun()
                        except Exception as error:
                            st.error(f"No se pudo actualizar el contenido: {error}")

                st.divider()
                st.markdown("**Eliminar contenido**")
                st.caption(
                    "Esta acción elimina definitivamente este post del calendario."
                )
                confirmar_eliminacion = st.checkbox(
                    f"Confirmo eliminar: {tema_actual}",
                    key=f"confirmar_eliminar_contenido_{cliente}_{contenido_id}",
                )

                if st.button(
                    "Eliminar este contenido",
                    type="secondary",
                    use_container_width=True,
                    disabled=not confirmar_eliminacion,
                    key=f"eliminar_contenido_{cliente}_{contenido_id}",
                ):
                    try:
                        if usar_postgres():
                            eliminar_postgres_por_id(
                                "contenidos", contenido_id
                            )
                        else:
                            full = read_csv(CONTENIDOS_PATH, list(df.columns))
                            mask = full["id"].astype(str) == contenido_id

                            if not mask.any():
                                raise ValueError("No se encontró el contenido.")

                            save_csv(
                                full.loc[~mask].copy(),
                                CONTENIDOS_PATH,
                            )

                        st.success("Contenido eliminado correctamente.")
                        st.rerun()
                    except Exception as error:
                        st.error(f"No se pudo eliminar el contenido: {error}")


def selector_cliente_editorial(clientes, widget):
    """Share the last selection across admin views without retaining a removed account."""
    selected = st.session_state.get("cliente_editorial_activo")
    if selected not in clientes:
        selected = clientes[0]
    st.session_state[widget] = selected

    def remember():
        st.session_state["cliente_editorial_activo"] = st.session_state[widget]

    return st.selectbox("Cliente", clientes, key=widget, on_change=remember)


def render_contenidos_admin():
    clientes_df = load_clientes()

    if (
        clientes_df is None
        or clientes_df.empty
        or "cliente" not in clientes_df.columns
    ):
        header("Marketing digital", "Gestión de contenidos por cliente")
        st.info("No hay clientes disponibles.")
        return

    clientes = sorted(
        clientes_df["cliente"]
        .dropna()
        .astype(str)
        .str.strip()
        .loc[lambda serie: serie != ""]
        .unique()
        .tolist()
    )

    if not clientes:
        header("Marketing digital", "Gestión de contenidos por cliente")
        st.info("No hay clientes disponibles.")
        return

    cliente_seleccionado = selector_cliente_editorial(clientes, "cliente_contenidos_admin")

    render_marketing_digital(cliente_seleccionado)


def render_marketing_digital(cliente):
    if not cliente or cliente not in clientes_visibles_para_usuario():
        st.session_state.pop("tarea_creativa_destino", None)
        st.warning("No tenés acceso a Marketing digital para este cliente.")
        return
    open_reports = st.session_state.pop("marketing_open_reports", False)
    if st.session_state.get("tarea_creativa_destino"):
        # Explicit task navigation wins over a stale report-navigation hint.
        open_reports = False
    if editorial_para_cliente(cliente):
        render_editorial_module(cliente, "reports" if open_reports else "calendar", marketing=True)
    else:
        if st.session_state.pop("tarea_creativa_destino", None):
            st.warning("El vínculo editorial ya no está disponible. Volvé a abrir la tarea.")
            return
        # Preserve historical editing for accounts outside the modern workspace.
        legacy_key = "marketing_legacy_"+cliente
        if open_reports or legacy_key not in st.session_state:
            st.session_state[legacy_key] = "Reportes" if open_reports else "Calendario"
        mode = st.segmented_control("Marketing digital", ("Calendario", "Reportes"), key=legacy_key)
        render_contenidos_equipo(cliente, reports=mode == "Reportes")



def render_calendario(cliente, contenidos):
    if editorial_para_cliente(cliente):
        render_editorial_module(cliente)
        return
    render_calendario_legacy(cliente, contenidos)


def render_calendario_legacy(cliente, contenidos):
    header("Calendario de contenidos", f"Planificación mensual | {cliente}")

    df = filter_cliente(contenidos, cliente)

    if df.empty:
        st.info("No hay contenidos cargados para este cliente.")
        return

    df = df.copy()

    for col in ["fecha", "canal", "formato", "tema", "objetivo", "copy", "link_canva", "estado", "comentario_cliente"]:
        if col not in df.columns:
            df[col] = ""

    from am_hub_editorial_period import is_cancelled
    df = df[~df["estado"].map(is_cancelled)].copy()
    if df.empty:
        st.info("No hay contenidos para esta vista.")
        return

    df["fecha"] = df["fecha"].astype(str)
    df["mes"] = df["fecha"].str.slice(0, 7)

    meses = sorted(df["mes"].dropna().astype(str).unique().tolist())
    estados = ["Todos"] + sorted(df["estado"].dropna().astype(str).unique().tolist())
    formatos = ["Todos"] + sorted(df["formato"].dropna().astype(str).unique().tolist())

    st.markdown("### Filtros")

    f1, f2, f3 = st.columns(3)

    with f1:
        mes_sel = st.selectbox(
            "Mes",
            ["Todos"] + meses,
            index=0,
            key=f"cal_mes_{cliente}",
        )

    with f2:
        estado_sel = st.selectbox(
            "Estado",
            estados,
            key=f"cal_estado_cliente_{cliente}",
        )

    with f3:
        formato_sel = st.selectbox(
            "Formato",
            formatos,
            key=f"cal_formato_cliente_{cliente}",
        )

    vista = df.copy()

    if mes_sel != "Todos":
        vista = vista[vista["mes"] == mes_sel]

    if estado_sel != "Todos":
        vista = vista[vista["estado"].astype(str) == estado_sel]

    if formato_sel != "Todos":
        vista = vista[vista["formato"].astype(str) == formato_sel]

    if vista.empty:
        st.info("No hay contenidos para los filtros seleccionados.")
        return

    pendientes = vista["estado"].astype(str).str.contains(
        "Pendiente|revisión|aprobación|Correcciones|En diseño",
        case=False,
        na=False,
    ).sum()

    aprobados = vista["estado"].astype(str).str.contains(
        "Aprobado|Programado|Publicado",
        case=False,
        na=False,
    ).sum()

    publicados = vista["estado"].astype(str).str.contains(
        "Publicado",
        case=False,
        na=False,
    ).sum()

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total", len(vista))
    c2.metric("Pendientes", int(pendientes))
    c3.metric("Aprobados / programados", int(aprobados))
    c4.metric("Publicados", int(publicados))

    if "fecha" in vista.columns:
        vista = vista.sort_values("fecha")

    st.markdown("### Calendario")

    cols = ["fecha", "canal", "formato", "tema", "objetivo", "estado"]
    cols = [c for c in cols if c in vista.columns]

    st.dataframe(
        vista[cols],
        use_container_width=True,
        hide_index=True,
    )

    st.markdown("### Detalle de piezas")

    for _, row in vista.iterrows():
        estado = str(row.get("estado", ""))

        with st.container(border=True):
            top1, top2 = st.columns([0.72, 0.28])

            with top1:
                st.markdown(f"**{row.get('formato', '')} — {row.get('tema', '')}**")
                st.caption(f"{row.get('fecha', '')} | {row.get('canal', '')}")

            with top2:
                st.markdown(status_badge(estado), unsafe_allow_html=True)

            objetivo = str(row.get("objetivo", "")).strip()
            if objetivo:
                st.markdown("**Objetivo**")
                st.write(objetivo)

            copy_text = str(row.get("copy", "")).strip()
            if copy_text:
                with st.expander("Ver copy"):
                    st.write(copy_text)

            comentario = str(row.get("comentario_cliente", "")).strip()
            if comentario:
                with st.expander("Comentario / correcciones"):
                    st.write(comentario)

            link_canva = str(row.get("link_canva", "")).strip()
            if link_canva:
                st.link_button("Ver diseño", link_canva)


def render_aprobaciones(cliente, contenidos):
    if editorial_para_cliente(cliente):
        render_editorial_module(cliente, "approvals")
        return
    header("Aprobaciones", f"Revisión de contenidos y copies | {cliente}")

    df = filter_cliente(contenidos, cliente)

    if df.empty:
        st.info("No hay contenidos cargados para aprobar.")
        return

    df = df.copy()

    for col in ["id", "fecha", "canal", "formato", "tema", "objetivo", "copy", "link_canva", "estado", "comentario_cliente"]:
        if col not in df.columns:
            df[col] = ""

    pendientes = df[
        df["estado"].astype(str).str.contains(
            "Pendiente|revisión|aprobación|Correcciones|En diseño",
            case=False,
            na=False,
        )
    ].copy()

    aprobados = df[
        df["estado"].astype(str).str.contains(
            "Aprobado|Programado|Publicado",
            case=False,
            na=False,
        )
    ].copy()

    c1, c2, c3 = st.columns(3)
    c1.metric("Para revisar", len(pendientes))
    c2.metric("Aprobados / programados", len(aprobados))
    c3.metric("Total contenidos", len(df))

    st.markdown("### Contenidos que requieren acción")

    if pendientes.empty:
        st.success("No hay contenidos pendientes de revisión.")
    else:
        contenidos_all = contenidos.copy()

        for _, row in pendientes.sort_values("fecha").iterrows():
            row_id = row.get("id", "")
            estado_actual = str(row.get("estado", ""))

            with st.container(border=True):
                top_left, top_right = st.columns([0.72, 0.28])

                with top_left:
                    st.markdown(f"**{row.get('formato', '')} — {row.get('tema', '')}**")
                    st.caption(
                        f"{row.get('fecha', '')} | {row.get('canal', '')} | Objetivo: {row.get('objetivo', '')}"
                    )

                with top_right:
                    st.markdown(status_badge(estado_actual), unsafe_allow_html=True)

                copy_text = str(row.get("copy", "")).strip()
                if copy_text:
                    st.markdown("**Copy propuesto**")
                    st.write(copy_text)

                link_canva = str(row.get("link_canva", "")).strip()
                if link_canva:
                    st.link_button("Abrir diseño", link_canva)

                comentario = st.text_area(
                    "Comentario / correcciones",
                    value=str(row.get("comentario_cliente", "")),
                    key=f"comentario_cliente_{row_id}",
                    placeholder="Escribí cambios o comentarios para el equipo AM...",
                )

                action_left, action_right = st.columns(2)

                with action_left:
                    if st.button("Aprobar", key=f"aprobar_{row_id}", use_container_width=True):
                        contenidos_all.loc[contenidos_all["id"] == row_id, "estado"] = "Aprobado"
                        contenidos_all.loc[contenidos_all["id"] == row_id, "comentario_cliente"] = comentario
                        save_csv(contenidos_all, CONTENIDOS_PATH)
                        st.success("Contenido aprobado.")
                        st.rerun()

                with action_right:
                    if st.button("Pedir cambios", key=f"corregir_{row_id}", use_container_width=True):
                        if not comentario.strip():
                            st.error("Para pedir cambios, agregá un comentario.")
                        else:
                            contenidos_all.loc[contenidos_all["id"] == row_id, "estado"] = "Correcciones"
                            contenidos_all.loc[contenidos_all["id"] == row_id, "comentario_cliente"] = comentario
                            save_csv(contenidos_all, CONTENIDOS_PATH)
                            st.success("Pedido de cambios enviado.")
                            st.rerun()

    st.markdown("### Ya aprobados / programados")

    if aprobados.empty:
        st.info("Todavía no hay contenidos aprobados.")
    else:
        cols = ["fecha", "canal", "formato", "tema", "estado"]
        cols = [c for c in cols if c in aprobados.columns]

        st.dataframe(
            aprobados.sort_values("fecha")[cols],
            use_container_width=True,
            hide_index=True,
        )


def render_archivos_material(material_id, cargado_por, clave_contexto):
    clave_abierto = f"archivos_material_abierto_{clave_contexto}_{material_id}"
    if not st.session_state.get(clave_abierto, False):
        if st.button(
            "📎 Subir / ver archivos",
            key=f"abrir_archivos_material_{clave_contexto}_{material_id}",
            use_container_width=True,
        ):
            st.session_state[clave_abierto] = True
            st.rerun()
        return

    with st.expander("📎 Archivos del pedido", expanded=True):
        if st.button(
            "Cerrar archivos",
            key=f"cerrar_archivos_material_{clave_contexto}_{material_id}",
            use_container_width=True,
        ):
            st.session_state[clave_abierto] = False
            st.rerun()

        nuevos = st.file_uploader(
            "Cargar archivos",
            accept_multiple_files=True,
            key=f"subida_material_{clave_contexto}_{material_id}",
            help="Hasta 5 archivos por vez y 15 MB por archivo.",
        )
        if st.button(
            "Subir archivos",
            key=f"guardar_archivos_material_{clave_contexto}_{material_id}",
            disabled=not nuevos,
            use_container_width=True,
        ):
            try:
                cantidad = guardar_adjuntos_material(
                    material_id,
                    nuevos,
                    cargado_por,
                )
                st.success(f"{cantidad} archivo(s) cargado(s).")
                st.rerun()
            except Exception as exc:
                st.error(str(exc))

        adjuntos = cargar_adjuntos_material(material_id)
        if adjuntos.empty:
            st.caption("Todavía no hay archivos cargados.")
            return

        for _, adjunto in adjuntos.iterrows():
            archivo_id = str(adjunto.get("id", ""))
            nombre = str(adjunto.get("nombre", "archivo"))
            preparar_key = (
                f"material_archivo_preparado_{clave_contexto}_{material_id}"
            )
            c_nombre, c_accion = st.columns([3, 1])
            with c_nombre:
                st.caption(
                    f"{nombre} · {float(adjunto.get('tamano', 0) or 0) / 1048576:.2f} MB"
                )
            with c_accion:
                if st.button(
                    "Descargar",
                    key=f"preparar_material_{clave_contexto}_{archivo_id}",
                ):
                    st.session_state[preparar_key] = archivo_id

            if st.session_state.get(preparar_key) == archivo_id:
                archivo = cargar_archivo_material(archivo_id, material_id)
                st.download_button(
                    f"Guardar {nombre}",
                    data=base64.b64decode(
                        str(archivo.get("contenido_base64", ""))
                    ),
                    file_name=str(archivo.get("nombre", nombre)),
                    mime=str(
                        archivo.get("tipo", "application/octet-stream")
                    ),
                    key=f"descargar_material_{clave_contexto}_{archivo_id}",
                    use_container_width=True,
                )

        archivo_eliminar = st.selectbox(
            "Archivo a eliminar",
            adjuntos["id"].astype(str).tolist(),
            format_func=lambda valor: dict(
                zip(
                    adjuntos["id"].astype(str),
                    adjuntos["nombre"].astype(str),
                )
            ).get(valor, valor),
            key=f"selector_eliminar_material_{clave_contexto}_{material_id}",
        )
        confirmar = st.checkbox(
            "Confirmo eliminar el archivo",
            key=f"confirmar_eliminar_material_{clave_contexto}_{material_id}",
        )
        if st.button(
            "Eliminar archivo",
            key=f"eliminar_material_{clave_contexto}_{material_id}",
            disabled=not confirmar,
            use_container_width=True,
        ):
            try:
                eliminar_adjunto_material(archivo_eliminar, material_id)
                st.success("Archivo eliminado.")
                st.rerun()
            except Exception as exc:
                st.error(str(exc))


def render_materiales(cliente, materiales=None):
    header(
        "Pedidos de material",
        f"Solicitudes de grabación y entrega de contenidos | {cliente}",
    )

    columnas = columnas_materiales_completas()

    if materiales is None:
        df_all = load_materiales()
    else:
        df_all = materiales.copy()

    if df_all is None or df_all.empty:
        st.info("No hay pedidos de material cargados.")
        return

    df_all = df_all.copy().fillna("")

    for col in columnas:
        if col not in df_all.columns:
            df_all[col] = ""

    df_all = df_all[columnas].fillna("")

    df = df_all[
        df_all["cliente"].astype(str) == str(cliente)
    ].copy()
    df = df[df["solicitud"].astype(str).str.strip().ne("")]

    if df.empty:
        st.info("No hay pedidos de material para este cliente.")
        return

    estados_finales = [
        "Aprobado",
        "Publicado",
        "Cancelado",
    ]

    pendientes = df[
        ~df["estado"].astype(str).isin(estados_finales)
    ].copy()

    cerrados = df[
        df["estado"].astype(str).isin(estados_finales)
    ].copy()

    enviados = df[
        df["estado"].astype(str).isin(
            [
                "Enviado por cliente",
                "En revisión",
                "Requiere cambios",
                "Aprobado",
                "Publicado",
            ]
        )
    ].copy()

    k1, k2, k3 = st.columns(3)
    k1.metric("Pedidos totales", len(df))
    k2.metric("Pendientes", len(pendientes))
    k3.metric("Entregados", len(enviados))

    st.markdown("### Pedidos activos")

    if pendientes.empty:
        st.success("No tenés pedidos de material pendientes.")
    else:
        st.caption(
            "Revisá las indicaciones, grabá el material y compartí el link "
            "cuando esté listo. También podés dejar comentarios o avisar si "
            "necesitás una aclaración."
        )

        pendientes = pendientes.sort_values(
            "fecha_limite",
            ascending=True,
        )

        all_ids = load_materiales()["id"].astype(str).value_counts()
        for idx, row in pendientes.iterrows():
            material_id = str(row.get("id", idx))
            solicitud = str(
                row.get("solicitud", "") or "Material solicitado"
            )
            estado = str(
                row.get("estado", "") or "Solicitado"
            )
            fecha_limite = str(
                row.get("fecha_limite", "") or ""
            )
            responsable = str(
                row.get("responsable_cliente", "") or ""
            )
            indicaciones = str(
                row.get("observacion", "") or ""
            )
            formato = str(
                row.get("formato_sugerido", "") or ""
            )
            referencia = str(
                row.get("referencia", "") or ""
            )
            observacion_am = str(
                row.get("observacion_am", "") or ""
            )

            with st.container(border=True):
                encabezado_1, encabezado_2 = st.columns([3, 1])

                with encabezado_1:
                    st.markdown(f"### {solicitud}")

                    if responsable:
                        st.caption(
                            f"Responsable sugerido: {responsable}"
                        )

                with encabezado_2:
                    if estado == "Requiere cambios":
                        st.warning(estado)
                    elif estado in [
                        "Enviado por cliente",
                        "En revisión",
                    ]:
                        st.info(estado)
                    else:
                        st.caption(f"Estado: {estado}")

                if fecha_limite:
                    st.caption(f"Fecha límite: {fecha_limite}")

                if indicaciones:
                    st.markdown("**Indicaciones de AM Consultora**")
                    st.write(indicaciones)

                if formato:
                    st.markdown("**Formato sugerido**")
                    st.write(formato)

                if referencia:
                    st.markdown("**Referencia o ejemplo**")
                    st.write(referencia)

                    if referencia.startswith(("http://", "https://")):
                        st.link_button(
                            "Abrir referencia",
                            referencia,
                            use_container_width=True,
                        )

                if observacion_am:
                    st.markdown("**Última devolución de AM**")
                    st.warning(observacion_am)

                if not pending_material(row):
                    continue
                if not cliente or st.session_state.get("cliente") != cliente or st.session_state.get("role") != "cliente":
                    continue
                # Legacy attachments are keyed only by material ID. Never expose an ambiguous ID.
                if not material_id or all_ids.get(material_id, 0) != 1:
                    st.caption("No se puede adjuntar a este pedido. Consultá a AM.")
                    continue
                st.divider()
                st.markdown("#### Entrega del material")

                medio_actual = str(
                    row.get("medio_envio", "") or "Link cargado acá"
                )

                opciones_medio = [
                    "Link cargado acá",
                    "Drive",
                    "WeTransfer",
                    "Dropbox",
                    "Canva",
                    "WhatsApp",
                    "Mail",
                    "Otro",
                ]

                if medio_actual not in opciones_medio:
                    opciones_medio.append(medio_actual)

                medio = st.selectbox(
                    "Medio de entrega",
                    opciones_medio,
                    index=opciones_medio.index(medio_actual),
                    key=f"medio_material_cliente_{material_id}",
                )

                link_entrega = st.text_input(
                    "Link del video o archivo (opcional)",
                    value=str(
                        row.get("link_entrega", "") or ""
                    ),
                    placeholder=(
                        "Pegá un enlace de Drive, WeTransfer, "
                        "Dropbox, Canva, etc."
                    ),
                    key=f"link_material_cliente_{material_id}",
                )

                comentario = st.text_area(
                    "Comentario para AM Consultora",
                    value=str(
                        row.get("comentario_cliente", "") or ""
                    ),
                    placeholder=(
                        "Ejemplo: falta una toma, lo grabé en dos partes, "
                        "necesito confirmar una indicación..."
                    ),
                    height=100,
                    key=f"comentario_material_cliente_{material_id}",
                )

                render_archivos_material(
                    material_id,
                    st.session_state.get(
                        "name",
                        st.session_state.get("username", "Cliente"),
                    ),
                    "cliente",
                )

                tiene_archivos = not cargar_adjuntos_material(
                    material_id
                ).empty

                b1, b2 = st.columns(2)

                with b1:
                    if st.button(
                        "Guardar avance",
                        key=f"guardar_avance_material_{material_id}",
                        use_container_width=True,
                    ):
                        materiales_full = load_materiales()
                        mask = (
                            materiales_full["id"].astype(str)
                            == material_id
                        ) & materiales_full["cliente"].astype(str).eq(cliente)

                        if not mask.any():
                            st.error("No se encontró el pedido.")
                        else:
                            materiales_full.loc[
                                mask, "medio_envio"
                            ] = medio
                            materiales_full.loc[
                                mask, "link_entrega"
                            ] = link_entrega.strip()
                            materiales_full.loc[
                                mask, "comentario_cliente"
                            ] = comentario.strip()

                            if estado == "Solicitado":
                                materiales_full.loc[
                                    mask, "estado"
                                ] = "En preparación"

                            materiales_full.loc[
                                mask, "fecha_actualizacion"
                            ] = date.today().strftime("%Y-%m-%d")
                            materiales_full.loc[
                                mask, "actualizado_por"
                            ] = st.session_state.get(
                                "name",
                                st.session_state.get(
                                    "username",
                                    "Cliente",
                                ),
                            )

                            save_csv(
                                materiales_full,
                                MATERIALES_PATH,
                            )
                            st.success("Avance guardado.")
                            st.rerun()

                with b2:
                    puede_entregar = bool(
                        link_entrega.strip()
                        or comentario.strip()
                        or tiene_archivos
                        or medio in ["WhatsApp", "Mail"]
                    )

                    if st.button(
                        "Marcar como entregado",
                        key=f"entregar_material_{material_id}",
                        use_container_width=True,
                        disabled=not puede_entregar,
                    ):
                        materiales_full = load_materiales()
                        mask = (
                            materiales_full["id"].astype(str)
                            == material_id
                        ) & materiales_full["cliente"].astype(str).eq(cliente)

                        if not mask.any():
                            st.error("No se encontró el pedido.")
                        else:
                            materiales_full.loc[
                                mask, "estado"
                            ] = "Enviado por cliente"
                            materiales_full.loc[
                                mask, "medio_envio"
                            ] = medio
                            materiales_full.loc[
                                mask, "link_entrega"
                            ] = link_entrega.strip()
                            materiales_full.loc[
                                mask, "comentario_cliente"
                            ] = comentario.strip()
                            materiales_full.loc[
                                mask, "fecha_envio_cliente"
                            ] = date.today().strftime("%Y-%m-%d")
                            materiales_full.loc[
                                mask, "fecha_actualizacion"
                            ] = date.today().strftime("%Y-%m-%d")
                            materiales_full.loc[
                                mask, "actualizado_por"
                            ] = st.session_state.get(
                                "name",
                                st.session_state.get(
                                    "username",
                                    "Cliente",
                                ),
                            )

                            save_csv(
                                materiales_full,
                                MATERIALES_PATH,
                            )
                            st.success(
                                "Material entregado para revisión."
                            )
                            st.rerun()

    st.markdown("### Historial de pedidos")

    if cerrados.empty:
        st.caption("Todavía no hay pedidos cerrados.")
    else:
        columnas_historial = [
            "solicitud",
            "fecha_limite",
            "estado",
            "medio_envio",
            "link_entrega",
            "fecha_envio_cliente",
        ]

        st.dataframe(
            cerrados[columnas_historial],
            use_container_width=True,
            hide_index=True,
        )



def render_campanias(cliente, campanias):
    header("Campañas publicitarias", f"Seguimiento de pauta | {cliente}")

    df = filter_cliente(campanias, cliente)
    if not df.empty:
        df = df[df.apply(lambda row: visible_campaign(row.fillna("")), axis=1)]

    if df.empty:
        st.info("No hay campañas cargadas.")
        return

    presupuesto = pd.to_numeric(df["presupuesto"], errors="coerce").fillna(0).sum()
    leads = pd.to_numeric(df["leads"], errors="coerce").fillna(0).sum()
    activas = df["estado"].astype(str).str.contains("Activa", case=False, na=False).sum()

    c1, c2, c3 = st.columns(3)
    c1.metric("Presupuesto", money(presupuesto))
    c2.metric("Consultas / leads", int(leads))
    c3.metric("Campañas activas", int(activas))

    st.markdown("### Campañas")

    for _, row in df.iterrows():
        with st.container(border=True):
            st.write(f"**{row.get('campania', '')}**")
            st.caption(f"{row.get('plataforma', '')} | Objetivo: {row.get('objetivo', '')}")
            st.markdown(status_badge(row.get("estado", "")), unsafe_allow_html=True)

            ca, cb, cc = st.columns(3)
            ca.metric("Presupuesto", money(row.get("presupuesto", 0)))
            cb.metric("Consultas", row.get("leads", 0))
            cc.metric("Costo por lead", money(row.get("costo_por_lead", 0)))

            if str(row.get("observacion", "")).strip():
                st.write(row.get("observacion", ""))



def render_reportes(cliente, reportes=None):
    if editorial_para_cliente(cliente):
        render_editorial_module(cliente, "reports")
        return
    render_reportes_archivo_cliente(cliente, reportes)


def render_reportes_archivo_cliente(cliente, reportes=None):
    import base64

    reportes = load_reportes(cliente) if reportes is None else filter_cliente(reportes, cliente)
    if editorial_para_cliente(cliente):
        reportes = reportes[reportes["estado"].fillna("").str.strip().str.casefold().isin(
            ["disponible", "compartido"])]
    header("Reportería", f"Resultados mensuales y documentos | {cliente}")

    if reportes is None:
        df = load_reportes(cliente)
    else:
        df = filter_cliente(reportes, cliente)

    if df is None or df.empty:
        st.info("No hay reportes cargados.")
        return

    df = df.copy().fillna("")

    columnas = [
        "id",
        "cliente",
        "mes",
        "alcance",
        "interacciones",
        "consultas",
        "inversion",
        "estado",
        "que_funciono",
        "proximo_foco",
        "pdf_nombre",
        "pdf_tipo",
        "pdf_base64",
        "fecha_carga",
        "cargado_por",
    ]

    for col in columnas:
        if col not in df.columns:
            df[col] = ""

    opciones = []

    for idx, row in df.iterrows():
        mes = str(row.get("mes", "") or "Sin período")
        estado = str(row.get("estado", "") or "")
        etiqueta = f"{mes} · {estado}" if estado else mes
        opciones.append((idx, etiqueta))

    indice_sel = st.selectbox(
        "Seleccionar reporte",
        options=[item[0] for item in opciones],
        format_func=lambda valor: dict(opciones).get(valor, str(valor)),
        key=f"reporte_cliente_selector_{cliente}",
    )

    row = df.loc[indice_sel]

    mes = str(row.get("mes", "") or "Sin período")
    estado = str(row.get("estado", "") or "Sin estado")

    with st.container(border=True):
        c1, c2 = st.columns([3, 1])

        with c1:
            st.caption("REPORTE SELECCIONADO")
            st.markdown(f"## {mes}")

        with c2:
            st.info(estado)

    def numero_entero(valor):
        try:
            return int(float(valor or 0))
        except Exception:
            return 0

    def numero_decimal(valor):
        try:
            return float(valor or 0)
        except Exception:
            return 0.0

    alcance = numero_entero(row.get("alcance", 0))
    interacciones = numero_entero(row.get("interacciones", 0))
    consultas = numero_entero(row.get("consultas", 0))
    inversion = numero_decimal(row.get("inversion", 0))

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Alcance", f"{alcance:,}".replace(",", "."))
    k2.metric("Interacciones", f"{interacciones:,}".replace(",", "."))
    k3.metric("Consultas", consultas)
    k4.metric("Inversión", money(inversion))

    col_izq, col_der = st.columns([1, 1])

    with col_izq:
        st.markdown("### Lectura estratégica")

        with st.container(border=True):
            st.markdown("**Qué funcionó**")
            st.write(row.get("que_funciono", "") or "Sin información cargada.")

            st.markdown("**Próximo foco**")
            st.write(row.get("proximo_foco", "") or "Sin información cargada.")

    with col_der:
        st.markdown("### Documento del reporte")

        pdf_nombre = str(row.get("pdf_nombre", "") or "")
        reporte_id = str(row.get("id", indice_sel))

        if pdf_nombre:
            with st.container(border=True):
                st.markdown(f"**{pdf_nombre}**")

                fecha_carga = str(row.get("fecha_carga", "") or "")
                if fecha_carga:
                    st.caption(f"Cargado el {fecha_carga}")

                preparar_key = f"reporte_preparado_{cliente}"
                if st.button(
                    "Preparar descarga",
                    use_container_width=True,
                    key=f"preparar_reporte_{reporte_id}",
                ):
                    st.session_state[preparar_key] = reporte_id

                if st.session_state.get(preparar_key) == reporte_id:
                    archivo = cargar_archivo_reporte(reporte_id)
                    pdf_base64 = str(archivo.get("pdf_base64", "") or "")
                    try:
                        pdf_bytes = base64.b64decode(pdf_base64)
                        st.download_button(
                            "Descargar PDF",
                            data=pdf_bytes,
                            file_name=str(archivo.get("pdf_nombre", pdf_nombre)),
                            mime=str(archivo.get("pdf_tipo", "") or "application/pdf"),
                            use_container_width=True,
                            key=f"descargar_reporte_{reporte_id}",
                        )
                    except Exception:
                        st.error("El archivo PDF guardado no pudo ser leído.")
        else:
            st.info("Este reporte no tiene un PDF adjunto.")

    st.markdown("### Historial")

    columnas_historial = [
        "mes",
        "alcance",
        "interacciones",
        "consultas",
        "inversion",
        "estado",
        "pdf_nombre",
    ]

    columnas_historial = [
        col for col in columnas_historial if col in df.columns
    ]

    st.dataframe(
        df[columnas_historial],
        use_container_width=True,
        hide_index=True,
    )



def render_gestion_clientes():
    header("Clientes", "Gestión, edición y baja de clientes existentes.")

    clientes_df = read_csv(
        CLIENTES_PATH,
        [
            "cliente",
            "rubro",
            "estado",
            "plan",
            "responsable_am",
            "fecha_inicio",
            "servicio_digital",
            "servicio_consultoria",
            "servicio_contabilidad",
            "notas",
        ],
    )

    if clientes_df is None or clientes_df.empty:
        st.info("No hay clientes cargados.")
        return

    for col in [
        "cliente",
        "rubro",
        "estado",
        "plan",
        "responsable_am",
        "fecha_inicio",
        "servicio_digital",
        "servicio_consultoria",
        "servicio_contabilidad",
        "notas",
    ]:
        if col not in clientes_df.columns:
            clientes_df[col] = ""

    from sqlalchemy.exc import SQLAlchemyError
    from am_hub_bi_ui import settings as bi_settings
    with st.expander("Servicio Business Intelligence + IA"):
        bi_client = st.selectbox("Cliente del servicio", sorted(clientes_df["cliente"].dropna().unique()), key="bi_assignment_client")
        try:
            bi_settings(bi_service(bi_client), load_users())
        except (PermissionError, ValueError) as exc:
            st.warning(str(exc))
        except SQLAlchemyError:
            st.warning("La asignación BI requiere el esquema editorial disponible; no se guardó ningún cambio.")

    st.markdown("### Resumen")

    activos = clientes_df["estado"].astype(str).str.contains("Activo", case=False, na=False).sum() if "estado" in clientes_df.columns else 0
    prospectos = clientes_df["estado"].astype(str).str.contains("Prospecto", case=False, na=False).sum() if "estado" in clientes_df.columns else 0
    pausados = clientes_df["estado"].astype(str).str.contains("Pausado", case=False, na=False).sum() if "estado" in clientes_df.columns else 0

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total clientes", len(clientes_df))
    c2.metric("Activos", int(activos))
    c3.metric("Prospectos", int(prospectos))
    c4.metric("Pausados", int(pausados))

    st.markdown("### Editar clientes")

    st.caption(
        "El alta principal se hace desde Onboarding. Acá podés corregir datos, cambiar servicios, pausar o eliminar clientes."
    )

    # Normalizar tipos para que Streamlit permita editar columnas de texto sin errores.
    columnas_texto = [
        "cliente",
        "rubro",
        "estado",
        "plan",
        "responsable_am",
        "fecha_inicio",
        "servicio_digital",
        "servicio_consultoria",
        "servicio_contabilidad",
        "notas",
    ]

    for col in columnas_texto:
        if col in clientes_df.columns:
            clientes_df[col] = clientes_df[col].fillna("").astype(str)

    edited = st.data_editor(
        clientes_df,
        use_container_width=True,
        hide_index=True,
        num_rows="dynamic",
        column_config={
            "cliente": st.column_config.TextColumn("Cliente", required=True),
            "rubro": st.column_config.TextColumn("Rubro"),
            "estado": st.column_config.SelectboxColumn(
                "Estado",
                options=["Activo", "Prospecto", "Pausado", "Finalizado"],
                required=True,
            ),
            "plan": st.column_config.TextColumn("Plan / acuerdo"),
            "responsable_am": st.column_config.TextColumn("Responsable AM"),
            "fecha_inicio": st.column_config.TextColumn("Fecha inicio"),
            "servicio_digital": st.column_config.SelectboxColumn(
                "Ecosistema digital",
                options=["Sí", "No"],
                required=True,
            ),
            "servicio_consultoria": st.column_config.SelectboxColumn(
                "Consultoría",
                options=["Sí", "No"],
                required=True,
            ),
            "servicio_contabilidad": st.column_config.SelectboxColumn(
                "Cash Flow / gestión",
                options=["Sí", "No"],
                required=True,
            ),
            "notas": st.column_config.TextColumn("Notas"),
        },
        key="gestion_clientes_editor",
    )

    if st.button("Guardar cambios de clientes", use_container_width=True):
        save_csv(edited, CLIENTES_PATH)
        st.success("Clientes actualizados.")
        st.rerun()

    st.markdown("### Eliminar cliente")

    clientes_lista = sorted(clientes_df["cliente"].dropna().astype(str).unique().tolist())

    with st.form("form_eliminar_cliente"):
        cliente_eliminar = st.selectbox("Cliente a eliminar", clientes_lista)
        modo_baja = st.radio(
            "Tipo de baja",
            [
                "Solo eliminar de Clientes",
                "Eliminar cliente y datos vinculados",
            ],
            help="La segunda opción elimina también contenidos, materiales, campañas, reportes, objetivos, cash flow, asignaciones y usuarios cliente vinculados.",
        )

        confirmar = st.checkbox(f"Confirmo eliminar: {cliente_eliminar}")

        eliminar = st.form_submit_button("Eliminar cliente", use_container_width=True)

        if eliminar:
            if not confirmar:
                st.error("Marcá la confirmación antes de eliminar.")
                return

            cliente_eliminar = str(cliente_eliminar)

            clientes_nuevo = clientes_df[
                clientes_df["cliente"].astype(str) != cliente_eliminar
            ].copy()

            save_csv(clientes_nuevo, CLIENTES_PATH)

            if modo_baja == "Eliminar cliente y datos vinculados":
                archivos_cliente = [
                    CONTENIDOS_PATH,
                    MATERIALES_PATH,
                    CAMPANIAS_PATH,
                    REPORTES_PATH,
                    OBJETIVOS_PATH,
                    MINUTAS_PATH,
                    DOCUMENTOS_PATH,
                    INDICADORES_PATH,
                ]

                if "INDICADORES_MOVIMIENTOS_PATH" in globals():
                    archivos_cliente.append(INDICADORES_MOVIMIENTOS_PATH)

                if "ASIGNACIONES_EQUIPO_PATH" in globals():
                    archivos_cliente.append(ASIGNACIONES_EQUIPO_PATH)

                for archivo in archivos_cliente:
                    try:
                        df_archivo = pd.read_csv(archivo)

                        if "cliente" in df_archivo.columns:
                            df_archivo = df_archivo[
                                df_archivo["cliente"].astype(str) != cliente_eliminar
                            ].copy()
                            df_archivo.to_csv(archivo, index=False)
                    except Exception:
                        pass

                try:
                    usuarios_df = load_users_df()
                    if "cliente" in usuarios_df.columns:
                        usuarios_df = usuarios_df[
                            usuarios_df["cliente"].astype(str) != cliente_eliminar
                        ].copy()
                        save_users_df(usuarios_df)
                except Exception:
                    pass

            st.success("Cliente eliminado correctamente.")
            st.rerun()



def render_review_contact_settings(cliente):
    # Private internal configuration; reuse current user/client/editorial checks.
    if st.session_state.get("role") not in ("admin", "admin_general"):
        return
    if cliente not in clientes_visibles_para_usuario() or not editorial_para_cliente(cliente):
        return
    repo = editorial_repo(cliente)
    if repo is None:
        return
    from am_hub_review_contact import render_contact
    # Host-maintained binding, never populated from the editable email field.
    try:
        bindings = dict(st.secrets.get("review_mail", {}).get("recipients", {}))
        if not isinstance(bindings, dict):
            bindings = {}
    except Exception:
        # Missing/malformed optional secrets must not break ficha/onboarding.
        bindings = {}
    render_contact(st, repo, load_users, bindings)


def render_onboarding_cliente():
    header("Onboarding", "Alta integral de cliente, servicios contratados y usuario de acceso.")

    role = st.session_state.get("role", "")

    if role not in ["admin_general", "admin"]:
        st.error("No tenés permisos para acceder al onboarding.")
        return

    if role == "admin_general" and st.checkbox(
            "Proyectar próximas obligaciones (solo lectura)", key="fiscal_upcoming_preview"):
        if not usar_postgres():
            st.warning("La proyección fiscal requiere conexión a la base compartida.")
            return
        from am_hub_fiscal_upcoming_ui import render_upcoming_from_store
        render_upcoming_from_store(st, get_postgres_engine())
        return

    with st.expander("Correo para avisos de revisión · después del alta"):
        review_clients = [c for c in clientes_visibles_para_usuario() if editorial_para_cliente(c)]
        if review_clients:
            review_client = st.selectbox("Cliente para avisos de revisión", review_clients, key="onboarding_review_client")
            render_review_contact_settings(review_client)
        else:
            st.info("Después de dar de alta al cliente y su acceso, configurá aquí el correo opcional. No se infieren destinatarios.")

    onboarding_flow = st.radio("Servicio / tipo de alta", ["Contabilidad / gestión", "Otros servicios y accesos"], key="onboarding_flow")
    if onboarding_flow == "Contabilidad / gestión":
        if not usar_postgres():
            st.warning("El alta fiscal segura requiere conexión a la base compartida. No se modificaron archivos locales.")
            return
        asegurar_tablas_fiscales()
        from am_hub_fiscal_onboarding_ui import render_fiscal_onboarding
        def onboarding_saved(result):
            _limpiar_cache_postgres()
            registrar_actividad("conciliar", "onboarding_fiscal", detalle=json.dumps(result, ensure_ascii=False, default=str))
        render_fiscal_onboarding(st, get_postgres_engine(), actor=st.session_state.get("name", st.session_state.get("username", "")), on_saved=onboarding_saved)
        return
    st.info("Este formulario administra otros servicios y accesos. Para contabilidad, elegí Contabilidad / gestión arriba: se reutilizan las fichas y tarjetas existentes.")

    clientes_df = read_csv(
        CLIENTES_PATH,
        [
            "cliente",
            "rubro",
            "estado",
            "plan",
            "responsable_am",
            "fecha_inicio",
            "servicio_digital",
            "servicio_consultoria",
            "servicio_contabilidad",
            "notas",
        ],
    )

    usuarios_df = read_csv(
        USUARIOS_PATH,
        ["username", "password", "role", "name", "cliente", "activo", "idioma"],
    )

    for col in ["servicio_digital", "servicio_consultoria", "servicio_contabilidad"]:
        if col not in clientes_df.columns:
            clientes_df[col] = "No"

    st.markdown("### Nuevo cliente")

    with st.form("form_onboarding_cliente"):
        st.markdown("#### Datos del cliente")

        c1, c2, c3 = st.columns(3)

        with c1:
            cliente = st.text_input("Nombre del cliente / marca")
            rubro = st.text_input("Rubro")

        with c2:
            estado = st.selectbox("Estado", ["Activo", "Prospecto", "Pausado", "Finalizado"], index=0)
            plan = st.text_input("Plan / acuerdo comercial")

        with c3:
            responsable_am = st.text_input("Responsable AM", value=st.session_state.get("name", "AM Consultora"))
            fecha_inicio = st.date_input("Fecha de inicio")

        st.markdown("#### Servicios contratados")

        s1, s2, s3 = st.columns(3)

        with s1:
            servicio_digital = st.checkbox("Ecosistema digital")

        with s2:
            servicio_consultoria = st.checkbox("Consultoría")

        with s3:
            servicio_contabilidad = False
            st.caption("Contabilidad / gestión tiene su alta fiscal en el selector superior.")

        notas = st.text_area("Notas internas")

        st.markdown("#### Equipo AM asignado")

        equipos_disponibles = usuarios_equipo_disponibles()
        equipo_asignado = st.multiselect(
            "Asignar este cliente a usuarios internos",
            equipos_disponibles,
            default=[st.session_state.get("username", "")] if st.session_state.get("username", "") in equipos_disponibles else [],
        )

        st.markdown("#### Acceso del cliente")

        crear_usuario = st.checkbox("Crear usuario de acceso para este cliente", value=True)

        u1, u2, u3 = st.columns(3)

        with u1:
            username = st.text_input(
                "Usuario",
                placeholder="Ejemplo: cliente_cooperativa",
                disabled=not crear_usuario,
            )

        with u2:
            password = st.text_input(
                "Contraseña inicial",
                type="password",
                disabled=not crear_usuario,
            )

        with u3:
            name = st.text_input(
                "Nombre visible",
                placeholder="Ejemplo: Cooperativa Villa Adelina",
                disabled=not crear_usuario,
            )

        submitted = st.form_submit_button("Crear cliente y acceso", use_container_width=True)

        if submitted:
            cliente_limpio = cliente.strip()

            if not cliente_limpio:
                st.error("El nombre del cliente es obligatorio.")
                return

            if not servicio_digital and not servicio_consultoria and not servicio_contabilidad:
                st.error("Seleccioná al menos un servicio contratado.")
                return

            if "cliente" in clientes_df.columns:
                existe_cliente = clientes_df["cliente"].astype(str).str.strip().str.lower().eq(cliente_limpio.lower()).any()
            else:
                existe_cliente = False

            if existe_cliente:
                st.error("Ya existe un cliente con ese nombre. Revisá el menú Clientes o usá otro nombre.")
                return

            if crear_usuario:
                if not username.strip():
                    st.error("El usuario es obligatorio si vas a crear el acceso.")
                    return

                if not password.strip():
                    st.error("La contraseña es obligatoria si vas a crear el acceso.")
                    return

                usuario_limpio = username.strip()

                existe_usuario = usuarios_df["username"].astype(str).str.strip().str.lower().eq(usuario_limpio.lower()).any()

                if existe_usuario:
                    st.error("Ya existe un usuario con ese nombre. Elegí otro usuario.")
                    return

            nuevo_cliente = {
                "cliente": cliente_limpio,
                "rubro": rubro,
                "estado": estado,
                "plan": plan,
                "responsable_am": responsable_am,
                "fecha_inicio": fecha_inicio.strftime("%Y-%m-%d"),
                "servicio_digital": "Sí" if servicio_digital else "No",
                "servicio_consultoria": "Sí" if servicio_consultoria else "No",
                "servicio_contabilidad": "Sí" if servicio_contabilidad else "No",
                "notas": notas,
            }

            clientes_actualizado = pd.concat(
                [clientes_df, pd.DataFrame([nuevo_cliente])],
                ignore_index=True,
            )

            save_csv(clientes_actualizado, CLIENTES_PATH)

            if crear_usuario:
                nuevo_usuario = {
                    "username": username.strip(),
                    "password": password.strip(),
                    "role": "cliente",
                    "name": name.strip() if name.strip() else cliente_limpio,
                    "cliente": cliente_limpio,
                    "activo": "Sí",
                    "idioma": "es",
                }

                usuarios_actualizado = pd.concat(
                    [usuarios_df, pd.DataFrame([nuevo_usuario])],
                    ignore_index=True,
                )

                save_csv(usuarios_actualizado, USUARIOS_PATH)

            asignaciones_df = cargar_asignaciones_equipo()
            nuevas_asignaciones = []
            next_id = siguiente_id_asignacion(asignaciones_df)

            for usuario_equipo in equipo_asignado:
                nuevas_asignaciones.append({
                    "id": next_id,
                    "username": usuario_equipo,
                    "cliente": cliente_limpio,
                    "activo": "Sí",
                })
                next_id += 1

            if nuevas_asignaciones:
                asignaciones_actualizado = pd.concat(
                    [asignaciones_df, pd.DataFrame(nuevas_asignaciones)],
                    ignore_index=True,
                )
                save_csv(asignaciones_actualizado, ASIGNACIONES_EQUIPO_PATH)

            if servicio_contabilidad:
                perfil_inicial = {columna: "" for columna in FISCAL_CLIENTE_COLUMNAS}
                perfil_inicial.update({
                    "id": f"FCLI-{uuid.uuid4().hex}", "cliente": cliente_limpio,
                    "razon_social": cliente_limpio, "mes_cierre_ejercicio": "12",
                    "fecha_actualizacion": _fiscal_timestamp(),
                    "actualizado_por": st.session_state.get("username", ""),
                })
                _upsert_tabla_fiscal(
                    FISCAL_CLIENTES_PATH, FISCAL_CLIENTE_COLUMNAS, perfil_inicial,
                )
            st.session_state["ficha_cliente_destino"] = cliente_limpio
            st.session_state["menu_admin_destino"] = "Ficha cliente"
            st.success("Cliente creado. Continuá con su ficha maestra.")
            st.rerun()

    st.markdown("### Últimos clientes cargados")

    if clientes_df is None or clientes_df.empty:
        st.info("Todavía no hay clientes cargados.")
    else:
        columnas = [
            "cliente",
            "estado",
            "plan",
            "responsable_am",
            "servicio_digital",
            "servicio_consultoria",
            "servicio_contabilidad",
        ]
        columnas = [c for c in columnas if c in clientes_df.columns]

        st.dataframe(
            clientes_df[columnas].tail(10),
            use_container_width=True,
            hide_index=True,
        )

    st.markdown("### Usuarios cliente activos")

    if usuarios_df is None or usuarios_df.empty:
        st.info("Todavía no hay usuarios cargados.")
    else:
        vista_usuarios = usuarios_df.copy()

        if "role" in vista_usuarios.columns:
            vista_usuarios = vista_usuarios[vista_usuarios["role"].astype(str) == "cliente"]

        columnas_u = ["username", "name", "cliente", "activo"]
        columnas_u = [c for c in columnas_u if c in vista_usuarios.columns]

        st.dataframe(
            vista_usuarios[columnas_u].tail(10),
            use_container_width=True,
            hide_index=True,
        )



def render_registro_usuarios_seguro(df):
    """Read-only browser registry: no credential values, no table writer."""
    if st.session_state.get("role", "") not in ("admin_general", "admin"):
        st.error("No tenés permisos para consultar usuarios.")
        return
    try:
        vista = user_metadata_view(df)
    except (ValueError, KeyError):
        st.error("No fue posible preparar una vista segura de usuarios.")
        return
    st.caption("Consulta de usuarios sin contraseñas. Para altas, bajas y asignaciones usá los formularios específicos; la edición masiva está deshabilitada temporalmente.")
    st.dataframe(vista, use_container_width=True, hide_index=True)


def render_usuarios(clientes):
    if st.session_state.get("role", "") not in ("admin_general", "admin"):
        st.error("No tenés permisos para gestionar usuarios.")
        return
    header("Usuarios", "Alta, edición y permisos de acceso al portal")

    df = load_users_df()

    st.markdown(
        """
        <div style="
            background: #FFFFFF;
            border: 1px solid #E5E7EB;
            border-radius: 22px;
            padding: 22px 26px;
            margin-bottom: 22px;
            box-shadow: 0 12px 30px rgba(16, 24, 40, 0.05);
        ">
            <div style="font-size:1.2rem; font-weight:850; color:#172033; margin-bottom:6px;">
                Gestión de accesos
            </div>
            <div style="font-size:0.95rem; color:#667085; line-height:1.45;">
                Creá usuarios para clientes y asistentes. Los usuarios cliente ven solo su portal; los asistentes pueden cargar y gestionar información interna.
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    c1, c2, c3 = st.columns(3)
    c1.metric("Usuarios activos", len(df[df["activo"].astype(str).str.lower().isin(["sí", "si", "activo", "true", "1"])]))
    c2.metric("Clientes", len(df[df["role"] == "cliente"]))
    c3.metric("Equipo AM", len(df[df["role"].isin(["admin_general", "admin", "equipo", "contador"])]))

    st.markdown("### Crear nuevo usuario")

    clientes_lista = [""]
    if clientes is not None and not clientes.empty and "cliente" in clientes.columns:
        clientes_lista += sorted(clientes["cliente"].dropna().astype(str).unique().tolist())

    with st.form("crear_usuario_form"):
        col1, col2, col3 = st.columns(3)

        with col1:
            username = st.text_input("Usuario")
            name = st.text_input("Nombre visible")

        with col2:
            password = st.text_input("Contraseña", type="password")
            role = st.selectbox("Rol", ["cliente", "equipo", "contador", "admin", "admin_general"])

        with col3:
            cliente = st.selectbox("Cliente asociado solo si el rol es cliente", clientes_lista)
            activo = st.selectbox("Activo", ["Sí", "No"])
            idioma = st.selectbox(
                "Idioma",
                list(LANGUAGES.keys()),
                format_func=lambda value: LANGUAGES[value],
            )

        st.markdown("#### Permisos para equipo interno")
        st.info("Los permisos del equipo se calculan según los clientes asignados. La asignación se gestiona más abajo.")
        permiso_todos = False
        permiso_digital = False
        permiso_consultoria = False
        permiso_contabilidad = False

        crear = st.form_submit_button("Crear usuario")

        if crear:
            username = username.strip()

            if not username:
                st.error("El usuario no puede estar vacío.")
            elif username in df["username"].astype(str).tolist():
                st.error("Ya existe un usuario con ese nombre.")
            elif role == "cliente" and not cliente:
                st.error("Los usuarios cliente deben tener un cliente asociado.")
            else:
                nuevo = pd.DataFrame([
                    {
                        "username": username,
                        "password": password,
                        "role": role,
                        "name": name,
                        "cliente": cliente,
                        "activo": activo,
                        "idioma": idioma,
                        "permiso_todos": "Sí" if permiso_todos else "No",
                        "permiso_digital": "Sí" if permiso_digital else "No",
                        "permiso_consultoria": "Sí" if permiso_consultoria else "No",
                        "permiso_contabilidad": "Sí" if permiso_contabilidad else "No",
                    }
                ])

                df = pd.concat([df, nuevo], ignore_index=True)
                save_users_df(df)
                st.success("Usuario creado correctamente.")
                st.rerun()

    st.markdown("### Baja rápida de usuarios")

    usuarios_eliminables = []
    if df is not None and not df.empty and "username" in df.columns:
        usuarios_eliminables = sorted(df["username"].dropna().astype(str).unique().tolist())

    with st.form("form_baja_usuario"):
        usuario_baja = st.selectbox("Usuario", usuarios_eliminables)
        accion_usuario = st.radio(
            "Acción",
            ["Desactivar usuario", "Eliminar usuario definitivamente"],
        )
        confirmar_usuario = st.checkbox(f"Confirmo la acción sobre el usuario: {usuario_baja}")

        ejecutar_baja = st.form_submit_button("Aplicar acción sobre usuario", use_container_width=True)

        if ejecutar_baja:
            if not confirmar_usuario:
                st.error("Marcá la confirmación antes de aplicar la acción.")
            elif usuario_baja == st.session_state.get("username", "") and accion_usuario == "Eliminar usuario definitivamente":
                st.error("No podés eliminar tu propio usuario desde esta pantalla.")
            else:
                df_actualizado = df.copy()

                if accion_usuario == "Desactivar usuario":
                    df_actualizado.loc[
                        df_actualizado["username"].astype(str) == str(usuario_baja),
                        "activo"
                    ] = "No"
                else:
                    df_actualizado = df_actualizado[
                        df_actualizado["username"].astype(str) != str(usuario_baja)
                    ].copy()

                    if "ASIGNACIONES_EQUIPO_PATH" in globals():
                        try:
                            asignaciones = cargar_asignaciones_equipo()
                            asignaciones = asignaciones[
                                asignaciones["username"].astype(str) != str(usuario_baja)
                            ].copy()
                            save_csv(asignaciones, ASIGNACIONES_EQUIPO_PATH)
                        except Exception:
                            pass

                save_users_df(df_actualizado)
                st.success("Usuario actualizado correctamente.")
                st.rerun()


    st.markdown("### Usuarios existentes (solo lectura)")
    render_registro_usuarios_seguro(df)

    st.markdown("### Asignaciones de equipo por cliente")

    asignaciones_df = cargar_asignaciones_equipo()

    equipos_lista = usuarios_equipo_disponibles()

    clientes_activos = clientes.copy()
    if clientes_activos is not None and not clientes_activos.empty and "estado" in clientes_activos.columns:
        clientes_activos = clientes_activos[clientes_activos["estado"].astype(str).isin(["Activo", "Prospecto"])]

    clientes_asignables = []
    if clientes_activos is not None and not clientes_activos.empty and "cliente" in clientes_activos.columns:
        clientes_asignables = sorted(clientes_activos["cliente"].dropna().astype(str).unique().tolist())

    usuario_equipo = st.selectbox(
        "Usuario interno",
        equipos_lista,
        key="usuario_asignaciones_equipo",
    )
    clientes_actuales_usuario = clientes_asignados_activos(
        asignaciones_df,
        usuario_equipo,
        clientes_asignables,
    )

    with st.form("form_asignar_clientes_equipo"):
        clientes_seleccionados = st.multiselect(
            "Clientes asignados",
            clientes_asignables,
            default=clientes_actuales_usuario,
            help=(
                "Este listado define exactamente qué clientes y tarjetas del "
                "Plan de trabajo puede ver el perfil."
            ),
        )

        guardar_asignacion = st.form_submit_button("Guardar asignaciones", use_container_width=True)

        if guardar_asignacion:
            if not usuario_equipo:
                st.error("Seleccioná un usuario interno.")
            else:
                base = asignaciones_df.copy()

                # Desactivar asignaciones previas de ese usuario.
                if not base.empty:
                    base.loc[base["username"].astype(str) == str(usuario_equipo), "activo"] = "No"

                next_id = siguiente_id_asignacion(base)
                nuevas = []

                existentes = set(
                    zip(
                        base["username"].astype(str),
                        base["cliente"].astype(str),
                    )
                ) if not base.empty else set()

                for cliente_sel in clientes_seleccionados:
                    par = (usuario_equipo, cliente_sel)

                    if par in existentes:
                        base.loc[
                            (base["username"].astype(str) == str(usuario_equipo))
                            & (base["cliente"].astype(str) == str(cliente_sel)),
                            "activo"
                        ] = "Sí"
                    else:
                        nuevas.append({
                            "id": next_id,
                            "username": usuario_equipo,
                            "cliente": cliente_sel,
                            "activo": "Sí",
                        })
                        next_id += 1

                if nuevas:
                    base = pd.concat([base, pd.DataFrame(nuevas)], ignore_index=True)

                base = base.drop_duplicates(
                    subset=["username", "cliente"],
                    keep="last",
                )

                save_csv(base, ASIGNACIONES_EQUIPO_PATH)
                st.success("Asignaciones actualizadas.")
                st.rerun()

    if asignaciones_df is None or asignaciones_df.empty:
        st.info("Todavía no hay asignaciones de equipo.")
    else:
        st.dataframe(
            asignaciones_df.sort_values(["username", "cliente"]),
            use_container_width=True,
            hide_index=True,
        )






def render_edicion_rapida(clientes, contenidos, materiales, campanias, reportes, tareas):
    header("Edición rápida", "Panel general para modificar datos operativos del portal.")

    role = st.session_state.get("role", "")

    if role not in ["admin_general", "admin"]:
        st.error("No tenés permisos para acceder a edición rápida.")
        return

    st.warning(
        "Este panel permite editar datos en tabla. Usalo para correcciones rápidas, altas masivas o ajustes operativos."
    )

    tabs = st.tabs([
        "Usuarios",
        "Clientes",
        "Contenidos",
        "Materiales",
        "Campañas",
        "Reportes",
        "Tareas",
    ])

    with tabs[0]:
        st.markdown("### Usuarios")
        usuarios_df = load_users_df()

        render_registro_usuarios_seguro(usuarios_df)

    with tabs[1]:
        st.markdown("### Clientes")
        edited = st.data_editor(
            clientes,
            use_container_width=True,
            hide_index=True,
            num_rows="dynamic",
            key="editor_rapido_clientes",
        )

        if st.button("Guardar clientes", use_container_width=True, key="guardar_rapido_clientes"):
            save_csv(edited, CLIENTES_PATH)
            st.success("Clientes guardados.")
            st.rerun()

    with tabs[2]:
        st.markdown("### Contenidos")
        edited = st.data_editor(
            contenidos,
            use_container_width=True,
            hide_index=True,
            num_rows="dynamic",
            key="editor_rapido_contenidos",
        )

        if st.button("Guardar contenidos", use_container_width=True, key="guardar_rapido_contenidos"):
            save_csv(edited, CONTENIDOS_PATH)
            st.success("Contenidos guardados.")
            st.rerun()

    with tabs[3]:
        st.markdown("### Materiales")
        edited = st.data_editor(
            materiales,
            use_container_width=True,
            hide_index=True,
            num_rows="dynamic",
            key="editor_rapido_materiales",
        )

        if st.button("Guardar materiales", use_container_width=True, key="guardar_rapido_materiales"):
            save_csv(edited, MATERIALES_PATH)
            st.success("Materiales guardados.")
            st.rerun()

    with tabs[4]:
        st.markdown("### Campañas")
        edited = st.data_editor(
            campanias,
            use_container_width=True,
            hide_index=True,
            num_rows="dynamic",
            key="editor_rapido_campanias",
        )

        if st.button("Guardar campañas", use_container_width=True, key="guardar_rapido_campanias"):
            save_csv(edited, CAMPANIAS_PATH)
            st.success("Campañas guardadas.")
            st.rerun()

    with tabs[5]:
        st.markdown("### Reportes")
        edited = st.data_editor(
            reportes,
            use_container_width=True,
            hide_index=True,
            num_rows="dynamic",
            key="editor_rapido_reportes",
        )

        if st.button("Guardar reportes", use_container_width=True, key="guardar_rapido_reportes"):
            save_csv(edited, REPORTES_PATH)
            st.success("Reportes guardados.")
            st.rerun()

    with tabs[6]:
        st.markdown("### Tareas")
        edited = st.data_editor(
            tareas,
            use_container_width=True,
            hide_index=True,
            num_rows="dynamic",
            key="editor_rapido_tareas",
        )

        if st.button("Guardar tareas", use_container_width=True, key="guardar_rapido_tareas"):
            try:
                edited = generar_recurrencias_desde_edicion(
                    tareas,
                    edited,
                    st.session_state.get("name", "Sistema"),
                )
            except RecurrenceDateError as exc:
                st.warning(str(exc))
                st.stop()
            save_csv(edited, TAREAS_PATH)
            st.success("Tareas guardadas.")
            st.rerun()



def cargar_objetivos(cliente=""):
    columns = [
        "id", "cliente", "servicio", "mes", "objetivo", "descripcion",
        "responsable_am", "responsable_cliente", "prioridad", "estado",
        "avance", "proxima_accion", "fecha_limite", "comentarios"
    ]

    if cliente:
        return read_csv_cliente(OBJETIVOS_PATH, columns, cliente)

    return read_csv(OBJETIVOS_PATH, columns)


def cargar_documentos():
    return read_csv(
        DOCUMENTOS_PATH,
        [
            "id", "cliente", "servicio", "categoria", "nombre", "link",
            "estado", "fecha", "observacion"
        ],
    )


def cargar_indicadores():
    return read_csv(
        INDICADORES_PATH,
        [
            "id", "cliente", "mes", "facturacion", "gastos", "inversiones",
            "resultado_estimado", "objetivo_facturacion", "objetivo_gastos",
            "objetivos_mes", "observacion_am", "observacion_cliente", "estado"
        ],
    )


def puede_ver_cuenta_corriente():
    role = st.session_state.get("role", "")
    username = st.session_state.get("username", "")

    # El cliente ve únicamente su propia cuenta corriente.
    if role == "cliente":
        return True

    # Alan / admin general puede ver y gestionar cuenta corriente.
    if role == "admin_general":
        return True

    # Fallback por si Alan quedó logueado con role admin.
    if username == "alan":
        return True

    return False



def render_resumen_cuenta_corriente_inicio(cliente, *, preview=False):
    if not preview and not puede_ver_cuenta_corriente():
        return

    columnas = [
        "id",
        "cliente",
        "mes",
        "concepto",
        "servicio",
        "importe",
        "moneda",
        "estado",
        "fecha_factura",
        "fecha_pago",
        "observacion",
        "comprobante_nombre",
        "comprobante_tipo",
        "comprobante_base64",
        "fecha_carga",
        "cargado_por",
    ]

    if usar_postgres():
        asegurar_columnas_cuenta_corriente_postgres()
    cuenta = read_csv_cliente(CUENTA_CORRIENTE_PATH, columnas, cliente)
    if cuenta is None or cuenta.empty:
        return

    def formato_moneda(valor, moneda="ARS"):
        try:
            simbolo = "US$" if moneda == "USD" else "$"
            decimales = 2 if moneda == "USD" else 0
            return f"{simbolo} {float(valor):,.{decimales}f}".replace(",", ".")
        except Exception:
            return "US$ 0.00" if moneda == "USD" else "$ 0"

    if cuenta is None or cuenta.empty:
        saldos_adeudados = {"ARS": 0.0, "USD": 0.0}
        movimientos_pendientes = 0
        resumen_servicios = pd.DataFrame(columns=["servicio", "moneda", "importe"])
    else:
        cuenta = cuenta.copy().fillna("")

        if "servicio" not in cuenta.columns:
            cuenta["servicio"] = "General"

        cuenta["servicio"] = cuenta["servicio"].replace("", "General")
        cuenta["moneda"] = cuenta["moneda"].astype(str).str.strip().str.upper().replace("", "ARS")
        cuenta.loc[~cuenta["moneda"].isin(["ARS", "USD"]), "moneda"] = "ARS"
        cuenta["importe"] = pd.to_numeric(cuenta["importe"], errors="coerce").fillna(0)

        estados_sin_deuda = ["Pagado", "Bonificado"]
        pendientes = cuenta[
            ~cuenta["estado"].astype(str).isin(estados_sin_deuda)
        ].copy()

        saldos_adeudados = {
            moneda: float(pendientes.loc[pendientes["moneda"].eq(moneda), "importe"].sum())
            for moneda in ["ARS", "USD"]
        }
        movimientos_pendientes = len(pendientes)

        if pendientes.empty:
            resumen_servicios = pd.DataFrame(columns=["servicio", "moneda", "importe"])
        else:
            resumen_servicios = (
                pendientes
                .groupby(["servicio", "moneda"], dropna=False)["importe"]
                .sum()
                .reset_index()
                .sort_values("importe", ascending=False)
            )

    hay_deuda = any(valor > 0 for valor in saldos_adeudados.values())
    if hay_deuda:
        estado_label = "Pendiente de pago"
        boton_label = "Registrar pago"
        detalle = f"{movimientos_pendientes} movimiento(s) pendiente(s)"
    else:
        estado_label = "Al día"
        boton_label = "Ver cuenta corriente"
        detalle = "Sin saldo adeudado"

    with st.container(border=True):
        c1, c2, c3, c4 = st.columns([2.1, 1.4, 2.3, 1.5])

        with c1:
            st.caption("CUENTA CORRIENTE")
            st.markdown("**Saldo adeudado**")

        with c2:
            saldos_texto = " · ".join(
                formato_moneda(saldos_adeudados[moneda], moneda)
                for moneda in ["ARS", "USD"]
                if saldos_adeudados[moneda] > 0
            ) or "$ 0"
            st.markdown(f"### {saldos_texto}")
            st.caption(detalle)

        with c3:
            if not resumen_servicios.empty:
                servicios_txt = []
                for _, row in resumen_servicios.iterrows():
                    servicio = str(row.get("servicio", "") or "General")
                    importe_servicio = formato_moneda(
                        row.get("importe", 0), row.get("moneda", "ARS")
                    )
                    servicios_txt.append(f"{servicio}: {importe_servicio}")
                st.caption("Detalle por servicio")
                st.write(" · ".join(servicios_txt))
            else:
                st.caption("Detalle por servicio")
                st.write("Sin deuda por servicio")

        with c4:
            if hay_deuda:
                st.warning(estado_label)
            else:
                st.success(estado_label)

            if st.button(boton_label, use_container_width=True, key=f"btn_registrar_pago_inicio_{cliente}",
                         disabled=preview):
                st.session_state["menu_cliente_destino"] = "Cuenta corriente"
                st.rerun()



def cargar_tareas_propias_sin_cliente(columnas, username):
    from sqlalchemy.exc import SQLAlchemyError
    if not username:
        return []
    if usar_postgres():
        # Restrict the query itself as well as the result before display.
        consulta = sql_text(
            f'SELECT {_sql_cols(columnas)} FROM "tareas" '
            '''WHERE COALESCE(TRIM("cliente"), '') = ''
                 AND LOWER(TRIM("unidad")) = 'am consultora'
                 AND LOWER(TRIM("responsable_am")) = LOWER(TRIM(:username))'''
        )
        try:
            with get_postgres_engine().connect() as conn:
                tareas = pd.read_sql(consulta, conn, params={"username": username})
        except SQLAlchemyError:
            LOGGER.exception("No se pudieron leer tareas internas propias sin cliente.")
            return []
    else:
        tareas = read_csv(TAREAS_PATH, columnas)
    return [row for row in tareas.fillna("").to_dict("records") if owns_team_internal_task(row, username)]


def configurar_destino_tarea_propia_sin_cliente(state, role, cliente_fijo, internas_propias, tareas_vista_base):
    if role != "equipo":
        return
    id_propia = state.pop("portal_tarea_propia_sin_cliente", "")
    if not id_propia or id_propia not in internas_propias:
        return
    matches = tareas_vista_base[tareas_vista_base["id"].astype(str).eq(id_propia)]
    if len(matches) != 1:
        return
    # These are display filters only, never a permission grant.
    state["filtro_cliente_tareas_multi_equipo"] = ["Sin cliente"]
    state["filtro_unidad_tareas_multi_equipo"] = ["AM Consultora"]
    state["filtro_responsable_tareas_multi_equipo"] = [str(matches.iloc[0]["responsable_am"])]
    state["filtro_estado_tareas_multi_equipo"] = ["Activas"]
    state["filtro_categoria_tareas_multi_equipo"] = []
    state["filtro_prioridad_tareas_multi_equipo"] = []
    state["filtro_recurrencia_tareas_multi_equipo"] = []
    state[f"busqueda_tareas_visible_equipo_{cliente_fijo}"] = ""
    state["tarea_abierta_id"] = id_propia


def render_tareas_propias_portal_equipo(cliente):
    """Show no internal task data until role and active client have been checked."""
    role = st.session_state.get("role", "")
    username = st.session_state.get("username", "")
    if role != "equipo" or not username or not cliente:
        return
    clientes = clientes_visibles_para_usuario()
    if cliente not in clientes:
        return

    columnas = ["id", "cliente", "unidad", "proyecto", "responsable_am", "tarea",
                "estado", "fecha_limite", "prioridad", "checklist"]
    tareas = read_csv_clientes(TAREAS_PATH, columnas, clientes)
    name = st.session_state.get("name", "")
    identificadores = read_csv(USUARIOS_PATH, ["username", "name"]).fillna("").to_dict("records")
    propias = assigned_team_portal_tasks(
        tareas.fillna("").to_dict("records") + cargar_tareas_propias_sin_cliente(columnas, username),
        role=role, client=cliente,
        visible_clients=clientes, username=username, name=name, users=identificadores,
    )
    def mostrar(tarea, index):
        destino = str(tarea["cliente"]).strip()
        st.text(str(tarea["tarea"]).strip())
        items = parsear_checklist_tarea(tarea.get("checklist"))
        completos = sum(bool(item.get("hecho", False)) for item in items)
        st.caption(
            f"{destino or 'AM Consultora · Sin cliente'} · {tarea['estado']}"
            f" · Vence: {team_portal_due_label(tarea.get('fecha_limite'))}"
            f" · Checklist: {completos}/{len(items)}"
        )
        if "Tareas" in menu_por_servicios_cliente_para_equipo(destino or cliente) and st.button(
            "Ver en Tareas internas", key=f"abrir_tarea_propia_portal_{index}"
        ):
            st.session_state["menu_equipo_destino"] = "Tareas"
            st.session_state["portal_tareas_cliente_destino"] = destino
            if not destino:
                st.session_state["portal_tarea_propia_sin_cliente"] = str(tarea.get("id") or "")
            st.rerun()

    with st.container(border=True):
        st.subheader("Tus tareas pendientes")
        if not propias:
            st.caption("No hay tareas activas asignadas a vos en tus clientes ni internas.")
            return
        for index, tarea in enumerate(propias[:5]):
            mostrar(tarea, index)
        if len(propias) > 5:
            with st.expander(f"Ver {len(propias) - 5} tareas más"):
                for index, tarea in enumerate(propias[5:], start=5):
                    mostrar(tarea, index)


def render_inicio_cliente_ejecutivo(cliente, *, preview=False, show_balance=True):
    if not cliente or cliente not in clientes_visibles_para_usuario():
        st.warning("No hay una cuenta disponible para esta vista.")
        return
    servicios = servicios_activos_cliente(cliente)
    if not servicios.get("digital"):
        header("Inicio", f"Portal cliente | {html.escape(str(cliente))}")
    pieces, requests, materials = [], [], []
    repo = None
    strategy = {}
    checked = True
    month = editorial_now().strftime("%Y-%m")
    def line(value):
        st.markdown('<div style="overflow-wrap:anywhere;white-space:pre-wrap">' + html.escape(value)
                    + '</div>', unsafe_allow_html=True)
    if servicios.get("digital"):
        if editorial_para_cliente(cliente):
            try:
                repo = editorial_repo(cliente, client_view=True)
                if repo:
                    pieces, requests = repo.pieces(), list_tracking(repo)
                    strategy = repo.strategies().get(month, (None, {}))[1]
                else:
                    checked = False
            except EditorialUnavailable:
                checked = False
        else:
            legacy = load_contenidos(cliente).fillna("").to_dict("records")
            pieces = [dict(p, review_open=True) for p in legacy if str(p.get("estado", "")).strip().casefold()
                      in ("pendiente de aprobación", "en revisión", "a aprobar")]
        materials = load_materiales(cliente).fillna("").to_dict("records")
    approvals, deliveries, work = attention(pieces, requests, materials)
    if servicios.get("digital"):
        from am_hub_weekly_requests import review_cards
        from am_hub_client_home_ui import attention_panel, weekly_requests
        attention_panel(st, cliente, approvals, review_cards(requests), deliveries, work,
                        checked=checked, preview=preview)
        if repo:
            weekly_requests(st, repo, preview=preview)
        with st.container(border=True):
            st.markdown(f"**Estrategia del mes · {month[5:]}/{month[:4]}**")
            if strategy:
                for field, label in (("objective", "Objetivo"), ("pillars", "Pilares")):
                    if strategy.get(field):
                        line(f"{label}: {strategy[field]}")
            else:
                st.caption("Todavía no hay una estrategia compartida para este mes." if checked else
                           "No pudimos consultar la estrategia del mes.")
            if editorial_para_cliente(cliente) and st.button("Ver estrategia", key="inicio_estrategia", disabled=preview):
                st.session_state["menu_cliente_destino"] = "Estrategia"
                st.rerun()
    labels = [name for field, name in (("digital", "Ecosistema digital"), ("consultoria", "Consultoría"),
              ("contabilidad", "Contabilidad / gestión")) if servicios.get(field)]
    if labels:
        st.subheader("Servicios activos")
        st.write(" · ".join(labels))
    if show_balance:
        render_resumen_cuenta_corriente_inicio(cliente, preview=preview)





def parsear_checklist_objetivo(valor):
    import json

    if valor is None:
        return []

    if isinstance(valor, list):
        return valor

    texto = str(valor).strip()

    if not texto:
        return []

    try:
        data = json.loads(texto)
        if isinstance(data, list):
            normalizado = []
            for item in data:
                if isinstance(item, dict):
                    normalizado.append({
                        "texto": str(item.get("texto", "")).strip(),
                        "hecho": bool(item.get("hecho", False)),
                    })
                else:
                    normalizado.append({
                        "texto": str(item).strip(),
                        "hecho": False,
                    })
            return [i for i in normalizado if i.get("texto")]
    except Exception:
        pass

    items = []
    for linea in texto.splitlines():
        linea = linea.strip()
        if not linea:
            continue

        hecho = False

        if linea.lower().startswith(("[x]", "x ", "✅", "☑")):
            hecho = True
            linea = linea.replace("[x]", "", 1).replace("✅", "", 1).replace("☑", "", 1).strip()
        elif linea.lower().startswith(("[ ]", "- [ ]", "☐")):
            linea = linea.replace("[ ]", "", 1).replace("- [ ]", "", 1).replace("☐", "", 1).strip()
        elif linea.startswith("-"):
            linea = linea[1:].strip()

        if linea:
            items.append({"texto": linea, "hecho": hecho})

    return items


def serializar_checklist_objetivo(items):
    import json

    normalizado = []

    for item in items or []:
        if isinstance(item, dict):
            texto = str(item.get("texto", "")).strip()
            hecho = bool(item.get("hecho", False))
        else:
            texto = str(item).strip()
            hecho = False

        if texto:
            normalizado.append({"texto": texto, "hecho": hecho})

    return json.dumps(normalizado, ensure_ascii=False)


def avance_desde_checklist_objetivo(items, avance_manual=0):
    items = items or []

    if not items:
        try:
            return int(float(avance_manual or 0))
        except Exception:
            return 0

    total = len(items)
    hechos = sum(1 for item in items if bool(item.get("hecho", False)))

    if total == 0:
        return 0

    return int(round((hechos / total) * 100))


def checklist_desde_textarea_objetivo(texto):
    items = []

    for linea in str(texto or "").splitlines():
        linea = linea.strip()
        if not linea:
            continue

        if linea.startswith("-"):
            linea = linea[1:].strip()

        if linea:
            items.append({"texto": linea, "hecho": False})

    return items


def render_archivos_objetivo(
    objetivo_id,
    cargado_por,
    puede_eliminar=True,
    puede_cargar=True,
    tipo_contenedor="tarjeta",
):
    """Adjuntos bajo demanda; reutiliza el almacenamiento liviano de tareas."""
    clave_abierto = f"archivos_objetivo_abierto_{objetivo_id}"
    if not st.session_state.get(clave_abierto, False):
        if st.button(
            "📎 Adjuntar / ver archivos",
            key=f"abrir_archivos_objetivo_{objetivo_id}",
            use_container_width=True,
        ):
            st.session_state[clave_abierto] = True
            st.rerun()
        return

    with st.container(border=True):
        cabecera, cerrar = st.columns([3, 1])
        with cabecera:
            st.markdown("**📎 Archivos adjuntos**")
            st.caption(
                f"Máximo 5 por vez, 8 MB por archivo y 40 MB por {tipo_contenedor}."
            )
        with cerrar:
            if st.button(
                "Cerrar",
                key=f"cerrar_archivos_objetivo_{objetivo_id}",
            ):
                st.session_state[clave_abierto] = False
                st.rerun()

        if puede_cargar:
            nuevos_archivos = st.file_uploader(
                "Agregar archivos",
                type=[
                    "pdf", "doc", "docx", "xls", "xlsx", "csv", "txt",
                    "png", "jpg", "jpeg", "webp", "zip",
                ],
                accept_multiple_files=True,
                key=f"subir_archivos_objetivo_{objetivo_id}",
            )
            if st.button(
                "Subir archivos",
                key=f"guardar_archivos_objetivo_{objetivo_id}",
                disabled=not nuevos_archivos,
                use_container_width=True,
            ):
                try:
                    cantidad = guardar_adjuntos_tarea(
                        objetivo_id,
                        nuevos_archivos,
                        cargado_por,
                    )
                    st.success(f"{cantidad} archivo(s) cargado(s).")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))

        adjuntos = cargar_adjuntos_tarea(objetivo_id)
        if adjuntos.empty:
            st.caption("Todavía no hay archivos adjuntos.")
            return

        for _, adjunto in adjuntos.iterrows():
            archivo_id = str(adjunto.get("id", ""))
            nombre = str(adjunto.get("nombre", "archivo"))
            try:
                tamano_mb = float(adjunto.get("tamano", 0) or 0) / 1048576
            except Exception:
                tamano_mb = 0
            st.caption(
                f"{nombre} · {tamano_mb:.2f} MB · "
                f"{adjunto.get('cargado_por', '')}"
            )
            preparar_key = f"objetivo_archivo_preparado_{objetivo_id}"
            if st.button(
                f"Preparar {nombre}",
                key=f"preparar_archivo_objetivo_{archivo_id}",
                use_container_width=True,
            ):
                st.session_state[preparar_key] = archivo_id
            if st.session_state.get(preparar_key) == archivo_id:
                archivo = cargar_archivo_tarea(archivo_id, objetivo_id)
                contenido = str(archivo.get("contenido_base64", "") or "")
                if contenido:
                    st.download_button(
                        f"Descargar {nombre}",
                        data=base64.b64decode(contenido),
                        file_name=str(archivo.get("nombre", nombre)),
                        mime=str(
                            archivo.get("tipo", "application/octet-stream")
                        ),
                        key=f"descargar_archivo_objetivo_{archivo_id}",
                        use_container_width=True,
                    )

        if puede_eliminar:
            nombres = dict(zip(
                adjuntos["id"].astype(str),
                adjuntos["nombre"].astype(str),
            ))
            archivo_eliminar = st.selectbox(
                "Archivo a eliminar",
                list(nombres),
                format_func=lambda valor: nombres.get(valor, valor),
                key=f"archivo_eliminar_objetivo_{objetivo_id}",
            )
            confirmar = st.checkbox(
                "Confirmo eliminar el archivo",
                key=f"confirmar_archivo_objetivo_{objetivo_id}",
            )
            if st.button(
                "Eliminar archivo",
                key=f"eliminar_archivo_objetivo_{objetivo_id}",
                disabled=not confirmar,
                use_container_width=True,
            ):
                try:
                    eliminar_adjunto_tarea(archivo_eliminar, objetivo_id)
                    st.success("Archivo eliminado.")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))



def render_objetivos(cliente="", modo="cliente", mostrar_header=True):
    role = st.session_state.get("role", "")
    username = st.session_state.get("username", "")
    nombre_usuario = st.session_state.get("name", username)

    if usar_postgres():
        asegurar_columnas_objetivos_postgres()

    if mostrar_header and modo in ["admin", "equipo"]:
        subtitulo_plan = (
            "Seguimiento de frentes y compromisos por cliente."
            if modo == "admin"
            else "Consolidado de todos tus clientes asignados."
        )
        header("Plan de trabajo", subtitulo_plan)
    elif mostrar_header:
        header("Plan de trabajo", f"Seguimiento | {cliente}")

    columnas = [
        "id",
        "cliente",
        "mes",
        "objetivo",
        "descripcion",
        "responsable",
        "responsable_am",
        "responsable_cliente",
        "responsable_tipo",
        "area",
        "prioridad",
        "estado",
        "avance",
        "checklist",
        "fecha_limite",
        "comentarios",
        "fecha_carga",
        "creado_por",
        "fecha_actualizacion",
        "actualizado_por",
    ]

    clientes_permitidos_plan = clientes_visibles_para_usuario()

    if cliente:
        objetivos = read_csv_cliente(OBJETIVOS_PATH, columnas, cliente)
    elif role not in ["admin_general", "admin"]:
        objetivos = read_csv_clientes(
            OBJETIVOS_PATH,
            columnas,
            clientes_permitidos_plan,
        )
    else:
        objetivos = read_csv(OBJETIVOS_PATH, columnas)

    if objetivos is None or objetivos.empty:
        objetivos = pd.DataFrame(columns=columnas)

    objetivos = objetivos.copy().fillna("")

    # Compatibilidad con objetivos existentes:
    # las columnas nuevas deben crearse antes de recortar
    # el DataFrame a la estructura definida.
    for col in columnas:
        if col not in objetivos.columns:
            objetivos[col] = ""

    if "responsable_am" not in objetivos.columns:
        objetivos["responsable_am"] = ""

    if "responsable_cliente" not in objetivos.columns:
        objetivos["responsable_cliente"] = ""

    objetivos = objetivos[columnas].copy().fillna("")
    objetivos["area"] = objetivos["area"].map(normalizar_area_plan)

    # Se restringe antes de búsquedas, filtros, métricas y edición para que
    # un perfil sin permisos globales nunca reciba tarjetas de clientes ajenos.
    if role not in ["admin_general", "admin"]:
        objetivos = filtrar_por_clientes_permitidos(
            objetivos,
            clientes_permitidos_plan,
        )

    objetivos["cliente"] = objetivos["cliente"].astype(str).str.strip()
    objetivos["objetivo"] = objetivos["objetivo"].astype(str).str.strip()
    objetivos["estado"] = objetivos["estado"].astype(str).str.strip().replace("", "Pendiente")
    objetivos["prioridad"] = objetivos["prioridad"].astype(str).str.strip().replace("", "Media")
    objetivos["responsable"] = (
        objetivos["responsable"]
        .astype(str)
        .str.strip()
        .replace("", "AM Consultora")
    )

    objetivos["responsable_am"] = (
        objetivos["responsable_am"]
        .astype(str)
        .str.strip()
    )

    objetivos["responsable_cliente"] = (
        objetivos["responsable_cliente"]
        .astype(str)
        .str.strip()
    )

    objetivos["responsable_tipo"] = (
        objetivos["responsable_tipo"]
        .astype(str)
        .str.strip()
        .replace("", "AM Consultora")
    )

    # Compatibilidad con objetivos anteriores:
    # si solo tenían "responsable", se conserva como responsable AM.
    objetivos.loc[
        objetivos["responsable_am"].eq(""),
        "responsable_am",
    ] = objetivos.loc[
        objetivos["responsable_am"].eq(""),
        "responsable",
    ]

    objetivos["avance"] = (
        pd.to_numeric(
            objetivos["avance"],
            errors="coerce",
        )
        .fillna(0)
        .clip(0, 100)
    )

    estados = ["Pendiente", "En curso", "En revisión", "Finalizado", "Pausado"]
    prioridades = ["Alta", "Media", "Baja"]

    # ------------------------------------------------------------
    # Alta de objetivo: admin general o equipo.
    # El equipo solo puede crear objetivos para clientes asignados.
    # ------------------------------------------------------------
    puede_crear_objetivos = modo == "admin" or role in ["admin_general", "admin", "equipo"]

    if puede_crear_objetivos:
        if role == "equipo":
            if cliente:
                clientes_opciones = [cliente]
            else:
                clientes_opciones = clientes_visibles_para_usuario()
        else:
            clientes_df = load_clientes()

            if clientes_df is None or clientes_df.empty or "cliente" not in clientes_df.columns:
                clientes_opciones = []
            else:
                clientes_opciones = sorted(clientes_df["cliente"].dropna().astype(str).unique().tolist())

        with st.expander(ui("Crear nuevo frente de trabajo"), expanded=False):
            if not clientes_opciones:
                st.info("No hay clientes cargados.")
            else:
                with st.form("form_nuevo_objetivo"):
                    c1, c2 = st.columns([2, 1])

                    with c1:
                        if role == "equipo" and cliente:
                            cliente_sel = cliente
                            st.text_input("Cliente", value=cliente_sel, disabled=True)
                        else:
                            cliente_sel = st.selectbox("Cliente", clientes_opciones)

                        objetivo_txt = st.text_input(ui("Frente de trabajo"), placeholder="Example: review the operating model" if current_language() == "en" else "Ejemplo: análisis de régimen PADIC")
                        descripcion = st.text_area(ui("Descripción"), placeholder="Workstream scope or expected deliverable." if current_language() == "en" else "Detalle del frente, alcance o entregable esperado.")
                        checklist_txt = st.text_area(
                            "Checklist / workflow",
                            placeholder="Un paso por línea. Ejemplo:\nRelevar información inicial\nAnalizar normativa\nPreparar informe\nRevisar con cliente",
                            height=140,
                        )

                    with c2:
                        area = st.selectbox(ui("Área"), list(AREAS_PLAN), format_func=ui)
                        mes_ref = st.text_input("Mes", value=date.today().strftime("%Y-%m"))
                        responsable_am = st.text_input(
                            ui("Responsable AM"),
                            value=nombre_usuario or "AM Consultora",
                        )

                        responsable_cliente = st.text_input(
                            ui("Responsable del cliente"),
                            placeholder=(
                                "Persona del cliente que participa "
                                "o debe validar"
                            ),
                        )

                        responsable_tipo = st.selectbox(
                            "Responsabilidad principal",
                            ["AM Consultora", "Cliente", "Ambos"],
                            help=(
                                "Define quién tiene la próxima acción "
                                "y la etiqueta visible de la tarjeta."
                            ),
                        )

                        prioridad = st.selectbox(
                            ui("Prioridad"),
                            prioridades,
                            index=1,
                            format_func=ui,
                        )
                        estado = st.selectbox(ui("Estado inicial"), estados, format_func=ui)
                        fecha_limite = st.date_input(ui("Fecha límite"), value=date.today())

                    crear = st.form_submit_button(ui("Crear frente de trabajo"), use_container_width=True)

                    if crear:
                        if not objetivo_txt.strip():
                            st.error("El frente de trabajo no puede estar vacío.")
                        else:
                            checklist_items = checklist_desde_textarea_objetivo(checklist_txt)
                            avance_auto = avance_desde_checklist_objetivo(checklist_items, 0)

                            nuevo = {
                                "id": f"OBJ-{pd.Timestamp.now().strftime('%Y%m%d%H%M%S')}",
                                "cliente": cliente_sel,
                                "mes": mes_ref.strip(),
                                "objetivo": objetivo_txt.strip(),
                                "descripcion": descripcion.strip(),
                                "responsable": (
                                    responsable_am.strip()
                                    or "AM Consultora"
                                ),
                                "responsable_am": (
                                    responsable_am.strip()
                                    or "AM Consultora"
                                ),
                                "responsable_cliente": (
                                    responsable_cliente.strip()
                                ),
                                "responsable_tipo": responsable_tipo,
                                "area": area,
                                "prioridad": prioridad,
                                "estado": estado,
                                "avance": avance_auto,
                                "checklist": serializar_checklist_objetivo(checklist_items),
                                "fecha_limite": fecha_limite.strftime("%Y-%m-%d"),
                                "comentarios": "",
                                "fecha_carga": date.today().strftime("%Y-%m-%d"),
                                "creado_por": nombre_usuario,
                                "fecha_actualizacion": date.today().strftime("%Y-%m-%d"),
                                "actualizado_por": nombre_usuario,
                            }

                            objetivos_full = read_csv(OBJETIVOS_PATH, columnas)
                            if objetivos_full is None or objetivos_full.empty:
                                objetivos_full = pd.DataFrame(columns=columnas)

                            for col in columnas:
                                if col not in objetivos_full.columns:
                                    objetivos_full[col] = ""

                            actualizado = pd.concat(
                                [objetivos_full[columnas], pd.DataFrame([nuevo])],
                                ignore_index=True,
                            )
                            save_csv(actualizado, OBJETIVOS_PATH)
                            st.success("Frente de trabajo creado correctamente.")
                            st.rerun()

    # ------------------------------------------------------------
    # Guardado centralizado de un objetivo.
    # ------------------------------------------------------------

    def guardar_cambios_objetivo(
        objetivo_id,
        cambios,
        comentario_nuevo="",
    ):
        if usar_postgres():
            engine = get_postgres_engine()
            asegurar_columnas_objetivos_postgres()
            cambios_postgres = {
                campo: valor
                for campo, valor in cambios.items()
                if campo in columnas and campo != "id"
            }
            cambios_postgres[
                "fecha_actualizacion"
            ] = date.today().strftime("%Y-%m-%d")
            cambios_postgres[
                "actualizado_por"
            ] = nombre_usuario

            with engine.begin() as conn:
                actual = conn.execute(
                    sql_text(
                        'SELECT "comentarios" '
                        'FROM "objetivos" '
                        'WHERE "id" = :objetivo_id'
                    ),
                    {
                        "objetivo_id": str(
                            objetivo_id
                        ),
                    },
                ).mappings().first()

                if actual is None:
                    raise ValueError(
                        "No se encontró el frente de trabajo."
                    )

                if str(comentario_nuevo or "").strip():
                    anterior = str(
                        actual.get("comentarios", "")
                        or ""
                    )
                    agregado = (
                        f"{date.today().strftime('%Y-%m-%d')} "
                        f"- {nombre_usuario}: "
                        f"{str(comentario_nuevo).strip()}"
                    )
                    cambios_postgres["comentarios"] = (
                        anterior
                        + "\n"
                        + agregado
                    ).strip()

                asignaciones = ", ".join(
                    f'"{campo}" = :{campo}'
                    for campo in cambios_postgres
                )
                parametros = {
                    campo: _normalizar_valor_postgres(
                        valor
                    )
                    for campo, valor
                    in cambios_postgres.items()
                }
                parametros["objetivo_id"] = str(
                    objetivo_id
                )

                conn.execute(
                    sql_text(
                        f'UPDATE "objetivos" SET '
                        f'{asignaciones} '
                        f'WHERE "id" = :objetivo_id'
                    ),
                    parametros,
                )

            _limpiar_cache_postgres()
            return

        objetivos_full = read_csv(
            OBJETIVOS_PATH,
            columnas,
        )

        if (
            objetivos_full is None
            or objetivos_full.empty
        ):
            objetivos_full = pd.DataFrame(
                columns=columnas
            )

        for col in columnas:
            if col not in objetivos_full.columns:
                objetivos_full[col] = ""

        objetivos_full = (
            objetivos_full[columnas]
            .copy()
            .fillna("")
        )

        mask = (
            objetivos_full["id"]
            .astype(str)
            .eq(str(objetivo_id))
        )

        if not mask.any():
            raise ValueError(
                "No se encontró el frente de trabajo."
            )

        for campo, valor in cambios.items():
            if campo in objetivos_full.columns:
                objetivos_full.loc[
                    mask,
                    campo,
                ] = valor

        objetivos_full.loc[
            mask,
            "fecha_actualizacion",
        ] = date.today().strftime("%Y-%m-%d")

        objetivos_full.loc[
            mask,
            "actualizado_por",
        ] = nombre_usuario

        if str(comentario_nuevo or "").strip():
            anterior = str(
                objetivos_full.loc[
                    mask,
                    "comentarios",
                ].iloc[0]
                or ""
            )

            agregado = (
                f"{date.today().strftime('%Y-%m-%d')} "
                f"- {nombre_usuario}: "
                f"{str(comentario_nuevo).strip()}"
            )

            objetivos_full.loc[
                mask,
                "comentarios",
            ] = (
                anterior
                + "\n"
                + agregado
            ).strip()

        save_csv(
            objetivos_full,
            OBJETIVOS_PATH,
        )

    def eliminar_objetivo(objetivo_id):
        if usar_postgres():
            engine = get_postgres_engine()

            with engine.begin() as conn:
                resultado = conn.execute(
                    sql_text(
                        'DELETE FROM "objetivos" '
                        'WHERE "id" = :objetivo_id'
                    ),
                    {
                        "objetivo_id": str(
                            objetivo_id
                        ),
                    },
                )

            _limpiar_cache_postgres()

            if not resultado.rowcount:
                raise ValueError(
                    "No se encontró el frente de trabajo."
                )

            eliminar_adjuntos_de_tarea(objetivo_id)
            return

        objetivos_full = read_csv(
            OBJETIVOS_PATH,
            [],
        )

        if (
            objetivos_full is None
            or objetivos_full.empty
            or "id" not in objetivos_full.columns
        ):
            raise ValueError(
                "No se encontró el frente de trabajo."
            )

        mask = (
            objetivos_full["id"]
            .astype(str)
            .eq(str(objetivo_id))
        )

        if not mask.any():
            raise ValueError(
                "No se encontró el frente de trabajo."
            )

        save_csv(
            objetivos_full.loc[~mask].copy(),
            OBJETIVOS_PATH,
        )
        eliminar_adjuntos_de_tarea(objetivo_id)


    # ------------------------------------------------------------
    # Filtros.
    # ------------------------------------------------------------

    objetivos_vista = objetivos.copy()

    if cliente:
        objetivos_vista = objetivos_vista[
            objetivos_vista["cliente"]
            .astype(str)
            .eq(str(cliente))
        ].copy()

    busqueda_objetivos = st.text_input(
        "🔎 " + ui("Buscar en el plan de trabajo"),
        placeholder=(
            "Frente, descripción, responsable, "
            "cliente o comentario..."
        ),
        key=(
            f"buscar_objetivos_"
            f"{modo}_{cliente or 'admin'}"
        ),
    )

    areas_filtro = st.multiselect(
        ui("Área"),
        sorted(objetivos_vista["area"].unique().tolist()),
        format_func=ui,
        key=f"objetivos_area_multi_{modo}_{cliente or 'admin'}",
    )

    f1, f2, f3 = st.columns(3)

    with f1:
        if modo in ["admin", "equipo"]:
            clientes_lista = sorted(
                [
                    valor
                    for valor in objetivos_vista[
                        "cliente"
                    ]
                    .dropna()
                    .astype(str)
                    .str.strip()
                    .unique()
                    .tolist()
                    if valor
                ]
            )

            clientes_filtro = st.multiselect(
                ui("Cliente"),
                clientes_lista,
                default=[],
                key=(
                    f"objetivos_cliente_multi_"
                    f"{modo}_{cliente or 'admin'}"
                ),
            )
        else:
            clientes_filtro = []
            st.caption(f"Cliente: {cliente}")

    with f2:
        estados_filtro = st.multiselect(
            ui("Estado"),
            estados,
            default=[
                "Pendiente",
                "En curso",
                "En revisión",
                "Pausado",
            ],
            format_func=ui,
            key=(
                f"objetivos_estado_multi_"
                f"{modo}_{cliente or 'admin'}"
            ),
        )

    with f3:
        prioridades_filtro = st.multiselect(
            ui("Prioridad"),
            prioridades,
            default=[],
            format_func=ui,
            key=(
                f"objetivos_prioridad_multi_"
                f"{modo}_{cliente or 'admin'}"
            ),
        )

    f4, f5, f6 = st.columns(3)

    responsables_am_disponibles = sorted(
        [
            valor
            for valor in objetivos_vista[
                "responsable_am"
            ]
            .dropna()
            .astype(str)
            .str.strip()
            .unique()
            .tolist()
            if valor
        ]
    )

    responsables_cliente_disponibles = sorted(
        [
            valor
            for valor in objetivos_vista[
                "responsable_cliente"
            ]
            .dropna()
            .astype(str)
            .str.strip()
            .unique()
            .tolist()
            if valor
        ]
    )

    with f4:
        responsables_am_filtro = st.multiselect(
            ui("Responsable AM"),
            responsables_am_disponibles,
            default=[],
            key=(
                f"objetivos_resp_am_multi_"
                f"{modo}_{cliente or 'admin'}"
            ),
        )

    with f5:
        responsables_cliente_filtro = st.multiselect(
            "Responsable cliente",
            responsables_cliente_disponibles,
            default=[],
            key=(
                f"objetivos_resp_cliente_multi_"
                f"{modo}_{cliente or 'admin'}"
            ),
        )

    meses_disponibles = sorted(
        [
            valor
            for valor in objetivos_vista["mes"]
            .dropna()
            .astype(str)
            .str.strip()
            .unique()
            .tolist()
            if valor
        ],
        reverse=True,
    )

    with f6:
        meses_filtro = st.multiselect(
            "Mes",
            meses_disponibles,
            default=[],
            key=(
                f"objetivos_mes_multi_"
                f"{modo}_{cliente or 'admin'}"
            ),
        )

    fechas_filtro = st.multiselect(
        "Fecha de vencimiento",
        [
            "Vencidos",
            "Vencen hoy",
            "Próximos 7 días",
            "Próximos 30 días",
            "Con fecha",
            "Sin fecha",
        ],
        default=[],
        key=(
            f"objetivos_fecha_multi_"
            f"{modo}_{cliente or 'admin'}"
        ),
    )

    if areas_filtro:
        objetivos_vista = objetivos_vista[objetivos_vista["area"].isin(areas_filtro)].copy()

    if clientes_filtro:
        objetivos_vista = objetivos_vista[
            objetivos_vista["cliente"]
            .astype(str)
            .isin(clientes_filtro)
        ].copy()

    if estados_filtro:
        objetivos_vista = objetivos_vista[
            objetivos_vista["estado"]
            .astype(str)
            .isin(estados_filtro)
        ].copy()

    if prioridades_filtro:
        objetivos_vista = objetivos_vista[
            objetivos_vista["prioridad"]
            .astype(str)
            .isin(prioridades_filtro)
        ].copy()

    if responsables_am_filtro:
        objetivos_vista = objetivos_vista[
            objetivos_vista["responsable_am"]
            .astype(str)
            .isin(responsables_am_filtro)
        ].copy()

    if responsables_cliente_filtro:
        objetivos_vista = objetivos_vista[
            objetivos_vista["responsable_cliente"]
            .astype(str)
            .isin(responsables_cliente_filtro)
        ].copy()

    if meses_filtro:
        objetivos_vista = objetivos_vista[
            objetivos_vista["mes"]
            .fillna("")
            .astype(str)
            .str.strip()
            .isin(meses_filtro)
        ].copy()

    # --------------------------------------------------------
    # Fecha de vencimiento
    # --------------------------------------------------------

    if fechas_filtro:
        fechas_serie = pd.to_datetime(
            objetivos_vista["fecha_limite"]
            .replace("", pd.NA),
            errors="coerce",
        )

        estado_serie = (
            objetivos_vista["estado"]
            .fillna("")
            .astype(str)
            .str.strip()
        )

        hoy = pd.Timestamp(date.today())
        limite_7 = hoy + pd.Timedelta(days=7)
        limite_30 = hoy + pd.Timedelta(days=30)

        mascara_fecha = pd.Series(
            False,
            index=objetivos_vista.index,
        )

        if "Vencidos" in fechas_filtro:
            mascara_fecha |= (
                fechas_serie.notna()
                & (fechas_serie < hoy)
                & estado_serie.ne("Finalizado")
            )

        if "Vencen hoy" in fechas_filtro:
            mascara_fecha |= (
                fechas_serie.notna()
                & (fechas_serie == hoy)
                & estado_serie.ne("Finalizado")
            )

        if "Próximos 7 días" in fechas_filtro:
            mascara_fecha |= (
                fechas_serie.notna()
                & (fechas_serie >= hoy)
                & (fechas_serie <= limite_7)
                & estado_serie.ne("Finalizado")
            )

        if "Próximos 30 días" in fechas_filtro:
            mascara_fecha |= (
                fechas_serie.notna()
                & (fechas_serie >= hoy)
                & (fechas_serie <= limite_30)
                & estado_serie.ne("Finalizado")
            )

        if "Con fecha" in fechas_filtro:
            mascara_fecha |= fechas_serie.notna()

        if "Sin fecha" in fechas_filtro:
            mascara_fecha |= fechas_serie.isna()

        objetivos_vista = objetivos_vista[
            mascara_fecha
        ].copy()

    if str(busqueda_objetivos or "").strip():
        palabras = [
            palabra.casefold()
            for palabra in str(
                busqueda_objetivos
            ).split()
            if palabra.strip()
        ]

        columnas_busqueda = [
            columna
            for columna in [
                "objetivo",
                "area",
                "descripcion",
                "cliente",
                "responsable",
                "responsable_am",
                "responsable_cliente",
                "prioridad",
                "estado",
                "comentarios",
                "creado_por",
                "actualizado_por",
            ]
            if columna
            in objetivos_vista.columns
        ]

        texto_busqueda = pd.Series(
            "",
            index=objetivos_vista.index,
            dtype="object",
        )

        for columna in columnas_busqueda:
            texto_busqueda = (
                texto_busqueda
                + " "
                + objetivos_vista[columna]
                .fillna("")
                .astype(str)
                .str.casefold()
            )

        mascara = pd.Series(
            True,
            index=objetivos_vista.index,
        )

        for palabra in palabras:
            mascara &= texto_busqueda.str.contains(
                palabra,
                regex=False,
                na=False,
            )

        objetivos_vista = objetivos_vista[
            mascara
        ].copy()

    # ------------------------------------------------------------
    # Indicadores.
    # ------------------------------------------------------------

    k1, k2, k3, k4 = st.columns(4)

    k1.metric(
        "Frentes visibles",
        len(objetivos_vista),
    )

    k2.metric(
        "Pendientes",
        len(
            objetivos_vista[
                objetivos_vista["estado"]
                == "Pendiente"
            ]
        ),
    )

    k3.metric(
        "En curso / revisión",
        len(
            objetivos_vista[
                objetivos_vista["estado"]
                .isin([
                    "En curso",
                    "En revisión",
                ])
            ]
        ),
    )

    k4.metric(
        "Finalizados",
        len(
            objetivos_vista[
                objetivos_vista["estado"]
                == "Finalizado"
            ]
        ),
    )

    st.markdown("### Plan de trabajo")

    if objetivos_vista.empty:
        filtros_activos = []
        for etiqueta, valores in [
            ("Área", areas_filtro),
            ("Cliente", clientes_filtro),
            ("Estado", estados_filtro),
            ("Prioridad", prioridades_filtro),
            ("Responsable AM", responsables_am_filtro),
            ("Responsable cliente", responsables_cliente_filtro),
            ("Mes", meses_filtro),
            ("Fecha", fechas_filtro),
        ]:
            if valores:
                filtros_activos.append(
                    f"{etiqueta}: {' o '.join(map(str, valores))}"
                )

        if str(busqueda_objetivos or "").strip():
            filtros_activos.append(f"Búsqueda: {busqueda_objetivos}")

        if filtros_activos:
            st.warning(
                "No hay coincidencias exactas. Los distintos filtros se "
                "combinan entre sí con ‘Y’; las opciones dentro de un mismo "
                "filtro se combinan con ‘O’."
            )
            st.caption(" · ".join(filtros_activos))
        else:
            st.info("No hay frentes de trabajo cargados.")

        sufijo_filtros = f"{modo}_{cliente or 'admin'}"

        def limpiar_filtros_plan():
            st.session_state[f"objetivos_area_multi_{sufijo_filtros}"] = []
            st.session_state[f"buscar_objetivos_{sufijo_filtros}"] = ""
            st.session_state[f"objetivos_cliente_multi_{sufijo_filtros}"] = []
            st.session_state[f"objetivos_estado_multi_{sufijo_filtros}"] = [
                "Pendiente",
                "En curso",
                "En revisión",
                "Pausado",
            ]
            st.session_state[f"objetivos_prioridad_multi_{sufijo_filtros}"] = []
            st.session_state[f"objetivos_resp_am_multi_{sufijo_filtros}"] = []
            st.session_state[f"objetivos_resp_cliente_multi_{sufijo_filtros}"] = []
            st.session_state[f"objetivos_mes_multi_{sufijo_filtros}"] = []
            st.session_state[f"objetivos_fecha_multi_{sufijo_filtros}"] = []

        st.button(
            "Limpiar filtros",
            key=f"limpiar_objetivos_{sufijo_filtros}",
            on_click=limpiar_filtros_plan,
            use_container_width=True,
        )
        return

    # Los filtros determinan qué objetivos participan del tablero.
    # Este control, en cambio, define cómo se organizan visualmente.
    criterio_columnas = st.radio(
        "Organizar tarjetas por",
        [
            "Estado",
            "Fecha de vencimiento",
            "Área",
            "Cliente",
            "Prioridad",
            "Responsable AM",
            "Responsable cliente",
            "Mes",
        ],
        horizontal=True,
        key=(
            f"criterio_objetivos_"
            f"{modo}_{cliente or 'admin'}"
        ),
    )

    def grupo_vencimiento_objetivo(valor):
        fecha = pd.to_datetime(
            str(valor or "").strip(),
            errors="coerce",
        )

        if pd.isna(fecha):
            return "Sin fecha"

        hoy = date.today()
        fecha_objetivo = fecha.date()

        if fecha_objetivo < hoy:
            return "Vencidos"

        if fecha_objetivo == hoy:
            return "Vencen hoy"

        if fecha_objetivo <= hoy + pd.Timedelta(days=7):
            return "Próximos 7 días"

        if fecha_objetivo <= hoy + pd.Timedelta(days=30):
            return "Próximos 30 días"

        return "Más adelante"

    if criterio_columnas == "Estado":
        objetivos_vista["_grupo_tablero"] = (
            objetivos_vista["estado"]
            .fillna("")
            .astype(str)
            .str.strip()
            .replace("", "Sin estado")
        )
        grupos_tablero = [
            grupo
            for grupo in estados + ["Sin estado"]
            if grupo
            in set(objetivos_vista["_grupo_tablero"])
        ]

    elif criterio_columnas == "Fecha de vencimiento":
        objetivos_vista["_grupo_tablero"] = (
            objetivos_vista["fecha_limite"]
            .apply(grupo_vencimiento_objetivo)
        )
        orden_vencimientos = [
            "Vencidos",
            "Vencen hoy",
            "Próximos 7 días",
            "Próximos 30 días",
            "Más adelante",
            "Sin fecha",
        ]
        grupos_tablero = [
            grupo
            for grupo in orden_vencimientos
            if grupo
            in set(objetivos_vista["_grupo_tablero"])
        ]

    else:
        columna_por_criterio = {
            "Área": "area",
            "Cliente": "cliente",
            "Prioridad": "prioridad",
            "Responsable AM": "responsable_am",
            "Responsable cliente": "responsable_cliente",
            "Mes": "mes",
        }
        columna_grupo = columna_por_criterio[
            criterio_columnas
        ]
        etiqueta_vacia = {
            "Área": "Sin área",
            "Cliente": "Sin cliente",
            "Prioridad": "Sin prioridad",
            "Responsable AM": "Sin responsable AM",
            "Responsable cliente": "Sin responsable cliente",
            "Mes": "Sin mes",
        }[criterio_columnas]
        objetivos_vista["_grupo_tablero"] = (
            objetivos_vista[columna_grupo]
            .fillna("")
            .astype(str)
            .str.strip()
            .replace("", etiqueta_vacia)
        )
        grupos_tablero = sorted(
            objetivos_vista["_grupo_tablero"]
            .unique()
            .tolist()
        )

    puede_editar = (
        modo == "admin"
        or role
        in [
            "admin_general",
            "admin",
            "cliente",
            "equipo",
        ]
    )

    puede_editar_responsables = (
        modo == "admin"
        or role
        in [
            "admin_general",
            "admin",
            "equipo",
        ]
    )

    puede_editar_estructura = (
        modo == "admin"
        and role in ["admin_general", "admin"]
    )

    puede_eliminar = (
        modo == "admin"
        or role in [
            "admin_general",
            "admin",
            "equipo",
        ]
    ) and role != "cliente"

    # ------------------------------------------------------------
    # Secciones según la organización visual elegida.
    # Los filtros aplicados arriba permanecen independientes.
    # ------------------------------------------------------------

    max_columnas_tablero = 3

    for inicio_grupo in range(
        0,
        len(grupos_tablero),
        max_columnas_tablero,
    ):
        grupos_fila = grupos_tablero[
            inicio_grupo:
            inicio_grupo + max_columnas_tablero
        ]
        columnas_tablero = st.columns(
            len(grupos_fila)
        )

        for indice, grupo_tablero in enumerate(
            grupos_fila
        ):
            with columnas_tablero[indice]:
                subset = objetivos_vista[
                    objetivos_vista["_grupo_tablero"]
                    .astype(str)
                    .eq(grupo_tablero)
                ].copy()

                if subset.empty:
                    continue

                st.markdown("---")
                grupo_tablero_visual = {
                    "Pendiente": "Sin iniciar",
                    "Finalizado": "Finalizado",
                }.get(grupo_tablero, grupo_tablero)
                st.markdown(f"### {grupo_tablero_visual}")
                st.caption(
                    f"{len(subset)} frente(s)"
                )

                for _, row in subset.iterrows():
                    objetivo_id = str(
                        row.get("id", "")
                    )

                    cliente_txt = str(
                        row.get("cliente", "")
                    )

                    objetivo_txt = str(
                        row.get(
                            "objetivo",
                            "Sin título",
                        )
                    )

                    descripcion_txt = str(
                        row.get("descripcion", "")
                    )

                    responsable_am_txt = str(
                        row.get(
                            "responsable_am",
                            "",
                        )
                        or row.get(
                            "responsable",
                            "AM Consultora",
                        )
                    )

                    responsable_cliente_txt = str(
                        row.get(
                            "responsable_cliente",
                            "",
                        )
                    )

                    responsable_tipo_txt = str(
                        row.get("responsable_tipo", "AM Consultora")
                        or "AM Consultora"
                    ).strip()
                    if responsable_tipo_txt not in [
                        "AM Consultora", "Cliente", "Ambos",
                    ]:
                        responsable_tipo_txt = "AM Consultora"

                    area_txt = normalizar_area_plan(row.get("area", ""))

                    prioridad_txt = str(
                        row.get(
                            "prioridad",
                            "Media",
                        )
                    )

                    estado = str(
                        row.get(
                            "estado",
                            "Pendiente",
                        )
                    )

                    fecha_limite_txt = str(
                        row.get(
                            "fecha_limite",
                            "",
                        )
                    )

                    comentarios_txt = str(
                        row.get(
                            "comentarios",
                            "",
                        )
                    )

                    checklist_items = (
                        parsear_checklist_objetivo(
                            row.get(
                                "checklist",
                                "",
                            )
                        )
                    )

                    avance_val = (
                        avance_desde_checklist_objetivo(
                            checklist_items,
                            row.get(
                                "avance",
                                0,
                            ),
                        )
                    )

                    fecha_objetivo = pd.to_datetime(
                        fecha_limite_txt,
                        errors="coerce",
                    )
                    hoy_objetivo = pd.Timestamp(date.today())
                    if estado == "Finalizado":
                        vencimiento_texto = "✓ Finalizada"
                        vencimiento_fondo = "#DCFCE7"
                        vencimiento_color = "#166534"
                    elif pd.isna(fecha_objetivo):
                        vencimiento_texto = "📅 Sin fecha de vencimiento"
                        vencimiento_fondo = "#F1F5F9"
                        vencimiento_color = "#475569"
                    else:
                        fecha_legible = fecha_objetivo.strftime("%d/%m/%Y")
                        diferencia_dias = (fecha_objetivo - hoy_objetivo).days
                        if diferencia_dias < 0:
                            dias_atraso = abs(diferencia_dias)
                            vencimiento_texto = (
                                f"⚠ Vencida hace {dias_atraso} día(s) · "
                                f"{fecha_legible}"
                            )
                            vencimiento_fondo = "#FEE2E2"
                            vencimiento_color = "#991B1B"
                        elif diferencia_dias == 0:
                            vencimiento_texto = f"⏰ Vence hoy · {fecha_legible}"
                            vencimiento_fondo = "#FFEDD5"
                            vencimiento_color = "#9A3412"
                        elif diferencia_dias <= 7:
                            vencimiento_texto = (
                                f"📅 Vence en {diferencia_dias} día(s) · "
                                f"{fecha_legible}"
                            )
                            vencimiento_fondo = "#FEF3C7"
                            vencimiento_color = "#92400E"
                        else:
                            vencimiento_texto = f"📅 Vence {fecha_legible}"
                            vencimiento_fondo = "#E0E7FF"
                            vencimiento_color = "#3730A3"

                    with st.container(
                        border=True
                    ):
                        top_izq, top_der = st.columns(
                            [0.76, 0.24]
                        )

                        with top_izq:
                            if modo in ["admin", "equipo"]:
                                st.caption(
                                    cliente_txt
                                )

                            etiquetas_responsables = [(ui(area_txt), AREAS_PLAN.get(area_txt, "#64748B"))]
                            if responsable_tipo_txt in ["AM Consultora", "Ambos"]:
                                etiquetas_responsables.append(
                                    ("AM Consultora", "#1D4ED8")
                                )
                            if responsable_tipo_txt in ["Cliente", "Ambos"]:
                                etiquetas_responsables.append(
                                    (cliente_txt or "Cliente", "#15803D")
                                )
                            estado_visual = {
                                "Pendiente": "Sin iniciar",
                                "En curso": "En curso",
                                "Finalizado": "Finalizado",
                            }.get(estado, estado)
                            estado_fondo, estado_color = {
                                "Pendiente": ("#FFEDD5", "#9A3412"),
                                "En curso": ("#FEF3C7", "#92400E"),
                                "Finalizado": ("#DCFCE7", "#166534"),
                            }.get(estado, ("#F1F5F9", "#475569"))
                            etiquetas_html = "".join(
                                '<span style="display:inline-block;padding:'
                                '3px 9px;border-radius:999px;color:white;'
                                f'background:{color};font-size:0.72rem;'
                                'font-weight:700;line-height:1.5">'
                                f'{html.escape(etiqueta)}</span>'
                                for etiqueta, color in etiquetas_responsables
                            )
                            estado_html = (
                                '<span style="display:inline-block;padding:'
                                '3px 9px;border-radius:999px;'
                                f'color:{estado_color};background:{estado_fondo};'
                                'font-size:0.72rem;font-weight:800;line-height:1.5;'
                                'border:1px solid rgba(15,23,42,0.08)">'
                                f'{html.escape(estado_visual)}</span>'
                            )
                            st.markdown(
                                '<div style="font-size:1.15rem;font-weight:800;'
                                'line-height:1.3;color:#172033;margin:0 0 9px 0">'
                                f'{html.escape(objetivo_txt)}</div>'
                                '<div style="display:flex;align-items:center;'
                                'gap:6px;flex-wrap:wrap;margin-bottom:4px">'
                                f'{estado_html}{etiquetas_html}</div>',
                                unsafe_allow_html=True,
                            )

                        with top_der:
                            finalizado_actual = (
                                estado == "Finalizado"
                            )

                            finalizar = st.checkbox(
                                "Finalizado",
                                value=finalizado_actual,
                                key=(
                                    f"objetivo_finalizar_"
                                    f"{objetivo_id}"
                                ),
                                disabled=not puede_editar,
                            )

                        if finalizar != finalizado_actual:
                            try:
                                guardar_cambios_objetivo(
                                    objetivo_id,
                                    {
                                        "estado": (
                                            "Finalizado"
                                            if finalizar
                                            else "Pendiente"
                                        ),
                                        "avance": (
                                            100
                                            if finalizar
                                            else avance_val
                                        ),
                                    },
                                    (
                                        "Frente marcado "
                                        "como finalizado."
                                        if finalizar
                                        else (
                                            "Frente reabierto "
                                            "como pendiente."
                                        )
                                    ),
                                )

                                st.rerun()

                            except Exception as exc:
                                st.error(str(exc))

                        st.markdown(
                            '<div style="display:inline-flex;align-items:center;'
                            'padding:7px 10px;border-radius:7px;margin:8px 0;'
                            'font-size:0.82rem;font-weight:750;line-height:1.2;'
                            f'background:{vencimiento_fondo};'
                            f'color:{vencimiento_color}">'
                            f'{html.escape(vencimiento_texto)}</div>',
                            unsafe_allow_html=True,
                        )

                        if checklist_items:
                            items_completos = sum(
                                1 for item in checklist_items
                                if bool(item.get("hecho", False))
                            )
                            st.progress(
                                min(max(avance_val, 0), 100) / 100
                            )
                            st.caption(
                                f"Checklist · {items_completos}/"
                                f"{len(checklist_items)} completados"
                            )

                        with st.expander(
                            "Abrir tarjeta",
                            expanded=False,
                        ):
                            if descripcion_txt:
                                st.markdown(
                                    "**Descripción completa**"
                                )
                                st.write(
                                    descripcion_txt
                                )

                            st.markdown(
                                "**Checklist**"
                            )

                            checklist_actualizado = []

                            if checklist_items:
                                for i, item in enumerate(
                                    checklist_items
                                ):
                                    texto_item = str(
                                        item.get(
                                            "texto",
                                            "",
                                        )
                                    )

                                    hecho_item = bool(
                                        item.get(
                                            "hecho",
                                            False,
                                        )
                                    )

                                    hecho_nuevo = st.checkbox(
                                        texto_item,
                                        value=hecho_item,
                                        key=(
                                            f"check_objetivo_"
                                            f"{objetivo_id}_{i}"
                                        ),
                                        disabled=not puede_editar,
                                    )

                                    checklist_actualizado.append({
                                        "texto": texto_item,
                                        "hecho": hecho_nuevo,
                                    })
                            else:
                                checklist_actualizado = []
                                st.caption(
                                    "Sin checklist cargado."
                                )

                            if puede_editar:
                                if (
                                    checklist_items
                                    and checklist_actualizado != checklist_items
                                ):
                                    if st.button(
                                        "Guardar avance del checklist",
                                        key=f"guardar_check_objetivo_{objetivo_id}",
                                        use_container_width=True,
                                        type="primary",
                                    ):
                                        avance_checklist = (
                                            avance_desde_checklist_objetivo(
                                                checklist_actualizado,
                                                avance_val,
                                            )
                                        )
                                        guardar_cambios_objetivo(
                                            objetivo_id,
                                            {
                                                "checklist": serializar_checklist_objetivo(
                                                    checklist_actualizado
                                                ),
                                                "avance": avance_checklist,
                                            },
                                        )
                                        st.rerun()

                                nuevo_item_rapido = st.text_input(
                                    "Agregar un ítem",
                                    value="",
                                    placeholder="Escribí el próximo paso",
                                    key=f"item_rapido_objetivo_{objetivo_id}",
                                )
                                if st.button(
                                    "+ Agregar al checklist",
                                    key=f"agregar_item_objetivo_{objetivo_id}",
                                    disabled=not nuevo_item_rapido.strip(),
                                    use_container_width=True,
                                ):
                                    checklist_con_nuevo = checklist_actualizado + [{
                                        "texto": nuevo_item_rapido.strip(),
                                        "hecho": False,
                                    }]
                                    guardar_cambios_objetivo(
                                        objetivo_id,
                                        {
                                            "checklist": serializar_checklist_objetivo(
                                                checklist_con_nuevo
                                            ),
                                            "avance": avance_desde_checklist_objetivo(
                                                checklist_con_nuevo,
                                                avance_val,
                                            ),
                                        },
                                    )
                                    st.rerun()

                            if comentarios_txt:
                                st.markdown(
                                    "**Comentarios y actividad**"
                                )
                                st.markdown(
                                    '<div style="background:#F8FAFC;'
                                    'border-left:3px solid #CBD5E1;'
                                    'padding:10px 12px;border-radius:6px;'
                                    'white-space:pre-wrap;font-size:0.88rem">'
                                    f'{html.escape(comentarios_txt)}</div>',
                                    unsafe_allow_html=True,
                                )

                            if puede_editar:
                                comentario_rapido = st.text_area(
                                    "Agregar comentario",
                                    value="",
                                    placeholder="Escribí una actualización...",
                                    key=f"comentario_rapido_objetivo_{objetivo_id}",
                                    height=80,
                                )
                                if st.button(
                                    "Publicar comentario",
                                    key=f"publicar_comentario_objetivo_{objetivo_id}",
                                    disabled=not comentario_rapido.strip(),
                                    use_container_width=True,
                                ):
                                    guardar_cambios_objetivo(
                                        objetivo_id,
                                        {},
                                        comentario_rapido,
                                    )
                                    st.rerun()

                            render_archivos_objetivo(
                                objetivo_id,
                                nombre_usuario,
                                puede_eliminar=puede_editar,
                                puede_cargar=puede_editar,
                            )

                            mostrar_edicion = False
                            if puede_editar:
                                mostrar_edicion = st.toggle(
                                    "Editar datos de la tarjeta",
                                    value=False,
                                    key=f"editar_datos_objetivo_{objetivo_id}",
                                    help=(
                                        "Muestra título, fecha, estado, "
                                        "responsables y demás configuración."
                                    ),
                                )

                            if puede_editar and mostrar_edicion:
                                nuevo_objetivo = st.text_input(
                                    "Frente de trabajo",
                                    value=objetivo_txt,
                                    key=(
                                        f"titulo_objetivo_"
                                        f"{objetivo_id}"
                                    ),
                                    disabled=not puede_editar_estructura,
                                )

                                nueva_descripcion = st.text_area(
                                    "Descripción",
                                    value=descripcion_txt,
                                    height=100,
                                    key=(
                                        f"descripcion_objetivo_"
                                        f"{objetivo_id}"
                                    ),
                                    disabled=not puede_editar_estructura,
                                )

                                areas_edicion = opciones_area_plan(area_txt)
                                nueva_area = st.selectbox(
                                    ui("Área"), areas_edicion,
                                    index=areas_edicion.index(area_txt),
                                    format_func=ui,
                                    key=f"area_objetivo_{objetivo_id}",
                                    disabled=not puede_editar_estructura,
                                )

                                nuevo_mes = st.text_input(
                                    "Mes",
                                    value=str(row.get("mes", "")),
                                    key=(
                                        f"mes_objetivo_"
                                        f"{objetivo_id}"
                                    ),
                                    disabled=not puede_editar_estructura,
                                )

                                fecha_parseada = pd.to_datetime(
                                    fecha_limite_txt,
                                    errors="coerce",
                                )

                                fecha_actual = (
                                    fecha_parseada.date()
                                    if pd.notna(fecha_parseada)
                                    else date.today()
                                )

                                nueva_fecha_limite = st.date_input(
                                    "Fecha límite",
                                    value=fecha_actual,
                                    key=(
                                        f"fecha_objetivo_"
                                        f"{objetivo_id}"
                                    ),
                                    disabled=not puede_editar_estructura,
                                )

                                nuevo_cliente = cliente_txt

                                if puede_editar_estructura:
                                    clientes_edicion = list(
                                        clientes_opciones
                                    )

                                    if (
                                        cliente_txt
                                        and cliente_txt
                                        not in clientes_edicion
                                    ):
                                        clientes_edicion.append(
                                            cliente_txt
                                        )

                                    if clientes_edicion:
                                        nuevo_cliente = st.selectbox(
                                            "Cliente",
                                            clientes_edicion,
                                            index=(
                                                clientes_edicion.index(
                                                    cliente_txt
                                                )
                                                if cliente_txt
                                                in clientes_edicion
                                                else 0
                                            ),
                                            key=(
                                                f"cliente_objetivo_"
                                                f"{objetivo_id}"
                                            ),
                                        )

                                nuevo_estado = st.selectbox(
                                    "Estado",
                                    estados,
                                    index=(
                                        estados.index(estado)
                                        if estado in estados
                                        else 0
                                    ),
                                    key=(
                                        f"estado_objetivo_"
                                        f"{objetivo_id}"
                                    ),
                                )

                                nueva_prioridad = st.selectbox(
                                    "Prioridad",
                                    prioridades,
                                    index=(
                                        prioridades.index(
                                            prioridad_txt
                                        )
                                        if prioridad_txt
                                        in prioridades
                                        else 1
                                    ),
                                    key=(
                                        f"prioridad_objetivo_"
                                        f"{objetivo_id}"
                                    ),
                                )

                                nuevo_responsable_tipo = st.selectbox(
                                    "Responsabilidad principal",
                                    ["AM Consultora", "Cliente", "Ambos"],
                                    index=(
                                        ["AM Consultora", "Cliente", "Ambos"]
                                        .index(responsable_tipo_txt)
                                    ),
                                    key=(
                                        f"resp_tipo_objetivo_{objetivo_id}"
                                    ),
                                    help=(
                                        "Define quién tiene la próxima acción "
                                        "y la etiqueta visible."
                                    ),
                                )

                                if puede_editar_responsables:
                                    nuevo_responsable_am = (
                                        st.text_input(
                                            "Responsable AM",
                                            value=(
                                                responsable_am_txt
                                            ),
                                            key=(
                                                f"resp_am_objetivo_"
                                                f"{objetivo_id}"
                                            ),
                                        )
                                    )

                                    nuevo_responsable_cliente = (
                                        st.text_input(
                                            "Responsable cliente",
                                            value=(
                                                responsable_cliente_txt
                                            ),
                                            key=(
                                                f"resp_cliente_objetivo_"
                                                f"{objetivo_id}"
                                            ),
                                        )
                                    )
                                else:
                                    nuevo_responsable_am = (
                                        responsable_am_txt
                                    )

                                    nuevo_responsable_cliente = (
                                        responsable_cliente_txt
                                    )

                                if st.button(
                                    "Guardar cambios",
                                    key=(
                                        f"guardar_objetivo_"
                                        f"{objetivo_id}"
                                    ),
                                    use_container_width=True,
                                ):
                                    try:
                                        if not nuevo_objetivo.strip():
                                            raise ValueError(
                                                "El frente de trabajo no puede quedar vacío."
                                            )

                                        checklist_final = checklist_actualizado

                                        avance_final = (
                                            avance_desde_checklist_objetivo(
                                                checklist_final,
                                                avance_val,
                                            )
                                        )

                                        if (
                                            nuevo_estado
                                            == "Finalizado"
                                        ):
                                            avance_final = 100

                                        guardar_cambios_objetivo(
                                            objetivo_id,
                                            {
                                                "cliente": nuevo_cliente,
                                                "mes": nuevo_mes.strip(),
                                                "area": nueva_area if puede_editar_estructura else area_txt,
                                                "objetivo": nuevo_objetivo.strip(),
                                                "descripcion": (
                                                    nueva_descripcion.strip()
                                                ),
                                                "estado": nuevo_estado,
                                                "prioridad": nueva_prioridad,
                                                "fecha_limite": (
                                                    nueva_fecha_limite.strftime(
                                                        "%Y-%m-%d"
                                                    )
                                                ),
                                                "responsable": (
                                                    nuevo_responsable_am.strip()
                                                    or "AM Consultora"
                                                ),
                                                "responsable_am": (
                                                    nuevo_responsable_am.strip()
                                                    or "AM Consultora"
                                                ),
                                                "responsable_cliente": (
                                                    nuevo_responsable_cliente.strip()
                                                ),
                                                "responsable_tipo": (
                                                    nuevo_responsable_tipo
                                                ),
                                                "avance": avance_final,
                                                "checklist": (
                                                    serializar_checklist_objetivo(
                                                        checklist_final
                                                    )
                                                ),
                                            },
                                            "",
                                        )

                                        st.success(
                                            "Frente de trabajo actualizado."
                                        )
                                        st.rerun()

                                    except Exception as exc:
                                        st.error(str(exc))

                                if puede_eliminar:
                                    st.divider()
                                    confirmar_eliminacion = (
                                        st.checkbox(
                                            "Confirmo eliminar esta tarjeta",
                                            key=(
                                                f"confirmar_eliminar_objetivo_"
                                                f"{objetivo_id}"
                                            ),
                                        )
                                    )

                                    if st.button(
                                        "Eliminar frente",
                                        key=(
                                            f"eliminar_objetivo_"
                                            f"{objetivo_id}"
                                        ),
                                        use_container_width=True,
                                        disabled=(
                                            not confirmar_eliminacion
                                        ),
                                    ):
                                        try:
                                            eliminar_objetivo(
                                                objetivo_id
                                            )
                                            st.success(
                                                "Frente de trabajo eliminado."
                                            )
                                            st.rerun()
                                        except Exception as exc:
                                            st.error(str(exc))


MINUTA_COLUMNAS = [
    "id", "cliente", "fecha", "tipo", "titulo", "participantes",
    "resumen", "decisiones", "proximos_pasos", "links",
    "visible_cliente", "objetivos_generados", "fecha_carga", "creado_por",
    "fecha_actualizacion", "actualizado_por",
]


def _lineas_minuta(valor):
    resultado = []
    vistas = set()
    for linea in str(valor or "").splitlines():
        limpia = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", linea).strip()
        clave = limpia.casefold()
        if limpia and clave not in vistas:
            vistas.add(clave)
            resultado.append(limpia)
    return resultado


def _guardar_minuta(registro):
    limpio = {col: str(registro.get(col, "") or "") for col in MINUTA_COLUMNAS}
    if usar_postgres():
        asegurar_tabla_minutas_postgres()
        insertar_postgres_registros("minutas", [limpio])
        return
    actual = read_csv(MINUTAS_PATH, MINUTA_COLUMNAS)
    save_csv(pd.concat([actual, pd.DataFrame([limpio])], ignore_index=True), MINUTAS_PATH)


def _actualizar_minuta(minuta_id, cambios):
    cambios = {col: str(valor or "") for col, valor in cambios.items() if col in MINUTA_COLUMNAS and col != "id"}
    if usar_postgres():
        asegurar_tabla_minutas_postgres()
        actualizar_postgres_por_id("minutas", str(minuta_id), cambios)
        return
    actual = read_csv(MINUTAS_PATH, MINUTA_COLUMNAS)
    mascara = actual["id"].astype(str).eq(str(minuta_id))
    if not mascara.any():
        raise ValueError("No se encontró la minuta.")
    for col, valor in cambios.items():
        actual.loc[mascara, col] = valor
    save_csv(actual, MINUTAS_PATH)


def _eliminar_minuta(minuta_id):
    if usar_postgres():
        asegurar_tabla_minutas_postgres()
        eliminar_postgres_por_id("minutas", str(minuta_id))
    else:
        actual = read_csv(MINUTAS_PATH, MINUTA_COLUMNAS)
        mascara = actual["id"].astype(str).eq(str(minuta_id))
        if not mascara.any():
            raise ValueError("No se encontró la minuta.")
        save_csv(actual[~mascara].copy(), MINUTAS_PATH)
    eliminar_adjuntos_de_tarea(minuta_id)


def _crear_tarjetas_desde_minuta(minuta, fecha_limite, prioridad, usuario):
    pasos = _lineas_minuta(minuta.get("proximos_pasos", ""))
    if not pasos:
        raise ValueError("La minuta no tiene próximos pasos para convertir.")
    ahora = pd.Timestamp.now(tz="America/Argentina/Buenos_Aires")
    fecha_txt = fecha_limite.strftime("%Y-%m-%d")
    registros = []
    for paso in pasos:
        registros.append({
            "id": f"OBJ-{uuid.uuid4().hex}",
            "cliente": str(minuta.get("cliente", "")),
            "mes": fecha_limite.strftime("%Y-%m"),
            "objetivo": paso,
            "descripcion": f"Generada desde la minuta: {minuta.get('titulo', '')}",
            "responsable": usuario or "AM Consultora",
            "responsable_am": usuario or "AM Consultora",
            "responsable_cliente": "",
            "responsable_tipo": "AM Consultora",
            "area": "Sin área",
            "prioridad": prioridad,
            "estado": "Pendiente",
            "avance": "0",
            "checklist": "[]",
            "fecha_limite": fecha_txt,
            "comentarios": "",
            "fecha_carga": ahora.strftime("%Y-%m-%d"),
            "creado_por": usuario,
            "fecha_actualizacion": ahora.strftime("%Y-%m-%d"),
            "actualizado_por": usuario,
        })
    if usar_postgres():
        asegurar_columnas_objetivos_postgres()
        insertar_postgres_registros("objetivos", registros)
    else:
        columnas = list(registros[0])
        actual = read_csv(OBJETIVOS_PATH, columnas)
        save_csv(pd.concat([actual, pd.DataFrame(registros)], ignore_index=True), OBJETIVOS_PATH)
    _actualizar_minuta(
        minuta.get("id", ""),
        {
            "objetivos_generados": ",".join(item["id"] for item in registros),
            "fecha_actualizacion": ahora.isoformat(),
            "actualizado_por": usuario,
        },
    )
    return len(registros)


def render_minutas(cliente="", modo="cliente"):
    role = st.session_state.get("role", "")
    usuario = st.session_state.get("name", "") or st.session_state.get("username", "")
    puede_editar = role in ["admin_general", "admin", "equipo"]
    if usar_postgres():
        asegurar_tabla_minutas_postgres()

    if cliente:
        clientes_permitidos = [cliente]
    else:
        clientes_permitidos = clientes_visibles_para_usuario()

    if role in ["admin_general", "admin"] and not cliente:
        minutas = read_csv(MINUTAS_PATH, MINUTA_COLUMNAS)
    else:
        minutas = read_csv_clientes(MINUTAS_PATH, MINUTA_COLUMNAS, clientes_permitidos)
    minutas = normalizar_dataframe(minutas.fillna(""), MINUTA_COLUMNAS)
    if role == "cliente":
        minutas = minutas[
            minutas["visible_cliente"].astype(str).str.strip().str.casefold().isin(
                ["sí", "si", "true", "1"]
            )
        ].copy()

    if puede_editar:
        with st.expander("➕ Nueva minuta", expanded=False):
            if not clientes_permitidos:
                st.info("No hay clientes disponibles para cargar una minuta.")
            else:
                with st.form(f"nueva_minuta_{modo}_{cliente}"):
                    c1, c2, c3 = st.columns([1.4, 1, 1])
                    with c1:
                        cliente_nuevo = st.selectbox("Cliente", clientes_permitidos)
                    with c2:
                        fecha_nueva = st.date_input("Fecha", value=date.today())
                    with c3:
                        tipo_nuevo = st.selectbox(
                            "Tipo", ["Reunión", "Llamada", "Seguimiento", "Interna", "Otro"]
                        )
                    titulo_nuevo = st.text_input("Título", placeholder="Ejemplo: Reunión mensual de seguimiento")
                    participantes_nuevos = st.text_input("Participantes", placeholder="Nombres separados por coma")
                    resumen_nuevo = st.text_area("Resumen", height=110)
                    decisiones_nuevas = st.text_area("Decisiones tomadas", height=100)
                    pasos_nuevos = st.text_area(
                        "Próximos pasos", placeholder="Un próximo paso por línea", height=110
                    )
                    links_nuevos = st.text_area("Enlaces", placeholder="Un enlace por línea", height=75)
                    visible_nueva = st.checkbox("Visible para el cliente", value=False)
                    crear = st.form_submit_button("Guardar minuta", type="primary", use_container_width=True)
                if crear:
                    if not titulo_nuevo.strip():
                        st.error("El título de la minuta es obligatorio.")
                    else:
                        ahora = pd.Timestamp.now(tz="America/Argentina/Buenos_Aires").isoformat()
                        _guardar_minuta({
                            "id": f"MIN-{uuid.uuid4().hex}", "cliente": cliente_nuevo,
                            "fecha": fecha_nueva.strftime("%Y-%m-%d"), "tipo": tipo_nuevo,
                            "titulo": titulo_nuevo.strip(), "participantes": participantes_nuevos.strip(),
                            "resumen": resumen_nuevo.strip(), "decisiones": decisiones_nuevas.strip(),
                            "proximos_pasos": pasos_nuevos.strip(), "links": links_nuevos.strip(),
                            "visible_cliente": "Sí" if visible_nueva else "No",
                            "objetivos_generados": "", "fecha_carga": ahora, "creado_por": usuario,
                            "fecha_actualizacion": ahora, "actualizado_por": usuario,
                        })
                        st.success("Minuta guardada.")
                        st.rerun()

    f1, f2 = st.columns([2, 1])
    with f1:
        busqueda = st.text_input(
            "Buscar minutas", placeholder="Título, resumen, participante o decisión…",
            key=f"buscar_minutas_{modo}_{cliente}",
        )
    with f2:
        opciones_clientes = sorted(minutas["cliente"].astype(str).str.strip().replace("", pd.NA).dropna().unique().tolist())
        filtro_clientes = st.multiselect(
            "Cliente", opciones_clientes, key=f"filtro_clientes_minutas_{modo}_{cliente}"
        )
    vista = buscar_dataframe(
        minutas, busqueda,
        ["titulo", "cliente", "participantes", "resumen", "decisiones", "proximos_pasos"],
    )
    if filtro_clientes:
        vista = filtrar_por_clientes_permitidos(vista, filtro_clientes)
    vista = vista.sort_values(["fecha", "fecha_actualizacion"], ascending=False)

    if vista.empty:
        st.info("No hay minutas para mostrar.")
        return
    st.caption(f"{len(vista)} minuta(s)")
    for _, fila in vista.iterrows():
        minuta = fila.to_dict()
        minuta_id = str(minuta.get("id", ""))
        titulo = str(minuta.get("titulo", "") or "Minuta sin título")
        etiqueta_visible = " · Visible para el cliente" if str(minuta.get("visible_cliente", "")).casefold() in ["sí", "si", "true", "1"] else ""
        with st.container(border=True):
            st.markdown(f"**{html.escape(titulo)}**")
            st.caption(
                f"{minuta.get('cliente', '')} · {minuta.get('fecha', '')} · "
                f"{minuta.get('tipo', 'Reunión')}{etiqueta_visible}"
            )
            if str(minuta.get("participantes", "")).strip():
                st.caption(f"Participantes: {minuta.get('participantes', '')}")
            with st.expander("Ver minuta", expanded=False):
                for subtitulo, campo in [
                    ("Resumen", "resumen"), ("Decisiones", "decisiones"),
                    ("Próximos pasos", "proximos_pasos"),
                ]:
                    valor = str(minuta.get(campo, "")).strip()
                    if valor:
                        st.markdown(f"**{subtitulo}**")
                        st.write(valor)
                links = _lineas_minuta(minuta.get("links", ""))
                if links:
                    st.markdown("**Enlaces**")
                    for indice, link in enumerate(links):
                        if link.lower().startswith(("https://", "http://")):
                            st.link_button(f"Abrir enlace {indice + 1}", link, use_container_width=True)
                        else:
                            st.caption(link)

                if puede_editar:
                    with st.form(f"editar_minuta_{minuta_id}"):
                        titulo_editado = st.text_input("Título", value=titulo)
                        fecha_actual = pd.to_datetime(minuta.get("fecha", ""), errors="coerce")
                        fecha_editada = st.date_input(
                            "Fecha", value=date.today() if pd.isna(fecha_actual) else fecha_actual.date()
                        )
                        tipo_opciones = ["Reunión", "Llamada", "Seguimiento", "Interna", "Otro"]
                        tipo_actual = str(minuta.get("tipo", "Reunión"))
                        if tipo_actual not in tipo_opciones:
                            tipo_opciones.append(tipo_actual)
                        tipo_editado = st.selectbox("Tipo", tipo_opciones, index=tipo_opciones.index(tipo_actual))
                        participantes_editados = st.text_input("Participantes", value=str(minuta.get("participantes", "")))
                        resumen_editado = st.text_area("Resumen", value=str(minuta.get("resumen", "")), height=110)
                        decisiones_editadas = st.text_area("Decisiones", value=str(minuta.get("decisiones", "")), height=100)
                        pasos_editados = st.text_area("Próximos pasos", value=str(minuta.get("proximos_pasos", "")), height=110)
                        links_editados = st.text_area("Enlaces", value=str(minuta.get("links", "")), height=75)
                        visible_editada = st.checkbox(
                            "Visible para el cliente", value=str(minuta.get("visible_cliente", "")).casefold() in ["sí", "si", "true", "1"]
                        )
                        guardar = st.form_submit_button("Guardar cambios", use_container_width=True)
                    if guardar:
                        if not titulo_editado.strip():
                            st.error("El título es obligatorio.")
                        else:
                            _actualizar_minuta(minuta_id, {
                                "titulo": titulo_editado.strip(), "fecha": fecha_editada.strftime("%Y-%m-%d"),
                                "tipo": tipo_editado, "participantes": participantes_editados.strip(),
                                "resumen": resumen_editado.strip(), "decisiones": decisiones_editadas.strip(),
                                "proximos_pasos": pasos_editados.strip(), "links": links_editados.strip(),
                                "visible_cliente": "Sí" if visible_editada else "No",
                                "fecha_actualizacion": pd.Timestamp.now(tz="America/Argentina/Buenos_Aires").isoformat(),
                                "actualizado_por": usuario,
                            })
                            st.success("Minuta actualizada.")
                            st.rerun()

                render_archivos_objetivo(
                    minuta_id, usuario, puede_eliminar=puede_editar,
                    puede_cargar=puede_editar, tipo_contenedor="minuta",
                )
                pasos = _lineas_minuta(minuta.get("proximos_pasos", ""))
                ya_generados = bool(str(minuta.get("objetivos_generados", "")).strip())
                if puede_editar and pasos:
                    st.divider()
                    if ya_generados:
                        st.success("Los próximos pasos ya fueron convertidos en tarjetas.")
                    else:
                        st.markdown("**Convertir próximos pasos en tarjetas**")
                        cc1, cc2 = st.columns(2)
                        with cc1:
                            vencimiento = st.date_input(
                                "Vencimiento", value=date.today(), key=f"vencimiento_minuta_{minuta_id}"
                            )
                        with cc2:
                            prioridad = st.selectbox(
                                "Prioridad", ["Alta", "Media", "Baja"], index=1,
                                key=f"prioridad_minuta_{minuta_id}",
                            )
                        if st.button(
                            f"Crear {len(pasos)} tarjeta(s)", key=f"crear_tarjetas_minuta_{minuta_id}",
                            use_container_width=True,
                        ):
                            cantidad = _crear_tarjetas_desde_minuta(minuta, vencimiento, prioridad, usuario)
                            st.success(f"{cantidad} tarjeta(s) creadas en el Plan de trabajo.")
                            st.rerun()
                if puede_editar:
                    st.divider()
                    confirmar = st.checkbox("Confirmo eliminar esta minuta", key=f"confirmar_minuta_{minuta_id}")
                    if st.button(
                        "Eliminar minuta", key=f"eliminar_minuta_{minuta_id}",
                        disabled=not confirmar, use_container_width=True,
                    ):
                        _eliminar_minuta(minuta_id)
                        st.success("Minuta eliminada.")
                        st.rerun()


def render_plan_trabajo(cliente="", modo="cliente"):
    if modo in ["admin", "equipo"]:
        subtitulo = "Seguimiento de frentes, decisiones y reuniones por cliente."
    else:
        subtitulo = f"Seguimiento y reuniones | {cliente}"
    header("Plan de trabajo", subtitulo)
    if modo == "cliente" and editorial_enabled(cliente) and servicios_activos_cliente(cliente).get("digital"):
        if st.button("Ver estrategia y agenda editorial", key="plan_link_editorial"):
            st.session_state["menu_cliente_destino"] = "Calendario"
            st.rerun()
    if modo == "equipo":
        activo = st.session_state.get("cliente_equipo_activo", "")
        if activo and editorial_enabled(activo) and servicios_activos_cliente(activo).get("digital"):
            if st.button("Ver estrategia y agenda editorial", key="plan_equipo_link_editorial"):
                st.session_state["menu_equipo_destino"] = "Contenidos"
                st.rerun()
    vista = st.radio(
        "Vista del plan",
        ["Tarjetas", "Minutas"],
        horizontal=True,
        key=f"vista_plan_trabajo_{modo}_{cliente}",
        label_visibility="collapsed",
    )
    if vista == "Minutas":
        render_minutas(cliente, modo)
    else:
        render_objetivos(cliente, modo, mostrar_header=False)


def render_documentos(cliente="", modo="cliente"):
    columns = [
        "id",
        "cliente",
        "servicio",
        "categoria",
        "nombre",
        "link",
        "estado",
        "fecha",
        "observacion",
    ]

    if modo == "cliente":
        header(f"Documentación y links útiles | {cliente}")
        documentos = read_csv_cliente(DOCUMENTOS_PATH, columns, cliente)
        df = documentos.copy()
    else:
        header("Repositorio general de documentación")
        documentos = read_csv(DOCUMENTOS_PATH, columns)
        df = documentos.copy()

    if df is None or df.empty:
        st.info("No hay documentos cargados.")
    else:
        columnas = [
            "cliente", "servicio", "categoria", "nombre",
            "link", "estado", "fecha", "observacion"
        ]
        columnas = [c for c in columnas if c in df.columns]
        st.dataframe(df[columnas], use_container_width=True, hide_index=True)

    if modo != "cliente":
        st.markdown("### Edición rápida de documentos")
        edited = st.data_editor(
            documentos,
            use_container_width=True,
            hide_index=True,
            num_rows="dynamic",
            key="editor_documentos_admin",
        )

        if st.button("Guardar documentos", use_container_width=True, key="guardar_documentos_admin"):
            save_csv(edited, DOCUMENTOS_PATH)
            st.success("Documentos guardados.")
            st.rerun()

def _formato_dinero_personal(valor, moneda="ARS"):
    simbolo = "US$" if str(moneda).upper() == "USD" else "$"
    try:
        return f"{simbolo} {float(valor):,.0f}".replace(",", ".")
    except (TypeError, ValueError):
        return f"{simbolo} 0"


def _leer_finanzas_personales(cliente: str):
    asegurar_tablas_finanzas_personales()
    return (
        read_csv_cliente(
            FINANZAS_CUENTAS_PATH, CUENTA_PERSONAL_COLUMNAS, cliente
        ),
        read_csv_cliente(
            FINANZAS_TARJETAS_PATH, TARJETA_PERSONAL_COLUMNAS, cliente
        ),
    )


def render_finanzas_personales(cliente="", modo="cliente"):
    clientes = clientes_visibles_para_usuario()
    if modo == "cliente":
        cliente_activo = str(cliente or "").strip()
    else:
        if not clientes:
            st.warning("Primero cargá un cliente para usar Finanzas personales.")
            return
        cliente_activo = st.selectbox(
            "Persona o grupo familiar",
            clientes,
            key="finanzas_personales_cliente_admin",
        )
    if not cliente_activo:
        st.warning("No se pudo identificar el cliente.")
        return

    cuentas, tarjetas = _leer_finanzas_personales(cliente_activo)
    usuario = st.session_state.get("username", "")
    ahora = pd.Timestamp.now(tz="America/Argentina/Buenos_Aires").isoformat()
    periodo_actual = date.today().strftime("%Y-%m")

    st.markdown("### Finanzas personales")
    st.caption(
        "Ordená ingresos, gastos, ahorros y tarjetas. Cada período conserva una "
        "foto para seguir la evolución sin mezclar información de otros clientes."
    )

    periodos = {periodo_actual}
    for base in [cuentas, tarjetas]:
        if base is not None and not base.empty and "periodo" in base.columns:
            periodos.update(
                p for p in base["periodo"].fillna("").astype(str) if p
            )
    movimientos_cliente = read_csv_cliente(
        INDICADORES_MOVIMIENTOS_PATH,
        [
            "id", "cliente", "mes", "tipo", "categoria", "importe",
            "observacion", "fecha_carga", "cargado_por",
        ],
        cliente_activo,
    )
    if not movimientos_cliente.empty:
        periodos.update(
            p for p in movimientos_cliente["mes"].fillna("").astype(str) if p
        )
    filtro1, filtro2 = st.columns(2)
    periodo = filtro1.selectbox(
        "Período a analizar",
        sorted(periodos, reverse=True),
        key=f"fin_personal_periodo_{cliente_activo}",
    )
    moneda_analisis = filtro2.selectbox(
        "Moneda del tablero",
        ["ARS", "USD"],
        key=f"fin_personal_moneda_{cliente_activo}",
    )

    flujo_periodo = movimientos_cliente[
        movimientos_cliente["mes"].astype(str).eq(periodo)
    ].copy() if not movimientos_cliente.empty else pd.DataFrame()
    if not flujo_periodo.empty:
        flujo_periodo["importe"] = pd.to_numeric(
            flujo_periodo["importe"], errors="coerce"
        ).fillna(0)
        ingresos = flujo_periodo.loc[
            flujo_periodo["tipo"].eq("Ingreso"), "importe"
        ].sum()
        gastos = flujo_periodo.loc[
            flujo_periodo["tipo"].eq("Gasto"), "importe"
        ].sum()
    else:
        ingresos = gastos = 0.0
    resultado = float(ingresos - gastos) if moneda_analisis == "ARS" else 0.0

    cuentas_moneda = cuentas[
        cuentas["moneda"].fillna("ARS").astype(str).str.upper().eq(moneda_analisis)
    ].copy() if not cuentas.empty else cuentas
    tarjetas_moneda = tarjetas[
        tarjetas["moneda"].fillna("ARS").astype(str).str.upper().eq(moneda_analisis)
    ].copy() if not tarjetas.empty else tarjetas

    cuentas_hasta = cuentas_moneda[
        cuentas_moneda["periodo"].astype(str).le(periodo)
    ].copy() if not cuentas_moneda.empty else cuentas_moneda
    tarjetas_hasta = tarjetas_moneda[
        tarjetas_moneda["periodo"].astype(str).le(periodo)
    ].copy() if not tarjetas_moneda.empty else tarjetas_moneda

    reserva = st.number_input(
        "Reserva mínima que no querés utilizar",
        min_value=0.0,
        step=10000.0,
        key=f"fin_reserva_{cliente_activo}",
        help="Se usa únicamente para simular un escenario; no mueve dinero ni genera pagos.",
    )
    resumen = resumen_finanzas_personales(
        cuentas_hasta, tarjetas_hasta, resultado, reserva
    )

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Dinero disponible", _formato_dinero_personal(resumen["liquidez"], moneda_analisis))
    k2.metric("Deuda de tarjetas", _formato_dinero_personal(resumen["deuda_tarjetas"], moneda_analisis))
    k3.metric("Resultado del mes", _formato_dinero_personal(resultado, moneda_analisis))
    k4.metric("Posición neta", _formato_dinero_personal(resumen["patrimonio_liquido"], moneda_analisis))

    if resumen["deuda_tarjetas"] > 0:
        if resumen["cancelacion_posible"] > 0:
            st.info(
                "Escenario orientativo: preservando la reserva indicada y sumando "
                f"el resultado positivo del mes, habría hasta "
                f"{_formato_dinero_personal(resumen['cancelacion_posible'], moneda_analisis)} "
                "disponibles para reducir deuda. Revisá tasas, vencimientos y gastos "
                "próximos antes de decidir."
            )
        else:
            st.warning(
                "La liquidez cargada no supera la reserva indicada. Conviene completar "
                "el flujo mensual y los resúmenes antes de definir un pago extraordinario."
            )
    elif not tarjetas_moneda.empty:
        st.success("No queda deuda pendiente en los últimos resúmenes cargados.")

    vencimientos = tarjetas_hasta.copy()
    if not vencimientos.empty:
        vencimientos["fecha_vencimiento_dt"] = pd.to_datetime(
            vencimientos["fecha_vencimiento"], errors="coerce"
        )
        vencimientos = vencimientos[
            vencimientos["fecha_vencimiento_dt"].notna()
            & vencimientos["fecha_vencimiento_dt"].dt.date.ge(date.today())
        ].sort_values("fecha_vencimiento_dt").head(5)
        if not vencimientos.empty:
            st.markdown("#### Próximos vencimientos")
            st.dataframe(
                vencimientos[[
                    "tarjeta", "titular", "fecha_vencimiento",
                    "total_resumen", "pago_minimo", "estado",
                ]],
                use_container_width=True,
                hide_index=True,
                column_config={
                    "tarjeta": "Tarjeta",
                    "titular": "Titular",
                    "fecha_vencimiento": "Vencimiento",
                    "total_resumen": "Total",
                    "pago_minimo": "Mínimo",
                    "estado": "Estado",
                },
            )

    if not cuentas_moneda.empty or not tarjetas_moneda.empty:
        evolucion = []
        for p in sorted(periodos):
            if p > periodo:
                continue
            r = resumen_finanzas_personales(
                cuentas_moneda[cuentas_moneda["periodo"].astype(str).le(p)] if not cuentas_moneda.empty else cuentas_moneda,
                tarjetas_moneda[tarjetas_moneda["periodo"].astype(str).le(p)] if not tarjetas_moneda.empty else tarjetas_moneda,
            )
            evolucion.extend([
                {"Período": p, "Concepto": "Dinero disponible", "Importe": r["liquidez"]},
                {"Período": p, "Concepto": "Deuda de tarjetas", "Importe": r["deuda_tarjetas"]},
            ])
        if evolucion:
            st.markdown("#### Evolución")
            grafico = (
                alt.Chart(pd.DataFrame(evolucion))
                .mark_line(point=True)
                .encode(
                    x=alt.X("Período:N", title="Período"),
                    y=alt.Y("Importe:Q", title="Importe"),
                    color=alt.Color("Concepto:N", title=""),
                    tooltip=["Período", "Concepto", alt.Tooltip("Importe:Q", format=",.0f")],
                )
                .properties(height=280)
            )
            st.altair_chart(grafico, use_container_width=True)

    carga_cuentas, carga_tarjetas, detalle = st.tabs([
        "Cuentas y ahorros", "Tarjetas", "Revisar datos",
    ])

    with carga_cuentas:
        with st.form(f"fin_cuenta_form_{cliente_activo}", clear_on_submit=True):
            c1, c2, c3 = st.columns(3)
            cuenta_periodo = c1.text_input("Período", value=periodo_actual, help="Formato AAAA-MM")
            cuenta_nombre = c2.text_input("Cuenta", placeholder="Ej.: Banco Nación o Ahorro")
            cuenta_tipo = c3.selectbox("Tipo", ["Banco", "Efectivo", "Ahorro", "Billetera", "Otro"])
            c4, c5 = st.columns(2)
            cuenta_moneda = c4.selectbox("Moneda", ["ARS", "USD"], key=f"cuenta_moneda_{cliente_activo}")
            cuenta_saldo = c5.number_input("Saldo disponible", min_value=0.0, step=10000.0)
            cuenta_obs = st.text_input("Observaciones", placeholder="Opcional")
            guardar_cuenta = st.form_submit_button("Guardar o actualizar saldo", use_container_width=True)
        if guardar_cuenta:
            if not re.fullmatch(r"\d{4}-\d{2}", str(cuenta_periodo)):
                st.error("El período debe tener formato AAAA-MM.")
            elif not cuenta_nombre.strip():
                st.error("Indicá el nombre de la cuenta.")
            else:
                mascara_existente = (
                    cuentas["periodo"].astype(str).eq(str(cuenta_periodo))
                    & cuentas["cuenta"].fillna("").astype(str).str.strip().str.casefold().eq(cuenta_nombre.strip().casefold())
                    & cuentas["moneda"].fillna("ARS").astype(str).str.upper().eq(cuenta_moneda)
                ) if not cuentas.empty else pd.Series(False, index=cuentas.index)
                id_existente = (
                    str(cuentas.loc[mascara_existente, "id"].iloc[-1])
                    if mascara_existente.any() else f"FPC-{uuid.uuid4().hex}"
                )
                nuevo = {
                    "id": id_existente, "cliente": cliente_activo,
                    "periodo": cuenta_periodo, "cuenta": cuenta_nombre.strip(),
                    "tipo": cuenta_tipo, "moneda": cuenta_moneda,
                    "saldo": cuenta_saldo, "observaciones": cuenta_obs,
                    "fecha_actualizacion": ahora, "actualizado_por": usuario,
                }
                guardar_finanzas_personales_cliente(
                    FINANZAS_CUENTAS_PATH, CUENTA_PERSONAL_COLUMNAS,
                    cliente_activo,
                    pd.concat([cuentas.loc[~mascara_existente], pd.DataFrame([nuevo])], ignore_index=True),
                )
                st.success("Saldo guardado.")
                st.rerun()

    with carga_tarjetas:
        with st.form(f"fin_tarjeta_form_{cliente_activo}", clear_on_submit=True):
            c1, c2, c3 = st.columns(3)
            tarjeta_periodo = c1.text_input("Período", value=periodo_actual, key=f"tar_periodo_{cliente_activo}")
            tarjeta_nombre = c2.text_input("Tarjeta", placeholder="Ej.: Visa Banco Nación")
            titular = c3.text_input("Titular")
            c4, c5, c6 = st.columns(3)
            fecha_cierre = c4.date_input("Cierre", value=date.today())
            fecha_vencimiento = c5.date_input("Vencimiento", value=date.today())
            tarjeta_moneda = c6.selectbox("Moneda", ["ARS", "USD"], key=f"tar_moneda_{cliente_activo}")
            c7, c8, c9 = st.columns(3)
            total_resumen = c7.number_input("Total del resumen", min_value=0.0, step=10000.0)
            pago_minimo = c8.number_input("Pago mínimo", min_value=0.0, step=10000.0)
            pago_realizado = c9.number_input("Pago realizado", min_value=0.0, step=10000.0)
            c10, c11 = st.columns(2)
            tasa = c10.number_input("Tasa mensual estimada (%)", min_value=0.0, step=0.1)
            estado = c11.selectbox("Estado", ["Pendiente", "Pago parcial", "Pagada"])
            tarjeta_obs = st.text_input("Observaciones", key=f"tar_obs_{cliente_activo}")
            guardar_tarjeta = st.form_submit_button("Guardar o actualizar resumen", use_container_width=True)
        if guardar_tarjeta:
            if not re.fullmatch(r"\d{4}-\d{2}", str(tarjeta_periodo)):
                st.error("El período debe tener formato AAAA-MM.")
            elif not tarjeta_nombre.strip():
                st.error("Indicá la tarjeta.")
            elif pago_minimo > total_resumen or pago_realizado > total_resumen:
                st.error("El pago mínimo y el realizado no pueden superar el total del resumen.")
            else:
                mascara_existente = (
                    tarjetas["periodo"].astype(str).eq(str(tarjeta_periodo))
                    & tarjetas["tarjeta"].fillna("").astype(str).str.strip().str.casefold().eq(tarjeta_nombre.strip().casefold())
                    & tarjetas["moneda"].fillna("ARS").astype(str).str.upper().eq(tarjeta_moneda)
                ) if not tarjetas.empty else pd.Series(False, index=tarjetas.index)
                id_existente = (
                    str(tarjetas.loc[mascara_existente, "id"].iloc[-1])
                    if mascara_existente.any() else f"FPT-{uuid.uuid4().hex}"
                )
                nuevo = {
                    "id": id_existente, "cliente": cliente_activo,
                    "periodo": tarjeta_periodo, "tarjeta": tarjeta_nombre.strip(),
                    "titular": titular.strip(), "moneda": tarjeta_moneda,
                    "fecha_cierre": fecha_cierre.isoformat(),
                    "fecha_vencimiento": fecha_vencimiento.isoformat(),
                    "total_resumen": total_resumen, "pago_minimo": pago_minimo,
                    "pago_realizado": pago_realizado, "tasa_mensual": tasa,
                    "estado": estado, "observaciones": tarjeta_obs,
                    "fecha_actualizacion": ahora, "actualizado_por": usuario,
                }
                guardar_finanzas_personales_cliente(
                    FINANZAS_TARJETAS_PATH, TARJETA_PERSONAL_COLUMNAS,
                    cliente_activo,
                    pd.concat([tarjetas.loc[~mascara_existente], pd.DataFrame([nuevo])], ignore_index=True),
                )
                st.success("Resumen guardado.")
                st.rerun()

    with detalle:
        st.caption("Podés corregir o eliminar filas. Los cambios afectan únicamente a este cliente.")
        st.markdown("##### Cuentas y ahorros")
        cuentas_editadas = st.data_editor(
            cuentas, use_container_width=True, hide_index=True, num_rows="dynamic",
            disabled=["id", "cliente", "fecha_actualizacion", "actualizado_por"],
            key=f"fin_cuentas_editor_{cliente_activo}",
        )
        if st.button("Guardar cuentas", key=f"fin_guardar_cuentas_{cliente_activo}"):
            guardar_finanzas_personales_cliente(
                FINANZAS_CUENTAS_PATH, CUENTA_PERSONAL_COLUMNAS,
                cliente_activo, cuentas_editadas,
            )
            st.success("Cuentas actualizadas.")
            st.rerun()
        st.markdown("##### Tarjetas")
        tarjetas_editadas = st.data_editor(
            tarjetas, use_container_width=True, hide_index=True, num_rows="dynamic",
            disabled=["id", "cliente", "fecha_actualizacion", "actualizado_por"],
            key=f"fin_tarjetas_editor_{cliente_activo}",
        )
        if st.button("Guardar tarjetas", key=f"fin_guardar_tarjetas_{cliente_activo}"):
            guardar_finanzas_personales_cliente(
                FINANZAS_TARJETAS_PATH, TARJETA_PERSONAL_COLUMNAS,
                cliente_activo, tarjetas_editadas,
            )
            st.success("Tarjetas actualizadas.")
            st.rerun()


def render_indicadores(cliente="", modo="cliente"):
    columnas_movimientos = [
        "id",
        "cliente",
        "mes",
        "tipo",
        "categoria",
        "importe",
        "observacion",
        "fecha_carga",
        "cargado_por",
    ]

    if modo == "cliente" and cliente:
        movimientos = read_csv_cliente(
            INDICADORES_MOVIMIENTOS_PATH,
            columnas_movimientos,
            cliente,
        )
    else:
        movimientos = read_csv(
            INDICADORES_MOVIMIENTOS_PATH,
            columnas_movimientos,
        )

    def next_prefixed_id(df, prefix):
        if df is None or df.empty or "id" not in df.columns:
            return f"{prefix}-001"

        nums = []
        for value in df["id"].dropna().astype(str).tolist():
            value = value.strip()
            if value.upper().startswith(prefix.upper() + "-"):
                try:
                    nums.append(int(value.split("-")[-1]))
                except Exception:
                    pass

        siguiente = max(nums) + 1 if nums else 1
        return f"{prefix}-{siguiente:03d}"

    def formato_pesos(valor):
        try:
            return f"$ {float(valor):,.0f}".replace(",", ".")
        except Exception:
            return "$ 0"

    def mes_label(fecha):
        try:
            return fecha.strftime("%Y-%m")
        except Exception:
            return date.today().strftime("%Y-%m")

    def cargar_movimientos_para_guardar():
        return read_csv(
            INDICADORES_MOVIMIENTOS_PATH,
            columnas_movimientos,
        )

    def categorias_previas(df, cliente_actual, tipo_actual):
        if df is None or df.empty:
            return []

        base = df.copy()

        if "cliente" in base.columns and cliente_actual:
            base = base[base["cliente"].astype(str) == str(cliente_actual)]

        if "tipo" in base.columns:
            base = base[base["tipo"].astype(str) == str(tipo_actual)]

        if "categoria" not in base.columns or base.empty:
            return []

        cats = base["categoria"].dropna().astype(str).str.strip()
        cats = cats[cats != ""].unique().tolist()
        return sorted(cats)

    if modo == "cliente":
        header("Cash Flow", f"Carga mensual y tablero de gestión | {cliente}")
        cliente_fijo = cliente
    else:
        header("Cash Flow", "Carga mensual y tablero de gestión por cliente")
        cliente_fijo = ""

    module_hero(
        "Gestión financiera",
        "Flujo financiero",
        "Registrá movimientos y entendé la evolución financiera con indicadores y gráficos en una misma vista.",
        ["Ingresos", "Gastos", "Resultado", "Evolución mensual"],
    )

    vista_financiera = st.radio(
        "Vista",
        ["Flujo mensual", "Finanzas personales"],
        horizontal=True,
        key=f"vista_cash_flow_{modo}_{cliente_fijo}",
        label_visibility="collapsed",
    )
    if vista_financiera == "Finanzas personales":
        render_finanzas_personales(cliente_fijo, modo=modo)
        return

    clientes_lista = clientes_visibles_para_usuario()

    # --------------------------------------------------------
    # Carga de movimientos
    # --------------------------------------------------------
    st.markdown("### Cargar ingreso o gasto")

    if modo != "cliente" and not clientes_lista:
        st.warning("Primero cargá clientes en el menú Clientes.")
    else:
        with st.form(f"form_movimiento_indicador_{modo}_{cliente_fijo}"):
            c1, c2, c3 = st.columns(3)

            with c1:
                if modo == "cliente":
                    cliente_mov = cliente_fijo
                    st.text_input("Cliente", value=cliente_mov, disabled=True)
                else:
                    cliente_mov = st.selectbox("Cliente", clientes_lista)

                fecha_mes = st.date_input("Mes y año", value=date.today())
                mes = mes_label(fecha_mes)

            with c2:
                tipo = st.selectbox("Tipo", ["Ingreso", "Gasto"])

                cats = categorias_previas(movimientos, cliente_mov if modo == "cliente" else "", tipo)
                opciones_categoria = ["Nueva categoría"] + cats

                categoria_opcion = st.selectbox("Categoría", opciones_categoria)

                if categoria_opcion == "Nueva categoría":
                    categoria = st.text_input("Nombre de nueva categoría")
                else:
                    categoria = categoria_opcion

            with c3:
                importe = st.number_input("Importe", min_value=0.0, step=10000.0)
                st.metric("Importe a cargar", formato_pesos(importe))

            observacion = st.text_area("Observación")

            guardar = st.form_submit_button("Guardar movimiento", use_container_width=True)

            if guardar:
                if not cliente_mov:
                    st.error("No se pudo identificar el cliente.")
                elif not categoria or not str(categoria).strip():
                    st.error("La categoría es obligatoria.")
                elif importe <= 0:
                    st.error("El importe debe ser mayor a cero.")
                else:
                    movimientos_guardado = cargar_movimientos_para_guardar()

                    nuevo = {
                        "id": next_prefixed_id(movimientos_guardado, "MOV"),
                        "cliente": cliente_mov,
                        "mes": mes,
                        "tipo": tipo,
                        "categoria": str(categoria).strip(),
                        "importe": importe,
                        "observacion": observacion,
                        "fecha_carga": date.today().strftime("%Y-%m-%d"),
                        "cargado_por": st.session_state.get("username", ""),
                    }

                    actualizado = pd.concat([movimientos_guardado, pd.DataFrame([nuevo])], ignore_index=True)
                    save_csv(actualizado, INDICADORES_MOVIMIENTOS_PATH)
                    st.success("Movimiento cargado correctamente.")
                    st.rerun()

    # --------------------------------------------------------
    # Carga rápida mensual por varias categorías
    # --------------------------------------------------------
    st.markdown("### Carga rápida mensual")

    if modo != "cliente" and not clientes_lista:
        st.warning("Primero cargá clientes en el menú Clientes.")
    else:
        with st.expander("Cargar varias categorías del mismo mes", expanded=False):
            with st.form(f"form_carga_rapida_indicadores_{modo}_{cliente_fijo}"):
                r1, r2 = st.columns(2)

                with r1:
                    if modo == "cliente":
                        cliente_rapido = cliente_fijo
                        st.text_input("Cliente", value=cliente_rapido, disabled=True, key=f"cliente_rapido_{modo}_{cliente_fijo}")
                    else:
                        cliente_rapido = st.selectbox("Cliente", clientes_lista, key="cliente_rapido_admin")

                with r2:
                    fecha_mes_rapido = st.date_input("Mes y año", value=date.today(), key=f"fecha_rapida_{modo}_{cliente_fijo}")
                    mes_rapido = mes_label(fecha_mes_rapido)

                st.markdown("#### Ingresos")

                ingresos_previos = categorias_previas(movimientos, cliente_rapido, "Ingreso")
                ingresos_base = ingresos_previos[:5] if ingresos_previos else ["Ventas", "Honorarios", "Cuotas", "Otros"]

                ingresos_data = []
                for i in range(6):
                    c1, c2, c3 = st.columns([2, 1, 2])

                    categoria_default = ingresos_base[i] if i < len(ingresos_base) else ""

                    with c1:
                        cat = st.text_input(
                            f"Categoría ingreso {i + 1}",
                            value=categoria_default,
                            key=f"ing_cat_{modo}_{cliente_fijo}_{i}",
                        )

                    with c2:
                        imp = st.number_input(
                            f"Importe ingreso {i + 1}",
                            min_value=0.0,
                            step=10000.0,
                            key=f"ing_imp_{modo}_{cliente_fijo}_{i}",
                        )

                    with c3:
                        obs = st.text_input(
                            f"Observación ingreso {i + 1}",
                            key=f"ing_obs_{modo}_{cliente_fijo}_{i}",
                        )

                    ingresos_data.append((cat, imp, obs))

                st.markdown("#### Gastos")

                gastos_previos = categorias_previas(movimientos, cliente_rapido, "Gasto")
                gastos_base = gastos_previos[:7] if gastos_previos else ["Sueldos", "Alquiler", "Servicios", "Publicidad", "Honorarios", "Impuestos", "Otros"]

                gastos_data = []
                for i in range(8):
                    c1, c2, c3 = st.columns([2, 1, 2])

                    categoria_default = gastos_base[i] if i < len(gastos_base) else ""

                    with c1:
                        cat = st.text_input(
                            f"Categoría gasto {i + 1}",
                            value=categoria_default,
                            key=f"gas_cat_{modo}_{cliente_fijo}_{i}",
                        )

                    with c2:
                        imp = st.number_input(
                            f"Importe gasto {i + 1}",
                            min_value=0.0,
                            step=10000.0,
                            key=f"gas_imp_{modo}_{cliente_fijo}_{i}",
                        )

                    with c3:
                        obs = st.text_input(
                            f"Observación gasto {i + 1}",
                            key=f"gas_obs_{modo}_{cliente_fijo}_{i}",
                        )

                    gastos_data.append((cat, imp, obs))

                guardar_rapido = st.form_submit_button("Guardar carga rápida mensual", use_container_width=True)

                if guardar_rapido:
                    nuevos = []
                    movimientos_guardado = cargar_movimientos_para_guardar()

                    for cat, imp, obs in ingresos_data:
                        if str(cat).strip() and imp > 0:
                            nuevos.append({
                                "id": next_prefixed_id(pd.concat([movimientos_guardado, pd.DataFrame(nuevos)], ignore_index=True), "MOV"),
                                "cliente": cliente_rapido,
                                "mes": mes_rapido,
                                "tipo": "Ingreso",
                                "categoria": str(cat).strip(),
                                "importe": imp,
                                "observacion": obs,
                                "fecha_carga": date.today().strftime("%Y-%m-%d"),
                                "cargado_por": st.session_state.get("username", ""),
                            })

                    for cat, imp, obs in gastos_data:
                        if str(cat).strip() and imp > 0:
                            nuevos.append({
                                "id": next_prefixed_id(pd.concat([movimientos_guardado, pd.DataFrame(nuevos)], ignore_index=True), "MOV"),
                                "cliente": cliente_rapido,
                                "mes": mes_rapido,
                                "tipo": "Gasto",
                                "categoria": str(cat).strip(),
                                "importe": imp,
                                "observacion": obs,
                                "fecha_carga": date.today().strftime("%Y-%m-%d"),
                                "cargado_por": st.session_state.get("username", ""),
                            })

                    if not nuevos:
                        st.error("No cargaste ningún importe mayor a cero.")
                    else:
                        actualizado = pd.concat([movimientos_guardado, pd.DataFrame(nuevos)], ignore_index=True)
                        save_csv(actualizado, INDICADORES_MOVIMIENTOS_PATH)
                        st.success(f"Se cargaron {len(nuevos)} movimiento(s) correctamente.")
                        st.rerun()


    # --------------------------------------------------------
    # Filtrado para tablero
    # --------------------------------------------------------
    if movimientos is None or movimientos.empty:
        st.info("Todavía no hay ingresos ni gastos cargados.")
        return

    vista = movimientos.copy()

    if modo == "cliente":
        vista = vista[vista["cliente"].astype(str) == str(cliente)]
    else:
        clientes_permitidos = clientes_visibles_para_usuario()

        if st.session_state.get("role") == "equipo":
            vista = vista[vista["cliente"].astype(str).isin(clientes_permitidos)]

        clientes_disponibles = ["Todos"] + sorted(vista["cliente"].dropna().astype(str).unique().tolist()) if "cliente" in vista.columns else ["Todos"]
        filtro_cliente = st.selectbox("Filtrar cliente", clientes_disponibles, key="indicadores_mov_filtro_cliente_admin")

        if filtro_cliente != "Todos":
            vista = vista[vista["cliente"].astype(str) == filtro_cliente]

    if vista.empty:
        st.info("No hay movimientos cargados para este cliente.")
        return

    vista["importe"] = pd.to_numeric(vista["importe"], errors="coerce").fillna(0)
    vista["mes"] = vista["mes"].astype(str)

    meses_disponibles = sorted(vista["mes"].dropna().astype(str).unique().tolist())

    st.markdown("### Filtros del tablero")

    f1, f2, f3 = st.columns(3)

    with f1:
        mes_desde = st.selectbox("Mes desde", meses_disponibles, index=0)

    with f2:
        mes_hasta = st.selectbox("Mes hasta", meses_disponibles, index=len(meses_disponibles) - 1)

    with f3:
        anios_disponibles = sorted({m[:4] for m in meses_disponibles if len(m) >= 4})
        modo_vista = st.selectbox("Vista rápida", ["Rango seleccionado", "Año completo"])

    if modo_vista == "Año completo":
        anio = st.selectbox("Año", anios_disponibles, key="indicadores_anio")
        vista_filtrada = vista[vista["mes"].str.startswith(anio)]
    else:
        desde = min(mes_desde, mes_hasta)
        hasta = max(mes_desde, mes_hasta)
        vista_filtrada = vista[(vista["mes"] >= desde) & (vista["mes"] <= hasta)]

    if vista_filtrada.empty:
        st.info("No hay movimientos para el período seleccionado.")
        return

    # --------------------------------------------------------
    # Sumatorias
    # --------------------------------------------------------
    ingresos_total = vista_filtrada.loc[vista_filtrada["tipo"] == "Ingreso", "importe"].sum()
    gastos_total = vista_filtrada.loc[vista_filtrada["tipo"] == "Gasto", "importe"].sum()
    resultado_total = ingresos_total - gastos_total

    st.markdown("### Tablero de control")

    k1, k2, k3 = st.columns(3)
    k1.metric("Ingresos", formato_pesos(ingresos_total))
    k2.metric("Gastos", formato_pesos(gastos_total))
    k3.metric("Resultado", formato_pesos(resultado_total))

    if ingresos_total > 0:
        margen = resultado_total / ingresos_total * 100
        st.progress(max(0, min(int(margen), 100)))
        st.caption(f"Margen estimado sobre ingresos: {margen:.1f}%")

    # --------------------------------------------------------
    # Agrupaciones
    # --------------------------------------------------------
    mensual = (
        vista_filtrada
        .groupby(["mes", "tipo"], as_index=False)["importe"]
        .sum()
    )

    mensual_pivot = (
        mensual
        .pivot(index="mes", columns="tipo", values="importe")
        .fillna(0)
        .reset_index()
    )

    if "Ingreso" not in mensual_pivot.columns:
        mensual_pivot["Ingreso"] = 0

    if "Gasto" not in mensual_pivot.columns:
        mensual_pivot["Gasto"] = 0

    mensual_pivot["Resultado"] = mensual_pivot["Ingreso"] - mensual_pivot["Gasto"]

    por_categoria = (
        vista_filtrada
        .groupby(["tipo", "categoria"], as_index=False)["importe"]
        .sum()
        .sort_values("importe", ascending=False)
    )

    # --------------------------------------------------------
    # Gráficos
    # --------------------------------------------------------
    st.markdown("### Gráficos")

    g1, g2 = st.columns(2)

    with g1:
        st.markdown("#### Ingresos vs gastos por mes")

        chart_mensual = (
            alt.Chart(mensual)
            .mark_bar()
            .encode(
                x=alt.X("mes:N", title="Mes"),
                y=alt.Y("importe:Q", title="Importe"),
                color=alt.Color("tipo:N", title="Tipo"),
                tooltip=["mes:N", "tipo:N", alt.Tooltip("importe:Q", format=",.0f")],
            )
            .properties(height=320)
        )

        st.altair_chart(chart_mensual, use_container_width=True)

    with g2:
        st.markdown("#### Resultado mensual")

        chart_resultado = (
            alt.Chart(mensual_pivot)
            .mark_line(point=True)
            .encode(
                x=alt.X("mes:N", title="Mes"),
                y=alt.Y("Resultado:Q", title="Resultado"),
                tooltip=["mes:N", alt.Tooltip("Resultado:Q", format=",.0f")],
            )
            .properties(height=320)
        )

        st.altair_chart(chart_resultado, use_container_width=True)

    g3, g4 = st.columns(2)

    with g3:
        st.markdown("#### Ingresos por categoría")

        ingresos_cat = por_categoria[por_categoria["tipo"] == "Ingreso"]

        if ingresos_cat.empty:
            st.info("No hay ingresos cargados en el período.")
        else:
            chart_ingresos = (
                alt.Chart(ingresos_cat)
                .mark_bar()
                .encode(
                    x=alt.X("importe:Q", title="Importe"),
                    y=alt.Y("categoria:N", title="Categoría", sort="-x"),
                    tooltip=["categoria:N", alt.Tooltip("importe:Q", format=",.0f")],
                )
                .properties(height=320)
            )

            st.altair_chart(chart_ingresos, use_container_width=True)

    with g4:
        st.markdown("#### Gastos por categoría")

        gastos_cat = por_categoria[por_categoria["tipo"] == "Gasto"]

        if gastos_cat.empty:
            st.info("No hay gastos cargados en el período.")
        else:
            chart_gastos = (
                alt.Chart(gastos_cat)
                .mark_bar()
                .encode(
                    x=alt.X("importe:Q", title="Importe"),
                    y=alt.Y("categoria:N", title="Categoría", sort="-x"),
                    tooltip=["categoria:N", alt.Tooltip("importe:Q", format=",.0f")],
                )
                .properties(height=320)
            )

            st.altair_chart(chart_gastos, use_container_width=True)

    # --------------------------------------------------------
    # Detalle
    # --------------------------------------------------------
    st.markdown("### Detalle del período")

    columnas = [
        "cliente",
        "mes",
        "tipo",
        "categoria",
        "importe",
        "observacion",
        "fecha_carga",
        "cargado_por",
    ]

    columnas = [c for c in columnas if c in vista_filtrada.columns]

    st.dataframe(
        vista_filtrada[columnas].sort_values(["mes", "tipo", "categoria"]),
        use_container_width=True,
        hide_index=True,
    )

    if modo != "cliente":
        with st.expander("Edición avanzada en tabla"):
            edited = st.data_editor(
                movimientos,
                use_container_width=True,
                hide_index=True,
                num_rows="dynamic",
                key="editor_indicadores_movimientos_admin",
            )

            if st.button("Guardar edición avanzada de movimientos", use_container_width=True, key="guardar_indicadores_movimientos_admin"):
                save_csv(edited, INDICADORES_MOVIMIENTOS_PATH)
                st.success("Movimientos guardados.")
                st.rerun()


def columnas_por_path(path):
    filename = Path(path).name

    mapa = {
        "contenidos.csv": [
            "id", "cliente", "fecha", "canal", "formato", "tema", "objetivo",
            "copy", "link_canva", "estado", "comentario_cliente",
        ],
        "materiales.csv": [
            "id",
            "cliente",
            "solicitud",
            "responsable_cliente",
            "fecha_limite",
            "estado",
            "observacion",
            "formato_sugerido",
            "referencia",
            "link_entrega",
            "medio_envio",
            "comentario_cliente",
            "fecha_envio_cliente",
            "observacion_am",
            "fecha_carga",
            "creado_por",
            "fecha_actualizacion",
            "actualizado_por",
        ],
        "campanias.csv": [
            "id", "cliente", "campania", "plataforma", "objetivo", "presupuesto",
            "estado", "leads", "costo_por_lead", "observacion",
        ],
        "reportes.csv": [
            "id", "cliente", "mes", "alcance", "interacciones", "consultas",
            "inversion", "estado", "que_funciono", "proximo_foco",
            "pdf_nombre", "pdf_tipo", "pdf_base64", "fecha_carga",
            "cargado_por",
        ],
        "tareas.csv": [
            "id",
            "unidad",
            "proyecto",
            "cliente",
            "tarea",
            "descripcion",
            "responsable_am",
            "prioridad",
            "estado",
            "fecha_limite",
            "checklist",
            "avance",
            "recurrente",
            "frecuencia",
            "intervalo",
            "serie_id",
            "ocurrencia",
            "comentarios",
            "origen",
            "id_externo",
            "categoria",
            "fecha_carga",
            "creado_por",
            "fecha_actualizacion",
            "actualizado_por",
        ],
        "indicadores_movimientos.csv": [
            "id", "cliente", "mes", "tipo", "categoria", "importe",
            "observacion", "fecha_carga", "cargado_por",
        ],
        "cuenta_corriente.csv": [
            "id", "cliente", "mes", "concepto", "importe", "moneda", "estado",
            "fecha_factura", "fecha_pago", "observacion", "comprobante_nombre",
            "comprobante_tipo", "comprobante_base64", "fecha_carga",
            "cargado_por",
        ],
    }

    return mapa.get(filename, [])



def cargar_cuenta_corriente(cliente=""):
    if usar_postgres():
        asegurar_columnas_cuenta_corriente_postgres()
    columns = [
        "id",
        "cliente",
        "mes",
        "concepto",
        "servicio",
        "importe",
        "moneda",
        "estado",
        "fecha_factura",
        "fecha_pago",
        "observacion",
        "comprobante_nombre",
        "comprobante_tipo",
        "comprobante_base64",
        "fecha_carga",
        "cargado_por",
    ]

    if cliente:
        return read_csv_cliente(CUENTA_CORRIENTE_PATH, columns, cliente)

    return read_csv(CUENTA_CORRIENTE_PATH, columns)


def opciones_servicio_cliente(cliente_nombre):
    servicios = servicios_activos_cliente(cliente_nombre)
    opciones = []

    if servicios.get("digital"):
        opciones.append("Ecosistema digital")

    if servicios.get("consultoria"):
        opciones.append("Consultoría")

    if servicios.get("contabilidad"):
        opciones.append("Contabilidad / Gestión")

    if not opciones:
        opciones.append("General")

    return opciones



def render_cuenta_corriente_admin():
    if st.session_state.get("role") != "admin_general":
        header("Cuenta corriente", "Acceso restringido")
        st.error("Este módulo solo está disponible para el administrador general.")
        return

    header("Cuenta corriente", "Honorarios, facturación, pagos y deuda por cliente")
    module_hero(
        "Control comercial",
        "Cobros al día",
        "Visualizá honorarios, comprobantes, pagos y saldos pendientes sin perder el detalle de cada cliente.",
        ["Honorarios", "Facturación", "Pagos", "Deuda"],
    )

    columnas = [
        "id",
        "cliente",
        "mes",
        "concepto",
        "servicio",
        "importe",
        "moneda",
        "estado",
        "fecha_factura",
        "fecha_pago",
        "observacion",
        "comprobante_nombre",
        "comprobante_tipo",
        "comprobante_base64",
        "fecha_carga",
        "cargado_por",
    ]

    cuenta = cargar_cuenta_corriente()
    clientes_df = load_clientes()

    clientes_lista = []
    if clientes_df is not None and not clientes_df.empty and "cliente" in clientes_df.columns:
        clientes_lista = sorted(
            clientes_df["cliente"]
            .dropna()
            .astype(str)
            .str.strip()
            .replace("", pd.NA)
            .dropna()
            .unique()
            .tolist()
        )

    # Reuse the existing admin account inventory; never pass attachments,
    # full notes or customer credentials into the read-only fee planner.
    from am_hub_fee_preview_ui import render as render_fee_preview
    clientes_prevision = ([] if clientes_df is None else clientes_df.reindex(
        columns=["cliente", "estado", "fecha_inicio"]).to_dict("records"))
    from am_hub_fee_store import read_fee_inventory
    render_fee_preview(st, clients=clientes_prevision,
                       load_current=lambda: read_fee_inventory(get_postgres_engine(), role=st.session_state.get("role")),
                       active_admin=_fiscal_operator_active_admin)

    def next_prefixed_id(df, prefix):
        if df is None or df.empty or "id" not in df.columns:
            return f"{prefix}-001"

        nums = []
        for value in df["id"].dropna().astype(str).tolist():
            value = value.strip()
            if value.upper().startswith(prefix.upper() + "-"):
                try:
                    nums.append(int(value.split("-")[-1]))
                except Exception:
                    pass

        siguiente = max(nums) + 1 if nums else 1
        return f"{prefix}-{siguiente:03d}"

    def mes_label(fecha):
        try:
            return fecha.strftime("%Y-%m")
        except Exception:
            return date.today().strftime("%Y-%m")

    def formato_moneda(valor, moneda="ARS"):
        try:
            simbolo = "US$" if moneda == "USD" else "$"
            decimales = 2 if moneda == "USD" else 0
            return f"{simbolo} {float(valor):,.{decimales}f}".replace(",", ".")
        except Exception:
            return "US$ 0.00" if moneda == "USD" else "$ 0"

    estados_pago = [
        "Pendiente de facturar",
        "Facturado",
        "Pagado",
        "No pagado",
        "Vencido",
        "Bonificado",
    ]

    # --------------------------------------------------------
    # Alta rápida
    # --------------------------------------------------------
    with st.expander("Cargar honorario mensual", expanded=True):
        if not clientes_lista:
            st.warning("Primero cargá clientes.")
        else:
            with st.form("form_cuenta_corriente_alta"):
                c1, c2, c3 = st.columns(3)

                with c1:
                    cliente_sel = st.selectbox("Cliente", clientes_lista)
                    fecha_mes = st.date_input("Mes", value=date.today())
                    mes = mes_label(fecha_mes)

                with c2:
                    concepto = st.text_input("Concepto", value="Honorarios mensuales")
                    importe = st.number_input("Importe", min_value=0.0, step=10000.0)
                    moneda = st.selectbox(
                        "Moneda",
                        ["ARS", "USD"],
                        format_func=lambda valor: (
                            "Pesos (ARS)" if valor == "ARS" else "Dólares (USD)"
                        ),
                    )

                with c3:
                    estado = st.selectbox("Estado", estados_pago, index=0)
                    fecha_factura = st.date_input("Fecha factura / emisión", value=date.today())
                    servicio_sel = st.selectbox(
                        "Servicio",
                        [
                            "General", "Ecosistema digital", "Consultoría",
                            "Contabilidad / Gestión",
                        ],
                    )

                observacion = st.text_area("Observación")

                guardar = st.form_submit_button("Guardar movimiento de cuenta corriente", use_container_width=True)

                if guardar:
                    if not cliente_sel:
                        st.error("Seleccioná un cliente.")
                    elif importe <= 0:
                        st.error("El importe debe ser mayor a cero.")
                    else:
                        cuenta_full = cargar_cuenta_corriente()

                        nuevo = {
                            "id": next_prefixed_id(cuenta_full, "CC"),
                            "cliente": cliente_sel,
                            "mes": mes,
                            "concepto": concepto.strip() or "Honorarios mensuales",
                            "servicio": servicio_sel,
                            "importe": importe,
                            "moneda": moneda,
                            "estado": estado,
                            "fecha_factura": fecha_factura.strftime("%Y-%m-%d"),
                            "fecha_pago": date.today().strftime("%Y-%m-%d") if estado == "Pagado" else "",
                            "observacion": observacion,
                            "comprobante_nombre": "",
                            "comprobante_tipo": "",
                            "comprobante_base64": "",
                            "fecha_carga": date.today().strftime("%Y-%m-%d"),
                            "cargado_por": st.session_state.get("username", ""),
                        }

                        actualizado = pd.concat([cuenta_full, pd.DataFrame([nuevo])], ignore_index=True)
                        save_csv(actualizado, CUENTA_CORRIENTE_PATH)
                        st.success("Movimiento cargado correctamente.")
                        st.rerun()

    # --------------------------------------------------------
    # Resumen
    # --------------------------------------------------------
    if cuenta is None or cuenta.empty:
        st.info("Todavía no hay movimientos de cuenta corriente cargados.")
        return

    cuenta = cuenta.copy().fillna("")
    if "servicio" not in cuenta.columns:
        cuenta["servicio"] = "General"
    cuenta["servicio"] = cuenta["servicio"].replace("", "General")
    cuenta["moneda"] = (
        cuenta["moneda"].astype(str).str.strip().str.upper().replace("", "ARS")
    )
    cuenta.loc[~cuenta["moneda"].isin(["ARS", "USD"]), "moneda"] = "ARS"
    cuenta["importe"] = pd.to_numeric(cuenta["importe"], errors="coerce").fillna(0)
    cuenta["mes"] = cuenta["mes"].astype(str).str.strip().replace("", "Sin período")

    # --------------------------------------------------------
    # Consolidado exclusivo del administrador general.
    # --------------------------------------------------------
    estados_sin_deuda = ["Pagado", "Bonificado"]
    cuenta["_cobrado"] = cuenta["importe"].where(
        cuenta["estado"].astype(str).eq("Pagado"),
        0,
    )
    cuenta["_pendiente"] = cuenta["importe"].where(
        ~cuenta["estado"].astype(str).isin(estados_sin_deuda),
        0,
    )

    st.markdown("### Resumen consolidado")

    clientes_con_deuda = int(
        cuenta.loc[cuenta["_pendiente"] > 0, "cliente"]
        .astype(str)
        .nunique()
    )

    for moneda_resumen in ["ARS", "USD"]:
        cuenta_moneda = cuenta[cuenta["moneda"].eq(moneda_resumen)]
        total_general = float(cuenta_moneda["importe"].sum())
        cobrado_general = float(cuenta_moneda["_cobrado"].sum())
        pendiente_general = float(cuenta_moneda["_pendiente"].sum())
        ck1, ck2, ck3 = st.columns(3)
        ck1.metric(
            f"Total {moneda_resumen}",
            formato_moneda(total_general, moneda_resumen),
        )
        ck2.metric(
            f"Cobrado {moneda_resumen}",
            formato_moneda(cobrado_general, moneda_resumen),
        )
        ck3.metric(
            f"Deuda {moneda_resumen}",
            formato_moneda(pendiente_general, moneda_resumen),
        )
    st.caption(f"Clientes con deuda: {clientes_con_deuda}")

    resumen_mensual = (
        cuenta.groupby(["mes", "moneda"], as_index=False)
        .agg(
            total_cargado=("importe", "sum"),
            cobrado=("_cobrado", "sum"),
            pendiente=("_pendiente", "sum"),
            clientes=("cliente", "nunique"),
            movimientos=("id", "count"),
        )
        .sort_values("mes")
    )

    resumen_clientes = (
        cuenta.groupby(["cliente", "moneda"], as_index=False)
        .agg(
            total_cargado=("importe", "sum"),
            cobrado=("_cobrado", "sum"),
            deuda_pendiente=("_pendiente", "sum"),
            movimientos=("id", "count"),
        )
        .sort_values(
            ["deuda_pendiente", "cliente"],
            ascending=[False, True],
        )
    )

    tab_meses, tab_clientes, tab_detalle = st.tabs(
        ["Ingresos mensuales", "Resumen por cliente", "Detalle por cliente"]
    )

    with tab_meses:
        if resumen_mensual.empty:
            st.info("No hay períodos disponibles para consolidar.")
        else:
            moneda_grafico = st.radio(
                "Moneda del gráfico",
                ["ARS", "USD"],
                horizontal=True,
                key="cc_moneda_grafico",
            )
            resumen_mensual_grafico = resumen_mensual[
                resumen_mensual["moneda"].eq(moneda_grafico)
            ]
            mensual_grafico = resumen_mensual_grafico.melt(
                id_vars=["mes"],
                value_vars=["cobrado", "pendiente"],
                var_name="situacion",
                value_name="importe",
            )
            grafico = (
                alt.Chart(mensual_grafico)
                .mark_bar()
                .encode(
                    x=alt.X(
                        "mes:N", title="Mes",
                        sort=resumen_mensual_grafico["mes"].tolist(),
                    ),
                    y=alt.Y("importe:Q", title="Importe"),
                    color=alt.Color(
                        "situacion:N",
                        title="Situación",
                        scale=alt.Scale(
                            domain=["cobrado", "pendiente"],
                            range=["#2F855A", "#D97706"],
                        ),
                    ),
                    tooltip=[
                        alt.Tooltip("mes:N", title="Mes"),
                        alt.Tooltip("situacion:N", title="Situación"),
                        alt.Tooltip("importe:Q", title="Importe", format=",.0f"),
                    ],
                )
                .properties(height=300)
            )
            st.altair_chart(grafico, use_container_width=True)
            st.dataframe(
                resumen_mensual,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "mes": "Mes",
                    "moneda": "Moneda",
                    "total_cargado": st.column_config.NumberColumn("Total cargado", format="%.2f"),
                    "cobrado": st.column_config.NumberColumn("Cobrado", format="%.2f"),
                    "pendiente": st.column_config.NumberColumn("Pendiente", format="%.2f"),
                    "clientes": "Clientes",
                    "movimientos": "Movimientos",
                },
            )

    with tab_clientes:
        st.dataframe(
            resumen_clientes,
            use_container_width=True,
            hide_index=True,
            column_config={
                "cliente": "Cliente",
                "moneda": "Moneda",
                "total_cargado": st.column_config.NumberColumn("Total cargado", format="%.2f"),
                "cobrado": st.column_config.NumberColumn("Cobrado", format="%.2f"),
                "deuda_pendiente": st.column_config.NumberColumn("Deuda pendiente", format="%.2f"),
                "movimientos": "Movimientos",
            },
        )

    with tab_detalle:
        clientes_con_movimientos = sorted(
            cuenta["cliente"]
            .dropna()
            .astype(str)
            .str.strip()
            .replace("", pd.NA)
            .dropna()
            .unique()
            .tolist()
        )
        if not clientes_con_movimientos:
            st.info("No hay clientes con movimientos cargados.")
        else:
            cliente_detalle = st.selectbox(
                "Cliente para generar detalle",
                clientes_con_movimientos,
                key="cc_cliente_detalle_admin_general",
            )
            detalle_cliente = cuenta[
                cuenta["cliente"].astype(str).eq(cliente_detalle)
            ].copy()
            detalle_cliente = detalle_cliente.sort_values(
                ["mes", "fecha_factura", "id"],
                ascending=[False, False, False],
            )
            columnas_detalle = [
                "mes",
                "concepto",
                "servicio",
                "importe",
                "moneda",
                "estado",
                "fecha_factura",
                "fecha_pago",
                "observacion",
            ]
            st.dataframe(
                detalle_cliente[columnas_detalle],
                use_container_width=True,
                hide_index=True,
                column_config={
                    "importe": st.column_config.NumberColumn("Importe", format="$ %.0f"),
                },
            )
            csv_detalle = detalle_cliente[columnas_detalle].to_csv(
                index=False,
            ).encode("utf-8-sig")
            st.download_button(
                "Descargar detalle en CSV",
                data=csv_detalle,
                file_name=(
                    "cuenta_corriente_"
                    + cliente_detalle.lower().replace(" ", "_")
                    + ".csv"
                ),
                mime="text/csv",
                key="descargar_cc_cliente_admin_general",
            )

    # Las columnas auxiliares son solo de visualización y no deben persistirse.
    cuenta = cuenta.drop(columns=["_cobrado", "_pendiente"], errors="ignore")

    st.markdown("### Resumen")

    f1, f2, f3, f4 = st.columns(4)

    clientes_filtro = ["Todos"]
    if "cliente" in cuenta.columns:
        clientes_filtro += sorted(cuenta["cliente"].dropna().astype(str).unique().tolist())

    with f1:
        filtro_cliente = st.selectbox("Cliente", clientes_filtro, key="cc_filtro_cliente")

    with f2:
        estados_filtro = ["Todos"] + estados_pago
        filtro_estado = st.selectbox("Estado", estados_filtro, key="cc_filtro_estado")

    with f3:
        meses = sorted(cuenta["mes"].dropna().astype(str).unique().tolist())
        filtro_mes = st.selectbox("Mes", ["Todos"] + meses, key="cc_filtro_mes")

    with f4:
        filtro_moneda = st.selectbox(
            "Moneda", ["ARS", "USD"], key="cc_filtro_moneda"
        )

    vista = cuenta.copy()

    if filtro_cliente != "Todos":
        vista = vista[vista["cliente"].astype(str) == filtro_cliente]

    if filtro_estado != "Todos":
        vista = vista[vista["estado"].astype(str) == filtro_estado]

    if filtro_mes != "Todos":
        vista = vista[vista["mes"].astype(str) == filtro_mes]

    vista = vista[vista["moneda"].astype(str).eq(filtro_moneda)]

    if vista.empty:
        st.info("No hay movimientos para los filtros seleccionados.")
        return

    deuda = vista[~vista["estado"].astype(str).isin(estados_sin_deuda)]["importe"].sum()
    pagado = vista[vista["estado"].astype(str) == "Pagado"]["importe"].sum()
    total = vista["importe"].sum()

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Total cargado", formato_moneda(total, filtro_moneda))
    k2.metric("Pagado", formato_moneda(pagado, filtro_moneda))
    k3.metric("Deuda / pendiente", formato_moneda(deuda, filtro_moneda))
    k4.metric("Movimientos", len(vista))

    st.markdown("### Detalle de cuenta corriente")

    columnas_vista = [
        "cliente",
        "mes",
        "concepto",
        "servicio",
        "importe",
        "moneda",
        "estado",
        "fecha_factura",
        "fecha_pago",
        "observacion",
    ]
    columnas_vista = [c for c in columnas_vista if c in vista.columns]

    st.dataframe(vista[columnas_vista], use_container_width=True, hide_index=True)

    with st.expander("Edición avanzada"):
        st.warning("Solo admin general. Acá podés modificar estados, importes, fechas u observaciones.")

        edited = st.data_editor(
            cuenta,
            use_container_width=True,
            hide_index=True,
            num_rows="dynamic",
            key="editor_cuenta_corriente_admin",
        )

        if st.button("Guardar edición de cuenta corriente", use_container_width=True, key="guardar_cuenta_corriente_admin"):
            save_csv(edited, CUENTA_CORRIENTE_PATH)
            st.success("Cuenta corriente actualizada.")
            st.rerun()



def render_cuenta_corriente_cliente(cliente, *, preview=False):
    if not cliente or cliente not in clientes_visibles_para_usuario() or (
            not preview and not puede_ver_cuenta_corriente()):
        st.warning("No tenés permisos para ver cuenta corriente.")
        return

    header("Cuenta corriente", f"Estado de honorarios y pagos | {cliente}")

    columnas = [
        "id",
        "cliente",
        "mes",
        "concepto",
        "servicio",
        "importe",
        "moneda",
        "estado",
        "fecha_factura",
        "fecha_pago",
        "observacion",
        "comprobante_nombre",
        "comprobante_tipo",
        "comprobante_base64",
        "fecha_carga",
        "cargado_por",
    ]

    cuenta = cargar_cuenta_corriente(cliente)

    if cuenta is None or cuenta.empty:
        st.info("Todavía no hay movimientos de cuenta corriente cargados.")
        return

    cuenta = cuenta.copy().fillna("")
    if "servicio" not in cuenta.columns:
        cuenta["servicio"] = "General"
    cuenta["servicio"] = cuenta["servicio"].replace("", "General")
    cuenta["moneda"] = cuenta["moneda"].astype(str).str.strip().str.upper().replace("", "ARS")
    cuenta.loc[~cuenta["moneda"].isin(["ARS", "USD"]), "moneda"] = "ARS"
    cuenta["importe"] = pd.to_numeric(cuenta["importe"], errors="coerce").fillna(0)
    cuenta["mes"] = cuenta["mes"].astype(str)

    moneda_cliente = st.selectbox(
        "Moneda",
        ["ARS", "USD"],
        format_func=lambda valor: "Pesos (ARS)" if valor == "ARS" else "Dólares (USD)",
        key=f"cc_moneda_cliente_{cliente}",
    )
    cuenta_vista = cuenta[cuenta["moneda"].eq(moneda_cliente)].copy()

    estados_sin_deuda = ["Pagado", "Bonificado"]
    deuda = cuenta_vista[~cuenta_vista["estado"].astype(str).isin(estados_sin_deuda)]["importe"].sum()
    pagado = cuenta_vista[cuenta_vista["estado"].astype(str) == "Pagado"]["importe"].sum()
    total = cuenta_vista["importe"].sum()

    def formato_moneda(valor, moneda="ARS"):
        try:
            simbolo = "US$" if moneda == "USD" else "$"
            decimales = 2 if moneda == "USD" else 0
            return f"{simbolo} {float(valor):,.{decimales}f}".replace(",", ".")
        except Exception:
            return "US$ 0.00" if moneda == "USD" else "$ 0"

    k1, k2, k3 = st.columns(3)
    k1.metric("Total cargado", formato_moneda(total, moneda_cliente))
    k2.metric("Pagado", formato_moneda(pagado, moneda_cliente))
    k3.metric("Pendiente / deuda", formato_moneda(deuda, moneda_cliente))

    st.markdown("### Detalle")

    columnas_vista = [
        "mes",
        "concepto",
        "servicio",
        "importe",
        "moneda",
        "estado",
        "fecha_factura",
        "fecha_pago",
        "observacion",
    ]
    columnas_vista = [c for c in columnas_vista if c in cuenta_vista.columns]

    st.dataframe(cuenta_vista[columnas_vista], use_container_width=True, hide_index=True)

    pendientes = cuenta_vista[
        ~cuenta_vista["estado"].astype(str).isin(["Pagado", "Bonificado"])
    ].copy()

    if preview or pendientes.empty:
        render_comprobantes_cliente(cuenta_vista)
        return

    st.markdown("### Informar pago")

    opciones = []
    mapa = {}

    for _, row in pendientes.iterrows():
        servicio_txt = str(row.get("servicio", "") or "General")
        etiqueta = f"{row.get('id', '')} · {row.get('mes', '')} · {servicio_txt} · {row.get('concepto', '')} · {formato_moneda(row.get('importe', 0), row.get('moneda', 'ARS'))}"
        opciones.append(etiqueta)
        mapa[etiqueta] = row.get("id", "")

    with st.form(f"form_informar_pago_{cliente}"):
        seleccion = st.selectbox("Movimiento a informar como pagado", opciones)
        observacion_pago = st.text_area(
            "Observación / detalle del comprobante",
            placeholder="Ejemplo: Transferencia realizada el día..., banco..., número de operación..."
        )
        archivo = st.file_uploader(
            "Adjuntar comprobante",
            type=["pdf", "png", "jpg", "jpeg", "webp"],
            key=f"comprobante_pago_{cliente}",
        )

        confirmar = st.form_submit_button("Marcar como pagado", use_container_width=True)

        if confirmar:
            mov_id = mapa.get(seleccion)

            if not mov_id:
                st.error("No se pudo identificar el movimiento.")
            elif not observacion_pago.strip() and archivo is None:
                st.error("Agregá una observación o adjuntá un comprobante.")
            else:
                cuenta_full = cargar_cuenta_corriente()
                mask = (cuenta_full["id"].astype(str) == str(mov_id)) & (
                    cuenta_full["cliente"].astype(str) == str(cliente))

                if not mask.any():
                    st.error("No se encontró el movimiento en la base.")
                else:
                    cuenta_full.loc[mask, "estado"] = "Pagado"
                    cuenta_full.loc[mask, "fecha_pago"] = date.today().strftime("%Y-%m-%d")

                    obs_anterior = cuenta_full.loc[mask, "observacion"].astype(str).fillna("")
                    nuevo_texto = observacion_pago.strip()

                    if nuevo_texto:
                        cuenta_full.loc[mask, "observacion"] = (
                            obs_anterior
                            + "\n"
                            + date.today().strftime("%Y-%m-%d")
                            + " - Cliente informó pago: "
                            + nuevo_texto
                        )

                    if archivo is not None:
                        contenido = archivo.read()
                        cuenta_full.loc[mask, "comprobante_nombre"] = archivo.name
                        cuenta_full.loc[mask, "comprobante_tipo"] = archivo.type or ""
                        cuenta_full.loc[mask, "comprobante_base64"] = base64.b64encode(contenido).decode("utf-8")

                    save_csv(cuenta_full, CUENTA_CORRIENTE_PATH)
                    st.success("Pago informado correctamente.")
                    st.rerun()

    render_comprobantes_cliente(cuenta_vista)


def render_comprobantes_cliente(cuenta):
    with st.expander("Comprobantes cargados"):
        con_comprobante = cuenta[
            cuenta.get("comprobante_base64", "").astype(str).str.strip() != ""
        ].copy() if "comprobante_base64" in cuenta.columns else pd.DataFrame()

        if con_comprobante.empty:
            st.info("No hay comprobantes adjuntos.")
        else:
            for _, row in con_comprobante.iterrows():
                nombre = row.get("comprobante_nombre", "comprobante")
                tipo = row.get("comprobante_tipo", "application/octet-stream")
                data_b64 = row.get("comprobante_base64", "")

                try:
                    data = base64.b64decode(data_b64)
                    st.download_button(
                        label=f"Descargar {nombre} · {row.get('mes', '')}",
                        data=data,
                        file_name=nombre,
                        mime=tipo,
                        key=f"download_cc_{row.get('cliente', '')}_{row.get('id', '')}",
                    )
                except Exception:
                    st.caption(f"No se pudo preparar el comprobante de {row.get('mes', '')}.")



def render_admin_dashboard_ligero():
    header("Dashboard AM", "Resumen operativo liviano")

    clientes, alertas = cargar_dashboard_admin()

    total_clientes = len(clientes) if clientes is not None else 0
    clientes_activos = 0

    if clientes is not None and not clientes.empty and "estado" in clientes.columns:
        clientes_activos = len(
            clientes[
                clientes["estado"].astype(str).str.lower().str.contains("activo", na=False)
            ]
        )

    c1, c2, c3 = st.columns(3)

    with c1:
        st.metric("Clientes", total_clientes)

    with c2:
        st.metric("Clientes activos", clientes_activos)

    with c3:
        st.metric("Modo", "liviano")

    st.markdown("### Requiere atención")
    a1, a2, a3 = st.columns(3)
    a1.metric("Tareas vencidas", alertas["tareas_vencidas"])
    a2.metric(
        "Aprobaciones pendientes",
        alertas["aprobaciones_pendientes"],
    )
    a3.metric("Materiales pendientes", alertas["materiales_pendientes"])

    st.markdown("### Clientes recientes")

    if clientes is None or clientes.empty:
        st.info("No hay clientes cargados.")
    else:
        columnas = [
            "cliente",
            "rubro",
            "estado",
            "plan",
            "responsable_am",
            "fecha_inicio",
        ]
        columnas = [c for c in columnas if c in clientes.columns]
        st.dataframe(clientes[columnas].tail(20), use_container_width=True, hide_index=True)

    with st.expander("Ver conteos operativos"):
        st.caption("Estos conteos consultan Supabase. Quedan bajo expander para que el dashboard inicial cargue más rápido.")

        k1, k2, k3 = st.columns(3)
        k1.metric("Contenidos", contar_registros(CONTENIDOS_PATH, ["id"]))
        k2.metric("Materiales", contar_registros(MATERIALES_PATH, ["id"]))
        k3.metric("Campañas", contar_registros(CAMPANIAS_PATH, ["id"]))

        k4, k5, k6 = st.columns(3)
        k4.metric("Reportes", contar_registros(REPORTES_PATH, ["id"]))
        k5.metric("Tareas", contar_registros(TAREAS_PATH, ["id"]))
        k6.metric("Cash Flow", contar_registros(INDICADORES_MOVIMIENTOS_PATH, ["id"]))

    st.info("Para editar información, usá Clientes, Usuarios o Edición rápida. El dashboard evita cargas pesadas al entrar.")


def render_actividad_admin():
    header(
        "Actividad",
        "Últimos cambios registrados en AM Hub.",
    )

    limite = st.selectbox(
        "Eventos a mostrar",
        [50, 100, 200, 500],
        index=2,
        help="El historial se consulta sólo al abrir esta pantalla.",
    )
    actividad = cargar_actividad(limite)

    if actividad.empty:
        st.info(
            "Todavía no hay actividad registrada. Los próximos guardados, "
            "cambios y eliminaciones aparecerán aquí."
        )
        return

    filtros_1, filtros_2 = st.columns(2)
    with filtros_1:
        usuarios = sorted(
            valor for valor in actividad["usuario"].astype(str).unique() if valor
        )
        usuario_filtro = st.multiselect("Usuario", usuarios)
    with filtros_2:
        recursos = sorted(
            valor for valor in actividad["recurso"].astype(str).unique() if valor
        )
        recurso_filtro = st.multiselect("Módulo", recursos)

    vista = actividad.copy()
    if usuario_filtro:
        vista = vista[vista["usuario"].astype(str).isin(usuario_filtro)]
    if recurso_filtro:
        vista = vista[vista["recurso"].astype(str).isin(recurso_filtro)]

    st.metric("Eventos visibles", len(vista))
    st.dataframe(
        vista[[
            "fecha_hora",
            "nombre",
            "role",
            "accion",
            "recurso",
            "registro_id",
            "detalle",
        ]],
        use_container_width=True,
        hide_index=True,
    )



def render_edicion_rapida_ligera():
    header("Edición rápida", "Elegí un módulo para cargar solo esa tabla")

    modulos = {
        "Clientes": {
            "path": CLIENTES_PATH,
            "loader": load_clientes,
        },
        "Contenidos": {
            "path": CONTENIDOS_PATH,
            "loader": load_contenidos,
        },
        "Materiales": {
            "path": MATERIALES_PATH,
            "loader": load_materiales,
        },
        "Campañas": {
            "path": CAMPANIAS_PATH,
            "loader": load_campanias,
        },
        "Reportes": {
            "path": REPORTES_PATH,
            "loader": load_reportes,
        },
        "Tareas": {
            "path": TAREAS_PATH,
            "loader": load_tareas,
        },
        "Cash Flow": {
            "path": INDICADORES_MOVIMIENTOS_PATH,
            "loader": lambda: read_csv(
                INDICADORES_MOVIMIENTOS_PATH,
                [
                    "id",
                    "cliente",
                    "mes",
                    "tipo",
                    "categoria",
                    "importe",
                    "observacion",
                    "fecha_carga",
                    "cargado_por",
                ],
            ),
        },
    }

    modulo = st.selectbox("Módulo", list(modulos.keys()), key="edicion_rapida_modulo_ligero")

    config = modulos[modulo]
    render_crud_table(modulo, config["path"])



def render_admin_dashboard(clientes, contenidos, materiales, campanias, reportes, tareas):
    header("Dashboard AM", "Vista interna de gestión de clientes, contenidos y campañas.")

    c1, c2, c3, c4 = st.columns(4)

    pendientes = contenidos["estado"].astype(str).str.contains("Pendiente|revisión|aprobación|Correcciones", case=False, na=False).sum() if not contenidos.empty else 0
    materiales_pend = materiales["estado"].astype(str).str.contains("Pendiente|Solicitado", case=False, na=False).sum() if not materiales.empty else 0
    camp_act = campanias["estado"].astype(str).str.contains("Activa", case=False, na=False).sum() if not campanias.empty else 0

    c1.metric("Clientes activos", len(clientes[clientes["estado"].astype(str) == "Activo"]) if not clientes.empty else 0)
    c2.metric("Contenidos pendientes", int(pendientes))
    c3.metric("Materiales pendientes", int(materiales_pend))
    c4.metric("Campañas activas", int(camp_act))

    st.markdown("### Próximos contenidos")
    if contenidos.empty:
        st.info("No hay contenidos.")
    else:
        vista_contenidos = contenidos[["cliente", "fecha", "formato", "tema", "estado"]].copy()
        if "fecha" in vista_contenidos.columns:
            vista_contenidos = vista_contenidos.sort_values("fecha").head(20)
        st.dataframe(vista_contenidos, use_container_width=True, hide_index=True)

    st.markdown("### Tareas internas")
    if tareas.empty:
        st.info("No hay tareas.")
    else:
        st.dataframe(tareas, use_container_width=True, hide_index=True)




def columnas_reportes_completas():
    return [
        "id",
        "cliente",
        "mes",
        "alcance",
        "interacciones",
        "consultas",
        "inversion",
        "estado",
        "que_funciono",
        "proximo_foco",
        "pdf_nombre",
        "pdf_tipo",
        "pdf_base64",
        "fecha_carga",
        "cargado_por",
    ]


def editorial_repo(cliente, *, client_view=False):
    username = st.session_state.get("username", "")
    role = st.session_state.get("role", "")
    current_user = load_users().get(username)
    if not current_user or current_user["role"] != role:
        st.error("Tu acceso cambió. Volvé a iniciar sesión.")
        return None
    if role == "cliente":
        allowed = [current_user["cliente"]] if current_user["cliente"] == st.session_state.get("cliente") else []
    else:
        allowed = clientes_visibles_para_usuario()
    if cliente not in allowed or not editorial_para_cliente(cliente):
        st.error("No tenés acceso editorial para este cliente.")
        return None
    repo = open_editorial(cliente, username, "cliente" if client_view else role, allowed,
                         get_postgres_engine() if usar_postgres() else None)
    if repo:
        def people():
            assignments = cargar_asignaciones_equipo()
            return tracking_people(cliente, load_users(),
                                   assignments.to_dict("records") if assignments is not None else ())
        repo.tracking_people = people
        def tracking_actor_check():
            current = load_users().get(username)
            return bool(current and role == "cliente" and current.get("role") == "cliente"
                        and current.get("cliente") == cliente
                        and st.session_state.get("username") == username
                        and st.session_state.get("role") == role
                        and st.session_state.get("cliente") == cliente
                        and editorial_para_cliente(cliente))
        repo.tracking_actor_check = tracking_actor_check

        def calendar_admin_check():
            current = load_users().get(username)
            return bool(not client_view and role == "admin_general" and current and
                        current.get("role") == "admin_general" and st.session_state.get("username") == username and
                        st.session_state.get("role") == role and cliente in clientes_visibles_para_usuario() and
                        editorial_para_cliente(cliente))
        repo.calendar_admin_check = calendar_admin_check

        def can_assign_creative_editor(editor):
            current = load_users().get(editor)
            if not current or current.get("role") != "equipo":
                return False
            assignments = cargar_asignaciones_equipo()
            rows = assignments.to_dict("records") if assignments is not None else []
            return any(
                row.get("username") == editor and row.get("cliente") == cliente
                and str(row.get("activo", "")).strip().casefold() in ("sí", "si", "activo", "true", "1")
                for row in rows
            )
        repo.can_assign_creative_editor = can_assign_creative_editor
        repo.linked_task_cycle_available = usar_postgres()

        from os import getenv
        pilot_client = getenv("AM_HUB_INTERNAL_REVIEW_CLIENT", "").strip()
        if pilot_client and cliente == pilot_client:
            from am_hub_editorial_internal_review import Policy
            def editorial_actor_check(stage):
                current = load_users().get(username)
                stage_roles = ("admin", "admin_general") if stage == "review" else ("equipo",)
                return bool(not client_view and current and role in stage_roles and current.get("role") == role
                            and st.session_state.get("username") == username
                            and st.session_state.get("role") == role
                            and cliente in clientes_visibles_para_usuario() and editorial_para_cliente(cliente))
            repo.internal_review_policy = Policy(
                getenv("AM_HUB_INTERNAL_REVIEW_REVIEWER", "").strip(),
                getenv("AM_HUB_INTERNAL_REVIEW_EDITOR", "").strip(),
                editorial_actor_check,
            )

        from am_hub_tracking_mail import configure_tracking_mail
        try:
            configure_tracking_mail(repo, load_users, lambda: st.secrets.get("review_mail", {}))
            def review_actor_check():
                current = load_users().get(username)
                return bool(current and current.get("role") == role and role != "cliente"
                            and cliente in clientes_visibles_para_usuario() and editorial_para_cliente(cliente))
            repo.review_actor_check = review_actor_check
        except Exception:
            # Invalid mail configuration never prevents using/sharing the workspace.
            pass
    return repo


def editorial_para_cliente(cliente):
    return bool(cliente and editorial_enabled(cliente) and servicios_activos_cliente(cliente).get("digital"))


def editoriales_fuentes(cliente, periodo):
    def rows(df):
        return df.fillna("").to_dict("records")
    milestones = [r for r in rows(cargar_objetivos(cliente))
                  if any(term in str(r.get("servicio", "")).casefold()
                         for term in ("digital", "marketing", "contenido"))]
    sources = rows(read_csv_cliente(CAMPANIAS_PATH, ["id", "cliente", "campania", "estado", "mes"], cliente))
    recordings = rows(read_csv_cliente(
        MATERIALES_PATH, columnas_materiales_completas() + ["fecha_entrega"], cliente))
    recordings = [r for r in recordings if "grabaci" in str(r.get("solicitud", "")).casefold()]
    return dict(legacy=rows(load_contenidos(cliente)), campaigns=sources, milestones=milestones,
                recordings=recordings, previous=rows(load_reportes(cliente)))


def render_editorial_module(cliente, mode="calendar", *, marketing=False):
    try:
        repo = editorial_repo(cliente)
        if not repo and marketing and st.session_state.pop("tarea_creativa_destino", None):
            st.warning("El vínculo editorial ya no está disponible. Volvé a abrir la tarea.")
            return
        if repo:
            def materials():
                return [(str(r["id"]), str(r["solicitud"])) for r in load_materiales(cliente).to_dict("records")
                        if r.get("id")]
            target = st.session_state.pop("client_tracking_destination", None) if mode == "tracking" else None
            client_section = {"calendar": "Calendario", "strategy": "Estrategia", "tracking": "Seguimiento",
                              "reports": "Reportes"}.get(mode) if repo.access.role == "cliente" else None
            activity = ""
            if marketing or client_section == "Estrategia":
                data = read_csv_cliente(CLIENTES_PATH, ["cliente", "rubro"], cliente)
                if not data.empty and pd.notna(data.iloc[0]["rubro"]):
                    activity = str(data.iloc[0]["rubro"]).strip()
            role = st.session_state.get("role", "")
            # editorial_repo already revalidates the live user and the assigned client.
            equipo_semanal = marketing and role == "equipo" and bool(servicios_activos_cliente(cliente).get("digital"))
            pieza_tarea = st.session_state.pop("tarea_creativa_destino", None) if marketing else None
            if pieza_tarea:
                from am_hub_editorial_task_link import navigation_piece, read_navigation_task
                scope = f"{cliente}_True_False_marketing"
                # On any stale or revoked destination, remove the previous detail
                # before returning. Never silently show an unrelated piece.
                st.session_state.pop("editorial_panel_" + scope, None)
                if (not isinstance(pieza_tarea, tuple) or len(pieza_tarea) != 3
                        or pieza_tarea[0] != cliente or repo.access.role != "staff"):
                    st.warning("El vínculo cambió o ya no está disponible. Volvé a abrir la tarea.")
                    return
                try:
                    task = read_navigation_task(repo, pieza_tarea[2])
                    piece, reason = navigation_piece(repo, task or {}, role, st.session_state.get("username", ""))
                except Exception:
                    piece, reason = None, ""
                if not piece or piece["id"] != pieza_tarea[1]:
                    st.warning(reason or "El vínculo cambió o ya no está disponible. Volvé a abrir la tarea.")
                    return
                st.session_state["editorial_section_" + scope] = "Calendario"
                st.session_state["workspace_" + scope] = "Calendario"
                st.session_state["editorial_panel_" + scope] = ("piece", pieza_tarea[1])
                mode = "calendar"
            calendar_view(repo, review_only=mode == "approvals",
                          legacy=lambda: load_contenidos(cliente).fillna(""), materials=materials,
                          sources=lambda periodo: editoriales_fuentes(cliente, periodo),
                          reports=mode == "reports" and (marketing or st.session_state.get("sidebar_page_changed", True)),
                          marketing=marketing, activity=activity,
                          staff_weekly=equipo_semanal or (
                              marketing and st.session_state.get("username") == "alan" and role == "admin_general"),
                          staff_version_labels=equipo_semanal,
                          client_section=client_section,
                          tracking_target=target[1] if target and target[0] == cliente and repo.access.role == "cliente" else None,
                          historical=(lambda period=None: render_reportes_gestion_legacy(cliente, "equipo",
                                                                                        period=period))
                          if repo.access.role == "staff" else lambda: render_reportes_archivo_cliente(cliente))
    except EditorialUnavailable:
        st.info("El módulo editorial necesita la migración de datos antes de habilitarse.")


def render_reportes_gestion(cliente_fijo="", modo="admin"):
    import base64

    if editorial_enabled(cliente_fijo or None):
        if not cliente_fijo:
            clientes = clientes_visibles_para_usuario()
            if not clientes:
                st.info("No hay clientes disponibles.")
                return
            cliente_fijo = selector_cliente_editorial(clientes, "editorial_reports_customer")
        if not editorial_para_cliente(cliente_fijo):
            render_reportes_gestion_legacy(cliente_fijo, "equipo")
            return
        render_editorial_module(cliente_fijo, "reports")
        return
    render_reportes_gestion_legacy(cliente_fijo, modo)


def render_reportes_gestion_legacy(cliente_fijo="", modo="admin", *, period=None):
    import base64

    role = st.session_state.get("role", "")
    username = st.session_state.get("username", "")
    nombre_usuario = st.session_state.get("name", username)

    if modo == "equipo":
        header(
            "Reportes",
            f"Carga y seguimiento de reportes | {cliente_fijo}",
        )
    else:
        header(
            "Reportes",
            "Carga y administración de reportes por cliente.",
        )

    columnas = columnas_reportes_completas()
    if usar_postgres():
        reportes_full = load_reportes()
    else:
        reportes_full = read_csv(REPORTES_PATH, columnas)

    if reportes_full is None or reportes_full.empty:
        reportes_full = pd.DataFrame(columns=columnas)

    reportes_full = reportes_full.copy().fillna("")

    for col in columnas:
        if col not in reportes_full.columns:
            reportes_full[col] = ""

    reportes_full = reportes_full[columnas]

    clientes_df = load_clientes()

    if clientes_df is None or clientes_df.empty:
        clientes_opciones = []
    else:
        clientes_opciones = sorted(
            clientes_df["cliente"]
            .dropna()
            .astype(str)
            .unique()
            .tolist()
        )

    if modo == "equipo":
        clientes_permitidos = clientes_visibles_para_usuario()

        if cliente_fijo:
            if cliente_fijo not in clientes_permitidos:
                st.error("No tenés permisos sobre este cliente.")
                return

            clientes_opciones = [cliente_fijo]
        else:
            clientes_opciones = clientes_permitidos

    if not clientes_opciones:
        st.info("No hay clientes disponibles.")
        return

    period_key = f"_{period}" if period else ""
    with st.expander("Cargar nuevo reporte", expanded=True):
        with st.form(
            f"form_nuevo_reporte_{modo}_{cliente_fijo or 'general'}{period_key}"
        ):
            c1, c2 = st.columns([1.2, 1])

            with c1:
                if modo == "equipo" and cliente_fijo:
                    cliente_sel = cliente_fijo
                    st.text_input(
                        "Cliente",
                        value=cliente_sel,
                        disabled=True,
                    )
                else:
                    cliente_sel = st.selectbox(
                        "Cliente",
                        clientes_opciones,
                    )

                mes = period or st.text_input(
                    "Período",
                    value=date.today().strftime("%Y-%m"),
                    placeholder="2026-07",
                )

                estado = st.selectbox(
                    "Estado",
                    [
                        "Borrador",
                        "En revisión",
                        "Publicado",
                        "Archivado",
                    ],
                    index=2,
                )

                que_funciono = st.text_area(
                    "Qué funcionó",
                    height=110,
                )

                proximo_foco = st.text_area(
                    "Próximo foco",
                    height=110,
                )

            with c2:
                alcance = st.number_input(
                    "Alcance",
                    min_value=0,
                    step=1,
                )

                interacciones = st.number_input(
                    "Interacciones",
                    min_value=0,
                    step=1,
                )

                consultas = st.number_input(
                    "Consultas",
                    min_value=0,
                    step=1,
                )

                inversion = st.number_input(
                    "Inversión",
                    min_value=0.0,
                    step=1000.0,
                )

                pdf = st.file_uploader(
                    "Reporte PDF",
                    type=["pdf"],
                    help="Tamaño máximo: 5 MB.",
                    key=f"pdf_nuevo_reporte_{modo}_{cliente_fijo}{period_key}",
                )

            guardar = st.form_submit_button(
                "Guardar reporte",
                use_container_width=True,
            )

            if guardar:
                if not mes.strip():
                    st.error("Indicá el período del reporte.")
                elif pdf is not None and pdf.size > 5 * 1024 * 1024:
                    st.error("El PDF supera el límite de 5 MB.")
                else:
                    pdf_nombre = ""
                    pdf_tipo = ""
                    pdf_base64 = ""

                    if pdf is not None:
                        pdf_bytes = pdf.getvalue()
                        pdf_nombre = pdf.name
                        pdf_tipo = pdf.type or "application/pdf"
                        pdf_base64 = base64.b64encode(
                            pdf_bytes
                        ).decode("utf-8")

                    nuevo = {
                        "id": (
                            "REP-"
                            + pd.Timestamp.now().strftime(
                                "%Y%m%d%H%M%S%f"
                            )
                        ),
                        "cliente": cliente_sel,
                        "mes": mes.strip(),
                        "alcance": int(alcance),
                        "interacciones": int(interacciones),
                        "consultas": int(consultas),
                        "inversion": float(inversion),
                        "estado": estado,
                        "que_funciono": que_funciono.strip(),
                        "proximo_foco": proximo_foco.strip(),
                        "pdf_nombre": pdf_nombre,
                        "pdf_tipo": pdf_tipo,
                        "pdf_base64": pdf_base64,
                        "fecha_carga": date.today().strftime("%Y-%m-%d"),
                        "cargado_por": nombre_usuario,
                    }

                    if usar_postgres():
                        insertar_postgres_registros("reportes", [nuevo])
                    else:
                        actualizado = pd.concat(
                            [
                                reportes_full,
                                pd.DataFrame([nuevo]),
                            ],
                            ignore_index=True,
                        )
                        save_csv(actualizado, REPORTES_PATH)
                    st.success("Reporte guardado.")
                    st.rerun()

    if modo == "equipo":
        vista = reportes_full[
            reportes_full["cliente"]
            .astype(str)
            .isin(clientes_opciones)
        ].copy()
    else:
        vista = reportes_full.copy()

    st.markdown("### Reportes cargados")

    if period:
        vista = vista[vista["mes"].astype(str).str.strip() == period].copy()
    if vista.empty:
        st.info("Todavía no hay reportes cargados para este mes." if period else "Todavía no hay reportes cargados.")
        return

    filtro_cliente = st.selectbox(
        "Filtrar por cliente",
        (
            clientes_opciones
            if len(clientes_opciones) == 1
            else ["Todos"] + clientes_opciones
        ),
        key=f"filtro_reportes_gestion_{modo}_{cliente_fijo}",
    )

    if filtro_cliente != "Todos":
        vista = vista[
            vista["cliente"].astype(str) == filtro_cliente
        ].copy()

    columnas_editor = [
        "id",
        "cliente",
        "mes",
        "alcance",
        "interacciones",
        "consultas",
        "inversion",
        "estado",
        "que_funciono",
        "proximo_foco",
        "pdf_nombre",
        "fecha_carga",
        "cargado_por",
    ]

    edited = st.data_editor(
        vista[columnas_editor],
        use_container_width=True,
        hide_index=True,
        num_rows="fixed",
        disabled=[
            "id",
            "cliente",
            "pdf_nombre",
            "fecha_carga",
            "cargado_por",
        ] + (["mes"] if period else []),
        key=f"editor_reportes_gestion_{modo}_{cliente_fijo}{period_key}",
    )

    if st.button(
        "Guardar modificaciones",
        use_container_width=True,
        key=f"guardar_reportes_gestion_{modo}_{cliente_fijo}{period_key}",
    ):
        campos_editables = [
                "mes",
                "alcance",
                "interacciones",
                "consultas",
                "inversion",
                "estado",
                "que_funciono",
                "proximo_foco",
        ]
        if usar_postgres():
            for _, fila in edited.iterrows():
                reporte_id = str(fila.get("id", ""))
                if reporte_id:
                    actualizar_postgres_por_id(
                        "reportes",
                        reporte_id,
                        {col: fila.get(col, "") for col in campos_editables},
                    )
        else:
            base = reportes_full.copy()
            for _, fila in edited.iterrows():
                reporte_id = str(fila.get("id", ""))
                mask = base["id"].astype(str) == reporte_id
                if not mask.any():
                    continue
                for col in campos_editables:
                    base.loc[mask, col] = fila.get(col, "")
            save_csv(base, REPORTES_PATH)
        st.success("Reportes actualizados.")
        st.rerun()

    st.markdown("### Reemplazar PDF")

    ids_vista = vista["id"].astype(str).tolist()

    reporte_id_sel = st.selectbox(
        "Reporte",
        ids_vista,
        format_func=lambda reporte_id: (
            f"{vista[vista['id'].astype(str) == reporte_id].iloc[0].get('cliente', '')}"
            f" · {vista[vista['id'].astype(str) == reporte_id].iloc[0].get('mes', '')}"
        ),
        key=f"reporte_pdf_selector_{modo}_{cliente_fijo}{period_key}",
    )

    nuevo_pdf = st.file_uploader(
        "Seleccionar nuevo PDF",
        type=["pdf"],
        key=f"reemplazar_pdf_{modo}_{cliente_fijo}_{reporte_id_sel}",
    )

    if st.button(
        "Guardar PDF",
        use_container_width=True,
        key=f"guardar_pdf_{modo}_{cliente_fijo}",
    ):
        if nuevo_pdf is None:
            st.error("Seleccioná un archivo PDF.")
        elif nuevo_pdf.size > 5 * 1024 * 1024:
            st.error("El PDF supera el límite de 5 MB.")
        else:
            mask = reportes_full["id"].astype(str) == reporte_id_sel

            if not mask.any():
                st.error("No se encontró el reporte.")
            else:
                cambios_pdf = {
                    "pdf_nombre": nuevo_pdf.name,
                    "pdf_tipo": nuevo_pdf.type or "application/pdf",
                    "pdf_base64": base64.b64encode(
                        nuevo_pdf.getvalue()
                    ).decode("utf-8"),
                    "fecha_carga": date.today().strftime("%Y-%m-%d"),
                    "cargado_por": nombre_usuario,
                }
                if usar_postgres():
                    actualizar_postgres_por_id(
                        "reportes",
                        reporte_id_sel,
                        cambios_pdf,
                    )
                else:
                    base = reportes_full.copy()
                    for campo, valor in cambios_pdf.items():
                        base.loc[mask, campo] = valor
                    save_csv(base, REPORTES_PATH)
                st.success("PDF actualizado.")
                st.rerun()



def render_materiales_gestion(cliente_fijo="", modo="admin"):
    role = st.session_state.get("role", "")
    username = st.session_state.get("username", "")
    nombre_usuario = st.session_state.get("name", username)

    if modo == "equipo":
        header(
            "Pedidos de material",
            f"Gestión de solicitudes | {cliente_fijo}",
        )
    else:
        header(
            "Pedidos de material",
            "Creación, seguimiento y revisión de entregas.",
        )

    columnas = columnas_materiales_completas()
    materiales_full = load_materiales()

    if materiales_full is None or materiales_full.empty:
        materiales_full = pd.DataFrame(columns=columnas)

    materiales_full = materiales_full.copy().fillna("")

    for col in columnas:
        if col not in materiales_full.columns:
            materiales_full[col] = ""

    materiales_full = materiales_full[columnas].fillna("")

    if modo == "equipo":
        clientes_permitidos = clientes_visibles_para_usuario()

        if cliente_fijo:
            if cliente_fijo not in clientes_permitidos:
                st.error("No tenés permisos sobre este cliente.")
                return

            clientes_opciones = [cliente_fijo]
        else:
            clientes_opciones = clientes_permitidos
    else:
        clientes_df = load_clientes()

        if (
            clientes_df is None
            or clientes_df.empty
            or "cliente" not in clientes_df.columns
        ):
            clientes_opciones = []
        else:
            clientes_opciones = sorted(
                clientes_df["cliente"]
                .dropna()
                .astype(str)
                .unique()
                .tolist()
            )

    if not clientes_opciones:
        st.info("No hay clientes disponibles.")
        return

    estados = [
        "Solicitado",
        "En preparación",
        "Enviado por cliente",
        "En revisión",
        "Requiere cambios",
        "Aprobado",
        "Publicado",
        "Cancelado",
    ]

    with st.expander(
        "Crear nuevo pedido de material",
        expanded=True,
    ):
        with st.form(
            f"nuevo_material_{modo}_{cliente_fijo or 'general'}"
        ):
            c1, c2 = st.columns([1.5, 1])

            with c1:
                if modo == "equipo" and cliente_fijo:
                    cliente_sel = cliente_fijo
                    st.text_input(
                        "Cliente",
                        value=cliente_sel,
                        disabled=True,
                    )
                else:
                    cliente_sel = st.selectbox(
                        "Cliente",
                        clientes_opciones,
                    )

                solicitud = st.text_input(
                    "Pedido de grabación",
                    placeholder=(
                        "Ejemplo: video explicando entrenamiento híbrido"
                    ),
                )

                indicaciones = st.text_area(
                    "Indicaciones para grabar",
                    placeholder=(
                        "Explicá qué debe decir, cómo grabarlo, "
                        "qué planos realizar y cualquier detalle necesario."
                    ),
                    height=150,
                )

                referencia = st.text_input(
                    "Link de referencia",
                    placeholder=(
                        "Instagram, TikTok, Drive, Canva u otro ejemplo"
                    ),
                )

            with c2:
                responsable_cliente = st.text_input(
                    "Responsable del cliente",
                    placeholder="Ejemplo: Leyla, Mishel, equipo comercial",
                )

                formato_sugerido = st.text_area(
                    "Formato sugerido",
                    placeholder=(
                        "Ejemplo: vertical 9:16, buena luz, "
                        "sin música, versión corta y larga"
                    ),
                    height=100,
                )

                fecha_limite = st.date_input(
                    "Fecha límite",
                    value=date.today(),
                )

                estado_inicial = st.selectbox(
                    "Estado inicial",
                    estados,
                    index=0,
                )

            crear = st.form_submit_button(
                "Crear pedido",
                use_container_width=True,
            )

            if crear:
                if not solicitud.strip():
                    st.error(
                        "El pedido de grabación no puede estar vacío."
                    )
                else:
                    nuevo = {
                        "id": (
                            "MAT-"
                            + pd.Timestamp.now().strftime(
                                "%Y%m%d%H%M%S%f"
                            )
                        ),
                        "cliente": cliente_sel,
                        "solicitud": solicitud.strip(),
                        "responsable_cliente": (
                            responsable_cliente.strip()
                        ),
                        "fecha_limite": (
                            fecha_limite.strftime("%Y-%m-%d")
                        ),
                        "estado": estado_inicial,
                        "observacion": indicaciones.strip(),
                        "formato_sugerido": (
                            formato_sugerido.strip()
                        ),
                        "referencia": referencia.strip(),
                        "link_entrega": "",
                        "medio_envio": "",
                        "comentario_cliente": "",
                        "fecha_envio_cliente": "",
                        "observacion_am": "",
                        "fecha_carga": (
                            date.today().strftime("%Y-%m-%d")
                        ),
                        "creado_por": nombre_usuario,
                        "fecha_actualizacion": (
                            date.today().strftime("%Y-%m-%d")
                        ),
                        "actualizado_por": nombre_usuario,
                    }

                    actualizado = pd.concat(
                        [
                            materiales_full,
                            pd.DataFrame([nuevo]),
                        ],
                        ignore_index=True,
                    )

                    save_csv(
                        actualizado,
                        MATERIALES_PATH,
                    )
                    st.success("Pedido creado.")
                    st.rerun()

    if modo == "equipo":
        vista = materiales_full[
            materiales_full["cliente"]
            .astype(str)
            .isin(clientes_opciones)
        ].copy()
    else:
        vista = materiales_full.copy()

    st.markdown("### Seguimiento de pedidos")

    filtro_1, filtro_2 = st.columns(2)

    with filtro_1:
        opciones_filtro_cliente = (
            clientes_opciones
            if len(clientes_opciones) == 1
            else ["Todos"] + clientes_opciones
        )

        cliente_filtro = st.selectbox(
            "Cliente",
            opciones_filtro_cliente,
            key=f"filtro_material_cliente_{modo}_{cliente_fijo}",
        )

    with filtro_2:
        estado_filtro = st.selectbox(
            "Estado",
            ["Todos"] + estados,
            key=f"filtro_material_estado_{modo}_{cliente_fijo}",
        )

    if cliente_filtro != "Todos":
        vista = vista[
            vista["cliente"].astype(str) == cliente_filtro
        ].copy()

    if estado_filtro != "Todos":
        vista = vista[
            vista["estado"].astype(str) == estado_filtro
        ].copy()

    if vista.empty:
        st.info("No hay pedidos para los filtros seleccionados.")
        return

    vista = vista.sort_values(
        ["fecha_limite", "fecha_carga"],
        ascending=[True, False],
    )

    for idx, row in vista.iterrows():
        material_id = str(row.get("id", idx))
        solicitud = str(
            row.get("solicitud", "") or "Material solicitado"
        )
        cliente_txt = str(row.get("cliente", ""))
        estado_actual = str(
            row.get("estado", "") or "Solicitado"
        )
        link_entrega = str(
            row.get("link_entrega", "") or ""
        )
        comentario_cliente = str(
            row.get("comentario_cliente", "") or ""
        )
        medio_envio = str(
            row.get("medio_envio", "") or ""
        )
        fecha_envio = str(
            row.get("fecha_envio_cliente", "") or ""
        )

        with st.container(border=True):
            c_titulo, c_estado = st.columns([3, 1])

            with c_titulo:
                st.markdown(f"### {solicitud}")
                st.caption(
                    f"{cliente_txt} · límite "
                    f"{row.get('fecha_limite', '')}"
                )

            with c_estado:
                if estado_actual == "Requiere cambios":
                    st.warning(estado_actual)
                elif estado_actual in [
                    "Enviado por cliente",
                    "En revisión",
                ]:
                    st.info(estado_actual)
                elif estado_actual in [
                    "Aprobado",
                    "Publicado",
                ]:
                    st.success(estado_actual)
                else:
                    st.caption(estado_actual)

            if row.get("observacion", ""):
                st.markdown("**Indicaciones enviadas**")
                st.write(row.get("observacion", ""))

            if row.get("formato_sugerido", ""):
                st.markdown("**Formato sugerido**")
                st.write(row.get("formato_sugerido", ""))

            if comentario_cliente:
                st.markdown("**Comentario del cliente**")
                st.write(comentario_cliente)

            if medio_envio:
                st.caption(
                    f"Medio de entrega: {medio_envio}"
                    + (
                        f" · Fecha: {fecha_envio}"
                        if fecha_envio
                        else ""
                    )
                )

            if link_entrega:
                st.link_button(
                    "Abrir material entregado",
                    link_entrega,
                    use_container_width=True,
                )

            render_archivos_material(
                material_id,
                nombre_usuario,
                modo,
            )

            with st.expander("Revisar y actualizar pedido"):
                nueva_solicitud = st.text_input(
                    "Pedido de grabación",
                    value=str(row.get("solicitud", "") or ""),
                    key=f"solicitud_material_am_{material_id}",
                )

                nuevo_responsable = st.text_input(
                    "Responsable del cliente",
                    value=str(
                        row.get("responsable_cliente", "") or ""
                    ),
                    key=f"responsable_material_am_{material_id}",
                )

                fecha_limite_actual = pd.to_datetime(
                    row.get("fecha_limite", ""),
                    errors="coerce",
                )
                if pd.isna(fecha_limite_actual):
                    fecha_limite_actual = pd.Timestamp(date.today())

                nueva_fecha_limite = st.date_input(
                    "Fecha límite",
                    value=fecha_limite_actual.date(),
                    key=f"fecha_limite_material_am_{material_id}",
                )

                nuevo_estado = st.selectbox(
                    "Estado",
                    estados,
                    index=(
                        estados.index(estado_actual)
                        if estado_actual in estados
                        else 0
                    ),
                    key=f"estado_material_am_{material_id}",
                )

                nuevas_indicaciones = st.text_area(
                    "Indicaciones originales",
                    value=str(
                        row.get("observacion", "") or ""
                    ),
                    height=120,
                    key=f"indicaciones_material_am_{material_id}",
                )

                nuevo_formato = st.text_area(
                    "Formato sugerido",
                    value=str(
                        row.get("formato_sugerido", "") or ""
                    ),
                    height=80,
                    key=f"formato_material_am_{material_id}",
                )

                nueva_referencia = st.text_input(
                    "Link de referencia",
                    value=str(row.get("referencia", "") or ""),
                    key=f"referencia_material_am_{material_id}",
                )

                nuevo_medio_envio = st.text_input(
                    "Medio de entrega",
                    value=str(row.get("medio_envio", "") or ""),
                    key=f"medio_envio_material_am_{material_id}",
                )

                nuevo_link_entrega = st.text_input(
                    "Link del material entregado (opcional)",
                    value=str(row.get("link_entrega", "") or ""),
                    placeholder=(
                        "Drive, WeTransfer, Dropbox, Canva u otro enlace"
                    ),
                    key=f"link_entrega_material_am_{material_id}",
                )

                devolucion_am = st.text_area(
                    "Devolución para el cliente",
                    value=str(
                        row.get("observacion_am", "") or ""
                    ),
                    placeholder=(
                        "Ejemplo: volver a grabar con mejor luz, "
                        "sumar una toma, corregir el audio..."
                    ),
                    height=100,
                    key=f"devolucion_material_am_{material_id}",
                )

                if st.button(
                    "Guardar actualización",
                    use_container_width=True,
                    key=f"guardar_material_am_{material_id}",
                ):
                    if not nueva_solicitud.strip():
                        st.error("El pedido de grabación no puede estar vacío.")
                    else:
                        cambios = {
                            "solicitud": nueva_solicitud.strip(),
                            "responsable_cliente": nuevo_responsable.strip(),
                            "fecha_limite": nueva_fecha_limite.strftime("%Y-%m-%d"),
                            "estado": nuevo_estado,
                            "observacion": nuevas_indicaciones.strip(),
                            "formato_sugerido": nuevo_formato.strip(),
                            "referencia": nueva_referencia.strip(),
                            "medio_envio": nuevo_medio_envio.strip(),
                            "link_entrega": nuevo_link_entrega.strip(),
                            "observacion_am": devolucion_am.strip(),
                            "fecha_actualizacion": date.today().strftime("%Y-%m-%d"),
                            "actualizado_por": nombre_usuario,
                        }

                        try:
                            if usar_postgres():
                                actualizar_postgres_por_id(
                                    "materiales",
                                    material_id,
                                    cambios,
                                )
                            else:
                                materiales_actualizados = load_materiales()
                                mask = (
                                    materiales_actualizados["id"].astype(str)
                                    == material_id
                                )

                                if not mask.any():
                                    raise ValueError("No se encontró el pedido.")

                                for campo, valor in cambios.items():
                                    materiales_actualizados.loc[mask, campo] = valor

                                save_csv(
                                    materiales_actualizados,
                                    MATERIALES_PATH,
                                )

                            st.success("Pedido actualizado.")
                            st.rerun()
                        except Exception as error:
                            st.error(f"No se pudo actualizar el pedido: {error}")



def render_crud_table_cliente_seguro(title, path, columns, cliente):
    render_crud_table(title, path, df=None, cliente_preview=cliente)



def render_crud_table(title, path, df=None, cliente_preview=""):
    if Path(path).name == USUARIOS_PATH.name:
        st.error("La edición de usuarios se realiza desde Gestión de accesos.")
        return
    header(title, "Vista rápida y edición avanzada")

    columns = columnas_por_path(path)
    if df is None:
        df_preview = read_csv_preview(path, columns, limit=80, cliente=cliente_preview)
    else:
        df_preview = df.copy().fillna("").head(80)

    total_aprox = contar_registros(path, columns)

    c1, c2, c3 = st.columns(3)
    c1.metric("Registros totales", total_aprox)
    c2.metric("Vista previa", len(df_preview))
    c3.metric("Modo", "rápido")

    if df_preview is None or df_preview.empty:
        st.info("No hay registros cargados.")
    else:
        vista = df_preview.copy()

        if "cliente" in vista.columns and not cliente_preview:
            clientes = ["Todos"] + sorted(vista["cliente"].dropna().astype(str).unique().tolist())
            filtro_cliente = st.selectbox("Cliente", clientes, key=f"filtro_crud_cliente_{title}")
            if filtro_cliente != "Todos":
                vista = vista[vista["cliente"].astype(str) == filtro_cliente]

        if "estado" in vista.columns:
            estados = ["Todos"] + sorted(vista["estado"].dropna().astype(str).unique().tolist())
            filtro_estado = st.selectbox("Estado", estados, key=f"filtro_crud_estado_{title}")
            if filtro_estado != "Todos":
                vista = vista[vista["estado"].astype(str) == filtro_estado]

        st.caption("Vista rápida. Para modificar datos, activá la edición avanzada.")
        st.dataframe(vista, use_container_width=True, hide_index=True)

    activar_edicion = st.toggle(
        f"Activar edición avanzada de {title}",
        value=False,
        key=f"toggle_edicion_{title}_{cliente_preview}",
    )

    if activar_edicion:
        st.warning("Ahora sí se carga la tabla completa para edición.")

        full = read_csv_cliente(path, columns, cliente_preview) if cliente_preview else read_csv(path, columns)

        edited = st.data_editor(
            full,
            use_container_width=True,
            hide_index=True,
            num_rows="dynamic",
            key=f"editor_{title}_{cliente_preview}",
        )

        if st.button(f"Guardar {title}", use_container_width=True, key=f"guardar_{title}_{cliente_preview}"):
            if path == TAREAS_PATH:
                try:
                    edited = generar_recurrencias_desde_edicion(
                        full,
                        edited,
                        st.session_state.get("name", "Sistema"),
                    )
                except RecurrenceDateError as exc:
                    st.warning(str(exc))
                    st.stop()
            if cliente_preview and "cliente" in edited.columns:
                edited = edited.copy().fillna("")
                edited["cliente"] = cliente_preview

                full_all = read_csv(path, columns)

                if "id" in full_all.columns and "id" in edited.columns:
                    ids_editados = edited["id"].astype(str).tolist()
                    restante = full_all[~full_all["id"].astype(str).isin(ids_editados)].copy()
                    nuevo = pd.concat([restante, edited], ignore_index=True)
                else:
                    restante = full_all[full_all["cliente"].astype(str) != str(cliente_preview)].copy()
                    nuevo = pd.concat([restante, edited], ignore_index=True)

                save_csv(nuevo, path)
            else:
                save_csv(edited, path)

            st.success("Cambios guardados.")
            st.rerun()



def render_vista_cliente_admin():
    header("Vista cliente", "Previsualización del portal según cliente.")
    clients = clientes_visibles_para_usuario()
    if not clients or st.session_state.get("role") not in ("admin", "admin_general"):
        st.info("No hay clientes.")
        return
    cliente = st.selectbox("Cliente", clients, key="admin_portal_preview_client")
    st.caption("Vista de solo lectura. No modifica datos ni actúa por el cliente.")
    section = st.segmented_control("Previsualizar", ("Inicio", "Cuenta corriente"), default="Inicio")
    if section == "Cuenta corriente":
        render_cuenta_corriente_cliente(cliente, preview=True)
    else:
        render_inicio_cliente_ejecutivo(cliente, preview=True)


# ============================================================
# Main
# ============================================================

def banner_cliente_equipo():
    if st.session_state.get("role") != "equipo":
        return

    cliente = st.session_state.get("cliente_equipo_visible") or st.session_state.get("cliente_equipo_activo", "")

    if not cliente:
        return

    st.markdown(
        f"""
        <div style="
            margin: 0 0 18px 0;
            padding: 14px 18px;
            border-radius: 16px;
            background: linear-gradient(135deg, rgba(28,73,128,0.10), rgba(28,73,128,0.04));
            border: 1px solid rgba(28,73,128,0.18);
        ">
            <div style="font-size: 0.75rem; text-transform: uppercase; letter-spacing: .08em; color: #31506f; font-weight: 700;">
                Cliente activo
            </div>
            <div style="font-size: 1.35rem; font-weight: 850; color: #17324d; margin-top: 2px;">
                {cliente}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def banner_cliente_global():
    role = st.session_state.get("role", "")

    if role == "cliente":
        cliente = st.session_state.get("cliente", "")
        etiqueta = "Portal cliente"
    elif role == "equipo":
        cliente = st.session_state.get("cliente_equipo_visible") or st.session_state.get("cliente_equipo_activo", "")
        etiqueta = "Cliente activo"
    else:
        return

    if not cliente:
        return

    st.markdown(
        f"""
        <div style="
            margin: 0 0 24px 0;
            padding: 28px 32px;
            border-radius: 24px;
            background: linear-gradient(135deg, #244A7C 0%, #3B94A8 100%);
            box-shadow: 0 10px 28px rgba(23, 50, 77, 0.12);
        ">
            <div style="
                font-size: 0.82rem;
                text-transform: uppercase;
                letter-spacing: .08em;
                color: rgba(255,255,255,0.82);
                font-weight: 750;
                margin-bottom: 10px;
            ">
                {etiqueta}
            </div>
            <div style="
                font-size: 1.85rem;
                line-height: 1.15;
                font-weight: 900;
                color: #FFFFFF;
            ">
                {cliente}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )



def columnas_tareas_internas():
    return [
        "id",
        "unidad",
        "proyecto",
        "cliente",
        "tarea",
        "descripcion",
        "responsable_am",
        "prioridad",
        "estado",
        "fecha_limite",
        "checklist",
        "avance",
        "recurrente",
        "frecuencia",
        "intervalo",
        "serie_id",
        "ocurrencia",
        "comentarios",
        "origen",
        "id_externo",
        "categoria",
        "fecha_carga",
        "creado_por",
        "fecha_actualizacion",
        "actualizado_por",
        "archivos_habilitados",
        "posicion_manual",
    ]


def parsear_checklist_tarea(valor):
    import json

    if valor is None:
        return []

    if isinstance(valor, list):
        data = valor
    else:
        texto = str(valor).strip()

        if not texto:
            return []

        try:
            data = json.loads(texto)
        except Exception:
            data = []

            for linea in texto.splitlines():
                linea = linea.strip()

                if not linea:
                    continue

                hecho = False

                if linea.lower().startswith(("[x]", "✅", "☑")):
                    hecho = True
                    linea = (
                        linea.replace("[x]", "", 1)
                        .replace("✅", "", 1)
                        .replace("☑", "", 1)
                        .strip()
                    )
                elif linea.startswith("-"):
                    linea = linea[1:].strip()

                if linea:
                    data.append({
                        "texto": linea,
                        "hecho": hecho,
                    })

    resultado = []

    for item in data:
        if isinstance(item, dict):
            texto_item = str(item.get("texto", "")).strip()
            hecho_item = bool(item.get("hecho", False))
        else:
            texto_item = str(item).strip()
            hecho_item = False

        if texto_item:
            resultado.append({
                "texto": texto_item,
                "hecho": hecho_item,
            })

    return resultado


def serializar_checklist_tarea(items):
    import json

    normalizado = []

    for item in items or []:
        texto_item = str(item.get("texto", "")).strip()
        hecho_item = bool(item.get("hecho", False))

        if texto_item:
            normalizado.append({
                "texto": texto_item,
                "hecho": hecho_item,
            })

    return json.dumps(
        normalizado,
        ensure_ascii=False,
    )


def checklist_tarea_desde_texto(texto):
    items = []

    for linea in str(texto or "").splitlines():
        linea = linea.strip()

        if not linea:
            continue

        if linea.startswith("-"):
            linea = linea[1:].strip()

        if linea:
            items.append({
                "texto": linea,
                "hecho": False,
            })

    return items


def avance_checklist_tarea(items):
    items = items or []

    if not items:
        return 0

    completados = sum(
        1
        for item in items
        if bool(item.get("hecho", False))
    )

    return int(round(
        completados / len(items) * 100
    ))


def generar_recurrencias_desde_edicion(tareas_antes, tareas_despues, usuario):
    """Return the edited frame including generated rows, so a full save cannot delete them."""
    if tareas_antes is None or tareas_despues is None or tareas_antes.empty or tareas_despues.empty:
        return tareas_despues
    if 'id' not in tareas_antes.columns or 'id' not in tareas_despues.columns:
        return tareas_despues
    previous = {str(r.get('id')): r.to_dict() for _, r in tareas_antes.iterrows()}
    tareas_despues = tareas_despues.copy()
    for index, row in tareas_despues.iterrows():
        if str(row.get('id')) not in previous:
            prepared = preparar_nueva_tarea_fiscal(row.to_dict())
            for key in ('fecha_limite', 'id_externo', 'comentarios'):
                if key in prepared:
                    tareas_despues.loc[index, key] = prepared[key]
    generated = []
    for _, row in tareas_despues.iterrows():
        old = previous.get(str(row.get('id')))
        if not old or row.get('estado') != 'Finalizada' or old.get('estado') == 'Finalizada':
            continue
        if usar_postgres():
            result = actualizar_estado_tarea_postgres(get_postgres_engine(), row['id'], 'Finalizada', usuario)
            new = result['generada']
        else:
            validate_completion(dict(row))
            if pending_label(old):
                raise ValueError('Vencimiento fiscal pendiente: completar datos y calendario antes de finalizar.')
            new = construir_siguiente_ocurrencia(dict(row), usuario) if row.get('recurrente') == 'Sí' else None
        if new:
            existing = tareas_despues[
                (tareas_despues.get('serie_id', pd.Series('', index=tareas_despues.index)) == new['serie_id'])
                & (pd.to_numeric(tareas_despues.get('ocurrencia', pd.Series(1, index=tareas_despues.index)), errors='coerce').fillna(1) == int(new['ocurrencia']))
            ]
            if existing.empty:
                generated.append(new)
    if usar_postgres():
        _limpiar_cache_postgres()
    return pd.concat([tareas_despues, pd.DataFrame(generated)], ignore_index=True) if generated else tareas_despues


def cargar_tareas_internas(cliente=""):
    columnas = columnas_tareas_internas()

    if cliente:
        return read_csv_cliente(
            TAREAS_PATH,
            columnas,
            cliente,
        )

    return read_csv(
        TAREAS_PATH,
        columnas,
    )


def normalizar_tareas_internas(df):
    columnas = columnas_tareas_internas()

    if df is None or df.empty:
        return pd.DataFrame(columns=columnas)

    df = df.copy()

    for col in columnas:
        if col not in df.columns:
            df[col] = ""

    df = df[columnas].fillna("")

    df["proyecto"] = (
        df["proyecto"]
        .astype(str)
        .str.strip()
        .replace("", "Sin proyecto")
    )

    df["cliente"] = (
        df["cliente"]
        .astype(str)
        .str.strip()
    )

    df["origen"] = (
        df["origen"]
        .astype(str)
        .str.strip()
        .replace("", "AM Hub")
    )

    df["categoria"] = (
        df["categoria"]
        .astype(str)
        .str.strip()
    )

    df["tarea"] = (
        df["tarea"]
        .astype(str)
        .str.strip()
    )

    df["responsable_am"] = (
        df["responsable_am"]
        .astype(str)
        .str.strip()
        .replace("", "Sin asignar")
    )

    df["prioridad"] = (
        df["prioridad"]
        .astype(str)
        .str.strip()
        .replace("", "Media")
    )

    df["estado"] = (
        df["estado"]
        .astype(str)
        .str.strip()
        .replace("", "Pendiente")
    )

    df["recurrente"] = (
        df["recurrente"]
        .astype(str)
        .str.strip()
        .replace("", "No")
    )

    df["frecuencia"] = (
        df["frecuencia"]
        .astype(str)
        .str.strip()
    )

    df["intervalo"] = pd.to_numeric(
        df["intervalo"],
        errors="coerce",
    ).fillna(1).astype(int)

    df["ocurrencia"] = pd.to_numeric(
        df["ocurrencia"],
        errors="coerce",
    ).fillna(1).astype(int)

    df["avance"] = pd.to_numeric(
        df["avance"],
        errors="coerce",
    ).fillna(0).clip(0, 100).astype(int)

    return df


def render_crear_tarea_creativa():
    """Separate form in Tareas internas; a common task never enters editorial."""
    from sqlalchemy.exc import SQLAlchemyError
    from am_hub_editorial_internal_review import policy_for
    from am_hub_editorial_task_link import (can_manage_link, create_linked_task, create_draft_and_task,
                                             eligible_existing_task, link_existing_task)
    client = os.getenv("AM_HUB_INTERNAL_REVIEW_CLIENT", "").strip()
    if not client or not usar_postgres() or client not in clientes_visibles_para_usuario():
        return
    with st.expander("Crear tarea de creatividad · vincular borrador", expanded=False):
        if not st.toggle("Preparar una tarea creativa", key="preparar_vinculo_tarea_creativa"):
            return
        repo = editorial_repo(client)
        if not repo or not can_manage_link(repo):
            st.warning("Solo la persona aprobadora del piloto puede asignar creatividad.")
            return
        policy = policy_for(repo)
        from datetime import datetime, time
        from am_hub_editorial import CHANNELS, FORMATS, TZ
        crear = st.radio("Pieza del calendario", ("Vincular borrador existente", "Crear un borrador nuevo",
                                                  "Asociar tarea y borrador ya existentes"), horizontal=True)
        if crear == "Crear un borrador nuevo":
            st.caption(f"Cliente: {client} · Responsable: {policy.editor}")
            with st.form("tarea_creativa_borrador_nuevo"):
                title = st.text_input("Título de la pieza", max_chars=255)
                channel = st.selectbox("Red", CHANNELS)
                format = st.selectbox("Formato de publicación", FORMATS)
                publication_day = st.date_input("Fecha prevista de publicación", value=date.today())
                publication_time = st.time_input("Hora prevista de publicación", value=time(9))
                briefing = st.text_area("Briefing interno", max_chars=4000)
                due = st.date_input("Entrega interna a Alan", value=date.today())
                priority = st.selectbox("Prioridad", ("Alta", "Media", "Baja"), index=1)
                if st.form_submit_button("Crear tarea y borrador privado", type="primary"):
                    try:
                        create_draft_and_task(repo, title=title,
                            scheduled=datetime.combine(publication_day, publication_time, tzinfo=TZ),
                            channel=channel, format=format, briefing=briefing, due=due, priority=priority)
                    except (PermissionError, ValueError) as error:
                        st.error(str(error))
                    except SQLAlchemyError:
                        LOGGER.exception("No se pudo crear la pieza y la tarea.")
                        st.error("No se pudo guardar. No se creó ninguna pieza ni tarea nueva.")
                    else:
                        _limpiar_cache_postgres()
                        st.success("Tarea y borrador vinculados. No se compartió con el cliente.")
            return
        drafts = {p["id"]: p for p in repo.pieces()
                  if p["state"] == "Borrador" and not p.get("shared") and not p.get("internal_review")
                  and not p.get("linked_creative_task_id")}
        if not drafts:
            st.info("No hay borradores elegibles. Creá primero el borrador del canal y formato correctos, sin compartir.")
            return
        st.caption(f"Cliente: {client} · Responsable: {policy.editor}")
        if crear == "Asociar tarea y borrador ya existentes":
            labels = {f'{p["title"]} · v{p["number"]} · {p["scheduled"][:10]} · {k}': k
                      for k, p in drafts.items()}
            ident = labels[st.selectbox("Borrador existente", tuple(labels))]
        else:
            ident = st.selectbox("Borrador existente", tuple(drafts), format_func=lambda k:
                                 f'{drafts[k]["title"]} · v{drafts[k]["number"]} · {drafts[k]["scheduled"][:10]}')
        if crear == "Asociar tarea y borrador ya existentes":
            rows = {row["id"]: row for row in cargar_tareas_internas(client).to_dict("records")
                    if eligible_existing_task(row, client, policy.editor, drafts[ident])}
            if not rows:
                st.info("No hay tareas de creación compatibles, activas y sin vínculo asignadas a la editora.")
                return
            labels = {f'{row["tarea"]} · {k}': k for k, row in rows.items()}
            task_id = labels.get(st.selectbox("Tarea interna existente", tuple(labels), index=None))
            with st.form(f"asociar_tarea_existente_{ident}_{task_id}"):
                brief = st.text_area("Briefing interno", value=drafts[ident].get("briefing") or
                                     str(rows.get(task_id, {}).get("descripcion", ""))[:4000], max_chars=4000)
                st.caption("Se conservan la tarea y el borrador. No se comparte nada con el cliente.")
                if st.form_submit_button("Vincular sin crear tarjetas", type="primary"):
                    try:
                        link_existing_task(repo, task_id, ident, drafts[ident]["revision"], briefing=brief)
                    except (PermissionError, ValueError) as error:
                        st.error(str(error))
                    except SQLAlchemyError:
                        LOGGER.exception("No se pudo asociar la tarea existente.")
                        st.error("No se guardó el vínculo.")
                    else:
                        _limpiar_cache_postgres()
                        st.success("Tarea y borrador existentes vinculados. No se compartió con el cliente.")
            return
        with st.form("tarea_creativa_vinculada_" + ident):
            briefing = st.text_area("Briefing interno", value=drafts[ident].get("briefing", ""), max_chars=4000)
            due = st.date_input("Vencimiento para producción", value=date.today())
            priority = st.selectbox("Prioridad", ("Alta", "Media", "Baja"), index=1)
            if st.form_submit_button("Crear tarea de creatividad", type="primary"):
                try:
                    create_linked_task(repo, ident, drafts[ident]["revision"],
                                       briefing=briefing, due=due, priority=priority)
                except (PermissionError, ValueError) as error:
                    st.error(str(error))
                except SQLAlchemyError:
                    LOGGER.exception("No se pudo vincular la tarea de creatividad.")
                    st.error("No se pudo guardar la tarea vinculada. No se cambiaron piezas.")
                else:
                    _limpiar_cache_postgres()
                    st.success("Tarea asignada y vinculada al mismo borrador. No se compartió con el cliente.")


def mostrar_destino_tarea_creativa(row, role, username):
    from am_hub_editorial_task_link import navigation_piece, piece_from_reference
    client = str(row.get("cliente", "")).strip()
    if (not piece_from_reference(row.get("id_externo")) or not client
            or client != os.getenv("AM_HUB_INTERNAL_REVIEW_CLIENT", "").strip()
            or role not in ("equipo", "admin", "admin_general")
            or (role == "equipo" and str(row.get("responsable_am", "")).strip() != username)):
        return
    repo = editorial_repo(client)
    piece, reason = navigation_piece(repo, row, role, username)
    if not piece:
        if reason:
            st.warning(reason)
        return
    st.caption(f'Pieza vinculada: {piece["title"]} · {piece["channel"]} / {piece["format"]} · {piece["scheduled"][:10]}')
    if not st.button("Abrir pieza vinculada", key=f"abrir_pieza_vinculada_{row['id']}"):
        return
    st.session_state["tarea_creativa_destino"] = (client, piece["id"], str(row["id"]))
    if role == "equipo":
        st.session_state["menu_equipo_destino"] = "Marketing digital"
    else:
        st.session_state["menu_admin_destino"] = "Marketing digital"
        st.session_state["cliente_editorial_activo"] = client
    st.rerun()


def _lookup_one_fiscal_card(client):
    from am_hub_fiscal_scope_export import enabled

    if (not enabled(st.session_state.get("role"), st.session_state.get("username"))
            or not client or client != os.environ.get("AMHUB_FISCAL_ONE_CARD_CLIENT")):
        raise PermissionError("Acceso no autorizado.")
    return _query_fiscal_card_window(client, os.environ.get("AMHUB_FISCAL_ONE_CARD_PERIOD"))


def _query_fiscal_card_window(client, period):
    from am_hub_fiscal_scope_export import CARD_FIELDS, matches_scope

    if not client or not period:
        raise ValueError("Falta cuenta o período fiscal.")
    rows = []
    if usar_postgres():
        table = tabla_postgres_para_path(TAREAS_PATH)
        if not table:
            raise ValueError("Origen no configurado.")
        with get_postgres_engine().connect() as conn:
            query = sql_text(f'SELECT {_sql_cols(CARD_FIELDS)} FROM "{table}" WHERE "cliente" = :client '
                             'AND "id_externo" LIKE :fiscal')
            for row in conn.execute(query, {"client":client,"fiscal":"fiscal:v1:%"}).mappings():
                if matches_scope(row, client, period):
                    rows.append(dict(row))
                    if len(rows) == 2:
                        break
    else:
        import csv

        with TAREAS_PATH.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                if matches_scope(row, client, period):
                    rows.append({k:row.get(k,"") for k in CARD_FIELDS})
                    if len(rows) == 2:
                        break
    return rows


def _read_one_fiscal_scope(client, card):
    from am_hub_fiscal_scope_export import enabled, pin_for, unique_card

    if not enabled(st.session_state.get("role"), st.session_state.get("username")):
        raise PermissionError("Acceso no autorizado.")
    if not client or not card:
        raise ValueError("Falta la cuenta o la tarjeta.")
    candidates = _lookup_one_fiscal_card(client)
    if pin_for(unique_card(candidates, client, card)) != os.environ.get("AMHUB_FISCAL_ONE_CARD_PIN"):
        raise PermissionError("Tarjeta fuera del alcance configurado.")
    return (*_query_fiscal_account(client), _lookup_one_fiscal_card(client))


def _query_fiscal_account(client):
    from am_hub_fiscal_scope_export import CLIENT_FIELDS, PROFILE_FIELDS

    specs = ((CLIENTES_PATH, CLIENT_FIELDS), (FISCAL_CLIENTES_PATH, PROFILE_FIELDS))
    result = []
    if usar_postgres():
        # Read only the allowlisted columns and exact account / task key.
        with get_postgres_engine().connect() as conn:
            for path, cols in specs:
                table = tabla_postgres_para_path(path)
                if not table:
                    raise ValueError("Origen no configurado.")
                sql = f'SELECT {_sql_cols(cols)} FROM "{table}" WHERE "cliente" = :client'
                rows = conn.execute(sql_text(sql + " LIMIT 2"), {"client":client}).mappings()
                result.append([dict(row) for row in rows])
    else:
        import csv

        for path, cols in specs:
            found = []
            if path.is_file():
                with path.open(encoding="utf-8-sig", newline="") as stream:
                    for row in csv.DictReader(stream):
                        if row.get("cliente") == client:
                            found.append({k:row.get(k, "") for k in cols})
                            if len(found) == 2:
                                break
            result.append(found)
    return tuple(result)


def _fiscal_operator_active_admin(username):
    # Read only the exact account and role; load_users() reads credentials and
    # may initialize schema, so it is deliberately not used here.
    if not username or st.session_state.get("username") != username:
        return False
    cols = ("username", "role", "activo")
    if usar_postgres():
        table = tabla_postgres_para_path(USUARIOS_PATH)
        if not table:
            return False
        with get_postgres_engine().connect() as conn:
            rows = list(conn.execute(sql_text(f'SELECT {_sql_cols(cols)} FROM "{table}" '
                                              'WHERE "username" = :username LIMIT 2'),
                                     {"username": username}).mappings())
    else:
        # The CSV contains passwords; there is no separated role-only reader.
        return False
    return (len(rows) == 1 and rows[0]["role"] == "admin_general"
            and str(rows[0]["activo"]).strip().lower() in ("sí", "si", "yes", "true", "1", "activo"))


def render_tareas_internas(cliente_fijo="", modo="admin"):
    role = st.session_state.get("role", "")
    username = st.session_state.get("username", "")
    nombre_usuario = st.session_state.get(
        "name",
        username,
    )
    puede_reordenar_tareas = role == "admin_general"

    header(
        "Centro de tareas",
        "Gestión operativa por unidad, cliente, responsable y estado.",
    )
    module_hero(
        "Organización diaria",
        "Trabajo en orden",
        "Centralizá vencimientos, responsables y avances para saber qué requiere atención y qué sigue después.",
        ["Vencimientos", "Responsables", "Prioridades", "Seguimiento"],
    )

    estados_kanban = [
        "A priorizar",
        "Pendiente",
        "En curso",
        "En revisión",
        "Finalizada",
        "Pausada",
    ]

    prioridades = [
        "Alta",
        "Media",
        "Baja",
    ]

    frecuencias = [
        "Diaria",
        "Semanal",
        "Mensual",
        "Semestral",
        "Primer día hábil del mes",
        "Último día hábil del mes",
    ]

    unidades_base = [
        "AM Consultora",
        "Comunidad",
        "BRC Trading",
        "Universidad",
        "Personal",
    ]

    colores_unidad = {
        "AM Consultora": "🟦",
        "Comunidad": "🟩",
        "BRC Trading": "🟧",
        "Universidad": "🟪",
        "Personal": "🟨",
    }

    usuarios_equipo = usuarios_equipo_disponibles()
    responsables = ["Sin asignar"] + usuarios_equipo

    if usar_postgres():
        asegurar_columnas_tareas_postgres()

    tareas_full = normalizar_tareas_internas(
        cargar_tareas_internas()
    )
    internas_propias = (
        {str(row["id"]) for row in tareas_full.to_dict("records") if owns_team_internal_task(row, username)}
        if modo == "equipo" and role == "equipo" else set()
    )
    tareas_full["_categoria_visual"] = [
        categoria_visual_tarea(categoria, titulo)
        for categoria, titulo in zip(
            tareas_full["categoria"].fillna(""),
            tareas_full["tarea"].fillna(""),
        )
    ]

    if "unidad" not in tareas_full.columns:
        tareas_full["unidad"] = ""

    tareas_full["unidad"] = (
        tareas_full["unidad"]
        .fillna("")
        .astype(str)
        .str.strip()
    )

    tareas_full["cliente"] = (
        tareas_full["cliente"]
        .fillna("")
        .astype(str)
        .str.strip()
    )

    tareas_full["proyecto"] = (
        tareas_full["proyecto"]
        .fillna("")
        .astype(str)
        .str.strip()
    )

    # Compatibilidad con tareas anteriores.
    tareas_full.loc[
        tareas_full["unidad"].eq("")
        & tareas_full["cliente"].ne(""),
        "unidad",
    ] = "AM Consultora"

    tareas_full.loc[
        tareas_full["unidad"].eq("")
        & tareas_full["proyecto"].eq("Comunidad"),
        "unidad",
    ] = "Comunidad"

    tareas_full.loc[
        tareas_full["unidad"].eq("")
        & tareas_full["proyecto"].eq("BRC Trading"),
        "unidad",
    ] = "BRC Trading"

    tareas_full.loc[
        tareas_full["unidad"].eq(""),
        "unidad",
    ] = "AM Consultora"

    # --------------------------------------------------------
    # Clientes disponibles
    # --------------------------------------------------------

    clientes_df = load_clientes()

    if (
        clientes_df is None
        or clientes_df.empty
        or "cliente" not in clientes_df.columns
    ):
        todos_clientes = []
    else:
        todos_clientes = sorted(
            clientes_df["cliente"]
            .dropna()
            .astype(str)
            .str.strip()
            .loc[lambda serie: serie.ne("")]
            .unique()
            .tolist()
        )

    if modo == "equipo":
        clientes_permitidos = clientes_visibles_para_usuario()
    else:
        clientes_permitidos = todos_clientes

    # --------------------------------------------------------
    # Visibilidad de tareas para equipo
    # --------------------------------------------------------

    if modo == "equipo":
        responsable_normalizado = (
            tareas_full["responsable_am"]
            .fillna("")
            .astype(str)
            .str.strip()
        )

        cliente_normalizado = (
            tareas_full["cliente"]
            .fillna("")
            .astype(str)
            .str.strip()
        )

        tareas_vista_base = tareas_full[
            responsable_normalizado.eq(str(username))
            | tareas_full["id"].astype(str).isin(internas_propias)
            |
            (
                cliente_normalizado.isin(
                    set(clientes_permitidos)
                )
                & responsable_normalizado.isin(
                    ["", "Sin asignar"]
                )
            )
        ].copy()
    else:
        tareas_vista_base = tareas_full.copy()

    unidades_existentes = sorted(
        tareas_full["unidad"]
        .dropna()
        .astype(str)
        .str.strip()
        .loc[lambda serie: serie.ne("")]
        .unique()
        .tolist()
    )

    unidades_opciones = []

    for unidad in unidades_base + unidades_existentes:
        if unidad and unidad not in unidades_opciones:
            unidades_opciones.append(unidad)

    proyectos_opciones = sorted(
        tareas_full["proyecto"]
        .dropna()
        .astype(str)
        .str.strip()
        .loc[lambda serie: serie.ne("") & serie.ne("Sin proyecto")]
        .unique()
        .tolist()
    )

    puede_eliminar_tareas = (
        modo == "admin"
        or role in [
            "admin_general",
            "admin",
            "equipo",
        ]
    )

    def eliminar_tarea(tarea_id):
        if usar_postgres():
            try:
                eliminar_postgres_por_id("tareas", tarea_id)
                eliminar_adjuntos_de_tarea(tarea_id)
                return True, ""
            except ValueError as exc:
                return False, str(exc)

        tareas_actualizadas = read_csv(
            TAREAS_PATH,
            [],
        )

        if (
            tareas_actualizadas is None
            or tareas_actualizadas.empty
            or "id" not in tareas_actualizadas.columns
        ):
            return False, "No se encontró la tarea."

        mask = (
            tareas_actualizadas["id"]
            .astype(str)
            .eq(str(tarea_id))
        )

        if not mask.any():
            return False, "No se encontró la tarea."

        save_csv(
            tareas_actualizadas.loc[~mask].copy(),
            TAREAS_PATH,
        )
        eliminar_adjuntos_de_tarea(tarea_id)

        return True, ""

    def configurar_archivos_tarea(tarea_id, habilitar):
        valor = "Sí" if habilitar else "No"
        if usar_postgres():
            actualizar_postgres_por_id(
                "tareas",
                str(tarea_id),
                {"archivos_habilitados": valor},
            )
            return

        tareas_actualizadas = normalizar_tareas_internas(
            cargar_tareas_internas()
        )
        mask = tareas_actualizadas["id"].astype(str).eq(str(tarea_id))
        if not mask.any():
            raise ValueError("No se encontró la tarea.")
        tareas_actualizadas.loc[mask, "archivos_habilitados"] = valor
        save_csv(tareas_actualizadas, TAREAS_PATH)

    def duplicar_tarea(row_tarea):
        tarea_origen_id = str(row_tarea.get("id", "")).strip()
        if not tarea_origen_id:
            return False, "No se encontró la tarea original."

        nueva_id = f"TAR-{uuid.uuid4().hex}"
        nueva_tarea = {
            columna: _normalizar_valor_postgres(
                row_tarea.get(columna, "")
            )
            for columna in columnas_tareas_internas()
        }
        nueva_tarea["id"] = nueva_id
        source_fiscal = str(row_tarea.get("id_externo") or "")
        nueva_tarea["id_externo"] = source_fiscal if source_fiscal.startswith("fiscal:v1:") else ""
        nueva_tarea = preparar_nueva_tarea_fiscal(nueva_tarea)
        nueva_tarea["fecha_carga"] = date.today().strftime("%Y-%m-%d")
        nueva_tarea["creado_por"] = nombre_usuario
        nueva_tarea["fecha_actualizacion"] = date.today().strftime(
            "%Y-%m-%d"
        )
        nueva_tarea["actualizado_por"] = nombre_usuario

        if nueva_tarea.get("recurrente") == "Sí":
            nueva_tarea["serie_id"] = f"SER-{uuid.uuid4().hex}"
            nueva_tarea["ocurrencia"] = "1"

        try:
            if usar_postgres():
                insertar_postgres_registros("tareas", [nueva_tarea])
            else:
                tareas_actualizadas = normalizar_tareas_internas(
                    cargar_tareas_internas()
                )
                save_csv(
                    pd.concat(
                        [tareas_actualizadas, pd.DataFrame([nueva_tarea])],
                        ignore_index=True,
                    ),
                    TAREAS_PATH,
                )

            cantidad_adjuntos = duplicar_adjuntos_de_tarea(
                tarea_origen_id,
                nueva_id,
                nombre_usuario,
            )
            registrar_actividad(
                "duplicar",
                "tareas",
                nueva_id,
                (
                    f"Origen: {tarea_origen_id}. "
                    f"Adjuntos copiados: {cantidad_adjuntos}"
                ),
            )
            return True, nueva_id
        except Exception as exc:
            try:
                if usar_postgres():
                    eliminar_postgres_por_id("tareas", nueva_id)
                else:
                    tareas_actualizadas = normalizar_tareas_internas(
                        cargar_tareas_internas()
                    )
                    save_csv(
                        tareas_actualizadas[
                            ~tareas_actualizadas["id"].astype(str).eq(nueva_id)
                        ].copy(),
                        TAREAS_PATH,
                    )
                eliminar_adjuntos_de_tarea(nueva_id)
            except Exception:
                LOGGER.exception(
                    "No se pudo revertir la duplicación de %s",
                    tarea_origen_id,
                )
            return False, str(exc)

    def actualizar_texto_item_checklist(
        tarea_id,
        indice_item,
        nuevo_texto,
    ):
        texto_limpio = str(nuevo_texto or "").strip()

        if not texto_limpio:
            return False, "El nombre del ítem no puede quedar vacío."

        try:
            indice_item = int(indice_item)
        except (TypeError, ValueError):
            return False, "No se pudo identificar el ítem."

        if usar_postgres():
            try:
                with get_postgres_engine().begin() as conn:
                    fila = conn.execute(
                        sql_text(
                            'SELECT "checklist" FROM "tareas" '
                            'WHERE "id" = :tarea_id FOR UPDATE'
                        ),
                        {"tarea_id": str(tarea_id)},
                    ).mappings().first()

                    if fila is None:
                        return False, "No se encontró la tarea."

                    items = parsear_checklist_tarea(
                        fila.get("checklist", "")
                    )

                    if not 0 <= indice_item < len(items):
                        return False, "No se encontró el ítem."

                    items[indice_item]["texto"] = texto_limpio

                    conn.execute(
                        sql_text(
                            'UPDATE "tareas" SET '
                            '"checklist" = :checklist, '
                            '"fecha_actualizacion" = :fecha, '
                            '"actualizado_por" = :usuario '
                            'WHERE "id" = :tarea_id'
                        ),
                        {
                            "checklist": serializar_checklist_tarea(items),
                            "fecha": date.today().strftime("%Y-%m-%d"),
                            "usuario": nombre_usuario,
                            "tarea_id": str(tarea_id),
                        },
                    )

                _limpiar_cache_postgres()
                return True, ""
            except Exception as exc:
                LOGGER.exception(
                    "No se pudo renombrar el ítem %s de la tarea %s",
                    indice_item,
                    tarea_id,
                )
                return False, str(exc)

        tareas_actualizadas = normalizar_tareas_internas(
            cargar_tareas_internas()
        )

        mask = (
            tareas_actualizadas["id"]
            .astype(str)
            .eq(str(tarea_id))
        )

        if not mask.any():
            return False, "No se encontró la tarea."

        items = parsear_checklist_tarea(
            tareas_actualizadas.loc[mask, "checklist"].iloc[0]
        )

        if not 0 <= indice_item < len(items):
            return False, "No se encontró el ítem."

        items[indice_item]["texto"] = texto_limpio
        tareas_actualizadas.loc[
            mask,
            "checklist",
        ] = serializar_checklist_tarea(items)
        tareas_actualizadas.loc[
            mask,
            "fecha_actualizacion",
        ] = date.today().strftime("%Y-%m-%d")
        tareas_actualizadas.loc[
            mask,
            "actualizado_por",
        ] = nombre_usuario
        save_csv(tareas_actualizadas, TAREAS_PATH)

        return True, ""

    def agregar_item_checklist(tarea_id, texto_item):
        texto_limpio = str(texto_item or "").strip()
        if not texto_limpio:
            return False, "Escribí el nombre del ítem."

        if usar_postgres():
            try:
                with get_postgres_engine().begin() as conn:
                    fila = conn.execute(
                        sql_text(
                            'SELECT "checklist" FROM "tareas" '
                            'WHERE "id" = :tarea_id FOR UPDATE'
                        ),
                        {"tarea_id": str(tarea_id)},
                    ).mappings().first()
                    if fila is None:
                        return False, "No se encontró la tarea."
                    items = parsear_checklist_tarea(
                        fila.get("checklist", "")
                    )
                    items.append({"texto": texto_limpio, "hecho": False})
                    conn.execute(
                        sql_text(
                            'UPDATE "tareas" SET "checklist" = :checklist, '
                            '"avance" = :avance, '
                            '"fecha_actualizacion" = :fecha, '
                            '"actualizado_por" = :usuario '
                            'WHERE "id" = :tarea_id'
                        ),
                        {
                            "checklist": serializar_checklist_tarea(items),
                            "avance": avance_checklist_tarea(items),
                            "fecha": date.today().strftime("%Y-%m-%d"),
                            "usuario": nombre_usuario,
                            "tarea_id": str(tarea_id),
                        },
                    )
                _limpiar_cache_postgres()
                return True, ""
            except Exception as exc:
                LOGGER.exception(
                    "No se pudo agregar un ítem a la tarea %s",
                    tarea_id,
                )
                return False, str(exc)

        tareas_actualizadas = normalizar_tareas_internas(
            cargar_tareas_internas()
        )
        mask = tareas_actualizadas["id"].astype(str).eq(str(tarea_id))
        if not mask.any():
            return False, "No se encontró la tarea."
        items = parsear_checklist_tarea(
            tareas_actualizadas.loc[mask, "checklist"].iloc[0]
        )
        items.append({"texto": texto_limpio, "hecho": False})
        tareas_actualizadas.loc[mask, "checklist"] = (
            serializar_checklist_tarea(items)
        )
        tareas_actualizadas.loc[mask, "avance"] = avance_checklist_tarea(
            items
        )
        tareas_actualizadas.loc[mask, "fecha_actualizacion"] = (
            date.today().strftime("%Y-%m-%d")
        )
        tareas_actualizadas.loc[mask, "actualizado_por"] = nombre_usuario
        save_csv(tareas_actualizadas, TAREAS_PATH)
        return True, ""

    def eliminar_item_checklist(
        tarea_id,
        indice_item,
    ):
        try:
            indice_item = int(indice_item)
        except (TypeError, ValueError):
            return False, "No se pudo identificar el ítem."

        if usar_postgres():
            try:
                with get_postgres_engine().begin() as conn:
                    fila = conn.execute(
                        sql_text(
                            'SELECT "checklist" FROM "tareas" '
                            'WHERE "id" = :tarea_id FOR UPDATE'
                        ),
                        {"tarea_id": str(tarea_id)},
                    ).mappings().first()

                    if fila is None:
                        return False, "No se encontró la tarea."

                    items = parsear_checklist_tarea(
                        fila.get("checklist", "")
                    )

                    if not 0 <= indice_item < len(items):
                        return False, "No se encontró el ítem."

                    items.pop(indice_item)
                    avance = avance_checklist_tarea(items)

                    conn.execute(
                        sql_text(
                            'UPDATE "tareas" SET '
                            '"checklist" = :checklist, '
                            '"avance" = :avance, '
                            '"fecha_actualizacion" = :fecha, '
                            '"actualizado_por" = :usuario '
                            'WHERE "id" = :tarea_id'
                        ),
                        {
                            "checklist": serializar_checklist_tarea(items),
                            "avance": avance,
                            "fecha": date.today().strftime("%Y-%m-%d"),
                            "usuario": nombre_usuario,
                            "tarea_id": str(tarea_id),
                        },
                    )

                _limpiar_cache_postgres()
                return True, ""
            except Exception as exc:
                LOGGER.exception(
                    "No se pudo eliminar el ítem %s de la tarea %s",
                    indice_item,
                    tarea_id,
                )
                return False, str(exc)

        tareas_actualizadas = normalizar_tareas_internas(
            cargar_tareas_internas()
        )

        mask = (
            tareas_actualizadas["id"]
            .astype(str)
            .eq(str(tarea_id))
        )

        if not mask.any():
            return False, "No se encontró la tarea."

        items = parsear_checklist_tarea(
            tareas_actualizadas.loc[mask, "checklist"].iloc[0]
        )

        if not 0 <= indice_item < len(items):
            return False, "No se encontró el ítem."

        items.pop(indice_item)
        tareas_actualizadas.loc[
            mask,
            "checklist",
        ] = serializar_checklist_tarea(items)
        tareas_actualizadas.loc[
            mask,
            "avance",
        ] = avance_checklist_tarea(items)
        tareas_actualizadas.loc[
            mask,
            "fecha_actualizacion",
        ] = date.today().strftime("%Y-%m-%d")
        tareas_actualizadas.loc[
            mask,
            "actualizado_por",
        ] = nombre_usuario
        save_csv(tareas_actualizadas, TAREAS_PATH)

        return True, ""

    # ========================================================
    # Helper: cambio rápido de estado
    # ========================================================

    def actualizar_estado_rapido_tarea(
        row_tarea,
        nuevo_estado,
    ):
        tarea_id_rapido = str(
            row_tarea.get("id", "")
        )

        if usar_postgres():
            try:
                actualizar_estado_tarea_postgres(
                    get_postgres_engine(),
                    tarea_id_rapido,
                    nuevo_estado,
                    nombre_usuario,
                )
                _limpiar_cache_postgres()
                return True, ""
            except Exception as exc:
                return False, str(exc)

        tareas_actualizadas = normalizar_tareas_internas(
            cargar_tareas_internas()
        )

        if "unidad" not in tareas_actualizadas.columns:
            tareas_actualizadas["unidad"] = ""

        mask = (
            tareas_actualizadas["id"]
            .astype(str)
            == tarea_id_rapido
        )

        if not mask.any():
            return False, "No se encontró la tarea."

        estado_anterior = str(
            tareas_actualizadas
            .loc[mask, "estado"]
            .iloc[0]
        )

        row_tarea = tareas_actualizadas.loc[mask].iloc[0].to_dict()
        if nuevo_estado == 'Finalizada' and estado_anterior != 'Finalizada':
            try:
                validate_completion(row_tarea)
            except ValueError as exc:
                return False, str(exc)
        if nuevo_estado == 'Finalizada' and estado_anterior != 'Finalizada' and pending_label(row_tarea):
            return False, 'Vencimiento fiscal pendiente: completar datos y calendario antes de finalizar.'

        tareas_actualizadas.loc[
            mask, "estado"
        ] = nuevo_estado

        tareas_actualizadas.loc[
            mask, "fecha_actualizacion"
        ] = date.today().strftime("%Y-%m-%d")

        tareas_actualizadas.loc[
            mask, "actualizado_por"
        ] = nombre_usuario

        recurrente_rapido = str(
            row_tarea.get("recurrente", "No")
        )

        debe_generar = (
            recurrente_rapido == "Sí"
            and nuevo_estado == "Finalizada"
            and estado_anterior != "Finalizada"
        )

        if debe_generar:
            serie_id_rapido = str(row_tarea.get("serie_id", "") or "") or f"SER-{tarea_id_rapido}"

            try:
                ocurrencia_actual = int(
                    row_tarea.get("ocurrencia", 1) or 1
                )
            except (TypeError, ValueError):
                ocurrencia_actual = 1

            proxima_ocurrencia = ocurrencia_actual + 1
            ya_existe = False

            if serie_id_rapido:
                ocurrencias = pd.to_numeric(
                    tareas_actualizadas["ocurrencia"],
                    errors="coerce",
                ).fillna(1).astype(int)

                ya_existe = (
                    (
                        tareas_actualizadas["serie_id"]
                        .astype(str)
                        == serie_id_rapido
                    )
                    & (
                        ocurrencias
                        == proxima_ocurrencia
                    )
                ).any()

            if not ya_existe:
                try:
                    nueva_ocurrencia = construir_siguiente_ocurrencia(
                        dict(row_tarea), nombre_usuario,
                    )
                except RecurrenceDateError as exc:
                    return False, str(exc)

                tareas_actualizadas = pd.concat(
                    [
                        tareas_actualizadas,
                        pd.DataFrame(
                            [nueva_ocurrencia]
                        ),
                    ],
                    ignore_index=True,
                )

        save_csv(
            tareas_actualizadas,
            TAREAS_PATH,
        )

        return True, ""

    # ========================================================
    # Captura rápida / Bandeja de entrada
    # ========================================================

    with st.container(border=True):
        st.markdown("### 📥 " + ui("Captura rápida"))

        mensaje_captura = st.session_state.pop(
            "mensaje_captura_rapida",
            "",
        )

        if mensaje_captura:
            st.success(mensaje_captura)
        st.caption(
            "Anotá o pegá un pendiente. Después podés abrir "
            "la tarjeta para clasificarlo."
        )

        clave_captura = (
            f"captura_rapida_tareas_{modo}_{cliente_fijo}"
        )

        clave_limpiar_captura = (
            f"limpiar_{clave_captura}"
        )

        if st.session_state.pop(
            clave_limpiar_captura,
            False,
        ):
            st.session_state[clave_captura] = ""

        captura_rapida = st.text_area(
            ui("¿Qué tenés pendiente?"),
            placeholder=(
                "Ejemplo: revisar el presupuesto de pauta de Ritual"
            ),
            height=90,
            key=clave_captura,
            label_visibility="collapsed",
        )

        captura_opciones, captura_boton = st.columns(
            [2, 1],
            vertical_alignment="bottom",
        )

        with captura_opciones:
            una_por_linea = st.checkbox(
                ui("Crear una tarjeta por cada línea"),
                value=False,
                key=f"captura_por_linea_{modo}_{cliente_fijo}",
            )

        with captura_boton:
            crear_captura = st.button(
                ui("Crear tarjeta"),
                type="primary",
                use_container_width=True,
                key=f"crear_captura_{modo}_{cliente_fijo}",
            )

        if crear_captura:
            texto_captura = captura_rapida.strip()

            if not texto_captura:
                st.warning(
                    "Escribí un pendiente antes de crear la tarjeta."
                )
            else:
                if una_por_linea:
                    pendientes = [
                        linea.strip()
                        for linea in texto_captura.splitlines()
                        if linea.strip()
                    ]
                else:
                    pendientes = [texto_captura]

                nuevas_tareas = []
                ahora_base = pd.Timestamp.now()

                for indice, pendiente in enumerate(pendientes):
                    ahora_id = (
                        ahora_base
                        + pd.Timedelta(
                            microseconds=indice
                        )
                    ).strftime("%Y%m%d%H%M%S%f")

                    if una_por_linea:
                        titulo_captura = pendiente
                        descripcion_captura = ""
                    else:
                        lineas_captura = [
                            linea.strip()
                            for linea in pendiente.splitlines()
                            if linea.strip()
                        ]

                        titulo_captura = (
                            lineas_captura[0]
                            if lineas_captura
                            else pendiente
                        )

                        descripcion_captura = (
                            pendiente
                            if len(lineas_captura) > 1
                            else ""
                        )

                    nuevas_tareas.append({
                        "id": f"TAR-{ahora_id}",
                        "unidad": "AM Consultora",
                        "proyecto": "AM Consultora",
                        "cliente": "",
                        "tarea": titulo_captura[:250],
                        "descripcion": descripcion_captura,
                        "responsable_am": "Sin asignar",
                        "prioridad": "Media",
                        "estado": "Pendiente",
                        "fecha_limite": "",
                        "checklist": "[]",
                        "avance": 0,
                        "recurrente": "No",
                        "frecuencia": "",
                        "intervalo": 1,
                        "serie_id": "",
                        "ocurrencia": 1,
                        "comentarios": "",
                        "origen": "Captura rápida",
                        "id_externo": "",
                        "categoria": "Bandeja de entrada",
                        "fecha_carga": (
                            date.today().strftime("%Y-%m-%d")
                        ),
                        "creado_por": nombre_usuario,
                        "fecha_actualizacion": (
                            date.today().strftime("%Y-%m-%d")
                        ),
                        "actualizado_por": nombre_usuario,
                    })

                if usar_postgres():
                    insertar_postgres_registros(
                        "tareas",
                        nuevas_tareas,
                    )
                else:
                    tareas_actualizadas = pd.concat(
                        [
                            tareas_full,
                            pd.DataFrame(nuevas_tareas),
                        ],
                        ignore_index=True,
                    )
                    save_csv(
                        tareas_actualizadas,
                        TAREAS_PATH,
                    )

                cantidad = len(nuevas_tareas)

                st.session_state[
                    clave_limpiar_captura
                ] = True

                st.session_state[
                    "mensaje_captura_rapida"
                ] = (
                    "✅ TARJETA CREADA"
                    if cantidad == 1
                    else f"✅ {cantidad} TARJETAS CREADAS"
                )

                st.success(
                    (
                        "Tarjeta creada en la Bandeja de entrada."
                        if cantidad == 1
                        else (
                            f"{cantidad} tarjetas creadas en "
                            "la Bandeja de entrada."
                        )
                    )
                )

                st.rerun()

    # ========================================================
    # Alta de tarea
    # ========================================================

    if role in ("admin", "admin_general") and modo == "admin":
        render_crear_tarea_creativa()
    if role == "admin_general" and modo == "admin":
        audit_client = os.getenv("AM_HUB_INTERNAL_REVIEW_CLIENT", "").strip()
        if audit_client and usar_postgres() and audit_client in clientes_visibles_para_usuario():
            with st.expander("Diagnóstico de vínculos editoriales (solo lectura)", expanded=False):
                if st.toggle("Inspeccionar referencias exactas", key="editorial_link_audit_toggle"):
                    from am_hub_editorial_link_audit import _allowed
                    from am_hub_editorial_link_audit_ui import render as render_link_audit
                    audit_repo = editorial_repo(audit_client)
                    if _allowed(audit_repo, role, username):
                        render_link_audit(st, audit_repo, cargar_tareas_internas(audit_client).to_dict("records"))

    with st.expander(
        "Crear nueva tarea",
        expanded=False,
    ):
        with st.form(
            f"form_nueva_tarea_{modo}_{cliente_fijo or 'general'}"
        ):
            col_1, col_2 = st.columns([1.5, 1])

            with col_1:
                unidad_sel = st.selectbox(
                    ui("Unidad"),
                    unidades_opciones
                    + ["Agregar nueva unidad"],
                    key=(
                        f"nueva_tarea_unidad_"
                        f"{modo}_{cliente_fijo}"
                    ),
                )

                if unidad_sel == "Agregar nueva unidad":
                    unidad_nueva = st.text_input(
                        "Nombre de la nueva unidad",
                        placeholder="Ejemplo: Nuevo proyecto",
                    )
                else:
                    unidad_nueva = ""

                unidad_provisoria = (
                    unidad_nueva.strip()
                    if unidad_sel == "Agregar nueva unidad"
                    else unidad_sel
                )

                if unidad_provisoria == "AM Consultora":
                    opciones_cliente = (
                        ["Sin cliente"]
                        + clientes_permitidos
                    )

                    cliente_elegido = st.selectbox(
                        "Cliente — opcional",
                        opciones_cliente,
                        index=(
                            opciones_cliente.index(cliente_fijo)
                            if cliente_fijo
                            in opciones_cliente
                            else 0
                        ),
                    )

                    cliente_sel = (
                        ""
                        if cliente_elegido == "Sin cliente"
                        else cliente_elegido
                    )
                else:
                    cliente_sel = ""
                    st.caption(
                        "Las unidades distintas de AM Consultora "
                        "no requieren cliente."
                    )

                tarea_txt = st.text_input(
                    "Tarea",
                    placeholder="Ejemplo: preparar reporte mensual",
                )

                descripcion = st.text_area(
                    "Descripción",
                    placeholder=(
                        "Contexto, indicaciones, links "
                        "y entregables esperados."
                    ),
                    height=110,
                )

                checklist_txt = st.text_area(
                    "Checklist",
                    placeholder="Un paso por línea",
                    height=110,
                )

                catalogo_categorias = opciones_categorias_tareas(
                    tareas_vista_base["_categoria_visual"].fillna("").tolist()
                )
                categoria_elegida = st.selectbox(
                    "Categoría — opcional",
                    ["Sin categoría"] + catalogo_categorias + ["Crear nueva categoría"],
                    help="Elegí una existente o creá una nueva. Luego podrás filtrarla en el tablero.",
                )
                categoria_nueva = st.text_input(
                    "Nombre de nueva categoría",
                    placeholder="Sólo si elegiste Crear nueva categoría",
                    max_chars=80,
                )

            with col_2:
                responsable_sel = st.selectbox(
                    ui("Responsable"),
                    responsables,
                )

                prioridad_sel = st.selectbox(
                    ui("Prioridad"),
                    prioridades,
                    index=1,
                    format_func=ui,
                )

                fecha_limite = st.date_input(
                    "Fecha límite",
                    value=date.today(),
                )

                estado_sel = st.selectbox(
                    "Estado inicial",
                    estados_kanban,
                )

                es_recurrente = st.checkbox(
                    ui("Tarea recurrente"),
                    value=False,
                )

                # Los widgets de un form se envían juntos: no pueden depender
                # del valor recién marcado de otro widget para aparecer.
                frecuencia_sel = st.selectbox(
                    ui("Frecuencia"),
                    frecuencias,
                    index=None,
                    placeholder="Elegí la frecuencia si la tarea es recurrente",
                    format_func=ui,
                )
                intervalo_sel = st.number_input(
                    ui("Repetir cada"),
                    min_value=1,
                    value=1,
                    step=1,
                    help=(
                        "Cantidad de días, semanas, meses o semestres según "
                        "la frecuencia elegida."
                    ),
                )
                st.caption(
                    "Sólo se aplica si marcás Tarea recurrente. "
                    "Ejemplos: cada 15 días, cada 2 semanas, cada 3 meses "
                    "(trimestral) o cada 12 meses (anual). "
                    "Los días hábiles de esta opción excluyen sábados y domingos; "
                    "no contemplan feriados."
                )

            crear = st.form_submit_button(
                ui("Crear tarea"),
                use_container_width=True,
            )

            if crear:
                try:
                    categoria_txt = resolver_categoria_tarea(
                        categoria_elegida, categoria_nueva, catalogo_categorias
                    )
                    error_categoria = ""
                except ValueError as exc:
                    categoria_txt = ""
                    error_categoria = str(exc)
                unidad_final = (
                    unidad_nueva.strip()
                    if unidad_sel == "Agregar nueva unidad"
                    else unidad_sel
                )

                if error_categoria:
                    st.error(error_categoria)
                elif not unidad_final:
                    st.error(
                        "Ingresá el nombre de la nueva unidad."
                    )
                elif not tarea_txt.strip():
                    st.error(
                        "La tarea no puede estar vacía."
                    )
                elif es_recurrente and not frecuencia_sel:
                    st.error("Elegí una frecuencia para la tarea recurrente.")
                else:
                    ahora_id = pd.Timestamp.now().strftime(
                        "%Y%m%d%H%M%S%f"
                    )

                    checklist_items = (
                        checklist_tarea_desde_texto(
                            checklist_txt
                        )
                    )

                    nueva = {
                        "id": f"TAR-{ahora_id}",
                        "unidad": unidad_final,
                        "proyecto": unidad_final,
                        "cliente": cliente_sel,
                        "tarea": tarea_txt.strip(),
                        "descripcion": descripcion.strip(),
                        "responsable_am": responsable_sel,
                        "prioridad": prioridad_sel,
                        "estado": estado_sel,
                        "fecha_limite": (
                            fecha_limite.strftime("%Y-%m-%d")
                        ),
                        "checklist": (
                            serializar_checklist_tarea(
                                checklist_items
                            )
                        ),
                        "avance": (
                            avance_checklist_tarea(
                                checklist_items
                            )
                        ),
                        "recurrente": (
                            "Sí"
                            if es_recurrente
                            else "No"
                        ),
                        "frecuencia": frecuencia_sel if es_recurrente else "",
                        "intervalo": int(intervalo_sel) if es_recurrente else 1,
                        "serie_id": (
                            f"SER-{ahora_id}"
                            if es_recurrente
                            else ""
                        ),
                        "ocurrencia": 1,
                        "comentarios": "",
                        "origen": "AM Hub",
                        "id_externo": "",
                        "categoria": categoria_txt.strip(),
                        "fecha_carga": (
                            date.today().strftime("%Y-%m-%d")
                        ),
                        "creado_por": nombre_usuario,
                        "fecha_actualizacion": (
                            date.today().strftime("%Y-%m-%d")
                        ),
                        "actualizado_por": nombre_usuario,
                    }

                    perfiles_fiscales = []
                    if usar_postgres() and nueva.get('cliente') and nueva.get('recurrente') == 'Sí':
                        perfiles_fiscales = leer_postgres_cliente(
                            'fiscal_clientes', ['cliente', 'cuit', 'iibb_regimen', 'iibb_jurisdiccion'], nueva['cliente'],
                        ).to_dict('records')
                    nueva = preparar_nueva_tarea_fiscal(nueva, perfiles_fiscales)
                    if usar_postgres():
                        insertar_postgres_registros(
                            "tareas",
                            [nueva],
                        )
                    else:
                        actualizado = pd.concat(
                            [
                                tareas_full,
                                pd.DataFrame([nueva]),
                            ],
                            ignore_index=True,
                        )
                        save_csv(
                            actualizado,
                            TAREAS_PATH,
                        )

                    st.success(
                        "Tarea creada correctamente."
                    )
                    st.rerun()

    # ========================================================
    # Filtros
    # ========================================================

    st.markdown("### " + ("Board" if current_language() == "en" else "Tablero"))

    destino_portal = st.session_state.pop("portal_tareas_filtro_destino", None) if modo == "equipo" else None
    if destino_portal == "":
        configurar_destino_tarea_propia_sin_cliente(
            st.session_state, role, cliente_fijo, internas_propias, tareas_vista_base,
        )

    busqueda_tareas = st.text_input(
        "🔎 " + ui("Buscar tarjetas"),
        placeholder="Title, description, client, owner..." if current_language() == "en" else "Título, descripción, cliente, responsable...",
        key=f"busqueda_tareas_visible_{modo}_{cliente_fijo}",
    )

    # Los multiselect vacíos equivalen a mostrar todos.
    f1, f2, f3, f4 = st.columns(4)

    with f1:
        estados_filtro = st.multiselect(
            ui("Estado"),
            [
                "Activas",
                "A priorizar",
                "Pendiente",
                "En curso",
                "En revisión",
                "Pausada",
                "Finalizada",
            ],
            default=["Activas"],
            format_func=ui,
            key=f"filtro_estado_tareas_multi_{modo}",
        )

    with f2:
        categorias_disponibles = opciones_categorias_tareas(
            valor
            for valor in tareas_vista_base["_categoria_visual"]
            .fillna("")
            .astype(str)
            .str.strip()
            .unique()
            .tolist()
            if valor
        )
        categorias_filtro = st.multiselect(
            "Impuesto / categoría",
            categorias_disponibles,
            default=[],
            key=f"filtro_categoria_tareas_multi_{modo}",
            help="Filtrá IVA, Ingresos Brutos, SUELDOS, BOLETAS SINDICALES o tus propias categorías.",
        )

    with f3:
        unidades_filtro = st.multiselect(
            ui("Unidad"),
            unidades_opciones,
            default=[],
            key=f"filtro_unidad_tareas_multi_{modo}",
        )

    base_para_clientes = tareas_vista_base.copy()

    if unidades_filtro:
        base_para_clientes = base_para_clientes[
            base_para_clientes["unidad"]
            .astype(str)
            .isin(unidades_filtro)
        ].copy()

    clientes_en_tareas = sorted(
        [
            valor
            for valor in base_para_clientes["cliente"]
            .dropna()
            .astype(str)
            .str.strip()
            .unique()
            .tolist()
            if valor
        ]
    )

    if modo == "equipo" and destino_portal == cliente_fijo:
        if cliente_fijo in clientes_permitidos and cliente_fijo in clientes_en_tareas:
            st.session_state["filtro_cliente_tareas_multi_equipo"] = [cliente_fijo]

    with f4:
        clientes_filtro = st.multiselect(
            ui("Cliente"),
            ["Sin cliente"] + clientes_en_tareas,
            default=[],
            format_func=ui,
            key=f"filtro_cliente_tareas_multi_{modo}",
        )

    f4, f5, f6 = st.columns(3)

    responsables_disponibles = sorted(
        tareas_vista_base["responsable_am"]
        .dropna()
        .astype(str)
        .replace("", "Sin asignar")
        .unique()
        .tolist()
    )

    with f4:
        responsables_filtro = st.multiselect(
            ui("Responsable"),
            responsables_disponibles,
            default=[],
            format_func=ui,
            key=f"filtro_responsable_tareas_multi_{modo}",
        )

    with f5:
        prioridades_filtro = st.multiselect(
            ui("Prioridad"),
            prioridades,
            default=[],
            format_func=ui,
            key=f"filtro_prioridad_tareas_multi_{modo}",
        )

    with f6:
        recurrencias_filtro = st.multiselect(
            "Recurrencia",
            [
                "Recurrentes",
                "No recurrentes",
            ],
            default=[],
            key=f"filtro_recurrencia_tareas_multi_{modo}",
        )

    tareas_vista = tareas_vista_base.copy()

    tareas_vista = buscar_dataframe(
        tareas_vista,
        busqueda_tareas,
        [
            "tarea",
            "descripcion",
            "cliente",
            "unidad",
            "proyecto",
            "responsable_am",
            "prioridad",
            "estado",
            "categoria",
            "_categoria_visual",
            "comentarios",
            "origen",
        ],
    )

    # --------------------------------------------------------
    # Estado
    # --------------------------------------------------------

    estado_serie = (
        tareas_vista["estado"]
        .fillna("")
        .astype(str)
        .str.strip()
    )

    if estados_filtro:
        mascara_estado = pd.Series(False, index=tareas_vista.index)
        if "Activas" in estados_filtro:
            mascara_estado |= estado_serie.ne("Finalizada")

        estados_concretos = [
            valor for valor in estados_filtro if valor != "Activas"
        ]
        if estados_concretos:
            mascara_estado |= estado_serie.isin(estados_concretos)

        tareas_vista = tareas_vista[mascara_estado].copy()
    else:
        # Las finalizadas sólo se muestran con selección explícita.
        tareas_vista = tareas_vista[estado_serie.ne("Finalizada")].copy()

    # --------------------------------------------------------
    # Impuesto / categoría
    # --------------------------------------------------------

    if categorias_filtro:
        tareas_vista = tareas_vista[
            tareas_vista["_categoria_visual"]
            .fillna("")
            .astype(str)
            .isin(categorias_filtro)
        ].copy()

    # --------------------------------------------------------
    # Unidad
    # --------------------------------------------------------

    if unidades_filtro:
        tareas_vista = tareas_vista[
            tareas_vista["unidad"]
            .fillna("")
            .astype(str)
            .isin(unidades_filtro)
        ].copy()

    # --------------------------------------------------------
    # Cliente
    # --------------------------------------------------------

    if clientes_filtro:
        cliente_serie = (
            tareas_vista["cliente"]
            .fillna("")
            .astype(str)
            .str.strip()
        )

        mascara_cliente = pd.Series(
            False,
            index=tareas_vista.index,
        )

        if "Sin cliente" in clientes_filtro:
            mascara_cliente |= cliente_serie.eq("")

        clientes_concretos = [
            valor
            for valor in clientes_filtro
            if valor != "Sin cliente"
        ]

        if clientes_concretos:
            mascara_cliente |= cliente_serie.isin(
                clientes_concretos
            )

        tareas_vista = tareas_vista[
            mascara_cliente
        ].copy()

    # --------------------------------------------------------
    # Responsable
    # --------------------------------------------------------

    if responsables_filtro:
        tareas_vista = tareas_vista[
            tareas_vista["responsable_am"]
            .fillna("")
            .astype(str)
            .str.strip()
            .replace("", "Sin asignar")
            .isin(responsables_filtro)
        ].copy()

    # --------------------------------------------------------
    # Prioridad
    # --------------------------------------------------------

    if prioridades_filtro:
        tareas_vista = tareas_vista[
            tareas_vista["prioridad"]
            .fillna("")
            .astype(str)
            .str.strip()
            .isin(prioridades_filtro)
        ].copy()

    # --------------------------------------------------------
    # Recurrencia
    # --------------------------------------------------------

    if recurrencias_filtro:
        recurrente_serie = (
            tareas_vista["recurrente"]
            .fillna("")
            .astype(str)
            .str.strip()
        )

        mascara_recurrencia = pd.Series(
            False,
            index=tareas_vista.index,
        )

        if "Recurrentes" in recurrencias_filtro:
            mascara_recurrencia |= (
                recurrente_serie == "Sí"
            )

        if "No recurrentes" in recurrencias_filtro:
            mascara_recurrencia |= (
                recurrente_serie != "Sí"
            )

        tareas_vista = tareas_vista[
            mascara_recurrencia
        ].copy()

    if tareas_vista.empty:
        st.info(
            "No hay tareas para los filtros seleccionados."
        )
        return

    # ========================================================
    # Organización de columnas
    # ========================================================

    criterio_columnas = st.radio(
        ui("Organizar tarjetas por"),
        [
            "Estado",
            "Fecha de vencimiento",
            "Impuesto / categoría",
            "Unidad",
            "Cliente",
        ],
        index=1,
        format_func=ui,
        horizontal=True,
        key=f"criterio_tareas_{modo}",
    )

    controles_tablero_1, controles_tablero_2 = st.columns(
        [1, 2]
    )

    with controles_tablero_1:
        limite_por_columna = st.selectbox(
            "Tarjetas visibles por columna",
            [5, 10, 20, 50],
            index=1,
            key=f"limite_tareas_columna_{modo}",
            help=(
                "Reduce el tiempo de carga. Los filtros y conteos "
                "siguen considerando todas las tareas."
            ),
        )

    with controles_tablero_2:
        st.caption(
            f"{len(tareas_vista)} tarea(s) coinciden con los filtros. "
            "Se muestran primero las más prioritarias y próximas."
        )

    def grupo_vencimiento(valor):
        fecha = pd.to_datetime(
            str(valor or "").strip(),
            errors="coerce",
        )

        if pd.isna(fecha):
            return "Sin fecha"

        hoy = date.today()
        fecha_tarea = fecha.date()

        if fecha_tarea < hoy:
            return "Vencidas"

        if fecha_tarea == hoy:
            return "Vencen hoy"

        return "Futuras"

    def texto_vencimiento(valor):
        fecha = pd.to_datetime(
            str(valor or "").strip(),
            errors="coerce",
        )

        if pd.isna(fecha):
            return "⚪ " + ui("Sin fecha")

        hoy = date.today()
        fecha_tarea = fecha.date()
        fecha_txt = fecha.strftime("%d/%m")

        if fecha_tarea < hoy:
            return f"🔴 {'Overdue' if current_language() == 'en' else 'Vencida'} · {fecha_txt}"

        if fecha_tarea == hoy:
            return f"🟠 {'Today' if current_language() == 'en' else 'Hoy'} · {fecha_txt}"

        return f"📅 {fecha_txt}"

    def reordenar_tarea_en_dataframe(
        dataframe,
        tarea_id,
        posicion,
    ):
        """Inserta la tarea en su columna y normaliza solo esa columna."""
        vista_orden = dataframe.copy()
        mask_tarea = vista_orden["id"].astype(str).eq(str(tarea_id))
        if not mask_tarea.any():
            return vista_orden, []

        fila_tarea = vista_orden.loc[mask_tarea].iloc[0]

        if criterio_columnas == "Estado":
            grupo_destino = str(fila_tarea.get("estado", ""))
            mask_grupo = vista_orden["estado"].astype(str).eq(grupo_destino)
        elif criterio_columnas == "Fecha de vencimiento":
            grupo_destino = grupo_vencimiento(fila_tarea.get("fecha_limite", ""))
            mask_grupo = vista_orden["fecha_limite"].apply(
                grupo_vencimiento
            ).eq(grupo_destino)
        elif criterio_columnas == "Impuesto / categoría":
            grupo_destino = str(fila_tarea.get("_categoria_visual", "")).strip()
            mask_grupo = vista_orden["_categoria_visual"].astype(str).eq(
                grupo_destino
            )
        elif criterio_columnas == "Unidad":
            grupo_destino = str(fila_tarea.get("unidad", "AM Consultora"))
            mask_grupo = vista_orden["unidad"].astype(str).eq(grupo_destino)
        else:
            grupo_destino = str(fila_tarea.get("cliente", "")).strip()
            clientes_grupo = (
                vista_orden["cliente"].fillna("").astype(str).str.strip()
            )
            mask_grupo = clientes_grupo.eq(grupo_destino)

        grupo_df = vista_orden.loc[mask_grupo].copy()
        grupo_df["_posicion_manual"] = pd.to_numeric(
            grupo_df["posicion_manual"], errors="coerce"
        )
        grupo_df["_orden_prioridad"] = grupo_df["prioridad"].map({
            "Alta": 1, "Media": 2, "Baja": 3,
        }).fillna(4)
        grupo_df["_orden_fecha"] = pd.to_datetime(
            grupo_df["fecha_limite"], errors="coerce"
        )
        grupo_df = grupo_df.sort_values(
            ["_posicion_manual", "_orden_prioridad", "_orden_fecha"],
            ascending=[True, True, True],
            na_position="last",
        )

        ids = [
            valor for valor in grupo_df["id"].astype(str).tolist()
            if valor != str(tarea_id)
        ]
        indice = max(0, min(int(posicion) - 1, len(ids)))
        ids.insert(indice, str(tarea_id))
        mapa_orden = {
            valor: str(numero)
            for numero, valor in enumerate(ids, start=1)
        }
        mask_ids = vista_orden["id"].astype(str).isin(mapa_orden)
        vista_orden.loc[mask_ids, "posicion_manual"] = (
            vista_orden.loc[mask_ids, "id"].astype(str).map(mapa_orden)
        )
        return vista_orden, ids

    def etiqueta_prioridad(valor):
        prioridad = str(valor or "Media")

        mapa = {
            "Alta": "🔴 " + ui("Alta"),
            "Media": "🟡 " + ui("Media"),
            "Baja": "🟢 " + ui("Baja"),
        }

        return mapa.get(
            prioridad,
            f"⚪ {prioridad}",
        )

    def colores_categoria_tarea(valor):
        return {
            "SUELDOS": ("#DCFCE7", "#166534"),
            "BOLETAS SINDICALES": ("#FEF3C7", "#92400E"),
            "IVA": ("#DBEAFE", "#1D4ED8"),
            "Ingresos Brutos": ("#CCFBF1", "#0F766E"),
            "Monotributo": ("#FEF3C7", "#A16207"),
            "Autónomos": ("#EDE9FE", "#6D28D9"),
            "Anticipos": ("#FFEDD5", "#C2410C"),
            "Ganancias": ("#FCE7F3", "#BE185D"),
            "Tasas municipales": ("#E2E8F0", "#475569"),
        }.get(str(valor or ""), ("#E2E8F0", "#334155"))

    def colores_estado_tarea(valor):
        return {
            "A priorizar": ("#FEE2E2", "#B91C1C"),
            "Pendiente": ("#FFEDD5", "#9A3412"),
            "En curso": ("#FEF3C7", "#92400E"),
            "En revisión": ("#DBEAFE", "#1D4ED8"),
            "Finalizada": ("#DCFCE7", "#166534"),
            "Pausada": ("#F1F5F9", "#475569"),
        }.get(str(valor or ""), ("#F1F5F9", "#475569"))

    def vencimiento_tarjeta(valor, estado):
        fecha = pd.to_datetime(str(valor or "").strip(), errors="coerce")
        if estado == "Finalizada":
            return "✓ Finalizada", "#DCFCE7", "#166534"
        if pd.isna(fecha):
            return "Sin vencimiento", "#F1F5F9", "#475569"
        fecha_legible = fecha.strftime("%d/%m")
        diferencia = (fecha.date() - date.today()).days
        if diferencia < 0:
            return f"{fecha_legible} · Vencida", "#FEE2E2", "#991B1B"
        if diferencia == 0:
            return f"{fecha_legible} · Vence hoy", "#FEF3C7", "#92400E"
        if diferencia <= 7:
            return f"{fecha_legible} · Vence en {diferencia} días", "#FEF3C7", "#92400E"
        return f"{fecha_legible} · En fecha", "#DCFCE7", "#166534"

    if criterio_columnas == "Estado":
        grupos = estados_kanban

    elif criterio_columnas == "Fecha de vencimiento":
        grupos = [
            "Vencidas",
            "Vencen hoy",
            "Futuras",
            "Sin fecha",
        ]

    elif criterio_columnas == "Impuesto / categoría":
        grupos = sorted(
            tareas_vista["_categoria_visual"]
            .fillna("")
            .astype(str)
            .str.strip()
            .replace("", "Sin categoría")
            .unique()
            .tolist()
        )

    elif criterio_columnas == "Unidad":
        grupos = sorted(
            tareas_vista["unidad"]
            .fillna("AM Consultora")
            .astype(str)
            .unique()
            .tolist()
        )

    else:
        grupos = sorted(
            tareas_vista["cliente"]
            .fillna("")
            .astype(str)
            .str.strip()
            .replace("", "Sin cliente")
            .unique()
            .tolist()
        )

    # Al organizar por vencimiento, las tareas sin fecha quedan en una fila
    # aparte para que las tres columnas temporales sean más anchas y ágiles.
    max_columnas = (
        3
        if criterio_columnas == "Fecha de vencimiento"
        else 4
    )

    for inicio_grupo in range(
        0,
        len(grupos),
        max_columnas,
    ):
        grupos_fila = grupos[
            inicio_grupo:
            inicio_grupo + max_columnas
        ]

        if (
            criterio_columnas == "Fecha de vencimiento"
            and grupos_fila == ["Sin fecha"]
        ):
            st.divider()
            st.markdown("### Tareas pendientes de fecha")
            st.caption(
                "Quedan separadas del tablero de vencimientos. "
                "Abrí una tarjeta para asignarle una fecha límite."
            )

        columnas = st.columns(
            len(grupos_fila)
        )

        for indice, grupo in enumerate(grupos_fila):
            if criterio_columnas == "Estado":
                subset = tareas_vista[
                    tareas_vista["estado"].astype(str)
                    == grupo
                ].copy()

            elif criterio_columnas == "Fecha de vencimiento":
                subset = tareas_vista[
                    tareas_vista["fecha_limite"]
                    .apply(grupo_vencimiento)
                    == grupo
                ].copy()

            elif criterio_columnas == "Impuesto / categoría":
                categorias_normalizadas = (
                    tareas_vista["_categoria_visual"]
                    .fillna("")
                    .astype(str)
                    .str.strip()
                    .replace("", "Sin categoría")
                )
                subset = tareas_vista[categorias_normalizadas == grupo].copy()

            elif criterio_columnas == "Unidad":
                subset = tareas_vista[
                    tareas_vista["unidad"].astype(str)
                    == grupo
                ].copy()

            else:
                clientes_normalizados = (
                    tareas_vista["cliente"]
                    .fillna("")
                    .astype(str)
                    .str.strip()
                    .replace("", "Sin cliente")
                )

                subset = tareas_vista[
                    clientes_normalizados == grupo
                ].copy()

            orden_prioridad = {
                "Alta": 1,
                "Media": 2,
                "Baja": 3,
            }

            if not subset.empty:
                subset["_posicion_manual"] = pd.to_numeric(
                    subset["posicion_manual"],
                    errors="coerce",
                )
                subset["_orden_prioridad"] = (
                    subset["prioridad"]
                    .map(orden_prioridad)
                    .fillna(4)
                )

                subset["_orden_fecha"] = pd.to_datetime(
                    subset["fecha_limite"],
                    errors="coerce",
                )

                if criterio_columnas == "Fecha de vencimiento":
                    # En la vista predeterminada manda el vencimiento real.
                    # La posición manual sólo desempata tareas del mismo día.
                    subset = subset.sort_values(
                        [
                            "_orden_fecha",
                            "_posicion_manual",
                            "_orden_prioridad",
                        ],
                        ascending=[True, True, True],
                        na_position="last",
                    )
                else:
                    subset = subset.sort_values(
                        [
                            "_posicion_manual",
                            "_orden_prioridad",
                            "_orden_fecha",
                        ],
                        ascending=[True, True, True],
                        na_position="last",
                    )

            with columnas[indice]:
                titulo_grupo = (
                    "Sin fecha asignada"
                    if (
                        criterio_columnas == "Fecha de vencimiento"
                        and grupo == "Sin fecha"
                    )
                    else grupo
                )
                st.markdown(f"#### {ui(titulo_grupo)}")
                total_grupo = len(subset)
                subset_visible = subset.head(
                    int(limite_por_columna)
                ).copy()

                if total_grupo > len(subset_visible):
                    st.caption(
                        f"Mostrando {len(subset_visible)} de "
                        f"{total_grupo} tarea(s)"
                    )
                else:
                    st.caption(f"{total_grupo} tarea(s)")

                if subset.empty:
                    st.caption("Sin tareas.")
                    continue

                for _, row in subset_visible.iterrows():
                    tarea_id = str(
                        row.get("id", "")
                    )

                    tarea_titulo = str(
                        row.get(
                            "tarea",
                            "Sin título",
                        )
                    )

                    unidad_txt = str(
                        row.get(
                            "unidad",
                            "AM Consultora",
                        )
                        or "AM Consultora"
                    )

                    proyecto_txt = str(
                        row.get("proyecto", "") or ""
                    ).strip()

                    cliente_txt = str(
                        row.get("cliente", "") or ""
                    )

                    categoria_txt = str(
                        row.get("categoria", "") or ""
                    )
                    categoria_visual_txt = categoria_visual_tarea(
                        categoria_txt,
                        tarea_titulo,
                    )
                    titulo_tarjeta = titulo_visual_tarea(
                        tarea_titulo,
                        cliente_txt,
                        categoria_visual_txt,
                    )

                    responsable_txt = str(
                        row.get(
                            "responsable_am",
                            "Sin asignar",
                        )
                        or "Sin asignar"
                    )

                    prioridad_txt = str(
                        row.get(
                            "prioridad",
                            "Media",
                        )
                    )

                    estado_actual = str(
                        row.get(
                            "estado",
                            "Pendiente",
                        )
                    )
                    recurrente_actual = str(
                        row.get("recurrente", "No") or "No"
                    ).strip()

                    fecha_txt = str(
                        row.get(
                            "fecha_limite",
                            "",
                        )
                    )

                    ids_orden_columna = (
                        subset["id"].astype(str).tolist()
                    )
                    posicion_actual_columna = (
                        ids_orden_columna.index(tarea_id) + 1
                        if tarea_id in ids_orden_columna
                        else len(ids_orden_columna)
                    )

                    descripcion_txt = str(
                        row.get(
                            "descripcion",
                            "",
                        )
                        or ""
                    )

                    comentarios_txt = str(
                        row.get(
                            "comentarios",
                            "",
                        )
                        or ""
                    )

                    checklist_items = (
                        parsear_checklist_tarea(
                            row.get("checklist", "")
                        )
                    )

                    total_checklist = len(
                        checklist_items
                    )

                    completos_checklist = sum(
                        1
                        for item in checklist_items
                        if bool(
                            item.get("hecho", False)
                        )
                    )

                    color_unidad = colores_unidad.get(
                        unidad_txt,
                        "⬜",
                    )

                    tarjeta_abierta = (
                        st.session_state.get(
                            "tarea_abierta_id",
                            "",
                        )
                        == tarea_id
                    )

                    with st.container(border=True):
                        if fiscal_period_label(row):
                            st.caption(fiscal_period_label(row))
                        titulo_col, check_col = st.columns(
                            [6, 1],
                            vertical_alignment="center",
                        )

                        with titulo_col:
                            etiquetas_html = []
                            if categoria_visual_txt:
                                fondo_categoria, color_categoria = (
                                    colores_categoria_tarea(categoria_visual_txt)
                                )
                                etiquetas_html.append(
                                    '<span style="display:inline-block;padding:3px 8px;'
                                    'border-radius:5px;font-size:0.70rem;font-weight:800;'
                                    f'background:{fondo_categoria};color:{color_categoria}">'
                                    f'{html.escape(categoria_visual_txt)}</span>'
                                )
                            fondo_estado, color_estado = colores_estado_tarea(
                                estado_actual
                            )
                            estado_visual = {
                                "Pendiente": "Sin iniciar",
                                "Finalizada": "Finalizada",
                            }.get(estado_actual, estado_actual)
                            etiquetas_html.append(
                                '<span style="display:inline-block;padding:3px 8px;'
                                'border-radius:5px;font-size:0.70rem;font-weight:750;'
                                f'background:{fondo_estado};color:{color_estado}">'
                                f'{html.escape(estado_visual)}</span>'
                            )
                            if recurrente_actual == "Sí":
                                etiquetas_html.append(
                                    '<span style="display:inline-block;padding:3px 8px;'
                                    'border-radius:5px;font-size:0.70rem;font-weight:750;'
                                    'background:#F1F5F9;color:#475569">↻ Recurrente</span>'
                                )
                            st.markdown(
                                '<div style="display:flex;gap:5px;flex-wrap:wrap;'
                                'margin-bottom:8px">'
                                + "".join(etiquetas_html)
                                + '</div><div style="font-size:1.05rem;font-weight:800;'
                                'line-height:1.28;color:#172033">'
                                + html.escape(titulo_tarjeta)
                                + "</div>",
                                unsafe_allow_html=True,
                            )

                        with check_col:
                            if estado_actual != "Finalizada":
                                if st.button(
                                    "✓",
                                    key=(
                                        f"finalizar_"
                                        f"{tarea_id}"
                                    ),
                                    help=(
                                        "Marcar como finalizada"
                                    ),
                                    use_container_width=True,
                                ):
                                    ok, mensaje = (
                                        actualizar_estado_rapido_tarea(
                                            row,
                                            "Finalizada",
                                        )
                                    )

                                    if ok:
                                        st.rerun()
                                    else:
                                        st.error(mensaje)
                            else:
                                st.caption("✓")

                        contexto_tarjeta = []
                        if not es_categoria_impositiva(categoria_visual_txt):
                            contexto_tarjeta.append(f"{color_unidad} {unidad_txt}")
                        if cliente_txt and titulo_tarjeta != cliente_txt:
                            contexto_tarjeta.append(cliente_txt)
                        if proyecto_txt and proyecto_txt not in {unidad_txt, cliente_txt}:
                            contexto_tarjeta.append(proyecto_txt)
                        if contexto_tarjeta:
                            st.caption(" · ".join(contexto_tarjeta))

                        # Las validaciones fiscales siguen aplicándose al guardar o
                        # finalizar, pero no deben ocupar la portada de la tarjeta.
                        vencimiento_texto, vencimiento_fondo, vencimiento_color = (
                            vencimiento_tarjeta(fecha_txt, estado_actual)
                        )
                        st.markdown(
                            '<div style="display:inline-flex;align-items:center;'
                            'padding:6px 9px;border-radius:6px;margin:8px 0 6px;'
                            'font-size:0.79rem;font-weight:800;line-height:1.2;'
                            f'background:{vencimiento_fondo};color:{vencimiento_color}">'
                            f'{html.escape(vencimiento_texto)}</div>',
                            unsafe_allow_html=True,
                        )

                        resumen_partes = [f"👤 {responsable_txt}"]
                        if total_checklist:
                            resumen_partes.append(
                                f"☑ {completos_checklist}/{total_checklist}"
                            )
                        if prioridad_txt == "Alta":
                            resumen_partes.append("↑ Prioridad alta")
                        st.caption(" · ".join(resumen_partes))

                        texto_boton = (
                            ("Close" if current_language() == "en" else "Cerrar")
                            if tarjeta_abierta
                            else ("Open" if current_language() == "en" else "Abrir")
                        )

                        if st.button(
                            texto_boton,
                            key=f"abrir_tarea_{tarea_id}",
                            use_container_width=True,
                        ):
                            st.session_state[
                                "tarea_abierta_id"
                            ] = (
                                ""
                                if tarjeta_abierta
                                else tarea_id
                            )
                            st.rerun()

                        # Solo se construye el formulario de
                        # la tarea actualmente seleccionada.
                        if tarjeta_abierta:
                            mostrar_destino_tarea_creativa(row, role, username)
                            st.divider()

                            if role == "admin_general" and usar_postgres() and iva_legacy_eligible(row):
                                control_ref = iva_control_period(row)
                                with st.expander("Reparar recordatorio preventivo" if control_ref else "Completar período de este recordatorio"):
                                    st.caption("Usa el CUIT guardado. Cerrar el recordatorio no registra ninguna presentación ni pago.")
                                    if control_ref:
                                        periodo_iva = control_ref
                                        st.caption(f"Período de referencia: {control_ref}. La próxima tarjeta seguirá siendo un control preventivo.")
                                    else:
                                        periodo_iva = st.text_input("Período fiscal (AAAA-MM)", key=f"iva_periodo_{tarea_id}", max_chars=7).strip()
                                    preview_key = f"iva_cierre_preview_{tarea_id}"
                                    if st.button("Revisar vencimientos", key=f"iva_revisar_{tarea_id}"):
                                        st.session_state.pop(preview_key, None)
                                        try:
                                            st.session_state[preview_key] = verified_iva_close(
                                                get_postgres_engine(), role, nombre_usuario, tarea_id, periodo_iva
                                            )
                                        except (ValueError, PermissionError) as exc:
                                            st.error(str(exc))
                                        except Exception:
                                            st.error("No se pudo consultar la tarjeta. No se guardaron cambios.")
                                    preview = st.session_state.get(preview_key)
                                    if preview and preview["periodo"] == periodo_iva:
                                        proxima = preview["proxima_fecha"] or "vencimiento por verificar"
                                        st.info(f"IVA {preview['periodo']}: {preview['fecha']}. Próxima tarjeta: {preview['proximo_periodo']} ({proxima}).")
                                        if preview["reutiliza"]:
                                            st.caption("La próxima tarjeta ya existe y se conservará sin duplicarla.")
                                        if st.button("Finalizar recordatorio y continuar la recurrencia", key=f"iva_finalizar_{tarea_id}"):
                                            try:
                                                verified_iva_close(get_postgres_engine(), role, nombre_usuario, tarea_id, periodo_iva, revision=preview["revision"])
                                                _limpiar_cache_postgres()
                                                st.session_state.pop(preview_key, None)
                                                st.session_state["mensaje_checklist_inline"] = f"IVA {periodo_iva} finalizado. Próxima tarjeta: {preview['proximo_periodo']} ({proxima})."
                                                st.rerun()
                                            except (ValueError, PermissionError) as exc:
                                                st.error(str(exc))
                                            except Exception:
                                                st.error("No se pudo verificar el cierre. Revisá el estado antes de reintentar.")

                            mensaje_checklist_inline = (
                                st.session_state.pop(
                                    "mensaje_checklist_inline",
                                    "",
                                )
                            )
                            error_checklist_inline = (
                                st.session_state.pop(
                                    "error_checklist_inline",
                                    "",
                                )
                            )

                            if mensaje_checklist_inline:
                                st.success(mensaje_checklist_inline)

                            if error_checklist_inline:
                                st.error(error_checklist_inline)

                            responsables_edicion = list(
                                responsables
                            )

                            if (
                                responsable_txt
                                not in responsables_edicion
                            ):
                                responsables_edicion.append(
                                    responsable_txt
                                )

                            nuevo_titulo = st.text_input(
                                "Título",
                                value=tarea_titulo,
                                key=(
                                    f"titulo_detalle_"
                                    f"{tarea_id}"
                                ),
                            )

                            unidades_edicion = list(
                                unidades_opciones
                            )

                            if (
                                unidad_txt
                                not in unidades_edicion
                            ):
                                unidades_edicion.append(
                                    unidad_txt
                                )

                            opcion_nueva_unidad = "Agregar nueva unidad"
                            unidades_edicion.append(opcion_nueva_unidad)

                            nueva_unidad_seleccionada = st.selectbox(
                                ui("Unidad"),
                                unidades_edicion,
                                index=(
                                    unidades_edicion.index(
                                        unidad_txt
                                    )
                                    if unidad_txt
                                    in unidades_edicion
                                    else 0
                                ),
                                key=(
                                    f"unidad_detalle_"
                                    f"{tarea_id}"
                                ),
                            )

                            if (
                                nueva_unidad_seleccionada
                                == opcion_nueva_unidad
                            ):
                                nueva_unidad = st.text_input(
                                    "Nombre de la nueva unidad",
                                    key=f"nueva_unidad_detalle_{tarea_id}",
                                ).strip()
                            else:
                                nueva_unidad = nueva_unidad_seleccionada

                            proyectos_edicion = list(proyectos_opciones)
                            if (
                                proyecto_txt
                                and proyecto_txt not in proyectos_edicion
                            ):
                                proyectos_edicion.append(proyecto_txt)
                            opcion_nuevo_proyecto = "Agregar nuevo proyecto"
                            proyectos_edicion.append(opcion_nuevo_proyecto)

                            proyecto_seleccionado = st.selectbox(
                                "Proyecto",
                                proyectos_edicion,
                                index=(
                                    proyectos_edicion.index(proyecto_txt)
                                    if proyecto_txt in proyectos_edicion
                                    else 0
                                ),
                                key=f"proyecto_detalle_{tarea_id}",
                            )
                            if proyecto_seleccionado == opcion_nuevo_proyecto:
                                nuevo_proyecto = st.text_input(
                                    "Nombre del nuevo proyecto",
                                    key=f"nuevo_proyecto_detalle_{tarea_id}",
                                ).strip()
                            else:
                                nuevo_proyecto = proyecto_seleccionado

                            nueva_prioridad = st.selectbox(
                                ui("Prioridad"),
                                prioridades,
                                index=(
                                    prioridades.index(
                                        prioridad_txt
                                    )
                                    if prioridad_txt
                                    in prioridades
                                    else 1
                                ),
                                format_func=ui,
                                key=(
                                    f"prioridad_detalle_"
                                    f"{tarea_id}"
                                ),
                            )

                            nuevo_estado = st.selectbox(
                                "Status / column" if current_language() == "en" else "Estado / columna",
                                estados_kanban,
                                index=(
                                    estados_kanban.index(
                                        estado_actual
                                    )
                                    if estado_actual
                                    in estados_kanban
                                    else 0
                                ),
                                format_func=ui,
                                key=(
                                    f"estado_detalle_"
                                    f"{tarea_id}"
                                ),
                            )

                            nueva_recurrencia = st.checkbox(
                                "Tarea recurrente", value=recurrente_actual == "Sí",
                                key=f"recurrente_detalle_{tarea_id}",
                            )
                            frecuencia_guardada = str(row.get("frecuencia", "") or "")
                            nueva_frecuencia = st.selectbox(
                                "Frecuencia", frecuencias,
                                index=frecuencias.index(frecuencia_guardada) if frecuencia_guardada in frecuencias else None,
                                placeholder="Elegí la frecuencia si es recurrente",
                                key=f"frecuencia_detalle_{tarea_id}",
                            )
                            nuevo_intervalo = st.number_input(
                                "Repetir cada", min_value=1,
                                value=max(1, int(row.get("intervalo", 1) or 1)), step=1,
                                key=f"intervalo_detalle_{tarea_id}",
                            )
                            st.caption("La regla se aplica a esta tarjeta y sus futuras repeticiones. "
                                       "No cambia tarjetas ya generadas ni su fecha límite. "
                                       "Para trimestral elegí Mensual y Repetir cada 3.")

                            clave_mostrar_descripcion = (
                                f"mostrar_descripcion_{tarea_id}"
                            )
                            mostrar_descripcion = bool(
                                descripcion_txt.strip()
                            ) or st.session_state.get(
                                clave_mostrar_descripcion,
                                False,
                            )

                            if mostrar_descripcion:
                                with st.expander(
                                    ui("Descripción"),
                                    expanded=False,
                                ):
                                    nueva_descripcion = st.text_area(
                                        ui("Descripción"),
                                        value=descripcion_txt,
                                        height=90,
                                        key=(
                                            f"descripcion_detalle_"
                                            f"{tarea_id}"
                                        ),
                                        label_visibility="collapsed",
                                    )
                            else:
                                nueva_descripcion = ""
                                if st.button(
                                    "+ Agregar descripción",
                                    key=f"agregar_descripcion_{tarea_id}",
                                    use_container_width=True,
                                ):
                                    st.session_state[
                                        clave_mostrar_descripcion
                                    ] = True
                                    st.rerun()

                            nueva_categoria = st.text_input(
                                ui("Categoría"),
                                value=categoria_txt,
                                key=(
                                    f"categoria_detalle_"
                                    f"{tarea_id}"
                                ),
                            )

                            nuevo_responsable = st.selectbox(
                                "Asignar a",
                                responsables_edicion,
                                index=(
                                    responsables_edicion.index(
                                        responsable_txt
                                    )
                                    if responsable_txt
                                    in responsables_edicion
                                    else 0
                                ),
                                key=(
                                    f"responsable_detalle_"
                                    f"{tarea_id}"
                                ),
                            )

                            fecha_parseada = pd.to_datetime(
                                fecha_txt,
                                errors="coerce",
                            )

                            fecha_actual = (
                                fecha_parseada.date()
                                if not pd.isna(
                                    fecha_parseada
                                )
                                else date.today()
                            )

                            nueva_fecha = st.date_input(
                                "Fecha límite",
                                value=fecha_actual,
                                key=(
                                    f"fecha_detalle_"
                                    f"{tarea_id}"
                                ),
                            )

                            if puede_reordenar_tareas:
                                posicion_deseada = st.number_input(
                                    "Posición en esta columna",
                                    min_value=1,
                                    max_value=max(1, len(ids_orden_columna)),
                                    value=posicion_actual_columna,
                                    step=1,
                                    key=f"posicion_tarea_{tarea_id}",
                                    help=(
                                        "1 aparece arriba. Al guardar se "
                                        "reacomodan las demás tarjetas."
                                    ),
                                )
                            else:
                                posicion_deseada = posicion_actual_columna

                            nuevo_cliente = ""

                            if nueva_unidad == "AM Consultora":
                                clientes_detalle = (
                                    ["Sin cliente"]
                                    + clientes_permitidos
                                )

                                if (
                                    cliente_txt
                                    and cliente_txt
                                    not in clientes_detalle
                                ):
                                    clientes_detalle.append(
                                        cliente_txt
                                    )

                                cliente_detalle = st.selectbox(
                                    "Cliente",
                                    clientes_detalle,
                                    index=(
                                        clientes_detalle.index(
                                            cliente_txt
                                        )
                                        if cliente_txt
                                        in clientes_detalle
                                        else 0
                                    ),
                                    key=(
                                        f"cliente_detalle_"
                                        f"{tarea_id}"
                                    ),
                                )

                                nuevo_cliente = (
                                    ""
                                    if cliente_detalle
                                    == "Sin cliente"
                                    else cliente_detalle
                                )

                            checklist_actualizado = []

                            if checklist_items:
                                st.markdown("**Checklist**")

                                for i, item in enumerate(
                                    checklist_items
                                ):
                                    texto_item = str(
                                        item.get("texto", "")
                                    ).strip()
                                    clave_edicion = (
                                        f"editar_check_detalle_"
                                        f"{tarea_id}_{i}"
                                    )
                                    clave_texto = (
                                        f"texto_check_detalle_"
                                        f"{tarea_id}_{i}"
                                    )

                                    def abrir_edicion_item(
                                        texto_actual=texto_item,
                                        clave_texto_actual=clave_texto,
                                        clave_edicion_actual=clave_edicion,
                                    ):
                                        st.session_state[
                                            clave_texto_actual
                                        ] = texto_actual
                                        st.session_state[
                                            clave_edicion_actual
                                        ] = True

                                    (
                                        check_item_col,
                                        texto_item_col,
                                        accion_item_col,
                                    ) = (
                                        st.columns(
                                            [1, 7, 1],
                                            gap="small",
                                            vertical_alignment="center",
                                        )
                                    )

                                    with check_item_col:
                                        marcado = st.checkbox(
                                            f"Completado: {texto_item}",
                                            value=bool(
                                                item.get(
                                                    "hecho",
                                                    False,
                                                )
                                            ),
                                            key=(
                                                f"check_detalle_"
                                                f"{tarea_id}_{i}"
                                            ),
                                            label_visibility="collapsed",
                                        )

                                    with texto_item_col:
                                        if st.session_state.get(
                                            clave_edicion,
                                            False,
                                        ):
                                            if clave_texto not in st.session_state:
                                                st.session_state[
                                                    clave_texto
                                                ] = texto_item

                                            def guardar_nombre_item(
                                                tarea_id_actual=tarea_id,
                                                indice_actual=i,
                                                clave_texto_actual=clave_texto,
                                                clave_edicion_actual=clave_edicion,
                                            ):
                                                guardado, mensaje = (
                                                    actualizar_texto_item_checklist(
                                                        tarea_id_actual,
                                                        indice_actual,
                                                        st.session_state.get(
                                                            clave_texto_actual,
                                                            "",
                                                        ),
                                                    )
                                                )

                                                if guardado:
                                                    st.session_state[
                                                        clave_edicion_actual
                                                    ] = False
                                                    st.session_state[
                                                        "mensaje_checklist_inline"
                                                    ] = "Ítem actualizado."
                                                else:
                                                    st.session_state[
                                                        "error_checklist_inline"
                                                    ] = mensaje

                                            st.text_input(
                                                "Editar ítem",
                                                key=clave_texto,
                                                label_visibility="collapsed",
                                                on_change=guardar_nombre_item,
                                                help=(
                                                    "Presioná Enter para guardar."
                                                ),
                                            )
                                        else:
                                            st.button(
                                                texto_item,
                                                key=(
                                                    f"abrir_edicion_check_"
                                                    f"{tarea_id}_{i}"
                                                ),
                                                type="secondary",
                                                help="Editar nombre",
                                                on_click=abrir_edicion_item,
                                            )

                                    with accion_item_col:
                                        if st.session_state.get(
                                            clave_edicion,
                                            False,
                                        ):
                                            if st.button(
                                                "🗑",
                                                key=(
                                                    f"eliminar_check_"
                                                    f"{tarea_id}_{i}"
                                                ),
                                                help="Eliminar ítem",
                                                type="secondary",
                                            ):
                                                eliminado, mensaje = (
                                                    eliminar_item_checklist(
                                                        tarea_id,
                                                        i,
                                                    )
                                                )

                                                if eliminado:
                                                    st.session_state[
                                                        clave_edicion
                                                    ] = False
                                                    st.session_state.pop(
                                                        clave_texto,
                                                        None,
                                                    )
                                                    st.session_state[
                                                        "mensaje_checklist_inline"
                                                    ] = "Ítem eliminado."
                                                    st.rerun()
                                                else:
                                                    st.session_state[
                                                        "error_checklist_inline"
                                                    ] = mensaje

                                    checklist_actualizado.append({
                                        "texto": texto_item,
                                        "hecho": marcado,
                                    })
                            else:
                                checklist_actualizado = []

                            clave_mostrar_nuevo_item = (
                                f"mostrar_nuevo_item_{tarea_id}"
                            )
                            clave_nuevo_item = f"nuevo_item_{tarea_id}"

                            if st.session_state.get(
                                clave_mostrar_nuevo_item,
                                False,
                            ):
                                def guardar_nuevo_item(
                                    tarea_id_actual=tarea_id,
                                    clave_item_actual=clave_nuevo_item,
                                    clave_mostrar_actual=(
                                        clave_mostrar_nuevo_item
                                    ),
                                ):
                                    guardado, mensaje = agregar_item_checklist(
                                        tarea_id_actual,
                                        st.session_state.get(
                                            clave_item_actual,
                                            "",
                                        ),
                                    )
                                    if guardado:
                                        st.session_state[clave_item_actual] = ""
                                        st.session_state[
                                            clave_mostrar_actual
                                        ] = False
                                        st.session_state[
                                            "mensaje_checklist_inline"
                                        ] = "Ítem agregado."
                                    else:
                                        st.session_state[
                                            "error_checklist_inline"
                                        ] = mensaje

                                st.text_input(
                                    "Nuevo ítem",
                                    placeholder="Escribí y presioná Enter",
                                    key=clave_nuevo_item,
                                    on_change=guardar_nuevo_item,
                                    label_visibility="collapsed",
                                )
                            elif st.button(
                                "+ Agregar ítem",
                                key=f"abrir_nuevo_item_{tarea_id}",
                                use_container_width=True,
                            ):
                                st.session_state[
                                    clave_mostrar_nuevo_item
                                ] = True
                                st.rerun()

                            nuevos_items_txt = ""

                            cantidad_actualizaciones = len([
                                linea
                                for linea in comentarios_txt.splitlines()
                                if linea.strip()
                            ])
                            titulo_actualizaciones = "📝 Actualizaciones"
                            if cantidad_actualizaciones:
                                titulo_actualizaciones += (
                                    f" ({cantidad_actualizaciones})"
                                )

                            with st.expander(
                                titulo_actualizaciones,
                                expanded=False,
                            ):
                                if comentarios_txt:
                                    st.caption("Más recientes primero")
                                    for actualizacion in reversed([
                                        linea.strip()
                                        for linea in comentarios_txt.splitlines()
                                        if linea.strip()
                                    ]):
                                        st.markdown(f"- {actualizacion}")
                                    st.divider()
                                nuevo_comentario = st.text_area(
                                    "Nueva actualización",
                                    placeholder="Escribir actualización...",
                                    height=70,
                                    key=(
                                        f"comentario_detalle_"
                                        f"{tarea_id}"
                                    ),
                                )

                            if role == "admin_general" and modo == "admin" and fiscal_operator_scope.enabled():
                                scope_clients = todos_clientes
                                if cliente_fijo:
                                    scope_clients = [c for c in scope_clients if c == cliente_fijo]
                                fiscal_operator_scope.render(st, row=row, allowed=scope_clients,
                                    active_admin=_fiscal_operator_active_admin,
                                    lookup=_query_fiscal_card_window, load=_query_fiscal_account)
                            elif (role == "admin_general" and modo == "admin"
                                    and os.environ.get("AMHUB_FISCAL_ONE_CARD_EXPORT") == "1"):
                                from am_hub_fiscal_scope_export import available, render as render_fiscal_scope

                                if available(role, username, row):
                                    scope_clients = todos_clientes
                                    if cliente_fijo:
                                        scope_clients = [c for c in scope_clients if c == cliente_fijo]
                                    render_fiscal_scope(st, row=row, allowed=scope_clients,
                                                        load=_read_one_fiscal_scope, lookup=_lookup_one_fiscal_card)

                            archivos_habilitados = (
                                str(
                                    row.get("archivos_habilitados", "")
                                ).strip()
                                == "Sí"
                            )

                            if not archivos_habilitados:
                                if st.button(
                                    "📎 Habilitar archivos",
                                    key=f"habilitar_archivos_{tarea_id}",
                                    use_container_width=True,
                                    help=(
                                        "Muestra la carga de archivos sólo "
                                        "para esta tarjeta."
                                    ),
                                ):
                                    try:
                                        configurar_archivos_tarea(
                                            tarea_id,
                                            True,
                                        )
                                        st.rerun()
                                    except Exception as exc:
                                        st.error(str(exc))
                            else:
                                with st.expander(
                                    "📎 Archivos adjuntos",
                                    expanded=False,
                                ):
                                    if st.button(
                                        "Ocultar sección de archivos",
                                        key=f"deshabilitar_archivos_{tarea_id}",
                                        use_container_width=True,
                                        help=(
                                            "Oculta la sección sin borrar "
                                            "los archivos existentes."
                                        ),
                                    ):
                                        configurar_archivos_tarea(
                                            tarea_id,
                                            False,
                                        )
                                        st.rerun()

                                    st.markdown("**Archivos adjuntos**")
                                    st.caption(
                                        "Se cargan sólo al abrir esta tarjeta. Máximo "
                                        "5 archivos por vez, 8 MB por archivo y 40 MB "
                                        "en total."
                                    )

                                    nuevos_adjuntos = st.file_uploader(
                                        "Agregar archivos",
                                        type=[
                                            "pdf", "doc", "docx", "xls", "xlsx",
                                            "csv", "txt", "png", "jpg", "jpeg",
                                            "webp", "zip",
                                        ],
                                        accept_multiple_files=True,
                                        key=f"adjuntos_tarea_{tarea_id}",
                                    )

                                    if st.button(
                                        "Subir archivos",
                                        key=f"subir_adjuntos_{tarea_id}",
                                        use_container_width=True,
                                        disabled=not nuevos_adjuntos,
                                    ):
                                        try:
                                            cantidad_adjuntos = guardar_adjuntos_tarea(
                                                tarea_id,
                                                nuevos_adjuntos,
                                                nombre_usuario,
                                            )
                                            st.success(
                                                f"{cantidad_adjuntos} archivo(s) cargado(s)."
                                            )
                                            st.rerun()
                                        except Exception as exc:
                                            st.error(str(exc))

                                    adjuntos_tarea = cargar_adjuntos_tarea(tarea_id)
                                    if adjuntos_tarea.empty:
                                        st.caption("Todavía no hay archivos adjuntos.")
                                    else:
                                        for _, adjunto in adjuntos_tarea.iterrows():
                                            adjunto_id = str(adjunto.get("id", ""))
                                            adjunto_nombre = str(
                                                adjunto.get("nombre", "archivo")
                                            )
                                            try:
                                                adjunto_mb = float(
                                                    adjunto.get("tamano", 0) or 0
                                                ) / (1024 * 1024)
                                            except Exception:
                                                adjunto_mb = 0

                                            with st.container(border=True):
                                                st.markdown(f"**{adjunto_nombre}**")
                                                st.caption(
                                                    f"{adjunto_mb:.2f} MB · "
                                                    f"{adjunto.get('cargado_por', '')}"
                                                )

                                                preparar_key = (
                                                    f"adjunto_preparado_{tarea_id}"
                                                )
                                                if st.button(
                                                    "Preparar descarga",
                                                    key=(
                                                        f"preparar_adjunto_{adjunto_id}"
                                                    ),
                                                    use_container_width=True,
                                                ):
                                                    st.session_state[preparar_key] = (
                                                        adjunto_id
                                                    )

                                                if (
                                                    st.session_state.get(preparar_key)
                                                    == adjunto_id
                                                ):
                                                    archivo_adjunto = cargar_archivo_tarea(
                                                        adjunto_id,
                                                        tarea_id,
                                                    )
                                                    contenido_b64 = str(
                                                        archivo_adjunto.get(
                                                            "contenido_base64",
                                                            "",
                                                        )
                                                        or ""
                                                    )
                                                    try:
                                                        st.download_button(
                                                            "Descargar",
                                                            data=base64.b64decode(
                                                                contenido_b64
                                                            ),
                                                            file_name=str(
                                                                archivo_adjunto.get(
                                                                    "nombre",
                                                                    adjunto_nombre,
                                                                )
                                                            ),
                                                            mime=str(
                                                                archivo_adjunto.get(
                                                                    "tipo",
                                                                    "application/octet-stream",
                                                                )
                                                            ),
                                                            key=(
                                                                f"descargar_adjunto_"
                                                                f"{adjunto_id}"
                                                            ),
                                                            use_container_width=True,
                                                        )
                                                    except Exception:
                                                        st.error(
                                                            "No se pudo preparar el archivo."
                                                        )

                                        ids_adjuntos = (
                                            adjuntos_tarea["id"].astype(str).tolist()
                                        )
                                        nombres_adjuntos = dict(
                                            zip(
                                                adjuntos_tarea["id"].astype(str),
                                                adjuntos_tarea["nombre"].astype(str),
                                            )
                                        )
                                        adjunto_eliminar = st.selectbox(
                                            "Archivo a eliminar",
                                            ids_adjuntos,
                                            format_func=lambda valor: nombres_adjuntos.get(
                                                valor,
                                                valor,
                                            ),
                                            key=f"eliminar_adjunto_sel_{tarea_id}",
                                        )
                                        confirma_adjunto = st.checkbox(
                                            "Confirmo eliminar el archivo seleccionado",
                                            key=f"confirmar_adjunto_{tarea_id}",
                                        )
                                        if st.button(
                                            "Eliminar archivo",
                                            key=f"eliminar_adjunto_{tarea_id}",
                                            disabled=not confirma_adjunto,
                                            use_container_width=True,
                                        ):
                                            try:
                                                eliminar_adjunto_tarea(
                                                    adjunto_eliminar,
                                                    tarea_id,
                                                )
                                                st.success("Archivo eliminado.")
                                                st.rerun()
                                            except Exception as exc:
                                                st.error(str(exc))

                            if st.button(
                                "Guardar cambios",
                                key=(
                                    f"guardar_detalle_"
                                    f"{tarea_id}"
                                ),
                                use_container_width=True,
                            ):
                                tareas_actualizadas = (
                                    normalizar_tareas_internas(
                                        cargar_tareas_internas()
                                    )
                                )

                                if (
                                    "unidad"
                                    not in
                                    tareas_actualizadas.columns
                                ):
                                    tareas_actualizadas[
                                        "unidad"
                                    ] = ""

                                mask = (
                                    tareas_actualizadas["id"]
                                    .astype(str)
                                    == tarea_id
                                )

                                if not mask.any():
                                    st.error(
                                        "No se encontró la tarea."
                                    )
                                else:
                                    nuevos_items = (
                                        checklist_tarea_desde_texto(
                                            nuevos_items_txt
                                        )
                                    )

                                    checklist_final = (
                                        checklist_actualizado
                                        + nuevos_items
                                    )

                                    avance_final = (
                                        avance_checklist_tarea(
                                            checklist_final
                                        )
                                    )

                                    if not nuevo_titulo.strip():
                                        st.error(
                                            "El título no puede quedar vacío."
                                        )
                                        st.stop()

                                    if not nueva_unidad.strip():
                                        st.error(
                                            "Ingresá el nombre del proyecto."
                                        )
                                        st.stop()

                                    if not nuevo_proyecto.strip():
                                        st.error(
                                            "Ingresá el nombre del proyecto."
                                        )
                                        st.stop()

                                    if nueva_recurrencia and not nueva_frecuencia:
                                        st.error("Elegí una frecuencia para la tarea recurrente.")
                                        st.stop()
                                    tareas_actualizadas.loc[mask, "recurrente"] = "Sí" if nueva_recurrencia else "No"
                                    tareas_actualizadas.loc[mask, "frecuencia"] = nueva_frecuencia or ""
                                    tareas_actualizadas.loc[mask, "intervalo"] = int(nuevo_intervalo)

                                    tareas_actualizadas.loc[
                                        mask,
                                        "tarea",
                                    ] = nuevo_titulo.strip()

                                    tareas_actualizadas.loc[
                                        mask,
                                        "unidad",
                                    ] = nueva_unidad

                                    tareas_actualizadas.loc[
                                        mask,
                                        "proyecto",
                                    ] = nuevo_proyecto

                                    tareas_actualizadas.loc[
                                        mask,
                                        "prioridad",
                                    ] = nueva_prioridad

                                    tareas_actualizadas.loc[
                                        mask,
                                        "estado",
                                    ] = nuevo_estado

                                    tareas_actualizadas.loc[
                                        mask,
                                        "descripcion",
                                    ] = nueva_descripcion.strip()

                                    tareas_actualizadas.loc[
                                        mask,
                                        "categoria",
                                    ] = nueva_categoria.strip()

                                    tareas_actualizadas.loc[
                                        mask,
                                        "responsable_am",
                                    ] = nuevo_responsable

                                    tareas_actualizadas.loc[
                                        mask,
                                        "cliente",
                                    ] = nuevo_cliente

                                    tareas_actualizadas.loc[
                                        mask,
                                        "fecha_limite",
                                    ] = nueva_fecha.strftime(
                                        "%Y-%m-%d"
                                    )

                                    tareas_actualizadas.loc[
                                        mask,
                                        "checklist",
                                    ] = (
                                        serializar_checklist_tarea(
                                            checklist_final
                                        )
                                    )

                                    tareas_actualizadas.loc[
                                        mask,
                                        "avance",
                                    ] = avance_final

                                    tareas_actualizadas.loc[
                                        mask,
                                        "fecha_actualizacion",
                                    ] = date.today().strftime(
                                        "%Y-%m-%d"
                                    )

                                    tareas_actualizadas.loc[
                                        mask,
                                        "actualizado_por",
                                    ] = nombre_usuario

                                    if nuevo_comentario.strip():
                                        anterior = str(
                                            tareas_actualizadas
                                            .loc[
                                                mask,
                                                "comentarios",
                                            ]
                                            .iloc[0]
                                            or ""
                                        )

                                        agregado = (
                                            f"{date.today().strftime('%Y-%m-%d')}"
                                            f" - {nombre_usuario}: "
                                            f"{nuevo_comentario.strip()}"
                                        )

                                        tareas_actualizadas.loc[
                                            mask,
                                            "comentarios",
                                        ] = (
                                            anterior
                                            + "\n"
                                            + agregado
                                        ).strip()

                                    ids_reordenados = []
                                    if puede_reordenar_tareas:
                                        (
                                            tareas_actualizadas,
                                            ids_reordenados,
                                        ) = reordenar_tarea_en_dataframe(
                                            tareas_actualizadas,
                                            tarea_id,
                                            posicion_deseada,
                                        )

                                    if usar_postgres():
                                        registro_actualizado = tareas_actualizadas.loc[mask].iloc[0].to_dict()
                                        try:
                                            guardar_detalle_tarea_postgres(
                                                get_postgres_engine(), tarea_id,
                                                registro_actualizado, nuevo_estado, nombre_usuario,
                                            )
                                            _limpiar_cache_postgres()
                                        except Exception as exc:
                                            st.error(str(exc))
                                            st.stop()

                                        if ids_reordenados:
                                            with get_postgres_engine().begin() as conn:
                                                conn.execute(
                                                    sql_text(
                                                        'UPDATE "tareas" SET '
                                                        '"posicion_manual" = :orden '
                                                        'WHERE "id" = :tarea_id'
                                                    ),
                                                    [
                                                        {
                                                            "orden": str(indice),
                                                            "tarea_id": tarea_orden_id,
                                                        }
                                                        for indice, tarea_orden_id
                                                        in enumerate(
                                                            ids_reordenados,
                                                            start=1,
                                                        )
                                                    ],
                                                )
                                            _limpiar_cache_postgres()
                                    else:
                                        try:
                                            tareas_actualizadas = generar_recurrencias_desde_edicion(
                                                pd.DataFrame([row]), tareas_actualizadas, nombre_usuario,
                                            )
                                        except RecurrenceDateError as exc:
                                            st.warning(str(exc))
                                            st.stop()
                                        save_csv(tareas_actualizadas, TAREAS_PATH)

                                    st.session_state[
                                        "tarea_abierta_id"
                                    ] = ""

                                    st.success(
                                        "Tarea actualizada."
                                    )
                                    st.rerun()

                            if puede_eliminar_tareas:
                                st.divider()
                                if st.button(
                                    "Duplicar tarjeta",
                                    key=f"duplicar_tarea_{tarea_id}",
                                    use_container_width=True,
                                    help=(
                                        "Crea una copia independiente con "
                                        "los mismos datos y archivos."
                                    ),
                                ):
                                    duplicada, resultado_duplicar = (
                                        duplicar_tarea(row)
                                    )
                                    if duplicada:
                                        st.session_state[
                                            "tarea_abierta_id"
                                        ] = resultado_duplicar
                                        st.success("Tarjeta duplicada.")
                                        st.rerun()
                                    else:
                                        st.error(resultado_duplicar)

                                confirmar_eliminacion = (
                                    st.checkbox(
                                        "Confirmo eliminar esta tarjeta",
                                        key=(
                                            f"confirmar_eliminar_tarea_"
                                            f"{tarea_id}"
                                        ),
                                    )
                                )

                                if st.button(
                                    "Eliminar tarea",
                                    key=(
                                        f"eliminar_tarea_"
                                        f"{tarea_id}"
                                    ),
                                    use_container_width=True,
                                    disabled=(
                                        not confirmar_eliminacion
                                    ),
                                ):
                                    eliminado, mensaje = (
                                        eliminar_tarea(tarea_id)
                                    )

                                    if eliminado:
                                        st.session_state[
                                            "tarea_abierta_id"
                                        ] = ""
                                        st.success(
                                            "Tarea eliminada."
                                        )
                                        st.rerun()
                                    else:
                                        st.error(mensaje)

def _fiscal_timestamp():
    return pd.Timestamp.now(tz="America/Argentina/Buenos_Aires").isoformat()


def _fiscal_moneda(valor):
    numero = float(decimal_ar(valor))
    return f"$ {numero:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


FISCAL_CATEGORIA_ETIQUETAS = {
    "comprobantes_emitidos": "Ventas",
    "comprobantes_recibidos": "Compras",
    "percepciones_iva": "Deducciones IVA",
    "retenciones_iibb": "Retenciones IIBB",
    "percepciones_iibb": "Percepciones IIBB",
    "retenciones_iibb_importacion": "Retenciones IIBB - importación",
    "percepciones_iibb_importacion": "Percepciones IIBB - importación",
    "coeficientes_recaudacion_bancaria": "Coeficientes SIRCREB/SIRCUPA",
    "cm05_anual": "CM05 anual",
    "constancia_arca": "Constancia ARCA",
    "constancia_iibb": "Constancia IIBB",
    "ddjj_iva": "DDJJ IVA",
    "libro_iva_digital": "Libro IVA Digital F.2083",
    "ddjj_iibb": "DDJJ IIBB",
    "vep": "VEP",
    "respaldo": "Otro respaldo",
}


def _fiscal_categoria_visible(valor):
    texto = str(valor or "")
    return FISCAL_CATEGORIA_ETIQUETAS.get(texto, texto.replace("_", " ").title())


@st.cache_data(ttl=60, show_spinner=False)
def leer_postgres_fiscal_filtrado_cacheada(
    tabla, columnas_tuple, cliente="", periodo_id="",
):
    columnas = list(columnas_tuple)
    condiciones = []
    parametros = {}
    if cliente:
        condiciones.append('"cliente" = :cliente')
        parametros["cliente"] = str(cliente)
    if periodo_id:
        condiciones.append('"periodo_id" = :periodo_id')
        parametros["periodo_id"] = str(periodo_id)
    where = f" WHERE {' AND '.join(condiciones)}" if condiciones else ""
    with get_postgres_engine().connect() as conn:
        df = pd.read_sql(
            sql_text(f'SELECT {_sql_cols(columnas)} FROM "{tabla}"{where}'),
            conn,
            params=parametros,
        ).fillna("")
    return normalizar_df_para_columnas(df, columnas)


@st.cache_data(ttl=60, show_spinner=False)
def cargar_contexto_fiscal_postgres_cacheado(
    cliente, periodo_id, periodo_aplicacion,
):
    """Trae el expediente visible en un solo viaje, sin blobs de archivos."""
    columnas_archivos = [col for col in FISCAL_ARCHIVO_COLUMNAS if col != "contenido_base64"]

    def agregado(tabla, columnas, condicion):
        return (
            "COALESCE((SELECT jsonb_agg(to_jsonb(fila)) FROM ("
            f"SELECT {_sql_cols(columnas)} FROM \"{tabla}\" WHERE {condicion}"
            ") AS fila), '[]'::jsonb)"
        )

    consulta = sql_text(
        "SELECT "
        + agregado("fiscal_clientes", FISCAL_CLIENTE_COLUMNAS, '"cliente" = :cliente') + " AS perfil, "
        + agregado("fiscal_archivos", columnas_archivos, '"periodo_id" = :periodo_id') + " AS documentos, "
        + agregado("fiscal_movimientos", MOVIMIENTO_COLUMNAS, '"periodo_id" = :periodo_id') + " AS movimientos, "
        + agregado(
            "fiscal_cm05_coeficientes", FISCAL_CM05_COEFICIENTE_COLUMNAS,
            '"cliente" = :cliente AND "periodo_aplicacion" = :periodo_aplicacion',
        ) + " AS cm05"
    )
    with get_postgres_engine().connect() as conn:
        fila = conn.execute(
            consulta,
            {
                "cliente": str(cliente), "periodo_id": str(periodo_id),
                "periodo_aplicacion": str(periodo_aplicacion),
            },
        ).mappings().one()

    def dataframe(clave, columnas):
        valor = fila.get(clave) or []
        return normalizar_df_para_columnas(pd.DataFrame(valor), columnas)

    return {
        "perfil": dataframe("perfil", FISCAL_CLIENTE_COLUMNAS),
        "documentos": dataframe("documentos", columnas_archivos),
        "movimientos": dataframe("movimientos", MOVIMIENTO_COLUMNAS),
        "cm05": dataframe("cm05", FISCAL_CM05_COEFICIENTE_COLUMNAS),
    }


def _cargar_tabla_fiscal(path, columnas, cliente="", periodo_id=""):
    asegurar_tablas_fiscales()
    tabla = tabla_postgres_para_path(path)
    if usar_postgres() and tabla and periodo_id:
        try:
            return leer_postgres_fiscal_filtrado_cacheada(
                tabla, tuple(columnas), str(cliente or ""), str(periodo_id),
            ).copy()
        except Exception:
            LOGGER.exception("No se pudo filtrar la tabla fiscal %s", tabla)
    df = read_csv_cliente(path, columnas, cliente) if cliente else read_csv(path, columnas)
    if periodo_id and "periodo_id" in df.columns:
        df = df[df["periodo_id"].astype(str).eq(str(periodo_id))].copy()
    return df


def _upsert_tabla_fiscal(path, columnas, registro):
    asegurar_tablas_fiscales()
    tabla = tabla_postgres_para_path(path)
    limpio = {col: _normalizar_valor_postgres(registro.get(col, "")) for col in columnas}
    if usar_postgres() and tabla:
        columnas_sql = _sql_cols(columnas)
        valores_sql = ", ".join(f":{col}" for col in columnas)
        cambios_sql = ", ".join(
            f'"{col}" = EXCLUDED."{col}"' for col in columnas if col != "id"
        )
        with get_postgres_engine().begin() as conn:
            conn.execute(
                sql_text(
                    f'INSERT INTO "{tabla}" ({columnas_sql}) VALUES ({valores_sql}) '
                    f'ON CONFLICT ("id") DO UPDATE SET {cambios_sql}'
                ),
                limpio,
            )
        _limpiar_cache_postgres()
        return
    df = _cargar_tabla_fiscal(path, columnas)
    nuevo = pd.DataFrame([limpio])
    if not df.empty:
        df = df[~df["id"].astype(str).eq(str(registro["id"]))]
    save_csv(pd.concat([df, nuevo], ignore_index=True), path)


def _json_fiscal(valor):
    """Serializa snapshots fiscales sin perder importes Decimal ni fechas."""
    return json.dumps(valor, ensure_ascii=False, default=str)


def cargar_papeles_fiscales(periodo_id, cliente="", impuesto=""):
    papeles = _cargar_tabla_fiscal(
        FISCAL_PAPELES_PATH, FISCAL_PAPEL_COLUMNAS, cliente, periodo_id,
    )
    if impuesto and not papeles.empty:
        papeles = papeles[papeles["impuesto"].astype(str).eq(str(impuesto))].copy()
    if not papeles.empty:
        papeles["version_num"] = pd.to_numeric(papeles["version"], errors="coerce").fillna(0)
        papeles = papeles.sort_values(["version_num", "fecha_guardado"], ascending=False)
    return papeles


def guardar_version_papel_fiscal(
    cliente, periodo, periodo_id, impuesto, datos, fuente_oficial=None,
    observaciones="",
):
    existentes = cargar_papeles_fiscales(periodo_id, cliente, impuesto)
    version = 1
    if not existentes.empty:
        version = int(pd.to_numeric(existentes["version"], errors="coerce").fillna(0).max()) + 1
    registro = {
        "id": f"FPAP-{uuid.uuid4().hex}", "periodo_id": str(periodo_id),
        "cliente": str(cliente), "periodo": str(periodo), "impuesto": str(impuesto),
        "version": str(version), "estado": "Borrador", "datos_json": _json_fiscal(datos),
        "fuente_oficial_json": _json_fiscal(fuente_oficial or {}),
        "fecha_guardado": _fiscal_timestamp(),
        "guardado_por": st.session_state.get("username", ""),
        "fecha_autorizacion": "", "autorizado_por": "",
        "observaciones": str(observaciones or ""),
    }
    _upsert_tabla_fiscal(FISCAL_PAPELES_PATH, FISCAL_PAPEL_COLUMNAS, registro)
    return registro


def autorizar_papel_fiscal(papel_id, periodo_id, cliente, impuesto):
    """Deja una única versión autorizada por impuesto y período."""
    papeles = cargar_papeles_fiscales(periodo_id, cliente, impuesto)
    if papeles.empty or str(papel_id) not in set(papeles["id"].astype(str)):
        raise ValueError("No se encontró el papel de trabajo seleccionado.")
    usuario = st.session_state.get("username", "")
    ahora = _fiscal_timestamp()
    for _, fila in papeles.iterrows():
        registro = {col: fila.get(col, "") for col in FISCAL_PAPEL_COLUMNAS}
        if str(registro["id"]) == str(papel_id):
            registro.update(
                estado="Autorizado", fecha_autorizacion=ahora,
                autorizado_por=usuario,
            )
        elif str(registro.get("estado", "")) == "Autorizado":
            registro.update(estado="Reemplazado", fecha_autorizacion="", autorizado_por="")
        _upsert_tabla_fiscal(FISCAL_PAPELES_PATH, FISCAL_PAPEL_COLUMNAS, registro)


def ultimo_papel_autorizado(periodo_id, cliente, impuesto):
    papeles = cargar_papeles_fiscales(periodo_id, cliente, impuesto)
    if papeles.empty:
        return {}
    autorizados = papeles[papeles["estado"].astype(str).eq("Autorizado")]
    return autorizados.iloc[0].to_dict() if not autorizados.empty else {}


def _resumen_libro_iva_local(movimientos):
    """Cuadro comparable con el F.2083 sin depender de imports nuevos al recargar."""
    if movimientos is None or movimientos.empty:
        movimientos = pd.DataFrame(columns=MOVIMIENTO_COLUMNAS)
    base = movimientos.copy()
    clase = base.get("clase", pd.Series("", index=base.index)).astype(str)
    impuesto = base.get("impuesto", pd.Series("", index=base.index)).astype(str)
    tipo = base.get("tipo_comprobante", pd.Series("", index=base.index)).astype(str).str.casefold()
    es_nc = tipo.str.contains(r"nota\s+de\s+cr[eé]dito|\bnc\b", regex=True, na=False)
    ventas = impuesto.eq("IVA") & clase.eq("emitido")
    compras = impuesto.eq("IVA") & clase.eq("recibido")

    def suma(mascara, columna):
        if columna not in base.columns:
            return Decimal("0.00")
        return sum((decimal_ar(v) for v in base.loc[mascara, columna]), Decimal("0.00"))

    residual = base.apply(
        lambda fila: max(
            decimal_ar(fila.get("total", 0)) - decimal_ar(fila.get("neto_gravado", 0))
            - decimal_ar(fila.get("iva", 0)) - decimal_ar(fila.get("otros_tributos", 0)),
            Decimal("0.00"),
        ), axis=1,
    ) if not base.empty else pd.Series(dtype=object)

    def bloque(mascara, exento=True):
        return {
            "neto": suma(mascara, "neto_gravado"),
            "exento": sum(residual.loc[mascara], Decimal("0.00")) if exento and len(residual) else Decimal("0.00"),
            "iva": suma(mascara, "iva"),
        }

    compras_operaciones = compras & ~es_nc
    return {
        "ventas": bloque(ventas & ~es_nc),
        "nc_ventas": bloque(ventas & es_nc),
        "exportaciones": Decimal("0.00"),
        "compras": bloque(compras_operaciones, exento=False),
        "nc_compras": bloque(compras & es_nc),
        "compras_sin_credito": (
            sum(residual.loc[compras_operaciones], Decimal("0.00")) if len(residual) else Decimal("0.00")
        ),
    }


def _actualizar_resumen_archivo_fiscal(archivo_id, resumen):
    texto_resumen = _json_fiscal(resumen)
    if usar_postgres():
        with get_postgres_engine().begin() as conn:
            conn.execute(
                sql_text('UPDATE "fiscal_archivos" SET "resumen_json" = :resumen WHERE "id" = :id'),
                {"resumen": texto_resumen, "id": str(archivo_id)},
            )
        _limpiar_cache_postgres()
        return
    archivos = read_csv(FISCAL_ARCHIVOS_PATH, FISCAL_ARCHIVO_COLUMNAS)
    mascara = archivos["id"].astype(str).eq(str(archivo_id))
    if mascara.any():
        archivos.loc[mascara, "resumen_json"] = texto_resumen
        save_csv(archivos, FISCAL_ARCHIVOS_PATH)


def cargar_perfil_fiscal(cliente, *, fresh=False):
    if fresh and usar_postgres():
        # Master editor must not show a process-wide cached row after a
        # committed change. Same exact already-authorized selected account.
        asegurar_tablas_fiscales()
        df = leer_postgres_cliente_actual("fiscal_clientes", tuple(FISCAL_CLIENTE_COLUMNAS), str(cliente))
    else:
        df = _cargar_tabla_fiscal(FISCAL_CLIENTES_PATH, FISCAL_CLIENTE_COLUMNAS, cliente)
    if df.empty:
        return {col: "" for col in FISCAL_CLIENTE_COLUMNAS}
    return df.iloc[-1].to_dict()


def cargar_periodo_fiscal(cliente, periodo):
    df = _cargar_tabla_fiscal(FISCAL_PERIODOS_PATH, FISCAL_PERIODO_COLUMNAS, cliente)
    encontrados = df[df["periodo"].astype(str).eq(str(periodo))]
    if encontrados.empty:
        registro = {col: "" for col in FISCAL_PERIODO_COLUMNAS}
        anteriores = df[df["periodo"].astype(str).lt(str(periodo))].copy()
        anterior = anteriores.sort_values("periodo").iloc[-1].to_dict() if not anteriores.empty else {}
        registro.update(
            id=id_periodo_fiscal(cliente, periodo), cliente=str(cliente), periodo=str(periodo),
            estado="Borrador", fecha_actualizacion=_fiscal_timestamp(),
            actualizado_por=st.session_state.get("username", ""),
            iva_saldo_tecnico_anterior=anterior.get("iva_saldo_tecnico_favor", ""),
            iva_saldo_libre_anterior=anterior.get("iva_saldo_libre_favor", ""),
            iibb_saldo_favor_anterior=anterior.get("iibb_saldo_favor", ""),
        )
        return registro
    return encontrados.iloc[-1].to_dict()


def cargar_archivos_fiscales(periodo_id, cliente=""):
    columnas_meta = [col for col in FISCAL_ARCHIVO_COLUMNAS if col != "contenido_base64"]
    asegurar_tablas_fiscales()
    if usar_postgres():
        with get_postgres_engine().connect() as conn:
            return pd.read_sql(
                sql_text(
                    'SELECT "id", "periodo_id", "cliente", "periodo", "categoria", '
                    '"familia", "nombre", "tipo", "tamano", "sha256", '
                    '"visible_cliente", "fecha_carga", "cargado_por", "advertencias" '
                    ', "resumen_json" '
                    'FROM "fiscal_archivos" WHERE "periodo_id" = :periodo_id '
                    'ORDER BY "fecha_carga" DESC'
                ),
                conn,
                params={"periodo_id": str(periodo_id)},
            ).fillna("")
    df = read_csv(FISCAL_ARCHIVOS_PATH, FISCAL_ARCHIVO_COLUMNAS)
    if df.empty:
        return pd.DataFrame(columns=columnas_meta)
    return df[df["periodo_id"].astype(str).eq(str(periodo_id))][columnas_meta].copy()


@st.cache_data(ttl=600, show_spinner=False)
def cargar_archivo_fiscal(archivo_id, periodo_id):
    asegurar_tablas_fiscales()
    if usar_postgres():
        with get_postgres_engine().connect() as conn:
            fila = conn.execute(
                sql_text(
                    'SELECT "nombre", "tipo", "contenido_base64" FROM "fiscal_archivos" '
                    'WHERE "id" = :id AND "periodo_id" = :periodo_id LIMIT 1'
                ),
                {"id": str(archivo_id), "periodo_id": str(periodo_id)},
            ).mappings().first()
        return dict(fila) if fila else {}
    df = read_csv(FISCAL_ARCHIVOS_PATH, FISCAL_ARCHIVO_COLUMNAS)
    encontrados = df[
        df["id"].astype(str).eq(str(archivo_id))
        & df["periodo_id"].astype(str).eq(str(periodo_id))
    ]
    return encontrados.iloc[0].to_dict() if not encontrados.empty else {}


def guardar_coeficientes_cm05(cliente, archivo_id, cm05):
    ejercicio = str(cm05.get("ejercicio", "")).strip()
    coeficientes = list(cm05.get("coeficientes", []))
    total = sum(
        (decimal_ar(fila.get("coeficiente_unificado", 0)) for fila in coeficientes),
        decimal_ar(0),
    )
    if not ejercicio or not coeficientes:
        return 0
    if abs(total - decimal_ar(1)) > decimal_ar("0.0001"):
        raise ValueError(
            f"El CM05 {ejercicio} no es consistente: los coeficientes suman {total:.4f}."
        )
    ahora = _fiscal_timestamp()
    usuario = st.session_state.get("username", "")
    filas = []
    for fila in coeficientes:
        codigo = str(fila.get("codigo", "")).strip()
        identidad = hashlib.sha256(
            f"{cliente}|{ejercicio}|{codigo}".encode("utf-8")
        ).hexdigest()[:24]
        filas.append({
            "id": f"FCM05-{identidad}", "cliente": str(cliente),
            "cuit": str(cm05.get("cuit", "")), "ejercicio": ejercicio,
            "periodo_aplicacion": str(cm05.get("periodo_aplicacion", "")),
            "codigo": codigo, "jurisdiccion": str(fila.get("jurisdiccion", "")),
            "coeficiente_ingresos": str(fila.get("coeficiente_ingresos", "")),
            "coeficiente_gastos": str(fila.get("coeficiente_gastos", "")),
            "coeficiente_unificado": str(fila.get("coeficiente_unificado", "")),
            "archivo_id": str(archivo_id), "fecha_carga": ahora,
            "cargado_por": usuario,
        })

    asegurar_tablas_fiscales()
    if usar_postgres():
        columnas = list(filas[0].keys())
        with get_postgres_engine().begin() as conn:
            conn.execute(
                sql_text(
                    'DELETE FROM "fiscal_cm05_coeficientes" '
                    'WHERE "cliente" = :cliente AND "ejercicio" = :ejercicio'
                ),
                {"cliente": str(cliente), "ejercicio": ejercicio},
            )
            conn.execute(
                sql_text(
                    f'INSERT INTO "fiscal_cm05_coeficientes" ({_sql_cols(columnas)}) '
                    f'VALUES ({", ".join(f":{columna}" for columna in columnas)})'
                ),
                filas,
            )
        _limpiar_cache_postgres()
        return len(filas)
    actuales = read_csv(FISCAL_CM05_COEFICIENTES_PATH, FISCAL_CM05_COEFICIENTE_COLUMNAS)
    mascara = (
        actuales["cliente"].astype(str).eq(str(cliente))
        & actuales["ejercicio"].astype(str).eq(ejercicio)
    ) if not actuales.empty else pd.Series(False, index=actuales.index)
    save_csv(
        pd.concat([actuales[~mascara], pd.DataFrame(filas)], ignore_index=True),
        FISCAL_CM05_COEFICIENTES_PATH,
    )
    return len(filas)


def cargar_coeficientes_cm05(cliente, periodo_aplicacion=""):
    df = _cargar_tabla_fiscal(
        FISCAL_CM05_COEFICIENTES_PATH,
        FISCAL_CM05_COEFICIENTE_COLUMNAS,
        cliente,
    )
    if periodo_aplicacion and not df.empty:
        df = df[df["periodo_aplicacion"].astype(str).eq(str(periodo_aplicacion))].copy()
    return df


def _preparar_movimientos_periodo_carga(movimientos, periodo):
    """Filtro local para soportar despliegues Streamlit con recarga en caliente."""
    if movimientos is None or movimientos.empty:
        return pd.DataFrame(columns=MOVIMIENTO_COLUMNAS), 0, 0
    base = movimientos.copy()
    cantidad_original = len(base)
    base = base.drop_duplicates(subset=["id"], keep="first")
    duplicados = cantidad_original - len(base)

    def periodo_fecha(valor):
        texto = str(valor or "").strip()
        iso = re.match(r"^(20\d{2})-(0[1-9]|1[0-2])-", texto)
        if iso:
            return f"{iso.group(1)}-{iso.group(2)}"
        fecha = pd.to_datetime(texto, errors="coerce", dayfirst=True)
        return "" if pd.isna(fecha) else fecha.strftime("%Y-%m")

    periodos_fecha = base.get(
        "fecha", pd.Series("", index=base.index),
    ).apply(periodo_fecha)
    fuera = periodos_fecha.ne("") & periodos_fecha.ne(str(periodo))
    excluidos = int(fuera.sum())
    return base[~fuera].reset_index(drop=True), excluidos, duplicados


def guardar_lote_fiscal(cliente, periodo, periodo_id, archivos):
    archivos = list(archivos or [])
    if not archivos:
        raise ValueError("Seleccioná al menos un archivo.")
    if len(archivos) > FISCAL_ARCHIVOS_MAX_POR_CARGA:
        raise ValueError(f"Podés cargar hasta {FISCAL_ARCHIVOS_MAX_POR_CARGA} archivos por vez.")

    existentes_meta = cargar_archivos_fiscales(periodo_id, cliente)
    hashes_existentes = set(existentes_meta.get("sha256", pd.Series(dtype=str)).astype(str))
    archivos_por_hash = dict(zip(
        existentes_meta.get("sha256", pd.Series(dtype=str)).astype(str),
        existentes_meta.get("id", pd.Series(dtype=str)).astype(str),
    ))
    preparados = []
    analisis = []
    omitidos = []
    avisos_periodo = []
    hashes_lote = set(hashes_existentes)
    bytes_lote = 0
    for entrada in archivos:
        if isinstance(entrada, tuple):
            archivo, categoria_hint = entrada
        else:
            archivo, categoria_hint = entrada, ""
        contenido = archivo.getvalue()
        bytes_lote += len(contenido)
        if bytes_lote > FISCAL_ARCHIVOS_MAX_TOTAL_BYTES:
            raise ValueError("El lote supera 80 MB. Dividilo en dos procesamientos.")
        if len(contenido) > FISCAL_ARCHIVO_MAX_BYTES:
            raise ValueError(f'"{archivo.name}" supera el límite de 15 MB.')
        huella = hashlib.sha256(contenido).hexdigest()
        if huella in hashes_lote and huella not in hashes_existentes:
            omitidos.append(str(archivo.name))
            continue
        resultado = analizar_archivo_fiscal(
            str(archivo.name), contenido, categoria_hint=categoria_hint,
        )
        movimientos_filtrados, excluidos, duplicados = _preparar_movimientos_periodo_carga(
            resultado.get("movimientos"), periodo,
        )
        resultado["movimientos"] = movimientos_filtrados
        if excluidos:
            mensaje = (
                f'"{archivo.name}" contiene {excluidos} movimiento(s) de otro período. '
                f"No se incluyeron en {periodo}."
            )
            resultado.setdefault("advertencias", []).append(mensaje)
            avisos_periodo.append(mensaje)
            if movimientos_filtrados.empty:
                avisos_periodo.append(
                    f'"{archivo.name}" no contiene movimientos correspondientes a {periodo}. '
                    "Revisá el período seleccionado o elegí el archivo correcto."
                )
        if duplicados:
            resultado.setdefault("advertencias", []).append(
                f"Se omitieron {duplicados} movimiento(s) duplicados."
            )
        if huella in hashes_existentes:
            omitidos.append(str(archivo.name))
            resultado["archivo_id"] = archivos_por_hash.get(huella, "")
            if resultado.get("libro_iva") and resultado["archivo_id"]:
                _actualizar_resumen_archivo_fiscal(
                    resultado["archivo_id"], resultado["libro_iva"],
                )
            analisis.append(resultado)
            continue
        hashes_lote.add(huella)
        archivo_id = f"FARC-{uuid.uuid4().hex}"
        preparados.append({
            "id": archivo_id,
            "periodo_id": str(periodo_id),
            "cliente": str(cliente),
            "periodo": str(periodo),
            "categoria": resultado["categoria"],
            "familia": resultado["familia"],
            "nombre": str(archivo.name),
            "tipo": str(archivo.type or "application/octet-stream"),
            "tamano": len(contenido),
            "sha256": huella,
            "contenido_base64": base64.b64encode(contenido).decode("ascii"),
            "visible_cliente": "Sí" if resultado["categoria"] in {"vep", "acuse", "comprobante_pago"} else "No",
            "fecha_carga": _fiscal_timestamp(),
            "cargado_por": st.session_state.get("username", ""),
            "advertencias": " ".join(resultado.get("advertencias", [])),
            "resumen_json": json.dumps(
                resultado.get("libro_iva", {}), ensure_ascii=False,
            ),
        })
        resultado["archivo_id"] = archivo_id
        analisis.append(resultado)

    if not preparados and not analisis:
        return 0, 0, omitidos, avisos_periodo

    asegurar_tablas_fiscales()
    if preparados and usar_postgres():
        insertar_postgres_registros("fiscal_archivos", preparados)
    elif preparados:
        actuales = read_csv(FISCAL_ARCHIVOS_PATH, FISCAL_ARCHIVO_COLUMNAS)
        save_csv(pd.concat([actuales, pd.DataFrame(preparados)], ignore_index=True), FISCAL_ARCHIVOS_PATH)

    for resultado in analisis:
        if resultado.get("cm05"):
            guardar_coeficientes_cm05(
                cliente,
                resultado.get("archivo_id", ""),
                resultado["cm05"],
            )

    elegidos = seleccionar_fuentes_calculo(analisis)
    nuevos_movimientos = []
    for indice, resultado in enumerate(analisis):
        if indice not in elegidos:
            continue
        for registro in resultado["movimientos"].to_dict("records"):
            registro["id"] = "FMOV-" + hashlib.sha256(
                f"{cliente}|{periodo}|{registro.get('id', '')}".encode("utf-8")
            ).hexdigest()[:28]
            registro.update(
                periodo_id=str(periodo_id), cliente=str(cliente), periodo=str(periodo),
                archivo_id=resultado["archivo_id"],
            )
            nuevos_movimientos.append({col: registro.get(col, "") for col in MOVIMIENTO_COLUMNAS})

    nuevos_movimientos = list({
        str(item["id"]): item for item in nuevos_movimientos
    }.values())

    if nuevos_movimientos:
        if usar_postgres():
            existentes = _cargar_tabla_fiscal(
                FISCAL_MOVIMIENTOS_PATH, MOVIMIENTO_COLUMNAS, cliente, periodo_id,
            )
            ids_existentes = set(existentes.get("id", pd.Series(dtype=str)).astype(str))
            por_insertar = [item for item in nuevos_movimientos if str(item["id"]) not in ids_existentes]
            insertar_postgres_registros(
                "fiscal_movimientos", por_insertar, ignorar_conflictos=True,
            )
        else:
            actuales = _cargar_tabla_fiscal(FISCAL_MOVIMIENTOS_PATH, MOVIMIENTO_COLUMNAS)
            combinados = pd.concat([actuales, pd.DataFrame(nuevos_movimientos)], ignore_index=True)
            combinados = combinados.drop_duplicates(subset=["id"], keep="first")
            save_csv(combinados, FISCAL_MOVIMIENTOS_PATH)

    perfil = cargar_perfil_fiscal(cliente)
    detectado = {}
    for resultado in analisis:
        detectado.update(resultado.get("perfil", {}))
    if detectado:
        perfil.update({campo: valor for campo, valor in detectado.items() if valor and not str(perfil.get(campo, "")).strip()})
        perfil.update(
            id=perfil.get("id") or f"FCLI-{uuid.uuid4().hex}", cliente=cliente,
            fecha_actualizacion=_fiscal_timestamp(),
            actualizado_por=st.session_state.get("username", ""),
        )
        _upsert_tabla_fiscal(FISCAL_CLIENTES_PATH, FISCAL_CLIENTE_COLUMNAS, perfil)

    if nuevos_movimientos:
        asientos_generados = _sincronizar_asientos_comprobantes(
            cliente, periodo, periodo_id,
        )
        if asientos_generados > 0:
            avisos_periodo.append(
                f"Se generaron {asientos_generados} asiento(s) contable(s) en borrador desde compras y ventas."
            )
        elif asientos_generados < 0:
            avisos_periodo.append(
                "Los comprobantes de ARCA se incorporaron como control contra la gestión diaria. "
                "No se generaron asientos duplicados."
            )

    cargar_archivo_fiscal.clear()
    registrar_actividad("cargar", "liquidaciones", periodo_id, f"{len(preparados)} archivo(s), {len(nuevos_movimientos)} movimiento(s)")
    return len(preparados), len(nuevos_movimientos), omitidos, avisos_periodo


def _guardar_movimientos_periodo(periodo_id, movimientos):
    if usar_postgres():
        asegurar_tablas_fiscales()
        parametros = [
            {
                "id": str(fila["id"]),
                "computado": str(fila.get("computado", "Sí")),
                "periodo_id": str(periodo_id),
            }
            for _, fila in movimientos.iterrows()
        ]
        with get_postgres_engine().begin() as conn:
            conn.execute(
                sql_text(
                    'UPDATE "fiscal_movimientos" SET "computado" = :computado '
                    'WHERE "id" = :id AND "periodo_id" = :periodo_id'
                ),
                parametros,
            )
        _limpiar_cache_postgres()
        return
    todos = _cargar_tabla_fiscal(FISCAL_MOVIMIENTOS_PATH, MOVIMIENTO_COLUMNAS)
    otros = todos[~todos["periodo_id"].astype(str).eq(str(periodo_id))]
    save_csv(pd.concat([otros, movimientos[MOVIMIENTO_COLUMNAS]], ignore_index=True), FISCAL_MOVIMIENTOS_PATH)


def _fecha_fiscal(valor):
    fecha = pd.to_datetime(valor, errors="coerce")
    return date.today() if pd.isna(fecha) else fecha.date()


def _registrar_ajuste_fiscal(periodo_id, cliente, periodo, impuesto, concepto, anterior, nuevo, observacion):
    if decimal_ar(anterior) == decimal_ar(nuevo):
        return
    registro = {
        "id": f"FAJU-{uuid.uuid4().hex}",
        "periodo_id": str(periodo_id),
        "cliente": str(cliente),
        "periodo": str(periodo),
        "impuesto": str(impuesto),
        "concepto": str(concepto),
        "importe": str(nuevo),
        "observacion": (
            f"Valor anterior: {decimal_ar(anterior):.2f}. "
            f"Nuevo valor: {decimal_ar(nuevo):.2f}. {str(observacion or '').strip()}"
        ).strip(),
        "fecha_carga": _fiscal_timestamp(),
        "cargado_por": st.session_state.get("username", ""),
    }
    if usar_postgres():
        asegurar_tablas_fiscales()
        insertar_postgres_registros("fiscal_ajustes", [registro])
    else:
        ajustes = read_csv(FISCAL_AJUSTES_PATH, FISCAL_AJUSTE_COLUMNAS)
        save_csv(pd.concat([ajustes, pd.DataFrame([registro])], ignore_index=True), FISCAL_AJUSTES_PATH)


JURISDICCIONES_CONVENIO = [
    ("901", "CABA"), ("902", "Buenos Aires"), ("903", "Catamarca"),
    ("904", "Córdoba"), ("905", "Corrientes"), ("906", "Chaco"),
    ("907", "Chubut"), ("908", "Entre Ríos"), ("909", "Formosa"),
    ("910", "Jujuy"), ("911", "La Pampa"), ("912", "La Rioja"),
    ("913", "Mendoza"), ("914", "Misiones"), ("915", "Neuquén"),
    ("916", "Río Negro"), ("917", "Salta"), ("918", "San Juan"),
    ("919", "San Luis"), ("920", "Santa Cruz"), ("921", "Santa Fe"),
    ("922", "Santiago del Estero"), ("923", "Tierra del Fuego"),
    ("924", "Tucumán"),
]


def cargar_iibb_jurisdicciones(periodo_id, cliente=""):
    return _cargar_tabla_fiscal(
        FISCAL_IIBB_JURISDICCIONES_PATH,
        FISCAL_IIBB_JURISDICCION_COLUMNAS,
        cliente,
        periodo_id,
    )


def _total_coeficientes_convenio(detalle):
    if detalle is None or detalle.empty:
        return decimal_ar(0)
    unicos = detalle.copy()
    unicos["_clave_coef"] = unicos.apply(
        lambda fila: str(fila.get("codigo", "") or fila.get("jurisdiccion", "")),
        axis=1,
    )
    unicos = unicos.drop_duplicates("_clave_coef", keep="first")
    return sum(
        (decimal_ar(valor) for valor in unicos["coeficiente"]),
        decimal_ar(0),
    )


def _plantilla_iibb_convenio(actividad=""):
    return pd.DataFrame([
        {
            "codigo": codigo,
            "jurisdiccion": nombre,
            "actividad": str(actividad or ""),
            "base_actividad": "",
            "coeficiente": 0.0,
            "alicuota": 0.0,
            "retenciones": 0.0,
            "percepciones": 0.0,
            "recaudaciones_bancarias": 0.0,
            "saldo_favor_anterior": 0.0,
            "otros_creditos": 0.0,
            "valores_suman": 0.0,
        }
        for codigo, nombre in JURISDICCIONES_CONVENIO
    ])


def _plantilla_iibb_convenio_con_arrastre(cliente, periodo, actividad=""):
    historico = _cargar_tabla_fiscal(
        FISCAL_IIBB_JURISDICCIONES_PATH,
        FISCAL_IIBB_JURISDICCION_COLUMNAS,
        cliente,
    )
    anteriores = historico[historico["periodo"].astype(str).lt(str(periodo))].copy() if not historico.empty else historico
    if anteriores.empty:
        plantilla = _plantilla_iibb_convenio(actividad)
    else:
        periodo_anterior = anteriores["periodo"].astype(str).max()
        plantilla = anteriores[anteriores["periodo"].astype(str).eq(periodo_anterior)].copy()
    columnas = [
        "codigo", "jurisdiccion", "actividad", "base_actividad", "coeficiente",
        "alicuota", "retenciones", "percepciones", "recaudaciones_bancarias",
        "saldo_favor_anterior", "otros_creditos", "valores_suman",
    ]
    plantilla["base_actividad"] = ""
    if "saldo_favor" in plantilla.columns:
        plantilla["saldo_favor_anterior"] = plantilla["saldo_favor"]
    for columna in [
        "retenciones", "percepciones", "recaudaciones_bancarias",
        "otros_creditos", "valores_suman",
    ]:
        plantilla[columna] = 0
    cm05 = cargar_coeficientes_cm05(cliente, periodo_aplicacion_cm05(str(periodo)))
    if not cm05.empty:
        mapa_coeficientes = dict(zip(
            cm05["codigo"].astype(str),
            cm05["coeficiente_unificado"].astype(str),
        ))
        plantilla["coeficiente"] = plantilla.apply(
            lambda fila: mapa_coeficientes.get(str(fila.get("codigo", "")), fila.get("coeficiente", 0)),
            axis=1,
        )
    return plantilla.reindex(columns=columnas)


def guardar_iibb_jurisdicciones(periodo_id, cliente, periodo, calculo):
    filas = []
    ahora = _fiscal_timestamp()
    usuario = st.session_state.get("username", "")
    for indice, item in enumerate(calculo.get("detalle", [])):
        codigo = str(item.get("codigo", "")).strip()
        identidad = hashlib.sha256(
            f"{periodo_id}|{indice}|{codigo}|{item.get('actividad', '')}".encode("utf-8")
        ).hexdigest()[:20]
        filas.append({
            columna: str(item.get(columna, ""))
            for columna in FISCAL_IIBB_JURISDICCION_COLUMNAS
        })
        filas[-1].update({
            "id": f"FIIBB-{identidad}",
            "periodo_id": str(periodo_id), "cliente": str(cliente),
            "periodo": str(periodo), "fecha_actualizacion": ahora,
            "actualizado_por": usuario,
        })

    asegurar_tablas_fiscales()
    if usar_postgres():
        with get_postgres_engine().begin() as conn:
            conn.execute(
                sql_text(
                    'DELETE FROM "fiscal_iibb_jurisdicciones" '
                    'WHERE "periodo_id" = :periodo_id'
                ),
                {"periodo_id": str(periodo_id)},
            )
            if filas:
                columnas = list(filas[0].keys())
                conn.execute(
                    sql_text(
                        f'INSERT INTO "fiscal_iibb_jurisdicciones" ({_sql_cols(columnas)}) '
                        f'VALUES ({", ".join(f":{columna}" for columna in columnas)})'
                    ),
                    [
                        {columna: _normalizar_valor_postgres(fila.get(columna, "")) for columna in columnas}
                        for fila in filas
                    ],
                )
        _limpiar_cache_postgres()
        return
    actuales = read_csv(
        FISCAL_IIBB_JURISDICCIONES_PATH,
        FISCAL_IIBB_JURISDICCION_COLUMNAS,
    )
    actuales = actuales[~actuales["periodo_id"].astype(str).eq(str(periodo_id))]
    save_csv(pd.concat([actuales, pd.DataFrame(filas)], ignore_index=True), FISCAL_IIBB_JURISDICCIONES_PATH)


def cargar_iibb_actividades(periodo_id, cliente=""):
    return _cargar_tabla_fiscal(
        FISCAL_IIBB_ACTIVIDADES_PATH, FISCAL_IIBB_ACTIVIDAD_COLUMNAS,
        cliente, periodo_id,
    )


def _plantilla_iibb_local(perfil, base_sugerida):
    actividades = [
        item.strip() for item in re.split(r"[;\n]+", str(perfil.get("actividades", "")))
        if item.strip()
    ]
    if not actividades:
        actividades = [str(perfil.get("actividad_principal", "") or "Actividad principal")]
    return pd.DataFrame([
        {
            "codigo": "", "actividad": actividad, "tratamiento": "Gravada",
            "base_imponible": float(decimal_ar(base_sugerida)) if indice == 0 else 0.0,
            "alicuota": float(decimal_ar(perfil.get("alicuota_iibb", 0))),
        }
        for indice, actividad in enumerate(actividades)
    ])


def guardar_iibb_actividades(periodo_id, cliente, periodo, calculo):
    ahora = _fiscal_timestamp()
    usuario = st.session_state.get("username", "")
    filas = []
    for indice, item in enumerate(calculo.get("detalle", [])):
        identidad = hashlib.sha256(
            f"{periodo_id}|{indice}|{item.get('codigo', '')}|{item.get('actividad', '')}".encode("utf-8")
        ).hexdigest()[:20]
        fila = {col: str(item.get(col, "")) for col in FISCAL_IIBB_ACTIVIDAD_COLUMNAS}
        fila.update({
            "id": f"FIACT-{identidad}", "periodo_id": str(periodo_id),
            "cliente": str(cliente), "periodo": str(periodo),
            "fecha_actualizacion": ahora, "actualizado_por": usuario,
        })
        filas.append(fila)
    asegurar_tablas_fiscales()
    if usar_postgres():
        with get_postgres_engine().begin() as conn:
            conn.execute(sql_text(
                'DELETE FROM "fiscal_iibb_actividades" WHERE "periodo_id" = :periodo_id'
            ), {"periodo_id": str(periodo_id)})
            if filas:
                columnas = list(filas[0].keys())
                conn.execute(sql_text(
                    f'INSERT INTO "fiscal_iibb_actividades" ({_sql_cols(columnas)}) '
                    f'VALUES ({", ".join(f":{col}" for col in columnas)})'
                ), filas)
        _limpiar_cache_postgres()
        return
    actuales = read_csv(FISCAL_IIBB_ACTIVIDADES_PATH, FISCAL_IIBB_ACTIVIDAD_COLUMNAS)
    actuales = actuales[~actuales["periodo_id"].astype(str).eq(str(periodo_id))]
    save_csv(pd.concat([actuales, pd.DataFrame(filas)], ignore_index=True), FISCAL_IIBB_ACTIVIDADES_PATH)


def _contable_cargar(path, columnas, cliente="", periodo=""):
    asegurar_tablas_contables()
    df = _cargar_tabla_fiscal(path, columnas, cliente)
    if periodo and not df.empty and "periodo" in df.columns:
        df = df[df["periodo"].astype(str).eq(str(periodo))].copy()
    return normalizar_df_para_columnas(df, columnas)


def _contable_upsert_dataframe(path, columnas, df):
    if df is None or df.empty:
        return 0
    asegurar_tablas_contables()
    tabla = tabla_postgres_para_path(path)
    base = normalizar_df_para_columnas(df, columnas)
    if usar_postgres() and tabla:
        columnas_sql = _sql_cols(columnas)
        valores_sql = ", ".join(f":{col}" for col in columnas)
        actualizaciones = ", ".join(
            f'"{col}" = EXCLUDED."{col}"' for col in columnas if col != "id"
        )
        consulta = sql_text(
            f'INSERT INTO "{tabla}" ({columnas_sql}) VALUES ({valores_sql}) '
            f'ON CONFLICT ("id") DO UPDATE SET {actualizaciones}'
        )
        filas = [
            {col: _normalizar_valor_postgres(fila.get(col, "")) for col in columnas}
            for fila in base.to_dict("records")
        ]
        with get_postgres_engine().begin() as conn:
            conn.execute(consulta, filas)
        _limpiar_cache_postgres()
        return len(filas)
    actuales = read_csv(path, columnas)
    ids = set(base["id"].astype(str))
    actuales = actuales[~actuales["id"].astype(str).isin(ids)]
    save_csv(pd.concat([actuales, base], ignore_index=True), path)
    return len(base)


def _contable_eliminar_borradores_generados(cliente, periodo, origenes):
    asientos = _contable_cargar(CONTABLE_ASIENTOS_PATH, ASIENTO_COLUMNAS, cliente, periodo)
    borrar = asientos[
        asientos["estado"].astype(str).eq("Borrador")
        & asientos["origen"].astype(str).isin(origenes)
    ]["id"].astype(str).tolist()
    if not borrar:
        return
    if usar_postgres():
        consulta = sql_text(
            'DELETE FROM "contable_asiento_lineas" WHERE "asiento_id" IN :ids'
        ).bindparams(bindparam("ids", expanding=True))
        consulta_asientos = sql_text(
            'DELETE FROM "contable_asientos" WHERE "id" IN :ids'
        ).bindparams(bindparam("ids", expanding=True))
        with get_postgres_engine().begin() as conn:
            conn.execute(consulta, {"ids": borrar})
            conn.execute(consulta_asientos, {"ids": borrar})
        _limpiar_cache_postgres()
        return
    lineas = read_csv(CONTABLE_LINEAS_PATH, ASIENTO_LINEA_COLUMNAS)
    save_csv(lineas[~lineas["asiento_id"].astype(str).isin(borrar)], CONTABLE_LINEAS_PATH)
    todos = read_csv(CONTABLE_ASIENTOS_PATH, ASIENTO_COLUMNAS)
    save_csv(todos[~todos["id"].astype(str).isin(borrar)], CONTABLE_ASIENTOS_PATH)


def _contable_guardar_asientos(cabeceras, lineas):
    if cabeceras is None or cabeceras.empty:
        return 0
    existentes = _contable_cargar(CONTABLE_ASIENTOS_PATH, ASIENTO_COLUMNAS)
    protegidos = set(
        existentes[~existentes["estado"].astype(str).eq("Borrador")]["id"].astype(str)
    ) if not existentes.empty else set()
    cabeceras = cabeceras[~cabeceras["id"].astype(str).isin(protegidos)].copy()
    if cabeceras.empty:
        return 0
    ids = set(cabeceras["id"].astype(str))
    lineas = lineas[lineas["asiento_id"].astype(str).isin(ids)].copy()
    _contable_upsert_dataframe(CONTABLE_ASIENTOS_PATH, ASIENTO_COLUMNAS, cabeceras)
    _contable_upsert_dataframe(CONTABLE_LINEAS_PATH, ASIENTO_LINEA_COLUMNAS, lineas)
    return len(cabeceras)


def _sincronizar_asientos_comprobantes(cliente, periodo, periodo_id):
    """Mantiene borradores contables alineados con compras y ventas importadas."""
    if not re.fullmatch(r"20\d{2}-(0[1-9]|1[0-2])", str(periodo)):
        return 0
    movimientos = _cargar_tabla_fiscal(
        FISCAL_MOVIMIENTOS_PATH, MOVIMIENTO_COLUMNAS, cliente, periodo_id,
    )
    comprobantes = movimientos[
        movimientos.get("clase", pd.Series(dtype=str)).astype(str).isin(["emitido", "recibido"])
    ] if not movimientos.empty else movimientos
    operaciones_diarias = _contable_cargar(
        CONTABLE_OPERACIONES_PATH, OPERACION_COLUMNAS, cliente, periodo,
    )
    comprobantes_pendientes, omitidos = filtrar_comprobantes_ya_registrados(
        comprobantes, operaciones_diarias,
    )
    # Los borradores importados son reconstruibles. Se regeneran sólo con los
    # comprobantes que todavía no tienen una operación diaria equivalente.
    _contable_eliminar_borradores_generados(cliente, periodo, ["Comprobante fiscal"])
    if comprobantes_pendientes.empty:
        return -omitidos if omitidos else 0
    cuentas = _contable_cargar(CONTABLE_CUENTAS_PATH, CUENTA_COLUMNAS, cliente)
    if cuentas.empty:
        cuentas = plan_cuentas_inicial(cliente, st.session_state.get("username", ""))
        _contable_upsert_dataframe(CONTABLE_CUENTAS_PATH, CUENTA_COLUMNAS, cuentas)
    cabeceras, lineas = generar_asientos_comprobantes(
        comprobantes_pendientes, cliente, periodo, st.session_state.get("username", ""),
    )
    lineas = _aplicar_mapeo_contable(lineas, cuentas)
    return _contable_guardar_asientos(cabeceras, lineas)


def _analizar_documento_contable(nombre, contenido, cliente, cuenta_bancaria=""):
    """Clasifica una carga y prepara su procesamiento sin confirmar asientos."""
    nombre_limpio = str(nombre or "")
    nombre_bajo = nombre_limpio.casefold()
    resultado = {
        "tipo_detectado": "Otro",
        "periodo_detectado": "",
        "confianza": 40,
        "accion_sugerida": "Revisar manualmente",
        "estado_procesamiento": "Requiere revisión",
        "resumen": {},
        "movimientos_banco": pd.DataFrame(columns=BANCO_MOVIMIENTO_COLUMNAS),
        "fiscal": {},
        "error": "",
    }
    try:
        fiscal = analizar_archivo_fiscal(nombre_limpio, contenido)
        resultado["fiscal"] = fiscal
        categoria_fiscal = str(fiscal.get("categoria", "respaldo"))
        if categoria_fiscal != "respaldo":
            movimientos = fiscal.get("movimientos", pd.DataFrame())
            periodos = []
            if isinstance(movimientos, pd.DataFrame) and not movimientos.empty:
                periodos = sorted({
                    str(valor)[:7] for valor in movimientos.get("fecha", pd.Series(dtype=str))
                    if re.match(r"^20\d{2}-(0[1-9]|1[0-2])", str(valor))
                })
            resultado.update({
                "tipo_detectado": _fiscal_categoria_visible(categoria_fiscal),
                "periodo_detectado": ", ".join(periodos),
                "confianza": max(80, int(fiscal.get("prioridad", 0) or 0)),
                "accion_sugerida": "Incorporar a Liquidaciones y generar borradores",
                "estado_procesamiento": "Identificado",
                "resumen": {
                    "categoria_fiscal": categoria_fiscal,
                    "movimientos": len(movimientos) if isinstance(movimientos, pd.DataFrame) else 0,
                    "advertencias": fiscal.get("advertencias", []),
                },
            })
            return resultado
    except Exception as exc:
        resultado["error"] = str(exc)

    if nombre_bajo.endswith((".csv", ".xlsx", ".xls")):
        try:
            movimientos_banco = parsear_extracto_bancario(
                contenido, nombre_limpio, cliente, cuenta_bancaria or "Cuenta bancaria sin vincular",
                st.session_state.get("username", ""),
            )
            if not movimientos_banco.empty:
                periodos = sorted(movimientos_banco["periodo"].astype(str).unique().tolist())
                resultado.update({
                    "tipo_detectado": "Extracto bancario",
                    "periodo_detectado": ", ".join(periodos),
                    "confianza": 95,
                    "accion_sugerida": "Importar, buscar coincidencias y conciliar",
                    "estado_procesamiento": "Identificado",
                    "resumen": {"movimientos": len(movimientos_banco), "periodos": periodos},
                    "movimientos_banco": movimientos_banco,
                    "error": "",
                })
                return resultado
        except Exception as exc:
            resultado["error"] = str(exc)

    reglas_nombre = [
        (("inventario", "stock", "existencia"), "Inventario", "Importar inventario para valuación"),
        (("bien de uso", "maquinaria", "vehiculo", "vehículo", "equipamiento"), "Bienes de uso", "Revisar alta y amortización"),
        (("tarjeta", "resumen visa", "resumen master"), "Resumen de tarjeta", "Separar consumos, impuestos y pagos"),
        (("prestamo", "préstamo", "cuota"), "Préstamo", "Separar capital e intereses"),
        (("contrato",), "Contrato", "Extraer datos y revisar manualmente"),
    ]
    for palabras, tipo, accion in reglas_nombre:
        if any(palabra in nombre_bajo for palabra in palabras):
            resultado.update({
                "tipo_detectado": tipo, "confianza": 70,
                "accion_sugerida": accion, "estado_procesamiento": "Identificado",
                "error": "",
            })
            break
    periodo_nombre = re.search(r"(20\d{2})[-_. ](0[1-9]|1[0-2])", nombre_bajo)
    if periodo_nombre:
        resultado["periodo_detectado"] = f"{periodo_nombre.group(1)}-{periodo_nombre.group(2)}"
    return resultado


def _contable_guardar_archivo(
    cliente, periodo, categoria, archivo, source_tipo="", source_id="", analisis=None,
):
    contenido = archivo.getvalue()
    digest = hashlib.sha256(contenido).hexdigest()
    analisis = analisis or {}
    registro = {
        "id": f"CARC-{hashlib.sha256(f'{cliente}|{periodo}|{categoria}|{digest}'.encode()).hexdigest()[:28]}",
        "cliente": cliente, "periodo": periodo, "categoria": categoria,
        "nombre": archivo.name, "tipo": getattr(archivo, "type", "") or "application/octet-stream",
        "tamano": str(len(contenido)), "sha256": digest,
        "contenido_base64": base64.b64encode(contenido).decode("ascii"),
        "source_tipo": str(source_tipo), "source_id": str(source_id),
        "estado_procesamiento": str(analisis.get("estado_procesamiento", "Guardado")),
        "tipo_detectado": str(analisis.get("tipo_detectado", categoria)),
        "periodo_detectado": str(analisis.get("periodo_detectado", "")),
        "confianza": str(analisis.get("confianza", "")),
        "accion_sugerida": str(analisis.get("accion_sugerida", "")),
        "resumen_json": json.dumps(analisis.get("resumen", {}), ensure_ascii=False, default=str),
        "error_procesamiento": str(analisis.get("error", "")),
        "fecha_carga": _fiscal_timestamp(), "cargado_por": st.session_state.get("username", ""),
    }
    return _contable_upsert_dataframe(
        CONTABLE_ARCHIVOS_PATH, ARCHIVO_CONTABLE_COLUMNAS, pd.DataFrame([registro]),
    )


FISCAL_CATEGORIAS_PERMANENTES = {
    "constancia_arca", "constancia_iibb", "cm05_anual",
}

CONTABLE_CODIGO_USO_BASE = {
    "1.1.01": "Caja", "1.1.02": "Banco", "1.1.03": "Clientes",
    "1.1.04": "IVA crédito fiscal", "1.1.05": "IVA saldo técnico",
    "1.1.06": "IVA libre disponibilidad", "1.1.07": "Deducciones IIBB",
    "1.1.08": "IIBB saldo a favor", "1.1.09": "Otros créditos fiscales",
    "1.2.01": "Bienes de uso", "2.1.01": "Proveedores",
    "2.1.02": "IVA débito fiscal", "2.1.03": "IVA a pagar",
    "2.1.04": "IIBB a pagar", "2.1.05": "Sueldos a pagar",
    "2.1.06": "Cargas sociales a pagar", "2.1.07": "Otras obligaciones fiscales",
    "3.1.01": "Capital y resultados", "3.1.02": "Cuenta particular socios",
    "4.1.01": "Ventas gravadas",
    "4.1.02": "Otros ingresos", "4.1.03": "Ventas exentas",
    "5.1.01": "Compras y gastos", "5.1.02": "Gastos bancarios",
    "5.1.03": "Sueldos gasto", "5.1.04": "Cargas sociales gasto",
    "5.1.05": "ART y otros costos", "5.1.06": "IIBB gasto",
    "5.9.99": "Diferencias de redondeo",
}
CONTABLE_USOS_AUTOMATICOS = [""] + list(dict.fromkeys(CONTABLE_CODIGO_USO_BASE.values()))


def _clave_mapeo_contable(valor):
    return re.sub(r"\s+", " ", str(valor or "").strip().casefold())


def _aplicar_mapeo_contable(lineas, cuentas):
    if lineas is None or lineas.empty:
        return lineas
    salida = lineas.copy()
    activas = cuentas[
        cuentas["activa"].astype(str).str.casefold().isin(["sí", "si", "true", "1"])
    ].copy() if cuentas is not None and not cuentas.empty else pd.DataFrame(columns=CUENTA_COLUMNAS)
    uso_a_codigo = {uso: codigo for codigo, uso in CONTABLE_CODIGO_USO_BASE.items()}
    if not activas.empty:
        por_uso = activas[
            activas["uso_automatico"].astype(str).str.strip().ne("")
            & activas["clave_origen"].astype(str).str.strip().eq("")
        ]
        for _, cuenta in por_uso.iterrows():
            uso_a_codigo[str(cuenta["uso_automatico"])] = str(cuenta["codigo"])
    codigo_destino = {
        codigo_base: uso_a_codigo.get(uso, codigo_base)
        for codigo_base, uso in CONTABLE_CODIGO_USO_BASE.items()
    }
    salida["cuenta_codigo"] = salida["cuenta_codigo"].astype(str).map(
        lambda codigo: codigo_destino.get(codigo, codigo)
    )
    nombres = dict(zip(
        activas.get("codigo", pd.Series(dtype=str)).astype(str),
        activas.get("nombre", pd.Series(dtype=str)).astype(str),
    ))
    salida["cuenta_nombre"] = salida.apply(
        lambda fila: nombres.get(str(fila.get("cuenta_codigo", "")), fila.get("cuenta_nombre", "")), axis=1,
    )
    return salida


def _cuenta_banco_para_origen(cuentas, origen):
    if cuentas is None or cuentas.empty:
        return "1.1.02"
    bancos = cuentas[
        cuentas["activa"].astype(str).str.casefold().isin(["sí", "si", "true", "1"])
        & cuentas["uso_automatico"].astype(str).eq("Banco")
    ].copy()
    clave = _clave_mapeo_contable(origen)
    if clave:
        coincidencia = bancos[
            bancos["clave_origen"].apply(_clave_mapeo_contable).eq(clave)
        ]
        if not coincidencia.empty:
            return str(coincidencia.iloc[0]["codigo"])
    generica = bancos[bancos["clave_origen"].astype(str).str.strip().eq("")]
    return str(generica.iloc[0]["codigo"]) if not generica.empty else "1.1.02"


def cargar_documentos_permanentes_cliente(cliente):
    columnas = [col for col in FISCAL_ARCHIVO_COLUMNAS if col != "contenido_base64"]
    asegurar_tablas_fiscales()
    if usar_postgres():
        consulta = sql_text(
            f'SELECT {_sql_cols(columnas)} FROM "fiscal_archivos" '
            'WHERE "cliente" = :cliente AND "categoria" IN :categorias '
            'ORDER BY "fecha_carga" DESC'
        ).bindparams(bindparam("categorias", expanding=True))
        with get_postgres_engine().connect() as conn:
            return pd.read_sql(
                consulta, conn,
                params={"cliente": str(cliente), "categorias": sorted(FISCAL_CATEGORIAS_PERMANENTES)},
            ).fillna("")
    archivos = read_csv(FISCAL_ARCHIVOS_PATH, FISCAL_ARCHIVO_COLUMNAS)
    if archivos.empty:
        return pd.DataFrame(columns=columnas)
    mascara = (
        archivos["cliente"].astype(str).eq(str(cliente))
        & archivos["categoria"].astype(str).isin(FISCAL_CATEGORIAS_PERMANENTES)
    )
    return archivos.loc[mascara, columnas].sort_values("fecha_carga", ascending=False)


def _render_editor_plan_cuentas(cliente, key_prefix="ficha"):
    cuentas = _contable_cargar(CONTABLE_CUENTAS_PATH, CUENTA_COLUMNAS, cliente)
    st.caption(
        "El plan es maestro para el cliente y se reutiliza en todos los ejercicios. "
        "Cada ejercicio cerrado conserva una copia histórica."
    )
    if cuentas.empty:
        if st.button("Crear plan de cuentas base", type="primary", key=f"{key_prefix}_crear_plan_{cliente}"):
            base = plan_cuentas_inicial(cliente, st.session_state.get("username", ""))
            _contable_upsert_dataframe(CONTABLE_CUENTAS_PATH, CUENTA_COLUMNAS, base)
            st.success("Plan de cuentas maestro creado.")
            st.rerun()
        return
    editor = cuentas[[
        "id", "codigo", "nombre", "tipo", "naturaleza", "activa",
        "uso_automatico", "clave_origen",
    ]].copy()
    editor["uso_automatico"] = editor.apply(
        lambda fila: str(fila.get("uso_automatico", "")).strip()
        or CONTABLE_CODIGO_USO_BASE.get(str(fila.get("codigo", "")), ""), axis=1,
    )
    editado = st.data_editor(
        editor, hide_index=True, use_container_width=True, num_rows="dynamic",
        disabled=["id"], key=f"{key_prefix}_editor_cuentas_{cliente}",
        column_config={
            "tipo": st.column_config.SelectboxColumn("Tipo", options=["Activo", "Pasivo", "Patrimonio neto", "Ingresos", "Egresos"]),
            "naturaleza": st.column_config.SelectboxColumn("Naturaleza", options=["Deudora", "Acreedora"]),
            "activa": st.column_config.SelectboxColumn("Activa", options=["Sí", "No"]),
            "uso_automatico": st.column_config.SelectboxColumn(
                "Uso automático", options=CONTABLE_USOS_AUTOMATICOS,
                help="Define qué movimientos automáticos utilizarán esta cuenta.",
            ),
            "clave_origen": st.column_config.TextColumn(
                "Origen específico",
                help="Para bancos, escribí exactamente el nombre usado al importar el extracto, por ejemplo Banco Galicia CC 1234.",
            ),
        },
    )
    st.caption(
        "Para agregar un banco, creá una fila nueva, asignale un código propio, elegí uso automático Banco "
        "y completá el mismo nombre de origen que usarás al importar su extracto."
    )
    if st.button("Guardar plan de cuentas", type="primary", key=f"{key_prefix}_guardar_plan_{cliente}"):
        codigos_validos = editado["codigo"].astype(str).str.strip()
        if codigos_validos[codigos_validos.ne("")].duplicated().any():
            st.error("No se guardó: cada código contable debe ser único.")
            st.stop()
        bancos_especificos = editado[
            editado["uso_automatico"].astype(str).eq("Banco")
            & editado["clave_origen"].astype(str).str.strip().ne("")
        ]
        claves_banco = bancos_especificos["clave_origen"].apply(_clave_mapeo_contable)
        if claves_banco.duplicated().any():
            st.error("No se guardó: hay dos cuentas bancarias con el mismo origen específico.")
            st.stop()
        usos_genericos = editado[
            editado["activa"].astype(str).str.casefold().isin(["sí", "si", "true", "1"])
            & editado["uso_automatico"].astype(str).str.strip().ne("")
            & editado["clave_origen"].astype(str).str.strip().eq("")
        ]["uso_automatico"].astype(str)
        if usos_genericos.duplicated().any():
            st.error("No se guardó: cada uso automático general puede asignarse a una sola cuenta activa.")
            st.stop()
        filas = []
        for _, fila in editado.iterrows():
            if not str(fila.get("codigo", "")).strip() or not str(fila.get("nombre", "")).strip():
                continue
            valor_id = fila.get("id", "")
            cuenta_id = (
                "" if pd.isna(valor_id) or str(valor_id).strip().casefold() in {"", "none", "nan"}
                else str(valor_id).strip()
            ) or f"CTA-{uuid.uuid4().hex}"
            filas.append({
                **{col: "" for col in CUENTA_COLUMNAS}, **fila.to_dict(),
                "id": cuenta_id, "cliente": cliente, "origen": "Edición manual",
                "fecha_actualizacion": _fiscal_timestamp(),
                "actualizado_por": st.session_state.get("username", ""),
            })
        _contable_upsert_dataframe(
            CONTABLE_CUENTAS_PATH, CUENTA_COLUMNAS, pd.DataFrame(filas),
        )
        st.success("Plan maestro actualizado.")
        st.rerun()


def render_ficha_maestra_cliente(cliente_fijo="", modo="admin"):
    header("Ficha del cliente", "Datos permanentes, documentación inicial y configuración contable")
    if st.session_state.get("role") not in ["admin_general", "admin", "equipo", "contador"]:
        st.error("Acceso restringido al equipo de AM Consultora.")
        return
    clientes = [cliente_fijo] if cliente_fijo else clientes_visibles_para_usuario()
    if not clientes:
        st.info("No hay clientes disponibles.")
        return
    destino = st.session_state.pop("ficha_cliente_destino", "")
    indice_destino = clientes.index(destino) if destino in clientes else 0
    if destino in clientes:
        st.session_state["ficha_maestra_cliente"] = destino
    cliente = cliente_fijo or st.selectbox(
        "Cliente", clientes, index=indice_destino, key="ficha_maestra_cliente",
    )
    with st.expander("Avisos de revisión"):
        render_review_contact_settings(cliente)
    try:
        perfil = cargar_perfil_fiscal(cliente, fresh=True)
    except Exception:
        st.warning("No se pudo leer la ficha actual. No se habilitó la edición.")
        return
    tabs = st.tabs(["Datos fiscales", "Documentación permanente", "Plan de cuentas"])

    with tabs[0]:
        st.info("Esta información se carga una vez y se reutiliza automáticamente en todas las liquidaciones y ejercicios.")
        if st.session_state.get("role") == "admin_general" and usar_postgres():
            from am_hub_fiscal_profile_fact_ui import render as render_profile_fact
            render_profile_fact(st, get_postgres_engine(), client=cliente,
                                allowed=set(clientes), active_admin=_fiscal_operator_active_admin,
                                on_saved=_limpiar_cache_postgres)
        with st.form(f"ficha_maestra_{cliente}"):
            c1, c2 = st.columns(2)
            cuit = c1.text_input("CUIT", value=str(perfil.get("cuit", "")))
            razon = c2.text_input("Razón social", value=str(perfil.get("razon_social", "")))
            c3, c4 = st.columns(2)
            from am_hub_fiscal_profile_display import iva_options, iva_label
            condiciones, indice_condicion = iva_options(perfil.get("condicion_iva", ""))
            condicion = c3.selectbox("Condición IVA", condiciones, index=indice_condicion, format_func=iva_label)
            regimenes = ["", "Local", "Convenio Multilateral", "Exento"]
            regimen_actual = perfil.get("iibb_regimen", "")
            regimen = c4.selectbox("Régimen IIBB", regimenes, index=regimenes.index(regimen_actual) if regimen_actual in regimenes else 0)
            c5, c6, c7 = st.columns(3)
            jurisdiccion = c5.text_input("Jurisdicción", value=str(perfil.get("iibb_jurisdiccion", "")))
            inscripcion = c6.text_input("Inscripción IIBB", value=str(perfil.get("iibb_inscripcion", "")))
            alicuota = c7.number_input("Alícuota IIBB (%)", min_value=0.0, max_value=20.0, value=float(decimal_ar(perfil.get("alicuota_iibb", 0))), step=0.01)
            actividad = st.text_input("Actividad principal", value=str(perfil.get("actividad_principal", "")))
            actividades = st.text_input("Otras actividades", value=str(perfil.get("actividades", "")))
            c8, c9 = st.columns([2, 1])
            emails = c8.text_input("Emails para avisos", value=str(perfil.get("email_destinatarios", "")))
            mes_actual = int(decimal_ar(perfil.get("mes_cierre_ejercicio", 12) or 12))
            mes_actual = mes_actual if 1 <= mes_actual <= 12 else 12
            nombres_meses = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"]
            mes_cierre = c9.selectbox("Mes de cierre", list(range(1, 13)), index=mes_actual - 1, format_func=lambda valor: nombres_meses[valor - 1])
            observaciones = st.text_area("Observaciones permanentes", value=str(perfil.get("observaciones", "")), height=80)
            guardar = st.form_submit_button("Guardar ficha maestra", type="primary")
        if guardar:
            nuevo = {
                "id": perfil.get("id") or f"FCLI-{uuid.uuid4().hex}", "cliente": cliente,
                "cuit": cuit, "razon_social": razon, "condicion_iva": condicion,
                "iibb_regimen": regimen, "iibb_jurisdiccion": jurisdiccion,
                "iibb_inscripcion": inscripcion, "actividad_principal": actividad,
                "actividades": actividades, "alicuota_iibb": alicuota,
                "email_destinatarios": emails, "mes_cierre_ejercicio": str(mes_cierre),
                "observaciones": observaciones, "fecha_actualizacion": _fiscal_timestamp(),
                "actualizado_por": st.session_state.get("username", ""),
            }
            _upsert_tabla_fiscal(FISCAL_CLIENTES_PATH, FISCAL_CLIENTE_COLUMNAS, nuevo)
            st.success("Ficha maestra guardada. Se aplicará a los próximos períodos.")
            st.rerun()

    with tabs[1]:
        st.caption("Constancia de CUIT, inscripción en IIBB y CM05. No vuelvas a cargarlos en cada liquidación.")
        archivos = st.file_uploader(
            "Documentación inicial o actualizada", type=["pdf"], accept_multiple_files=True,
            key=f"documentacion_permanente_{cliente}",
        )
        if st.button("Guardar documentación permanente", type="primary", disabled=not archivos, key=f"guardar_permanentes_{cliente}"):
            master_id = "FMASTER-" + hashlib.sha256(str(cliente).encode()).hexdigest()[:24]
            cantidad, _, omitidos, avisos = guardar_lote_fiscal(
                cliente, "Permanente", master_id, [(archivo, "") for archivo in archivos],
            )
            st.success(f"Se guardaron {cantidad} documento(s) nuevo(s).")
            if omitidos:
                st.info("Ya estaban cargados: " + ", ".join(omitidos))
            for aviso in avisos:
                st.warning(aviso)
            st.rerun()
        permanentes = cargar_documentos_permanentes_cliente(cliente)
        if permanentes.empty:
            st.info("Todavía no hay documentación permanente cargada.")
        else:
            vista = permanentes[["nombre", "categoria", "fecha_carga", "cargado_por"]].copy()
            vista["categoria"] = vista["categoria"].apply(_fiscal_categoria_visible)
            st.dataframe(vista, hide_index=True, use_container_width=True)
            ids = permanentes["id"].astype(str).tolist()
            nombres = dict(zip(permanentes["id"].astype(str), permanentes["nombre"].astype(str)))
            elegido = st.selectbox("Documento para descargar", ids, format_func=lambda valor: nombres.get(valor, valor), key=f"permanente_descarga_{cliente}")
            fila = permanentes[permanentes["id"].astype(str).eq(elegido)].iloc[0]
            if st.checkbox("Preparar descarga", key=f"preparar_permanente_{elegido}"):
                dato = cargar_archivo_fiscal(elegido, str(fila.get("periodo_id", "")))
                if dato:
                    st.download_button(
                        "Descargar original", data=base64.b64decode(dato.get("contenido_base64", "")),
                        file_name=str(dato.get("nombre", nombres.get(elegido, "archivo"))),
                        mime=str(dato.get("tipo", "application/octet-stream")),
                    )

    with tabs[2]:
        _render_editor_plan_cuentas(cliente, "ficha")


def _contable_periodo(cliente, periodo):
    df = _contable_cargar(CONTABLE_PERIODOS_PATH, PERIODO_CONTABLE_COLUMNAS, cliente, periodo)
    if df.empty:
        return {
            "id": f"CPER-{hashlib.sha256(f'{cliente}|{periodo}'.encode()).hexdigest()[:24]}",
            "cliente": cliente, "periodo": periodo, "estado": "Abierto",
            "fecha_autorizacion": "", "autorizado_por": "", "observaciones": "",
            "fecha_actualizacion": "",
        }
    return df.iloc[-1].to_dict()


def _contable_periodo_vacio(cliente, periodo):
    return {
        "id": f"CPER-{hashlib.sha256(f'{cliente}|{periodo}'.encode()).hexdigest()[:24]}",
        "cliente": cliente, "periodo": periodo, "estado": "Abierto",
        "fecha_autorizacion": "", "autorizado_por": "", "observaciones": "",
        "fecha_actualizacion": "",
    }


def _contable_periodo_esta_autorizado(cliente, periodo):
    return str(_contable_periodo(cliente, periodo).get("estado", "")).strip() == "Autorizado"


def _rango_ejercicio(ejercicio, mes_cierre=12):
    ejercicio = int(ejercicio)
    mes_cierre = max(1, min(12, int(mes_cierre or 12)))
    cierre = pd.Timestamp(ejercicio, mes_cierre, 1) + pd.offsets.MonthEnd(0)
    inicio = (cierre - pd.DateOffset(years=1)) + pd.Timedelta(days=1)
    periodos = pd.period_range(inicio, cierre, freq="M").astype(str).tolist()
    return inicio.date(), cierre.date(), periodos


def _contable_ejercicio(cliente, ejercicio, mes_cierre=12):
    ejercicios = _contable_cargar(
        CONTABLE_EJERCICIOS_PATH, EJERCICIO_CONTABLE_COLUMNAS, cliente,
    )
    encontrados = ejercicios[
        ejercicios["ejercicio"].astype(str).eq(str(ejercicio))
    ] if not ejercicios.empty else ejercicios
    if not encontrados.empty:
        return encontrados.iloc[-1].to_dict(), False
    inicio, cierre, _ = _rango_ejercicio(ejercicio, mes_cierre)
    registro = {
        "id": f"CEJE-{hashlib.sha256(f'{cliente}|{ejercicio}'.encode()).hexdigest()[:24]}",
        "cliente": cliente, "ejercicio": str(ejercicio),
        "fecha_inicio": inicio.isoformat(), "fecha_cierre": cierre.isoformat(),
        "estado": "Abierto", "plan_cuentas_json": "", "fecha_apertura": _fiscal_timestamp(),
        "abierto_por": st.session_state.get("username", ""), "fecha_cierre_real": "",
        "cerrado_por": "", "observaciones": "", "fecha_actualizacion": _fiscal_timestamp(),
    }
    return registro, True


def _contable_datos_ejercicio(cliente, periodos):
    periodos = set(str(valor) for valor in periodos)
    asientos = _contable_cargar(CONTABLE_ASIENTOS_PATH, ASIENTO_COLUMNAS, cliente)
    lineas = _contable_cargar(CONTABLE_LINEAS_PATH, ASIENTO_LINEA_COLUMNAS, cliente)
    asientos = asientos[asientos["periodo"].astype(str).isin(periodos)].copy()
    ids = set(asientos["id"].astype(str))
    lineas = lineas[
        lineas["periodo"].astype(str).isin(periodos)
        & lineas["asiento_id"].astype(str).isin(ids)
    ].copy()
    return asientos, lineas


@st.cache_data(ttl=60, show_spinner=False)
def cargar_contexto_contable_postgres_cacheado(cliente, periodo):
    """Carga el período contable y la configuración de imputación en un viaje."""
    definiciones = {
        "cuentas": ("contable_cuentas", CUENTA_COLUMNAS, '"cliente" = :cliente'),
        "asientos": ("contable_asientos", ASIENTO_COLUMNAS, '"cliente" = :cliente AND "periodo" = :periodo'),
        "lineas": ("contable_asiento_lineas", ASIENTO_LINEA_COLUMNAS, '"cliente" = :cliente AND "periodo" = :periodo'),
        "bancos": ("contable_banco_movimientos", BANCO_MOVIMIENTO_COLUMNAS, '"cliente" = :cliente AND "periodo" = :periodo'),
        "sueldos": ("contable_sueldos", SUELDO_COLUMNAS, '"cliente" = :cliente AND "periodo" = :periodo'),
        "periodos": ("contable_periodos", PERIODO_CONTABLE_COLUMNAS, '"cliente" = :cliente AND "periodo" = :periodo'),
    }
    bloques = []
    for alias, (tabla, columnas, condicion) in definiciones.items():
        bloques.append(
            "COALESCE((SELECT jsonb_agg(to_jsonb(fila)) FROM ("
            f"SELECT {_sql_cols(columnas)} FROM \"{tabla}\" WHERE {condicion}"
            f") AS fila), '[]'::jsonb) AS \"{alias}\""
        )
    with get_postgres_engine().connect() as conn:
        fila = conn.execute(
            sql_text("SELECT " + ", ".join(bloques)),
            {"cliente": cliente, "periodo": periodo},
        ).mappings().one()
    salida = {}
    for alias, (_, columnas, _) in definiciones.items():
        salida[alias] = normalizar_df_para_columnas(pd.DataFrame(fila.get(alias) or []), columnas)
    return salida


def _operacion_importe_pesos(moneda, total, tipo_cambio):
    return decimal_ar(total) * (decimal_ar(tipo_cambio) if moneda == "USD" else Decimal("1"))


def _asegurar_plan_cliente(cliente):
    cuentas = _contable_cargar(CONTABLE_CUENTAS_PATH, CUENTA_COLUMNAS, cliente)
    if cuentas.empty:
        cuentas = plan_cuentas_inicial(cliente, st.session_state.get("username", ""))
        _contable_upsert_dataframe(CONTABLE_CUENTAS_PATH, CUENTA_COLUMNAS, cuentas)
    return cuentas


def _guardar_operacion_y_asiento(operacion, cuentas):
    cabecera, lineas = generar_asiento_operacion(
        operacion, st.session_state.get("username", ""),
    )
    lineas_df = _aplicar_mapeo_contable(pd.DataFrame(lineas), cuentas)
    _contable_guardar_asientos(pd.DataFrame([cabecera]), lineas_df)
    operacion["asiento_id"] = cabecera["id"]
    _contable_upsert_dataframe(
        CONTABLE_OPERACIONES_PATH, OPERACION_COLUMNAS, pd.DataFrame([operacion]),
    )
    # Una operación identificada reemplaza sólo a su comprobante ARCA; los
    # demás comprobantes importados deben conservar su borrador contable.
    _sincronizar_asientos_comprobantes(
        operacion.get("cliente", ""), operacion.get("periodo", ""),
        id_periodo_fiscal(
            operacion.get("cliente", ""), operacion.get("periodo", ""),
        ),
    )
    return cabecera["id"]


def _render_configuracion_gestion(cliente):
    configuraciones = _contable_cargar(
        CONTABLE_CONFIG_GESTION_PATH, CONFIG_GESTION_COLUMNAS, cliente,
    )
    actual = configuraciones.iloc[-1].to_dict() if not configuraciones.empty else {}
    with st.form(f"config_gestion_{cliente}"):
        st.markdown("##### Configuración operativa del cliente")
        c1, c2, c3 = st.columns(3)
        fecha_inicio = c1.date_input("Inicio de registración", value=_fecha_fiscal(actual.get("fecha_inicio", "")))
        maneja_stock = c2.selectbox("Maneja stock", ["No", "Sí"], index=1 if valor_si(actual.get("maneja_stock", "No")) else 0)
        tiene_empleados = c3.selectbox("Tiene empleados", ["No", "Sí"], index=1 if valor_si(actual.get("tiene_empleados", "No")) else 0)
        actividad = st.text_input("Actividad y circuito del negocio", value=str(actual.get("actividad", "")))
        c4, c5, c6 = st.columns(3)
        responsable = c4.text_input("Responsable de carga del cliente", value=str(actual.get("responsable_carga", "")))
        frecuencia = c5.selectbox("Control de AM Consultora", ["Semanal", "Quincenal", "Mensual"], index=["Semanal", "Quincenal", "Mensual"].index(actual.get("frecuencia_control", "Mensual")) if actual.get("frecuencia_control") in ["Semanal", "Quincenal", "Mensual"] else 2)
        sistema_previo = c6.text_input("Sistema previo", value=str(actual.get("sistema_previo", "")))
        observaciones = st.text_area("Particularidades contables y administrativas", value=str(actual.get("observaciones", "")))
        guardar = st.form_submit_button("Guardar configuración", type="primary")
    if guardar:
        registro = {
            "id": actual.get("id") or f"CGES-{uuid.uuid4().hex}", "cliente": cliente,
            "fecha_inicio": fecha_inicio.isoformat(), "actividad": actividad,
            "maneja_stock": maneja_stock, "tiene_empleados": tiene_empleados,
            "responsable_carga": responsable, "frecuencia_control": frecuencia,
            "sistema_previo": sistema_previo, "observaciones": observaciones,
            "fecha_actualizacion": _fiscal_timestamp(),
            "actualizado_por": st.session_state.get("username", ""),
        }
        _contable_upsert_dataframe(CONTABLE_CONFIG_GESTION_PATH, CONFIG_GESTION_COLUMNAS, pd.DataFrame([registro]))
        st.success("Configuración guardada.")
        st.rerun()


def render_gestion_contable_cliente(
    cliente,
    modo="cliente",
    mostrar_header=True,
    seccion_fija="",
):
    if mostrar_header:
        header("Gestión contable", "Operaciones diarias y documentación para la contabilidad")
    asegurar_tablas_contables()
    es_equipo = st.session_state.get("role") in ["admin_general", "admin", "equipo", "contador"]
    cuentas = _asegurar_plan_cliente(cliente)
    terceros = _contable_cargar(CONTABLE_TERCEROS_PATH, TERCERO_COLUMNAS, cliente)
    operaciones = _contable_cargar(CONTABLE_OPERACIONES_PATH, OPERACION_COLUMNAS, cliente)
    archivos = _contable_cargar(CONTABLE_ARCHIVOS_PATH, ARCHIVO_CONTABLE_COLUMNAS, cliente)

    observadas_cliente = operaciones[operaciones["estado_revision"].astype(str).eq("Observada")] if not operaciones.empty else operaciones
    opciones = ["Resumen", "Registrar operación", "Clientes y proveedores", "Documentación"]
    if not observadas_cliente.empty:
        opciones.insert(2, "Corregir observadas")
    elif seccion_fija == "Corregir observadas":
        opciones.insert(2, "Corregir observadas")
    if es_equipo:
        opciones += ["Revisión AM", "Configuración"]
    if seccion_fija in opciones:
        seccion = seccion_fija
    else:
        seccion = st.radio(
            "Gestión", opciones, horizontal=True, label_visibility="collapsed",
            key=f"gestion_cliente_{cliente}_{modo}",
        )

    if seccion == "Resumen":
        pendientes = operaciones[operaciones["estado_revision"].astype(str).eq("Pendiente de revisión")] if not operaciones.empty else operaciones
        observadas = operaciones[operaciones["estado_revision"].astype(str).eq("Observada")] if not operaciones.empty else operaciones
        sin_respaldo = set(operaciones["id"].astype(str)) - set(archivos.get("source_id", pd.Series(dtype=str)).astype(str)) if not operaciones.empty else set()
        personales = operaciones[operaciones["es_personal"].astype(str).apply(valor_si)] if not operaciones.empty else operaciones
        r1, r2, r3, r4 = st.columns(4)
        r1.metric("Operaciones", len(operaciones))
        r2.metric("Pendientes de AM", len(pendientes))
        r3.metric("Sin respaldo", len(sin_respaldo))
        r4.metric("Personales detectadas", len(personales))
        st.caption("Las operaciones quedan en borrador contable hasta que AM Consultora las revise y autorice el mes.")
        if not operaciones.empty:
            vista = operaciones.sort_values(["periodo", "fecha"], ascending=False).head(50).copy()
            st.dataframe(
                vista[["fecha", "tipo_operacion", "tercero_nombre", "moneda", "total", "importe_pesos", "centro_costo", "estado_revision"]],
                hide_index=True, use_container_width=True,
            )
        if not observadas.empty:
            st.warning(f"Hay {len(observadas)} operación(es) observada(s) que requieren corrección del cliente.")

        periodos_operados = sorted(operaciones.get("periodo", pd.Series(dtype=str)).astype(str).dropna().unique().tolist(), reverse=True) if not operaciones.empty else []
        if periodos_operados:
            periodo_control = st.selectbox("Período para control contra ARCA", periodos_operados, key=f"cruce_arca_{cliente}")
            periodo_fiscal = cargar_periodo_fiscal(cliente, periodo_control)
            movimientos_fiscales = _cargar_tabla_fiscal(
                FISCAL_MOVIMIENTOS_PATH, MOVIMIENTO_COLUMNAS, cliente, periodo_fiscal.get("id", ""),
            )
            if not movimientos_fiscales.empty:
                fiscal = resumir_movimientos(movimientos_fiscales)
                ops_mes = operaciones[operaciones["periodo"].astype(str).eq(periodo_control)]
                ventas_neto = sum((decimal_ar(v) for v in ops_mes.loc[ops_mes["tipo_operacion"].eq("Venta"), "neto"]), Decimal("0"))
                ventas_iva = sum((decimal_ar(v) for v in ops_mes.loc[ops_mes["tipo_operacion"].eq("Venta"), "iva"]), Decimal("0"))
                compras_neto = sum((decimal_ar(v) for v in ops_mes.loc[ops_mes["tipo_operacion"].isin(["Compra", "Gasto"]), "neto"]), Decimal("0"))
                compras_iva = sum((decimal_ar(v) for v in ops_mes.loc[ops_mes["tipo_operacion"].isin(["Compra", "Gasto"]), "iva"]), Decimal("0"))
                control_arca = pd.DataFrame([
                    {"Concepto": "Ventas netas", "Gestión diaria": ventas_neto, "ARCA": fiscal["ventas_neto"], "Diferencia": ventas_neto - fiscal["ventas_neto"]},
                    {"Concepto": "IVA débito", "Gestión diaria": ventas_iva, "ARCA": fiscal["iva_debito"], "Diferencia": ventas_iva - fiscal["iva_debito"]},
                    {"Concepto": "Compras netas", "Gestión diaria": compras_neto, "ARCA": fiscal["compras_neto"], "Diferencia": compras_neto - fiscal["compras_neto"]},
                    {"Concepto": "IVA crédito", "Gestión diaria": compras_iva, "ARCA": fiscal["iva_credito"], "Diferencia": compras_iva - fiscal["iva_credito"]},
                ])
                st.markdown("##### Control gestión diaria contra Portal IVA")
                st.dataframe(control_arca, hide_index=True, use_container_width=True)
            else:
                st.info("Todavía no se cargaron los archivos de Portal IVA para contrastar este período.")

        if not operaciones.empty:
            resumen = operaciones.copy()
            resumen["importe_num"] = resumen["importe_pesos"].apply(decimal_ar)
            saldos = []
            for nombre, grupo in resumen[resumen["tercero_nombre"].astype(str).str.strip().ne("")].groupby("tercero_nombre"):
                ventas = sum((decimal_ar(v) for v in grupo.loc[grupo["tipo_operacion"].eq("Venta"), "importe_pesos"]), Decimal("0"))
                cobros = sum((decimal_ar(v) for v in grupo.loc[grupo["tipo_operacion"].eq("Cobro"), "importe_pesos"]), Decimal("0"))
                compras = sum((decimal_ar(v) for v in grupo.loc[grupo["tipo_operacion"].isin(["Compra", "Gasto"]), "importe_pesos"]), Decimal("0"))
                pagos = sum((decimal_ar(v) for v in grupo.loc[grupo["tipo_operacion"].eq("Pago"), "importe_pesos"]), Decimal("0"))
                if ventas or cobros or compras or pagos:
                    saldos.append({"Tercero": nombre, "A cobrar": ventas - cobros, "A pagar": compras - pagos})
            if saldos:
                with st.expander("Saldos operativos por cliente y proveedor"):
                    st.dataframe(pd.DataFrame(saldos), hide_index=True, use_container_width=True)

    if seccion == "Clientes y proveedores":
        st.markdown("#### Maestro de clientes y proveedores")
        with st.form(f"tercero_nuevo_{cliente}"):
            t1, t2, t3 = st.columns(3)
            tipo = t1.selectbox("Tipo", ["Cliente", "Proveedor", "Ambos"])
            cuit = t2.text_input("CUIT")
            razon_social = t3.text_input("Razón social")
            t4, t5, t6 = st.columns(3)
            fantasia = t4.text_input("Nombre de fantasía")
            condicion_iva = t5.text_input("Condición IVA")
            email = t6.text_input("Email")
            telefono = st.text_input("Teléfono")
            guardar_tercero = st.form_submit_button("Agregar", type="primary")
        if guardar_tercero:
            if not razon_social.strip():
                st.error("Ingresá la razón social.")
            else:
                tercero = {
                    "id": f"TER-{uuid.uuid4().hex}", "cliente": cliente, "tipo": tipo,
                    "cuit": cuit, "razon_social": razon_social, "nombre_fantasia": fantasia,
                    "condicion_iva": condicion_iva, "email": email, "telefono": telefono,
                    "activo": "Sí", "observaciones": "", "fecha_actualizacion": _fiscal_timestamp(),
                    "actualizado_por": st.session_state.get("username", ""),
                }
                _contable_upsert_dataframe(CONTABLE_TERCEROS_PATH, TERCERO_COLUMNAS, pd.DataFrame([tercero]))
                st.success("Cliente/proveedor agregado.")
                st.rerun()
        if not terceros.empty:
            st.dataframe(terceros[["tipo", "cuit", "razon_social", "nombre_fantasia", "condicion_iva", "email", "activo"]], hide_index=True, use_container_width=True)

    if seccion == "Registrar operación":
        st.markdown("#### Registrar una operación diaria")
        st.caption("Registrá la operación cuando ocurre. El comprobante de ARCA se usará luego como control, no como sustituto de esta información.")
        terceros_activos = terceros[terceros["activo"].astype(str).apply(valor_si)] if not terceros.empty else terceros
        ids_terceros = [""] + terceros_activos.get("id", pd.Series(dtype=str)).astype(str).tolist()
        nombres_terceros = {str(f["id"]): str(f.get("razon_social", "")) for _, f in terceros_activos.iterrows()}
        cuentas_activas = cuentas[cuentas["activa"].astype(str).apply(valor_si)]
        cuentas_resultado = cuentas_activas[cuentas_activas["tipo"].astype(str).isin(["Ingresos", "Egresos", "Activo"])]
        codigos_resultado = cuentas_resultado["codigo"].astype(str).tolist()
        nombres_cuenta = dict(zip(cuentas["codigo"].astype(str), cuentas["nombre"].astype(str)))
        cuentas_fondos = cuentas_activas[
            cuentas_activas["uso_automatico"].astype(str).isin(["Banco", "Caja"])
        ]["codigo"].astype(str).tolist()
        with st.form(f"operacion_nueva_{cliente}"):
            o1, o2, o3 = st.columns(3)
            fecha_op = o1.date_input("Fecha", value=date.today())
            tipo_op = o2.selectbox("Operación", ["Venta", "Compra", "Gasto", "Cobro", "Pago", "Aporte de socio", "Retiro de socio"])
            tercero_id = o3.selectbox("Cliente / proveedor", ids_terceros, format_func=lambda v: nombres_terceros.get(v, "Sin tercero / socio"))
            o4, o5, o6 = st.columns(3)
            tipo_comp = o4.text_input("Tipo de comprobante", placeholder="Factura A, ticket, recibo")
            punto_venta = o5.text_input("Punto de venta")
            numero = o6.text_input("Número")
            o7, o8, o9, o10 = st.columns(4)
            moneda = o7.selectbox("Moneda", ["ARS", "USD"])
            tipo_cambio = o8.number_input("Tipo de cambio", min_value=0.0001, value=1.0, step=1.0)
            neto = o9.number_input("Neto", min_value=0.0, value=0.0, step=100.0)
            iva = o10.number_input("IVA", min_value=0.0, value=0.0, step=100.0)
            o11, o12 = st.columns(2)
            otros = o11.number_input("Otros impuestos/importes", min_value=0.0, value=0.0, step=100.0)
            total = o12.number_input("Total", min_value=0.0, value=0.0, step=100.0, help="Si queda en cero, se calcula con neto + IVA + otros.")
            o13, o14, o15 = st.columns(3)
            condicion = o13.selectbox("Condición", ["Cuenta corriente", "Contado", "Tarjeta", "Transferencia", "Otro"])
            medio_pago = o14.text_input("Medio / referencia de pago")
            centro_costo = o15.text_input("Centro de costo / unidad")
            cuenta_origen = st.selectbox(
                "Caja o banco involucrado",
                [""] + cuentas_fondos,
                format_func=lambda v: f"{v} · {nombres_cuenta.get(v, '')}" if v else "No corresponde / usar cuenta general",
            )
            cuenta_resultado = st.selectbox("Categoría contable sugerida", [""] + codigos_resultado, format_func=lambda v: f"{v} · {nombres_cuenta.get(v, '')}" if v else "Dejar para que AM Consultora clasifique")
            es_personal = st.checkbox("Es un consumo o movimiento personal de socio")
            observaciones = st.text_area("Detalle de la operación")
            adjuntos = st.file_uploader("Respaldo", accept_multiple_files=True, type=["pdf", "png", "jpg", "jpeg", "xlsx", "xls", "csv"], key=f"adjuntos_operacion_{cliente}")
            guardar_operacion = st.form_submit_button("Guardar operación", type="primary")
        if guardar_operacion:
            total_final = total or (neto + iva + otros)
            periodo_op = fecha_op.strftime("%Y-%m")
            if _contable_periodo_esta_autorizado(cliente, periodo_op):
                st.error(
                    f"El período {periodo_op} está autorizado y no admite nuevas operaciones. "
                    "AM Consultora debe reabrirlo desde Contabilidad → Cierre mensual."
                )
            elif total_final <= 0:
                st.error("Ingresá un importe mayor que cero.")
            elif tipo_op in ["Venta", "Compra", "Gasto", "Cobro", "Pago"] and not tercero_id:
                st.error("Seleccioná primero un cliente o proveedor.")
            else:
                tercero = terceros_activos[terceros_activos["id"].astype(str).eq(tercero_id)].iloc[0].to_dict() if tercero_id else {}
                operacion_id = f"OPE-{uuid.uuid4().hex}"
                operacion = {
                    "id": operacion_id, "cliente": cliente, "periodo": periodo_op,
                    "fecha": fecha_op.isoformat(), "tipo_operacion": tipo_op,
                    "tercero_id": tercero_id, "tercero_cuit": tercero.get("cuit", ""),
                    "tercero_nombre": tercero.get("razon_social", ""), "tipo_comprobante": tipo_comp,
                    "punto_venta": punto_venta, "numero": numero, "moneda": moneda,
                    "tipo_cambio": tipo_cambio, "neto": neto, "iva": iva, "otros": otros,
                    "total": total_final, "importe_pesos": _operacion_importe_pesos(moneda, total_final, tipo_cambio),
                    "condicion_pago": condicion, "medio_pago": medio_pago, "cuenta_origen": cuenta_origen,
                    "cuenta_resultado": cuenta_resultado, "centro_costo": centro_costo,
                    "es_personal": "Sí" if es_personal else "No", "estado_revision": "Pendiente de revisión",
                    "observaciones": observaciones, "asiento_id": "", "fecha_carga": _fiscal_timestamp(),
                    "cargado_por": st.session_state.get("username", ""), "fecha_revision": "", "revisado_por": "",
                }
                _guardar_operacion_y_asiento(operacion, cuentas)
                for archivo in adjuntos or []:
                    _contable_guardar_archivo(cliente, periodo_op, "Respaldo operación", archivo, "Operación", operacion_id)
                registrar_actividad("crear", "gestion_contable", operacion_id, f"{tipo_op} · {periodo_op}")
                st.success("Operación guardada y asiento generado en borrador.")
                st.rerun()

    if seccion == "Corregir observadas":
        st.markdown("#### Corregir operaciones observadas")
        ids_obs = observadas_cliente["id"].astype(str).tolist()
        elegido_obs = st.selectbox("Operación observada", ids_obs, format_func=lambda oid: f"{observadas_cliente.set_index('id').loc[oid, 'fecha']} · {observadas_cliente.set_index('id').loc[oid, 'tipo_operacion']} · {observadas_cliente.set_index('id').loc[oid, 'tercero_nombre']}")
        op_obs = observadas_cliente[observadas_cliente["id"].astype(str).eq(elegido_obs)].iloc[0].to_dict()
        with st.form(f"corregir_observada_{elegido_obs}"):
            st.info(f"Observación de AM: {op_obs.get('observaciones') or 'Sin detalle'}")
            co1, co2, co3 = st.columns(3)
            neto_obs = co1.number_input("Neto", min_value=0.0, value=float(decimal_ar(op_obs.get("neto", 0))))
            iva_obs = co2.number_input("IVA", min_value=0.0, value=float(decimal_ar(op_obs.get("iva", 0))))
            total_obs = co3.number_input("Total", min_value=0.0, value=float(decimal_ar(op_obs.get("total", 0))))
            centro_obs = st.text_input("Centro de costo / unidad", value=str(op_obs.get("centro_costo", "")))
            personal_obs = st.checkbox("Es un movimiento personal de socio", value=valor_si(op_obs.get("es_personal", "No")))
            detalle_obs = st.text_area("Respuesta o detalle corregido")
            respaldo_obs = st.file_uploader("Nuevo respaldo", accept_multiple_files=True, type=["pdf", "png", "jpg", "jpeg", "xlsx", "xls", "csv"], key=f"respaldo_obs_{elegido_obs}")
            reenviar = st.form_submit_button("Reenviar a revisión", type="primary")
        if reenviar:
            if _contable_periodo_esta_autorizado(cliente, op_obs.get("periodo", "")):
                st.error(
                    f"El período {op_obs.get('periodo')} está autorizado. "
                    "AM Consultora debe reabrirlo antes de corregir esta operación."
                )
                st.stop()
            op_obs.update({
                "neto": neto_obs, "iva": iva_obs,
                "total": total_obs or neto_obs + iva_obs + float(decimal_ar(op_obs.get("otros", 0))),
                "importe_pesos": _operacion_importe_pesos(op_obs.get("moneda", "ARS"), total_obs or neto_obs + iva_obs + float(decimal_ar(op_obs.get("otros", 0))), op_obs.get("tipo_cambio", 1)),
                "centro_costo": centro_obs, "es_personal": "Sí" if personal_obs else "No",
                "observaciones": detalle_obs, "estado_revision": "Pendiente de revisión",
                "fecha_revision": "", "revisado_por": "",
            })
            _guardar_operacion_y_asiento(op_obs, cuentas)
            for archivo in respaldo_obs or []:
                _contable_guardar_archivo(cliente, op_obs["periodo"], "Respaldo operación", archivo, "Operación", elegido_obs)
            st.success("Corrección reenviada a AM Consultora.")
            st.rerun()

    if seccion == "Documentación":
        st.markdown("#### Bandeja inteligente de documentación")
        st.caption(
            "AM HUB identifica cada archivo, extrae la información disponible y prepara borradores. "
            "Nada se contabiliza definitivamente sin revisión."
        )
        bancos_cliente = cuentas[
            cuentas["activa"].astype(str).apply(valor_si)
            & cuentas["uso_automatico"].astype(str).eq("Banco")
            & cuentas["clave_origen"].astype(str).str.strip().ne("")
        ]["clave_origen"].astype(str).tolist() if not cuentas.empty else []
        with st.form(f"docs_contables_{cliente}"):
            d1, d2, d3 = st.columns(3)
            periodo_doc = d1.text_input("Período", value=date.today().strftime("%Y-%m"), placeholder="AAAA-MM")
            categoria_doc = d2.selectbox("Tipo esperado", ["Detección automática", "Extracto bancario", "Inventario", "Bienes de uso", "Apertura y ajustes", "Contrato", "Otro"])
            cuenta_banco_doc = d3.selectbox(
                "Cuenta bancaria (si corresponde)", [""] + bancos_cliente,
                help="Se usa solamente cuando el archivo es un extracto.",
            )
            docs = st.file_uploader("Archivos", accept_multiple_files=True, type=["pdf", "png", "jpg", "jpeg", "xlsx", "xls", "csv", "txt", "zip"], key=f"docs_gestion_{cliente}")
            guardar_docs = st.form_submit_button("Guardar y procesar", type="primary")
        if guardar_docs:
            if not re.fullmatch(r"20\d{2}-(0[1-9]|1[0-2])", periodo_doc):
                st.error("El período debe tener formato AAAA-MM.")
            elif _contable_periodo_esta_autorizado(cliente, periodo_doc):
                st.error(
                    f"El período {periodo_doc} está autorizado. AM Consultora debe reabrirlo antes de agregar documentación."
                )
            elif not docs:
                st.error("Seleccioná al menos un archivo.")
            else:
                resultados = []
                for archivo in docs:
                    analisis = _analizar_documento_contable(
                        archivo.name, archivo.getvalue(), cliente, cuenta_banco_doc,
                    )
                    tipo_detectado = str(analisis.get("tipo_detectado", "Otro"))
                    categoria_guardada = tipo_detectado if categoria_doc == "Detección automática" else categoria_doc
                    fiscal = analisis.get("fiscal", {})
                    categoria_fiscal = str(fiscal.get("categoria", "respaldo")) if isinstance(fiscal, dict) else "respaldo"
                    if categoria_fiscal != "respaldo":
                        try:
                            periodo_fiscal = cargar_periodo_fiscal(cliente, periodo_doc)
                            cantidad, movimientos, omitidos, avisos = guardar_lote_fiscal(
                                cliente, periodo_doc, periodo_fiscal["id"], [(archivo, "")],
                            )
                            analisis["estado_procesamiento"] = "Procesado"
                            analisis["resumen"].update({
                                "archivos_fiscales": cantidad, "movimientos_fiscales": movimientos,
                                "omitidos": omitidos, "avisos": avisos,
                            })
                        except Exception as exc:
                            analisis["estado_procesamiento"] = "Requiere revisión"
                            analisis["error"] = str(exc)
                    movimientos_banco = analisis.get("movimientos_banco")
                    if isinstance(movimientos_banco, pd.DataFrame) and not movimientos_banco.empty:
                        movimientos_periodo = movimientos_banco[
                            movimientos_banco["periodo"].astype(str).eq(periodo_doc)
                        ].copy()
                        if movimientos_periodo.empty:
                            analisis["estado_procesamiento"] = "Requiere revisión"
                            analisis["error"] = (
                                f"El extracto no contiene movimientos de {periodo_doc}. "
                                f"Períodos detectados: {analisis.get('periodo_detectado') or '—'}."
                            )
                        elif not cuenta_banco_doc:
                            analisis["estado_procesamiento"] = "Requiere revisión"
                            analisis["error"] = "Seleccioná la cuenta bancaria antes de importar el extracto."
                        else:
                            operaciones_periodo = operaciones[
                                operaciones["periodo"].astype(str).eq(periodo_doc)
                            ] if not operaciones.empty else operaciones
                            existentes_banco = _contable_cargar(
                                CONTABLE_BANCOS_PATH, BANCO_MOVIMIENTO_COLUMNAS, cliente, periodo_doc,
                            )
                            operaciones_usadas = set(
                                existentes_banco.loc[
                                    existentes_banco["conciliado"].astype(str).apply(valor_si),
                                    "match_operacion_id",
                                ].astype(str)
                            ) if not existentes_banco.empty else set()
                            if not operaciones_periodo.empty:
                                operaciones_periodo = operaciones_periodo[
                                    ~operaciones_periodo["id"].astype(str).isin(operaciones_usadas)
                                ]
                            propuestas = proponer_conciliacion_bancaria(
                                movimientos_periodo, operaciones_periodo,
                            )
                            ids_existentes = set(existentes_banco["id"].astype(str)) if not existentes_banco.empty else set()
                            nuevas = propuestas[~propuestas["id"].astype(str).isin(ids_existentes)]
                            _contable_upsert_dataframe(
                                CONTABLE_BANCOS_PATH, BANCO_MOVIMIENTO_COLUMNAS, nuevas,
                            )
                            analisis["estado_procesamiento"] = "Procesado"
                            analisis["resumen"].update({
                                "movimientos_importados": len(nuevas),
                                "coincidencias_propuestas": int(
                                    nuevas["match_operacion_id"].astype(str).str.strip().ne("").sum()
                                ) if not nuevas.empty else 0,
                            })
                    _contable_guardar_archivo(
                        cliente, periodo_doc, categoria_guardada, archivo,
                        "Documentación", "", analisis,
                    )
                    resultados.append({
                        "Archivo": archivo.name,
                        "Detectado": tipo_detectado,
                        "Confianza": f"{analisis.get('confianza', 0)}%",
                        "Estado": analisis.get("estado_procesamiento", "Guardado"),
                        "Acción": analisis.get("accion_sugerida", ""),
                        "Observación": analisis.get("error", ""),
                    })
                st.dataframe(pd.DataFrame(resultados), hide_index=True, use_container_width=True)
                st.success(f"Se procesaron {len(docs)} archivo(s). Revisá las propuestas antes de cerrar el mes.")
                st.rerun()
        if not archivos.empty:
            columnas_bandeja = [
                "periodo", "nombre", "tipo_detectado", "confianza",
                "estado_procesamiento", "accion_sugerida", "error_procesamiento",
                "fecha_carga", "cargado_por",
            ]
            st.dataframe(
                archivos.reindex(columns=columnas_bandeja).sort_values("fecha_carga", ascending=False),
                hide_index=True, use_container_width=True,
            )

    if seccion == "Revisión AM" and es_equipo:
        st.markdown("#### Bandeja de revisión de AM Consultora")
        pendientes = operaciones[operaciones["estado_revision"].astype(str).isin(["Pendiente de revisión", "Observada"])] if not operaciones.empty else operaciones
        if pendientes.empty:
            st.success("No hay operaciones pendientes de revisión.")
        else:
            st.dataframe(pendientes[["fecha", "tipo_operacion", "tercero_nombre", "importe_pesos", "centro_costo", "es_personal", "estado_revision"]], hide_index=True, use_container_width=True)
            ids = pendientes["id"].astype(str).tolist()
            elegido = st.selectbox("Operación", ids, format_func=lambda oid: f"{pendientes.set_index('id').loc[oid, 'fecha']} · {pendientes.set_index('id').loc[oid, 'tipo_operacion']} · {pendientes.set_index('id').loc[oid, 'tercero_nombre']}")
            op = pendientes[pendientes["id"].astype(str).eq(elegido)].iloc[0].to_dict()
            cuentas_activas = cuentas[cuentas["activa"].astype(str).apply(valor_si)]
            codigos = cuentas_activas["codigo"].astype(str).tolist()
            nombres = dict(zip(cuentas_activas["codigo"].astype(str), cuentas_activas["nombre"].astype(str)))
            with st.form(f"revisar_operacion_{elegido}"):
                cuenta_revision = st.selectbox("Cuenta contable", [""] + codigos, index=([""] + codigos).index(op.get("cuenta_resultado", "")) if op.get("cuenta_resultado", "") in codigos else 0, format_func=lambda v: f"{v} · {nombres.get(v, '')}" if v else "Sin clasificar")
                centro_revision = st.text_input("Centro de costo", value=str(op.get("centro_costo", "")))
                personal_revision = st.checkbox("Movimiento personal del socio", value=valor_si(op.get("es_personal", "No")))
                observacion_revision = st.text_area("Observación para el cliente", value=str(op.get("observaciones", "")))
                c_aprobar, c_observar = st.columns(2)
                aprobar = c_aprobar.form_submit_button("Aprobar y regenerar asiento", type="primary", use_container_width=True)
                observar = c_observar.form_submit_button("Devolver observada", use_container_width=True)
            if aprobar or observar:
                if _contable_periodo_esta_autorizado(cliente, op.get("periodo", "")):
                    st.error(
                        f"El período {op.get('periodo')} está autorizado. Reabrilo desde Contabilidad → Cierre mensual."
                    )
                    st.stop()
                op.update({
                    "cuenta_resultado": cuenta_revision, "centro_costo": centro_revision,
                    "es_personal": "Sí" if personal_revision else "No",
                    "observaciones": observacion_revision,
                    "estado_revision": "Aprobada" if aprobar else "Observada",
                    "fecha_revision": _fiscal_timestamp(), "revisado_por": st.session_state.get("username", ""),
                })
                if aprobar:
                    _contable_eliminar_borradores_generados(cliente, op["periodo"], ["Operación cliente"])
                    todas_periodo = operaciones[operaciones["periodo"].astype(str).eq(str(op["periodo"]))].copy()
                    todas_periodo.loc[todas_periodo["id"].astype(str).eq(elegido), list(op.keys())] = list(op.values())
                    for _, fila in todas_periodo.iterrows():
                        _guardar_operacion_y_asiento(fila.to_dict(), cuentas)
                else:
                    _contable_upsert_dataframe(CONTABLE_OPERACIONES_PATH, OPERACION_COLUMNAS, pd.DataFrame([op]))
                st.success("Operación actualizada.")
                st.rerun()

    if seccion == "Configuración" and es_equipo:
        _render_configuracion_gestion(cliente)


def render_contabilidad(cliente_fijo="", modo="admin"):
    header("Contabilidad", "Operaciones, conciliación, cierre mensual y estados contables")
    if st.session_state.get("role") not in ["admin_general", "admin", "equipo", "contador"]:
        st.error("Acceso restringido al equipo de AM Consultora.")
        return
    asegurar_tablas_contables()
    clientes = [cliente_fijo] if cliente_fijo else clientes_visibles_para_usuario()
    if not clientes:
        st.info("No hay clientes disponibles.")
        return
    cliente = cliente_fijo or st.selectbox("Cliente", clientes, key="contable_cliente")
    perfil_fiscal = cargar_perfil_fiscal(cliente)
    mes_cierre = int(decimal_ar(perfil_fiscal.get("mes_cierre_ejercicio", 12) or 12))
    mes_cierre = mes_cierre if 1 <= mes_cierre <= 12 else 12
    ejercicios_guardados = _contable_cargar(
        CONTABLE_EJERCICIOS_PATH, EJERCICIO_CONTABLE_COLUMNAS, cliente,
    )
    anio_actual = date.today().year
    opciones_ejercicio = {anio_actual - 1, anio_actual, anio_actual + 1}
    if not ejercicios_guardados.empty:
        opciones_ejercicio.update(
            pd.to_numeric(ejercicios_guardados["ejercicio"], errors="coerce").dropna().astype(int).tolist()
        )
    p1, p2, p3 = st.columns([1, 1, 1.3])
    ejercicio_num = p1.selectbox(
        "Ejercicio", sorted(opciones_ejercicio, reverse=True),
        index=sorted(opciones_ejercicio, reverse=True).index(anio_actual),
        key=f"contable_ejercicio_{cliente}",
    )
    ejercicio_contable, ejercicio_nuevo = _contable_ejercicio(cliente, ejercicio_num, mes_cierre)
    if ejercicio_nuevo:
        _contable_upsert_dataframe(
            CONTABLE_EJERCICIOS_PATH, EJERCICIO_CONTABLE_COLUMNAS,
            pd.DataFrame([ejercicio_contable]),
        )
    inicio_ejercicio, cierre_ejercicio, periodos_ejercicio = _rango_ejercicio(ejercicio_num, mes_cierre)
    periodo_actual = date.today().strftime("%Y-%m")
    periodo_default = periodo_actual if periodo_actual in periodos_ejercicio else periodos_ejercicio[-1]
    periodo = p2.selectbox(
        "Período", periodos_ejercicio,
        index=periodos_ejercicio.index(periodo_default), key=f"contable_periodo_{cliente}_{ejercicio_num}",
    )
    fecha_periodo = pd.Timestamp(f"{periodo}-01").date()
    if usar_postgres():
        contexto_contable = cargar_contexto_contable_postgres_cacheado(cliente, periodo)
        periodos_contables = contexto_contable["periodos"]
        periodo_contable = _contable_periodo_vacio(cliente, periodo) if periodos_contables.empty else periodos_contables.iloc[-1].to_dict()
    else:
        contexto_contable = None
        periodo_contable = _contable_periodo(cliente, periodo)
    p3.caption("Estado")
    p3.markdown(
        f"**Ejercicio {ejercicio_contable.get('estado', 'Abierto')}** · "
        f"período {periodo_contable.get('estado', 'Abierto')}"
    )
    p3.caption(f"{inicio_ejercicio.strftime('%d/%m/%Y')} al {cierre_ejercicio.strftime('%d/%m/%Y')}")

    if contexto_contable is not None:
        cuentas = contexto_contable["cuentas"]
        asientos = contexto_contable["asientos"]
        lineas = contexto_contable["lineas"]
        bancos = contexto_contable["bancos"]
        sueldos = contexto_contable["sueldos"]
    else:
        cuentas = _contable_cargar(CONTABLE_CUENTAS_PATH, CUENTA_COLUMNAS, cliente)
        asientos = _contable_cargar(CONTABLE_ASIENTOS_PATH, ASIENTO_COLUMNAS, cliente, periodo)
        lineas = _contable_cargar(CONTABLE_LINEAS_PATH, ASIENTO_LINEA_COLUMNAS, cliente, periodo)
        bancos = _contable_cargar(CONTABLE_BANCOS_PATH, BANCO_MOVIMIENTO_COLUMNAS, cliente, periodo)
        sueldos = _contable_cargar(CONTABLE_SUELDOS_PATH, SUELDO_COLUMNAS, cliente, periodo)

    seccion_sidebar = st.session_state.get("contable_seccion_sidebar", "")
    if seccion_sidebar in CONTABLE_SECCIONES:
        seccion = seccion_sidebar
    else:
        seccion = st.radio(
            "Sección contable",
            CONTABLE_SECCIONES,
            horizontal=True,
            label_visibility="collapsed",
            key=f"contable_seccion_{cliente}_{periodo}",
        )
    ejercicio_cerrado = str(ejercicio_contable.get("estado", "")) == "Cerrado"
    periodo_autorizado = str(periodo_contable.get("estado", "")) == "Autorizado"
    if ejercicio_cerrado and seccion in ["Preparar asientos", "Conciliación bancaria", "Cierre mensual"]:
        st.warning("El ejercicio está cerrado y no admite modificaciones. Podés consultar Resumen o Reportes.")
        return
    if periodo_autorizado and seccion in ["Preparar asientos", "Conciliación bancaria"]:
        st.warning(
            f"El período {periodo} está autorizado y permanece bloqueado. "
            "Para corregirlo, reabrilo desde Cierre mensual."
        )
        return

    if seccion == "Resumen":
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Asientos", len(asientos))
        m2.metric("Borradores", int(asientos["estado"].astype(str).eq("Borrador").sum()) if not asientos.empty else 0)
        m3.metric("Banco pendiente", int((~bancos["conciliado"].astype(str).str.casefold().isin(["sí", "si", "true", "1"])).sum()) if not bancos.empty else 0)
        m4.metric("Autorizados", int(asientos["estado"].astype(str).eq("Autorizado").sum()) if not asientos.empty else 0)
        if cuentas.empty:
            st.warning("Primero creá el plan de cuentas del cliente.")
        else:
            st.success(f"Plan activo con {len(cuentas)} cuentas. El período está listo para recibir borradores.")
        st.markdown("#### Circuito del período")
        estado_fiscal = cargar_periodo_fiscal(cliente, periodo)
        pasos = pd.DataFrame([
            {"Etapa": "Plan de cuentas", "Estado": "Listo" if not cuentas.empty else "Pendiente"},
            {"Etapa": "Papel fiscal", "Estado": "Listo" if str(estado_fiscal.get("ventas_neto", "")).strip() else "Pendiente"},
            {"Etapa": "Asientos", "Estado": "Listo" if not asientos.empty else "Pendiente"},
            {"Etapa": "Conciliación bancaria", "Estado": "Listo" if not bancos.empty and bancos["conciliado"].astype(str).apply(valor_si).all() else ("Pendiente" if not bancos.empty else "Sin extracto")},
            {"Etapa": "Cierre mensual", "Estado": periodo_contable.get("estado", "Abierto")},
        ])
        st.dataframe(pasos, hide_index=True, use_container_width=True)
    if seccion == "Operaciones cliente":
        render_gestion_contable_cliente(
            cliente,
            modo="equipo",
            mostrar_header=False,
            seccion_fija=st.session_state.get(
                "contable_operaciones_seccion_sidebar",
                "",
            ),
        )

    if seccion == "Ejercicio":
        st.markdown(f"#### Ejercicio {ejercicio_num}")
        st.caption(
            f"Comprende del {inicio_ejercicio.strftime('%d/%m/%Y')} al "
            f"{cierre_ejercicio.strftime('%d/%m/%Y')}. El plan maestro se congela al cerrarlo."
        )
        periodos_registrados = _contable_cargar(
            CONTABLE_PERIODOS_PATH, PERIODO_CONTABLE_COLUMNAS, cliente,
        )
        estados_periodos = dict(zip(
            periodos_registrados.get("periodo", pd.Series(dtype=str)).astype(str),
            periodos_registrados.get("estado", pd.Series(dtype=str)).astype(str),
        ))
        asientos_ejercicio, _ = _contable_datos_ejercicio(cliente, periodos_ejercicio)
        conteo_asientos = (
            asientos_ejercicio.groupby("periodo").size().to_dict()
            if not asientos_ejercicio.empty else {}
        )
        vista_periodos = pd.DataFrame([
            {
                "Período": valor,
                "Estado": estados_periodos.get(valor, "Sin movimientos"),
                "Asientos": int(conteo_asientos.get(valor, 0)),
            }
            for valor in periodos_ejercicio
        ])
        st.dataframe(vista_periodos, hide_index=True, use_container_width=True)
        borradores_ejercicio = (
            asientos_ejercicio[asientos_ejercicio["estado"].astype(str).eq("Borrador")]
            if not asientos_ejercicio.empty else asientos_ejercicio
        )
        e1, e2, e3 = st.columns(3)
        e1.metric("Estado", ejercicio_contable.get("estado", "Abierto"))
        e2.metric("Asientos", len(asientos_ejercicio))
        e3.metric("Borradores pendientes", len(borradores_ejercicio))
        if ejercicio_cerrado:
            st.success(
                f"Ejercicio cerrado por {ejercicio_contable.get('cerrado_por') or '—'} el "
                f"{ejercicio_contable.get('fecha_cierre_real') or '—'}."
            )
            if st.session_state.get("role") in ["admin_general", "admin"] and st.button(
                "Reabrir ejercicio", key=f"reabrir_ejercicio_{cliente}_{ejercicio_num}",
            ):
                ejercicio_contable.update({
                    "estado": "Abierto", "fecha_cierre_real": "", "cerrado_por": "",
                    "fecha_actualizacion": _fiscal_timestamp(),
                })
                _contable_upsert_dataframe(
                    CONTABLE_EJERCICIOS_PATH, EJERCICIO_CONTABLE_COLUMNAS,
                    pd.DataFrame([ejercicio_contable]),
                )
                st.success("Ejercicio reabierto.")
                st.rerun()
        else:
            st.caption("Para cerrar, todos los asientos cargados deben estar autorizados. Los meses sin actividad pueden quedar sin movimientos.")
            if st.button(
                "Cerrar ejercicio y congelar plan de cuentas", type="primary",
                disabled=not borradores_ejercicio.empty or cuentas.empty,
                key=f"cerrar_ejercicio_{cliente}_{ejercicio_num}",
            ):
                ahora = _fiscal_timestamp()
                ejercicio_contable.update({
                    "estado": "Cerrado", "plan_cuentas_json": _json_fiscal(cuentas.to_dict("records")),
                    "fecha_cierre_real": ahora, "cerrado_por": st.session_state.get("username", ""),
                    "fecha_actualizacion": ahora,
                })
                _contable_upsert_dataframe(
                    CONTABLE_EJERCICIOS_PATH, EJERCICIO_CONTABLE_COLUMNAS,
                    pd.DataFrame([ejercicio_contable]),
                )
                st.success("Ejercicio cerrado. El plan de cuentas quedó congelado para auditoría.")
                st.rerun()

    if False and seccion == "Plan de cuentas":
        st.markdown("#### Plan de cuentas del cliente")
        if cuentas.empty:
            st.caption("Se crea un plan base editable. Luego AM HUB reutiliza las mismas cuentas todos los meses.")
            if st.button("Crear plan de cuentas base", type="primary"):
                base = plan_cuentas_inicial(cliente, st.session_state.get("username", ""))
                _contable_upsert_dataframe(CONTABLE_CUENTAS_PATH, CUENTA_COLUMNAS, base)
                st.success("Plan de cuentas creado.")
                st.rerun()
        else:
            editor = cuentas[["id", "codigo", "nombre", "tipo", "naturaleza", "activa"]].copy()
            editado = st.data_editor(
                editor, hide_index=True, use_container_width=True, num_rows="dynamic",
                disabled=["id"], key=f"editor_cuentas_{cliente}",
                column_config={
                    "tipo": st.column_config.SelectboxColumn("Tipo", options=["Activo", "Pasivo", "Patrimonio neto", "Ingresos", "Egresos"]),
                    "naturaleza": st.column_config.SelectboxColumn("Naturaleza", options=["Deudora", "Acreedora"]),
                    "activa": st.column_config.SelectboxColumn("Activa", options=["Sí", "No"]),
                },
            )
            if st.button("Guardar plan de cuentas", type="primary"):
                filas = []
                for _, fila in editado.iterrows():
                    if not str(fila.get("codigo", "")).strip() or not str(fila.get("nombre", "")).strip():
                        continue
                    valor_id = fila.get("id", "")
                    cuenta_id = (
                        "" if pd.isna(valor_id) or str(valor_id).strip().casefold() in {"", "none", "nan"}
                        else str(valor_id).strip()
                    ) or f"CTA-{uuid.uuid4().hex}"
                    filas.append({
                        **{col: "" for col in CUENTA_COLUMNAS}, **fila.to_dict(),
                        "id": cuenta_id, "cliente": cliente, "origen": "Edición manual",
                        "fecha_actualizacion": _fiscal_timestamp(),
                        "actualizado_por": st.session_state.get("username", ""),
                    })
                _contable_upsert_dataframe(CONTABLE_CUENTAS_PATH, CUENTA_COLUMNAS, pd.DataFrame(filas))
                st.success("Plan actualizado.")
                st.rerun()

    if seccion == "Preparar asientos":
        st.markdown("#### Generar borradores desde la liquidación fiscal")
        if cuentas.empty:
            st.warning("Primero creá el plan de cuentas.")
        else:
            registro_fiscal = cargar_periodo_fiscal(cliente, periodo)
            papel_iva_autorizado = ultimo_papel_autorizado(
                registro_fiscal.get("id", ""), cliente, "IVA",
            )
            papel_iibb_autorizado = ultimo_papel_autorizado(
                registro_fiscal.get("id", ""), cliente, "IIBB",
            )
            movimientos_fiscales = _cargar_tabla_fiscal(
                FISCAL_MOVIMIENTOS_PATH, MOVIMIENTO_COLUMNAS, cliente, registro_fiscal.get("id", ""),
            )
            comprobantes_fiscales = movimientos_fiscales[
                movimientos_fiscales.get("clase", pd.Series(dtype=str)).astype(str).isin(
                    ["emitido", "recibido"]
                )
            ] if not movimientos_fiscales.empty else movimientos_fiscales
            operaciones_diarias = _contable_cargar(
                CONTABLE_OPERACIONES_PATH, OPERACION_COLUMNAS, cliente, periodo,
            )
            comprobantes_pendientes, comprobantes_controlados = (
                filtrar_comprobantes_ya_registrados(
                    comprobantes_fiscales, operaciones_diarias,
                )
            )
            g1, g2, g3 = st.columns(3)
            g1.metric("Comprobantes por contabilizar", len(comprobantes_pendientes))
            g2.metric("Papel fiscal", "Calculado" if str(registro_fiscal.get("ventas_neto", "")).strip() else "Pendiente")
            g3.metric("Borradores actuales", int(asientos["estado"].astype(str).eq("Borrador").sum()) if not asientos.empty else 0)
            st.caption(
                "Regenera comprobantes automáticamente. Las liquidaciones impositivas sólo se contabilizan "
                "cuando su papel está autorizado; los asientos autorizados y manuales no se modifican."
            )
            a1, a2 = st.columns(2)
            a1.info("IVA: autorizado" if papel_iva_autorizado else "IVA: pendiente de autorización")
            a2.info("IIBB: autorizado" if papel_iibb_autorizado else "IIBB: pendiente de autorización")
            if comprobantes_controlados:
                st.caption(
                    f"{comprobantes_controlados} comprobante(s) ya tienen una operación diaria equivalente; "
                    "se usan para control y no vuelven a contabilizarse."
                )
            if st.button("Generar o actualizar borradores", type="primary", disabled=movimientos_fiscales.empty):
                _contable_eliminar_borradores_generados(
                    cliente, periodo, ["Comprobante fiscal", "Papel de trabajo fiscal"],
                )
                cab1, lin1 = generar_asientos_comprobantes(
                    comprobantes_pendientes, cliente, periodo, st.session_state.get("username", ""),
                )
                registro_contable = dict(registro_fiscal)
                if not papel_iva_autorizado:
                    for campo in [
                        "iva_debito", "iva_credito", "iva_saldo_tecnico_anterior",
                        "iva_saldo_tecnico_favor", "iva_saldo_pagar", "iva_uso_libre",
                    ]:
                        registro_contable[campo] = "0"
                if not papel_iibb_autorizado:
                    for campo in [
                        "iibb_determinado", "iibb_saldo_pagar", "iibb_saldo_favor",
                        "iibb_retenciones", "iibb_percepciones",
                    ]:
                        registro_contable[campo] = "0"
                cab2, lin2 = generar_asientos_impuestos(
                    registro_contable, cliente, periodo, st.session_state.get("username", ""),
                )
                cab = pd.concat([cab1, cab2], ignore_index=True)
                lin = pd.concat([lin1, lin2], ignore_index=True)
                lin = _aplicar_mapeo_contable(lin, cuentas)
                cantidad = _contable_guardar_asientos(cab, lin)
                st.success(f"Se generaron {cantidad} asientos en borrador.")
                st.rerun()

    if seccion == "Conciliación bancaria":
        st.markdown("#### Extractos y conciliación")
        bancos_configurados = cuentas[
            cuentas["activa"].astype(str).str.casefold().isin(["sí", "si", "true", "1"])
            & cuentas["uso_automatico"].astype(str).eq("Banco")
            & cuentas["clave_origen"].astype(str).str.strip().ne("")
        ]["clave_origen"].astype(str).tolist() if not cuentas.empty else []
        if bancos_configurados:
            cuenta_bancaria = st.selectbox("Cuenta bancaria", bancos_configurados)
        else:
            cuenta_bancaria = st.text_input("Cuenta bancaria", placeholder="Ej.: Banco Galicia CC 1234")
            st.warning("Todavía no hay una cuenta bancaria específica vinculada. Configurala en Ficha cliente → Plan de cuentas.")
        archivo_banco = st.file_uploader(
            "Extracto bancario CSV o XLSX", type=["csv", "xlsx", "xls"], key=f"banco_archivo_{cliente}_{periodo}",
        )
        if archivo_banco and cuenta_bancaria:
            try:
                vista = parsear_extracto_bancario(
                    archivo_banco.getvalue(), archivo_banco.name, cliente, cuenta_bancaria,
                    st.session_state.get("username", ""),
                )
                vista = vista[vista["periodo"].astype(str).eq(periodo)].copy()
                st.caption(f"{len(vista)} movimiento(s) identificados para {periodo}.")
                st.dataframe(vista[["fecha", "descripcion", "debito", "credito", "saldo"]].head(50), hide_index=True, use_container_width=True)
                if st.button("Importar movimientos", type="primary", disabled=vista.empty):
                    existentes = set(bancos["id"].astype(str)) if not bancos.empty else set()
                    nuevos = vista[~vista["id"].astype(str).isin(existentes)]
                    operaciones_periodo = _contable_cargar(
                        CONTABLE_OPERACIONES_PATH, OPERACION_COLUMNAS, cliente, periodo,
                    )
                    usadas = set(
                        bancos.loc[
                            bancos["conciliado"].astype(str).apply(valor_si),
                            "match_operacion_id",
                        ].astype(str)
                    ) if not bancos.empty else set()
                    if not operaciones_periodo.empty:
                        operaciones_periodo = operaciones_periodo[
                            ~operaciones_periodo["id"].astype(str).isin(usadas)
                        ]
                    nuevos = proponer_conciliacion_bancaria(nuevos, operaciones_periodo)
                    _contable_upsert_dataframe(CONTABLE_BANCOS_PATH, BANCO_MOVIMIENTO_COLUMNAS, nuevos)
                    analisis_banco = {
                        "tipo_detectado": "Extracto bancario", "periodo_detectado": periodo,
                        "confianza": 95, "accion_sugerida": "Revisar propuestas de conciliación",
                        "estado_procesamiento": "Procesado",
                        "resumen": {
                            "movimientos_importados": len(nuevos),
                            "coincidencias_propuestas": int(nuevos["match_operacion_id"].astype(str).str.strip().ne("").sum()),
                        },
                    }
                    _contable_guardar_archivo(
                        cliente, periodo, "Extracto bancario", archivo_banco,
                        "Extracto bancario", "", analisis_banco,
                    )
                    st.success(
                        f"Se importaron {len(nuevos)} movimientos y se propusieron "
                        f"{analisis_banco['resumen']['coincidencias_propuestas']} coincidencias."
                    )
                    st.rerun()
            except Exception as exc:
                st.error(str(exc))
        pendientes = bancos[~bancos["conciliado"].astype(str).str.casefold().isin(["sí", "si", "true", "1"])].copy() if not bancos.empty else bancos
        if not pendientes.empty and not cuentas.empty:
            st.markdown("##### Movimientos pendientes")
            operaciones_periodo = _contable_cargar(
                CONTABLE_OPERACIONES_PATH, OPERACION_COLUMNAS, cliente, periodo,
            )
            if st.button("Buscar o actualizar coincidencias", key=f"buscar_matches_{cliente}_{periodo}"):
                usadas = set(
                    bancos.loc[
                        bancos["conciliado"].astype(str).apply(valor_si),
                        "match_operacion_id",
                    ].astype(str)
                )
                disponibles = operaciones_periodo[
                    ~operaciones_periodo["id"].astype(str).isin(usadas)
                ] if not operaciones_periodo.empty else operaciones_periodo
                propuestas = proponer_conciliacion_bancaria(pendientes, disponibles)
                _contable_upsert_dataframe(
                    CONTABLE_BANCOS_PATH, BANCO_MOVIMIENTO_COLUMNAS, propuestas,
                )
                st.success(
                    f"Se encontraron {int(propuestas['match_operacion_id'].astype(str).str.strip().ne('').sum())} coincidencias posibles."
                )
                st.rerun()
            codigos = cuentas[cuentas["activa"].astype(str).str.casefold().isin(["sí", "si", "true", "1"])]["codigo"].astype(str).tolist()
            pendientes.insert(0, "procesar", False)
            pendientes["accion"] = pendientes["match_operacion_id"].astype(str).apply(
                lambda valor: "Vincular operación existente" if valor.strip() else "Generar asiento nuevo"
            )
            editor_banco = st.data_editor(
                pendientes[["procesar", "id", "fecha", "descripcion", "debito", "credito", "accion", "match_confianza", "match_motivo", "cuenta_sugerida"]],
                hide_index=True, use_container_width=True,
                disabled=["id", "fecha", "descripcion", "debito", "credito", "match_confianza", "match_motivo"],
                column_config={
                    "procesar": st.column_config.CheckboxColumn("Aplicar"),
                    "accion": st.column_config.SelectboxColumn(
                        "Acción", options=["Vincular operación existente", "Generar asiento nuevo"],
                    ),
                    "cuenta_sugerida": st.column_config.SelectboxColumn("Contrapartida", options=codigos),
                }, key=f"editor_bancos_{cliente}_{periodo}",
            )
            if st.button("Aplicar conciliación seleccionada", type="primary"):
                seleccion = editor_banco[editor_banco["procesar"] == True]
                cabeceras, detalles, actualizados = [], [], []
                mapa = bancos.set_index("id").to_dict("index")
                mapa_operaciones = operaciones_periodo.set_index("id").to_dict("index") if not operaciones_periodo.empty else {}
                vinculados = 0
                for _, fila in seleccion.iterrows():
                    mov = mapa.get(str(fila["id"]), {})
                    if str(fila["accion"]) == "Vincular operación existente":
                        operacion_id = str(mov.get("match_operacion_id", ""))
                        operacion = mapa_operaciones.get(operacion_id)
                        if not operacion or not str(operacion.get("asiento_id", "")).strip():
                            continue
                        mov.update({
                            "conciliado": "Sí", "asiento_id": str(operacion.get("asiento_id", "")),
                            "estado_conciliacion": "Conciliado con operación", "match_operacion_id": operacion_id,
                        })
                        vinculados += 1
                    else:
                        cuenta_banco = _cuenta_banco_para_origen(cuentas, mov.get("cuenta_bancaria", ""))
                        cab, det = generar_asiento_banco(
                            mov, str(fila["cuenta_sugerida"]), st.session_state.get("username", ""),
                            cuenta_banco=cuenta_banco,
                        )
                        det = _aplicar_mapeo_contable(pd.DataFrame(det), cuentas).to_dict("records")
                        cabeceras.append(cab); detalles.extend(det)
                        mov.update({
                            "conciliado": "Sí", "asiento_id": cab["id"],
                            "cuenta_sugerida": str(fila["cuenta_sugerida"]),
                            "estado_conciliacion": "Contabilizado desde banco",
                        })
                    actualizados.append(mov)
                if cabeceras:
                    _contable_guardar_asientos(pd.DataFrame(cabeceras), pd.DataFrame(detalles))
                if actualizados:
                    _contable_upsert_dataframe(CONTABLE_BANCOS_PATH, BANCO_MOVIMIENTO_COLUMNAS, pd.DataFrame(actualizados))
                st.success(f"Se vincularon {vinculados} operaciones y se generaron {len(cabeceras)} asientos nuevos.")
                st.rerun()

    if seccion == "Cierre mensual":
        st.markdown("#### Cierre contable mensual")
        if periodo_autorizado:
            st.success(
                f"El período {periodo} fue autorizado por "
                f"{periodo_contable.get('autorizado_por') or 'AM Consultora'} el "
                f"{periodo_contable.get('fecha_autorizacion') or '—'}."
            )
            st.caption("Las operaciones y los asientos permanecen bloqueados y ya integran los reportes definitivos del ejercicio.")
            if st.session_state.get("role") in ["admin_general", "admin"] and st.button(
                "Reabrir período para correcciones", key=f"reabrir_periodo_{cliente}_{periodo}",
            ):
                ahora = _fiscal_timestamp()
                autorizados = asientos[asientos["estado"].astype(str).eq("Autorizado")].copy()
                if not autorizados.empty:
                    autorizados["estado"] = "Borrador"
                    autorizados["fecha_autorizacion"] = ""
                    autorizados["autorizado_por"] = ""
                    _contable_upsert_dataframe(CONTABLE_ASIENTOS_PATH, ASIENTO_COLUMNAS, autorizados)
                historial = str(periodo_contable.get("observaciones", "")).strip()
                marca = f"Reabierto {_fiscal_timestamp()} por {st.session_state.get('username', '')}."
                periodo_contable.update({
                    "estado": "Abierto", "fecha_autorizacion": "", "autorizado_por": "",
                    "observaciones": f"{historial}\n{marca}".strip(), "fecha_actualizacion": ahora,
                })
                _contable_upsert_dataframe(
                    CONTABLE_PERIODOS_PATH, PERIODO_CONTABLE_COLUMNAS, pd.DataFrame([periodo_contable]),
                )
                registrar_actividad("reabrir", "periodo_contable", periodo_contable["id"], f"{cliente} · {periodo}")
                st.success("Período reabierto. Los asientos volvieron a Borrador.")
                st.rerun()
            return

        st.caption("Revisá los controles. Al autorizar, el mes queda bloqueado y pasa a integrar los reportes definitivos.")
        if not cuentas.empty:
            with st.expander("Agregar asiento de apertura o ajuste manual", expanded=False):
                codigos_cuentas = cuentas[
                    cuentas["activa"].astype(str).str.casefold().isin(["sí", "si", "true", "1"])
                ]["codigo"].astype(str).tolist()
                fecha_manual = st.date_input("Fecha del asiento", value=fecha_periodo, key=f"fecha_manual_{cliente}_{periodo}")
                descripcion_manual = st.text_input("Descripción", placeholder="Ej.: Asiento de apertura", key=f"descripcion_manual_{cliente}_{periodo}")
                plantilla_manual = pd.DataFrame([
                    {"cuenta_codigo": codigos_cuentas[0] if codigos_cuentas else "", "debe": 0.0, "haber": 0.0, "detalle": ""},
                    {"cuenta_codigo": codigos_cuentas[0] if codigos_cuentas else "", "debe": 0.0, "haber": 0.0, "detalle": ""},
                ])
                lineas_manuales = st.data_editor(
                    plantilla_manual, num_rows="dynamic", hide_index=True, use_container_width=True,
                    key=f"lineas_manual_{cliente}_{periodo}",
                    column_config={
                        "cuenta_codigo": st.column_config.SelectboxColumn("Cuenta", options=codigos_cuentas, required=True),
                        "debe": st.column_config.NumberColumn("Debe", min_value=0.0, format="%.2f"),
                        "haber": st.column_config.NumberColumn("Haber", min_value=0.0, format="%.2f"),
                    },
                )
                if st.button("Guardar asiento manual", type="primary", key=f"guardar_manual_{cliente}_{periodo}"):
                    mapa_nombres = dict(zip(cuentas["codigo"].astype(str), cuentas["nombre"].astype(str)))
                    filas_manual = []
                    for _, fila in lineas_manuales.iterrows():
                        if decimal_ar(fila.get("debe", 0)) == 0 and decimal_ar(fila.get("haber", 0)) == 0:
                            continue
                        codigo = str(fila.get("cuenta_codigo", ""))
                        filas_manual.append({
                            "cuenta_codigo": codigo, "cuenta_nombre": mapa_nombres.get(codigo, ""),
                            "debe": fila.get("debe", 0), "haber": fila.get("haber", 0),
                            "detalle": str(fila.get("detalle", "")),
                        })
                    try:
                        cab, det = crear_asiento_manual(
                            cliente, periodo, fecha_manual.isoformat(), descripcion_manual,
                            filas_manual, st.session_state.get("username", ""),
                            "Asiento de apertura" if "apertura" in descripcion_manual.casefold() else "Asiento manual",
                        )
                        _contable_guardar_asientos(pd.DataFrame([cab]), pd.DataFrame(det))
                        st.success("Asiento manual guardado en borrador.")
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
        controles = validar_asientos(asientos, lineas)
        if asientos.empty:
            st.info("Todavía no hay asientos para revisar.")
        else:
            totales = dict(zip(controles["asiento_id"].astype(str), controles["balanceado"]))
            vista = asientos[["id", "fecha", "tipo", "descripcion", "origen", "estado"]].copy()
            vista["balanceado"] = vista["id"].astype(str).map(totales).fillna(False)
            st.dataframe(vista, hide_index=True, use_container_width=True)
            asiento_id = st.selectbox("Ver asiento", vista["id"].astype(str), format_func=lambda aid: f"{vista.set_index('id').loc[aid, 'fecha']} · {vista.set_index('id').loc[aid, 'descripcion']}")
            detalle = lineas[lineas["asiento_id"].astype(str).eq(asiento_id)]
            st.dataframe(detalle[["cuenta_codigo", "cuenta_nombre", "debe", "haber", "tercero_nombre", "comprobante"]], hide_index=True, use_container_width=True)
            borradores = asientos[asientos["estado"].astype(str).eq("Borrador")]
            operaciones_mes = _contable_cargar(CONTABLE_OPERACIONES_PATH, OPERACION_COLUMNAS, cliente, periodo)
            operaciones_sin_revisar = operaciones_mes[
                ~operaciones_mes["estado_revision"].astype(str).eq("Aprobada")
            ] if not operaciones_mes.empty else operaciones_mes
            bancos_pendientes = bancos[
                ~bancos["conciliado"].astype(str).apply(valor_si)
            ] if not bancos.empty else bancos
            bancos_configurados = cuentas[
                cuentas["activa"].astype(str).apply(valor_si)
                & cuentas["uso_automatico"].astype(str).eq("Banco")
                & cuentas["clave_origen"].astype(str).str.strip().ne("")
            ] if not cuentas.empty else cuentas
            registro_fiscal = cargar_periodo_fiscal(cliente, periodo)
            periodo_fiscal_id = registro_fiscal.get("id", "")
            requiere_iva = str(perfil_fiscal.get("condicion_iva", "")).strip() == "Responsable inscripto"
            requiere_iibb = str(perfil_fiscal.get("iibb_regimen", "")).strip() not in ["", "Exento"]
            iva_listo = (not requiere_iva) or bool(ultimo_papel_autorizado(periodo_fiscal_id, cliente, "IVA"))
            iibb_listo = (not requiere_iibb) or bool(ultimo_papel_autorizado(periodo_fiscal_id, cliente, "IIBB"))
            asientos_balanceados = not borradores.empty and all(
                bool(totales.get(aid, False)) for aid in borradores["id"].astype(str)
            )
            confirmar_sin_banco = True
            if not bancos_configurados.empty and bancos.empty:
                confirmar_sin_banco = st.checkbox(
                    "Confirmo que el período no tuvo movimientos bancarios para importar",
                    key=f"sin_banco_{cliente}_{periodo}",
                )
            banco_listo = bancos_pendientes.empty and confirmar_sin_banco
            controles_cierre = pd.DataFrame([
                {"Control": "Plan de cuentas", "Estado": "Listo" if not cuentas.empty else "Pendiente", "Detalle": f"{len(cuentas)} cuentas" if not cuentas.empty else "Crear el plan base"},
                {"Control": "Operaciones del cliente", "Estado": "Listo" if operaciones_sin_revisar.empty else "Pendiente", "Detalle": f"{len(operaciones_sin_revisar)} sin revisar"},
                {"Control": "Asientos balanceados", "Estado": "Listo" if asientos_balanceados else "Pendiente", "Detalle": f"{len(borradores)} borradores"},
                {"Control": "IVA", "Estado": "Listo" if iva_listo else "Pendiente", "Detalle": "Papel autorizado" if requiere_iva else "No requerido por la ficha fiscal"},
                {"Control": "Ingresos Brutos", "Estado": "Listo" if iibb_listo else "Pendiente", "Detalle": "Papel autorizado" if requiere_iibb else "No requerido por la ficha fiscal"},
                {"Control": "Conciliación bancaria", "Estado": "Listo" if banco_listo else "Pendiente", "Detalle": f"{len(bancos_pendientes)} movimientos pendientes" if not bancos.empty else ("Sin movimientos confirmado" if confirmar_sin_banco else "Confirmar ausencia de movimientos")},
            ])
            st.markdown("##### Controles previos")
            st.dataframe(controles_cierre, hide_index=True, use_container_width=True)
            todos_balanceados = (
                asientos_balanceados and operaciones_sin_revisar.empty
                and iva_listo and iibb_listo and banco_listo
            )
            if not operaciones_sin_revisar.empty:
                st.warning(f"Hay {len(operaciones_sin_revisar)} operación(es) del cliente pendientes u observadas. Revisalas antes de autorizar el mes.")
            observaciones_cierre = st.text_area(
                "Observaciones del cierre", value=str(periodo_contable.get("observaciones", "")),
                key=f"observaciones_cierre_{cliente}_{periodo}",
            )
            st.caption("Autorizar convierte todos los borradores balanceados del período en asientos definitivos y deja registro del usuario y fecha.")
            if st.button("Autorizar período", type="primary", disabled=not todos_balanceados):
                ahora = _fiscal_timestamp()
                actualizados = borradores.copy()
                actualizados["estado"] = "Autorizado"
                actualizados["fecha_autorizacion"] = ahora
                actualizados["autorizado_por"] = st.session_state.get("username", "")
                _contable_upsert_dataframe(CONTABLE_ASIENTOS_PATH, ASIENTO_COLUMNAS, actualizados)
                periodo_contable.update({
                    "estado": "Autorizado", "fecha_autorizacion": ahora,
                    "autorizado_por": st.session_state.get("username", ""),
                    "observaciones": observaciones_cierre, "fecha_actualizacion": ahora,
                })
                _contable_upsert_dataframe(CONTABLE_PERIODOS_PATH, PERIODO_CONTABLE_COLUMNAS, pd.DataFrame([periodo_contable]))
                registrar_actividad("autorizar", "periodo_contable", periodo_contable["id"], f"{cliente} · {periodo}")
                st.success("Período autorizado. Los asientos ya integran los reportes definitivos.")
                st.rerun()

    if seccion == "Reportes":
        st.markdown("#### Libros y balance")
        alcance_reporte = st.radio(
            "Alcance", ["Mes seleccionado", "Ejercicio completo"], horizontal=True,
            key=f"alcance_reporte_{cliente}_{ejercicio_num}_{periodo}",
        )
        incluir_borradores = st.checkbox("Incluir borradores (reporte provisorio)", value=False)
        if alcance_reporte == "Ejercicio completo":
            asientos_base, lineas_base = _contable_datos_ejercicio(cliente, periodos_ejercicio)
            etiqueta_reporte = f"ejercicio_{ejercicio_num}"
        else:
            asientos_base, lineas_base = asientos, lineas
            etiqueta_reporte = periodo
        asientos_reporte = asientos_base if incluir_borradores else asientos_base[asientos_base["estado"].astype(str).eq("Autorizado")]
        ids_reporte = set(asientos_reporte["id"].astype(str))
        lineas_reporte = lineas_base[lineas_base["asiento_id"].astype(str).isin(ids_reporte)].copy()
        reporte = balance_sumas_saldos(lineas_reporte, cuentas)
        if reporte.empty:
            st.info("No hay movimientos para el reporte seleccionado.")
        else:
            t1, t2, t3, t4 = st.columns(4)
            t1.metric("Debe", _fiscal_moneda(sum(reporte["debe"], Decimal("0"))))
            t2.metric("Haber", _fiscal_moneda(sum(reporte["haber"], Decimal("0"))))
            t3.metric("Saldo deudor", _fiscal_moneda(sum(reporte["saldo_deudor"], Decimal("0"))))
            t4.metric("Saldo acreedor", _fiscal_moneda(sum(reporte["saldo_acreedor"], Decimal("0"))))
            st.markdown("##### Balance de sumas y saldos")
            st.dataframe(reporte, hide_index=True, use_container_width=True)
            st.download_button(
                "Descargar sumas y saldos", reporte.to_csv(index=False).encode("utf-8-sig"),
                file_name=f"sumas_y_saldos_{cliente}_{etiqueta_reporte}.csv".replace(" ", "_"), mime="text/csv",
            )
            with st.expander("Libro Diario"):
                diario = lineas_reporte.merge(
                    asientos_reporte[["id", "fecha", "descripcion", "estado"]],
                    left_on="asiento_id", right_on="id", how="left",
                )
                st.dataframe(diario[["fecha", "descripcion", "cuenta_codigo", "cuenta_nombre", "debe", "haber", "estado"]], hide_index=True, use_container_width=True)
            mayor = libro_mayor(lineas_reporte, asientos_reporte)
            with st.expander("Libro Mayor"):
                st.dataframe(mayor, hide_index=True, use_container_width=True)
                st.download_button(
                    "Descargar Libro Mayor", mayor.to_csv(index=False).encode("utf-8-sig"),
                    file_name=f"libro_mayor_{cliente}_{etiqueta_reporte}.csv".replace(" ", "_"),
                    mime="text/csv", key=f"descargar_mayor_{cliente}_{etiqueta_reporte}",
                )


def _cargar_fuente_libro_iva(documentos, periodo_id, periodo):
    if documentos is None or documentos.empty:
        return {}, {}
    candidatos = documentos[
        documentos["categoria"].astype(str).eq("libro_iva_digital")
    ].copy()
    if candidatos.empty:
        return {}, {}
    candidatos = candidatos.sort_values("fecha_carga", ascending=False)
    for _, documento in candidatos.iterrows():
        resumen = {}
        try:
            resumen = json.loads(str(documento.get("resumen_json", "") or "{}"))
        except (TypeError, ValueError, json.JSONDecodeError):
            resumen = {}
        if not resumen:
            dato = cargar_archivo_fiscal(str(documento["id"]), periodo_id)
            contenido = str(dato.get("contenido_base64", ""))
            if contenido:
                try:
                    import am_hub_fiscal as fiscal_motor
                    extractor = getattr(fiscal_motor, "extraer_libro_iva_pdf", None)
                    resumen = extractor(base64.b64decode(contenido)) if extractor else {}
                    if resumen:
                        _actualizar_resumen_archivo_fiscal(documento["id"], resumen)
                except Exception:
                    LOGGER.exception("No se pudo leer el Libro IVA Digital")
        if resumen and str(resumen.get("periodo", "")) == str(periodo):
            return resumen, documento.to_dict()
    return {}, {}


def _filas_libro_iva(resumen_libro):
    ventas = resumen_libro.get("ventas", {})
    nc_ventas = resumen_libro.get("nc_ventas", {})
    compras = resumen_libro.get("compras", {})
    nc_compras = resumen_libro.get("nc_compras", {})
    return pd.DataFrame([
        {"Sección": "Ventas", "Concepto": "Operaciones de venta", "Neto gravado": decimal_ar(ventas.get("neto", 0)), "Exento / no gravado": decimal_ar(ventas.get("exento", 0)), "IVA": decimal_ar(ventas.get("iva", 0))},
        {"Sección": "Ventas", "Concepto": "Notas de crédito de ventas", "Neto gravado": decimal_ar(nc_ventas.get("neto", 0)), "Exento / no gravado": decimal_ar(nc_ventas.get("exento", 0)), "IVA": decimal_ar(nc_ventas.get("iva", 0))},
        {"Sección": "Ventas", "Concepto": "Exportaciones", "Neto gravado": decimal_ar(resumen_libro.get("exportaciones", 0)), "Exento / no gravado": Decimal("0"), "IVA": Decimal("0")},
        {"Sección": "Compras", "Concepto": "Operaciones de compra", "Neto gravado": decimal_ar(compras.get("neto", 0)), "Exento / no gravado": decimal_ar(compras.get("exento", 0)), "IVA": decimal_ar(compras.get("iva", 0))},
        {"Sección": "Compras", "Concepto": "Notas de crédito de compras", "Neto gravado": decimal_ar(nc_compras.get("neto", 0)), "Exento / no gravado": decimal_ar(nc_compras.get("exento", 0)), "IVA": decimal_ar(nc_compras.get("iva", 0))},
        {"Sección": "Compras", "Concepto": "Operaciones sin crédito fiscal", "Neto gravado": decimal_ar(resumen_libro.get("compras_sin_credito", 0)), "Exento / no gravado": Decimal("0"), "IVA": Decimal("0")},
    ])


def _mostrar_cuadro_libro_iva(titulo, resumen_libro):
    st.markdown(f"##### {titulo}")
    tabla = _filas_libro_iva(resumen_libro).copy()
    for columna in ["Neto gravado", "Exento / no gravado", "IVA"]:
        tabla[columna] = tabla[columna].apply(_fiscal_moneda)
    st.dataframe(tabla, hide_index=True, use_container_width=True)


def _mostrar_comparacion_libro_iva(calculado, oficial):
    filas_calculo = _filas_libro_iva(calculado)
    filas_oficial = _filas_libro_iva(oficial)
    filas = []
    for indice in range(len(filas_calculo)):
        for campo in ["Neto gravado", "Exento / no gravado", "IVA"]:
            am_hub = decimal_ar(filas_calculo.iloc[indice][campo])
            organismo = decimal_ar(filas_oficial.iloc[indice][campo])
            if am_hub or organismo:
                filas.append({
                    "Concepto": filas_calculo.iloc[indice]["Concepto"],
                    "Campo": campo, "AM HUB": _fiscal_moneda(am_hub),
                    "Libro IVA": _fiscal_moneda(organismo),
                    "Diferencia": _fiscal_moneda(am_hub - organismo),
                    "Control": "Coincide" if abs(am_hub - organismo) < Decimal("0.01") else "Revisar",
                })
    comparacion = pd.DataFrame(filas)
    if comparacion.empty or comparacion["Control"].eq("Coincide").all():
        st.success("El cuadro de AM HUB coincide con el Libro IVA Digital cargado.")
    else:
        st.warning("Hay diferencias con el Libro IVA Digital. Revisalas antes de autorizar.")
    st.dataframe(comparacion, hide_index=True, use_container_width=True)


def _render_papel_iva(cliente, periodo, periodo_id, registro, movimientos, documentos):
    calculado = _resumen_libro_iva_local(movimientos)
    oficial, documento_oficial = _cargar_fuente_libro_iva(documentos, periodo_id, periodo)
    papeles = cargar_papeles_fiscales(periodo_id, cliente, "IVA")
    ultimo = papeles.iloc[0].to_dict() if not papeles.empty else {}
    st.markdown("#### Papel de trabajo IVA")
    st.caption(
        f"{periodo} · " + (
            f"última versión v{ultimo.get('version')} · {ultimo.get('estado')}"
            if ultimo else "todavía sin versión guardada"
        )
    )
    _mostrar_cuadro_libro_iva("Libro IVA calculado por AM HUB", calculado)
    if oficial:
        with st.expander("Contraste con Libro IVA Digital F.2083", expanded=True):
            st.caption(
                f"Fuente: {documento_oficial.get('nombre', '')} · transacción {oficial.get('transaccion', '—')}"
            )
            _mostrar_comparacion_libro_iva(calculado, oficial)
    else:
        st.info("Cargá el F.2083 en Documentación para contrastar este cuadro con el Libro IVA Digital oficial.")

    percepciones_iva = movimientos[
        movimientos["impuesto"].astype(str).eq("IVA")
        & movimientos["clase"].astype(str).eq("percepcion")
    ].copy() if not movimientos.empty else pd.DataFrame()
    if not percepciones_iva.empty:
        with st.expander("Revisar retenciones y percepciones de IVA", expanded=False):
            editor = percepciones_iva[["id", "computado", "fecha", "cuit_contraparte", "regimen", "importe"]].copy()
            editor["computado"] = editor["computado"].astype(str).str.casefold().isin(["sí", "si", "true", "1"])
            editado = st.data_editor(
                editor, hide_index=True,
                disabled=["id", "fecha", "cuit_contraparte", "regimen", "importe"],
                column_config={"computado": st.column_config.CheckboxColumn("Computar")},
                use_container_width=True, key=f"fiscal_percepciones_{periodo_id}",
            )
            if st.button("Guardar selección", key=f"guardar_computado_{periodo_id}"):
                mapa = dict(zip(editado["id"].astype(str), editado["computado"]))
                movimientos["computado"] = movimientos.apply(
                    lambda fila: ("Sí" if mapa[str(fila["id"])] else "No") if str(fila["id"]) in mapa else fila["computado"], axis=1,
                )
                _guardar_movimientos_periodo(periodo_id, movimientos)
                st.success("Selección actualizada.")
                st.rerun()

    with st.form(f"papel_iva_{periodo_id}"):
        i1, i2, i3 = st.columns(3)
        tecnico_anterior = i1.number_input("Saldo técnico anterior", value=float(decimal_ar(registro.get("iva_saldo_tecnico_anterior", 0))), step=100.0)
        libre_anterior = i2.number_input("Saldo libre anterior", value=float(decimal_ar(registro.get("iva_saldo_libre_anterior", 0))), step=100.0)
        iva_ajustes = i3.number_input("Otros créditos/ajustes", value=float(decimal_ar(registro.get("iva_ajustes", 0))), step=100.0)
        i4, i5 = st.columns(2)
        uso_libre = i4.number_input("Saldo libre a utilizar", value=float(decimal_ar(registro.get("iva_uso_libre", 0))), step=100.0)
        venc_iva = i5.date_input("Vencimiento IVA", value=_fecha_fiscal(registro.get("fecha_vencimiento_iva", "")))
        responsable = st.text_input("Responsable interno", value=str(registro.get("responsable", "")))
        observaciones = st.text_area("Observaciones IVA", value=str(registro.get("observaciones", "")), height=80)
        guardar = st.form_submit_button("Calcular y guardar nueva versión IVA", type="primary")
    if guardar:
        resumen_actual = resumir_movimientos(movimientos)
        iva_calc = calcular_iva(
            resumen_actual["iva_debito"], resumen_actual["iva_credito"],
            tecnico_anterior, libre_anterior, resumen_actual["iva_percepciones"],
            iva_ajustes, uso_libre,
        )
        _registrar_ajuste_fiscal(
            periodo_id, cliente, periodo, "IVA", "Otros créditos/ajustes IVA",
            registro.get("iva_ajustes", 0), iva_ajustes, observaciones,
        )
        registro.update({
            "ventas_neto": resumen_actual["ventas_neto"], "iva_debito": resumen_actual["iva_debito"],
            "compras_neto": resumen_actual["compras_neto"], "iva_credito": resumen_actual["iva_credito"],
            "iva_saldo_tecnico_anterior": tecnico_anterior, "iva_saldo_libre_anterior": libre_anterior,
            "iva_deducciones": resumen_actual["iva_percepciones"], "iva_ajustes": iva_ajustes,
            "iva_uso_libre": uso_libre, "iva_saldo_tecnico_favor": iva_calc["saldo_tecnico_favor"],
            "iva_saldo_libre_favor": iva_calc["saldo_libre_favor"], "iva_saldo_pagar": iva_calc["saldo_pagar"],
            "fecha_vencimiento_iva": venc_iva.isoformat(), "responsable": responsable,
            "observaciones": observaciones, "fecha_actualizacion": _fiscal_timestamp(),
            "actualizado_por": st.session_state.get("username", ""),
        })
        _upsert_tabla_fiscal(FISCAL_PERIODOS_PATH, FISCAL_PERIODO_COLUMNAS, registro)
        guardar_version_papel_fiscal(
            cliente, periodo, periodo_id, "IVA",
            {"libro_iva": calculado, "liquidacion": iva_calc, "registro": {k: registro.get(k, "") for k in FISCAL_PERIODO_COLUMNAS if k.startswith("iva_") or k in {"ventas_neto", "compras_neto", "fecha_vencimiento_iva"}}},
            oficial, observaciones,
        )
        st.success("Nueva versión del papel IVA guardada. Revisala y autorizala desde Revisar y autorizar.")
        st.rerun()

    if str(registro.get("iva_debito", "")).strip():
        st.markdown("##### Último resultado calculado")
        r1, r2, r3 = st.columns(3)
        r1.metric("IVA a pagar", _fiscal_moneda(registro.get("iva_saldo_pagar", 0)))
        r2.metric("Saldo técnico a favor", _fiscal_moneda(registro.get("iva_saldo_tecnico_favor", 0)))
        r3.metric("Saldo libre a favor", _fiscal_moneda(registro.get("iva_saldo_libre_favor", 0)))


def _render_papel_iibb(cliente, periodo, periodo_id, perfil, registro, movimientos):
    resumen_actual = resumir_movimientos(movimientos)
    es_convenio = str(perfil.get("iibb_regimen", "")).strip() == "Convenio Multilateral"
    regimen = "Convenio Multilateral · CM03" if es_convenio else f"Contribuyente local · {perfil.get('iibb_jurisdiccion') or 'jurisdicción sin definir'}"
    papeles = cargar_papeles_fiscales(periodo_id, cliente, "IIBB")
    ultimo = papeles.iloc[0].to_dict() if not papeles.empty else {}
    st.markdown(f"#### Papel de trabajo IIBB — {regimen}")
    st.caption(
        f"{periodo} · cálculo interno para contrastar con el borrador oficial; AM HUB no presenta la DDJJ. "
        + (f"Última versión v{ultimo.get('version')} · {ultimo.get('estado')}." if ultimo else "Todavía sin versión guardada.")
    )
    m1, m2, m3 = st.columns(3)
    m1.metric("Ventas netas sugeridas", _fiscal_moneda(resumen_actual["ventas_neto"]))
    m2.metric("Retenciones importadas", _fiscal_moneda(resumen_actual["iibb_retenciones"]))
    m3.metric("Percepciones importadas", _fiscal_moneda(resumen_actual["iibb_percepciones"]))

    detalle_guardado = cargar_iibb_jurisdicciones(periodo_id, cliente) if es_convenio else cargar_iibb_actividades(periodo_id, cliente)
    cm05 = cargar_coeficientes_cm05(cliente, periodo_aplicacion_cm05(str(periodo))) if es_convenio else pd.DataFrame()
    if es_convenio:
        aplicacion = periodo_aplicacion_cm05(str(periodo))
        if cm05.empty:
            st.warning(f"No hay CM05 cargado para el período de aplicación {aplicacion}. Podés completar los coeficientes manualmente, pero deben sumar 1,0000.")
        else:
            st.success(f"Coeficientes unificados tomados del CM05 aplicable {aplicacion}. SIRCREB/SIRCUPA se informa como deducción, nunca como coeficiente.")

    with st.form(f"papel_iibb_{periodo_id}"):
        base_iibb = float(decimal_ar(registro.get("iibb_base", resumen_actual["ventas_neto"]) or resumen_actual["ventas_neto"]))
        tasa_iibb = 0.0
        recaudaciones = 0.0
        if es_convenio:
            base_iibb = st.number_input("Base general del período", value=base_iibb, step=100.0)
            columnas = [
                "codigo", "jurisdiccion", "actividad", "base_actividad", "coeficiente", "alicuota",
                "retenciones", "percepciones", "recaudaciones_bancarias", "saldo_favor_anterior",
                "otros_creditos", "valores_suman",
            ]
            base_editor = (_plantilla_iibb_convenio_con_arrastre(cliente, periodo, perfil.get("actividad_principal", ""))
                           if detalle_guardado.empty else detalle_guardado.reindex(columns=columnas).copy())
            for columna in columnas[3:]:
                base_editor[columna] = base_editor[columna].apply(lambda v: None if str(v).strip() in {"", "nan"} else float(decimal_ar(v)))
            detalle_editado = st.data_editor(
                base_editor, hide_index=True, use_container_width=True, num_rows="dynamic",
                column_config={
                    "base_actividad": st.column_config.NumberColumn("Base propia", help="Vacío: usa la base general", format="%.2f"),
                    "coeficiente": st.column_config.NumberColumn("Coef. CM05", min_value=0.0, max_value=1.0, format="%.4f"),
                    "alicuota": st.column_config.NumberColumn("Alícuota %", min_value=0.0, max_value=20.0, format="%.4f"),
                    "recaudaciones_bancarias": st.column_config.NumberColumn("SIRCREB/SIRCUPA", format="%.2f"),
                }, key=f"fiscal_convenio_{periodo_id}",
            )
            saldo_anterior = otros = ajustes = 0.0
            st.caption(f"Control actual de coeficientes: {_total_coeficientes_convenio(detalle_editado):.4f} (debe ser 1,0000).")
            venc_iibb = st.date_input("Vencimiento CM03", value=_fecha_fiscal(registro.get("fecha_vencimiento_iibb", "")))
        else:
            columnas = ["codigo", "actividad", "tratamiento", "base_imponible", "alicuota"]
            base_editor = (_plantilla_iibb_local(perfil, base_iibb) if detalle_guardado.empty
                           else detalle_guardado.reindex(columns=columnas).copy())
            for columna in ["base_imponible", "alicuota"]:
                base_editor[columna] = base_editor[columna].apply(lambda v: float(decimal_ar(v)))
            st.caption("Separá las actividades gravadas, exentas y no gravadas. El impuesto se calcula sólo sobre las gravadas.")
            detalle_editado = st.data_editor(
                base_editor, hide_index=True, use_container_width=True, num_rows="dynamic",
                column_config={
                    "tratamiento": st.column_config.SelectboxColumn("Tratamiento", options=["Gravada", "Exenta", "No gravada"], required=True),
                    "base_imponible": st.column_config.NumberColumn("Base", min_value=0.0, format="%.2f"),
                    "alicuota": st.column_config.NumberColumn("Alícuota %", min_value=0.0, max_value=20.0, format="%.4f"),
                }, key=f"fiscal_local_{periodo_id}",
            )
            b1, b2, b3, b4 = st.columns(4)
            recaudaciones = b1.number_input("Recaudaciones bancarias", value=0.0, step=100.0)
            saldo_anterior = b2.number_input("Saldo a favor anterior", value=float(decimal_ar(registro.get("iibb_saldo_favor_anterior", 0))), step=100.0)
            otros = b3.number_input("Otros créditos", value=float(decimal_ar(registro.get("iibb_otros_creditos", 0))), step=100.0)
            ajustes = b4.number_input("Ajuste conciliatorio", value=float(decimal_ar(registro.get("iibb_ajustes", 0))), step=100.0)
            venc_iibb = st.date_input("Vencimiento IIBB", value=_fecha_fiscal(registro.get("fecha_vencimiento_iibb", "")))
        responsable = st.text_input("Responsable interno", value=str(registro.get("responsable", "")), key=f"resp_iibb_{periodo_id}")
        observaciones = st.text_area("Observaciones IIBB", height=80, key=f"obs_iibb_{periodo_id}")
        guardar = st.form_submit_button("Calcular y guardar nueva versión IIBB", type="primary")

    if guardar:
        if es_convenio:
            calculo = calcular_iibb_convenio(base_iibb, detalle_editado)
            activas = [fila for fila in calculo["detalle"] if decimal_ar(fila.get("coeficiente", 0)) > 0]
            if abs(calculo["coeficiente_total"] - Decimal("1")) > Decimal("0.0001") or any(decimal_ar(f.get("alicuota", 0)) <= 0 for f in activas):
                st.error("No se guardó: los coeficientes unificados deben sumar 1,0000 y cada jurisdicción activa debe tener alícuota.")
                st.stop()
            guardar_iibb_jurisdicciones(periodo_id, cliente, periodo, calculo)
            fuente = {"regimen": "Convenio Multilateral", "formulario": "CM03", "cm05_periodo_aplicacion": periodo_aplicacion_cm05(str(periodo)), "cm05_cargado": not cm05.empty}
        else:
            calculo = calcular_iibb_local_actividades(
                detalle_editado, resumen_actual["iibb_retenciones"], resumen_actual["iibb_percepciones"],
                recaudaciones, saldo_anterior, otros, ajustes,
            )
            guardar_iibb_actividades(periodo_id, cliente, periodo, calculo)
            fuente = {"regimen": "Local", "jurisdiccion": perfil.get("iibb_jurisdiccion", "")}
            _registrar_ajuste_fiscal(periodo_id, cliente, periodo, "IIBB", "Ajuste conciliatorio IIBB", registro.get("iibb_ajustes", 0), ajustes, observaciones)
        registro.update({
            "iibb_base": calculo.get("base_imponible", base_iibb), "iibb_alicuota": tasa_iibb,
            "iibb_determinado": calculo["impuesto_determinado"],
            "iibb_retenciones": calculo.get("retenciones", calculo["creditos"] if es_convenio else resumen_actual["iibb_retenciones"]),
            "iibb_percepciones": calculo.get("percepciones", "" if es_convenio else resumen_actual["iibb_percepciones"]),
            "iibb_saldo_favor_anterior": saldo_anterior, "iibb_otros_creditos": otros,
            "iibb_ajustes": ajustes, "iibb_saldo_favor": calculo["saldo_favor"],
            "iibb_saldo_pagar": calculo["saldo_pagar"], "fecha_vencimiento_iibb": venc_iibb.isoformat(),
            "responsable": responsable, "fecha_actualizacion": _fiscal_timestamp(),
            "actualizado_por": st.session_state.get("username", ""),
        })
        _upsert_tabla_fiscal(FISCAL_PERIODOS_PATH, FISCAL_PERIODO_COLUMNAS, registro)
        guardar_version_papel_fiscal(
            cliente, periodo, periodo_id, "IIBB",
            {"liquidacion": calculo, "registro": {k: registro.get(k, "") for k in FISCAL_PERIODO_COLUMNAS if k.startswith("iibb_") or k == "fecha_vencimiento_iibb"}},
            fuente, observaciones,
        )
        st.success("Nueva versión guardada. Contrastala con el borrador oficial y autorizala si coincide.")
        st.rerun()

    if str(registro.get("iibb_determinado", "")).strip():
        r1, r2, r3 = st.columns(3)
        r1.metric("Impuesto determinado", _fiscal_moneda(registro.get("iibb_determinado", 0)))
        r2.metric("IIBB a pagar", _fiscal_moneda(registro.get("iibb_saldo_pagar", 0)))
        r3.metric("Saldo a favor", _fiscal_moneda(registro.get("iibb_saldo_favor", 0)))
        if not detalle_guardado.empty:
            with st.expander("Ver detalle guardado para contrastar", expanded=False):
                st.dataframe(detalle_guardado, hide_index=True, use_container_width=True)


def _render_papeles_guardados(cliente, periodo, periodo_id):
    st.markdown("#### Revisar y autorizar liquidaciones")
    st.caption(
        "Seleccioná la versión correcta de IVA o IIBB y autorizala. En ese momento AM HUB genera "
        "o actualiza el asiento impositivo del mes en estado Borrador."
    )
    papeles = cargar_papeles_fiscales(periodo_id, cliente)
    if papeles.empty:
        st.info("Todavía no guardaste ningún papel de trabajo para este período.")
        return
    vista = papeles[["id", "impuesto", "version", "estado", "fecha_guardado", "guardado_por", "fecha_autorizacion", "autorizado_por"]].copy()
    st.dataframe(vista.drop(columns=["id"]), hide_index=True, use_container_width=True)
    ids = vista["id"].astype(str).tolist()
    etiquetas = {
        str(fila["id"]): f"{fila['impuesto']} · v{fila['version']} · {fila['estado']} · {fila['fecha_guardado']}"
        for _, fila in vista.iterrows()
    }
    elegido = st.selectbox("Versión para revisar", ids, format_func=lambda valor: etiquetas.get(valor, valor), key=f"papel_guardado_{periodo_id}")
    fila = papeles[papeles["id"].astype(str).eq(str(elegido))].iloc[0].to_dict()
    try:
        datos = json.loads(str(fila.get("datos_json", "") or "{}"))
    except (TypeError, ValueError, json.JSONDecodeError):
        datos = {}
    liquidacion = datos.get("liquidacion", {})
    if liquidacion:
        resumen = pd.DataFrame([
            {"Concepto": clave.replace("_", " ").title(), "Importe": _fiscal_moneda(valor)}
            for clave, valor in liquidacion.items()
            if clave not in {"detalle"} and str(valor).replace(".", "", 1).replace("-", "", 1).isdigit()
        ])
        if not resumen.empty:
            st.dataframe(resumen, hide_index=True, use_container_width=True)
    if fila.get("observaciones"):
        st.caption(f"Observaciones: {fila['observaciones']}")
    descarga = pd.DataFrame([{
        "cliente": cliente, "periodo": periodo, "impuesto": fila.get("impuesto"),
        "version": fila.get("version"), "estado": fila.get("estado"), **liquidacion,
    }]).to_csv(index=False).encode("utf-8-sig")
    c1, c2 = st.columns(2)
    c1.download_button(
        "Descargar versión CSV", data=descarga,
        file_name=f"papel_{fila.get('impuesto')}_{cliente}_{periodo}_v{fila.get('version')}.csv".replace(" ", "_"),
        mime="text/csv", use_container_width=True,
    )
    puede_autorizar = st.session_state.get("role") in ["admin_general", "admin", "contador"]
    if c2.button(
        "Autorizar esta versión", type="primary", use_container_width=True,
        disabled=not puede_autorizar or fila.get("estado") == "Autorizado",
        key=f"autorizar_{elegido}",
    ):
        autorizar_papel_fiscal(elegido, periodo_id, cliente, fila.get("impuesto", ""))
        registro_fiscal = cargar_periodo_fiscal(cliente, periodo)
        registro_contable = dict(registro_fiscal)
        if not ultimo_papel_autorizado(periodo_id, cliente, "IVA"):
            for campo in [
                "iva_debito", "iva_credito", "iva_saldo_tecnico_anterior",
                "iva_saldo_tecnico_favor", "iva_saldo_pagar", "iva_uso_libre",
            ]:
                registro_contable[campo] = "0"
        if not ultimo_papel_autorizado(periodo_id, cliente, "IIBB"):
            for campo in [
                "iibb_determinado", "iibb_saldo_pagar", "iibb_saldo_favor",
                "iibb_retenciones", "iibb_percepciones",
            ]:
                registro_contable[campo] = "0"
        _contable_eliminar_borradores_generados(
            cliente, periodo, ["Papel de trabajo fiscal"],
        )
        cabeceras, lineas = generar_asientos_impuestos(
            registro_contable, cliente, periodo, st.session_state.get("username", ""),
        )
        cuentas = _contable_cargar(CONTABLE_CUENTAS_PATH, CUENTA_COLUMNAS, cliente)
        lineas = _aplicar_mapeo_contable(lineas, cuentas)
        cantidad = _contable_guardar_asientos(cabeceras, lineas)
        st.success(
            "Papel autorizado. "
            + (f"Se actualizaron {cantidad} asiento(s) impositivo(s) en borrador." if cantidad else "No había importes para contabilizar.")
        )
        st.rerun()


def _read_fiscal_card_link(cuit, regime, period):
    from am_hub_fiscal_card_link import resolve
    from am_hub_fiscal_scope_export import CARD_FIELDS

    if not usar_postgres():
        raise ValueError("Origen de solo lectura no disponible.")
    profiles_table, clients_table, cards_table = (
        tabla_postgres_para_path(path) for path in (FISCAL_CLIENTES_PATH, CLIENTES_PATH, TAREAS_PATH)
    )
    if not all((profiles_table, clients_table, cards_table)):
        raise ValueError("Origen no configurado.")
    profile_fields = ("id", "cliente", "cuit", "iibb_regimen", "iibb_jurisdiccion", "condicion_iva")
    with get_postgres_engine().connect().execution_options(isolation_level="REPEATABLE READ") as conn:
        with conn.begin():
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")

            def select(table, fields, where, params, limit):
                query = f'SELECT {_sql_cols(fields)} FROM "{table}" WHERE {where} LIMIT {limit}'
                return list(conn.execute(sql_text(query), params).mappings())

            compact = f'{cuit[:2]}-{cuit[2:10]}-{cuit[10:]}'
            exact = select(profiles_table, profile_fields, 'btrim("cuit") IN (:cuit, :compact)',
                           {"cuit": cuit, "compact": compact}, 2)
            if len(exact) != 1 or not exact[0]["cliente"] or not exact[0]["id"]:
                return {"estado": "ambigua" if len(exact) > 1 else "sin_coincidencia"}
            name = exact[0]["cliente"]
            profiles = select(profiles_table, profile_fields, '"cliente" = :name OR "id" = :id',
                              {"name": name, "id": exact[0]["id"]}, 3)
            if len(profiles) != 1:
                return {"estado": "ambigua"}
            clients = select(clients_table, ("cliente", "estado"), '"cliente" = :name', {"name": name}, 2)
            cards = select(cards_table, (*CARD_FIELDS, "tarea", "categoria", "descripcion"), '"cliente" = :name',
                           {"name": name}, 1001)
            if len(cards) > 1000:
                return {"estado": "ambigua"}
            result = resolve(cuit, regime, period, clients=clients, profiles=profiles, cards=cards)
            if "id" in result and len(select(cards_table, ("id",), '"id" = :id',
                                             {"id": result["id"]}, 2)) != 1:
                return {"estado": "ambigua"}
            return result


def render_liquidaciones_fiscales(cliente_fijo="", modo="admin"):
    header("Liquidaciones", "Papeles de trabajo de IVA e Ingresos Brutos")
    if st.session_state.get("role") not in ["admin_general", "admin", "equipo", "contador"]:
        st.error("Acceso restringido al equipo de AM Consultora.")
        return

    from am_hub_fiscal_pilot_ui import LABEL as pilot_label, render as render_pilot
    from am_hub_fiscal_card_link import LABEL as link_label, enabled as link_enabled, render as render_link
    flows = ["Aviso DDJJ / VEP", "Liquidación y papel de trabajo"]
    if modo == "admin" and not cliente_fijo and link_enabled(st.session_state):
        flows.append(link_label)
    status_label = "Estado de automatización fiscal"
    from am_hub_fiscal_progress_ui import LABEL as progress_label
    from am_hub_fiscal_rollover import LABEL as rollover_label
    from am_hub_fiscal_acquisition_queue import LABEL as acquisition_label
    if st.session_state.get("role") == "admin_general":
        flows.append(pilot_label)
        if modo == "admin" and not cliente_fijo:
            flows.append(progress_label)
            flows.append(rollover_label)
            flows.append(acquisition_label)
            from am_hub_fiscal_status import live_enabled
            if live_enabled():
                flows.append(status_label)
    flujo = st.radio("Flujo de trabajo", flows, horizontal=True, key="fiscal_flujo")
    if flujo == link_label:
        if modo == "admin" and not cliente_fijo:
            render_link(st, active_admin=_fiscal_operator_active_admin, read=_read_fiscal_card_link)
        return
    if flujo == pilot_label:
        render_pilot(st)
        return
    if flujo in (progress_label, status_label):
        if st.session_state.get("role") == "admin_general" and modo == "admin" and not cliente_fijo:
            from am_hub_fiscal_progress_ui import render as render_progress
            if not usar_postgres():
                st.warning("El seguimiento fiscal requiere la base compartida PostgreSQL.")
                return
            render_progress(st, get_postgres_engine(), active_admin=_fiscal_operator_active_admin if flujo == progress_label else None,
                            stage_append=_append_fiscal_stage_hold if flujo == progress_label else None,
                            ledger_engine_factory=_fiscal_status_reader_engine)
        return
    if flujo == acquisition_label:
        if st.session_state.get("role") == "admin_general" and modo == "admin" and not cliente_fijo:
            from am_hub_fiscal_acquisition_queue_ui import render as render_acquisition
            if usar_postgres():
                render_acquisition(st, get_postgres_engine(), ledger_engine_factory=_fiscal_status_reader_engine)
            else:
                st.warning("La agenda fiscal requiere la base compartida PostgreSQL.")
        return
    if flujo == rollover_label:
        if st.session_state.get("role") == "admin_general" and modo == "admin" and not cliente_fijo:
            from am_hub_fiscal_rollover_ui import render as render_rollover
            if usar_postgres():
                render_rollover(st, get_postgres_engine(), _fiscal_operator_active_admin)
        return
    clientes = [cliente_fijo] if cliente_fijo else clientes_visibles_para_usuario()
    if not clientes:
        st.info("No hay clientes disponibles.")
        return
    cliente = cliente_fijo or st.selectbox("Cliente", clientes, key="fiscal_cliente")
    if flujo == "Aviso DDJJ / VEP":
        # Streamlit may retain imported modules while app.py reruns after a deploy.
        # Reload only a stale module, not the user's session data or uploaded PDFs.
        import importlib
        import am_hub_payment_notice as notice_module
        import am_hub_notice_extract as extract_module
        if getattr(notice_module, "PARSER_REVISION", "") != "unified-ddjj-vep-v4":
            notice_module = importlib.reload(notice_module)
        if getattr(extract_module, "EXTRACTOR_REVISION", "") != "iva-simple-cm03-v4":
            extract_module = importlib.reload(extract_module)
        if (getattr(notice_module, "PARSER_REVISION", "") != "unified-ddjj-vep-v4"
                or getattr(extract_module, "EXTRACTOR_REVISION", "") != "iva-simple-cm03-v4"):
            st.warning("Actualización de avisos en curso. Recargá en unos segundos antes de cargar documentos.")
            return
        render_payment_notice = notice_module.render_payment_notice
        st.caption("Avisos fiscales · versión 2026.11.17-4 · cargador único DDJJ / VEP")
        perfiles_aviso = _cargar_tabla_fiscal(FISCAL_CLIENTES_PATH, FISCAL_CLIENTE_COLUMNAS, cliente)
        perfil_aviso = perfiles_aviso.iloc[0].to_dict() if len(perfiles_aviso) == 1 else {}
        if len(perfiles_aviso) > 1:
            st.warning("Hay más de una ficha fiscal para este cliente. No se autocompletará el vencimiento hasta resolver la identidad.")
        try:
            tarjetas_aviso = cargar_tareas_internas(cliente).to_dict("records")
        except Exception:
            tarjetas_aviso = []
            st.warning("No se pudieron consultar las tarjetas fiscales. Verificá los vencimientos manualmente.")
        st.caption("Este aviso es independiente de ventas, compras y papel de trabajo. Solo genera documentación para revisar; no presenta impuestos ni envía correos.")
        render_payment_notice(cliente, perfil_aviso, tarjetas_aviso)
        return
    col_periodo, col_responsable = st.columns([1, 2])
    with col_periodo:
        fecha_periodo = st.date_input("Período", value=date.today().replace(day=1), key=f"fiscal_mes_{cliente}")
    periodo = fecha_periodo.strftime("%Y-%m")
    registro = cargar_periodo_fiscal(cliente, periodo)
    periodo_id = registro["id"]
    with col_responsable:
        st.caption("Estado")
        st.markdown(f"**{registro.get('estado') or 'Borrador'}** · {periodo}")

    if usar_postgres():
        contexto_fiscal = cargar_contexto_fiscal_postgres_cacheado(
            cliente, periodo_id, periodo_aplicacion_cm05(periodo),
        )
        perfil_df = contexto_fiscal["perfil"]
        perfil = (
            {col: "" for col in FISCAL_CLIENTE_COLUMNAS}
            if perfil_df.empty else perfil_df.iloc[-1].to_dict()
        )
        documentos = contexto_fiscal["documentos"]
        if not documentos.empty and "fecha_carga" in documentos.columns:
            documentos = documentos.sort_values("fecha_carga", ascending=False).reset_index(drop=True)
        movimientos = contexto_fiscal["movimientos"]
        cm05_aplicable = contexto_fiscal["cm05"]
    else:
        perfil = cargar_perfil_fiscal(cliente)
        documentos = cargar_archivos_fiscales(periodo_id, cliente)
        movimientos = _cargar_tabla_fiscal(
            FISCAL_MOVIMIENTOS_PATH, MOVIMIENTO_COLUMNAS, cliente, periodo_id,
        )
        cm05_aplicable = cargar_coeficientes_cm05(
            cliente, periodo_aplicacion_cm05(periodo),
        )

    resumen = resumir_movimientos(movimientos)
    expediente = evaluar_expediente_fiscal(
        perfil, registro, documentos, movimientos,
        cm05_disponible=not cm05_aplicable.empty,
    )

    seccion_sidebar = st.session_state.get("fiscal_seccion_sidebar", "")
    if seccion_sidebar in FISCAL_SECCIONES:
        seccion_fiscal = seccion_sidebar
    else:
        seccion_fiscal = st.radio(
            "Sección",
            FISCAL_SECCIONES,
            horizontal=True,
            label_visibility="collapsed",
            key=f"fiscal_seccion_{cliente}_{periodo}",
        )
    if not str(perfil.get("cuit", "")).strip():
        st.info("La ficha fiscal permanente está incompleta. Completala una sola vez desde el menú Ficha cliente.")

    if seccion_fiscal == "Expediente":
        st.markdown("#### Expediente del período")
        e1, e2, e3, e4 = st.columns(4)
        e1.metric("Avance", f"{round(expediente['progreso'] * 100)}%")
        e2.metric("Documentos", expediente["documentos"])
        e3.metric("Movimientos", expediente["movimientos"])
        e4.metric("Estado", str(registro.get("estado") or "Borrador"))
        st.progress(float(expediente["progreso"]))

        checklist = pd.DataFrame([
            {
                "Estado": "Listo" if item["completo"] else "Pendiente",
                "Etapa": item["etapa"],
                "Detalle": item["detalle"],
                "Control": "Requerido" if item["requerido"] else "Revisar",
            }
            for item in expediente["items"]
        ])
        st.dataframe(checklist, hide_index=True, use_container_width=True)

        pendientes = [
            item["etapa"] for item in expediente["items"]
            if item["requerido"] and not item["completo"]
        ]
        if pendientes:
            st.info(f"Siguiente paso: completar {', '.join(pendientes)}.")
        else:
            st.success("El expediente tiene los controles mínimos completos y puede pasar a revisión.")
        if expediente["advertencias"]:
            st.warning(f"Hay {expediente['advertencias']} archivo(s) con advertencias para revisar.")
        if expediente["respaldos_sin_clasificar"]:
            st.caption(
                f"{expediente['respaldos_sin_clasificar']} respaldo(s) no intervienen automáticamente en el cálculo."
            )

        if str(registro.get("iva_debito", "")).strip():
            st.markdown("##### Resultado actual")
            x1, x2, x3, x4 = st.columns(4)
            x1.metric("IVA a pagar", _fiscal_moneda(registro.get("iva_saldo_pagar", 0)))
            x2.metric("Saldo técnico IVA", _fiscal_moneda(registro.get("iva_saldo_tecnico_favor", 0)))
            x3.metric("IIBB a pagar", _fiscal_moneda(registro.get("iibb_saldo_pagar", 0)))
            x4.metric("Saldo a favor IIBB", _fiscal_moneda(registro.get("iibb_saldo_favor", 0)))

        if not documentos.empty:
            with st.expander("Últimos archivos cargados", expanded=False):
                documentos_vista = documentos[["nombre", "categoria", "fecha_carga"]].head(8).copy()
                documentos_vista["categoria"] = documentos_vista["categoria"].apply(_fiscal_categoria_visible)
                st.dataframe(
                    documentos_vista,
                    hide_index=True, use_container_width=True,
                )
            indice_expediente = documentos[
                ["nombre", "categoria", "tamano", "fecha_carga", "cargado_por", "advertencias"]
            ].copy()
            indice_expediente["categoria"] = indice_expediente["categoria"].apply(_fiscal_categoria_visible)
            st.download_button(
                "Descargar índice del expediente",
                data=indice_expediente.to_csv(index=False).encode("utf-8-sig"),
                file_name=f"expediente_{cliente}_{periodo}.csv".replace(" ", "_"),
                mime="text/csv",
                key=f"fiscal_indice_{periodo_id}",
            )

    if False and seccion_fiscal == "Ficha fiscal":
        st.caption("Las constancias ARCA/AGIP completan automáticamente los datos reconocibles. Podés revisarlos aquí.")
        with st.form(f"ficha_fiscal_{cliente}"):
            c1, c2 = st.columns(2)
            cuit = c1.text_input("CUIT", value=str(perfil.get("cuit", "")))
            razon = c2.text_input("Razón social", value=str(perfil.get("razon_social", "")))
            c3, c4 = st.columns(2)
            condicion = c3.selectbox(
                "Condición IVA",
                ["", "Responsable inscripto", "Monotributo", "Exento", "No responsable"],
                index=max(0, ["", "Responsable inscripto", "Monotributo", "Exento", "No responsable"].index(perfil.get("condicion_iva", ""))) if perfil.get("condicion_iva", "") in ["", "Responsable inscripto", "Monotributo", "Exento", "No responsable"] else 0,
            )
            regimen = c4.selectbox("Régimen IIBB", ["", "Local", "Convenio Multilateral", "Exento"], index=["", "Local", "Convenio Multilateral", "Exento"].index(perfil.get("iibb_regimen", "")) if perfil.get("iibb_regimen", "") in ["", "Local", "Convenio Multilateral", "Exento"] else 0)
            c5, c6, c7 = st.columns(3)
            jurisdiccion = c5.text_input("Jurisdicción", value=str(perfil.get("iibb_jurisdiccion", "")))
            inscripcion = c6.text_input("Inscripción IIBB", value=str(perfil.get("iibb_inscripcion", "")))
            alicuota = c7.number_input("Alícuota IIBB (%)", min_value=0.0, max_value=20.0, value=float(decimal_ar(perfil.get("alicuota_iibb", 0))), step=0.01)
            actividad = st.text_input("Actividad principal", value=str(perfil.get("actividad_principal", "")))
            actividades = st.text_input("Actividades", value=str(perfil.get("actividades", "")))
            emails = st.text_input("Emails para avisos (separados por coma)", value=str(perfil.get("email_destinatarios", "")))
            observaciones = st.text_area("Observaciones", value=str(perfil.get("observaciones", "")), height=80)
            if st.form_submit_button("Guardar ficha fiscal", type="primary"):
                nuevo = {
                    "id": perfil.get("id") or f"FCLI-{uuid.uuid4().hex}", "cliente": cliente,
                    "cuit": cuit, "razon_social": razon, "condicion_iva": condicion,
                    "iibb_regimen": regimen, "iibb_jurisdiccion": jurisdiccion,
                    "iibb_inscripcion": inscripcion, "actividad_principal": actividad,
                    "actividades": actividades, "alicuota_iibb": alicuota,
                    "email_destinatarios": emails, "observaciones": observaciones,
                    "fecha_actualizacion": _fiscal_timestamp(),
                    "actualizado_por": st.session_state.get("username", ""),
                }
                _upsert_tabla_fiscal(FISCAL_CLIENTES_PATH, FISCAL_CLIENTE_COLUMNAS, nuevo)
                st.success("Ficha fiscal guardada.")
                st.rerun()
        cm05_cargados = cargar_coeficientes_cm05(cliente)
        if not cm05_cargados.empty:
            resumen_cm05 = (
                cm05_cargados.groupby(["ejercicio", "periodo_aplicacion"], as_index=False)
                .agg(
                    jurisdicciones=("codigo", "nunique"),
                    coeficiente_total=("coeficiente_unificado", lambda serie: float(sum(decimal_ar(valor) for valor in serie))),
                )
                .sort_values("ejercicio", ascending=False)
            )
            st.markdown("#### CM05 cargados")
            st.dataframe(resumen_cm05, hide_index=True, use_container_width=True)
            st.caption("Cada CM05 se carga una sola vez y alimenta automáticamente los CM03 del año de aplicación.")

    if seccion_fiscal == "Documentación":
        st.markdown("#### Cargar documentación del período")
        st.caption("Acá se carga únicamente documentación mensual. La ficha y las constancias permanentes están en Ficha cliente.")
        st.info(
            "Para calcular automáticamente, usá ZIP/CSV/XLSX/TXT exportados por el organismo. "
            "El F.2083 en PDF se usa para contrastar el Libro IVA; los demás PDF quedan como respaldo."
        )
        flash = st.session_state.pop(f"fiscal_flash_{periodo_id}", None)
        if flash:
            st.success(flash.get("exito", "Documentación procesada."))
            if flash.get("omitidos"):
                st.info(
                    "Ya estaban cargados y se verificaron nuevamente: "
                    + ", ".join(flash["omitidos"])
                )
            for aviso in flash.get("avisos", []):
                st.warning(aviso)

        with st.expander("Declarar conceptos sin movimientos", expanded=False):
            st.caption("Usalo sólo cuando el período realmente no tenga información para ese concepto.")
            with st.form(f"fiscal_sin_movimientos_{periodo_id}"):
                z1, z2 = st.columns(2)
                sin_ventas = z1.checkbox(
                    "Sin ventas", value=str(registro.get("sin_ventas", "")).casefold() in ["sí", "si", "true", "1"],
                )
                sin_compras = z2.checkbox(
                    "Sin compras", value=str(registro.get("sin_compras", "")).casefold() in ["sí", "si", "true", "1"],
                )
                z3, z4 = st.columns(2)
                sin_deducciones_iva = z3.checkbox(
                    "Sin retenciones/percepciones de IVA",
                    value=str(registro.get("sin_deducciones_iva", "")).casefold() in ["sí", "si", "true", "1"],
                )
                sin_deducciones_iibb = z4.checkbox(
                    "Sin deducciones de IIBB",
                    value=str(registro.get("sin_deducciones_iibb", "")).casefold() in ["sí", "si", "true", "1"],
                )
                guardar_sin_movimientos = st.form_submit_button("Guardar declaraciones")
            if guardar_sin_movimientos:
                registro.update({
                    "sin_ventas": "Sí" if sin_ventas else "No",
                    "sin_compras": "Sí" if sin_compras else "No",
                    "sin_deducciones_iva": "Sí" if sin_deducciones_iva else "No",
                    "sin_deducciones_iibb": "Sí" if sin_deducciones_iibb else "No",
                    "fecha_actualizacion": _fiscal_timestamp(),
                    "actualizado_por": st.session_state.get("username", ""),
                })
                _upsert_tabla_fiscal(FISCAL_PERIODOS_PATH, FISCAL_PERIODO_COLUMNAS, registro)
                st.success("Declaraciones del período guardadas.")
                st.rerun()

        col_ventas, col_compras = st.columns(2)
        with col_ventas:
            st.markdown("##### 1. Ventas")
            st.caption("Exportación de ventas de Portal IVA o Mis Comprobantes emitidos: ZIP/CSV recomendado; también XLSX. PDF sólo como respaldo.")
            archivos_ventas = st.file_uploader(
                "Comprobantes emitidos",
                accept_multiple_files=True,
                type=["zip", "csv", "xlsx", "pdf"],
                key=f"fiscal_ventas_{periodo_id}",
            )
        with col_compras:
            st.markdown("##### 2. Compras")
            st.caption("Exportación de compras de Portal IVA o Mis Comprobantes recibidos: ZIP/CSV recomendado; también XLSX. PDF sólo como respaldo.")
            archivos_compras = st.file_uploader(
                "Comprobantes recibidos",
                accept_multiple_files=True,
                type=["zip", "csv", "xlsx", "pdf"],
                key=f"fiscal_compras_{periodo_id}",
            )

        col_iva, col_iibb = st.columns(2)
        with col_iva:
            st.markdown("##### 3. IVA - deducciones")
            st.caption("Retenciones y percepciones: CSV/TXT/XLS/XLSX exportado por ARCA. PDF sólo como respaldo.")
            archivos_iva = st.file_uploader(
                "Retenciones y percepciones de IVA",
                accept_multiple_files=True,
                type=["csv", "txt", "xls", "xlsx", "pdf"],
                key=f"fiscal_iva_{periodo_id}",
            )
        with col_iibb:
            st.markdown("##### 4. IIBB - deducciones")
            st.caption("Detalle XLS/CSV de AGIP/ARBA/SIFERE recomendado. TXT de importación y PDF quedan como respaldo.")
            archivos_iibb = st.file_uploader(
                "Deducciones de Ingresos Brutos",
                accept_multiple_files=True,
                type=["csv", "txt", "xls", "xlsx", "pdf"],
                key=f"fiscal_iibb_{periodo_id}",
            )

        with st.expander("5. Presentaciones, pagos y otros respaldos", expanded=False):
            st.caption("DDJJ presentada, acuses, VEP, comprobantes de pago y documentación adicional.")
            archivos_finales = st.file_uploader(
                "Documentación final",
                accept_multiple_files=True,
                type=["zip", "csv", "xlsx", "xls", "txt", "pdf"],
                key=f"fiscal_finales_{periodo_id}",
            )

        archivos = (
            [(archivo, "ventas") for archivo in archivos_ventas]
            + [(archivo, "compras") for archivo in archivos_compras]
            + [(archivo, "iva") for archivo in archivos_iva]
            + [(archivo, "iibb") for archivo in archivos_iibb]
            + [(archivo, "") for archivo in archivos_finales]
        )
        st.caption(
            f"{len(archivos)} archivo(s) seleccionados · máximo "
            f"{FISCAL_ARCHIVOS_MAX_POR_CARGA} archivos y 80 MB por procesamiento."
        )
        if st.button("Procesar documentación", type="primary", disabled=not archivos, key=f"fiscal_procesar_{periodo_id}"):
            try:
                with st.spinner("Clasificando y guardando documentación..."):
                    cantidad, movimientos_guardados, omitidos, avisos = guardar_lote_fiscal(
                        cliente, periodo, periodo_id, archivos,
                    )
                st.session_state[f"fiscal_flash_{periodo_id}"] = {
                    "exito": f"Se guardaron {cantidad} archivos nuevos y se procesaron {movimientos_guardados} movimientos de {periodo}.",
                    "omitidos": omitidos,
                    "avisos": avisos,
                }
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
            except Exception as exc:
                LOGGER.exception("No se pudo procesar el lote fiscal")
                st.error(
                    "No pudimos guardar la documentación. No se incorporaron movimientos nuevos. "
                    "Volvé a intentarlo; si el problema continúa, descargá los logs para revisarlo."
                )

        if documentos.empty:
            st.info("Todavía no hay documentación cargada para este período.")
        else:
            documentos_mostrables = documentos.copy()
            documentos_mostrables["categoria_visible"] = documentos_mostrables["categoria"].apply(_fiscal_categoria_visible)
            resumen_documentos = (
                documentos_mostrables.groupby("categoria_visible", as_index=False)
                .agg(archivos=("id", "count"))
                .sort_values("archivos", ascending=False)
            ).rename(columns={"categoria_visible": "tipo"})
            st.markdown("##### Documentación guardada")
            st.dataframe(resumen_documentos, hide_index=True, use_container_width=True)
            with st.expander("Ver detalle de archivos", expanded=False):
                st.dataframe(
                    documentos_mostrables[["nombre", "categoria_visible", "fecha_carga", "cargado_por", "advertencias"]].rename(columns={"categoria_visible": "tipo"}),
                    hide_index=True, use_container_width=True,
                )
            opciones_archivos = documentos["id"].astype(str).tolist()
            nombres_archivos = dict(zip(documentos["id"].astype(str), documentos["nombre"].astype(str)))
            archivo_elegido = st.selectbox(
                "Archivo para descargar",
                opciones_archivos,
                format_func=lambda archivo_id: nombres_archivos.get(archivo_id, archivo_id),
                key=f"fiscal_archivo_elegido_{periodo_id}",
            )
            preparar = st.checkbox(
                "Preparar descarga",
                key=f"fiscal_preparar_{periodo_id}_{archivo_elegido}",
            )
            dato = cargar_archivo_fiscal(archivo_elegido, periodo_id) if preparar else {}
            if preparar and dato:
                st.download_button(
                    "Descargar original",
                    data=base64.b64decode(dato.get("contenido_base64", "")),
                    file_name=str(dato.get("nombre", nombres_archivos.get(archivo_elegido, "archivo"))),
                    mime=str(dato.get("tipo", "application/octet-stream")),
                    key=f"fiscal_desc_{archivo_elegido}",
                )

    if seccion_fiscal == "Papel de trabajo":
        papel_sidebar = st.session_state.get("fiscal_papel_seccion_sidebar", "")
        if papel_sidebar in FISCAL_PAPEL_SECCIONES:
            subseccion_papel = papel_sidebar
        else:
            subseccion_papel = st.radio(
                "Impuesto",
                FISCAL_PAPEL_SECCIONES,
                horizontal=True,
                label_visibility="collapsed",
                key=f"fiscal_papel_subseccion_{periodo_id}",
            )
        if subseccion_papel == "IVA":
            _render_papel_iva(cliente, periodo, periodo_id, registro, movimientos, documentos)
        elif subseccion_papel == "Ingresos Brutos":
            _render_papel_iibb(cliente, periodo, periodo_id, perfil, registro, movimientos)
        else:
            _render_papeles_guardados(cliente, periodo, periodo_id)

    if False and seccion_fiscal == "Papel de trabajo":
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Ventas netas", _fiscal_moneda(resumen["ventas_neto"]))
        c2.metric("Débito IVA", _fiscal_moneda(resumen["iva_debito"]))
        c3.metric("Compras netas", _fiscal_moneda(resumen["compras_neto"]))
        c4.metric("Crédito IVA", _fiscal_moneda(resumen["iva_credito"]))
        if resumen["ventas_notas_credito_neto"] or resumen["compras_notas_credito_neto"]:
            with st.expander("Detalle de notas de crédito y restituciones IVA"):
                n1, n2, n3, n4 = st.columns(4)
                n1.metric("NC de ventas", _fiscal_moneda(resumen["ventas_notas_credito_neto"]))
                n2.metric("Restitución débito", _fiscal_moneda(resumen["iva_restitucion_debito"]))
                n3.metric("NC de compras", _fiscal_moneda(resumen["compras_notas_credito_neto"]))
                n4.metric("Restitución crédito", _fiscal_moneda(resumen["iva_restitucion_credito"]))
                st.caption("Las restituciones se exponen cruzadas en el F.2051; no se netean ocultándolas.")

        percepciones_iva = movimientos[
            movimientos["impuesto"].astype(str).eq("IVA")
            & movimientos["clase"].astype(str).eq("percepcion")
        ].copy() if not movimientos.empty else pd.DataFrame()
        if not percepciones_iva.empty:
            with st.expander("Revisar percepciones/retenciones de IVA", expanded=False):
                editor = percepciones_iva[["id", "computado", "fecha", "cuit_contraparte", "regimen", "importe"]].copy()
                editor["computado"] = editor["computado"].astype(str).str.casefold().isin(["sí", "si", "true", "1"])
                editado = st.data_editor(
                    editor,
                    hide_index=True,
                    disabled=["id", "fecha", "cuit_contraparte", "regimen", "importe"],
                    column_config={"computado": st.column_config.CheckboxColumn("Computar")},
                    use_container_width=True,
                    key=f"fiscal_percepciones_{periodo_id}",
                )
                if st.button("Guardar selección", key=f"guardar_computado_{periodo_id}"):
                    mapa = dict(zip(editado["id"].astype(str), editado["computado"]))
                    movimientos["computado"] = movimientos.apply(
                        lambda fila: ("Sí" if mapa[str(fila["id"])] else "No") if str(fila["id"]) in mapa else fila["computado"], axis=1,
                    )
                    _guardar_movimientos_periodo(periodo_id, movimientos)
                    st.success("Selección actualizada.")
                    st.rerun()

        es_convenio = str(perfil.get("iibb_regimen", "")) == "Convenio Multilateral"
        detalle_convenio_guardado = cargar_iibb_jurisdicciones(periodo_id, cliente) if es_convenio else pd.DataFrame()
        if es_convenio and not detalle_convenio_guardado.empty:
            coef_total_guardado = _total_coeficientes_convenio(detalle_convenio_guardado)
            if abs(coef_total_guardado - decimal_ar(1)) > decimal_ar("0.0001"):
                st.warning(
                    f"Los coeficientes CM03 guardados suman {coef_total_guardado:.4f}; "
                    "revisalos antes de confirmar la liquidación."
                )
        with st.form(f"papel_fiscal_{periodo_id}"):
            st.markdown("#### IVA")
            i1, i2, i3 = st.columns(3)
            tecnico_anterior = i1.number_input("Saldo técnico anterior", value=float(decimal_ar(registro.get("iva_saldo_tecnico_anterior", 0))), step=100.0)
            libre_anterior = i2.number_input("Saldo libre anterior", value=float(decimal_ar(registro.get("iva_saldo_libre_anterior", 0))), step=100.0)
            iva_ajustes = i3.number_input("Otros créditos/ajustes IVA", value=float(decimal_ar(registro.get("iva_ajustes", 0))), step=100.0, help="Usá sólo diferencias respaldadas. Quedan identificadas en el período.")
            i4, i5 = st.columns(2)
            uso_libre = i4.number_input("Saldo libre a utilizar", value=float(decimal_ar(registro.get("iva_uso_libre", 0))), step=100.0)
            venc_iva = i5.date_input("Vencimiento IVA", value=_fecha_fiscal(registro.get("fecha_vencimiento_iva", "")))

            st.markdown("#### Ingresos Brutos")
            base_iibb = st.number_input("Base imponible IIBB", value=float(decimal_ar(registro.get("iibb_base", resumen["ventas_neto"]) or resumen["ventas_neto"])), step=100.0)
            detalle_convenio_editado = pd.DataFrame()
            if es_convenio:
                st.caption(
                    "Coeficiente CM05 y alícuota por jurisdicción. Las recaudaciones "
                    "SIRCREB/SIRCUPA se cargan aparte y no modifican el coeficiente CM03."
                )
                columnas_editor = [
                    "codigo", "jurisdiccion", "actividad", "base_actividad",
                    "coeficiente", "alicuota", "retenciones", "percepciones",
                    "recaudaciones_bancarias", "saldo_favor_anterior",
                    "otros_creditos", "valores_suman",
                ]
                if detalle_convenio_guardado.empty:
                    base_editor = _plantilla_iibb_convenio_con_arrastre(
                        cliente, periodo, perfil.get("actividad_principal", ""),
                    )
                else:
                    base_editor = detalle_convenio_guardado.reindex(columns=columnas_editor).copy()
                for columna in columnas_editor[3:]:
                    base_editor[columna] = base_editor[columna].apply(
                        lambda valor: None if str(valor).strip() in {"", "nan"} else float(decimal_ar(valor))
                    )
                editar_matriz = st.checkbox(
                    "Editar matriz por jurisdicción",
                    value=False,
                    help="Se mantiene cerrada para que la pantalla cargue más rápido.",
                )
                detalle_convenio_editado = base_editor
                if editar_matriz:
                    detalle_convenio_editado = st.data_editor(
                        base_editor,
                        hide_index=True,
                        use_container_width=True,
                        num_rows="dynamic",
                        column_config={
                            "codigo": "Código",
                            "jurisdiccion": "Jurisdicción",
                            "actividad": "Actividad",
                            "base_actividad": st.column_config.NumberColumn(
                                "Base propia", help="Dejar vacío para usar la base general.", format="%.2f"
                            ),
                            "coeficiente": st.column_config.NumberColumn("Coef. CM05", min_value=0.0, max_value=1.0, format="%.4f"),
                            "alicuota": st.column_config.NumberColumn("Alícuota %", min_value=0.0, max_value=20.0, format="%.4f"),
                            "recaudaciones_bancarias": st.column_config.NumberColumn("SIRCREB/SIRCUPA", format="%.2f"),
                            "saldo_favor_anterior": st.column_config.NumberColumn("Saldo anterior", format="%.2f"),
                            "otros_creditos": st.column_config.NumberColumn("Otros créditos", format="%.2f"),
                            "valores_suman": st.column_config.NumberColumn("Valores suman", format="%.2f"),
                        },
                        key=f"fiscal_convenio_{periodo_id}",
                    )
                else:
                    coef_vista = _total_coeficientes_convenio(base_editor)
                    alicuotas_pendientes = int(
                        base_editor[
                            base_editor["coeficiente"].apply(decimal_ar).gt(0)
                            & base_editor["alicuota"].apply(decimal_ar).le(0)
                        ].shape[0]
                    )
                    st.caption(
                        f"{len(base_editor)} fila(s) · coeficientes {coef_vista:.4f} · "
                        f"{alicuotas_pendientes} alícuota(s) pendientes."
                    )
                tasa_iibb = saldo_iibb_anterior = otros_iibb = ajustes_iibb = 0.0
                venc_iibb = st.date_input("Vencimiento CM03", value=_fecha_fiscal(registro.get("fecha_vencimiento_iibb", "")))
            else:
                b2, b3 = st.columns(2)
                tasa_iibb = b2.number_input("Alícuota IIBB (%)", value=float(decimal_ar(registro.get("iibb_alicuota", perfil.get("alicuota_iibb", 0)) or perfil.get("alicuota_iibb", 0))), min_value=0.0, max_value=20.0, step=0.01)
                saldo_iibb_anterior = b3.number_input("Saldo a favor anterior IIBB", value=float(decimal_ar(registro.get("iibb_saldo_favor_anterior", 0))), step=100.0)
                b4, b5, b6 = st.columns(3)
                otros_iibb = b4.number_input("Otros créditos IIBB", value=float(decimal_ar(registro.get("iibb_otros_creditos", 0))), step=100.0)
                ajustes_iibb = b5.number_input("Ajuste conciliatorio IIBB", value=float(decimal_ar(registro.get("iibb_ajustes", 0))), step=100.0, help="Por ejemplo, retenciones de la DDJJ no incluidas en el archivo fuente.")
                venc_iibb = b6.date_input("Vencimiento IIBB", value=_fecha_fiscal(registro.get("fecha_vencimiento_iibb", "")))
            responsable = st.text_input("Responsable interno", value=str(registro.get("responsable", "")))
            observaciones = st.text_area("Observaciones del papel de trabajo", value=str(registro.get("observaciones", "")), height=90)
            guardar_papel = st.form_submit_button("Calcular y guardar papel de trabajo", type="primary")

        if guardar_papel:
            resumen_actual = resumir_movimientos(movimientos)
            iva_calc = calcular_iva(
                resumen_actual["iva_debito"], resumen_actual["iva_credito"],
                tecnico_anterior, libre_anterior, resumen_actual["iva_percepciones"],
                iva_ajustes, uso_libre,
            )
            if es_convenio:
                iibb_calc = calcular_iibb_convenio(base_iibb, detalle_convenio_editado)
                filas_activas = [
                    fila for fila in iibb_calc["detalle"]
                    if decimal_ar(fila.get("coeficiente", 0)) > 0
                ]
                sin_alicuota = any(
                    decimal_ar(fila.get("alicuota", 0)) <= 0 for fila in filas_activas
                )
                if abs(iibb_calc["coeficiente_total"] - decimal_ar(1)) > decimal_ar("0.0001") or sin_alicuota:
                    st.error(
                        "No se guardó: revisá que los coeficientes sumen 1,0000 "
                        "y que cada jurisdicción activa tenga alícuota."
                    )
                    st.stop()
                guardar_iibb_jurisdicciones(periodo_id, cliente, periodo, iibb_calc)
            else:
                iibb_calc = calcular_iibb(
                    base_iibb, tasa_iibb, resumen_actual["iibb_retenciones"],
                    resumen_actual["iibb_percepciones"], saldo_iibb_anterior,
                    otros_iibb, ajustes_iibb,
                )
            _registrar_ajuste_fiscal(
                periodo_id, cliente, periodo, "IVA", "Otros créditos/ajustes IVA",
                registro.get("iva_ajustes", 0), iva_ajustes, observaciones,
            )
            if not es_convenio:
                _registrar_ajuste_fiscal(
                    periodo_id, cliente, periodo, "IIBB", "Ajuste conciliatorio IIBB",
                    registro.get("iibb_ajustes", 0), ajustes_iibb, observaciones,
                )
            registro.update({
                "ventas_neto": resumen_actual["ventas_neto"], "iva_debito": resumen_actual["iva_debito"],
                "compras_neto": resumen_actual["compras_neto"], "iva_credito": resumen_actual["iva_credito"],
                "iva_saldo_tecnico_anterior": tecnico_anterior, "iva_saldo_libre_anterior": libre_anterior,
                "iva_deducciones": resumen_actual["iva_percepciones"], "iva_ajustes": iva_ajustes,
                "iva_uso_libre": uso_libre, "iva_saldo_tecnico_favor": iva_calc["saldo_tecnico_favor"],
                "iva_saldo_libre_favor": iva_calc["saldo_libre_favor"], "iva_saldo_pagar": iva_calc["saldo_pagar"],
                "iibb_base": base_iibb, "iibb_alicuota": tasa_iibb,
                "iibb_determinado": iibb_calc["impuesto_determinado"],
                "iibb_retenciones": iibb_calc["creditos"] if es_convenio else resumen_actual["iibb_retenciones"], "iibb_percepciones": "" if es_convenio else resumen_actual["iibb_percepciones"],
                "iibb_saldo_favor_anterior": saldo_iibb_anterior, "iibb_otros_creditos": otros_iibb,
                "iibb_ajustes": ajustes_iibb, "iibb_saldo_favor": iibb_calc["saldo_favor"],
                "iibb_saldo_pagar": iibb_calc["saldo_pagar"], "fecha_vencimiento_iva": venc_iva.isoformat(),
                "fecha_vencimiento_iibb": venc_iibb.isoformat(), "responsable": responsable,
                "observaciones": observaciones, "fecha_actualizacion": _fiscal_timestamp(),
                "actualizado_por": st.session_state.get("username", ""),
            })
            _upsert_tabla_fiscal(FISCAL_PERIODOS_PATH, FISCAL_PERIODO_COLUMNAS, registro)
            st.success("Papel de trabajo calculado y guardado.")
            st.rerun()

        ajustes_historial = _cargar_tabla_fiscal(
            FISCAL_AJUSTES_PATH, FISCAL_AJUSTE_COLUMNAS, cliente, periodo_id,
        )
        if not ajustes_historial.empty:
            with st.expander("Historial de ajustes manuales"):
                st.dataframe(
                    ajustes_historial[["impuesto", "concepto", "importe", "observacion", "fecha_carga", "cargado_por"]].sort_values("fecha_carga", ascending=False),
                    hide_index=True,
                    use_container_width=True,
                )

        if str(registro.get("fecha_actualizacion", "")).strip() and str(registro.get("ventas_neto", "")).strip():
            st.markdown("#### Resultado guardado")
            r1, r2, r3, r4 = st.columns(4)
            r1.metric("IVA a pagar", _fiscal_moneda(registro.get("iva_saldo_pagar", 0)))
            r2.metric("Saldo técnico IVA", _fiscal_moneda(registro.get("iva_saldo_tecnico_favor", 0)))
            r3.metric("IIBB a pagar", _fiscal_moneda(registro.get("iibb_saldo_pagar", 0)))
            r4.metric("Saldo a favor IIBB", _fiscal_moneda(registro.get("iibb_saldo_favor", 0)))
            if es_convenio and not detalle_convenio_guardado.empty:
                with st.expander("Resultado CM03 por jurisdicción", expanded=False):
                    columnas_resultado = [
                        "codigo", "jurisdiccion", "actividad", "coeficiente",
                        "alicuota", "base_atribuida", "impuesto_determinado",
                        "creditos", "saldo_pagar", "saldo_favor",
                    ]
                    st.dataframe(
                        detalle_convenio_guardado.reindex(columns=columnas_resultado),
                        hide_index=True,
                        use_container_width=True,
                    )

    if seccion_fiscal == "Cierre mensual":
        st.markdown("#### Cierre mensual y control de presentación")
        st.caption("Confirmar en AM HUB valida el papel y habilita el resultado al cliente. Presentar en ARCA, AGIP, ARBA o SIFERE sigue siendo un paso oficial manual y separado.")
        if not str(registro.get("ventas_neto", "")).strip():
            st.warning("Primero guardá el papel de trabajo.")
        else:
            estados = ["Borrador", "En revisión"]
            convenio_listo = True
            expediente_listo = expediente["listo_para_revision"]
            iva_autorizado = bool(ultimo_papel_autorizado(periodo_id, cliente, "IVA"))
            requiere_iibb = str(perfil.get("iibb_regimen", "")).strip() != "Exento"
            iibb_autorizado = bool(ultimo_papel_autorizado(periodo_id, cliente, "IIBB"))
            papeles_listos = iva_autorizado and (iibb_autorizado or not requiere_iibb)
            if not papeles_listos:
                pendientes_papeles = []
                if not iva_autorizado:
                    pendientes_papeles.append("IVA")
                if requiere_iibb and not iibb_autorizado:
                    pendientes_papeles.append("Ingresos Brutos")
                st.warning(
                    "Antes de confirmar el período, autorizá el papel de trabajo de "
                    + " e ".join(pendientes_papeles) + "."
                )
            if not expediente_listo:
                faltantes_cierre = [
                    item["etapa"] for item in expediente["items"]
                    if item["requerido"] and not item["completo"]
                ]
                st.warning(
                    f"Antes de confirmar, completá: {', '.join(faltantes_cierre)}."
                )
            if str(perfil.get("iibb_regimen", "")) == "Convenio Multilateral":
                detalle_cierre = cargar_iibb_jurisdicciones(periodo_id, cliente)
                coef_cierre = _total_coeficientes_convenio(detalle_cierre)
                filas_con_base = detalle_cierre[
                    detalle_cierre.get("coeficiente", pd.Series(dtype=str)).apply(decimal_ar).gt(0)
                ] if not detalle_cierre.empty else detalle_cierre
                sin_alicuota = (
                    not filas_con_base.empty
                    and filas_con_base.get("alicuota", pd.Series(dtype=str)).apply(decimal_ar).le(0).any()
                )
                convenio_listo = abs(coef_cierre - decimal_ar(1)) <= decimal_ar("0.0001") and not sin_alicuota
                if not convenio_listo:
                    st.warning(
                        "Para confirmar el CM03, los coeficientes deben sumar 1,0000 "
                        "y cada jurisdicción con coeficiente debe tener alícuota."
                    )
            if (
                st.session_state.get("role") in ["admin_general", "admin", "contador"]
                and convenio_listo and expediente_listo and papeles_listos
            ):
                estados += ["Confirmada", "Pendiente de pago", "Pagada"]
            estado_actual = registro.get("estado", "Borrador")
            if estado_actual not in estados:
                estados.append(estado_actual)
            nuevo_estado = st.selectbox("Estado del período", estados, index=estados.index(estado_actual), key=f"estado_fiscal_{periodo_id}")
            if st.button("Guardar estado", type="primary", key=f"guardar_estado_{periodo_id}"):
                registro["estado"] = nuevo_estado
                registro["fecha_actualizacion"] = _fiscal_timestamp()
                registro["actualizado_por"] = st.session_state.get("username", "")
                if nuevo_estado in ["Confirmada", "Presentada", "Pendiente de pago", "Pagada"]:
                    registro["fecha_confirmacion"] = registro.get("fecha_confirmacion") or _fiscal_timestamp()
                    registro["confirmado_por"] = registro.get("confirmado_por") or st.session_state.get("username", "")
                _upsert_tabla_fiscal(FISCAL_PERIODOS_PATH, FISCAL_PERIODO_COLUMNAS, registro)
                st.success("Estado actualizado.")
                st.rerun()

            st.markdown("##### Estado de las presentaciones oficiales")
            p1, p2 = st.columns(2)
            opciones_presentacion = ["Pendiente", "Presentada"]
            estado_iva = str(registro.get("iva_estado_presentacion", "") or "Pendiente")
            estado_iibb = str(registro.get("iibb_estado_presentacion", "") or "Pendiente")
            if estado_iva not in opciones_presentacion:
                estado_iva = "Pendiente"
            if estado_iibb not in opciones_presentacion:
                estado_iibb = "Pendiente"
            nuevo_iva = p1.selectbox("Portal IVA", opciones_presentacion, index=opciones_presentacion.index(estado_iva), key=f"presentacion_iva_{periodo_id}")
            nuevo_iibb = p2.selectbox("IIBB oficial", opciones_presentacion, index=opciones_presentacion.index(estado_iibb), disabled=not requiere_iibb, key=f"presentacion_iibb_{periodo_id}")
            if st.button("Guardar estado de presentación", key=f"guardar_presentaciones_{periodo_id}"):
                ahora = _fiscal_timestamp()
                registro["iva_estado_presentacion"] = nuevo_iva
                registro["iva_fecha_presentacion"] = ahora if nuevo_iva == "Presentada" else ""
                registro["iibb_estado_presentacion"] = nuevo_iibb if requiere_iibb else "No corresponde"
                registro["iibb_fecha_presentacion"] = ahora if requiere_iibb and nuevo_iibb == "Presentada" else ""
                registro["fecha_actualizacion"] = ahora
                registro["actualizado_por"] = st.session_state.get("username", "")
                _upsert_tabla_fiscal(FISCAL_PERIODOS_PATH, FISCAL_PERIODO_COLUMNAS, registro)
                st.success("Presentaciones oficiales actualizadas sin alterar la autorización interna.")
                st.rerun()

            st.markdown("##### Contabilidad generada")
            asientos_mes = _contable_cargar(CONTABLE_ASIENTOS_PATH, ASIENTO_COLUMNAS, cliente, periodo)
            lineas_mes = _contable_cargar(CONTABLE_LINEAS_PATH, ASIENTO_LINEA_COLUMNAS, cliente, periodo)
            controles_mes = validar_asientos(asientos_mes, lineas_mes)
            borradores_mes = asientos_mes[asientos_mes["estado"].astype(str).eq("Borrador")] if not asientos_mes.empty else asientos_mes
            mapa_balance = dict(zip(controles_mes.get("asiento_id", pd.Series(dtype=str)).astype(str), controles_mes.get("balanceado", pd.Series(dtype=bool))))
            borradores_balanceados = (
                not borradores_mes.empty
                and all(bool(mapa_balance.get(aid, False)) for aid in borradores_mes["id"].astype(str))
            )
            operaciones_mes_cierre = _contable_cargar(
                CONTABLE_OPERACIONES_PATH, OPERACION_COLUMNAS, cliente, periodo,
            )
            operaciones_pendientes_cierre = operaciones_mes_cierre[
                ~operaciones_mes_cierre["estado_revision"].astype(str).eq("Aprobada")
            ] if not operaciones_mes_cierre.empty else operaciones_mes_cierre
            c1, c2, c3 = st.columns(3)
            c1.metric("Asientos del mes", len(asientos_mes))
            c2.metric("Borradores", len(borradores_mes))
            c3.metric("Desbalanceados", sum(not bool(mapa_balance.get(aid, False)) for aid in borradores_mes.get("id", pd.Series(dtype=str)).astype(str)))
            if st.button(
                "Abrir este período en Contabilidad",
                use_container_width=True,
                key=f"fiscal_abrir_contabilidad_{periodo_id}",
            ):
                role_actual = st.session_state.get("role", "")
                menu_key = {
                    "contador": "menu_contador_destino",
                    "equipo": "menu_equipo_destino",
                }.get(role_actual, "menu_admin_destino")
                st.session_state[menu_key] = "Contabilidad"
                st.session_state["contable_seccion_sidebar"] = "Cierre mensual"
                ejercicio_destino = int(str(periodo)[:4])
                st.session_state[f"contable_ejercicio_{cliente}"] = ejercicio_destino
                st.session_state[
                    f"contable_periodo_{cliente}_{ejercicio_destino}"
                ] = periodo
                st.rerun()
            if not operaciones_pendientes_cierre.empty:
                st.warning(f"No se puede cerrar: hay {len(operaciones_pendientes_cierre)} operación(es) sin aprobación contable.")
            if st.button(
                "Autorizar contabilidad del mes", type="primary",
                disabled=not (papeles_listos and expediente_listo and convenio_listo and borradores_balanceados and operaciones_pendientes_cierre.empty),
                key=f"autorizar_contabilidad_cierre_{periodo_id}",
            ):
                ahora = _fiscal_timestamp()
                actualizados = borradores_mes.copy()
                actualizados["estado"] = "Autorizado"
                actualizados["fecha_autorizacion"] = ahora
                actualizados["autorizado_por"] = st.session_state.get("username", "")
                _contable_upsert_dataframe(CONTABLE_ASIENTOS_PATH, ASIENTO_COLUMNAS, actualizados)
                periodo_contable = _contable_periodo(cliente, periodo)
                periodo_contable.update({
                    "estado": "Autorizado", "fecha_autorizacion": ahora,
                    "autorizado_por": st.session_state.get("username", ""),
                    "fecha_actualizacion": ahora,
                })
                _contable_upsert_dataframe(CONTABLE_PERIODOS_PATH, PERIODO_CONTABLE_COLUMNAS, pd.DataFrame([periodo_contable]))
                st.success("Contabilidad mensual autorizada. Ya integra los reportes del ejercicio.")
                st.rerun()


def render_impuestos_cliente(cliente):
    header("Impuestos", "Vencimientos y resultados confirmados por AM Consultora")
    periodos = _cargar_tabla_fiscal(FISCAL_PERIODOS_PATH, FISCAL_PERIODO_COLUMNAS, cliente)
    visibles = periodos[periodos["estado"].astype(str).isin(["Confirmada", "Presentada", "Pendiente de pago", "Pagada"])] if not periodos.empty else periodos
    if visibles.empty:
        st.info("Todavía no hay liquidaciones confirmadas para mostrar.")
        return
    visibles = visibles.sort_values("periodo", ascending=False)
    for _, registro in visibles.iterrows():
        with st.container(border=True):
            st.markdown(f"### {registro['periodo']}")
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("IVA a pagar", _fiscal_moneda(registro.get("iva_saldo_pagar", 0)))
            c2.metric("Saldo técnico IVA", _fiscal_moneda(registro.get("iva_saldo_tecnico_favor", 0)))
            c3.metric("IIBB a pagar", _fiscal_moneda(registro.get("iibb_saldo_pagar", 0)))
            c4.metric("Saldo a favor IIBB", _fiscal_moneda(registro.get("iibb_saldo_favor", 0)))
            st.caption(f"Estado: {registro.get('estado', '')} · Saldo IVA de libre disponibilidad: {_fiscal_moneda(registro.get('iva_saldo_libre_favor', 0))}")
            st.caption(
                f"Vencimiento IVA: {registro.get('fecha_vencimiento_iva') or '—'} · "
                f"Vencimiento IIBB: {registro.get('fecha_vencimiento_iibb') or '—'}"
            )
            documentos = cargar_archivos_fiscales(registro["id"], cliente)
            documentos = documentos[documentos["visible_cliente"].astype(str).str.casefold().isin(["sí", "si", "true", "1"])] if not documentos.empty else documentos
            if not documentos.empty:
                opciones = documentos["id"].astype(str).tolist()
                nombres = dict(zip(documentos["id"].astype(str), documentos["nombre"].astype(str)))
                elegido = st.selectbox(
                    "Documentación disponible",
                    opciones,
                    format_func=lambda archivo_id: nombres.get(archivo_id, archivo_id),
                    key=f"cliente_fiscal_sel_{registro['id']}",
                )
                preparar = st.checkbox(
                    "Preparar descarga",
                    key=f"cliente_fiscal_preparar_{registro['id']}_{elegido}",
                )
                dato = cargar_archivo_fiscal(elegido, registro["id"]) if preparar else {}
                if preparar and dato:
                    st.download_button(
                        "Descargar documento",
                        data=base64.b64decode(dato.get("contenido_base64", "")),
                        file_name=str(dato.get("nombre", nombres.get(elegido, "archivo"))),
                        mime=str(dato.get("tipo", "application/octet-stream")),
                        key=f"cliente_fiscal_{elegido}",
                    )


def main():
    if st.query_params.get("demo") == "read-only":
        from am_hub_education_preview import render
        render()
        return
    ensure_data_dir()
    seed_data()
    enforce_idle_session(st.session_state)
    if not st.session_state.get(IDLE_EXPIRED):
        restaurar_sesion_persistente()

    if "logged_in" not in st.session_state:
        st.session_state["logged_in"] = False

    if "auth" not in st.session_state:
        st.session_state["auth"] = False

    if not st.session_state.get("logged_in", False) and not st.session_state.get("auth", False):
        if st.session_state.get(IDLE_EXPIRED):
            _borrar_cookies_sesion()
            st.info("La sesión se cerró por inactividad. Volvé a ingresar.")
        login()
        return

    # Deep link is a navigation hint after login, never a grant or bearer token.
    if st.session_state.get("role") == "cliente":
        from am_hub_tracking_mail import client_destination
        destination = client_destination(st.query_params, st.session_state.get("cliente", ""))
        link_key = (st.session_state.get("username"), st.session_state.get("cliente"), destination)
        if destination and st.session_state.get("tracking_mail_link") != link_key:
            st.session_state["menu_cliente_destino"] = "Seguimiento"
            st.session_state["client_tracking_destination"] = (st.session_state.get("cliente"), destination)
            st.session_state["tracking_mail_link"] = link_key
    menu = sidebar()
    st.session_state["sidebar_page_changed"] = menu != st.session_state.get("sidebar_previous_page")
    st.session_state["sidebar_previous_page"] = menu
    if not (menu in ("Calendario", "Aprobaciones") and st.session_state.get("role") == "cliente"
            and editorial_para_cliente(st.session_state.get("cliente", ""))):
        banner_cliente_global()
    inicio_menu_perf = perf_start()
    if os.getenv("PERF_DEBUG", "0") == "1":
        print(f"[PERF] MENU START role={st.session_state.get('role')} menu={menu}")

    if menu == "Documentos":
        st.warning("El módulo Documentos fue desactivado del MVP.")
        role_tmp = st.session_state.get("role", "")
        menu = "Dashboard AM" if role_tmp in ["admin", "admin_general"] else "Inicio"

    role = st.session_state.get("role")
    cliente_user = st.session_state.get("cliente")

    if menu == "Business Intelligence + IA":
        render_bi_portal()
        return

    if role == "cliente":
        cliente = cliente_user

        if menu == "Inicio":
            render_inicio_cliente_ejecutivo(cliente)
        elif menu == "Cuenta corriente":
            render_cuenta_corriente_cliente(cliente)
        elif menu == "Calendario":
            render_calendario(cliente, None if editorial_para_cliente(cliente) else load_contenidos(cliente))
        elif menu in ("Estrategia", "Seguimiento"):
            render_editorial_module(cliente, "strategy" if menu == "Estrategia" else "tracking")
        elif menu == "Aprobaciones":
            render_aprobaciones(cliente, None if editorial_para_cliente(cliente) else load_contenidos(cliente))
        elif menu == "Materiales":
            render_materiales(cliente, load_materiales(cliente))
        elif menu == "Campañas":
            render_campanias(cliente, load_campanias(cliente))
        elif menu == "Reportes":
            render_reportes(cliente)
        elif menu == "Plan de trabajo":
            render_plan_trabajo(cliente, modo="cliente")
        elif menu == "Cash Flow":
            render_indicadores(cliente, modo="cliente")
        elif menu == "Impuestos":
            render_impuestos_cliente(cliente)
        elif menu == "Gestión contable":
            render_gestion_contable_cliente(
                cliente,
                modo="cliente",
                seccion_fija=st.session_state.get(
                    "gestion_contable_seccion_sidebar",
                    "",
                ),
            )

    else:
        role_actual = st.session_state.get("role", "")

        if role_actual in ["equipo", "contador"]:
            cliente_equipo = st.session_state.get("cliente_equipo_activo", "")

            if menu == "Sin clientes asignados":
                header("Sin clientes asignados", "Pedile a un administrador que te asigne clientes desde Usuarios.")
                st.info("Todavía no tenés clientes asignados para operar.")
            elif role_actual == "equipo" and menu in ACCOUNTING_PAGES and not equipo_contable_habilitado(cliente_equipo):
                st.warning("Tu usuario no tiene habilitada esta función contable para el cliente seleccionado.")
            elif menu == "Portal cliente":
                if role_actual == "equipo":
                    render_tareas_propias_portal_equipo(cliente_equipo)
                render_inicio_cliente_ejecutivo(cliente_equipo, preview=True, show_balance=False)
            elif menu == "Plan de trabajo":
                render_plan_trabajo("", modo="equipo")
            elif menu == "Cash Flow":
                render_indicadores(cliente_equipo, modo="cliente")
            elif menu == "Liquidaciones":
                render_liquidaciones_fiscales(
                    cliente_fijo=cliente_equipo,
                    modo="equipo",
                )
            elif menu == "Ficha cliente":
                render_ficha_maestra_cliente(
                    cliente_fijo=cliente_equipo,
                    modo="equipo",
                )
            elif menu == "Contabilidad":
                render_contabilidad(
                    cliente_fijo=cliente_equipo,
                    modo="equipo",
                )
            elif menu in ("Marketing digital", "Contenidos"):
                render_marketing_digital(cliente_equipo)
            elif menu == "Materiales":
                render_materiales_gestion(
                    cliente_fijo=cliente_equipo,
                    modo="equipo",
                )
            elif menu == "Campañas":
                render_crud_table_cliente_seguro(
                    "Campañas",
                    CAMPANIAS_PATH,
                    [
                        "id",
                        "cliente",
                        "campania",
                        "plataforma",
                        "objetivo",
                        "presupuesto",
                        "estado",
                        "leads",
                        "costo_por_lead",
                        "observacion",
                    ],
                    cliente_equipo,
                )
            elif menu == "Reportes":
                render_contenidos_equipo(cliente_equipo, reports=True)
            elif menu == "Tareas":
                render_tareas_internas(cliente_fijo=cliente_equipo, modo="equipo")

        else:
            if menu == "Dashboard AM":
                render_admin_dashboard_ligero()
            elif menu == "Edición rápida":
                render_edicion_rapida_ligera()
            elif menu == "Usuarios":
                render_usuarios(load_clientes())
            elif menu == "Onboarding":
                render_onboarding_cliente()
            elif menu == "Clientes":
                render_gestion_clientes()
            elif menu == "Ficha cliente":
                render_ficha_maestra_cliente(modo="admin")
            elif menu == "Plan de trabajo":
                render_plan_trabajo("", modo="admin")
            elif menu == "Cash Flow":
                render_indicadores("", modo="admin")
            elif menu == "Cuenta corriente":
                render_cuenta_corriente_admin()
            elif menu == "Liquidaciones":
                render_liquidaciones_fiscales(modo="admin")
            elif menu == "Contabilidad":
                render_contabilidad(modo="admin")
            elif menu in ("Marketing digital", "Contenidos"):
                render_contenidos_admin()
            elif menu == "Materiales":
                render_materiales_gestion(modo="admin")
            elif menu == "Campañas":
                render_crud_table("Campañas", CAMPANIAS_PATH)
            elif menu == "Reportes":
                render_reportes_gestion(modo="admin")
            elif menu == "Tareas":
                render_tareas_internas(modo="admin")
            elif menu == "Actividad":
                render_actividad_admin()
            elif menu == "Vista cliente":
                render_vista_cliente_admin()

    perf_log(
        f"menu role={role or '-'} opción={menu}",
        inicio_menu_perf,
    )


if __name__ == "__main__":
    main()
