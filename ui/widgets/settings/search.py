"""Réglages › Recherche : sites interrogés par la portée « Explorer » de la barre de recherche."""
from __future__ import annotations

import json
import unicodedata
from pathlib import Path
from typing import ClassVar

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFileDialog, QLabel, QLineEdit, QListWidgetItem, QSpinBox, QVBoxLayout, QWidget

from core import explore, explore_detail, explore_lists, explore_nas, keychain
from core.explore_sources import art
from core.i18n import tr, trn
from core.nas import DEFAULT_URL
from core.nas.transport import validate_url
from ui import dialogs, style
from ui.explore_actions import KEY_DL_DIR, download_dir
from ui.explore_site_dialog import ExploreSiteDialog
from ui.widgets.fit_list import FitList
from ui.widgets.settings.base import SettingsPage, button, row

ROLE_ID = Qt.ItemDataRole.UserRole
KEY_TTL = "explore_detail_ttl_h"
KEY_DAYS = "explore_history_days"
MAX_IMPORT_BYTES = 1_000_000


def _fold(text: str) -> str:
    """Minuscules sans accents, pour la recherche dans la liste."""
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c))


class ExploreSites(QWidget):
    """Liste cochable des sites (intégrés : activables ; personnalisés : fenêtre d'ajout / modification, export, import)."""

    changed = Signal()              # liste modifiée (case cochée, retrait) : le dialogue d'ajout la relaie à la fenêtre

    def __init__(self, ctx, parent: QWidget | None = None, *, custom_only: bool = False, on_edit=None) -> None:
        """`custom_only` : seulement les sites ajoutés, sans ajout / export / import ; `on_edit(site)` remplace la fenêtre."""
        super().__init__(parent)
        self._ctx, self._settings = ctx, ctx.settings
        self._custom_only, self._on_edit = custom_only, on_edit
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Rechercher un site"))
        self.search.setClearButtonEnabled(True)
        style.name(self.search, tr("Rechercher un site"))
        self.search.textChanged.connect(self.set_filter)
        self.sites = FitList()                  # montre toutes les lignes ; défile seulement si la fenêtre est plafonnée
        self.all_btn = button(tr("Tout sélectionner"), lambda: self._set_all(True), tr("Cocher toutes les sources"))
        self.none_btn = button(tr("Tout désélectionner"), lambda: self._set_all(False), tr("Décocher toutes les sources"))
        style.name(self.sites, tr("Sites interrogés par Explorer"))
        self.add_btn = button(tr("Ajouter…"), self._add, tr("Ajouter un site à Explorer"))
        self.edit_btn = button(tr("Modifier…"), self._edit, tr("Modifier le site sélectionné"))
        self.remove_btn = button(tr("Retirer"), self._remove, tr("Retirer le site sélectionné"))
        self.export_btn = button(tr("Exporter…"), self._export, tr("Exporter les sites personnalisés dans un fichier"))
        self.import_btn = button(tr("Importer…"), self._import, tr("Importer des sites depuis un fichier"))
        self.status = style.secondary_label("")
        self.hint = style.secondary_label(tr("Une adresse personnalisée commence par https:// et contient {q} à la place "
                                              "des mots cherchés. La fenêtre d'ajout la teste avant de l'enregistrer."))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.search)
        lay.addLayout(row(self.all_btn, self.none_btn))
        lay.addWidget(self.sites)
        lay.addLayout(row(*([self.edit_btn, self.remove_btn] if custom_only else
                            [self.add_btn, self.edit_btn, self.remove_btn, self.export_btn, self.import_btn])))
        for b in ((self.add_btn, self.export_btn, self.import_btn) if custom_only else ()):
            b.hide()
        lay.addWidget(self.status)
        lay.addWidget(self.hint)
        self.sites.itemChanged.connect(lambda _i: self._save())
        if hasattr(ctx, "explore_lists_changed"):
            ctx.explore_lists_changed.connect(self.reload)
        self.sites.currentItemChanged.connect(lambda *_a: self._sync_remove())
        self.sites.itemDoubleClicked.connect(lambda _i: self._edit())
        self.reload()

    def _all(self) -> list[dict]:
        return explore.normalize_sites(self._settings.get(explore.KEY_SITES, []))

    def reload(self) -> None:
        self.sites.blockSignals(True)
        self.sites.clear()
        for s in explore_lists.effective_sites(self._settings):     # toutes les sources, intégrées comprises
            kind = tr("Payant") if s["type"] == "paid" else tr("Gratuit")
            origin = " · " + tr("liste {name}", name=s["origin"]) if s.get("origin") else \
                " · " + tr("intégré") if s["id"] in explore.SOURCES else ""
            if s["id"] == explore.NAS_SITE and not explore_nas.available():     # ligne courte : l'astuce remplace le détail
                origin, kind = "", tr("à configurer dans Réglages › Recherche")
            it = QListWidgetItem(f"{s['name']} · {kind}{origin}")
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if s["enabled"] else Qt.CheckState.Unchecked)
            it.setData(ROLE_ID, (s["id"], s["url"]))
            if s["url"]:
                it.setToolTip(s["url"])
            self.sites.addItem(it)
        self.sites.blockSignals(False)
        self.set_filter(self.search.text())
        self._sync_remove()

    def set_filter(self, text: str) -> None:
        """Ne montre que les sites dont le nom ou l'adresse contient `text` (sans casse ni accents)."""
        q = _fold(text.strip())
        for i in range(self.sites.count()):
            it = self.sites.item(i)
            it.setHidden(bool(q) and q not in _fold(it.text() + " " + it.toolTip()))
        self.sites.refit()

    def _set_all(self, checked: bool) -> None:
        """Coche / décoche toutes les sources, une seule sauvegarde."""
        self.sites.blockSignals(True)
        for i in range(self.sites.count()):
            self.sites.item(i).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.sites.blockSignals(False)
        self._save()

    def _save(self) -> None:
        on = {self.sites.item(i).data(ROLE_ID)[0]: self.sites.item(i).checkState() == Qt.CheckState.Checked
              for i in range(self.sites.count())}
        data = self._all()
        for s in data:
            s["enabled"] = on.get(s["id"], s["enabled"])
        ov = self._settings.get(explore_lists.KEY_OVERRIDES, None)       # sites de liste : choix gardé à part
        self._settings.set(explore_lists.KEY_OVERRIDES, {**(ov if isinstance(ov, dict) else {}),
                                                         **{k: v for k, v in on.items() if k.startswith(explore.LIST_PREFIX)}})
        explore.save_sites(self._settings, data)
        self.changed.emit()

    def _current_custom(self) -> dict | None:
        it = self.sites.currentItem()
        sid = it.data(ROLE_ID)[0] if it is not None else ""
        return next((s for s in self._all() if s["id"] == sid and sid.startswith(explore.CUSTOM_PREFIX)), None)

    def _sync_remove(self) -> None:
        custom = self._current_custom() is not None
        it = self.sites.currentItem()
        self.remove_btn.setEnabled(custom)
        self.edit_btn.setEnabled(custom)
        self.edit_btn.setToolTip(tr("Modifier le site sélectionné") if custom or it is None else
                                 tr("Un site intégré se règle dans le code : on peut seulement l'activer ou le désactiver"))

    def _open(self, site: dict | None) -> None:
        if self._on_edit is not None:
            return self._on_edit(site)
        dlg = ExploreSiteDialog(self._ctx, site, self)
        dlg.saved.connect(lambda _s: self.reload())
        dlg.exec()

    def _add(self) -> None:
        self._open(None)

    def _edit(self) -> None:
        site = self._current_custom()
        if site is not None:
            self._open(site)

    def _remove(self) -> None:
        site = self._current_custom()
        if site is not None:
            explore.save_sites(self._settings, [s for s in self._all() if s["id"] != site["id"]])
            self.reload()
            self.changed.emit()

    def _say(self, text: str, danger: bool = False) -> None:
        self.status.setText(text)
        self.status.setProperty("role", "danger" if danger else "secondary")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    def _export(self) -> None:
        path = dialogs.pick_save_file(self, tr("Exporter les sites"), "sites-explorer.json", "JSON (*.json)", "json")
        if not path:
            return
        data = explore_lists.build_export(self._settings)
        try:
            Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as exc:
            return self._say(str(exc), danger=True)
        self._say(tr("Sites exportés : {n}", n=len(data["sites"])))

    def _import(self) -> None:
        path = pick_open(self, tr("Importer des sites"))
        if not path:
            return
        try:
            if Path(path).stat().st_size > MAX_IMPORT_BYTES:
                return self._say(tr("Fichier trop volumineux (1 Mo maximum)."), danger=True)
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            got = explore_lists.apply_import(self._settings, data)
        except (OSError, ValueError) as exc:                # JSONDecodeError est un ValueError
            return self._say(str(exc) or tr("Fichier illisible."), danger=True)
        if got["lists"] and hasattr(self._ctx, "refresh_explore_lists"):
            self._ctx.refresh_explore_lists(True)           # nouveaux abonnements : premier chargement
        self.reload()
        self.changed.emit()
        self._say(tr("Sites importés : {n}", n=got["sites"]))

    def reset(self) -> None:
        explore.save_sites(self._settings, [])
        self.reload()


