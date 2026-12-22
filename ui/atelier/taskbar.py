"""Barre de tâches contextuelle : barre flottante sous la sélection (type de point, fil, outils, menu)."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QToolButton

from core.i18n import tr
from ui import style
from ui.atelier.hint import Floating
from ui.atelier.sections import KIND_NAMES, kind_of
from ui.atelier.toolbar import TIP_DELAY_MS, ThreadChip
from ui.theme import icons
from ui.theme import tokens as tk

GAP = 8                                     # px entre la boîte de la sélection et la barre


class TaskBar(Floating):
    def __init__(self, page) -> None:
        super().__init__(page.view.viewport())
        self.page, self.t, self._busy, self._grab = page, None, False, None
        st = page.prefs["taskbar"]
        pos = st.get("pos")
        # état persisté : masquée, épinglée, position (x, y) dans le canevas ; pos None = la barre suit la sélection
        self.st = {"hidden": bool(st.get("hidden")), "pinned": bool(st.get("pinned")),
                   "pos": [int(pos[0]), int(pos[1])] if isinstance(pos, (list, tuple)) and len(pos) == 2 else None}
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)
        lay.setSpacing(4)
        self.handle = QLabel("⋮⋮")
        self.handle.setCursor(Qt.CursorShape.SizeAllCursor)
        self.handle.setToolTip(tr("Déplacer la barre"))
        self.kind = QToolButton()
        self.kind.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.kind.setMenu(page.cmd.kind_menu(self))
        self.chip = ThreadChip()
        self.chip.clicked.connect(lambda: page._choose_thread(self.chip))
        self.icon_btns: list[tuple[QToolButton, str]] = []
        self.nodes = self._tool_btn("tool-nodes", tr("Sélection directe"), lambda: page.choose_tool("nodes"))
        self.rotate = self._tool_btn("tool-rotate", tr("Rotation"), lambda: page.choose_tool("rotate"))
        self.dup = self._tool_btn("copy", tr("Dupliquer"), page.cmd["duplicate"].trigger)
        self.more = self._tool_btn("more", tr("Plus d'options"), None)
        menu = QMenu(self)
        menu.addAction(tr("Masquer la barre des tâches"), lambda: self.set_hidden(True))
        self.pin = QAction(tr("Épingler la position de la barre"), self)
        self.pin.setCheckable(True)
        self.pin.setChecked(self.st["pinned"])
        self.pin.toggled.connect(self.set_pinned)
        menu.addAction(self.pin)
        menu.addAction(tr("Réinitialiser la position de la barre"), self.reset_position)
        self.more.setMenu(menu)
        self.more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        style.name(self.kind, tr("Type de point"))
        style.name(self.chip, tr("Fil"))
        for w in (self.handle, self.kind, self.chip, self.nodes, self.rotate, self.dup, self.more):
            lay.addWidget(w)
        for b in self.findChildren(QToolButton):
            b.setProperty("tooltip_delay_ms", TIP_DELAY_MS)

    def _tool_btn(self, icon: str, tip: str, slot) -> QToolButton:
        b = QToolButton()
        b.setAutoRaise(True)
        b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        b.setToolTip(tip)
        style.name(b, tip)
        if slot is not None:
            b.clicked.connect(lambda _c=False: slot())
        self.icon_btns.append((b, icon))
        return b

    def set_tokens(self, t: tk.Tokens) -> None:
        self.t = self.chip.t = t
        self.chip.update()
        for b, name in self.icon_btns:
            b.setIcon(icons.icon(name, t, 18))

    # --- état persisté ------------------------------------------------------------------------------
    def _save(self) -> None:
        self.page._save_pref("taskbar", dict(self.st))

    def set_hidden(self, hidden: bool) -> None:
        self.st["hidden"] = hidden
        self._save()
        self.page.cmd["taskbar"].setChecked(not hidden)         # entrée cochable du menu Présentation
        self.sync()

    def set_pinned(self, on: bool) -> None:
        self.st["pinned"] = on
        if on and self.st["pos"] is None:
            self.st["pos"] = [self.x(), self.y()]               # épinglée : garde la position courante
        elif not on:
            self.st["pos"] = None
        self._save()

    def reset_position(self) -> None:
        self.pin.setChecked(False)
        self.st["pos"] = None
        self._save()
        self.sync()

    def set_gesture(self, on: bool) -> None:
        self._busy = on
        self.sync()

    # --- affichage ----------------------------------------------------------------------------------
    def sync(self) -> None:
        sel = self.page.selected()
        show = bool(sel) and not self.st["hidden"] and not self._busy
        if show:
            objs = self.page.panels.points.targets()
            kinds = {kind_of(o) for o in objs}
            name = tr(KIND_NAMES[next(iter(kinds))]) if len(kinds) == 1 else tr("Type de point")
            self.kind.setText(f"{name} ▼")
            self.kind.setEnabled(bool(objs))                    # fichier de points : type non modifiable
            self.dup.setEnabled(self.page.cmd["duplicate"].isEnabled())
            self.adjustSize()
        self.fade(show)
        if show:
            self.place()

    def place(self) -> None:
        if self.isHidden():
            return
        view, pos = self.page.view, self.st["pos"]
        if pos is None:
            box = QRectF()
            for o in self.page.selected():
                if (it := view.item_for(o)) is not None:
                    box = box.united(it.sceneBoundingRect())
            r = view.mapFromScene(box).boundingRect()
            pos = [r.center().x() - self.width() // 2, r.bottom() + GAP]
        vp = view.viewport().rect()
        self.move(min(max(pos[0], 0), max(vp.width() - self.width(), 0)), min(max(pos[1], 0), max(vp.height() - self.height(), 0)))

    # --- déplacement à la main par la poignée --------------------------------------------------------
    def mousePressEvent(self, e) -> None:
        if self.handle.geometry().contains(e.position().toPoint()):
            self._grab = e.position().toPoint()
            e.accept()
        else:
            super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if self._grab is not None:
            self.move(self.mapToParent(e.position().toPoint() - self._grab))

    def mouseReleaseEvent(self, e) -> None:
        if self._grab is not None:
            self._grab = None
            self.st["pos"] = [self.x(), self.y()]               # déplacée à la main : ne suit plus la sélection
            self._save()
        super().mouseReleaseEvent(e)
