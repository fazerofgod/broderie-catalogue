"""Réglages › Bibliothèques : dossiers sources, données, indexation, surveillance, cache, sauvegarde."""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QLabel,
                               QListWidget, QListWidgetItem, QRadioButton, QSpinBox, QVBoxLayout, QWidget)

from core import backup, cache
from core.i18n import tr, trn
from core.repos import MotifRepo
from ui import popin
from ui import dialogs, style
from ui.atelier.library import KEY_SAVE_DIR, save_dir
from ui.backup_service import BackupService
from ui.widgets.settings.base import SettingsPage, button, row
from ui.widgets.switch import Switch

def freq_labels() -> dict:
    return {"off": tr("Jamais"), "daily": tr("Chaque jour"), "weekly": tr("Chaque semaine"),
                   "monthly": tr("Chaque mois")}


def watch_modes() -> dict:
    return {"off": tr("Surveillance inactive."), "watch": tr("Mode actuel : surveillance en direct des dossiers."),
                   "poll": tr("Mode actuel : vérification périodique (trop de dossiers pour la surveillance en direct).")}


class WatchWidget(QWidget):
    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._watch = w = ctx.watch
        self.switch = Switch(tr("Surveiller les dossiers sources"))
        style.name(self.switch, tr("Surveiller les dossiers sources"))
        self.switch.setChecked(w.enabled)
        self.switch.toggled.connect(w.set_enabled)
        self.mode_label = style.secondary_label()      # + explication : les nouveaux motifs sont indexés seuls
        style.name(self.mode_label, tr("Mode de surveillance des dossiers"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.switch)
        lay.addWidget(style.secondary_label(tr("Les nouveaux motifs ajoutés dans ces dossiers sont indexés automatiquement.")))
        lay.addWidget(self.mode_label)
        w.mode_changed.connect(self._sync)
        self._sync()

    def _sync(self, *_a) -> None:
        self.mode_label.setText(watch_modes().get(self._watch.mode, ""))

    def reset(self) -> None:
        self.switch.setChecked(True)


class RestoreDialog(QDialog):
    """Contenu de l'archive + choix « fusionner / remplacer »."""

    def __init__(self, info, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Restaurer une sauvegarde"))
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(tr("Sauvegarde du {date} · version {v} · {size} Mo", date=info.created[:10], v=info.app_version,
                                size=f"{info.size / 1024 / 1024:.1f}") + (tr(" · vérifiée") if info.verified else "")))
        self.settings_check = QCheckBox(tr("Réglages"))
        self.spools_check = QCheckBox(tr("Bobines"))
        self.lib_checks: dict[str, QCheckBox] = {}
        self.settings_check.setChecked(info.has_settings)
        self.settings_check.setEnabled(info.has_settings)
        self.spools_check.setChecked(info.has_spools)
        self.spools_check.setEnabled(info.has_spools)
        lay.addWidget(self.settings_check)
        lay.addWidget(self.spools_check)
        for b in info.libraries:
            c = QCheckBox(tr("Bibliothèque « {name} » (ajoutée comme nouvelle bibliothèque)", name=b.name))
            style.name(c, tr("Restaurer la bibliothèque {name}", name=b.name))
            c.setChecked(b.has_db)
            c.setEnabled(b.has_db)
            self.lib_checks[b.id] = c
            lay.addWidget(c)
        self.merge_radio = QRadioButton(tr("Fusionner : ajouter ce qui manque, ne rien écraser"))
        self.replace_radio = QRadioButton(tr("Remplacer : réglages et bobines actuels remplacés par ceux de l'archive"))
        self.merge_radio.setChecked(True)
        grp = QButtonGroup(self)
        for r in (self.merge_radio, self.replace_radio):
            grp.addButton(r)
            lay.addWidget(r)
        bb = QDialogButtonBox()
        bb.addButton(tr("Restaurer"), QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton(tr("Annuler"), QDialogButtonBox.ButtonRole.RejectRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        popin.embed(self)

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
        style.name(self.freq_box, tr("Fréquence de la sauvegarde automatique"))
        for k, text in freq_labels().items():
            self.freq_box.addItem(text, k)
        self.freq_box.setCurrentIndex(max(0, self.freq_box.findData(s.frequency)))
        self.freq_box.currentIndexChanged.connect(lambda _i: s.set_frequency(self.freq_box.currentData()))
        self.dir_label = QLabel()
        self.dir_label.setWordWrap(True)
        style.name(self.dir_label, tr("Dossier des sauvegardes"))
        self.keep_spin = QSpinBox()
        self.keep_spin.setRange(1, 99)
        self.keep_spin.setSuffix(tr(" sauvegardes conservées"))
        style.name(self.keep_spin, tr("Nombre de sauvegardes conservées"))
        self.keep_spin.setValue(s.keep)
        self.keep_spin.valueChanged.connect(s.set_keep)
        self.last_label = QLabel()
        style.name(self.last_label, tr("Dernière sauvegarde"))
        self.status = style.secondary_label()
        style.name(self.status, tr("État de la sauvegarde"))
        self.dir_btn = button(tr("Choisir le dossier…"), self._choose_dir)
        self.dir_reset = button(tr("Dossier par défaut"), lambda: self._set_dir(None))
        self.now_btn = button(tr("Sauvegarder maintenant"), self.backup_now)
        self.restore_btn = button(tr("Restaurer…"), self.restore)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(row(QLabel(tr("Sauvegarde automatique")), self.freq_box))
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
        self.dir_label.setText(tr("Dossier : {path}", path=s.directory))
        last = s.last_backup
        self.last_label.setText(tr("Dernière sauvegarde : {when}", when=(
            time.strftime("%d/%m/%Y %H:%M", time.localtime(last)) if last else tr("aucune"))))
        for b in (self.now_btn, self.restore_btn, self.dir_btn, self.dir_reset):
            b.setEnabled(not s.running)

    def _choose_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("Dossier des sauvegardes"), str(self.service.directory))
        if d:
            self._set_dir(d)

    def _set_dir(self, path: str | None) -> None:
        self.service.set_directory(path)
        self._sync()

    def backup_now(self) -> bool:
        ok = self.service.create_now()
        self.status.setText(tr("Sauvegarde en cours…") if ok else
                            tr("Impossible pour le moment (une opération est en cours)."))
        return ok

    def _created(self, path) -> None:
        self.status.setText(tr("Sauvegarde enregistrée : {name}", name=Path(path).name))
        self._sync()

    def restore(self) -> bool:
        path, _f = QFileDialog.getOpenFileName(self, tr("Restaurer une sauvegarde"), str(self.service.directory),
                                               tr("Sauvegardes (*{ext})", ext=backup.EXTENSION))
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
                self, tr("Remplacer vos réglages et bobines"),
                tr("Remplacer les réglages et bobines actuels par ceux de la sauvegarde ?"),
                tr("L'état actuel est d'abord sauvegardé automatiquement."), tr("Remplacer")):
            return False
        ok = self.service.restore(path, dlg.mode, dlg.library_ids(), settings=dlg.settings_check.isChecked(),
                                  spools=dlg.spools_check.isChecked(), confirm=lambda _k, _n: False)
        self.status.setText(tr("Restauration en cours…") if ok else tr("Impossible pour le moment."))
        return ok

    def _restored(self, rep) -> None:
        text = tr("Restauration terminée") if rep.ok else \
            tr("Restauration terminée avec des problèmes : {errors}", errors=" ".join(rep.errors))
        if rep.libraries:
            text += " · " + trn(len(rep.libraries), "{n} bibliothèque", "{n} bibliothèques")
        if rep.restart_required:
            text += ". " + tr("Relancez l'application pour appliquer les réglages restaurés.")
        self.status.setText(text)
        self._sync()

    def reset(self) -> None:
        self.freq_box.setCurrentIndex(self.freq_box.findData(backup.DEFAULT_FREQUENCY))
        self.keep_spin.setValue(backup.DEFAULT_KEEP)
        self._set_dir(None)


class ExcludedDialog(QDialog):
    """Liste à cocher des fichiers retirés du catalogue ; « Réintégrer » renvoie les cochés."""

    def __init__(self, paths: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Motifs retirés du catalogue"))
        lay = QVBoxLayout(self)
        lay.addWidget(style.secondary_label(tr("Les fichiers cochés reviennent dans le catalogue à la prochaine indexation, "
                                               "sans leurs anciens tags ni notes.")))
        self.list = QListWidget()
        style.name(self.list, tr("Fichiers retirés du catalogue"))
        for p in paths:
            f = Path(p)
            it = QListWidgetItem(f"{f.parent.name}/{f.name}")
            it.setToolTip(p)
            it.setData(Qt.ItemDataRole.UserRole, p)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked)
            self.list.addItem(it)
        lay.addWidget(self.list)
        bb = QDialogButtonBox()
        bb.addButton(tr("Réintégrer"), QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton(tr("Annuler"), QDialogButtonBox.ButtonRole.RejectRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        popin.embed(self)

    def checked(self) -> list[str]:
        items = (self.list.item(i) for i in range(self.list.count()))
        return [it.data(Qt.ItemDataRole.UserRole) for it in items if it.checkState() == Qt.CheckState.Checked]


class ExcludedWidget(QWidget):
    """Motifs « Retirés du catalogue » : leurs fichiers restent sur le disque et peuvent être réintégrés."""

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.label = style.secondary_label()
        self.manage_btn = button(tr("Gérer…"), self.manage, tr("Choisir les motifs retirés à réintégrer"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(QLabel(tr("Motifs retirés du catalogue")))
        lay.addWidget(self.label)
        lay.addLayout(row(self.manage_btn))
        self.refresh()

    def refresh(self) -> None:
        n = len(MotifRepo(self._ctx.db).excluded_paths())
        self.label.setText(trn(n, "{n} fichier retiré, conservé sur le disque.", "{n} fichiers retirés, conservés sur le disque."))
        self.manage_btn.setEnabled(n > 0)

    def manage(self) -> bool:
        """Ouvre la liste ; True si des fichiers ont été réintégrés (indexation relancée si possible)."""
        repo = MotifRepo(self._ctx.db)
        dlg = ExcludedDialog(repo.excluded_paths(), self)
        chosen = dlg.checked() if dlg.exec() == QDialog.DialogCode.Accepted else []
        if not chosen:
            return False
        repo.include_paths(chosen)
        self.refresh()
        if not self._ctx.indexing.start():
            dialogs.notify(self, tr("Motifs retirés du catalogue"),
                           tr("Ils réapparaîtront à la prochaine indexation."))
        return True

    def showEvent(self, e) -> None:                     # la liste change à chaque retrait depuis le catalogue
        self.refresh()
        super().showEvent(e)


class AtelierDirWidget(QWidget):
    """Dossier où « Enregistrer dans la bibliothèque » (Atelier) écrit ; vide : premier dossier source actif."""

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.label = QLabel()
        self.label.setWordWrap(True)
        style.name(self.label, tr("Dossier d'enregistrement de l'Atelier"))
        self.pick_btn = button(tr("Choisir…"), self.pick, tr("Choisir le dossier d'enregistrement de l'Atelier"))
        self.reset_btn = button(tr("Par défaut"), self.reset, tr("Revenir au premier dossier source"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(QLabel(tr("Dossier d'enregistrement de l'Atelier")))
        lay.addWidget(self.label)
        lay.addLayout(row(self.pick_btn, self.reset_btn))
        self.refresh()

    def refresh(self) -> None:
        d = save_dir(self._ctx)
        self.label.setText(d or tr("Aucun dossier source."))

    def pick(self) -> None:
        d = dialogs.pick_dir(self, tr("Choisir le dossier d'enregistrement de l'Atelier"), save_dir(self._ctx))
        if d:
            self._ctx.settings.set(KEY_SAVE_DIR, d)
            self.refresh()

    def reset(self) -> None:
        self._ctx.settings.set(KEY_SAVE_DIR, None)
        self.refresh()


def build(ctx, folders, indexing, storage, backup_service: BackupService) -> SettingsPage:
    def reset() -> None:
        page.watch.reset()
        storage.limit_box.setCurrentIndex(storage.limit_box.findData(cache.DEFAULT_LIMIT_MB))
        page.backup.reset()
        page.atelier_dir.reset()

    page = SettingsPage("libraries", tr("Bibliothèques"), "library", reset,
                        tr("Vos dossiers sources, motifs et sauvegardes existantes ne sont pas touchés."))
    page.group(tr("Dossiers sources et données"))
    folders.list.setFixedHeight(120)
    page.add(folders, tr("Dossiers sources"), "dossier source emplacement des données catalogue base ajouter retirer",
             key="folders")
    page.excluded = ExcludedWidget(ctx)
    page.add(page.excluded, tr("Motifs retirés du catalogue"), "retirer retiré exclu masqué réintégrer restaurer motif "
             "fichier caché", key="excluded")
    page.atelier_dir = AtelierDirWidget(ctx)
    page.add(page.atelier_dir, tr("Dossier d'enregistrement de l'Atelier"),
             "atelier enregistrer bibliothèque dossier destination numérisation")
    page.group(tr("Indexation"))
    page.add(indexing, tr("Indexation"), "lancer indexer scanner analyser motifs")
    page.watch = WatchWidget(ctx)
    page.add(page.watch, tr("Surveillance des dossiers"), "surveiller automatique nouveaux motifs watch poll")
    page.group(tr("Cache des vignettes"))
    page.add(storage, tr("Cache des vignettes"), "vignettes cache vider recharger taille limite stockage")
    page.group(tr("Sauvegarde et restauration"))
    page.backup = BackupWidget(backup_service)
    page.add(page.backup, tr("Sauvegarde et restauration"), "sauvegarder restaurer archive fréquence dossier conserver "
             "export import", key="backup")
    return page.finish()
