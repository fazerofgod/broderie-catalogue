"""Réglages › Recherche : sites interrogés par la portée « Explorer » de la barre de recherche."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from core import explore
from core.i18n import tr
from ui import dialogs, style
from ui.explore_actions import KEY_DL_DIR, download_dir
from ui.widgets.settings.base import SettingsPage, button, row

ROLE_ID = Qt.ItemDataRole.UserRole


class ExploreSites(QWidget):
    """Liste cochable des sites (intégrés : activables ; personnalisés : ajout / modification / retrait), enregistrée à chaque geste."""

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._settings = ctx.settings
        self.sites = QListWidget()
        self.sites.setMaximumHeight(190)
        style.name(self.sites, tr("Sites interrogés par Explorer"))
        self.name = QLineEdit()
        self.name.setPlaceholderText(tr("Nom du site"))
        style.name(self.name, tr("Nom du nouveau site"))
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://example.com/search?q={q}")
        style.name(self.url, tr("Adresse de recherche du nouveau site, {q} remplace les mots cherchés"))
        self.var_btn = button(tr("Insérer la variable"), self._insert_var, tr("Insère {q}, remplacé par les mots recherchés"))
        self.var_btn.setToolTip(tr("Insère {q}, remplacé par les mots recherchés"))
        self.var_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)         # le curseur du champ reste en place
        self._editing: str | None = None                            # id du site personnalisé en cours de modification
        self.add_btn = button(tr("Ajouter"), self._add, tr("Ajouter le site à Explorer"))
        self.cancel_btn = button(tr("Annuler"), self._end_edit, tr("Abandonner la modification du site"))
        self.cancel_btn.hide()
        self.edit_btn = button(tr("Modifier"), self._edit, tr("Modifier le site sélectionné"))
        self.remove_btn = button(tr("Retirer"), self._remove, tr("Retirer le site sélectionné"))
        self.hint = style.secondary_label(tr("Une adresse personnalisée commence par https:// et contient {q} à la place "
                                              "des mots cherchés. Elle s'ouvre dans le navigateur."))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.sites)
        lay.addLayout(row(self.edit_btn, self.remove_btn))
        lay.addWidget(self.name)
        lay.addLayout(row(self.url, self.var_btn, stretch=False))
        lay.addLayout(row(self.add_btn, self.cancel_btn))
        lay.addWidget(self.hint)
        self.sites.itemChanged.connect(lambda _i: self._save())
        self.sites.currentItemChanged.connect(lambda *_a: self._sync_remove())
        self.sites.itemDoubleClicked.connect(lambda _i: self._edit())
        self.reload()

    def _data(self) -> list[dict]:
        out = []
        for i in range(self.sites.count()):
            it = self.sites.item(i)
            sid, url = it.data(ROLE_ID)
            out.append({"id": sid, "name": it.text(), "url": url, "enabled": it.checkState() == Qt.CheckState.Checked})
        return out

    def reload(self) -> None:
        self.sites.blockSignals(True)
        self.sites.clear()
        for s in explore.normalize_sites(self._settings.get(explore.KEY_SITES, [])):
            it = QListWidgetItem(s["name"])
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if s["enabled"] else Qt.CheckState.Unchecked)
            it.setData(ROLE_ID, (s["id"], s["url"]))
            if s["url"]:
                it.setToolTip(s["url"])
            self.sites.addItem(it)
        self.sites.blockSignals(False)
        self._sync_remove()

    def _save(self) -> None:
        self._settings.set(explore.KEY_SITES, self._data())

    def _sync_remove(self) -> None:
        it = self.sites.currentItem()
        custom = it is not None and it.data(ROLE_ID)[0].startswith(explore.CUSTOM_PREFIX)
        self.remove_btn.setEnabled(custom)
        self.edit_btn.setEnabled(custom)
        self.edit_btn.setToolTip(tr("Modifier le site sélectionné") if custom or it is None else
                                 tr("Un site intégré se règle dans le code : on peut seulement l'activer ou le désactiver"))

    def _insert_var(self) -> None:
        self.url.insert("{q}")
        self.url.setFocus()

    def _edit(self) -> None:
        it = self.sites.currentItem()
        if it is None or not it.data(ROLE_ID)[0].startswith(explore.CUSTOM_PREFIX):
            return
        self._editing = it.data(ROLE_ID)[0]
        self.name.setText(it.text())
        self.url.setText(it.data(ROLE_ID)[1])
        self.add_btn.setText(tr("Enregistrer"))
        self.cancel_btn.show()
        self.name.setFocus()

    def _end_edit(self) -> None:
        self._editing = None
        self.name.clear()
        self.url.clear()
        self.add_btn.setText(tr("Ajouter"))
        self.cancel_btn.hide()

    def _add(self) -> None:
        name, url = self.name.text().strip(), self.url.text().strip()
        ok = bool(name) and url.startswith("https://") and "{q}" in url
        self.hint.setProperty("role", "secondary" if ok else "danger")      # adresse refusée : aide en couleur d'alerte
        self.hint.style().unpolish(self.hint)
        self.hint.style().polish(self.hint)
        if not ok:
            return
        data = self._data()
        for d in data:
            if d["id"] == self._editing:                            # modification sur place : id et état coché conservés
                d["name"], d["url"] = name, url
                break
        else:
            data.append({"id": explore.custom_id(name, url), "name": name, "url": url, "enabled": True})
        self._settings.set(explore.KEY_SITES, data)
        self._end_edit()
        self.reload()

    def _remove(self) -> None:
        it = self.sites.currentItem()
        if it is not None and it.data(ROLE_ID)[0].startswith(explore.CUSTOM_PREFIX):
            if it.data(ROLE_ID)[0] == self._editing:
                self._end_edit()
            self.sites.takeItem(self.sites.row(it))
            self._save()

    def reset(self) -> None:
        self._settings.set(explore.KEY_SITES, [])
        self._end_edit()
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


def build(ctx) -> SettingsPage:
    def reset() -> None:
        page.sites.reset()
        page.download_dir.reset()

    page = SettingsPage("search", tr("Recherche"), "search", reset,
                        tr("Vos recherches passées ne sont pas touchées."))
    page.group(tr("Sites d'exploration de Ressources"))
    page.sites = ExploreSites(ctx)
    page.add(page.sites, tr("Sites d'exploration de Ressources"),
             "explorer recherche externe sites internet adresse url ajouter retirer bunnycup archive iconify")
    page.group(tr("Téléchargements d'Explorer"))
    page.download_dir = DownloadDir(ctx)
    page.add(page.download_dir, tr("Dossier des téléchargements"),
             "explorer ajouter collection télécharger enregistrer dossier destination")
    return page.finish()
