"""En-tête contextuel (« Bobines », texture partagée, ajout depuis une collection vide)."""
from ui.main_window import PAGE_EMPTY, PAGE_FOLDERS, PAGE_LIST, PAGE_SPOOLS
from ui.widgets.nuancier.drawer import KEY_TEXTURE


def test_drawer_only_on_couleurs_page(dwin):
    from ui.state import SCOPE_ALL, SCOPE_SPOOLS
    d = dwin.nuancier
    assert not hasattr(dwin.filter_bar, "spools_btn")
    for page in (PAGE_EMPTY, PAGE_LIST, PAGE_FOLDERS):
        dwin.center.setCurrentIndex(page)
        assert not d.tab.isVisible() and not d.isVisible(), page
    dwin.show_spools()
    assert dwin.center.currentIndex() == PAGE_SPOOLS and d.tab.isVisible() and not d.is_open
    d.set_open(True)
    assert d.is_open and d.isVisible()
    dwin.state.set_scope(SCOPE_ALL)                                   # quitter « Couleurs » : tiroir et barre masqués
    assert not d.is_open and not d.isVisible() and not d.tab.isVisible()
    d.set_open(True)                                                  # sans effet hors de la page
    assert not d.is_open and not d.isVisible()
    dwin.state.set_scope(SCOPE_SPOOLS)
    assert d.tab.isVisible() and not d.is_open


def test_open_nuancier_redirects_to_couleurs_page(dwin):
    dwin.center.setCurrentIndex(PAGE_LIST)
    dwin.open_nuancier()
    assert dwin.center.currentIndex() == PAGE_SPOOLS and dwin.nuancier.is_open


def test_add_buttons_open_drawer_not_dialog(dwin, monkeypatch):
    from core import spools
    from ui.widgets import spool_manager as sm_mod
    monkeypatch.setattr(sm_mod, "SpoolEditDialog", lambda *a, **k: (_ for _ in ()).throw(AssertionError("popin")))
    sm = dwin.spool_manager
    assert not hasattr(sm, "add_spool")
    dwin.center.setCurrentIndex(PAGE_SPOOLS)
    assert len(sm.store) == 0 and sm.stack.currentWidget() is sm.empty
    sm.empty_add.click()
    assert dwin.nuancier.is_open
    dwin.nuancier.set_open(False)
    spools.get_store().add(rgb="#ff0000", brand="Madeira", ref="1000")
    sm.refresh()
    sm.add_btn.click()
    assert dwin.nuancier.is_open
    dwin.nuancier.set_open(False)
    sm.list.clearSelection()
    assert [a.text() for a in sm.build_menu().actions()] == ["Ajouter une bobine…"]
    sm.build_menu().actions()[0].trigger()
    assert dwin.nuancier.is_open


def test_texture_toggle_is_shared_with_drawer(dwin, ctx):
    sm = dwin.spool_manager
    assert sm.texture_btn.isChecked() and sm.delegate.textured
    sm.texture_btn.click()
    assert ctx.settings.get(KEY_TEXTURE) is False and not sm.delegate.textured
    ctx.settings.set(KEY_TEXTURE, True)              # le volet écrit le même réglage (sans signal) : relu à l'affichage
    sm.hide()
    sm.show()
    assert sm.texture_btn.isChecked() and sm.delegate.textured


def test_card_paint_with_texture_overlay(dwin, qtbot):
    from core import spools
    spools.get_store().add(rgb="#00ff00", brand="Madeira", ref="1000")
    dwin.center.setCurrentIndex(PAGE_SPOOLS)
    sm = dwin.spool_manager
    sm.refresh()
    sm.texture_btn.setChecked(True)
    sm.resize(900, 500)
    sm.show()
    qtbot.waitExposed(sm)
    assert sm.list.count() == 1
    assert not sm.grab().isNull()
    sm.texture_btn.setChecked(False)
    assert not sm.grab().isNull()
