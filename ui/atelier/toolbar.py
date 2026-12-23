"""Barre d'outils verticale de l'Atelier (à gauche du canevas) : outils groupés, ajustement, points et pastille de fil.

`tool_specs()` est LA table des outils ZigZag (disponibles ou non) : groupe, raccourci, consigne (`hint`, affichée au
bas de la page) et badge de curseur. Seuls les outils `available` sont affichés.
"""
from __future__ import annotations

from typing import NamedTuple

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QButtonGroup, QFrame, QLabel, QMenu, QToolButton, QVBoxLayout, QWidget

from core.i18n import tr
from ui import style
from ui.theme import icons, tokens as tk
from ui.atelier.sections import ThreadsSection, fmt_count
from ui.widgets import tooltip

LETTERING = "lettering"             # action (pas un outil exclusif) : ouvre la fenêtre de lettrage
TIP_DELAY_MS = 2000                 # délai des infobulles de la barre (le délai système est trop court pour des icônes)
HOLD_MS = 300                       # appui maintenu sur un groupe : ouvre le menu


class Spec(NamedTuple):
    name: str
    icon: str
    label: str
    key: str                        # « V », « Shift+R » ; vide : pas de raccourci
    group: str
    hint: str
    cursor: str                     # « arrow », « hand », ou badge : « + - = ^ x o » (« » : icône seule)
    available: bool


