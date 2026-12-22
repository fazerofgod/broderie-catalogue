"""Popins : les dialogues ouverts depuis la fenêtre principale s'affichent DANS la fenêtre (voile + carte centrée).

`install(window)` enregistre l'hôte ; `embed(dlg)` (fin de `__init__` d'un dialogue) re-parente le dialogue dans une
couche qui couvre l'hôte. Sans hôte (tests, assistants de démarrage) `embed` ne fait rien : le dialogue reste une
fenêtre. `QDialog.exec()` fonctionne tel quel (boucle locale, `done()` masque le dialogue)."""
from __future__ import annotations

import weakref

import shiboken6
from PySide6.QtCore import QEvent, QObject, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QPainter, QPalette
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QPushButton, QToolButton, QWidget

from core.i18n import tr
from ui.theme.tokens import RADIUS_L
from ui import anim
from ui.qt_safe import tolerant
from ui.theme import tokens as tk

RADIUS = RADIUS_L
MARGIN = 32                    # marge totale retirée à la taille de l'hôte pour borner la carte
CLOSE_SIZE, CLOSE_INSET, PAD = 24, 10, 20
SHADOW_STEPS, SHADOW_DY = 12, 8

_host = None                   # weakref vers la fenêtre principale
_open: list[_Layer] = []       # couches visibles, la plus haute en dernier


def _alive(w) -> bool:
    return w is not None and shiboken6.isValid(w)


def _top_dialog() -> QDialog | None:
    _open[:] = [l for l in _open if _alive(l) and _alive(l.dlg)]   # dialogue détruit encore visible : purgé
    return _open[-1].dlg if _open else None


def raise_layers() -> None:
    """Remet les popins ouvertes au premier plan (après un raise_() d'un autre enfant de la fenêtre)."""
    for layer in list(_open):
        if _alive(layer):
            layer.raise_()


def active() -> QDialog | None:
    """Popin ouverte au premier plan (None si aucune)."""
    return _top_dialog()


class _ShortcutGuard(QObject):
    """Pendant qu'une popin est ouverte, seuls les raccourcis du dialogue actif se déclenchent.
    shortcut: les actions de la barre de menus native macOS passent hors de ce filtre, à traiter si une action
    de menu devient dangereuse sous une popin (la désactiver à l'ouverture)."""

    @tolerant
    def eventFilter(self, obj, ev):
        if ev.type() != QEvent.Type.Shortcut:      # filtre global : écarter vite les milliers d'autres événements
            return False
        top = _top_dialog()
        if top is None:
            return False
        owners = obj.associatedObjects() if isinstance(obj, QAction) else [obj.parent()]
        return not any(isinstance(o, QWidget) and (o is top or top.isAncestorOf(o)) for o in owners)


_guard = _ShortcutGuard()


def install(window: QWidget) -> None:
    """À appeler par la fenêtre principale : elle devient l'hôte des popins."""
    global _host
    _host = weakref.ref(window)
    QApplication.instance().installEventFilter(_guard)


def embed(dlg: QDialog, *, dismiss_outside: bool = True, close_button: bool = True) -> None:
    host = _host() if _host else None
    # hôte non affiché (tests, fenêtre cachée) : le dialogue reste une fenêtre (QTest/Qt exigent un windowHandle)
    if not _alive(host) or not host.isVisible() or host.windowHandle() is None or dlg.property("popin"):
        return
    w = dlg.parentWidget()
    while w is not None and w is not host:
        w = w.parentWidget()
    if w is None:
        return
    _Layer(host, dlg, dismiss_outside, close_button)


