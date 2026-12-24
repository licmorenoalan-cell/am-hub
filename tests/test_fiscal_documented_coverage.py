from copy import deepcopy

import pytest

from am_hub_fiscal_onboarding import reconcile_documented_coverage
from am_hub_tax_calendar import encode_metadata


NAME = "DEMO SOCIEDAD SAS"
PERSON = "DEMO OPERADORA"
SOCIETY_CUIT = "00-00000001-9"
PERSON_CUIT = "00-00000002-7"
REGIME = "Convenio Multilateral (CM03)"
PERIOD = "2026-11"


def series(name=NAME, period=PERIOD, **changes):
    return dict(dict(cliente=name, id="demo-card", recurrente="Sí", serie_id="demo-series",
                     estado="Pendiente", id_externo=encode_metadata(dict(impuesto="IIBB",
                         obligacion="CM03", jurisdiccion="COMARB", periodo=period))), **changes)


@pytest.fixture
def snapshot():
    return dict(clients=[dict(cliente=NAME,estado="Activo")],
                profiles=[dict(cliente=NAME,id="demo-profile",cuit=SOCIETY_CUIT,
                               iibb_regimen="Convenio Multilateral",iibb_jurisdiccion="COMARB")],
                tasks=[series()])


def check(snapshot, name=NAME):
    original = deepcopy(snapshot)
    outcome = reconcile_documented_coverage(name,SOCIETY_CUIT,REGIME,PERIOD,**snapshot)
    assert snapshot == original and not outcome["autorizado"]
    assert "cuit" not in outcome and "tarjeta" not in outcome
    return outcome


def test_person_and_similar_names_cannot_cover_the_missing_company():
    person = dict(cliente=PERSON,id="demo-person",cuit=PERSON_CUIT,
                  iibb_regimen="Convenio Multilateral",iibb_jurisdiccion="COMARB")
    data = dict(clients=[dict(cliente=PERSON,estado="Activo")], profiles=[person],
                tasks=[series(PERSON),series(NAME,id="orphan")])
    assert check(data)["estado"] == "cliente_faltante"
    person["cliente"] = NAME.lower()
    data["clients"][0]["cliente"] = NAME.lower()
    assert check(data)["estado"] == "cliente_faltante"
    person["cuit"] = SOCIETY_CUIT
    assert check(data) == dict(estado="nombre_alternativo_por_cuit",
                               nombres_a_revisar=(NAME.lower(),),autorizado=False)


@pytest.mark.parametrize("field,value,expected", [
    ("cuit",PERSON_CUIT,"cuit_no_coincide"),
    ("iibb_regimen","Local","regimen_no_coincide"),
    ("iibb_jurisdiccion","CABA","regimen_no_coincide"),
    ("iibb_regimen","","regimen_sin_confirmar"),
    ("id","","ficha_faltante"),
])
def test_profile_must_match_cuit_and_regime(snapshot,field,value,expected):
    snapshot["profiles"][0][field] = value
    assert check(snapshot)["estado"] == expected


def test_duplicate_cuit_or_profile_key_never_becomes_an_alias(snapshot):
    other = dict(snapshot["profiles"][0],cliente=PERSON,id="demo-person")
    snapshot["profiles"].append(other)
    assert check(snapshot)["estado"] == "identidad_duplicada"
    other.update(id="demo-profile",cuit=PERSON_CUIT)
    assert check(snapshot)["estado"] == "identidad_duplicada"


@pytest.mark.parametrize("tasks,expected", [
    ([], "obligacion_faltante"),
    ([series(period="2026-10")], "solo_otro_periodo"),
    ([series(estado="Finalizada")], "tarjeta_historica"),
    ([series(serie_id="")], "sin_recurrencia"),
    ([series(),series(id="demo-other")], "tarjeta_ambigua"),
    ([series(),series(PERSON)], "tarjeta_ambigua"),
    ([series(id_externo=encode_metadata(dict(impuesto="IIBB",periodo=PERIOD)))], "tarjeta_ambigua"),
    ([series()], "cobertura_identificada"),
])
def test_exact_period_and_unique_recurrence(snapshot,tasks,expected):
    snapshot["tasks"] = tasks
    assert check(snapshot)["estado"] == expected


def test_offline_cli_does_not_disclose_identity_or_write(snapshot,tmp_path,monkeypatch,capsys):
    import json
    from scripts.fiscal_documented_coverage import main

    path = tmp_path / "scope.json"
    payload = json.dumps(dict(name=NAME,cuit=SOCIETY_CUIT,tax=REGIME,period=PERIOD,**snapshot))
    path.write_text(payload)
    path.chmod(0o600)
    monkeypatch.setattr("sys.argv",["check","--private-input",str(path)])
    main()
    result = capsys.readouterr().out
    assert json.loads(result) == dict(estado="cobertura_identificada",alternativas=0,autorizado=False)
    assert path.read_text() == payload and list(tmp_path.iterdir()) == [path]
    path.chmod(0o644)
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2 and NAME not in capsys.readouterr().err
