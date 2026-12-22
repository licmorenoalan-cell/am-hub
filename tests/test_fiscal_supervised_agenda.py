from datetime import datetime

import pytest

from am_hub_fiscal_card_schedule import demo_config, plan
from am_hub_fiscal_supervised_agenda import review_agenda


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
    projection["enrolled"] *= 2
    with pytest.raises(ValueError):
        review_agenda(projection,at=datetime.fromisoformat("2026-12-22T01:00:00+00:00"),mapper=map_test)