def tool_specs() -> list[Spec]:
    """Appelé à l'exécution pour que tr() suive la langue."""
    shape = tr("Faites glisser pour tracer · Option : depuis le centre · Maj : carré, cercle, vertical ou à 45° · "
               "flèches pendant le glissement : côtés ou branches · cliquez pour saisir une taille")
    rows = [
        ("select", "tool-select", tr("Sélection"), "V", "select",
         tr("Cliquez ou faites glisser pour sélectionner · Maj ajoute ou retire · glissez pour déplacer"), "arrow", 1),
        ("nodes", "tool-nodes", tr("Sélection directe"), "A", "direct",
         tr("Cliquez un point pour le modifier · Maj ajoute à la sélection de points"), "", 1),
        ("lasso", "tool-nodes", tr("Lasso"), "Q", "direct",
         tr("Entourez des points ou des objets pour les sélectionner · Maj ajoute · Option retire"), "x", 0),
        ("hand", "tool-hand", tr("Main"), "H", "hand",
         tr("Faites glisser pour déplacer la vue · Espace avec n'importe quel outil"), "hand", 1),
        ("pen", "edit", tr("Plume"), "P", "pen", tr("Cliquez des points pour tracer une ligne · double-clic pour terminer"), "x", 0),
        ("curvature", "edit", tr("Courbure"), "Shift+`", "pen",
         tr("Cliquez des points : la courbe passe par eux · Option-clic pour un angle"), "^", 0),
        ("satin-column", "edit", tr("Colonne satin"), "Shift+P", "pen",
         tr("Cliquez sur un bord de la colonne, puis sur l'autre : chaque paire est un point en travers"), "=", 0),
        ("anchor-add", "plus", tr("Ajout d'ancre"), "+", "pen",
         tr("Cliquez sur le contour d'un tracé pour ajouter un point · Option supprime des points à la place"), "+", 0),
        ("anchor-del", "minus", tr("Suppression d'ancre"), "-", "pen",
         tr("Cliquez sur un point pour le supprimer · Option ajoute des points à la place"), "-", 0),
        ("anchor", "tool-nodes", tr("Point d'ancrage"), "Shift+C", "pen",
         tr("Cliquez sur une forme pour modifier ses points"), "^", 0),
        ("brush", "edit", tr("Pinceau"), "B", "brush",
         tr("Peignez une ligne : elle est lissée et brodée en satin (ou en point droit) · terminez là où vous avez commencé "
            "pour la fermer · Option pour une ligne droite (Maj : par pas de 45°)"), "o", 0),
        ("pencil", "edit", tr("Crayon"), "", "brush",
         tr("Dessinez une forme à main levée : elle est lissée et remplie, et fermée si vous ne la fermez pas · "
            "Option pour une ligne droite"), "x", 0),
        ("blob", "edit", tr("Forme de tache"), "Shift+B", "brush",
         tr("Peignez une forme remplie : elle se joint aux remplissages du même fil qu'elle touche · "
            "[ et ] règlent la taille du pinceau"), "o", 0),
        ("smooth", "edit", tr("Arrondi"), "", "brush",
         tr("Faites glisser le long d'un tracé sélectionné pour le lisser : moins de points, des courbes plus douces · "
            "recommencez pour lisser davantage"), "o", 0),
        ("path-eraser", "edit", tr("Gomme de tracé"), "", "brush",
         tr("Faites glisser sur un tracé sélectionné pour en effacer cette partie"), "o", 0),
        ("join", "edit", tr("Joindre"), "", "brush",
         tr("Frottez entre deux extrémités ouvertes pour les joindre (tracés sélectionnés, ou n'importe lesquels) · "
            "les deux extrémités d'un même tracé ouvert le ferment"), "=", 0),
        ("rect", "tool-rect", tr("Rectangle"), "M", "shapes", shape, "x", 1),
        ("ellipse", "tool-ellipse", tr("Ellipse"), "L", "shapes", shape, "x", 1),
        ("polygon", "tool-polygon", tr("Polygone"), "", "shapes", shape, "x", 1),
        ("star", "tool-star", tr("Étoile"), "", "shapes", shape, "x", 1),
        ("line", "tool-line", tr("Ligne"), "\\", "shapes", shape, "x", 1),
        ("shape-builder", "tool-select", tr("Concepteur de formes"), "Shift+M", "shape-edit",
         tr("Sélectionnez d'abord des formes qui se chevauchent (V), puis faites glisser sur leurs parties ici"), "+", 0),
        ("eraser", "tool-select", tr("Gomme"), "Shift+E", "shape-edit",
         tr("Faites glisser sur ce qu'il faut effacer · Option pour un rectangle (Maj : un carré) · [ et ] changent la taille"),
         "o", 0),
        ("scissors", "tool-select", tr("Ciseaux"), "", "shape-edit",
         tr("Cliquez sur une ligne pour la couper en deux, ou sur le contour d'une forme pour l'ouvrir à cet endroit"), "x", 0),
        ("cutter", "tool-select", tr("Cutter"), "K", "shape-edit",
         tr("Tracez une coupe en travers d'une forme remplie · Option pour une coupe droite (Maj : par pas de 45°)"), "x", 0),
        ("rotate", "tool-rotate", tr("Rotation"), "Shift+R", "rotate",
         tr("Faites glisser pour pivoter · cliquez pour placer le pivot · Option au relâchement : copie pivotée"), "", 1),
        ("fill-angle", "tool-rotate", tr("Angle de remplissage"), "G", "fill-angle",
         tr("Sélectionnez un objet Remplissage, puis faites glisser pour définir le sens de ses points"), "x", 0),
        ("pipette", "pipette", tr("Pipette"), "E", "pick",
         tr("Cliquez sur un objet pour donner à la sélection son fil et ses réglages de point · Option-clic pour lui donner "
            "ceux de la sélection · Maj-clic pour le fil seul"), "x", 1),
        ("bucket", "bucket", tr("Pot de peinture"), "", "pick",
         tr("Cliquez dans une zone fermée par des formes pour la remplir : une nouvelle forme, au fil de la sélection "
            "ou au dernier fil"), "x", 1),
        ("measure", "tool-measure", tr("Mesure"), "I", "pick",
         tr("Faites glisser pour mesurer · Maj : par pas de 45°"), "x", 1),
        (LETTERING, "tool-text", tr("Texte"), "T", "text", tr("Cliquez pour ajouter un lettrage"), "", 1),
        ("text-path", "tool-text", tr("Texte curviligne"), "", "text", tr("Cliquez sur un tracé pour y écrire du texte"), "", 0),
        ("zoom", "zoom-in", tr("Zoom"), "Z", "zoom", tr("Cliquez pour agrandir · Option pour réduire"), "+", 1),
    ]
    return [Spec(*r[:-1], bool(r[-1])) for r in rows]


def hint_for(tool: str) -> str:
    return next((s.hint for s in tool_specs() if s.name == tool), "")


def tip_text(s: Spec) -> str:
    return f"{s.label} ({s.key})" if s.key else s.label


