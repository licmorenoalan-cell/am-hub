"""Test genuine app entrypoint, with every production import/transport denied."""
import ast
import builtins
import html
import math
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from streamlit.testing.v1 import AppTest
import am_hub_demo_monotributo as mono
import am_hub_demo_interactive as education

def button(app, label):
    return next(b for b in app.button if b.label == label)

def attempt(app, username, password):
    app.text_input[0].set_value(username)
    app.text_input[1].set_value(password)
    button(app, "Ver la demo").click().run()
    assert not app.exception

def no_prod(app):
    assert not app.exception
    assert app.session_state[mono.MODE] is True
    assert all(k not in app.session_state for k in ("auth", "logged_in", "role", "username", "cliente", "auth_cookie_exp", "auth_persistent", education.MODE, education.GRANT))

def test_real_entrypoint_wipes_prod_state_rejects_all_non_sample_and_stays_isolated():
    original = builtins.__import__
    calls = []
    allowed = {"am_hub_demo_monotributo"}
    def guard(name,*args,**kwargs):
        if name.startswith("am_hub") and name not in allowed:
            raise AssertionError("Production or other demo import: "+name)
        return original(name,*args,**kwargs)
    with patch("builtins.__import__",side_effect=guard), patch("sqlalchemy.create_engine",side_effect=AssertionError("DB forbidden")), patch("smtplib.SMTP_SSL",side_effect=AssertionError("SMTP forbidden")), patch("am_hub_demo_monotributo.component_html",side_effect=lambda source,**kwargs: calls.append(source)):
        app = AppTest.from_file("app.py", default_timeout=20)
        for key,value in {"auth":True,"logged_in":True,"role":"admin_general","username":"REAL","cliente":"REAL","auth_cookie_exp":123,"auth_persistent":True}.items():
            app.session_state[key] = value
        app.query_params["demo"] = "monotributo"
        app.query_params["tracking_client"] = "REAL-CLIENT-NOT-ALLOWED"
        app.run()
        no_prod(app)
        assert mono.GRANT not in app.session_state and not calls
        for user,password in [("admin","real-password-not-known"),("demo","education-example"),(mono.EXAMPLE_USERNAME,"wrong"),("wrong",mono.EXAMPLE_PASSWORD),("unicode🔐","ñ"),(mono.EXAMPLE_USERNAME,"Visita-Mono-2027"),(mono.RETIRED_USERNAME,mono.EXAMPLE_PASSWORD)]*2:
            attempt(app,user,password)
            assert app.error and mono.GRANT not in app.session_state and not calls
            no_prod(app)
        attempt(app,mono.EXAMPLE_USERNAME,mono.EXAMPLE_PASSWORD)
        no_prod(app);assert mono.GRANT in app.session_state and len(calls)==1
        assert button(app,"Salir de la demo") and "sandbox=\"allow-scripts\"" in calls[-1]
        # Removing or changing the query never returns to production/education.
        for new in ({},{"demo":"interactive"},{"demo":"read-only"},{"tracking_client":"REAL","role":"admin_general"},{"demo":"monotributo","auth":"true"}):
            app.query_params.clear();app.query_params.update(new);app.run()
            no_prod(app);assert mono.GRANT in app.session_state
        button(app,"Salir de la demo").click().run()
        no_prod(app);assert mono.GRANT not in app.session_state and app.text_input
        # A new session must re-enter the public example and cannot inherit grant.
        other=AppTest.from_file("app.py", default_timeout=20)
        other.query_params["demo"]="monotributo";other.run();no_prod(other)
        assert mono.GRANT not in other.session_state
        attempt(other,mono.EXAMPLE_USERNAME,mono.EXAMPLE_PASSWORD)
        old=other.session_state[mono.GRANT]
        other.session_state[mono.GRANT]=(old[0],old[1]-mono.SESSION_SECONDS,old[1])
        other.run();no_prod(other)
        assert mono.GRANT not in other.session_state and other.text_input
        # Stale or malicious prod keys with existing mode must wipe the whole state.
        attempt(other,mono.EXAMPLE_USERNAME,mono.EXAMPLE_PASSWORD)
        other.session_state["role"]="admin_general"
        other.run();no_prod(other);assert mono.GRANT not in other.session_state

def test_education_existing_session_remains_education_even_when_query_changes():
    source=Path("app.py").read_text()
    tree=ast.parse(source)
    education_gate, mono_gate=tree.body[1:3]
    assert isinstance(education_gate,ast.If) and isinstance(mono_gate,ast.If)
    cases=[
        ({"demo":"monotributo"},{},(False,True)),
        ({"demo":"interactive"},{mono.MODE:True},(False,True)),
        ({},{mono.MODE:True},(False,True)),
        ({"demo":"monotributo"},{education.MODE:True},(True,True)),
        ({"demo":"interactive"},{},(True,False)),
        ({},{},(False,False)),
        ({"demo":"read-only"},{},(False,False)),
    ]
    for query,state,expected in cases:
        namespace={"_demo_st":SimpleNamespace(query_params=query,session_state=state)}
        actual=tuple(bool(eval(compile(ast.Expression(g.test),"<gate>","eval"),namespace)) for g in (education_gate,mono_gate))
        assert actual==expected
    assert "_demo_st.stop()" in ast.unparse(education_gate.body[-1])
    assert "_demo_st.stop()" in ast.unparse(mono_gate.body[-1])
    # All product imports remain after both early stops.
    assert isinstance(tree.body[3],ast.ImportFrom) and tree.body[3].module=="am_hub_core"

