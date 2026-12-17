"""Lignes des listes de l'Atelier (Calques et Séquence) : œil, vignette de la forme, nom, ⚠, nombre de points à droite.

Le délégué dessine tout lui-même (couleurs de la palette et des jetons) ; `layout()` donne les zones, pour le dessin comme pour les clics."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QStyle, QStyledItemDelegate, QToolButton

from core.atelier.document import color_runs
from core.i18n import tr
from ui import style
from ui.atelier.sections import COUNT_ROLE, fmt_count, kind_of
from ui.theme import icons
from ui.theme import tokens as tk

ROW_ROLE = Qt.ItemDataRole.UserRole + 2     # (visible, verrouillé, surface d'accumulation mm², fin | None) ; absent : pas d'œil
BLOCK_ROLE = Qt.ItemDataRole.UserRole + 3   # (rgb, [(objet, bloc), …]) d'une ligne de bloc : charge de la zone « swatch »
ICON, GAP, THUMB, CHEVRON, ROW_H = 16, 4, 22, 12, 30
ICON_SIZE = QSize(THUMB + GAP + 17, THUMB)  # vignette + pictogramme du type de point
HIDDEN_ALPHA = 0.45                         # opacité d'une ligne masquée
_MAX_POINTS = 300                           # points tracés par vignette (sous-échantillonnage des gros fichiers)
_CACHE: dict[int, tuple[tuple, QIcon]] = {}


def _dpr() -> float:
    scr = QGuiApplication.primaryScreen()
    return scr.devicePixelRatio() if scr else 1.0


def swatch_icon(rgb: int, t, size: int = 18) -> QIcon:
    """Pastille de couleur arrondie (ligne de bloc de la Séquence)."""
    dpr = _dpr()
    pm = QPixmap(round(size * dpr), round(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor.fromRgb(rgb))
    p.setPen(QColor.fromString(t.border_strong))
    p.drawRoundedRect(QRect(1, 1, size - 2, size - 2), 4, 4)
    p.end()
    return QIcon(pm)


def obj_icon(obj, t) -> QIcon:
    """Vignette de la forme (points dans la couleur de chaque fil) suivie du pictogramme du type de point ; mise en cache."""
    pat = obj.pattern
    key = (id(pat.stitches), len(pat.stitches), tuple(int(c.color) for c in pat.threadlist), kind_of(obj), t.name)
    hit = _CACHE.get(id(obj))
    if hit and hit[0] == key:
        return hit[1]
    runs = color_runs(pat)
    pts = [pt for _c, rs in runs for r in rs for pt in r]
    dpr = _dpr()
    glyph = icons.pixmap(f"stitch-{kind_of(obj)}" if kind_of(obj) else "stitch-points", t.text, 17, dpr)
    pm = QPixmap(round(ICON_SIZE.width() * dpr), round(ICON_SIZE.height() * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    box = QRect(0, 0, THUMB, THUMB)
    p.setBrush(QColor.fromString(t.field))
    p.setPen(QColor.fromString(t.border_strong))
    p.drawRoundedRect(box.adjusted(0, 0, -1, -1), 4, 4)
    if pts:
        xs, ys = [q[0] for q in pts], [q[1] for q in pts]
        x0, y0, w, h = min(xs), min(ys), max(max(xs) - min(xs), 1e-6), max(max(ys) - min(ys), 1e-6)
        k = (THUMB - 8) / max(w, h)
        ox, oy = (THUMB - w * k) / 2, (THUMB - h * k) / 2
        step = max(1, len(pts) // _MAX_POINTS)
        for rgb, rs in runs:
            path = QPainterPath()
            for r in rs:
                path.moveTo(ox + (r[0][0] - x0) * k, oy + (r[0][1] - y0) * k)
                for q in r[step::step] or r[-1:]:
                    path.lineTo(ox + (q[0] - x0) * k, oy + (q[1] - y0) * k)
            pen = QPen(QColor.fromRgb(rgb), 1.4)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
    p.drawPixmap(THUMB + GAP, (THUMB - 17) // 2, glyph)
    p.end()
    if len(_CACHE) > 500:
        _CACHE.clear()
    _CACHE[id(obj)] = (key, icon := QIcon(pm))
    return icon


class HoverWatch(QObject):
    """Survol des lignes d'une liste : `changed(charge | None)` (charge = données de la ligne), émis seulement quand la ligne change."""
    changed = Signal(object)

    def __init__(self, view) -> None:
        super().__init__(view)
        self.view, self._last = view, None
        view.setMouseTracking(True)
        view.viewport().setMouseTracking(True)
        view.viewport().installEventFilter(self)

    def reset(self) -> None:
        if self._last is not None:
            self._last = None
            self.changed.emit(None)

    def eventFilter(self, obj, e) -> bool:
        if e.type() == QEvent.Type.MouseMove:
            ix = self.view.indexAt(e.position().toPoint())
            data = ix.data(Qt.ItemDataRole.UserRole) if ix.isValid() else None
            if data != self._last:              # « != » : un bloc rend une nouvelle liste à chaque lecture
                self._last = data
                self.changed.emit(data)
        elif e.type() == QEvent.Type.Leave:
            self.reset()
        return False


