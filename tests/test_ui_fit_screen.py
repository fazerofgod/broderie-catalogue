"""Double-clic dans le vide de l'en-tête : ajuste la fenêtre à la zone utile de l'écran, puis restaure."""
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication


def _dbl(widget, pos: QPoint) -> None:
    g = widget.mapToGlobal(pos)
    ev = QMouseEvent(QEvent.Type.MouseButtonDblClick, QPointF(pos), QPointF(g), Qt.MouseButton.LeftButton,
                     Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, ev)


def test_toggle_fit_screen_ajuste_puis_restaure(dwin, qtbot):
    w = dwin
    w.showNormal()
    w.setGeometry(150, 150, 1000, 700)
    before = w.geometry()
    w.toggle_fit_screen()
    area = w.screen().availableGeometry()
    assert w.geometry() != before and w.geometry().topLeft().x() >= area.left()
    w.toggle_fit_screen()
    assert w.geometry() == before


def test_double_clic_dans_le_vide_de_l_entete(dwin, qtbot, monkeypatch):
    calls = []
    monkeypatch.setattr(dwin, "toggle_fit_screen", lambda: calls.append(1))
    bar = dwin.filter_bar
    blank = next(QPoint(x, bar.height() // 2) for x in range(bar.width() - 1, 0, -4) if dwin._header_blank(bar, QPoint(x, bar.height() // 2)))
    _dbl(bar, blank)
    assert calls == [1]


def test_double_clic_sur_un_controle_ignore(dwin, qtbot):
    from PySide6.QtWidgets import QAbstractButton, QLineEdit
    bar = dwin.filter_bar
    ctrl = next(c for c in bar.findChildren(QAbstractButton) + bar.findChildren(QLineEdit) if c.isVisible())
    assert not dwin._header_blank(bar, ctrl.mapTo(bar, ctrl.rect().center()))


def test_zone_de_la_barre_de_titre_native():
    from ui.mac_titlebar import in_titlebar
    buttons = [(8, 700, 14, 14), (28, 700, 14, 14), (48, 700, 14, 14)]      # Fermer, Réduire, Plein écran
    assert in_titlebar(400, 705, 690, buttons)                               # titre / vide
    assert not in_titlebar(15, 707, 690, buttons)                            # sur Fermer
    assert not in_titlebar(400, 500, 690, buttons)                           # zone de contenu (Qt)


def test_installation_sans_fenetre_native_sans_erreur(dwin):
    from ui import mac_titlebar
    token = mac_titlebar.install(dwin, lambda: None)                        # offscreen : None ; Cocoa : un moniteur
    mac_titlebar.remove(token)


def test_ajustement_anime_puis_retour(dwin, qtbot):
    from ui import anim
    w = dwin
    w.showNormal()
    w.setGeometry(150, 150, 1000, 700)
    before = w.geometry()
    anim.set_enabled(True)
    try:
        w.toggle_fit_screen()
        assert w._fit_anim is not None                       # mouvement, pas un saut
        qtbot.waitUntil(lambda: w._fit_anim is None, timeout=2000)
        w.toggle_fit_screen()
        qtbot.waitUntil(lambda: w._fit_anim is None, timeout=2000)
        assert w.geometry() == before
    finally:
        anim.set_enabled(None)