class ExploreLists(QWidget):
    """Abonnements à des listes de sources : ajout par adresse, mise à jour, retrait, activation."""

    changed = Signal()

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx, self._settings = ctx, ctx.settings
        self.lists = FitList()
        style.name(self.lists, tr("Listes de sources"))
        self.add_btn = button(tr("Ajouter…"), self._add, tr("S'abonner à une liste de sources"))
        self.update_btn = button(tr("Mettre à jour"), self._update, tr("Relire toutes les listes maintenant"))
        self.remove_btn = button(tr("Retirer"), self._remove, tr("Retirer la liste sélectionnée"))
        self.errors = QLabel()
        self.errors.setWordWrap(True)
        self.errors.setProperty("role", "warning")
        self.hint = style.secondary_label(tr("Une liste est un fichier JSON en https (export Explorer) ; ses sites s'ajoutent à "
                                              "ceux que vous avez ajoutés, sans les modifier."))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.lists)
        lay.addLayout(row(self.add_btn, self.update_btn, self.remove_btn))
        lay.addWidget(self.errors)
        lay.addWidget(self.hint)
        self.lists.itemChanged.connect(self._toggled)
        self.lists.currentItemChanged.connect(lambda *_a: self.remove_btn.setEnabled(self.lists.currentItem() is not None))
        if hasattr(ctx, "explore_lists_changed"):
            ctx.explore_lists_changed.connect(self.reload)
        self.reload()

    def reload(self) -> None:
        self.lists.blockSignals(True)
        self.lists.clear()
        errs = []
        for x in explore_lists.get_lists(self._settings):
            when = explore_detail.age_text(x["fetched_at"]) if x["fetched_at"] else tr("jamais mise à jour")
            it = QListWidgetItem(f"{x['name']} · " + trn(n := explore_lists.count_sites(x), "{n} site", "{n} sites") + " · " + when)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if x["enabled"] else Qt.CheckState.Unchecked)
            it.setData(ROLE_ID, x["id"])
            it.setToolTip(x["url"])
            self.lists.addItem(it)
            if x["error"]:
                errs.append(f"{x['name']} : {x['error']}")
        self.lists.blockSignals(False)
        self.errors.setText("\n".join(errs))
        self.errors.setVisible(bool(errs))
        self.remove_btn.setEnabled(self.lists.currentItem() is not None)

    def _done(self) -> None:
        self.reload()
        self.changed.emit()

    def _add(self) -> None:
        url = dialogs.ask_text(self, tr("Ajouter une liste de sources"), tr("Adresse https de la liste (fichier JSON)"))
        if not url:
            return
        name = dialogs.ask_text(self, tr("Ajouter une liste de sources"), tr("Nom de la liste (facultatif)")) or ""
        if explore_lists.add_list(self._settings, url, name) is None:
            self.errors.setText(tr("Adresse refusée : https et hôte public requis, ou liste déjà ajoutée."))
            return self.errors.setVisible(True)
        self._done()
        self._update()

    def _update(self) -> None:
        if hasattr(self._ctx, "refresh_explore_lists"):
            self._ctx.refresh_explore_lists(True)

    def _toggled(self, item) -> None:
        explore_lists.set_enabled(self._settings, item.data(ROLE_ID), item.checkState() == Qt.CheckState.Checked)
        self.changed.emit()

    def _remove(self) -> None:
        it = self.lists.currentItem()
        if it is not None:
            explore_lists.remove_list(self._settings, it.data(ROLE_ID))
            self._done()

    def reset(self) -> None:
        for x in explore_lists.get_lists(self._settings):
            explore_lists.remove_list(self._settings, x["id"])
        self._settings.set(explore_lists.KEY_OVERRIDES, {})
        self.reload()


