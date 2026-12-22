from datetime import datetime

import pytest

from am_hub_fiscal_card_schedule import demo_config, plan
from am_hub_fiscal_supervised_agenda import review_agenda
from am_hub_fiscal_supervised_intake import select_case


def test_agenda_classifies_exact_local_dates_and_never_creates_a_job():
    demo=demo_config()
    projection={k:demo[k] for k in ("clients","profiles","cards")}
    requested=demo["card_ids"][:2]
    projection["enrolled"]=[dict(client=demo["client_id"],profile=demo["profile_id"],
                                 cuit=demo["profiles"][0]["cuit"],card_ids=requested)]
    def map_test(profile,client,cuit,ids,*records,calendar):
        return plan(client,profile,ids,*records,calendar=calendar,_fixture=True)
    result=review_agenda(projection,at=datetime.fromisoformat("2026-12-22T01:00:00+00:00"),mapper=map_test)
    assert result["as_of_art"]=="2026-12-21"
    assert {r["card"] for r in result["planned"]}==set(requested)
    assert all(r["execution"]=="not_scheduled" and r["planned_run"] is None and
               r["portal"]=="not_consulted" and r["draft"]=="not_authorized" for r in result["planned"])
    approved=next(row for row in result["planned"] if row["tax"]=="IVA")
    selection=dict(client=demo["client_id"],profile=demo["profile_id"],cuit=demo["profiles"][0]["cuit"],
                   card=approved["card"],period=approved["period"],route=("IVA","NACIONAL"),
                   reference="123456789",sequence="original",fixture=True,
                   **{k:projection[k] for k in ("clients","profiles","cards")})
    assert select_case(**selection,reviewed_agenda_revision=approved["agenda_revision"]).agenda_revision==approved["agenda_revision"]
    with pytest.raises(ValueError,match="agenda"):
        select_case(**selection,reviewed_agenda_revision="0"*64)
    projection["enrolled"] *= 2
    with pytest.raises(ValueError):
        review_agenda(projection,at=datetime.fromisoformat("2026-12-22T01:00:00+00:00"),mapper=map_test)
