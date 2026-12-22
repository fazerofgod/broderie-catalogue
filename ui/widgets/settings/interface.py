"""Réglages › Interface : barre latérale, densité, texte, animations, notifications, raccourcis clavier."""
from __future__ import annotations

from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QGridLayout, QComboBox, QKeySequenceEdit, QLabel, QVBoxLayout, QWidget)

from core import shortcuts as sc
from core.i18n import tr
from ui import anim, dialogs, notify, style
from ui.theme import apply as theme_apply
from ui.widgets import alert_bubble, tooltip
from ui.widgets.settings.base import SettingsPage, button, row
from ui.widgets.shortcuts_help import ShortcutsHelp, pretty
from ui.widgets.switch import Switch

KEY_ANIM = "reduce_animations"
KEY_TIPS, KEY_BUBBLE = "hide_tooltips", "hide_alert_bubble"


def anim_labels() -> tuple:
    return ((False, tr("Suivre le système (Réduire les animations de macOS)")), (True, tr("Toujours réduire")))


def _combo(name: str, items) -> QComboBox:
    c = QComboBox()
    style.name(c, name)
    for k, text in items:
        c.addItem(tr(text), k)          # tr() sans effet sur un libellé déjà traduit
    return c


class DisplayOptions(QWidget):
    """Densité, taille du texte, animations : appliqués en direct (`ThemeController.apply_now`)."""

    def __init__(self, ctx, theme=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx, self._theme = ctx, theme
        st = ctx.settings
        self.density_box = _combo(tr("Densité de l'interface"), theme_apply.densities())
        self.text_box = _combo(tr("Taille du texte"), theme_apply.text_sizes())
        self.anim_box = _combo(tr("Animations"), anim_labels())
        self.density_box.setCurrentIndex(max(0, self.density_box.findData(st.get(theme_apply.KEY_DENSITY))))
        self.text_box.setCurrentIndex(max(0, self.text_box.findData(st.get(theme_apply.KEY_TEXT_SIZE) or "normale")))
        self.anim_box.setCurrentIndex(self.anim_box.findData(bool(st.get(KEY_ANIM))))
        self.density_box.currentIndexChanged.connect(lambda _i: self._scale())
        self.text_box.currentIndexChanged.connect(lambda _i: self._scale())
        self.anim_box.currentIndexChanged.connect(lambda _i: self._anim())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(row(QLabel(tr("Densité")), self.density_box))
        lay.addWidget(style.secondary_label(tr("Compacte : espacements et hauteurs de ligne réduits.")))
        lay.addLayout(row(QLabel(tr("Taille du texte")), self.text_box))
        lay.addLayout(row(QLabel(tr("Animations")), self.anim_box))
        self.tips_switch = Switch(tr("Infobulles"))
        style.name(self.tips_switch, tr("Infobulles"))
        self.bubble_switch = Switch(tr("Bulle d'alertes des motifs"))
        style.name(self.bubble_switch, tr("Bulle d'alertes des motifs"))
        self.tips_switch.setChecked(not st.get(KEY_TIPS))
        self.bubble_switch.setChecked(not st.get(KEY_BUBBLE))
        self.tips_switch.toggled.connect(lambda on: self._toggle(KEY_TIPS, on, tooltip))
        self.bubble_switch.toggled.connect(lambda on: self._toggle(KEY_BUBBLE, on, alert_bubble))
        lay.addWidget(self.tips_switch)
        lay.addWidget(self.bubble_switch)
        lay.addWidget(style.secondary_label(tr("L'icône d'alerte sur les cartes et le filtre « Alertes » restent disponibles.")))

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

    def _toggle(self, key: str, on: bool, module) -> None:
        st = self._ctx.settings
        st.set(key, None if on else True)
        module.follow(st)

    def reset(self) -> None:
        self.tips_switch.setChecked(True)
        self.bubble_switch.setChecked(True)
        self.density_box.setCurrentIndex(self.density_box.findData("confortable"))
        self.text_box.setCurrentIndex(self.text_box.findData("normale"))
        self.anim_box.setCurrentIndex(self.anim_box.findData(False))


class NotifyOptions(QWidget):
    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        st = ctx.settings
        self.main = Switch(tr("Activer les notifications"))
        style.name(self.main, tr("Activer les notifications macOS"))
        self.main.setChecked(bool(st.get(notify.KEY_ENABLED, True)))
        self.main.toggled.connect(lambda on: (st.set(notify.KEY_ENABLED, bool(on)), self._sync()))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.main)
        lay.addWidget(style.secondary_label(tr("Affichées quand l'application n'est pas au premier plan.")))
        self.kinds: dict[str, Switch] = {}
        for kind, label in notify.kind_labels().items():
            key = notify.KINDS[kind]
            label = tr(label)
            sw = Switch(label)
            style.name(sw, tr("Notification : {label}", label=label))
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
        style.name(self.feedback, tr("Message sur les raccourcis"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        grid = QGridLayout()                           # libellé | raccourci | Rétablir : colonnes alignées
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(3, 1)
        lay.addLayout(grid)
        groups: dict[str, list] = {}                   # un groupe = un seul intertitre (ordre de première apparition)
        for d in self._reg.actions():
            groups.setdefault(d.group, []).append(d)
        r = 0
        for group, defs in groups.items():
            cap = QLabel(tr(group))
            cap.setProperty("role", "caption")
            cap.setContentsMargins(0, 8 if r else 0, 0, 0)
            grid.addWidget(cap, r, 0, 1, 3)
            r += 1
            for d in defs:
                self._add_row(grid, r, d)
                r += 1
        lay.addWidget(self.feedback)
        ctx.shortcuts_changed.connect(self.refresh)
        self.refresh()

    def _add_row(self, grid: QGridLayout, r: int, d) -> None:
        ed = QKeySequenceEdit()
        ed.setMaximumSequenceLength(1)
        style.name(ed, tr("Raccourci : {label}", label=tr(d.label)))
        ed.editingFinished.connect(lambda i=d.id: self._edited(i))
        rb = button(tr("Rétablir"), lambda _c=False, i=d.id: self._reg.reset(i),
                    tr("Rétablir le raccourci {label}", label=tr(d.label)))
        self.edits[d.id], self._resets[d.id] = ed, rb
        grid.addWidget(QLabel(tr(d.label)), r, 0)
        grid.addWidget(ed, r, 1)
        grid.addWidget(rb, r, 2)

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
            names = ", ".join(f"« {tr(d.label)} »" for d in found)
            keys = pretty(seq)
            if dialogs.confirm(self, tr("Raccourci déjà utilisé"),
                               tr("{keys} est déjà utilisé par {names}.", keys=keys, names=names),
                               tr("Le réattribuer retirera le raccourci de cette action."), tr("Réattribuer")):
                self._reg.set(action_id, seq, force=True)
                self.feedback.setText(tr("{keys} réattribué ; {names} n'a plus de raccourci.", keys=keys, names=names))
            else:
                self.feedback.setText(tr("{keys} est déjà utilisé par {names} : inchangé.", keys=keys, names=names))
                self.refresh()
        else:
            self.feedback.setText("")

    def reset(self) -> None:
        self._reg.reset()
        self.feedback.setText("")


def build(ctx, gs, theme=None, parent_window=None) -> SettingsPage:
    def reset() -> None:
        gs._show_all()
        for w in (page.display, page.notify):
            w.reset()

    page = SettingsPage("interface", tr("Interface"), "sidebar-left", reset)
    page.group(tr("Barre latérale"))
    page.add(gs.sections["Barre latérale"], tr("Barre latérale"), "blocs visibles bibliothèque dossiers tags machine "
             "afficher masquer panneau")
    page.group(tr("Affichage"))
    page.display = DisplayOptions(ctx, theme)
    page.add(page.display, tr("Densité, texte et animations"), "densité compacte confortable taille du texte police "
             "petite grande animations réduire mouvement", key="display")
    page.group(tr("Notifications macOS"))
    page.notify = NotifyOptions(ctx)
    page.add(page.notify, tr("Notifications"), "notification macOS envoi conversion nouveaux motifs alerte centre")
    return page.finish()


def build_shortcuts(ctx) -> SettingsPage:
    page = SettingsPage("shortcuts", tr("Raccourcis"), "keyboard", lambda: page.shortcuts.reset(),
                        tr("Tous les raccourcis reprennent leur touche d'origine."))
    page.group(tr("Raccourcis clavier"))
    page.help_btn = button(tr("Aide-mémoire (⌘/)"), lambda: ShortcutsHelp(ctx.shortcuts, page.window()).exec(),
                           tr("Ouvrir l'aide-mémoire des raccourcis"))
    page.add(row(page.help_btn), tr("Aide-mémoire"), "raccourcis clavier aide-mémoire liste ⌘/")
    page.shortcuts = ShortcutsEditor(ctx)
    page.add(page.shortcuts, tr("Personnaliser les raccourcis"), "raccourcis clavier touches personnaliser conflit "
             "rétablir commande", key="shortcuts")
    return page.finish()
