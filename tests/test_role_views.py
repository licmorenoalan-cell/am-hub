from am_hub_role_views import attention, team_accounting, visible_campaign


def test_attention_does_not_count_drafts_non_requests_or_received_items():
    fixtures = attention(
        [{"review_open": True}, {"review_open": False}],
        [{"request_text": "Logo", "owner": "Cliente", "received": False},
         {"request_text": "Foto", "owner": "Cliente", "received": True},
         {"request_text": "", "owner": "Cliente"},
         {"request_text": "Video", "owner": "Cliente", "state": "Finalizada"}],
        [{"solicitud": "Ejemplo", "estado": "Solicitado"},
         {"solicitud": "Ejemplo", "estado": "En revisión"}, {"solicitud": "", "estado": "Pendiente"}],
    )
    assert [len(group) for group in fixtures] == [1, 1, 1]


def test_campaign_visibility_and_explicit_team_capability():
    assert visible_campaign({"campania": "Una campaña", "estado": "Entregada"})
    assert not visible_campaign({"campania": "Una campaña", "estado": "Borrador"})
    assert not visible_campaign({"campania": "", "estado": "Activa"})
    assert team_accounting("lali")
    assert not team_accounting("lali", deny=" LALI ")
    assert not team_accounting("lali", allow="rubén")
    assert team_accounting("ruben", allow="rubén")
