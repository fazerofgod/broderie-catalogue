"""Atelier : gabarit à imprimer (PDF à taille réelle, croix de centrage, réparti sur plusieurs pages si besoin)."""
from core.atelier import document as D
from tests.test_atelier_density import dense
from tests.test_ui_atelier_lot4 import atelier  # noqa: F401  (fixture)
from ui.atelier import template_pdf as T

A4 = (190.0, 277.0)          # zone imprimable d'une page A4 aux marges de 10 mm


def test_small_design_fits_one_page_centered():
    cols, rows, x, y = T.tiles((-300, -200, 300, 200), A4)       # 60 × 40 mm
    assert (cols, rows) == (1, 1)
    assert x + A4[0] * 10 / 2 == 0 and y + (A4[1] - T.HEAD_MM) * 10 / 2 == 0     # centre du motif = centre de la zone


def test_large_design_spreads_over_pages():
    cols, rows, _x, _y = T.tiles((-2000, -1300, 2000, 1300), A4)  # 400 × 260 mm (grand cadre)
    assert (cols, rows) == (3, 2)


def test_export_template_writes_pdf(atelier, tmp_path, monkeypatch):  # noqa: F811
    atelier.doc.page.objects[:] = [D.StitchObject(dense(20), "d")]
    atelier._reload()
    out = tmp_path / "gabarit.pdf"
    monkeypatch.setattr("ui.atelier.page.QFileDialog.getSaveFileName", lambda *a: (str(out), "PDF (*.pdf)"))
    assert atelier.export_template()
    data = out.read_bytes()
    assert data.startswith(b"%PDF") and len(data) > 1000


def test_empty_page_reports_nothing_to_export(atelier, tmp_path):  # noqa: F811
    atelier.doc.page.objects[:] = []
    assert T.write_template(str(tmp_path / "x.pdf"), atelier.doc) == "Rien à exporter : aucun point."
    assert not (tmp_path / "x.pdf").exists()
