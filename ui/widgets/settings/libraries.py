"""Réglages › Bibliothèques : dossiers sources, données, indexation, surveillance, cache, sauvegarde."""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QLabel,
                               QRadioButton, QSpinBox, QVBoxLayout, QWidget)

from core import backup, cache
from core.textutil import plural
from ui import dialogs, style
from ui.backup_service import BackupService
from ui.widgets.settings.base import SettingsPage, button, row
from ui.widgets.switch import Switch

FREQ_LABELS = {"off": "Jamais", "daily": "Chaque jour", "weekly": "Chaque semaine", "monthly": "Chaque mois"}
WATCH_MODES = {"off": "Surveillance inactive.", "watch": "Mode actuel : surveillance en direct des dossiers.",
               "poll": "Mode actuel : vérification périodique (trop de dossiers pour la surveillance en direct)."}


class WatchWidget(QWidget):
    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._watch = w = ctx.watch
        self.switch = Switch("Surveiller les dossiers sources")
        style.name(self.switch, "Surveiller les dossiers sources")
        self.switch.setChecked(w.enabled)
        self.switch.toggled.connect(w.set_enabled)
        self.mode_label = style.secondary_label()      # + explication : les nouveaux motifs sont indexés seuls
        style.name(self.mode_label, "Mode de surveillance des dossiers")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.switch)
        lay.addWidget(style.secondary_label("Les nouveaux motifs ajoutés dans ces dossiers sont indexés automatiquement."))
        lay.addWidget(self.mode_label)
        w.mode_changed.connect(self._sync)
        self._sync()

    def _sync(self, *_a) -> None:
        self.mode_label.setText(WATCH_MODES.get(self._watch.mode, ""))

    def reset(self) -> None:
        self.switch.setChecked(True)


