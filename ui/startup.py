"""Contrôles de démarrage : instantané (thread UI), vérifications pures, dialogue d'accueil."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget)

from core import deps
from core.i18n import tr, trn
from ui import style
from ui.link import BUSY, READY
from ui.widgets.switch import Switch

KEY_HIDE_IF_OK = "startup_hide_if_ok"
SYMBOLS = {"ok": "✓", "warn": "!", "info": "•"}
ROLES = {"ok": "success", "warn": "warning", "info": "secondary"}
_open: set = set()           # références vivantes : un dialogue sans parent serait collecté


@dataclass(frozen=True)
class Check:
    id: str
    label: str
    ok: bool
    blocking: bool
    detail: str = ""
    level: str = ""            # « ok », « warn » ou « info » ; vide : déduit de `ok`

    @property
    def kind(self) -> str:
        return self.level or ("ok" if self.ok else "warn")


@dataclass(frozen=True)
class Snapshot:
    folders: tuple[str, ...] = ()
    link_kind: str = ""
    link_label: str = ""
    link_configured: bool = False
    simulated: bool = False
    patterns: int = 0
    missing: tuple[str, ...] = field(default_factory=tuple)
    outdated: tuple[str, ...] = ()          # « paquet installée → attendue » (mode source)
    notes: tuple[str, ...] = ()             # composants optionnels absents (fonction dégradée)
    frozen: bool = False


def snapshot(ctx) -> Snapshot:
    """Prise d'état dans le thread UI (rapide) ; `run_checks` n'a plus besoin du contexte."""
    try:
        folders = tuple(f.path for f in ctx.folders.list() if f.enabled)
    except Exception:  # noqa: BLE001 - base illisible : traité comme « aucun dossier »
        folders = ()
    try:
        patterns = int(ctx.db.connection().execute(
            "SELECT COUNT(DISTINCT unit_id) FROM pattern WHERE parse_error IS NULL AND format<>'vip'").fetchone()[0])
    except Exception:  # noqa: BLE001
        patterns = 0
    st = ctx.link.state
    missing, outdated, notes = tuple(deps.missing()), (), ()
    frozen = deps.is_frozen()
    try:
        if frozen:
            broken, notes = deps.frozen_problems()
            missing = tuple(broken) or missing
            notes = tuple(notes)
        else:
            p = deps.plan()
            outdated = tuple(f"{n} {a} → {b}" for n, a, b in p.outdated)
            notes = tuple(tr(deps.OPTIONAL_LABELS[deps.norm(n)]) if deps.norm(n) in deps.OPTIONAL_LABELS
                          else tr("{package} absent", package=n) for n in p.optional_missing)
            if p.model_missing:
                notes += (tr("Reconnaissance visuelle indisponible : composant absent"),)
    except Exception:  # noqa: BLE001 - contrôle impossible : sans effet sur le démarrage
        pass
    return Snapshot(folders, st.kind, st.summary, st.configured, bool(ctx.link.fake or st.simulated),
                    patterns, missing, outdated, tuple(dict.fromkeys(notes)), frozen)


def link_check(snap: Snapshot) -> Check:
    if snap.simulated:
        return Check("link", tr("Lien machine"), True, False, tr("Mode simulation actif"), "info")
    if not snap.link_configured:
        return Check("link", tr("Lien machine"), True, False, tr("Non configuré"), "info")
    return Check("link", tr("Lien machine"), True, False, snap.link_label,
                 "ok" if snap.link_kind in (READY, BUSY) else "info")


def run_checks(snap: Snapshot) -> list[Check]:
    """Pure : accède au disque (dossiers) mais jamais à l'interface ; utilisable hors thread UI."""
    out: list[Check] = []
    if snap.missing and snap.frozen:
        out.append(Check("deps", tr("Composants"), False, True,
                         tr(deps.INCOMPLETE_MESSAGE) + tr(" Détail : ") + ", ".join(tr(m) for m in snap.missing)))
    elif snap.missing:
        out.append(Check("deps", tr("Composants"), False, True,
                         tr("Manquants : {names}", names=", ".join(tr(m) for m in snap.missing))))
    elif snap.outdated:
        out.append(Check("deps", tr("Composants"), False, False,
                         tr("À mettre à jour : {names}", names=", ".join(snap.outdated))))
    else:
        out.append(Check("deps", tr("Composants"), True, True, tr("Tous présents")))
    if snap.notes:
        out.append(Check("optional", tr("Composants optionnels"), True, False, " ; ".join(snap.notes), "info"))
    if not snap.folders:
        out.append(Check("folders", tr("Dossiers sources"), False, True, tr("Aucun dossier actif")))
    else:
        bad = next((p for p in snap.folders
                    if not (os.path.isdir(p) and os.access(p, os.R_OK | os.X_OK))), None)
        if bad is not None:
            out.append(Check("folders", tr("Dossiers sources"), False, True,
                             tr("Introuvable ou illisible : {path}", path=bad)))
        else:
            n = len(snap.folders)
            out.append(Check("folders", tr("Dossiers sources"), True, True,
                             trn(n, "{n} dossier", "{n} dossiers")))
    if snap.patterns > 0:
        out.append(Check("catalog", tr("Catalogue"), True, False,
                         trn(snap.patterns, "{n} motif", "{n} motifs")))
    else:
        out.append(Check("catalog", tr("Catalogue"), True, False, tr("À analyser"), "info"))
    out.append(link_check(snap))
    return out


