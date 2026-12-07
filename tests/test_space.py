import importlib.util
from pathlib import Path

import pytest
from test_cli import HTML, FakeSegmenter

# La démo se charge sans Gradio : seule `build()` en a besoin.
_spec = importlib.util.spec_from_file_location("space_app", Path(__file__).parent.parent / "space" / "app.py")
app = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(app)


def test_la_demo_montre_les_messages_et_le_dernier_corps():
    view, body = app.analyse(HTML, None, FakeSegmenter())

    assert body == "La facture est partie ce matin."
    assert view.count('class="seg-message"') == 2
    assert "Dernier message" in view and "Message cité n° 1" in view
    assert view.count("<tr") == 9


def test_la_demo_echappe_le_html_de_l_email():
    view, _ = app.analyse("Bonjour,\n<script>alert(1)</script>", None, FakeSegmenter())

    assert "<script>" not in view
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in view


def test_la_demo_lit_un_eml(tmp_path):
    path = tmp_path / "message.eml"
    path.write_bytes(b"Subject: Test\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nBonjour,\r\nMerci.\r\nCordialement,\r\nPaul\r\n")

    _, body = app.analyse("", str(path), FakeSegmenter())

    assert body == "Merci."


def test_un_email_vide_ne_charge_pas_le_modele():
    assert app.analyse("", None) == ("<p>Aucune ligne à découper.</p>", "")


def test_l_exemple_est_fictif():
    assert ".example" in app.EXAMPLE and "05 36 49" in app.EXAMPLE


def test_la_page_se_construit_si_gradio_est_installe():
    pytest.importorskip("gradio")
    assert app.build() is not None
