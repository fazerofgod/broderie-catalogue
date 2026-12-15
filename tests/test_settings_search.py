"""Réglages › Recherche : sites d'Explorer (activer, ajouter, retirer, rétablir)."""
from PySide6.QtCore import Qt

from core import explore
from ui.settings import SettingsDialog


def test_sites_page(qtbot, ctx):
    d = SettingsDialog(ctx)
    qtbot.addWidget(d)
    page = d.pages["search"]
    w = page.sites
    assert w.sites.count() == len(explore.SOURCES)
    w.sites.item(0).setCheckState(Qt.CheckState.Unchecked)
    assert ctx.settings.get(explore.KEY_SITES)[0]["enabled"] is False
    w.name.setText("Mon site")
    w.url.setText("http://x.test/?q={q}")                    # refusé : pas https
    w.add_btn.click()
    assert w.sites.count() == len(explore.SOURCES)
    w.url.setText("https://x.test/?q={q}")
    w.add_btn.click()
    assert w.sites.count() == len(explore.SOURCES) + 1
    w.sites.setCurrentRow(0)
    assert not w.remove_btn.isEnabled()
    w.sites.setCurrentRow(w.sites.count() - 1)
    assert w.remove_btn.isEnabled()
    w.remove_btn.click()
    assert w.sites.count() == len(explore.SOURCES) and len(ctx.settings.get(explore.KEY_SITES)) == len(explore.SOURCES)
    assert page.reset_to_defaults(confirm=False)
    assert w.sites.item(0).checkState() == Qt.CheckState.Checked


def _page(qtbot, ctx):
    d = SettingsDialog(ctx)
    qtbot.addWidget(d)
    d.show()
    qtbot.waitExposed(d)
    d.show_section("search", animate=False)
    w = d.pages["search"].sites
    qtbot.waitUntil(w.sites.isVisible)
    return d, w


def test_checkbox_real_click_persists(qtbot, ctx):
    from PySide6.QtWidgets import QStyle, QStyleOptionViewItem
    _d, w = _page(qtbot, ctx)
    lv = w.sites
    opt = QStyleOptionViewItem()
    opt.initFrom(lv)
    opt.rect = lv.visualItemRect(lv.item(1))
    opt.features |= QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
    pos = lv.style().subElementRect(QStyle.SubElement.SE_ItemViewItemCheckIndicator, opt, lv).center()
    qtbot.mouseClick(lv.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    assert lv.item(1).checkState() == Qt.CheckState.Unchecked
    saved = ctx.settings.get(explore.KEY_SITES)
    assert saved[1]["enabled"] is False
    res, _err = explore.search("", sites=saved)
    assert saved[1]["id"] not in {r.source for r in res}


def test_indicator_is_themed(qapp):
    from ui.theme import apply, tokens
    assert "QListView::indicator:checked" in apply.build_qss(tokens.NUIT)    # sinon la case reste un carré noir illisible


def test_insert_variable_at_cursor(qtbot, ctx):
    _d, w = _page(qtbot, ctx)
    w.url.setText("https://x.test/?q=&l=fr")
    w.url.setCursorPosition(len("https://x.test/?q="))
    w.var_btn.click()
    assert w.url.text() == "https://x.test/?q={q}&l=fr"
    assert w.url.cursorPosition() == len("https://x.test/?q={q}")


def test_edit_custom_site_in_place(qtbot, ctx):
    _d, w = _page(qtbot, ctx)
    w.name.setText("Mon site")
    w.url.setText("https://x.test/?q={q}")
    w.add_btn.click()
    last = w.sites.count() - 1
    w.sites.item(last).setCheckState(Qt.CheckState.Unchecked)
    sid = w.sites.item(last).data(Qt.ItemDataRole.UserRole)[0]
    w.sites.setCurrentRow(last)
    w.edit_btn.click()
    assert (w.name.text(), w.url.text()) == ("Mon site", "https://x.test/?q={q}")
    w.url.setText("http://x.test/{q}")                       # refusé : l'édition reste ouverte
    w.add_btn.click()
    assert ctx.settings.get(explore.KEY_SITES)[-1]["url"] == "https://x.test/?q={q}"
    w.name.setText("Renommé")
    w.url.setText("https://y.test/?s={q}")
    w.add_btn.click()
    assert w.sites.count() == len(explore.SOURCES) + 1
    assert ctx.settings.get(explore.KEY_SITES)[-1] == {"id": sid, "name": "Renommé", "url": "https://y.test/?s={q}",
                                                       "enabled": False}
    assert not w.cancel_btn.isVisible() and w.name.text() == ""


def test_builtin_not_editable_and_label(qtbot, ctx):
    d, w = _page(qtbot, ctx)
    w.sites.setCurrentRow(0)
    assert not w.edit_btn.isEnabled() and w.edit_btn.toolTip()
    from PySide6.QtWidgets import QLabel
    assert "Sites d'exploration de Ressources" in {lb.text() for lb in d.pages["search"].findChildren(QLabel)}
