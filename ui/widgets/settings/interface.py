"""Réglages › Interface : barre latérale, densité, texte, animations, notifications, raccourcis clavier."""
from __future__ import annotations

from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QComboBox, QKeySequenceEdit, QLabel, QVBoxLayout, QWidget)

from core import shortcuts as sc
from ui import anim, dialogs, notify, style
from ui.theme import apply as theme_apply
from ui.widgets.settings.base import SettingsPage, button, row
from ui.widgets.shortcuts_help import ShortcutsHelp, pretty
from ui.widgets.switch import Switch

KEY_ANIM = "reduce_animations"
ANIM_LABELS = ((False, "Suivre le système (Réduire les animations de macOS)"), (True, "Toujours réduire"))


def _combo(name: str, items) -> QComboBox:
    c = QComboBox()
    style.name(c, name)
    for k, text in items:
        c.addItem(text, k)
    return c


class DisplayOptions(QWidget):
    """Densité, taille du texte, animations : appliqués en direct (`ThemeController.apply_now`)."""

    def __init__(self, ctx, theme=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx, self._theme = ctx, theme
        st = ctx.settings
        self.density_box = _combo("Densité de l'interface", theme_apply.DENSITIES)
        self.text_box = _combo("Taille du texte", theme_apply.TEXT_SIZES)
        self.anim_box = _combo("Animations", ANIM_LABELS)
        self.density_box.setCurrentIndex(max(0, self.density_box.findData(st.get(theme_apply.KEY_DENSITY))))
        self.text_box.setCurrentIndex(max(0, self.text_box.findData(st.get(theme_apply.KEY_TEXT_SIZE) or "normale")))
        self.anim_box.setCurrentIndex(self.anim_box.findData(bool(st.get(KEY_ANIM))))
        self.density_box.currentIndexChanged.connect(lambda _i: self._scale())
        self.text_box.currentIndexChanged.connect(lambda _i: self._scale())
        self.anim_box.currentIndexChanged.connect(lambda _i: self._anim())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(row(QLabel("Densité"), self.density_box))
        lay.addWidget(style.secondary_label("Compacte : espacements et hauteurs de ligne réduits."))
        lay.addLayout(row(QLabel("Taille du texte"), self.text_box))
        lay.addLayout(row(QLabel("Animations"), self.anim_box))

    def _scale(self) -> None:
        d, t = self.density_box.currentData(), self.text_box.currentData()
        st = self._ctx.settings
        st.set(theme_apply.KEY_DENSITY, None if d == "confortable" else d)
        st.set(theme_apply.KEY_TEXT_SIZE, None if t == "normale" else t)
        theme_apply.set_scale(d, t)
        if self._theme is not None:
            self._theme.apply_now()               # tout est ré-appliqué en direct, sans redémarrage

    def _anim(self) -> None:
        self._ctx.settings.set(KEY_ANIM, True if self.anim_box.currentData() else None)
        anim.follow(self._ctx.settings)

    def reset(self) -> None:
        self.density_box.setCurrentIndex(self.density_box.findData("confortable"))
        self.text_box.setCurrentIndex(self.text_box.findData("normale"))
        self.anim_box.setCurrentIndex(self.anim_box.findData(False))


class NotifyOptions(QWidget):
    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        st = ctx.settings
        self.main = Switch("Activer les notifications")
        style.name(self.main, "Activer les notifications macOS")
        self.main.setChecked(bool(st.get(notify.KEY_ENABLED, True)))
        self.main.toggled.connect(lambda on: (st.set(notify.KEY_ENABLED, bool(on)), self._sync()))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.main)
        lay.addWidget(style.secondary_label("Affichées quand l'application n'est pas au premier plan."))
        self.kinds: dict[str, Switch] = {}
        for kind, label in notify.KIND_LABELS.items():
            key = notify.KINDS[kind]
            sw = Switch(label)
            style.name(sw, f"Notification : {label}")
            sw.setChecked(bool(st.get(key, True)))
            sw.toggled.connect(lambda on, k=key: st.set(k, bool(on)))
            self.kinds[kind] = sw
            lay.addWidget(sw)
        self._sync()

    def _sync(self) -> None:
        for sw in self.kinds.values():
            sw.setEnabled(self.main.isChecked())

    def reset(self) -> None:
        self.main.setChecked(True)
        for sw in self.kinds.values():
            sw.setChecked(True)