class GroupButton(QToolButton):
    """Bouton d'un groupe d'outils : sa face est l'outil courant ; triangle et menu si le groupe a plusieurs outils."""
    picked = Signal(str)

    def __init__(self, specs: list[Spec]) -> None:
        super().__init__()
        self.specs, self.face, self.t, self._menu, self._held = specs, specs[0], None, None, False
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.setFixedSize(40, 40)
        self.setAutoRaise(True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setProperty("tooltip_delay_ms", TIP_DELAY_MS)
        self._timer = QTimer(self, singleShot=True, interval=HOLD_MS)
        self._timer.timeout.connect(self._open_menu)
        self.set_face(self.face.name)

    @property
    def multi(self) -> bool:
        return len(self.specs) > 1

    def set_face(self, name: str) -> None:
        self.face = next(s for s in self.specs if s.name == name)
        self.setToolTip(tip_text(self.face))
        style.name(self, self.face.label, self.face.hint)
        if self.t is not None:
            self.setIcon(icons.icon(self.face.icon, self.t, 24))

    def set_tokens(self, t: tk.Tokens) -> None:
        self.t = t
        self.set_face(self.face.name)

    def _open_menu(self) -> None:
        if not self.multi:
            return
        self._held = True
        self._menu = QMenu(self)
        self._menu.aboutToShow.connect(tooltip.hide_text)
        for s in self.specs:
            act = self._menu.addAction(tr("Outil {n}", n=s.label) + (f" ({s.key})" if s.key else ""))
            act.triggered.connect(lambda _c=False, n=s.name: self.picked.emit(n))
        self._menu.popup(self.mapToGlobal(self.rect().bottomLeft()))

    def contextMenuEvent(self, e) -> None:                              # noqa: N802
        self._open_menu()
        e.accept()

    def mousePressEvent(self, e) -> None:                               # noqa: N802
        self._held = False
        if e.button() == Qt.MouseButton.LeftButton and self.multi:
            self._timer.start()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e) -> None:                             # noqa: N802
        self._timer.stop()
        if self._held:                                                  # le menu s'est ouvert : pas de clic
            self.setDown(False)
            return
        super().mouseReleaseEvent(e)

    def paintEvent(self, e) -> None:                                    # noqa: N802
        super().paintEvent(e)
        if self.multi and self.t is not None:
            p = QPainter(self)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(tk.qcolor(self.t.text2))
            w, h = self.width(), self.height()
            p.drawPolygon(QPolygonF([QPointF(w - 3, h - 8), QPointF(w - 3, h - 3), QPointF(w - 8, h - 3)]))
            p.end()