def pick_open(parent: QWidget, title: str) -> str | None:
    f, _ = QFileDialog.getOpenFileName(parent, title, "", "JSON (*.json)")
    return f or None


class DetailTtl(QWidget):
    """Durée de conservation des fiches ouvertes dans Explorer."""

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._settings = ctx.settings
        self.spin = QSpinBox()
        self.spin.setRange(1, 720)
        self.spin.setSuffix(" h")
        style.name(self.spin, tr("Durée du cache des fiches"))
        self.reload()
        self.spin.valueChanged.connect(lambda v: self._settings.set(KEY_TTL, v))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(row(QLabel(tr("Durée du cache des fiches")), self.spin))

    def reload(self) -> None:
        self.spin.blockSignals(True)
        self.spin.setValue(int(self._settings.get(KEY_TTL, 24) or 24))
        self.spin.blockSignals(False)

    def reset(self) -> None:
        self._settings.set(KEY_TTL, 24)
        self.reload()


class HistoryDays(QWidget):
    """Durée de conservation de l'historique des recherches d'Explorer (les recherches sauvegardées restent)."""

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._settings = ctx.settings
        self.spin = QSpinBox()
        self.spin.setRange(1, 90)
        self.spin.setSuffix(tr(" jours"))
        style.name(self.spin, tr("Durée de l'historique des recherches"))
        self.reload()
        self.spin.valueChanged.connect(lambda v: self._settings.set(KEY_DAYS, v))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(row(QLabel(tr("Durée de l'historique des recherches")), self.spin))

    def reload(self) -> None:
        self.spin.blockSignals(True)
        self.spin.setValue(int(self._settings.get(KEY_DAYS, 7) or 7))
        self.spin.blockSignals(False)

    def reset(self) -> None:
        self._settings.set(KEY_DAYS, 7)
        self.reload()


