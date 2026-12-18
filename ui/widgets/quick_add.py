"""Ajout rapide d'une bobine par code : un seul contrôle compact [Marque ▾│code│+] (bordure et arrondi communs)."""
from __future__ import annotations

import math

from PySide6.QtCore import QEasingCurve, QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtCore import QPointF
from PySide6.QtGui import QFont, QIcon, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QStyle, QStyleOptionComboBox, QStylePainter
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QLineEdit, QSizePolicy, QToolButton, QWidget

from core.i18n import tr
from ui import anim, style
from ui.theme import icons, tokens as tk

HEIGHT = 30
AMP = 4                     # amplitude max de la secousse (px) : marge latérale réservée de chaque côté
SHAKE_MS = 240
CODE_CHARS = 6              # largeur du champ : ~6 chiffres
ARROW_W = 20                # flèche du déroulant (cf. QSS)
STATE_MS = 700              # durée du liseré vert / rouge
CHECK_MS = 200              # tracé du ✓
CHECK_HOLD_MS = 800         # le ✓ reste affiché avant de redevenir « + »


class FitCombo(QComboBox):
    """Déroulant dont la largeur suit le libellé courant (recalculée au changement, au thème et à la police)."""
    fitted = Signal()

    def __init__(self, extra: int = 8 + 2 + ARROW_W + 4, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._extra = extra                  # marges + flèche (px) autour du texte
        self._fitting = False
        self._cap: int | None = None         # largeur maximale imposée (en-tête étroit) : le libellé est alors élidé
        self.currentIndexChanged.connect(lambda _i: self.fit())

    def set_cap(self, px: int | None) -> None:
        if px != self._cap:
            self._cap = px
            self.fit()

    def natural_width(self) -> int:
        """Largeur du libellé courant, sans plafond."""
        fm = self.fontMetrics()
        icon = 0 if self.currentIndex() < 0 or self.itemIcon(self.currentIndex()).isNull() else 22
        return fm.horizontalAdvance(self.currentText()) + self._extra + icon

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if e.type() in (QEvent.Type.StyleChange, QEvent.Type.FontChange) and not self._fitting:
            self.fit()

    def fit(self) -> None:
        self._fitting = True
        try:
            fm = self.fontMetrics()
            icon = 0 if self.currentIndex() < 0 or self.itemIcon(self.currentIndex()).isNull() else 22
            w = self.natural_width()
            if self._cap:
                w = min(w, self._cap)
            if w != self.width() or self.minimumWidth() != w:
                self.setFixedWidth(w)
            wide = max((fm.horizontalAdvance(self.itemText(i)) for i in range(self.count())), default=0)
            self.view().setMinimumWidth(wide + 40 + icon)
        finally:
            self._fitting = False
        self.fitted.emit()

    def showPopup(self) -> None:
        """Liste aussi large que son libellé le plus long (le combo fermé peut n'afficher que l'icône)."""
        fm = self.fontMetrics()
        w = max((fm.horizontalAdvance(self.itemText(i)) for i in range(self.count())), default=0) + 40 + 22
        self.view().setMinimumWidth(w)
        super().showPopup()
        box = self.view().window()                  # conteneur du popup : le QSS peut l'avoir laissé à la largeur du combo
        if box is not self.window() and box.width() < w:
            box.resize(w, box.height())


class IconCombo(FitCombo):
    """FitCombo qui, fermé, n'affiche que l'icône de l'élément courant ; la liste ouverte garde les libellés."""

    def natural_width(self) -> int:
        return self._extra + 16

    def paintEvent(self, _e) -> None:
        p = QStylePainter(self)
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        opt.currentText = ""
        p.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, opt)
        p.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, opt)


