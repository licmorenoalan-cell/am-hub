from datetime import date

from am_hub_editorial_period import legacy_calendar_rows, month_options, tracking_filter, weeks_in_month


def test_month_weeks_stop_at_month_boundaries():
    periods = weeks_in_month(date(2026, 12, 1))
    assert periods[:2] == [(date(2026, 12, 1), date(2026, 12, 6)), (date(2026, 12, 7), date(2026, 12, 13))]
    assert periods[-1] == (date(2026, 12, 28), date(2026, 12, 31))
    assert weeks_in_month(date(2027, 1, 1))[0] == (date(2027, 1, 1), date(2027, 1, 3))
    months = month_options(date(2026, 12, 6), [date(2023, 1, 5)])
    assert date(2023, 1, 1) in months and len(months) == 26


def test_legacy_keeps_existing_review_rules():
    old = [{"id": 1, "estado": " Aprobado "}, {"id": 2, "estado": "En diseño"},
           {"id": 3, "estado": "Publicado"}]
    assert legacy_calendar_rows(old, [{"legacy_id": "3"}], staff=False) == old[:1]
    assert legacy_calendar_rows(old, [{"legacy_id": "3"}], staff=True) == old[:2]


def test_tracking_filters_keep_undated_and_distinguish_pending_input():
    rows = [dict(state="En curso", due="", owner="Cliente", request_text="Logo", received=False),
            dict(state="En curso", due="2026-12-07", owner="Cliente", request_text="Foto", received=True),
            dict(state="Finalizada", due="2026-12-07", owner="Ninguna", request_text="", received=False),
            dict(state="En curso", due="2026-12-15", owner="Cliente", request_text="Video", received=False)]
    args = date(2026, 12, 7), date(2026, 12, 13)
    assert tracking_filter(rows, "Todas", *args) == rows[:3]
    assert tracking_filter(rows, "Abiertas", *args) == rows[:2]
    assert tracking_filter(rows, "Esperan insumo", *args) == rows[:1]
