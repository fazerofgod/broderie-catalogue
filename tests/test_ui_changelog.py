from PySide6.QtWidgets import QLabel, QWidget

from ui.settings import SettingsDialog
from ui.widgets.settings.changelog import ChangelogPage


def _page(qtbot):
    p = ChangelogPage()
    qtbot.addWidget(p)
    p.show()
    return p


def visible(p):
    return [r for r in p.rows if r.isVisibleTo(p)]


def test_page_builds_and_lists_entries(qtbot):
    p = _page(qtbot)
    assert len(p.rows) >= 15 and len(visible(p)) == len(p.rows)
    assert not p.status.isVisibleTo(p)


def test_filters_hide_entries(qtbot):
    p = _page(qtbot)
    n = len(p.rows)
    p.type_box.setCurrentIndex(p.type_box.findData("Correction"))
    assert 0 < len(visible(p)) < n and all(r.entry.type == "Correction" for r in visible(p))
    p.type_box.setCurrentIndex(0)
    p.component_box.setCurrentIndex(p.component_box.findData("Clé"))
    assert all(r.entry.component == "Clé" for r in visible(p)) and visible(p)
    p.component_box.setCurrentIndex(0)
    p.text.setText("watchdog")
    assert 0 < len(visible(p)) < n
    p.text.setText("zzzintrouvablezzz")
    assert visible(p) == [] and p.status.isVisibleTo(p)


def test_expand_shows_problem_and_solution(qtbot):
    p = _page(qtbot)
    r = p.rows[0]
    assert not r.detail.isVisibleTo(p)
    r.toggle.click()
    assert r.detail.isVisibleTo(p)
    texts = [lab.text() for lab in r.detail.findChildren(QLabel)]
    assert "Problème" in texts and "Solution" in texts and "Changement" in texts


def test_settings_search_and_notes_link(qtbot, ctx):
    d = SettingsDialog(ctx)
    qtbot.addWidget(d)
    d.show()
    assert "changelog" in d.pages and list(d.pages)[-2:] == ["changelog", "about"]
    d.search.setText("changelog")
    assert not d._items["changelog"].isHidden()
    d.search.setText("notes de version")
    assert not d._items["changelog"].isHidden()
    d.search.clear()
    d.show_section("about")
    d.pages["about"].notes_btn.click()
    assert d.current == "changelog"


def test_no_horizontal_overflow_at_default_size(qtbot, ctx):
    d = SettingsDialog(ctx)
    qtbot.addWidget(d)
    d.resize(760, 640)
    d.show()
    d.show_section("changelog")
    p = d.pages["changelog"]
    row = next(r for r in p.rows if max(len(lb.text()) for lb in r.detail.findChildren(QLabel)) > 150)
    row.toggle.click()                                       # une entrée au texte long, quelle que soit la tête du journal
    qtbot.wait(50)
    vw = p.scroll.viewport().width()
    over = [w for w in p.scroll.widget().findChildren(QWidget) if w.isVisibleTo(p) and w.geometry().right() > vw]
    assert over == []
    lab = max(row.detail.findChildren(QLabel), key=lambda lb: len(lb.text()))
    assert lab.height() > lab.fontMetrics().lineSpacing() * 1.5          # texte replié sur plusieurs lignes
