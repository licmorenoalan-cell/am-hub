import ast
from pathlib import Path
from unittest.mock import MagicMock, Mock

import pandas as pd
import pytest

from am_hub_user_metadata import USER_METADATA_COLUMNS, user_metadata_view


@pytest.fixture
def accounts():
    return pd.DataFrame([
        dict(username="demo_a", password="SYNTHETIC_SECRET_A", role="cliente", name="Demo A", cliente="Demo", activo="Sí", idioma="es", future_secret="SYNTHETIC_EXTRA_A"),
        dict(username="demo_b", password="SYNTHETIC_SECRET_B", role="admin", name="Demo B", cliente="", activo="Sí", idioma="es", future_secret="SYNTHETIC_EXTRA_B"),
    ])


def test_allowlisted_widget_payload_never_contains_credentials(accounts):
    view = user_metadata_view(accounts)
    assert tuple(view.columns) == USER_METADATA_COLUMNS
    assert "SYNTHETIC_SECRET" not in view.to_csv(index=False)
    assert "SYNTHETIC_EXTRA" not in view.to_json()
    assert view.index.tolist() == [0, 1]
    assert "password" not in view.columns
    assert "future_secret" not in view.columns
    view.loc[0, "name"] = "not persisted"
    assert accounts.loc[0, "name"] == "Demo A"


def app_functions():
    parsed = ast.parse(Path("app.py").read_text())
    return {node.name: node for node in parsed.body if isinstance(node, ast.FunctionDef)}


def load_safe_registry(st, projection=user_metadata_view):
    funcs = app_functions()
    namespace = dict(st=st, user_metadata_view=projection)
    exec(compile(ast.Module(body=[funcs["render_registro_usuarios_seguro"]], type_ignores=[]), "app.py", "exec"), namespace)
    return namespace["render_registro_usuarios_seguro"]


@pytest.mark.parametrize("role", ["admin", "admin_general"])
def test_actual_registry_entrypoint_is_readonly_and_secret_free(accounts, role):
    st = MagicMock(); st.session_state = {"role": role}
    load_safe_registry(st)(accounts)
    st.dataframe.assert_called_once()
    payload = st.dataframe.call_args.args[0]
    assert tuple(payload.columns) == USER_METADATA_COLUMNS
    assert "SECRET" not in payload.to_json()
    assert "SECRET" not in payload.to_csv(index=False)
    st.data_editor.assert_not_called()
    st.button.assert_not_called()
    st.error.assert_not_called()


@pytest.mark.parametrize("role", ["cliente", "equipo", "contador", ""])
def test_no_registry_for_other_roles(accounts, role):
    st = MagicMock(); st.session_state = {"role": role}
    projection = Mock()
    load_safe_registry(st, projection)(accounts)
    projection.assert_not_called()
    st.dataframe.assert_not_called()
    st.data_editor.assert_not_called()
    st.error.assert_called_once()


@pytest.mark.parametrize("shape", ["duplicate", "missing"])
def test_ambiguous_schema_is_not_exposed(accounts, shape):
    if shape == "duplicate":
        accounts = pd.concat([accounts, accounts[["name"]]], axis=1)
    else:
        accounts = accounts.drop(columns="idioma")
    st = MagicMock(); st.session_state = {"role": "admin_general"}
    load_safe_registry(st)(accounts)
    st.dataframe.assert_not_called()
    st.data_editor.assert_not_called()
    st.error.assert_called_once()


def test_both_user_registry_paths_use_only_shared_readonly_projection():
    funcs = app_functions()
    for name in ("render_usuarios", "render_edicion_rapida"):
        calls = [n for n in ast.walk(funcs[name]) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "render_registro_usuarios_seguro"]
        assert len(calls) == 1
    assert not any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "data_editor" for n in ast.walk(funcs["render_usuarios"]))
    user_tab = next(n for n in ast.walk(funcs["render_edicion_rapida"]) if isinstance(n, ast.With) and ast.unparse(n.items[0].context_expr) == "tabs[0]")
    assert "data_editor" not in ast.unparse(user_tab)
    assert "save_users_df" not in ast.unparse(user_tab)
    assert "save_csv" not in ast.unparse(user_tab)


def test_creation_password_entry_masked_and_generic_crud_blocked():
    funcs = app_functions()
    for name in ("render_usuarios", "render_onboarding_cliente"):
        inputs = [n for n in ast.walk(funcs[name]) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "text_input" and n.args and isinstance(n.args[0], ast.Constant) and "Contraseña" in str(n.args[0].value)]
        assert len(inputs) == 1
        assert any(k.arg == "type" and isinstance(k.value, ast.Constant) and k.value.value == "password" for k in inputs[0].keywords)
    assert "USUARIOS_PATH" in ast.unparse(funcs["render_crud_table"].body[0])
    assert isinstance(funcs["render_crud_table"].body[0], ast.If)


def test_dedicated_create_delete_and_assignment_form_paths_are_preserved():
    source = ast.unparse(app_functions()["render_usuarios"])
    assert "crear_usuario_form" in source and "form_baja_usuario" in source
    assert "form_asignar_clientes_equipo" in source
    assert source.count("save_users_df(") == 2
    assert "save_csv(base, ASIGNACIONES_EQUIPO_PATH)" in source