def test_grant_expiry_version_and_types():
    grant=(mono.VERSION,10.0,10.0+mono.SESSION_SECONDS)
    assert mono.valid_grant(grant,10.0)
    assert mono.valid_grant(grant,11)
    assert not mono.valid_grant(grant,grant[2])
    for bad in [None,True,{"role":"admin_general"},("old",10,2710),("mono-2027-01-v1",10,2710),("mono-2027-01-v2",10,2710),(mono.VERSION,True,2701),(mono.VERSION,10,99999),(mono.VERSION,float("nan"),float("inf"))]:
        assert not mono.valid_grant(bad,11)

def test_no_remote_content_or_permission_in_nested_frame():
    source=mono.SOURCE.read_text()
    outer=mono.iframe_html(source)
    assert 'sandbox="allow-scripts"' in outer and 'allow-same-origin' not in outer
    assert 'referrerpolicy="no-referrer"' in outer and 'allow-top-navigation' not in outer
    encoded=re.search(r'srcdoc="([^"]+)"',outer).group(1)
    assert html.unescape(encoded)==source
    for clause in ("default-src 'none'","connect-src 'none'","form-action 'none'","base-uri 'none'"):
        assert clause in source
    for bad in ("https://","http://","fetch(","XMLHttpRequest","WebSocket","localStorage","sessionStorage","document.cookie","<form","<input","href=","<iframe","<object"):
        assert bad not in source
    assert '<nav aria-label="Menú">' in source and "buttonria-label" not in source
    buttons=re.findall(r'<button ([^>]+)>',source)
    assert len(buttons)==8 and all('type="button"' in b and re.search(r'data-target="(inicio|impuestos|finanzas|documentos|plan)"', b) for b in buttons)
    assert "location.href" not in source and "location.hash=" not in source
    assert "addEventListener('click',()=>route(b.dataset.target))" in source
    assert "MUESTRA · NO PAGABLE" in source and "no está operativa" in source

def test_reserved_demo_user_rejected_before_real_user_lookup():
    """Run the actual production login-submit branch as code with test doubles."""
    tree=ast.parse(Path("app.py").read_text())
    login=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=="login")
    submit=next(n for n in ast.walk(login) if isinstance(n,ast.If) and isinstance(n.test,ast.Call) and "login_button" in ast.unparse(n.test))
    # Extract exact real button body as a function; preserve actual early return.
    fn=ast.FunctionDef(name="run",args=ast.arguments(posonlyargs=[],args=[ast.arg(arg="username"),ast.arg(arg="password")],kwonlyargs=[],kw_defaults=[],defaults=[]),body=submit.body,decorator_list=[])
    compiled=compile(ast.fix_missing_locations(ast.Module(body=[fn],type_ignores=[])),"<real_login_submit>","exec")
    errors=[];lookups=[];auth=[];cookies=[];reruns=[]
    import time
    synthetic_real_password="different-private-hypothetical"
    # Only synthetic doubles: even if the simple alias belongs to an existing
    # real-like client, the public pair cannot enter, while another valid
    # credential must reach exactly the unchanged production lookup.
    records={mono.EXAMPLE_USERNAME:{"password":synthetic_real_password,"role":"cliente"},
             "ordinary-user":{"password":"ordinary-private-hypothetical","role":"cliente"}}
    def load_users():
        lookups.append(True)
        return records
    context={"st":SimpleNamespace(error=errors.append,session_state={},rerun=lambda:reruns.append(True)),
             "load_users":load_users,"_establecer_usuario_en_sesion":lambda username,user:auth.append(username),
             "mantener_sesion":False,"IDLE_LAST":"last","IDLE_EXPIRED":"expired","time":time,
             "_borrar_cookies_sesion":lambda:cookies.append("clear")}
    exec(compiled,context)
    assert mono.EXAMPLE_USERNAME=="monotributo" and mono.EXAMPLE_PASSWORD=="demo2027"
    assert not mono.example_matches(mono.RETIRED_USERNAME,mono.EXAMPLE_PASSWORD)
    assert not mono.example_matches(mono.EXAMPLE_USERNAME,"Visita-Mono-2027")
    for code in (mono.EXAMPLE_PASSWORD,"Visita-Mono-2027","any-other-value"):
        context["run"](mono.RETIRED_USERNAME,code)
        assert not lookups and "demostración" in errors[-1]
    for user,password in [(mono.EXAMPLE_USERNAME,mono.EXAMPLE_PASSWORD),
                          (" "+mono.EXAMPLE_USERNAME+" "," "+mono.EXAMPLE_PASSWORD+" ")]:
        context["run"](user,password)
        assert not lookups and not auth and "demostración" in errors[-1]
    context["run"](mono.EXAMPLE_USERNAME,synthetic_real_password)
    assert len(lookups)==1 and auth==[mono.EXAMPLE_USERNAME] and cookies==["clear"] and reruns==[True]
    context["run"]("ordinary-user","ordinary-private-hypothetical")
    assert len(lookups)==2 and auth==[mono.EXAMPLE_USERNAME,"ordinary-user"]
    context["run"]("ordinary-user","wrong-password")
    assert len(lookups)==3 and "incorrectos" in errors[-1]