class ApiKeys(QWidget):
    """Clés d'API des sources qui en exigent une (Smithsonian : clé gratuite api.data.gov). Réglage local, hors dépôt ;
    sans clé, la source n'est jamais interrogée."""

    SIGNUP: ClassVar[dict[str, str]] = {"smithsonian": "https://api.data.gov/signup/", "pixabay": "https://pixabay.com/api/docs/"}

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._settings = ctx.settings
        self.edits: dict[str, QLineEdit] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        for sid, src in art.ART_SOURCES.items():
            if not src["needs_key"]:
                continue
            e = QLineEdit()
            e.setEchoMode(QLineEdit.EchoMode.Password)
            e.setPlaceholderText(tr("Clé d'API (vide : source désactivée)"))
            style.name(e, tr("Clé d'API {site}", site=src["name"]))
            e.editingFinished.connect(self._save)
            self.edits[sid] = e
            lay.addLayout(row(QLabel(src["name"]), e, stretch=False))
            if sid in self.SIGNUP:
                hint = QLabel(f'<a href="{self.SIGNUP[sid]}">{tr("Obtenir une clé gratuite")}</a>')
                hint.setOpenExternalLinks(True)
                lay.addWidget(hint)
        self.reload()

    def _save(self) -> None:
        keys = {sid: e.text().strip() for sid, e in self.edits.items() if e.text().strip()}
        self._settings.set(art.KEY_API_KEYS, keys)
        art.set_keys(keys)

    def reload(self) -> None:
        raw = self._settings.get(art.KEY_API_KEYS, {})
        raw = raw if isinstance(raw, dict) else {}
        for sid, e in self.edits.items():
            e.setText(str(raw.get(sid, "")))

    def reset(self) -> None:
        self._settings.set(art.KEY_API_KEYS, {})
        art.set_keys({})
        self.reload()