class PlusButton(QToolButton):
    """Bouton « + » ; après un ajout réussi il se change en ✓ (tracé animé, vert succès), puis redevient « + »."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("noFx", True)      # retour d'appui propre (✓) : pas de voile micro_fx
        self._p = 0.0                       # progression du tracé (0 : « + » normal)
        self._stroke = tk.qcolor(tk.JOUR.success)       # remplacé par set_tokens
        self._plus: QIcon | None = None

    def set_stroke(self, color: str) -> None:
        self._stroke = tk.qcolor(color)

    def set_progress(self, v: float) -> None:
        self._p = float(v)
        self.update()

    def show_check(self, on: bool) -> None:
        """Bascule l'aspect (icône « + » masquée pendant le ✓) ; le fond vert vient du QSS (`done`)."""
        if on and self._plus is None:
            self._plus = self.icon()
            self.setIcon(QIcon())
        elif not on and self._plus is not None:
            self.setIcon(self._plus)
            self._plus = None
        self.setProperty("done", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def set_plus_icon(self, icon: QIcon) -> None:
        if self._plus is not None:
            self._plus = icon
        else:
            self.setIcon(icon)

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        if self._p <= 0.0:
            return
        r = self.rect()
        c = QPointF(r.center()) + QPointF(0.5, 0.5)
        pts = [c + QPointF(-4.5, 0.5), c + QPointF(-1.5, 3.5), c + QPointF(4.5, -3.5)]
        l1, l2 = 4.2, 8.5
        run = max(0.0, min(1.0, self._p)) * (l1 + l2)
        path = QPainterPath(pts[0])
        if run <= l1:
            path.lineTo(pts[0] + (pts[1] - pts[0]) * (run / l1))
        else:
            path.lineTo(pts[1])
            path.lineTo(pts[1] + (pts[2] - pts[1]) * ((run - l1) / l2))
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(self._stroke, 2.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.drawPath(path)


class QuickAdd(QWidget):
    submitted = Signal()                # Entrée dans le champ ou clic sur « + »

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.frame = QFrame()
        self.frame.setObjectName("QuickAdd")
        self.frame.setFixedHeight(HEIGHT)
        self.brand = FitCombo()
        self.brand.setMaxVisibleItems(14)
        self.brand.setFixedHeight(HEIGHT - 2)
        style.name(self.brand, tr("Marque de l'ajout rapide"))
        sep = QFrame()
        sep.setProperty("role", "sep")
        sep.setFixedSize(1, HEIGHT - 12)
        self.code = QLineEdit()
        self.code.setPlaceholderText(tr("Code"))
        self.code.setFixedHeight(HEIGHT - 2)
        font = QFont(self.code.font())
        try:
            font.setFeature("tnum", 1)              # chiffres tabulaires (si la police les propose)
        except (TypeError, AttributeError):
            pass
        self.code.setFont(font)
        self.code.setFixedWidth(self.code.fontMetrics().horizontalAdvance("0" * CODE_CHARS) + 6)
        style.name(self.code, tr("Ajout rapide par code couleur"), tr("Entrée pour ajouter la couleur à vos bobines"))
        self.plus = PlusButton()
        self.plus.setFixedSize(QSize(HEIGHT - 6, HEIGHT - 6))
        self.plus.setFocusPolicy(Qt.FocusPolicy.TabFocus)         # atteignable au clavier ; un clic ne vole pas le focus
        self.plus.setCursor(Qt.CursorShape.PointingHandCursor)
        self.plus.setToolTip(tr("Ajouter cette couleur à mes bobines"))
        self.plus.setEnabled(False)
        style.name(self.plus, tr("Ajouter la couleur à mes bobines"))
        inner = QHBoxLayout(self.frame)
        inner.setContentsMargins(0, 0, 2, 0)
        inner.setSpacing(0)
        inner.addWidget(self.brand)
        inner.addWidget(sep, 0, Qt.AlignmentFlag.AlignVCenter)
        inner.addWidget(self.code)
        inner.addWidget(self.plus)
        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(AMP, 0, AMP, 0)
        self._lay.setSpacing(0)
        self._lay.addWidget(self.frame)
        self._shake = None
        self._check_anim = None
        self._hold = QTimer(self)
        self._hold.setSingleShot(True)
        self._hold.timeout.connect(self._end_check)
        self._state_gen = 0
        self.code.textChanged.connect(lambda t: self.plus.setEnabled(bool(t.strip())))
        self.code.returnPressed.connect(self._submit)
        self.plus.clicked.connect(self._submit)
        self.brand.currentIndexChanged.connect(lambda _i: self.fit_brand())
        for w in (self.code, self.brand):
            w.installEventFilter(self)
        self.fit_brand()

    # --- contenu -------------------------------------------------------------------------------------
    def set_brands(self, names: list[str], current: str | None) -> None:
        self.brand.blockSignals(True)
        self.brand.clear()
        for n in names:
            self.brand.addItem(n, n)
        self.brand.setCurrentIndex(max(0, self.brand.findData(current)))
        self.brand.blockSignals(False)
        self.fit_brand()

    def fit_brand(self) -> None:
        """Largeur du déroulant = libellé de la marque courante (la liste ouverte garde la largeur du plus long)."""
        self.brand.fit()

    def set_tokens(self, t) -> None:
        """« + » blanc sur fond accent quand actif (le QSS porte le fond), grisé quand le champ est vide."""
        ic = QIcon()
        ic.addPixmap(icons.pixmap("plus", t.selection_text, 14), QIcon.Mode.Normal)
        ic.addPixmap(icons.pixmap("plus", t.disabled, 14), QIcon.Mode.Disabled)
        self.plus.set_plus_icon(ic)
        self.plus.setIconSize(QSize(14, 14))
        self.plus.set_stroke(t.success)

    def _submit(self) -> None:
        if self.code.text().strip():
            self.submitted.emit()

    # --- retours visuels -----------------------------------------------------------------------------
    def eventFilter(self, obj, e) -> bool:
        if e.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            QTimer.singleShot(0, self._sync_focus)
        return False

    def _sync_focus(self) -> None:
        try:
            self._set_prop("focused", "true" if (self.code.hasFocus() or self.brand.hasFocus()) else "false")
        except RuntimeError:
            pass

    def _set_prop(self, name: str, value: str) -> None:
        try:
            same = self.frame.property(name) == value
        except RuntimeError:                  # minuteur échu après destruction du widget
            return
        if not same:
            self.frame.setProperty(name, value)
            self.frame.style().unpolish(self.frame)
            self.frame.style().polish(self.frame)

    def flash(self, state: str) -> None:
        """Liseré vert (« ok ») ou rouge (« error ») bref."""
        self._state_gen += 1
        gen = self._state_gen
        self._set_prop("state", state)
        QTimer.singleShot(STATE_MS, self, lambda: self._set_prop("state", "") if gen == self._state_gen else None)

    def shake(self) -> None:
        """« Non » : secousse horizontale amortie (~300 ms) ; sans animation, seul le liseré rouge signale l'erreur."""
        anim.stop(self._shake)
        self.flash("error")
        self._shake = anim.value(self, 0.0, 1.0, self._shake_tick, None, SHAKE_MS, QEasingCurve.Type.Linear)

    def _shake_tick(self, t: float) -> None:
        dx = 0 if t >= 1.0 else round(AMP * math.exp(-3.5 * t) * math.sin(2 * math.pi * 3 * t))
        self._lay.setContentsMargins(AMP + dx, 0, AMP - dx, 0)

    def success(self) -> None:
        """Code reconnu : liseré vert et « + » -> ✓ tracé (~250 ms), maintenu ~800 ms puis retour au « + »."""
        self.flash("ok")
        anim.stop(self._check_anim)
        self._hold.stop()
        self.plus.show_check(True)
        self._check_anim = anim.value(self, 0.0, 1.0, self.plus.set_progress, self._hold_check, CHECK_MS,
                                      QEasingCurve.Type.OutCubic)

    def _hold_check(self) -> None:
        self._hold.start(CHECK_HOLD_MS)

    def _end_check(self) -> None:
        self.plus.set_progress(0.0)
        self.plus.show_check(False)
