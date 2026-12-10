from datetime import date
from copy import deepcopy
from io import BytesIO
import pytest
from pypdf import PdfReader
from sqlalchemy import create_engine
from am_hub_editorial import Access, Editorial, META, report_snapshot, client_report
from am_hub_report_history import historical_summary
from am_hub_editorial_workspace_requests import report_sections, render_pdf


def rows():
    return [dict(id=str(i), canal='Instagram', estado='Publicado' if i<13 else 'Pendiente de aprobación',
                 fecha='2026-11-12', tema='Synthetic') for i in range(17)]


def snapshot(old=None,pieces=()):
    return report_snapshot('2026-11',list(pieces),{},rows() if old is None else old,[],[],[],[])


def test_history_is_visible_without_fabricating_publication():
    auto=snapshot();data=dict(auto=auto,manual=[],notes='')
    assert auto['calendar']==[]
    assert {r['state']:r['count'] for r in auto['historical_calendar']['rows']}=={'Publicado':13,'Pendiente de aprobación':4}
    assert any('Estado histórico Publicado: 13' in l for _,ls in report_sections(data) for l in ls)
    pdf=render_pdf('Synthetic','2026-11',data)
    text=' '.join(p.extract_text() for p in PdfReader(BytesIO(pdf)).pages)
    assert 'publicación real no verificada' in text and 'Publicado: 13' in text
    public=client_report(data)
    assert [r['state'] for r in public['auto']['historical_calendar']['rows']]==['Publicado']


def test_dedup_adopted_invalid_and_other_month():
    old=rows()+[rows()[0],dict(id='bad',fecha='2026-11-99'),dict(id='other',fecha='2026-12-01')]
    s=historical_summary(old,[{'legacy_id':'0'}],'2026-11')
    assert sum(r['count'] for r in s['rows'])==16 and s['undated']==1


def test_real_publication_date_keeps_priority():
    piece=dict(id='p',title='Synthetic',channel='Instagram',format='Placa',number=1,state='Publicado',
               scheduled='2026-11-10',published_at='2026-12-01',shared=True,legacy_id='0')
    auto=snapshot(pieces=[piece]);assert auto['calendar'][0]['publicado']==0
    auto=report_snapshot('2026-12',[piece],{},rows(),[],[],[],[])
    assert auto['calendar'][0]['publicado']==1


@pytest.mark.parametrize('actor',['admin-demo','equipo-demo'])
def test_report_entrypoint_selector_regenerate_preserves_edits_and_closed(tmp_path,actor):
    from streamlit.testing.v1 import AppTest
    e=create_engine('sqlite:///'+str(tmp_path/'test.sqlite'));META.create_all(e)
    repo=Editorial(e,Access(actor,'staff',('Synthetic',)),'Synthetic')
    repo.save_report('2026-11',0,'regenerate',auto=snapshot([]))
    repo.save_report('2026-11',1,'edit',notes='Manual preserved',manual=[])
    repo.save_report('2026-11',2,'close');repo.save_report('2026-11',3,'share',version=1)
    prior=deepcopy(repo.reports()[0][2]['closed'])
    repo.save_report('2026-11',4,'regenerate',auto=snapshot([]))
    repo.save_report('2026-11',5,'edit',notes='Draft preserved',manual=[])
    app=AppTest.from_string('''import streamlit as st
from datetime import date
from am_hub_editorial_workspace_requests import report_view
report_view(st.session_state.repo,lambda p:dict(legacy=st.session_state.rows,campaigns=[],milestones=[],recordings=[],previous=[]),date(2026,12,1),True,history_key='test')
''')
    app.session_state.repo=repo;app.session_state.rows=rows();app.run()
    app.selectbox[0].select(date(2026,11,1)).run()
    assert not app.exception
    next(b for b in app.button if b.label=='Regenerar datos automáticos').click().run()
    assert not app.exception
    rec=repo.reports()[0][2]
    assert rec['draft']['notes']=='Draft preserved' and rec['closed']==prior
    assert sum(r['count'] for r in rec['draft']['auto']['historical_calendar']['rows'])==17
    assert any('Publicado: 13' in m.value for m in app.markdown)
    app.selectbox[0].select(date(2026,12,1)).run();assert not app.exception
    assert repo.reports()[0][2]==rec