class DownloadDir(QWidget):
    """Dossier où « + » enregistre les motifs téléchargés ; vide : premier dossier source actif."""

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.label = QLabel()
        self.label.setWordWrap(True)
        style.name(self.label, tr("Dossier des téléchargements"))
        self.pick_btn = button(tr("Choisir…"), self.pick, tr("Choisir le dossier des téléchargements"))
        self.reset_btn = button(tr("Par défaut"), self.reset, tr("Revenir au premier dossier source"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(QLabel(tr("Dossier des téléchargements")))
        lay.addWidget(self.label)
        lay.addLayout(row(self.pick_btn, self.reset_btn))
        self.refresh()

    def refresh(self) -> None:
        self.label.setText(download_dir(self._ctx) or tr("Aucun dossier source."))

    def pick(self) -> None:
        d = dialogs.pick_dir(self, tr("Choisir le dossier des téléchargements"), download_dir(self._ctx))
        if d:
            self._ctx.settings.set(KEY_DL_DIR, d)
            self.refresh()

    def reset(self) -> None:
        self._ctx.settings.set(KEY_DL_DIR, None)
        self.refresh()


class NasCollection(QWidget):
    """Adresse de la collection partagée du NAS (validée hors thread principal) et état de sa synchronisation."""

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.edit = QLineEdit(explore_nas.effective_url(ctx.settings.get(explore_nas.KEY_URL)))
        self.edit.setPlaceholderText(tr("http://nas.local:8080 ou /Volumes/Random"))
        style.name(self.edit, tr("Adresse du catalogue distant"))
        self.edit.editingFinished.connect(self.commit)
        self._has_token = False
        self._token_edited = False                   # le champ ne montre jamais le jeton : vide ≠ « supprimer » tant qu'on n'a pas tapé
        self.token = QLineEdit()
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        self.token.setPlaceholderText(tr("Code reçu de l'administrateur du catalogue"))
        style.name(self.token, tr("Code d'accès (facultatif)"))
        self.token.textEdited.connect(lambda _t: setattr(self, "_token_edited", True))
        self.token.editingFinished.connect(self.commit_token)
        self.token_info = QLabel(tr("Jeton enregistré dans le Trousseau"))
        self.token_info.hide()
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.hide()
        self.status = QLabel(explore_nas.status_text())
        self.status.setWordWrap(True)
        self.sync_btn = button(tr("Synchroniser maintenant"), self.sync, tr("Synchroniser le catalogue distant"))
        self.sync_btn.setEnabled(bool(self.edit.text().strip()))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        for w in (QLabel(tr("Adresse du catalogue distant")), self.edit, QLabel(tr("Code d'accès (facultatif)")), self.token,
                  self.token_info, self.error, self.status):
            lay.addWidget(w)
        lay.addLayout(row(self.sync_btn))
        # le Trousseau est un sous-processus : lu hors du fil Qt
        ctx.runner.submit(lambda _tc: explore_nas.has_token(), key="nas-token-read", on_result=self._show_token,
                          on_error=lambda _e: None)

    def _show_token(self, stored: bool) -> None:
        self._has_token = bool(stored)
        self.token_info.setVisible(self._has_token)
        if not self._has_token:
            self.status.setText(explore_nas.status_text())       # sans jeton : mode public

    def commit_token(self) -> None:
        if not self._token_edited:
            return
        value = self.token.text().strip()
        self._token_edited = False
        self.token.clear()                           # le jeton ne reste pas dans le champ

        def work(_tc) -> bool:
            (keychain.set_secret(keychain.NAS_TOKEN, value) if value else keychain.delete_secret(keychain.NAS_TOKEN))
            return keychain.get_secret(keychain.NAS_TOKEN) == (value or None)    # relu : l'écriture peut échouer sans erreur

        def done(ok: bool) -> None:
            if not ok:
                self._refused(tr("Impossible d'enregistrer le jeton dans le Trousseau."))
                return
            explore_nas.set_token(value)
            self.error.hide()
            self._show_token(bool(value))
            if self.edit.text().strip():
                self.sync()
        self._ctx.runner.submit(work, key="nas-token-write", on_result=done,
                                on_error=lambda _e: self._refused(tr("Impossible d'enregistrer le jeton dans le Trousseau.")))

    def commit(self) -> None:
        text = self.edit.text().strip()
        if text == explore_nas.effective_url(self._ctx.settings.get(explore_nas.KEY_URL)):
            return
        if not text:
            self._apply("")
            return
        # la validation peut faire un DNS : hors thread principal
        self._ctx.runner.submit(lambda _tc: validate_url(text, explore_nas.has_token()), key="nas-validate", on_result=self._apply,
                                on_error=self._refused)

    def _apply(self, url: str) -> None:
        self.error.hide()
        self._ctx.settings.set(explore_nas.KEY_URL, url)     # "" = désactivé ; absent = adresse par défaut
        explore_nas.apply_setting(url)
        self.edit.setText(url)
        self.sync_btn.setEnabled(bool(url))
        self.status.setText(explore_nas.status_text())
        if url:
            self.sync()

    def _refused(self, message: str) -> None:
        self.error.setText(message)
        self.error.show()

    def sync(self) -> None:
        self.sync_btn.setEnabled(False)
        explore_nas.start_sync(self._ctx.runner, on_result=self._synced,
                               on_progress=lambda d, t, _x: self.status.setText(f"{100 * d // t} %" if t else "…"))

    def _synced(self, state) -> None:
        self.sync_btn.setEnabled(bool(self.edit.text().strip()))
        self.status.setText(explore_nas.status_text(state))

    def reset(self) -> None:
        self.edit.setText(DEFAULT_URL)
        self._ctx.settings.set(explore_nas.KEY_URL, None)
        explore_nas.apply_setting(None)
        self.sync_btn.setEnabled(True)
        self.status.setText(explore_nas.status_text())


def build(ctx) -> SettingsPage:
    def reset() -> None:
        page.sites.reset()
        page.source_lists.reset()
        page.ttl.reset()
        page.history_days.reset()
        page.download_dir.reset()
        page.api_keys.reset()
        page.nas.reset()

    page = SettingsPage("search", tr("Exploration"), "compass", reset,
                        tr("Vos recherches passées ne sont pas touchées."))
    page.group(tr("Sites d'exploration"))
    page.sites = ExploreSites(ctx)
    page.add(page.sites, tr("Sites d'exploration"),
             "explorer recherche externe sites internet adresse url ajouter retirer exporter importer gratuit payant")
    page.group(tr("Listes de sources"))
    page.source_lists = ExploreLists(ctx)
    page.source_lists.changed.connect(page.sites.reload)
    page.add(page.source_lists, tr("Listes de sources"),
             "explorer listes sources abonnement url github mettre à jour sites partagés")
    page.group(tr("Clés d'API"))
    page.api_keys = ApiKeys(ctx)
    page.add(page.api_keys, tr("Clés d'API"), "explorer clé api smithsonian musée dessins références source")
    page.group(tr("Fiches"))
    page.ttl = DetailTtl(ctx)
    page.add(page.ttl, tr("Durée du cache des fiches"), "explorer fiche détail cache durée heures")
    page.group(tr("Historique"))
    page.history_days = HistoryDays(ctx)
    page.add(page.history_days, tr("Durée de l'historique des recherches"),
             "explorer recherche historique conserver durée jours purge supprimer")
    page.group(tr("Téléchargements d'Explorer"))
    page.download_dir = DownloadDir(ctx)
    page.add(page.download_dir, tr("Dossier des téléchargements"),
             "explorer ajouter collection télécharger enregistrer dossier destination")
    page.group(tr("Catalogue distant (NAS)"))
    page.nas = NasCollection(ctx)
    page.add(page.nas, tr("Catalogue distant (NAS)"),
             "explorer nas collection partagée synchroniser index adresse serveur synology volume lecture seule")
    return page.finish()