class ShortcutsEditor(QWidget):
    """Une ligne par action : champ de saisie du raccourci, conflits signalés, rétablir."""

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._reg = ctx.shortcuts
        self.edits: dict[str, QKeySequenceEdit] = {}
        self._resets: dict[str, QWidget] = {}
        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        style.name(self.feedback, "Message sur les raccourcis")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        group = None
        for d in self._reg.actions():
            if d.group != group:
                group = d.group
                cap = QLabel(group)
                cap.setProperty("role", "caption")
                cap.setContentsMargins(0, 8, 0, 0)
                lay.addWidget(cap)
            ed = QKeySequenceEdit()
            ed.setMaximumSequenceLength(1)
            style.name(ed, f"Raccourci : {d.label}")
            ed.editingFinished.connect(lambda i=d.id: self._edited(i))
            rb = button("Rétablir", lambda _c=False, i=d.id: self._reg.reset(i), f"Rétablir le raccourci {d.label}")
            self.edits[d.id], self._resets[d.id] = ed, rb
            lay.addLayout(row(QLabel(d.label), ed, rb))
        lay.addWidget(self.feedback)
        ctx.shortcuts_changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        for d in self._reg.actions():
            ed = self.edits[d.id]
            ed.blockSignals(True)
            ed.setKeySequence(QKeySequence(d.current))
            ed.blockSignals(False)
            self._resets[d.id].setEnabled(d.customized)

    def _edited(self, action_id: str) -> None:
        ed = self.edits[action_id]
        seq = sc.normalize(ed.keySequence().toString(QKeySequence.SequenceFormat.PortableText))
        found = self._reg.set(action_id, seq)
        if found:
            names = ", ".join(f"« {d.label} »" for d in found)
            if dialogs.confirm(self, "Raccourci déjà utilisé", f"{pretty(seq)} est déjà utilisé par {names}.",
                               "Le réattribuer retirera le raccourci de cette action.", "Réattribuer"):
                self._reg.set(action_id, seq, force=True)
                self.feedback.setText(f"{pretty(seq)} réattribué ; {names} n'a plus de raccourci.")
            else:
                self.feedback.setText(f"{pretty(seq)} est déjà utilisé par {names} : inchangé.")
                self.refresh()
        else:
            self.feedback.setText("")

    def reset(self) -> None:
        self._reg.reset()
        self.feedback.setText("")


def build(ctx, gs, theme=None, parent_window=None) -> SettingsPage:
    def reset() -> None:
        gs._show_all()
        for w in (page.display, page.notify, page.shortcuts):
            w.reset()

    page = SettingsPage("interface", "Interface", "sidebar-left", reset,
                        "Les raccourcis personnalisés sont aussi rétablis.")
    page.group("Barre latérale")
    page.add(gs.sections["Barre latérale"], "Barre latérale", "blocs visibles bibliothèque dossiers tags machine "
             "afficher masquer panneau")
    page.group("Affichage")
    page.display = DisplayOptions(ctx, theme)
    page.add(page.display, "Densité, texte et animations", "densité compacte confortable taille du texte police "
             "petite grande animations réduire mouvement", key="display")
    page.group("Notifications macOS")
    page.notify = NotifyOptions(ctx)
    page.add(page.notify, "Notifications", "notification macOS envoi conversion nouveaux motifs alerte centre")
    page.group("Raccourcis clavier")
    page.help_btn = button("Aide-mémoire (⌘/)", lambda: ShortcutsHelp(ctx.shortcuts, page.window()).exec(),
                           "Ouvrir l'aide-mémoire des raccourcis")
    page.add(row(page.help_btn), "Aide-mémoire", "raccourcis clavier aide-mémoire liste ⌘/")
    page.shortcuts = ShortcutsEditor(ctx)
    page.add(page.shortcuts, "Personnaliser les raccourcis", "raccourcis clavier touches personnaliser conflit "
             "rétablir commande", key="shortcuts")
    return page.finish()
