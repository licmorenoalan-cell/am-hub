from unittest.mock import MagicMock

import pytest
from sqlalchemy.exc import SQLAlchemyError

from am_hub_fiscal_claim_catalog import BOOL_FIELDS, CATALOG_SQL, assess_metadata, inspect_claim_catalog


def ok():
    row = {key: True for key in BOOL_FIELDS}
    row.update(public_claim_present=False, fixture_claim_present=False, claim_table_count=1)
    return row


@pytest.mark.parametrize("role,accepted", [("cliente",True),("admin",True),("equipo",True),("admin_general",False),("admin_general",None)])
def test_guard_precedes_connection(role, accepted):
    engine = MagicMock()
    assert inspect_claim_catalog(engine, role=role, operator_reviewed=accepted)["state"] == "operator_review_required"
    engine.connect.assert_not_called()


def test_only_postgres():
    engine = MagicMock(); engine.dialect.name="sqlite"
    assert inspect_claim_catalog(engine, role="admin_general",operator_reviewed=True)["state"] == "backend_not_verified"
    engine.connect.assert_not_called()


def test_missing_candidate():
    row=ok(); row.update(candidate_present=False, claim_table_count=0)
    result = assess_metadata(row)
    assert result["state"] == "hold_no_private_claim_registry"
    assert result["metadata"]["event_ledger_present"]
    assert result["metadata"]["operator_lease_present"]
    assert not result["writer_ready"] and not result["writer_authorized"]


@pytest.mark.parametrize("field", ["public_claim_present","fixture_claim_present"])
def test_fixtures_never_production_candidates(field):
    row=ok(); row[field]=True
    assert assess_metadata(row)["state"] == "hold_ambiguous_or_fixture_claim"


def test_unknown_claim_namespace_is_not_guessed():
    row=ok(); row['claim_table_count']=3
    assert assess_metadata(row)["state"] == "hold_ambiguous_or_fixture_claim"


@pytest.mark.parametrize("field", ["ordinary_table","rls_enabled","columns_exact","exact_obligation_primary_key",
                                   "exact_mailbox_message_unique","validated_checks_present","audit_table_rls","inspector_no_candidate_data_access","no_public_grants"])
def test_shape_and_permissions_fail_closed(field):
    row=ok(); row[field]=False
    assert assess_metadata(row)["state"] == "hold_private_claim_shape_or_permissions"


@pytest.mark.parametrize("field",["read_only","restricted_inspector"])
def test_unrestricted_connection_fails_closed(field):
    row=ok(); row[field]=False
    result=assess_metadata(row)
    assert result["state"] == "restricted_connection_not_verified"
    assert "metadata" not in result


@pytest.mark.parametrize("extra",[{"role_name":"SYNTHETIC"},{"count":3},{"read_only":1},{"claim_table_count":-1},{"claim_table_count":True}])
def test_strict_output_rejects_other_keys_types_and_sensitive_values(extra):
    row=ok(); row.update(extra)
    result=assess_metadata(row)
    assert result["state"] == "catalog_result_not_verified"
    assert "metadata" not in result and "SYNTHETIC" not in str(result)


def test_metadata_success_is_never_go_for_writer():
    result=assess_metadata(ok())
    assert result["state"] == "metadata_shape_only_review_required"
    assert not result["writer_ready"] and not result["writer_authorized"] and not result["write_attempted"]


def mock_engine(allowed=True):
    engine=MagicMock(); engine.dialect.name="postgresql"
    conn=engine.connect.return_value.__enter__.return_value
    conn.execute.side_effect=[MagicMock(), MagicMock(), MagicMock(**{"scalar_one.return_value": allowed}), MagicMock(**{"mappings.return_value.one.return_value": ok()})]
    return engine,conn


def test_exact_metadata_queries_only_readonly_first():
    engine,conn=mock_engine()
    assert inspect_claim_catalog(engine,role="admin_general",operator_reviewed=True)["state"] == "metadata_shape_only_review_required"
    calls=conn.execute.call_args_list
    assert len(calls)==4
    assert str(calls[0].args[0]) == "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
    assert str(calls[1].args[0]) == "SET LOCAL search_path = pg_catalog, pg_temp"
    assert "pg_catalog.pg_roles" in str(calls[2].args[0])
    assert str(calls[3].args[0]) == CATALOG_SQL
    assert len(calls[3].args)==1 and calls[3].kwargs=={}
    assert "pg_catalog.pg_class" in CATALOG_SQL and "pg_catalog.pg_attribute" in CATALOG_SQL and "pg_catalog.pg_constraint" in CATALOG_SQL
    # Catalog probes only; no table-data access, unbound SQL, mutations or transitions.
    for excluded in ("FROM amhub_fiscal_draft_private.draft_claim", "FROM public.fiscal_worker_events", "FROM fiscal_operator_private.lease",
                     "FROM fiscal_approval_fixture.claim", "SELECT *", "INSERT INTO", "UPDATE fiscal", "DELETE FROM", "CREATE TABLE", "DROP TABLE", "transition(", "lookup_inventory(:"):
        assert excluded.lower() not in CATALOG_SQL.lower()
    conn.commit.assert_not_called()


def test_privilege_check_blocks_catalog_query():
    engine,conn=mock_engine(False)
    assert inspect_claim_catalog(engine,role="admin_general",operator_reviewed=True)["state"] == "restricted_connection_not_verified"
    assert conn.execute.call_count==3


def test_catalog_error_no_raw_exception_or_retry():
    engine,conn=mock_engine()
    conn.execute.side_effect=[MagicMock(),MagicMock(),MagicMock(**{"scalar_one.return_value":True}),SQLAlchemyError("SYNTHETIC_PRIVATE_DETAIL")]
    result=inspect_claim_catalog(engine,role="admin_general",operator_reviewed=True)
    assert result["state"] == "catalog_unavailable"
    assert "SYNTHETIC_PRIVATE_DETAIL" not in str(result) and conn.execute.call_count==4
