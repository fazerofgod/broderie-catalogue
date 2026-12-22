"""Réglages › Changelog : journal des modifications (CHANGELOG.md embarqué), filtrable, entrées repliables."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QSizePolicy, QToolButton, QVBoxLayout,
                               QWidget)

from core import changelog as cl
from core.i18n import tr
from ui import style
from ui.widgets.settings.base import SettingsPage, box, fold, search_field

KEYWORDS = "changelog notes de version nouveautés historique journal des modifications"
_TONES = {"Ajout": "ok", "Correction": "warn"}
_ALL = "Tout"


def shrinkable(w: QWidget) -> QWidget:
    """Autorise le rétrécissement horizontal (le texte passe à la ligne au lieu d'élargir la page)."""
    w.setMinimumWidth(0)
    w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return w


def _label(text: str, role: str | None = None, selectable: bool = False) -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(True)
    shrinkable(lab)
    if role:
        lab.setProperty("role", role)
    if selectable:
        lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lab


class EntryRow(QWidget):
    """Ligne repliée (date, type, titre, clé) ; se déplie sur Changement / Problème / Solution / Source."""

    def __init__(self, entry: cl.Entry, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.entry = entry
        self.haystack = fold(" ".join((entry.title, entry.type, entry.component, entry.key_version, entry.change,
                                       entry.problem, entry.solution, entry.source, entry.date)))
        self.toggle = QToolButton()
        f = QFont(self.toggle.font())                      # titre : couleur de texte normale, gras
        f.setWeight(QFont.Weight.DemiBold)
        self.toggle.setFont(f)
        self.toggle.setMinimumWidth(1)                    # 0 = « pas de minimum explicite » : la largeur du titre forcerait la page
        self.toggle.setText(entry.title)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setArrowType(Qt.ArrowType.RightArrow)
        style.name(self.toggle, f"{entry.title}, {entry.date}")
        when = style.secondary_label(f"{entry.date} {entry.time}".strip() + (f" {entry.precision}" if entry.precision else ""),
                                     wrap=False)
        badge = QLabel(cl.display_type(entry.type))
        badge.setProperty("role", "tagbadge")
        if entry.type in _TONES:
            badge.setProperty("tone", _TONES[entry.type])
        meta = QHBoxLayout()                               # ligne 1 : date, type, clé ; ligne 2 : titre sur toute la largeur
        meta.setContentsMargins(0, 0, 0, 0)
        meta.addWidget(when)
        meta.addWidget(badge)
        if entry.key_version:
            key = QLabel(tr("Clé {v}", v=entry.key_version))
            key.setProperty("role", "mutedbadge")
            key.setProperty("compact", "true")
            meta.addWidget(key)
        meta.addStretch(1)

        self.detail = QWidget()
        dl = QVBoxLayout(self.detail)
        dl.setContentsMargins(28, 0, 0, 6)
        dl.setSpacing(3)
        for name, value in ((tr("Changement"), entry.change), (tr("Problème"), entry.problem), (tr("Solution"), entry.solution)):
            dl.addWidget(shrinkable(style.secondary_label(name)))
            dl.addWidget(_label(value or "—", selectable=True))
        if entry.source:
            dl.addWidget(_label(tr("Source : {src}", src=entry.source), "secondary", selectable=True))
        self.detail.setVisible(False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        lay.addLayout(meta)
        lay.addWidget(self.toggle)
        lay.addWidget(self.detail)
        self.toggle.clicked.connect(lambda: self._toggled(not self.detail.isVisibleTo(self)))  # non cochable : pas de couleur « coché »

    def _toggled(self, on: bool) -> None:
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        self.detail.setVisible(on)


class ChangelogPage(SettingsPage):
    def __init__(self) -> None:
        super().__init__("changelog", tr("Changelog"), "clock")
        self.text = search_field(tr("Filtrer le journal"), tr("Filtrer…"))
        self.type_box = QComboBox()
        self.type_box.addItem(tr("Tous les types"), _ALL)
        for t in cl.TYPES:
            self.type_box.addItem(cl.display_type(t), t)
        self.component_box = QComboBox()
        self.component_box.addItem(tr("Tous les composants"), _ALL)
        for c in cl.COMPONENTS:
            self.component_box.addItem(cl.display_component(c), c)
        style.name(self.type_box, tr("Filtrer par type"))
        style.name(self.component_box, tr("Filtrer par composant"))
        self._rows: list[EntryRow] | None = None        # lignes construites au premier affichage (~800 libellés)
        self._blocks: list[tuple[list[QWidget], list[EntryRow]]] = []
        self.status = style.secondary_label()
        self.host = QWidget()
        self._host_lay = QVBoxLayout(self.host)
        self._host_lay.setContentsMargins(0, 0, 0, 0)
        self._host_lay.setSpacing(10)

        for c in (self.type_box, self.component_box):
            c.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            c.setMinimumContentsLength(13)
            c.setMinimumWidth(1)
        self.text.setMinimumWidth(140)
        bar = QHBoxLayout()
        bar.addWidget(self.text, 1)
        bar.addWidget(self.type_box)
        bar.addWidget(self.component_box)
        self.releases = cl.load()                # fichier local : lecture immédiate, sans worker
        titles = " ".join(e.title for r in self.releases for e in r.entries)
        self.add(box(bar), tr("Changelog"), f"{KEYWORDS} {titles}", key="changelog")
        self._lay.addWidget(self.status)
        self._lay.addWidget(self.host)
        self.text.textChanged.connect(self.apply_filters)
        self.type_box.currentIndexChanged.connect(self.apply_filters)
        self.component_box.currentIndexChanged.connect(self.apply_filters)
        self.finish()

    @property
    def rows(self) -> list[EntryRow]:
        if self._rows is None:
            self._rows = []
            self._build()
            self.apply_filters()
        return self._rows

    def showEvent(self, event) -> None:
        self.rows                                       # noqa: B018 - construit les lignes à la première ouverture
        super().showEvent(event)

    def _build(self) -> None:
        for rel in self.releases:
            head: list[QWidget] = [_label(rel.title, "section")]
            head[0].setContentsMargins(0, 14, 0, 0)
            if rel.intro:
                head.append(shrinkable(style.secondary_label(rel.intro)))
            rows = [EntryRow(e) for e in rel.entries]
            for w in (*head, *rows):
                self._host_lay.addWidget(w)
            self._rows += rows
            self._blocks.append((head, rows))

    def apply_filters(self, *_a) -> None:
        if self._rows is None:                          # pas encore affichée : filtré à la construction
            return
        words = fold(self.text.text()).split()
        typ, comp = self.type_box.currentData(), self.component_box.currentData()
        shown = 0
        for head, rows in self._blocks:
            n = 0
            for r in rows:
                ok = (typ == _ALL or r.entry.type == typ) and (comp == _ALL or r.entry.component == comp) \
                    and all(w in r.haystack for w in words)
                r.setVisible(ok)
                n += ok
            for h in head:
                h.setVisible(n > 0)
            shown += n
        self.status.setText(tr("Journal indisponible : CHANGELOG.md est introuvable ou vide.") if not self.rows else
                            "" if shown else tr("Aucune entrée ne correspond à ces filtres."))
        self.status.setVisible(bool(self.status.text()))
