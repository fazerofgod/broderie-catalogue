"""Barre d'état de la page Atelier, sur une seule ligne : lecture, bascules d'affichage, message, statistiques, calcul, zoom, unité, problèmes."""
from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, QSize, Qt, QTimer
from PySide6.QtWidgets import QButtonGroup, QComboBox, QFrame, QHBoxLayout, QLabel, QSizePolicy, QToolButton, QWidget

from core import i18n
from core.design_check import estimate_seconds
from core.i18n import tr
from ui import style
from ui.atelier.problems import ProblemsButton
from ui.atelier.scene import SCALE_MAX, SCALE_MIN
from ui.atelier.timeline import clock
from ui.atelier.toolbar import TIP_DELAY_MS

ZOOM_PCTS = (25, 50, 100, 200, 400, 800)    # 100 % = taille réelle à l'écran
VIEW_SEGMENTS = (("shapes", "Formes"), ("thread", "Fil"), ("lines", "Lignes de points"))     # (affichage, libellé)
UNITS = ("mm", "cm")
MSG_MIN = 60                                # largeur minimale laissée au message avant de masquer d'autres éléments
MARGIN = 8


def px_per_mm(widget=None) -> float:
    """Pixels logiques par millimètre de l'écran (correct sous macOS, contrairement à logicalDpi) ; 96 ppp si l'écran ne dit rien."""
    scr = widget.screen() if widget is not None else None
    phys = scr.physicalSize().width() if scr is not None else 0
    return scr.geometry().width() / phys if phys > 0 else 96 / 25.4


def pct_from_scale(scale: float, ppm: float) -> float:
    return scale * 10 / ppm * 100           # échelle interne : 1,0 = 1 px pour 0,1 mm = 10 px/mm


def scale_from_pct(pct: float, ppm: float) -> float:
    return pct / 100 * ppm / 10


def fmt_zoom(pct: float) -> str:
    txt = f"{pct:.0f} %" if pct >= 10 else f"{pct:.1f} %"
    return txt.replace(".", ",") if i18n.language() == "fr" else txt


class ElidedLabel(QLabel):
    """Prend la largeur restante et coupe par « … » ; le texte complet reste en infobulle."""

    def __init__(self) -> None:
        super().__init__()
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def text(self) -> str:
        return self._full

    def setText(self, text: str) -> None:
        self._full = text
        self.setToolTip(text)
        self._elide()

    def _elide(self) -> None:
        super().setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, max(self.width(), 0)))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._elide()


class ViewSwitch(QFrame):
    """Commutateur exclusif Formes | Fil | Lignes de points (rôles QSS « viewswitch » / « viewbtn » du nuancier) : n'agit que sur l'affichage.
    Tab le focalise ; flèches gauche/droite changent de segment."""

    def __init__(self, page) -> None:
        super().__init__()
        self.page = page
        self.setProperty("role", "viewswitch")
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        style.name(self, tr("Affichage"), tr("Affichage de la broderie : formes, fil réaliste ou lignes de points (⌘Y pour changer)"))
        row = QHBoxLayout(self)
        row.setContentsMargins(1, 1, 1, 1)
        row.setSpacing(2)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, QToolButton] = {}
        for mode, label in VIEW_SEGMENTS:
            b = QToolButton()
            b.setText(tr(label))
            b.setCheckable(True)
            b.setProperty("role", "viewbtn")
            b.setProperty("seglabel", True)                 # marge horizontale : le segment suit la largeur de son texte
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            b.setProperty("tooltip_delay_ms", TIP_DELAY_MS)
            b.setToolTip(tr(label))
            style.name(b, tr(label))
            b.clicked.connect(lambda _c=False, m=mode: page.set_view_mode(m))
            self.group.addButton(b)
            row.addWidget(b)
            self.buttons[mode] = b
        self.sync()

    def sync(self) -> None:
        with QSignalBlocker(self.group):
            self.buttons[self.page.prefs["view_mode"]].setChecked(True)

    def keyPressEvent(self, e) -> None:
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(e.key())
        if step is None:
            return super().keyPressEvent(e)
        modes = [m for m, _ in VIEW_SEGMENTS]
        i = modes.index(self.page.prefs["view_mode"]) + step
        if 0 <= i < len(modes):
            self.page.set_view_mode(modes[i])