def all_ok(checks) -> bool:
    return not any(c.blocking and not c.ok for c in checks)


def should_show(settings, checks) -> bool:
    return not (all_ok(checks) and bool(settings.get(KEY_HIDE_IF_OK, True)))


class StartupDialog(QDialog):
    settings_requested = Signal()

    def __init__(self, ctx, checks, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        QShortcut(QKeySequence.StandardKey.Close, self, self.close)       # ⌘W : fenêtre secondaire seulement
        self._ctx = ctx
        self._snap_link: Check | None = None
        self.setModal(False)
        self.title = QLabel()
        self.title.setProperty("role", "title")
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(10)
        self.grid.setVerticalSpacing(8)
        self.grid.setColumnStretch(1, 1)
        self.hide_switch = Switch(tr("Ne pas afficher à chaque lancement si tout est OK"))
        style.name(self.hide_switch, tr("Ne pas afficher à chaque lancement si tout est OK"))
        self.hide_switch.setChecked(bool(ctx.settings.get(KEY_HIDE_IF_OK, True)))
        self.hide_switch.toggled.connect(lambda on: ctx.settings.set(KEY_HIDE_IF_OK, bool(on)))
        self.settings_btn = QPushButton(tr("Ouvrir les paramètres…"))
        self.settings_btn.setAutoDefault(False)
        style.name(self.settings_btn, tr("Ouvrir les paramètres"))
        self.settings_btn.clicked.connect(self._open_settings)
        self.continue_btn = QPushButton(tr("Continuer"))
        style.name(self.continue_btn, tr("Continuer"))
        self.continue_btn.setDefault(True)
        self.continue_btn.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addWidget(self.settings_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.continue_btn)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 16)
        lay.setSpacing(14)
        lay.addWidget(self.title)
        lay.addLayout(self.grid)
        lay.addWidget(self.hide_switch)
        lay.addLayout(buttons)
        self.rows: dict[str, tuple[QLabel, QLabel]] = {}
        self._checks: list[Check] = []
        self.set_checks(checks)
        ctx.link.changed.connect(self._on_link)
        self.continue_btn.setFocus()

    def _open_settings(self) -> None:
        self.settings_requested.emit()
        self.accept()

    def _fill_row(self, c: Check) -> None:
        sym, text = self.rows[c.id]
        k = c.kind
        sym.setText(SYMBOLS[k])
        sym.setProperty("role", ROLES[k])
        text.setText(f"{c.label} — {c.detail}" if c.detail else c.label)
        text.setProperty("role", "")
        for w in (sym, text):
            w.style().unpolish(w)
            w.style().polish(w)
        sym.setAccessibleName({"ok": tr("Réussi"), "warn": tr("À vérifier"), "info": tr("Information")}[k])

    def set_checks(self, checks) -> None:
        self._checks = list(checks)
        ok = all_ok(self._checks)
        self.title.setText(tr("Broderie Catalogue est prêt") if ok else tr("Quelques points à vérifier"))
        self.setWindowTitle(self.title.text())
        for c in self._checks:
            if c.id not in self.rows:
                sym, text = QLabel(), QLabel()
                sym.setAlignment(Qt.AlignmentFlag.AlignCenter)
                sym.setFixedWidth(16)
                text.setMinimumWidth(320)
                text.setWordWrap(True)
                self.grid.addWidget(sym, len(self.rows), 0)
                self.grid.addWidget(text, len(self.rows), 1)
                self.rows[c.id] = (sym, text)
            self._fill_row(c)

    def _on_link(self, _state) -> None:
        """Seule la ligne « Lien machine » évolue ; le titre reste celui du lancement."""
        if "link" not in self.rows:
            return
        c = link_check(snapshot_link(self._ctx))
        self._checks = [c if x.id == "link" else x for x in self._checks]
        self._fill_row(c)


def snapshot_link(ctx) -> Snapshot:
    st = ctx.link.state
    return Snapshot(link_kind=st.kind, link_label=st.summary, link_configured=st.configured,
                    simulated=bool(ctx.link.fake or st.simulated))


def start(ctx, parent: QWidget | None = None, on_dialog=None) -> None:
    """Instantané dans le thread UI, contrôles en arrière-plan, dialogue non modal si nécessaire."""
    snap = snapshot(ctx)

    def show(checks) -> None:
        if not should_show(ctx.settings, checks):
            return
        dlg = StartupDialog(ctx, checks, parent)
        _open.add(dlg)
        dlg.finished.connect(lambda *_a: _open.discard(dlg))
        if on_dialog is not None:
            on_dialog(dlg)
        dlg.show()

    ctx.runner.submit(lambda _tc: run_checks(snap), on_result=show, on_error=lambda *_a: None)
