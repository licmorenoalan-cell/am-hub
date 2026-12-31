from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from streamlit.testing.v1 import AppTest

from am_hub_editorial import Access, Conflict, Editorial, META, TZ, planned_piece
from am_hub_editorial_changes_closure import eligible as closes_without_client
from am_hub_editorial_external_approval import eligible as external_approval
from am_hub_editorial_internal_review import CHANGES, READY, REQUESTED, Policy, approve_draft_as_reviewer, decide, request, set_brief
from am_hub_editorial_publication_source import source

DATE = datetime(2027, 1, 5, 12, tzinfo=TZ)
FILE = ("placa.png", "image/png", b"\x89PNG\r\n\x1a\nfixture")


@pytest.fixture
def accounts():
    engine = create_engine("sqlite://")
    META.create_all(engine)
    result = []
    for user, role in [("alan.qa", "staff"), ("lali.qa", "staff"), ("other.admin", "staff"), ("jaz.qa", "cliente")]:
        repo = Editorial(engine, Access(user, role, ("Piloto",)), "Piloto")
        repo.internal_review_policy = Policy("alan.qa", "lali.qa", lambda _stage: True)
        result.append(repo)
    return result


def create(alan, *, media=FILE, copy="Texto de la placa"):
    fields = planned_piece("Novedad semanal", DATE, "Instagram", "Feed", copy)
    return alan.save_piece(fields, media=media)


def test_editorial_review_end_to_end_no_duplicates_no_client_leak(accounts):
    alan, lali, other, jaz = accounts
    ident = create(alan)
    set_brief(alan, ident, 1, "Material interno")
    assert jaz.pieces() == []
    with pytest.raises(PermissionError):
        lali.transition([(ident, 2)], "Enviado")
    with pytest.raises(PermissionError):
        alan.transition([(ident, 2)], "Enviado")
    request(lali, ident, 2)
    assert lali.pieces()[0]["internal_review"]["status"] == REQUESTED
    with pytest.raises(PermissionError):
        decide(other, ident, 3, approve=True)
    decide(alan, ident, 3, approve=True, note="Nota que no ve Jaz")
    assert lali.pieces()[0]["internal_review"]["status"] == READY
    assert jaz.pieces() == []
    assert "Material interno" not in repr(other.pieces()) and "Nota que no ve Jaz" not in repr(other.pieces())
    alan.transition([(ident, 4)], "Enviado")
    p = jaz.pieces()[0]
    assert p["review_open"] and p["state"] == "Enviado" and p["number"] == 1
    assert not any(word in repr(p) for word in ("Nota que no ve Jaz", "Material interno", "internal_review", REQUESTED, READY))
    assert not external_approval(alan.pieces()[0])
    assert not closes_without_client(alan.pieces()[0])
    with pytest.raises(ValueError):
        alan.transition([(ident, 5)], "Programado")
    jaz.transition([(ident, 5)], "Aprobado")
    assert source(alan, ident, 6, 1)["payload"] == FILE[2]
    with pytest.raises(PermissionError):
        lali.transition([(ident, 6)], "Programado")
    alan.transition([(ident, 6)], "Programado")
    assert len(alan.pieces()) == 1 and alan.pieces()[0]["state"] == "Programado"


def test_date_only_keeps_internal_review_and_replacement_needs_review(accounts):
    alan, lali, _, jaz = accounts
    ident = create(alan)
    set_brief(alan, ident, 1, "Briefing")
    request(lali, ident, 2)
    current = lali.pieces()[0]
    lali.save_piece(dict(current, scheduled=(DATE + timedelta(days=1)).isoformat()), ident, current["revision"])
    current = lali.pieces()[0]
    assert current["number"] == 1 and current["internal_review"]["status"] == REQUESTED
    with pytest.raises(Conflict):
        decide(alan, ident, 3, approve=True)
    decide(alan, ident, 4, approve=False, note="Ajustar el título")
    assert lali.pieces()[0]["internal_review"]["status"] == CHANGES
    current = lali.pieces()[0]
    lali.save_piece(dict(current, title="Título corregido"), ident, current["revision"])
    current = lali.pieces()[0]
    assert current["number"] == 2 and current["briefing"] == "Briefing" and "internal_review" not in current
    assert not jaz.pieces()
    with pytest.raises(ValueError, match="archivo anterior"):
        request(lali, ident, current["revision"])