class _Layer(QWidget):
    def __init__(self, host: QWidget, dlg: QDialog, dismiss_outside: bool, close_button: bool) -> None:
        super().__init__(host)
        self.host, self.dlg, self._outside = host, dlg, dismiss_outside
        self._prev_focus = None
        self.setGeometry(host.rect())
        self.hide()
        dlg.setParent(self, Qt.WindowType.SubWindow)       # pas Widget : SubWindow garde Tab dans la popin
        dlg.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        dlg.setProperty("popin", True)
        self._padded = False
        self._auto = not dlg.testAttribute(Qt.WidgetAttribute.WA_Resized)   # taille non imposée (resize) : la hauteur suit le contenu
        self._refit_pending = False
        self._k = 1.0                  # opacité du voile et de l'ombre (animée avec la carte à l'ouverture)
        self.close_btn = None
        if close_button and not isinstance(dlg, QMessageBox):   # alerte (style macOS) : Annuler / Échap / voile
            b = self.close_btn = QToolButton(dlg)
            b.setText("×")
            b.setProperty("role", "popinclose")
            b.setAccessibleName(tr("Fermer"))
            b.setToolTip(tr("Fermer"))
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setFixedSize(CLOSE_SIZE, CLOSE_SIZE)
            b.clicked.connect(self._dismiss)
        host.installEventFilter(self)
        dlg.installEventFilter(self)
        dlg.destroyed.connect(self.deleteLater)

    # --- fermeture ---------------------------------------------------------------------------------
    def _dismiss(self) -> None:
        d = self.dlg                                      # jamais pendant un envoi, une mise à jour de clé, un job
        if not any(getattr(d, flag, False) for flag in ("_sending", "running", "_busy")):
            d.reject()

    def mousePressEvent(self, e) -> None:
        if self._outside and not self.dlg.geometry().contains(e.position().toPoint()):
            self._dismiss()
        e.accept()

    def mouseReleaseEvent(self, e) -> None:
        e.accept()

    mouseDoubleClickEvent = mouseReleaseEvent

    def wheelEvent(self, e) -> None:
        e.accept()

    # --- géométrie ---------------------------------------------------------------------------------
    def _place(self, resize: bool) -> None:
        d = self.dlg
        if resize:
            size = d.size().expandedTo(d.minimumSizeHint()) if d.testAttribute(Qt.WidgetAttribute.WA_Resized) \
                else d.sizeHint()
            d.resize(size.boundedTo(self.host.size() - QSize(MARGIN, MARGIN)))
        d.move((self.width() - d.width()) // 2, (self.height() - d.height()) // 2)
        if self.close_btn:
            self.close_btn.move(d.width() - CLOSE_SIZE - CLOSE_INSET, CLOSE_INSET)
            self.close_btn.raise_()
        self.update()

    def _refit(self) -> None:
        """Hauteur = contenu, plafonnée à celle de l'hôte (seules les zones défilantes du contenu défilent au-delà)."""
        self._refit_pending = False
        d = self.dlg
        if not _alive(d) or not d.isVisible():
            return
        w = d.width()
        h = d.layout().totalHeightForWidth(w) if d.layout() is not None and d.layout().hasHeightForWidth() else d.sizeHint().height()
        h = min(max(h, d.minimumSizeHint().height()), self.host.height() - MARGIN)
        if abs(h - d.height()) > 2:                      # seuil : pas d'oscillation d'un pixel
            d.resize(w, h)                               # l'événement Resize recentre la carte (_place)

    def eventFilter(self, obj, ev) -> bool:
        t = ev.type()
        if obj is self.host:
            if t == QEvent.Type.Resize and self.isVisible():    # couche cachée : recalée à la prochaine ouverture
                self.setGeometry(self.host.rect())
                self._place(True)
            return False
        if t == QEvent.Type.ShowToParent:                   # dlg.show()/exec() : la couche doit apparaître
            self._prev_focus = QApplication.focusWidget()
            self.setGeometry(self.host.rect())
            self.show()
            self.raise_()
            if self not in _open:
                _open.append(self)
        elif t == QEvent.Type.Show:
            self._pad()
            self._place(True)
            if self._auto:
                self._refit()
            self._focus()
            QTimer.singleShot(0, self._focus)            # certains dialogues ne prennent pas le focus en plein Show
            # voile + ombre suivent le fondu de la carte (même durée, même courbe) : jamais d'ombre sans carte
            self._k = 0.0                                # QVariantAnimation n'émet pas sa valeur de départ
            anim.value(self, 0.0, 1.0, self._set_k, ms=anim.NORMAL)
            anim.fade_in(self.dlg)
        elif t == QEvent.Type.Resize:
            self._place(False)
        elif t == QEvent.Type.LayoutRequest and self._auto and not self._refit_pending and self.dlg.isVisible():
            self._refit_pending = True                   # contenu modifié après l'ouverture : un seul recalcul par tour de boucle
            QTimer.singleShot(0, self._refit)
        elif t == QEvent.Type.HideToParent:
            self.hide()
            if self in _open:
                _open.remove(self)
            if _alive(self._prev_focus):
                self._prev_focus.setFocus()
            self._prev_focus = None
        return False

    def _pad(self) -> None:
        """Marges intérieures aérées (≥ 20 px), une seule fois ; le layout peut n'exister qu'à la première
        ouverture (QInputDialog)."""
        lay = self.dlg.layout()
        if self._padded or lay is None or isinstance(self.dlg, QMessageBox):
            return
        self._padded = True
        m = lay.contentsMargins()
        right = CLOSE_SIZE + CLOSE_INSET + 4 if self.close_btn is not None else PAD   # le × ne couvre jamais le contenu
        lay.setContentsMargins(max(m.left(), PAD), max(m.top(), PAD), max(m.right(), right), max(m.bottom(), PAD))

    def _focus(self) -> None:
        """Le dialogue n'est plus une fenêtre : QDialog ne sait plus quoi focaliser, on le fait ici."""
        d = self.dlg
        if not _alive(d) or not d.isVisible() or (QApplication.focusWidget() is not None and d.isAncestorOf(QApplication.focusWidget())):
            return
        btn = next((b for b in d.findChildren(QPushButton) if b.isDefault() and b.isEnabled() and b.isVisibleTo(d)), None)
        fw = d.focusWidget()
        target = (fw if fw is not None and fw.isVisibleTo(d) else None) or btn or next(
            (c for c in d.findChildren(QWidget) if c.focusPolicy() != Qt.FocusPolicy.NoFocus
             and c.isEnabled() and c.isVisibleTo(d)), d)
        target.setFocus(Qt.FocusReason.PopupFocusReason)

    # --- peinture : voile + ombre de la carte ---------------------------------------------------------
    def _set_k(self, v) -> None:
        self._k = float(v)
        self.update()

    def paintEvent(self, _e) -> None:
        t = tk.NUIT if self.palette().color(QPalette.ColorRole.Window).lightnessF() < 0.5 else tk.JOUR
        k = self._k
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), tk.alpha(t.scrim, (0.55 if t.dark else 0.32) * k))
        card = QRectF(self.dlg.geometry())
        p.setPen(Qt.PenStyle.NoPen)
        a = (0.035 if t.dark else 0.02) * k
        for k in range(1, SHADOW_STEPS + 1):
            g = 2.0 * k
            p.setBrush(tk.alpha(t.shadow, a))
            p.drawRoundedRect(card.adjusted(-g, -g, g, g).translated(0, SHADOW_DY), RADIUS + g, RADIUS + g)
        p.end()
