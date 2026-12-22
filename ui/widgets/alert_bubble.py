"""Bulle d'alertes d'une vignette : petit cadre flottant (fenêtre de type ToolTip) riche et INTERACTIF.

Contrairement à QToolTip, elle reste ouverte tant que la souris est sur l'icône ou sur la bulle ; elle se ferme
`CLOSE_DELAY_MS` après la sortie. Le lien « Convertir en EXP » émet `convert_requested([id d'unité])`."""
from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from core.alerts import ACTION_CONVERT, ACTION_FIX, Alert
from core.i18n import tr
from ui.theme.tokens import RADIUS_M
from ui import style
from ui.theme import icons, tokens as tk

CLOSE_DELAY_MS = 250
BUBBLE_W = 320
RADIUS = RADIUS_M
GAP = 2                       # écart entre l'icône et la bulle (couvert par le délai de fermeture)
LINK_CONVERT = "convert"
LINK_FIX = "fix"


_enabled = True                           # Réglages › Interface : « Bulle d'alertes des motifs »


def set_enabled(on: bool) -> None:
    global _enabled
    _enabled = bool(on)


def follow(settings) -> None:
    set_enabled(not settings.get("hide_alert_bubble"))


class AlertBubble(QFrame):
    convert_requested = Signal(list)          # ids d'unités
    fix_requested = Signal(int)               # id d'unité : « Corriger… » (hors cadre)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("AlertBubble")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)     # coins arrondis (paintEvent)
        self.setFixedWidth(BUBBLE_W)
        self.tokens: tk.Tokens = tk.JOUR
        self.unit_id: int | None = None
        self.alerts: tuple[Alert, ...] = ()
        self.links: list[QLabel] = []         # liens « Convertir en EXP » de la bulle (un par alerte actionnable)
        self.rows: list[QWidget] = []
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(12, 10, 12, 10)
        self._lay.setSpacing(8)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(CLOSE_DELAY_MS)
        self._timer.timeout.connect(self.close_now)
        style.name(self, tr("Alertes du motif"))

    # --- contenu ------------------------------------------------------------------------------------------------
    def set_content(self, unit_id: int, alerts: tuple[Alert, ...], t: tk.Tokens | None = None) -> None:
        self.unit_id, self.alerts = unit_id, tuple(alerts)
        if t is not None:
            self.tokens = t
        while self._lay.count():
            it = self._lay.takeAt(0)
            if it.widget() is not None:
                it.widget().deleteLater()
        self.links, self.rows = [], []
        for a in self.alerts:
            row = self._row(a)
            self._lay.addWidget(row)
            row.show()                               # parent déjà visible : un enfant ajouté reste caché sinon
        self._fit()

    def _fit(self) -> None:
        """Hauteur exacte pour la largeur fixe (étiquettes à retour à la ligne : adjustSize() ne la connaît pas)."""
        self._lay.invalidate()
        h = self._lay.totalHeightForWidth(BUBBLE_W)
        self.setFixedHeight(h if h > 0 else self._lay.sizeHint().height())

    def paintEvent(self, _e) -> None:
        t = self.tokens
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(tk.qcolor(t.right_b))
        p.setPen(QPen(tk.qcolor(t.control_border), 1))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), RADIUS, RADIUS)

    def _row(self, a: Alert) -> QWidget:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        head = QHBoxLayout()
        head.setSpacing(6)
        ico = QLabel()
        ico.setPixmap(icons.pixmap("alert", self.tokens.warning, 16))
        ico.setFixedSize(16, 16)
        title = QLabel(a.title)
        title.setProperty("role", "strong")
        title.setWordWrap(True)
        head.addWidget(ico, 0, Qt.AlignmentFlag.AlignTop)
        head.addWidget(title, 1)
        lay.addLayout(head)
        desc = QLabel(a.description)
        desc.setProperty("role", "secondary")
        desc.setWordWrap(True)
        lay.addWidget(desc)
        if a.action in (ACTION_CONVERT, ACTION_FIX):
            link = QLabel(f'<a href="{LINK_CONVERT if a.action == ACTION_CONVERT else LINK_FIX}">{a.solution}</a>')
            link.setTextFormat(Qt.TextFormat.RichText)
            link.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse
                                         | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
            link.setCursor(Qt.CursorShape.PointingHandCursor)
            link.linkActivated.connect(self._link)
            style.name(link, a.solution)
            self.links.append(link)
            sol: QWidget = link
        else:
            sol = QLabel(tr("Solution : {solution}", solution=a.solution))
            sol.setWordWrap(True)
        sol.setProperty("role", "small")
        lay.addWidget(sol)
        self.rows.append(box)
        return box

    def texts(self) -> list[str]:
        """Tous les textes affichés (tests, accessibilité)."""
        return [lb.text() for r in self.rows for lb in r.findChildren(QLabel) if lb.text()]

    def _link(self, href: str) -> None:
        if href == LINK_CONVERT and self.unit_id is not None:
            ident = self.unit_id
            self.close_now()
            self.convert_requested.emit([ident])
        elif href == LINK_FIX and self.unit_id is not None:
            ident = self.unit_id
            self.close_now()
            self.fix_requested.emit(ident)

    # --- affichage ----------------------------------------------------------------------------------------------
    def show_for(self, unit_id: int, alerts: tuple[Alert, ...], anchor: QRect, t: tk.Tokens | None = None) -> None:
        """Ouvre la bulle sous l'icône (anchor : rectangle de l'icône en coordonnées écran), ou au-dessus."""
        if not _enabled:
            self.close_now()
            return
        self.cancel_close()
        if not (self.isVisible() and self.unit_id == unit_id and self.alerts == tuple(alerts)):
            self.set_content(unit_id, alerts, t)
        self._fit()
        scr = QGuiApplication.screenAt(anchor.center()) or QGuiApplication.primaryScreen()
        area = scr.availableGeometry() if scr else QRect(0, 0, 4000, 3000)
        x = max(area.left(), min(anchor.left(), area.right() - self.width()))
        y = anchor.bottom() + GAP
        if y + self.height() > area.bottom():
            y = max(area.top(), anchor.top() - self.height() - GAP)
        self.move(x, y)
        self.show()
        self.raise_()

    def schedule_close(self) -> None:
        if self.isVisible():
            self._timer.start()

    def cancel_close(self) -> None:
        self._timer.stop()

    def close_now(self) -> None:
        self._timer.stop()
        self.hide()

    def enterEvent(self, e) -> None:
        self.cancel_close()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self.schedule_close()
        super().leaveEvent(e)