def test_roles_revocation_no_brief_missing_copy_and_other_clients(accounts):
    alan, lali, other, jaz = accounts
    ident = create(alan, copy="")
    with pytest.raises(PermissionError):
        set_brief(lali, ident, 1, "No autorizado")
    with pytest.raises(ValueError, match="briefing"):
        request(lali, ident, 1)
    set_brief(alan, ident, 1, "Briefing")
    with pytest.raises(ValueError, match="copy"):
        request(lali, ident, 2)
    with pytest.raises(PermissionError):
        create(other)
    lali.internal_review_policy = Policy("alan.qa", "lali.qa", lambda _stage: False)
    with pytest.raises(PermissionError):
        request(lali, ident, 2)
    legacy = Editorial(alan.engine, Access("editor.otro", "staff", ("Otro",)), "Otro")
    legacy_id = create(legacy, media=None)
    legacy.transition([(legacy_id, 1)], "Enviado")
    assert legacy.pieces()[0]["state"] == "Enviado"
    assert not jaz.pieces()



@pytest.mark.parametrize(("channel", "fmt", "copy", "media", "url"), [
    ("Instagram", "Feed", "Copy", FILE, ""),
    ("Instagram", "Story", "", FILE, ""),
    ("Facebook", "Feed", "Copy", FILE, ""),
    ("LinkedIn", "Placa", "Copy", FILE, ""),
    ("Web", "Novedad", "Copy", None, "https://example.com/creative"),
    ("Web", "Novedad", "Copy", FILE, ""),
])
def test_assigned_reviewer_can_approve_complete_draft_without_brief(
        accounts, channel, fmt, copy, media, url):
    alan, lali, other, jaz = accounts
    ident = alan.save_piece(planned_piece("Fixture", DATE, channel, fmt, copy, url), media=media)
    for unauthorized in (lali, other, jaz):
        with pytest.raises(PermissionError):
            approve_draft_as_reviewer(unauthorized, ident, 1)
    with pytest.raises(PermissionError):
        alan.transition([(ident, 1)], "Enviado")
    approve_draft_as_reviewer(alan, ident, 1)
    p = alan.pieces()[0]
    assert p["number"] == 1 and p["state"] == "Borrador"
    assert p["internal_review"]["status"] == READY
    assert p["internal_review"]["actor"] == "alan.qa"
    assert not jaz.pieces()
    with pytest.raises(Conflict):
        approve_draft_as_reviewer(alan, ident, 1)
    with pytest.raises(Conflict):
        approve_draft_as_reviewer(alan, ident, 2)
    with pytest.raises(PermissionError):
        lali.transition([(ident, 2)], "Enviado")
    alan.transition([(ident, 2)], "Enviado")
    assert jaz.pieces()[0]["review_open"]
    assert "internal_review" not in jaz.pieces()[0]
    with pytest.raises(ValueError):
        alan.transition([(ident, 3)], "Programado")


@pytest.mark.parametrize(("media", "copy", "message"), [
    (None, "Copy", "archivo anterior"),
    (FILE, "", "copy"),
])
def test_admin_review_refuses_incomplete_draft(accounts, media, copy, message):
    alan, _, _, jaz = accounts
    ident = alan.save_piece(planned_piece("Incompleta", DATE, "LinkedIn", "Placa", copy), media=media)
    with pytest.raises(ValueError, match=message):
        approve_draft_as_reviewer(alan, ident, 1)
    assert alan.pieces()[0]["revision"] == 1
    assert not jaz.pieces()


def test_admin_draft_review_does_not_bypass_active_workflow_or_live_policy(accounts):
    alan, lali, _, _ = accounts
    ident = create(alan)
    set_brief(alan, ident, 1, "Briefing")
    request(lali, ident, 2)
    with pytest.raises(Conflict):
        approve_draft_as_reviewer(alan, ident, 3)
    decide(alan, ident, 3, approve=False, note="Corregir")
    with pytest.raises(Conflict):
        approve_draft_as_reviewer(alan, ident, 4)
    other = create(alan)
    alan.internal_review_policy = Policy("alan.qa", "lali.qa", lambda _stage: False)
    with pytest.raises(PermissionError):
        approve_draft_as_reviewer(alan, other, 1)


UI = r"""
import streamlit as st
from am_hub_editorial import Access, Editorial, META, TZ, planned_piece
from am_hub_editorial_internal_review import Policy, request, set_brief
from am_hub_editorial_workspace_requests import piece_card
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from datetime import datetime
@st.cache_resource
def fixture():
    db = create_engine('sqlite://', connect_args={'check_same_thread':False}, poolclass=StaticPool)
    META.create_all(db)
    repos = [Editorial(db, Access(name, role, ('P',)), 'P')
             for name, role in [('alan','staff'),('lali','staff'),('jaz','cliente')]]
    for r in repos: r.internal_review_policy = Policy('alan','lali', lambda _purpose: True)
    a,l,z = repos
    png = ("test.png","image/png",b"\x89PNG\r\n\x1a\nfixture")
    fields = planned_piece('Pieza fixture', datetime(2027,1,8,11,tzinfo=TZ),'Instagram','Feed','Texto')
    piece = a.save_piece(fields, media=png)
    set_brief(a, piece, 1, 'Briefing confidencial')
    return repos
a,l,z = fixture()
r = {'alan':a,'lali':l,'jaz':z}[st.session_state.get('test_role','lali')]
for p in r.pieces():
    piece_card(r,p,r.access.role=='staff',{},opened=True)
"""