def test_opaque_srcdoc_browser_navigation_without_url_or_requests():
    """Regression: anchors inside srcdoc used to navigate the parent's base URL."""
    import os
    import pytest
    pwapi=pytest.importorskip("playwright.sync_api")
    candidate=os.getenv("CHROME_EXECUTABLE","/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    with pwapi.sync_playwright() as pw:
        executable=candidate if Path(candidate).is_file() else pw.chromium.executable_path
        if not Path(executable).is_file():
            pytest.skip("Chromium de prueba no instalado.")
        with pw.chromium.launch(executable_path=executable,headless=True) as browser:
            for size in ({"width":1365,"height":960},{"width":390,"height":844}):
                context=browser.new_context(viewport=size,offline=True)
                page=context.new_page()
                requests=[];errors=[]
                page.on("request",lambda event: requests.append(event.url))
                page.on("pageerror",lambda event:errors.append(str(event)))
                page.set_content(mono.iframe_html(mono.SOURCE.read_text()))
                frame=page.frame_locator("iframe")
                assert page.locator("iframe").get_attribute("sandbox")=="allow-scripts"
                assert frame.locator("#inicio").is_visible()
                assert len(page.frames)==2
                child=page.frames[1]
                original_top=page.url
                # In Chromium OOPIF the Playwright Frame.url metadata may be
                # empty even when the live document is about:srcdoc. Verify the
                # actual document and opaque origin, not browser bookkeeping.
                proof=child.evaluate("""() => {
                    window.__monoTestDocument = document;
                    let parentDenied=false;
                    try { void parent.document; } catch (e) { parentDenied=e.name==='SecurityError'; }
                    return [document.URL, window.origin, parentDenied];
                }""")
                assert proof==["about:srcdoc","null",True]
                navigations=[]
                page.on("framenavigated",lambda event:navigations.append(event))
                for target,label in [("inicio","Inicio"),("impuestos","Impuestos"),("finanzas","Cash Flow"),("documentos","Documentación"),("plan","Plan de trabajo")]:
                    frame.get_by_role("navigation",name="Menú").locator(f'button[data-target="{target}"]').click()
                    assert frame.locator("#"+target).is_visible()
                    assert frame.locator("main section:visible").count()==1
                    assert len(page.frames)==2 and page.frames[1] is child and page.url==original_top
                    assert child.evaluate("""() => [document.URL,window.origin,window.__monoTestDocument===document]""")==["about:srcdoc","null",True]
                # Some engines publish the initial OOPIF Frame.url metadata
                # late. Any such event must identify the *same* opaque child;
                # the live same-document assertion excludes all navigation.
                assert all(event is child for event in navigations)
                assert not errors and not requests
                context.close()


def test_new_demo_grant_survives_monotonic_precision_boundary(monkeypatch):
    # Canonical issue timestamp lies just below a binary precision transition.
    # Subtracting two floats from different exponent bands is not exactly
    # invertible. The sample grant must stay valid without tolerating tampering.
    issued=math.nextafter(2**16,-math.inf)
    expires=issued+mono.SESSION_SECONDS
    assert expires-issued!=mono.SESSION_SECONDS
    grant=(mono.VERSION,issued,expires)
    assert mono.valid_grant(grant,issued)
    assert mono.valid_grant(grant,math.nextafter(expires,-math.inf))
    assert not mono.valid_grant(grant,expires)
    assert not mono.valid_grant((mono.VERSION,issued,math.nextafter(expires,math.inf)),issued)
    assert not mono.valid_grant((mono.VERSION,issued,math.nextafter(expires,-math.inf)),issued)
    for value in (math.inf,-math.inf,math.nan):
        assert not mono.valid_grant((mono.VERSION,value,expires),issued)
        assert not mono.valid_grant((mono.VERSION,issued,value),issued)
    assert not mono.valid_grant(grant,math.nextafter(issued,-math.inf))
    monkeypatch.setattr(mono,"time",SimpleNamespace(monotonic=lambda:issued))
    # Run genuine full isolation test at exact boundary, including fourteen
    # invalid sample attempts, grant, query changes, logout and expired grant.
    test_real_entrypoint_wipes_prod_state_rejects_all_non_sample_and_stays_isolated()