class StatusBar(QWidget):
    def __init__(self, page) -> None:
        super().__init__()
        self.page = page
        self._m: dict | None = None
        self._dims = (0.0, 0.0)
        self._count = 0
        self._busy = False
        self._fitting = False
        self._min_w = 0
        self.setProperty("role", "atelier-bar")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)     # une seule ligne, jamais plus haute
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        row = QHBoxLayout(self)
        row.setContentsMargins(MARGIN, 2, MARGIN, 2)
        row.setSpacing(10)
        self.timeline = page.timeline
        self.timeline.width_changed.connect(self._fit)
        row.addWidget(self.timeline)
        self.view_mode = ViewSwitch(page)
        row.addWidget(self.view_mode)
        self.msg, self.stats, self.busy = ElidedLabel(), QLabel(), QLabel()
        row.addWidget(self.msg, 1)
        row.addWidget(self.stats)
        row.addWidget(self.busy)
        for lb in (self.msg, self.stats, self.busy):
            lb.setProperty("role", "secondary")
        self.zoom = QComboBox()
        self.zoom.setEditable(True)
        self.zoom.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.zoom.setFixedWidth(84)
        self.fit_text = tr("Ajuster")
        self.zoom.addItems([self.fit_text, *(fmt_zoom(z) for z in ZOOM_PCTS)])
        self.zoom.textActivated.connect(self._zoom_text)
        self.zoom.lineEdit().returnPressed.connect(lambda: self._zoom_text(self.zoom.currentText()))     # saisie hors liste
        style.name(self.zoom, tr("Zoom"), tr("Zoom : choisissez une valeur ou saisissez-la (100 % = taille réelle)"))
        style.name(self.zoom.lineEdit(), tr("Zoom"))
        self.unit = QComboBox()
        self.unit.addItems(UNITS)
        style.name(self.unit, tr("Unité"), tr("Unité des dimensions et des règles"))
        self.unit.setCurrentText(page.unit)
        self.unit.textActivated.connect(page.set_unit)
        row.addWidget(self.zoom)
        row.addWidget(self.unit)
        self.problems = ProblemsButton(page)
        row.addWidget(self.problems)
        self._prob_timer = QTimer(self)                 # regroupe les rafraîchissements : un par rafale de modifications
        self._prob_timer.setSingleShot(True)
        self._prob_timer.setInterval(0)
        self._prob_timer.timeout.connect(self.problems.refresh)
        self._render()

    # --- données ------------------------------------------------------------------------------------
    def set_count(self, n: int) -> None:
        self._count = n
        self._fit()

    def set_dims(self, w_mm: float, h_mm: float) -> None:
        self._dims = (w_mm, h_mm)
        self._fit()

    def set_metrics(self, m: dict | None) -> None:
        self._m = m
        self._fit()

    def set_zoom(self, s: float) -> None:
        self.zoom.setEditText(self.zoom_label(s))

    def zoom_label(self, s: float) -> str:
        return fmt_zoom(pct_from_scale(s, px_per_mm(self)))

    def sync_unit(self) -> None:
        with QSignalBlocker(self.unit):
            self.unit.setCurrentText(self.page.unit)
        self._fit()

    def sync_view_mode(self) -> None:
        self.view_mode.sync()

    def say(self, text: str) -> None:
        self.msg.setText(text)                          # pas d'effacement automatique : le message reste jusqu'au suivant

    def set_busy(self, on: bool) -> None:
        self._busy = on
        self._fit()

    def set_tokens(self, t) -> None:
        self.problems.set_tokens(t)

    def refresh_problems(self, now: bool = False) -> None:
        self.problems.refresh() if now else self._prob_timer.start()

    # --- affichage ----------------------------------------------------------------------------------
    def _parts(self) -> list[str]:
        """Statistiques, de la plus importante à la moins importante (on retire par la fin quand la place manque)."""
        w, h = self._dims
        k, u = (10, "cm") if self.page.unit == "cm" else (1, "mm")
        parts = [f"{w / k:.1f} × {h / k:.1f} {u}"]
        m = self._m
        if m:
            parts += [tr("{n} couleurs", n=m["colors"]), tr("{n} coupes", n=m["trims"]),
                      "~" + clock(estimate_seconds(m["stitches"], m["trims"], m["color_changes"]))]
        return parts

    def _render(self, n_parts: int = 4, compact_busy: bool = False) -> None:
        parts = self._parts()
        self.stats.setText(" · ".join(parts[:n_parts]))
        self.stats.setVisible(n_parts > 0)
        self.stats.setToolTip(" · ".join(parts + [tr("{n} points", n=self._count)]))
        self.busy.setText("" if not self._busy else "⟳" if compact_busy else tr("Calcul…"))
        self.busy.setToolTip(tr("Calcul…") if self._busy else "")
        self.busy.setVisible(self._busy)

    def _fit(self) -> None:
        """Retire des éléments par priorité (statistiques par la fin, texte du calcul, zoom, unité, vitesse) : jamais de retour à la ligne."""
        if self._fitting:
            return
        self._fitting = True
        try:
            tl, sp = self.timeline, self.timeline.speed
            for w in (self.zoom, self.unit, sp):
                w.setVisible(True)
            tl.layout().invalidate()
            self.layout().invalidate()
            self.setFixedHeight(self.layout().sizeHint().height())     # hauteur du tout visible : ne bouge pas quand un élément se masque
            tl_full = tl.sizeHint().width()
            tl_slim = tl_full - sp.sizeHint().width() - tl.layout().spacing()
            always = self.view_mode.sizeHint().width() + self.problems.sizeHint().width()
            states = [(n, False, True, True, True) for n in (4, 3, 2, 1)] + [
                (1, True, True, True, True), (1, True, False, True, True), (1, True, False, False, True),
                (1, True, False, False, False), (0, True, False, False, False)]
            sp_w = self.layout().spacing()
            self._min_w = 2 * MARGIN + tl_slim - (tl.slider.sizeHint().width() - tl.slider.minimumWidth()) + always + MSG_MIN + sp_w * 3
            avail = self.width() - 2 * MARGIN
            for n, compact, z, u, s in states:
                self._render(n, compact)
                items = [tl_full if s else tl_slim, always, MSG_MIN]
                items += [self.stats.sizeHint().width()] * (n > 0) + [self.busy.sizeHint().width()] * self._busy
                items += [self.zoom.width()] * z + [self.unit.sizeHint().width()] * u
                count = len(items) + 1                  # « always » regroupe le commutateur et les problèmes
                need = sum(items) + self.layout().spacing() * (count - 1)
                if need <= avail:
                    break
            self.zoom.setVisible(z)
            self.unit.setVisible(u)
            sp.setVisible(s)
            give = min(max(need - avail, 0), tl.slider.sizeHint().width() - tl.slider.minimumWidth())     # tout masqué : la frise rétrécit
            tl.setMaximumWidth((tl_full if s else tl_slim) - give)      # sinon elle ne grossit pas : le message prend le reste
            self.layout().invalidate()
            self.layout().activate()                            # mise en page immédiate : pas d'image intermédiaire trop large
        finally:
            self._fitting = False

    def minimumSizeHint(self) -> QSize:
        # seuls les éléments toujours visibles comptent : sinon la fenêtre ne pourrait plus rétrécir et rien ne serait masqué
        return QSize(self._min_w, super().minimumSizeHint().height())

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._fit()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._fit()

    def _zoom_text(self, text: str) -> None:
        text = text.strip()
        if text.lower() == self.fit_text.lower():
            return self.page.fit()
        try:
            pct = float(text.lower().replace("%", "").replace(",", ".").strip())
        except ValueError:
            return self.set_zoom(self.page.view.scale_px)       # saisie illisible : valeur réelle restaurée
        self.page.view.set_scale(min(max(scale_from_pct(pct, px_per_mm(self)), SCALE_MIN), SCALE_MAX))