def as_objects(data) -> list:
    """Objets d'une ligne : un objet (Calques, enfant de Séquence) ou la liste des objets d'un bloc ; [] hors ligne."""
    return [] if data is None else list(data) if isinstance(data, list) else [data]


class RowDelegate(QStyledItemDelegate):
    """Ligne : œil, [chevron], icône, nom, puis à droite (de droite à gauche) nombre de points, badge de fin, ⚠ et cadenas.
    `hit(charge, zone, modificateurs)` : clic sur l'œil, le cadenas ou le badge de fin (jamais ⚠)."""
    hit = Signal(object, str, object)

    def __init__(self, parent=None, locks: bool = False) -> None:
        super().__init__(parent)
        self.t, self.locks, self.color = tk.JOUR, locks, tk.JOUR.text2

    def lead(self, index) -> str | None:
        """Emplacement avant l'icône : None, « skip » (retrait vide), « open » / « closed » (chevron, arbre)."""
        return None

    def layout(self, option, index) -> dict[str, QRect]:
        r, row, cy = option.rect, index.data(ROW_ROLE), option.rect.center().y()
        z: dict[str, QRect] = {}
        x = r.x() + 2 * GAP
        if row is not None:
            z["eye"] = QRect(x, cy - ICON // 2, ICON, ICON)
            x += ICON + GAP
        lead = self.lead(index)
        if lead:
            if lead != "skip":
                z["chevron"] = QRect(x, cy - CHEVRON // 2, CHEVRON, CHEVRON)
            x += CHEVRON + GAP
        deco = index.data(Qt.ItemDataRole.DecorationRole)
        if isinstance(deco, QIcon) and not deco.isNull():
            s = deco.pixmap(option.decorationSize, _dpr()).deviceIndependentSize().toSize()      # taille logique, quel que soit le dpr
            z["icon"] = QRect(x, cy - s.height() // 2, s.width(), s.height())
            x += s.width() + GAP
        right = r.right() - GAP
        count = index.data(COUNT_ROLE)
        if count is not None:
            w = option.fontMetrics.horizontalAdvance(fmt_count(count)) + GAP
            z["count"] = QRect(right - w, r.y(), w, r.height())
            right -= w + GAP
        if row is not None:
            visible, locked, pile, end = row
            for name, w, on in (("end", 26, end is not None), ("warn", ICON, pile > 0), ("lock", ICON, self.locks)):
                if on:
                    z[name] = QRect(right - w, cy - ICON // 2, w, ICON)
                    right -= w + GAP
        z["text"] = QRect(x, r.y(), max(0, right - x), r.height())
        return z

    def paint(self, p, option, index) -> None:
        row, z = index.data(ROW_ROLE), self.layout(option, index)
        sel = bool(option.state & QStyle.StateFlag.State_Selected)
        fg = QColor.fromString(self.t.selection_text if sel else self.t.text)
        sub = fg if sel else QColor.fromString(self.t.text2)
        p.save()
        if sel or option.state & QStyle.StateFlag.State_MouseOver:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor.fromString(self.t.selection if sel else self.t.hover))
            p.drawRoundedRect(option.rect.adjusted(0, 1, 0, -1), 6, 6)
        if row is not None and not row[0]:
            p.setOpacity(HIDDEN_ALPHA)                      # masqué : ligne atténuée, œil barré

        def draw(name: str, rect: QRect, color, size: int = ICON) -> None:
            p.drawPixmap(rect.topLeft(), icons.pixmap(name, color if isinstance(color, str) else color.name(), size))
        if row is not None:
            visible, locked, pile, end = row
            draw("eye" if visible else "eye-off", z["eye"], sub)
            if "lock" in z:
                draw("lock", z["lock"], sub if locked else self.t.border_strong)
            if "warn" in z:
                draw("warning", z["warn"], self.t.warning)
            if "end" in z:
                names = [n for n, on in (("scissors", end[0]), ("stop", end[1])) if on]
                e = z["end"]
                if not names:
                    p.setPen(sub)
                    p.drawText(e, int(Qt.AlignmentFlag.AlignCenter), "-|")
                for i, n in enumerate(names):
                    size = ICON if len(names) == 1 else 12
                    draw(n, QRect(e.x() + i * 13 + (e.width() - ICON) // 2 * (len(names) == 1), e.y() + (ICON - size) // 2, size, size), sub, size)
        if "chevron" in z:
            draw("chevron-down" if option.state & QStyle.StateFlag.State_Open else "chevron-right", z["chevron"], sub, CHEVRON)
        if "icon" in z:
            index.data(Qt.ItemDataRole.DecorationRole).paint(p, z["icon"])
        p.setPen(fg)
        p.drawText(z["text"], int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   option.fontMetrics.elidedText(str(index.data(Qt.ItemDataRole.DisplayRole) or ""), Qt.TextElideMode.ElideRight, z["text"].width()))
        if "count" in z:
            p.setPen(sub)
            p.drawText(z["count"], int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), fmt_count(index.data(COUNT_ROLE)))
        p.restore()

    def sizeHint(self, option, index) -> QSize:
        return QSize(super().sizeHint(option, index).width(), ROW_H)

    def updateEditorGeometry(self, editor, option, index) -> None:
        editor.setGeometry(self.layout(option, index)["text"].adjusted(-2, 2, 2, -2))

    def editorEvent(self, e, model, option, index) -> bool:
        if e.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick) and e.button() == Qt.MouseButton.LeftButton:
            pos = e.position().toPoint()
            for name, r in self.layout(option, index).items():
                if name in ("eye", "lock", "end", "chevron", "swatch") and r.contains(pos):
                    if e.type() == QEvent.Type.MouseButtonPress:
                        if name == "chevron":
                            option.widget.setExpanded(index, not option.widget.isExpanded(index))
                        else:
                            self.hit.emit(index.data(BLOCK_ROLE if name == "swatch" else Qt.ItemDataRole.UserRole), name, e.modifiers())
                    return True                 # ni sélection ni édition du nom
        return super().editorEvent(e, model, option, index)


class Foot:
    """Pied de liste : + (menu Importer / Lettrage), − , ↑, ↓ puis le bilan à droite."""

    def __init__(self, page, tips: tuple[str, str]) -> None:
        self.add, self.delete, self.up, self.down = (QToolButton() for _ in range(4))
        menu = QMenu(self.add)
        menu.addAction(tr("Importer…"), page.import_dialog)
        menu.addAction(tr("Lettrage…"), page.lettering_dialog)
        self.add.setMenu(menu)
        self.add.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        for b, name, tip in ((self.add, tr("Ajouter"), tr("Ajouter un objet : importer une image ou créer un lettrage")),
                             (self.delete, tr("Supprimer"), tr("Supprimer les objets sélectionnés")),
                             (self.up, tips[0], ""), (self.down, tips[1], "")):
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)      # boutons sans cadre, comme les pieds de liste de la maquette
            b.setIconSize(QSize(20, 20))
            b.setFixedSize(style.HIT, style.HIT)
            style.name(b, name, tip)
            b.setToolTip(tip or name)
        self.delete.clicked.connect(page.delete_selected)
        self.label = QLabel()
        self.label.setProperty("role", "secondary")
        self.layout = QHBoxLayout()
        self.layout.setSpacing(GAP)
        for b in (self.add, self.delete, self.up, self.down):
            self.layout.addWidget(b)
        self.layout.addStretch(1)
        self.layout.addWidget(self.label)

    def set_tokens(self, t) -> None:
        for b, name in ((self.add, "plus"), (self.delete, "minus"), (self.up, "arrow-up"), (self.down, "arrow-down")):
            b.setIcon(icons.icon(name, t, 20))