class ThreadChip(QToolButton):
    """Pastille ronde : couleur du fil de la sélection, motif « aucun » (diagonale) ou deux demi-teintes si mélangés."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(30, 30)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setProperty("tooltip_delay_ms", TIP_DELAY_MS)
        self.t, self.rgbs = None, []
        self.set_threads([])

    def set_threads(self, rgbs: list[int]) -> None:
        self.rgbs = list(dict.fromkeys(rgbs))
        if not self.rgbs:
            tip = tr("Sélectionnez des calques pour définir la couleur de leur fil")
        elif len(self.rgbs) == 1:
            tip = tr("Fil : {n} · cliquez pour changer", n=ThreadsSection.thread_name(self.rgbs[0])[0])
        else:
            tip = tr("Fils mélangés · cliquez pour changer")
        self.setToolTip(tip)
        style.name(self, tr("Fil"), tip)
        self.update()

    def paintEvent(self, e) -> None:                                    # noqa: N802
        t = self.t or tk.for_palette(self.palette())
        r = QRectF(self.rect()).adjusted(5, 5, -5, -5)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor.fromRgb(self.rgbs[0]) if self.rgbs else tk.qcolor(t.field))
        p.setPen(QPen(tk.qcolor(t.control_border), 1.2))
        p.drawEllipse(r)
        if self.hasFocus():                                             # anneau de focus clavier (peinture maison)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(tk.qcolor(t.focus), 2))
            p.drawEllipse(QRectF(self.rect()).adjusted(1, 1, -1, -1))
            p.setBrush(QColor.fromRgb(self.rgbs[0]) if self.rgbs else tk.qcolor(t.field))
            p.setPen(QPen(tk.qcolor(t.control_border), 1.2))
        if len(self.rgbs) > 1:                                          # mélangés : demi-disque de la deuxième teinte
            p.setBrush(QColor.fromRgb(self.rgbs[1]))
            p.drawPie(r, 45 * 16, 180 * 16)
        elif not self.rgbs:
            p.drawLine(r.bottomLeft() + QPointF(2, -2), r.topRight() + QPointF(-2, 2))
        p.end()


class ToolBar(QWidget):
    tool_chosen = Signal(str)       # outil exclusif choisi
    lettering_requested = Signal()
    fit_requested = Signal()
    thread_requested = Signal()     # clic sur la pastille de fil

    def __init__(self) -> None:
        super().__init__()
        self.setProperty("role", "atelier-bar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.buttons: dict[str, GroupButton] = {}      # nom d'outil -> bouton de son groupe
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)        # 8 + 40/2 = 28 : même axe que le bouton de repli (12 + 32/2) au-dessus
        lay.setSpacing(2)
        groups: dict[str, list[Spec]] = {}
        for s in tool_specs():
            if s.available:                             # non fonctionnel = masqué
                groups.setdefault(s.group, []).append(s)
        self.group_buttons: dict[str, GroupButton] = {}
        for g, specs in groups.items():
            b = self.group_buttons[g] = GroupButton(specs)
            if specs[0].name != LETTERING:
                b.setCheckable(True)
                self.group.addButton(b)
            b.clicked.connect(lambda _c=False, b=b: self._emit(b.face.name))
            b.picked.connect(self._pick)
            for s in specs:
                self.buttons[s.name] = b
            lay.addWidget(b)
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        lay.addWidget(sep)
        self.fit_btn = QToolButton()                # action (ni exclusive ni cochable)
        self.fit_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.fit_btn.setFixedSize(40, 40)
        self.fit_btn.setAutoRaise(True)
        self.fit_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.fit_btn.setProperty("tooltip_delay_ms", TIP_DELAY_MS)
        self.fit_btn.setToolTip(tr("Ajuster à la fenêtre") + f" ({QKeySequence('Ctrl+0').toString(QKeySequence.SequenceFormat.NativeText)})")
        style.name(self.fit_btn, tr("Ajuster à la fenêtre"), tr("Afficher le cadre entier"))
        self.fit_btn.clicked.connect(lambda _c=False: self.fit_requested.emit())
        lay.addWidget(self.fit_btn)
        lay.addStretch(1)
        self.count_label = QLabel()                 # points du motif, ou de la sélection
        self.count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.count_label.setProperty("role", "secondary")
        font = self.count_label.font()
        font.setPointSizeF(max(7.0, font.pointSizeF() * 0.8))
        self.count_label.setFont(font)
        style.name(self.count_label, tr("Points"), tr("Points du motif / de la sélection"))
        self.count_label.setToolTip(tr("Points du motif / de la sélection"))
        lay.addWidget(self.count_label)
        self.thread_chip = ThreadChip()
        self.thread_chip.clicked.connect(lambda _c=False: self.thread_requested.emit())
        lay.addWidget(self.thread_chip, 0, Qt.AlignmentFlag.AlignHCenter)
        self.set_count(0)
        self.buttons["select"].setChecked(True)
        self.set_tokens(tk.for_palette(self.palette()))

    def _emit(self, name: str) -> None:
        self.lettering_requested.emit() if name == LETTERING else self.tool_chosen.emit(name)

    def _pick(self, name: str) -> None:
        """Choix dans le menu d'un groupe : l'outil devient la face du bouton et s'active."""
        self.set_current(name)
        self._emit(name)

    def set_tokens(self, t: tk.Tokens) -> None:
        for b in self.group_buttons.values():
            b.set_tokens(t)
        self.thread_chip.t = t
        self.thread_chip.update()
        self.fit_btn.setIcon(icons.icon("zoom-fit", t, 24))

    def set_count(self, n: int) -> None:
        self.count_label.setText(fmt_count(n))

    def set_current(self, name: str) -> None:
        """Reflète l'outil de la vue (raccourci clavier, changement programmatique) sans réémettre."""
        if name in self.buttons and name != LETTERING:
            b = self.buttons[name]
            b.set_face(name)
            b.setChecked(True)