def button(app, label):
    return [b for b in app.button if b.label == label]


@pytest.mark.parametrize(("role", "phase", "wanted", "absent"), [
    ("lali", "draft", "Enviar a revisión interna", "Compartir para revisión"),
    ("alan", "draft", "Aprobar internamente", "Compartir para revisión"),
    ("alan", "requested", "Aprobar internamente", "Compartir para revisión"),
    ("alan", "ready", "Compartir para revisión", "Aprobar internamente"),
    ("lali", "ready", None, "Compartir para revisión"),
    ("jaz", "ready", None, "Autorizar"),
    ("jaz", "shared", "Autorizar", "Aprobar internamente"),
])
def test_ui_roles_have_only_the_expected_actions(role, phase, wanted, absent):
    setup = ""
    if phase in ("requested", "ready", "shared"):
        setup += "from am_hub_editorial_internal_review import decide\n"
        setup += "if a.pieces()[0]['revision'] == 2: request(l,a.pieces()[0]['id'],2)\n"
    if phase in ("ready", "shared"):
        setup += "if a.pieces()[0]['revision'] == 3: decide(a,a.pieces()[0]['id'],3,approve=True)\n"
    if phase == "shared":
        setup += "if a.pieces()[0]['revision'] == 4: a.transition([(a.pieces()[0]['id'],4)],'Enviado')\n"
    from streamlit import cache_resource
    cache_resource.clear()
    script = UI.replace("r = {", setup + "r = {").replace("'test_role','lali'", f"'test_role',{role!r}")
    app = AppTest.from_string(script).run(timeout=15)
    assert not app.exception
    if wanted:
        assert button(app, wanted)
    assert not button(app, absent)
    if role == "jaz":
        assert not any("Briefing confidencial" in m.value for m in app.markdown)


@pytest.mark.parametrize("approved", [False, True])
def test_client_calendar_and_detail_keep_exact_public_presentation(approved):
    """Compare the actual client board and detail, new pilot vs legacy, after sharing."""
    from streamlit import cache_resource
    cache_resource.clear()
    with_policy = (
        "request(l,piece,2)\n"
        "    from am_hub_editorial_internal_review import decide\n"
        "    decide(a,piece,3,approve=True,note='NOTA PRIVADA')\n"
        "    a.transition([(piece,4)],'Enviado')"
    )
    legacy = (
        "for r in repos: del r.internal_review_policy\n"
        "    a.transition([(piece,2)],'Enviado')"
    )
    def visible(share):
        finish = "\n    " + share
        if approved:
            finish += "\n    z.transition([(piece,z.pieces()[0]['revision'])],'Aprobado')"
        ui = UI.replace("    set_brief(a, piece, 1, 'Briefing confidencial')",
                        "    set_brief(a, piece, 1, 'Briefing confidencial')" + finish)
        ui = ui.replace("'test_role','lali'", "'test_role','jaz'")
        ui = ui.replace("for p in r.pieces():", "from am_hub_editorial_workspace_requests import board_piece_html\nfor p in r.pieces():\n    st.markdown(board_piece_html(p)[0], unsafe_allow_html=True)")
        app = AppTest.from_string(ui).run(timeout=15)
        assert not app.exception
        visible_copy = [m.value for m in app.markdown if "am-board-card" in m.value or "Texto" in m.value]
        assert any(("Autorizado" if approved else "Listo para autorizar") in t for t in visible_copy)
        assert not any("NOTA PRIVADA" in m.value or "Briefing confidencial" in m.value for m in app.markdown)
        return visible_copy, [b.label for b in app.button]
    assert visible(with_policy) == visible(legacy)


def test_admin_ui_approval_then_share_keeps_exact_version():
    from streamlit import cache_resource
    cache_resource.clear()
    script = UI.replace("    set_brief(a, piece, 1, 'Briefing confidencial')", "")
    script = script.replace("'test_role','lali'", "'test_role','alan'")
    app = AppTest.from_string(script).run(timeout=15)
    assert not app.exception
    assert button(app, "Aprobar internamente") and not button(app, "Compartir para revisión")
    button(app, "Aprobar internamente")[0].click().run(timeout=15)
    assert not app.exception
    assert button(app, "Compartir para revisión")
    button(app, "Compartir para revisión")[0].click().run(timeout=15)
    assert not app.exception
    assert not button(app, "Compartir para revisión") and not button(app, "Aprobar internamente")
    client_app = AppTest.from_string(script)
    client_app.session_state["test_role"] = "jaz"
    client_app.run(timeout=15)
    assert not client_app.exception
    assert button(client_app, "Autorizar") and not button(client_app, "Aprobar internamente")
