"""Lot 5 : colonne d'icônes (») du panneau droit, menu ≡ des panneaux, bandeau de sélection pédagogique."""
from tests.test_ui_atelier_lot6 import atelier, make_plain, make_vector  # noqa: F401
from ui.atelier.hint import selection_line


def test_strip_mode_toggles_and_persists(qtbot, ctx):
    from ui.atelier.page import AtelierPage
    p = AtelierPage(ctx=ctx)
    qtbot.addWidget(p)
    p.show()
    seen = []
    p.panels.strip_changed.connect(seen.append)
    p.panels.collapse_btn.click()
    assert p.panels.strip_on and not p.panels.rail.isHidden() and p.panels.splitter.isHidden()
    assert ctx.settings.get("atelier_panel_strip") is True and seen == [True]
    p.panels.expand_btn.click()
    assert not p.panels.strip_on and not p.panels.splitter.isHidden() and ctx.settings.get("atelier_panel_strip") is False


def test_icon_opens_popup_and_close_restores(atelier):
    pn = atelier.panels
    pn.set_strip(True)
    sec = pn.inspector.sections["transform"]
    sec.set_open(False, animate=False)
    lay, idx = sec.parentWidget().layout(), sec.parentWidget().layout().indexOf(sec)
    pn.rail_btns["Transformation"].click()
    assert pn._popup is not None and sec.parentWidget() is pn._popup and sec.is_open
    pn._popup.hide()                                         # clic extérieur / Échap
    assert pn._popup is None and sec.parentWidget().layout() is lay and lay.indexOf(sec) == idx and not sec.is_open
    pn.rail_btns["Séquence"].click()
    assert pn.sequence.parentWidget() is pn._popup
    pn._popup.hide()
    assert pn.sequence.parentWidget() is pn.stack and pn.stack.indexOf(pn.sequence) == 1 and pn.stack.currentWidget() is pn.objects


def test_flyout_refreshes_collapsed_threads(atelier):
    pn = atelier.panels
    pn.inspector.sections["threads"].set_open(False, animate=False)
    atelier.doc.page.objects.append(make_plain(0xFF0000, "a"))
    atelier._reload()                                        # Fils replié : liste non recalculée
    pn.set_strip(True)
    pn.rail_btns["Fils"].click()
    assert pn.threads.list.count() == 1                      # le volet force l'ouverture et doit rafraîchir


def test_menu_actions_collapse_expand_reset(qtbot, ctx):
    from ui.atelier.page import AtelierPage
    p = AtelierPage(ctx=ctx)
    qtbot.addWidget(p)
    p.show()
    ins = p.panels.inspector
    ins.set_all_open(False)
    assert not any(s.is_open for s in ins.sections.values()) and ins.sections["points"].more.isVisibleTo(ins)
    assert not ins.sections["transform"].more.isVisibleTo(ins)
    ins.set_all_open(True)
    assert all(s.is_open for s in ins.sections.values())
    p.panels.set_strip(True)
    ins.set_all_open(False)
    p.panels.reset_panels()
    assert not p.panels.strip_on and all(s.is_open for s in ins.sections.values())
    assert ctx.settings.get("atelier_sections") == {} and ctx.settings.get("atelier_panel_strip") is False


def test_toast_texts_per_selection_count(atelier):
    p = atelier
    a, b = make_plain(0xFF0000, "a"), make_vector(0x00AA00)
    p.doc.page.objects += [a, b]
    p._reload()
    p.select([])
    assert p.hint.text.endswith(selection_line([])) and "La sélection désigne" in p.hint.text
    p.select([b])
    assert "Maj-clic ajoute" in p.hint.text and "Échap" not in p.hint.text
    p.select([a, b])
    assert p.hint.text.endswith("2 objets : les réglages s'appliquent à tous · Maj-clic retire · ⌘A tout sélectionner")


def test_dismiss_until_selection_changes_and_never(atelier, ctx=None):
    p = atelier
    a, b = make_plain(0xFF0000, "a"), make_vector(0x00AA00)
    p.doc.page.objects += [a, b]
    p._reload()
    h = p.hint
    p.select([a])
    assert "\n" in h.text
    h.close_btn.click()
    assert "\n" not in h.text and not h.close_btn.isVisibleTo(h)
    p.select([b])
    assert "\n" in h.text
    h.never_btn.click()
    assert p.prefs["hint_selection"] is False and "\n" not in h.text
    p.select([a, b])
    assert "\n" not in h.text
    p.set_pref("hints", False)
    p.set_pref("hints", True)                     # réactiver les instructions réaffiche la ligne de sélection
    assert p.prefs["hint_selection"] is True