class RestoreDialog(QDialog):
    """Contenu de l'archive + choix « fusionner / remplacer »."""

    def __init__(self, info, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Restaurer une sauvegarde")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"Sauvegarde du {info.created[:10]} · version {info.app_version} · "
                             f"{info.size / 1024 / 1024:.1f} Mo" + (" · vérifiée" if info.verified else "")))
        self.settings_check = QCheckBox("Réglages")
        self.spools_check = QCheckBox("Bobines")
        self.lib_checks: dict[str, QCheckBox] = {}
        self.settings_check.setChecked(info.has_settings)
        self.settings_check.setEnabled(info.has_settings)
        self.spools_check.setChecked(info.has_spools)
        self.spools_check.setEnabled(info.has_spools)
        lay.addWidget(self.settings_check)
        lay.addWidget(self.spools_check)
        for b in info.libraries:
            c = QCheckBox(f"Bibliothèque « {b.name} » (ajoutée comme nouvelle bibliothèque)")
            style.name(c, f"Restaurer la bibliothèque {b.name}")
            c.setChecked(b.has_db)
            c.setEnabled(b.has_db)
            self.lib_checks[b.id] = c
            lay.addWidget(c)
        self.merge_radio = QRadioButton("Fusionner : ajouter ce qui manque, ne rien écraser")
        self.replace_radio = QRadioButton("Remplacer : réglages et bobines actuels remplacés par ceux de l'archive")
        self.merge_radio.setChecked(True)
        grp = QButtonGroup(self)
        for r in (self.merge_radio, self.replace_radio):
            grp.addButton(r)
            lay.addWidget(r)
        bb = QDialogButtonBox()
        bb.addButton("Restaurer", QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton("Annuler", QDialogButtonBox.ButtonRole.RejectRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    @property
    def mode(self) -> str:
        return "replace" if self.replace_radio.isChecked() else "merge"

    def library_ids(self) -> list[str]:
        return [i for i, c in self.lib_checks.items() if c.isChecked()]


class BackupWidget(QWidget):
    def __init__(self, service: BackupService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = s = service
        self.freq_box = QComboBox()
        style.name(self.freq_box, "Fréquence de la sauvegarde automatique")
        for k, text in FREQ_LABELS.items():
            self.freq_box.addItem(text, k)
        self.freq_box.setCurrentIndex(max(0, self.freq_box.findData(s.frequency)))
        self.freq_box.currentIndexChanged.connect(lambda _i: s.set_frequency(self.freq_box.currentData()))
        self.dir_label = QLabel()
        self.dir_label.setWordWrap(True)
        style.name(self.dir_label, "Dossier des sauvegardes")
        self.keep_spin = QSpinBox()
        self.keep_spin.setRange(1, 99)
        self.keep_spin.setSuffix(" sauvegardes conservées")
        style.name(self.keep_spin, "Nombre de sauvegardes conservées")
        self.keep_spin.setValue(s.keep)
        self.keep_spin.valueChanged.connect(s.set_keep)
        self.last_label = QLabel()
        style.name(self.last_label, "Dernière sauvegarde")
        self.status = style.secondary_label()
        style.name(self.status, "État de la sauvegarde")
        self.dir_btn = button("Choisir le dossier…", self._choose_dir)
        self.dir_reset = button("Dossier par défaut", lambda: self._set_dir(None))
        self.now_btn = button("Sauvegarder maintenant", self.backup_now)
        self.restore_btn = button("Restaurer…", self.restore)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(row(QLabel("Sauvegarde automatique"), self.freq_box))
        lay.addWidget(self.dir_label)
        lay.addLayout(row(self.dir_btn, self.dir_reset))
        lay.addWidget(self.keep_spin)
        lay.addWidget(self.last_label)
        lay.addLayout(row(self.now_btn, self.restore_btn))
        lay.addWidget(self.status)
        s.created.connect(self._created)
        s.restored.connect(self._restored)
        s.failed.connect(lambda m: self.status.setText(m))
        s.message.connect(self.status.setText)
        s.state_changed.connect(lambda _b: self._sync())
        self._sync()

    def _sync(self) -> None:
        s = self.service
        self.dir_label.setText(f"Dossier : {s.directory}")
        last = s.last_backup
        self.last_label.setText("Dernière sauvegarde : " + (
            time.strftime("%d/%m/%Y %H:%M", time.localtime(last)) if last else "aucune"))
        for b in (self.now_btn, self.restore_btn, self.dir_btn, self.dir_reset):
            b.setEnabled(not s.running)

    def _choose_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Dossier des sauvegardes", str(self.service.directory))
        if d:
            self._set_dir(d)

    def _set_dir(self, path: str | None) -> None:
        self.service.set_directory(path)
        self._sync()

    def backup_now(self) -> bool:
        ok = self.service.create_now()
        self.status.setText("Sauvegarde en cours…" if ok else "Impossible pour le moment (une opération est en cours).")
        return ok

    def _created(self, path) -> None:
        self.status.setText(f"Sauvegarde enregistrée : {Path(path).name}")
        self._sync()

    def restore(self) -> bool:
        path, _f = QFileDialog.getOpenFileName(self, "Restaurer une sauvegarde", str(self.service.directory),
                                               f"Sauvegardes (*{backup.EXTENSION})")
        return bool(path) and self.restore_from(path)

    def restore_from(self, path: str) -> bool:
        try:
            info = self.service.inspect(path)
        except backup.BackupError as exc:
            self.status.setText(str(exc))
            return False
        dlg = RestoreDialog(info, self)
        if not dlg.exec():
            return False
        if dlg.mode == "replace" and not dialogs.confirm(
                self, "Remplacer vos réglages et bobines",
                "Remplacer les réglages et bobines actuels par ceux de la sauvegarde ?",
                "L'état actuel est d'abord sauvegardé automatiquement.", "Remplacer"):
            return False
        ok = self.service.restore(path, dlg.mode, dlg.library_ids(), settings=dlg.settings_check.isChecked(),
                                  spools=dlg.spools_check.isChecked(), confirm=lambda _k, _n: False)
        self.status.setText("Restauration en cours…" if ok else "Impossible pour le moment.")
        return ok

    def _restored(self, rep) -> None:
        text = "Restauration terminée" if rep.ok else "Restauration terminée avec des problèmes : " + " ".join(rep.errors)
        if rep.libraries:
            text += f" · {plural(len(rep.libraries), 'bibliothèque', 'bibliothèques')}"
        if rep.restart_required:
            text += ". Relancez l'application pour appliquer les réglages restaurés."
        self.status.setText(text)
        self._sync()

    def reset(self) -> None:
        self.freq_box.setCurrentIndex(self.freq_box.findData(backup.DEFAULT_FREQUENCY))
        self.keep_spin.setValue(backup.DEFAULT_KEEP)
        self._set_dir(None)


def build(ctx, folders, indexing, storage, backup_service: BackupService) -> SettingsPage:
    def reset() -> None:
        page.watch.reset()
        storage.limit_box.setCurrentIndex(storage.limit_box.findData(cache.DEFAULT_LIMIT_MB))
        page.backup.reset()

    page = SettingsPage("libraries", "Bibliothèques", "library", reset,
                        "Vos dossiers sources, motifs et sauvegardes existantes ne sont pas touchés.")
    page.group("Dossiers sources et données")
    folders.list.setFixedHeight(120)
    page.add(folders, "Dossiers sources", "dossier source emplacement des données catalogue base ajouter retirer",
             key="folders")
    page.group("Indexation")
    page.add(indexing, "Indexation", "lancer indexer scanner analyser motifs")
    page.watch = WatchWidget(ctx)
    page.add(page.watch, "Surveillance des dossiers", "surveiller automatique nouveaux motifs watch poll")
    page.group("Cache des vignettes")
    page.add(storage, "Cache des vignettes", "vignettes cache vider recharger taille limite stockage")
    page.group("Sauvegarde et restauration")
    page.backup = BackupWidget(backup_service)
    page.add(page.backup, "Sauvegarde et restauration", "sauvegarder restaurer archive fréquence dossier conserver "
             "export import", key="backup")
    return page.finish()
