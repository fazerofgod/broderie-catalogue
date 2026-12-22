"""Micro-interactions globales, installées une fois sur QApplication (`install(app)`), sans toucher aux widgets.

- Listes déroulantes (QComboBox) : popup translucide aux coins arrondis qui se déroule sous le contrôle
  (le sens vers le bas vient de `AppStyle` / `combobox-popup: 0`), en fondu + glissement ~150 ms ; au-dessus du
  contrôle quand il manque de place, le glissement s'inverse.
- QMenu : fondu court à l'ouverture.
- Boutons (QPushButton / QToolButton) : voile qui s'estompe au survol (transition de fond) et s'assombrit à
  l'appui, via un petit enfant transparent aux clics. Tout est coupé si les animations le sont
  (`anim.enabled()`) : l'état final est alors appliqué directement.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRectF, Qt
from PySide6.QtGui import QPainter, QPalette
from PySide6.QtWidgets import QAbstractButton, QApplication, QComboBox, QMenu, QPushButton, QToolButton, QWidget

from ui.theme.tokens import RADIUS_S
from ui import anim
from ui.qt_safe import tolerant

HOVER_ALPHA, PRESS_ALPHA = 0.06, 0.14
RADIUS = RADIUS_S
POPUP_DY = 8
MENU_MS = 110
_HOVER_ROLES = {"", "control", "danger"}        # rôles dont le survol vient du voile (pas du QSS)
_PRESS_ROLES = _HOVER_ROLES | {"primary", "framed", "viewbtn"}
_CONTAINER = "QComboBoxPrivateContainer"


class _Veil(QWidget):
    """Calque translucide posé sur un bouton ; `hover` et `press` vont de 0 à 1."""

    def __init__(self, button: QAbstractButton) -> None:
        super().__init__(button)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setObjectName("ButtonVeil")
        self.hover = 0.0
        self.press = 0.0
        self._anims: dict[str, object] = {}
        self.setGeometry(button.rect())

    def to(self, key: str, end: float, ms: int) -> None:
        """Anime `hover` ou `press` vers `end` (valeur directe si les animations sont coupées)."""
        anim.stop(self._anims.pop(key, None))
        self._anims[key] = anim.value(self, getattr(self, key), end, lambda v, k=key: self._set(k, v), ms=ms)

    def _set(self, key: str, v: float) -> None:
        setattr(self, key, float(v))
        self.update()
        if not self.hover and not self.press:
            self.lower()

    def paintEvent(self, _e) -> None:                                   # noqa: N802
        a = HOVER_ALPHA * self.hover + PRESS_ALPHA * self.press
        if a <= 0:
            return
        c = self.palette().color(QPalette.ColorRole.WindowText)
        c.setAlphaF(min(1.0, a))
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), RADIUS, RADIUS)
        p.end()


def _role(b: QAbstractButton) -> str:
    return str(b.property("role") or "")


def _eligible(b: QWidget) -> bool:
    if not isinstance(b, (QPushButton, QToolButton)) or b.objectName().startswith("qt_"):
        return False
    # Jamais parentWidget()/parent() ici : appelé sur un bouton de QMessageBox en construction, PySide invalide
    # ensuite son objet Python (« C++ object already deleted » dans dialogs.question). Marque portée par le bouton.
    if b.property("noFx") or b.property("split") or _role(b) not in _PRESS_ROLES:
        return False
    return True


def _veil(b: QAbstractButton, create: bool) -> _Veil | None:
    v = b.findChild(_Veil, "ButtonVeil", Qt.FindChildOption.FindDirectChildrenOnly)
    if v is None and create:
        v = _Veil(b)
        v.show()
    return v


class MicroFx(QObject):
    def __init__(self, app: QApplication) -> None:
        super().__init__(app)

    @tolerant
    def eventFilter(self, obj, e) -> bool:                              # noqa: N802
        t = e.type()
        if t == QEvent.Type.Polish and isinstance(obj, QComboBox):
            self._prepare_combo(obj)
        elif t == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow():
            if isinstance(obj, QMenu):
                anim.popup_reveal(obj, 0, MENU_MS)
            elif obj.metaObject().className() == _CONTAINER:
                self._reveal_combo(obj)
        elif t in (QEvent.Type.Enter, QEvent.Type.Leave, QEvent.Type.MouseButtonPress,
                   QEvent.Type.MouseButtonRelease, QEvent.Type.Hide, QEvent.Type.EnabledChange,
                   QEvent.Type.Resize) and isinstance(obj, (QPushButton, QToolButton)):
            self._button(obj, t)
        return False

    # --- listes déroulantes ----------------------------------------------------------------------------
    @staticmethod
    def _prepare_combo(combo: QComboBox) -> None:
        if combo.property("_popupFx"):
            return
        combo.setProperty("_popupFx", True)
        view = combo.view()
        container = view.window()
        if container is combo.window():                                 # vue intégrée (combo éditable atypique)
            return
        container.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)      # coins arrondis de la vue
        view.viewport().setAutoFillBackground(False)

    @staticmethod
    def _reveal_combo(container: QWidget) -> None:
        combo = container.parentWidget()
        dy = POPUP_DY
        if isinstance(combo, QComboBox) and container.y() + container.height() <= combo.mapToGlobal(
                combo.rect().topLeft()).y() + 2:
            dy = -POPUP_DY                                              # ouvert au-dessus : glisse vers le haut
        anim.popup_reveal(container, dy, anim.POPUP)

    # --- boutons ---------------------------------------------------------------------------------------
    @staticmethod
    def _button(b: QAbstractButton, t) -> None:
        if not _eligible(b):
            return
        v = _veil(b, create=t in (QEvent.Type.Enter, QEvent.Type.MouseButtonPress) and b.isEnabled())
        if v is None:
            return
        if t == QEvent.Type.Resize:
            v.setGeometry(b.rect())
        elif t == QEvent.Type.Enter and b.isEnabled():
            v.setGeometry(b.rect())
            v.raise_()
            if _role(b) in _HOVER_ROLES:
                v.to("hover", 1.0, anim.FAST)
        elif t == QEvent.Type.MouseButtonPress and b.isEnabled():
            if not (isinstance(b, QToolButton) and b.menu() is not None):       # le menu avale le relâchement
                v.setGeometry(b.rect())
                v.raise_()
                v.to("press", 1.0, anim.QUICK)
        elif t == QEvent.Type.MouseButtonRelease:
            v.to("press", 0.0, anim.FAST)
        elif t == QEvent.Type.Leave:
            v.to("hover", 0.0, anim.FAST)
            v.to("press", 0.0, anim.FAST)
        elif t in (QEvent.Type.Hide, QEvent.Type.EnabledChange):
            if t == QEvent.Type.Hide or not b.isEnabled():
                v.to("hover", 0.0, 0)
                v.to("press", 0.0, 0)


_fx: MicroFx | None = None


def install(app: QApplication | None = None) -> MicroFx:
    """Installe les micro-interactions globales (idempotent)."""
    global _fx
    app = app or QApplication.instance()
    if _fx is None:
        _fx = MicroFx(app)
        app.installEventFilter(_fx)
    return _fx


def uninstall() -> None:
    global _fx
    if _fx is not None:
        QApplication.instance().removeEventFilter(_fx)
        _fx.deleteLater()
        _fx = None
