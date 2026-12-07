from am_hub_service_summary import service_summary_html


def test_service_summary_uses_only_shared_fields_and_groups_channels():
    rows = [
        dict(channel="Instagram", label="Feed", target=3, mode="Fija", window="Semanal"),
        dict(channel="Instagram", label="Reels", target=4, mode="Condicional",
             window="Mensual", note="Sujeto a material"),
        dict(channel="Mailing", label="Circulares", target=4, mode="Hasta", window="Mensual"),
    ]
    html = service_summary_html("<script>", {"goals": rows, "internal": "Privado", "included": "Párrafo"})
    assert '<th scope="rowgroup" rowspan="2"><span>Instagram' in html
    assert "Hasta <strong>4</strong> por mes" in html
    assert "* Instagram: Sujeto a material" in html
    assert "&lt;script&gt;" in html and "<script>" not in html
    assert "Privado" not in html and "Párrafo" not in html
    assert "Todavía no hay cantidades contratadas compartidas." in service_summary_html("", None)
