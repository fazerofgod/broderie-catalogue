"""Panneau Tags : arbre de familles (repliables) et de tags, filtrage, rangement manuel.

En bas de l'arbre (sous un filet) : « Modèles importés », puis « Sans tag » et « À valider », les deux entrées de classement.
Navigation exclusive : une entrée choisie ici désélectionne la bibliothèque et les dossiers (et inversement).

Gestes : clic = filtre (tag, famille = au moins un de ses tags, « Sans tag », « À valider ») ; glisser un
tag sur une famille = le ranger ; glisser un tag sur un autre = fusionner (confirmation) ;
glisser une famille entre deux familles = réordonner ; double-clic = renommer ; clic droit = tout le reste."""
from __future__ import annotations

import dataclasses

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtGui import QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QHBoxLayout, QLabel, QLineEdit, QMenu,
                               QToolButton, QVBoxLayout, QWidget)

from core.i18n import tr, trn
from core.models import Filtres
from core.repos.motifs import EMPTY_MAX
from core.repos import MotifRepo, TagError, TagExists
from core.repos.tag_families import TagFamilyRepo
from core.repos.terms import TAG_TERMS
from core.tag_names import label
from core.textutil import fold_text, normalize_spaces, term_key
from ui import anim, dialogs, style
from ui.widgets.sidebar import HEAD_BTN
from ui.state import CatalogueState, TAG_ALL, TAG_EMPTY, TAG_IMPORTED, TAG_NONE, TAG_PENDING, family_filter, is_family_filter
from ui.theme import icons, tokens as tk
from ui.widgets.terms_dialog import TermsDialog
from ui.widgets.tag_tree import KEY_SEP, ROLE_KEY, TagTree, family_key, family_of, is_family_key

ROLE_STORED = Qt.ItemDataRole.UserRole + 1      # nom stocké (FR) d'un nœud, pour que le filtre trouve aussi lui


def label_none() -> str:
    return tr("Sans tag")


def label_imported() -> str:
    return tr("Modèles importés")


def label_pending() -> str:
    return tr("À valider")


def label_empty() -> str:
    return tr("Vignette vide")


def label_nofamily() -> str:
    return tr("Sans famille")


ROW = 28
KEY_ALL, KEY_NONE, KEY_PENDING, KEY_EMPTY, KEY_IMPORTED = "all", "none", "pending", "empty", "imported"
_SPECIAL = {TAG_ALL: KEY_ALL, TAG_NONE: KEY_NONE, TAG_PENDING: KEY_PENDING, TAG_EMPTY: KEY_EMPTY, TAG_IMPORTED: KEY_IMPORTED}


def swatch(color: str | None, size: int = 14) -> QIcon:
    dpr = max(2.0, QGuiApplication.primaryScreen().devicePixelRatio() if QGuiApplication.primaryScreen() else 2.0)
    px = QPixmap(round(size * dpr), round(size * dpr))
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(dpr / 2, dpr / 2)
    p.setBrush(tk.qcolor(color or tk.TAG_NEUTRAL))
    p.setPen(tk.qcolor(tk.for_palette(QGuiApplication.palette()).text2))
    p.drawEllipse(3, 3, size * 2 - 6, size * 2 - 6)
    p.end()
    px.setDevicePixelRatio(dpr)
    return QIcon(px)


def to_key(value: object) -> object:
    """Valeur de `state.tag_filter` -> clé d'élément de l'arbre."""
    if is_family_filter(value):
        return family_key(value[1])
    return _SPECIAL.get(value, value) if isinstance(value, str) else value


def to_filter(key: object) -> object:
    """Clé d'élément -> valeur de `state.tag_filter`."""
    if is_family_key(key):
        return family_filter(family_of(key))
    return {v: k for k, v in _SPECIAL.items()}.get(key, key)


class TagsPanel(QWidget):
    content_changed = Signal()           # hauteur de contenu modifiée (lignes, recherche, état d'analyse)
    filter_activated = Signal()          # l'utilisateur a choisi une entrée de l'arbre (clic ou clavier)

    def __init__(self, ctx, state: CatalogueState, parent=None) -> None:
        super().__init__(parent)
        self._ctx, self._state = ctx, state
        self._building = False
        self._open: set[int | None] = set()          # familles dépliées par l'utilisateur
        self.add_btn = self._btn("plus", tr("Ajouter un tag"), tr("Ajouter un tag"))
        self.rename_btn = self._btn("edit", tr("Renommer le tag ou la famille"), tr("Renommer le tag"))
        self.search_btn = self._btn("search", tr("Rechercher dans les tags"), tr("Rechercher dans les tags"))
        self.search_btn.setCheckable(True)
        # état « afficher aussi les vides » : réglable par le menu « … » du bloc (pas de bouton visible)
        self.empty_btn = self._btn("eye", tr("Afficher aussi les familles et tags sans motif"), tr("Afficher les vides"))
        self.empty_btn.setCheckable(True)
        self.empty_btn.hide()
        self._search_open = False
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Filtrer les tags…"))
        self.search.setClearButtonEnabled(True)
        self.search.installEventFilter(self)                          # Échap : efface et masque
        style.name(self.search, tr("Filtrer les tags"), tr("Filtre l'arbre des familles et des tags"))
        for b in self.search.findChildren(QToolButton):              # bouton « effacer » interne du champ
            style.name(b, tr("Effacer le filtre des tags"))
        self.tree = TagTree()
        self.list = self.tree                        # alias historique
        self.tree.setIconSize(QSize(14, 14))
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        style.name(self.tree, tr("Familles de tags"),
                   tr("Cliquer filtre la grille ; glisser un tag sur une famille le range, sur un autre le fusionne"))
        self.status = QLabel()
        self.status.setProperty("role", "secondary")
        self.status.setWordWrap(True)
        self.status.hide()
        style.name(self.status, tr("Analyse automatique des motifs"))
        self.cancel_btn = self._btn("x", tr("Interrompre l'analyse"), tr("Interrompre l'analyse automatique"))
        self.cancel_btn.hide()
        top = QHBoxLayout()
        top.setContentsMargins(0, 2, 0, 4)
        top.setSpacing(4)
        top.addWidget(self.search, 1)
        self.search_row = QWidget()                                   # juste sous l'en-tête du bloc ; masqué par défaut
        self.search_row.setLayout(top)
        self.search_row.setVisible(False)
        self._search_collapser = anim.Collapser(self.search_row)
        bottom = QHBoxLayout()
        bottom.setContentsMargins(2, 2, 0, 2)
        bottom.addWidget(self.status, 1)
        bottom.addWidget(self.cancel_btn)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 0, 6, 0)
        lay.setSpacing(0)
        lay.addWidget(self.search_row)
        lay.addWidget(self.tree, 1)
        lay.addLayout(bottom)
        self.add_btn.clicked.connect(lambda: self.create_interactive())
        self.rename_btn.clicked.connect(lambda: self.rename_interactive())
        self.search_btn.toggled.connect(lambda on: self.set_search_open(on))
        self.empty_btn.toggled.connect(lambda _on: self.refresh())
        self.cancel_btn.clicked.connect(lambda: self._autotag_cancel())
        self.search.textChanged.connect(lambda _t: self._apply_search())
        self.tree.currentItemChanged.connect(self._current)
        self.tree.itemClicked.connect(lambda _it, _c: self._clicked())
        self.tree.itemDoubleClicked.connect(lambda it, _c: self._rename_item(it))
        self.tree.itemExpanded.connect(lambda it: self._toggled(it, True))
        self.tree.itemCollapsed.connect(lambda it: self._toggled(it, False))
        self.tree.itemExpanded.connect(lambda _it: self.content_changed.emit())
        self.tree.itemCollapsed.connect(lambda _it: self.content_changed.emit())
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.drop_requested.connect(lambda dragged, target, where: self.handle_drop(dragged, target, where))
        self._counted_text = ""                      # recherche prise en compte par les compteurs
        state.tags_changed.connect(self.refresh)
        state.query_started.connect(self._text_moved)
        state.tag_filter_changed.connect(self.sync_selection)
        auto = getattr(ctx, "autotag", None)
        if auto is not None:
            auto.started.connect(self._auto_started)
            auto.progress.connect(self._auto_progress)
            auto.finished.connect(self._auto_finished)
            auto.changed.connect(self._auto_changed)      # méthode liée : déconnectée à la destruction du panneau
            auto.live_changed.connect(self._live_refresh)
            auto.failed.connect(self._auto_failed)
            auto.notice.connect(self._auto_notice)
        self.refresh()

    # --- dépôts ------------------------------------------------------------------------------
    @property
    def _families(self) -> TagFamilyRepo:
        return TagFamilyRepo(self._ctx.db)

    def _btn(self, icon: str, tip: str, name: str) -> QToolButton:
        b = QToolButton()
        b.setToolTip(tip)
        b.setAutoRaise(True)
        b.setProperty("iconname", icon)
        b.setIconSize(QSize(14, 14))
        b.setFixedSize(HEAD_BTN, HEAD_BTN)
        style.name(b, name)
        return b

    def set_tokens(self, t) -> None:
        self.tree.tokens = t
        for b in (self.add_btn, self.rename_btn, self.search_btn, self.empty_btn, self.cancel_btn):
            b.setIcon(icons.icon(b.property("iconname"), t, 14))
        self.refresh()

    # --- recherche (loupe de l'en-tête) -----------------------------------------------------------------
    @property
    def search_open(self) -> bool:
        return self._search_open

    def set_search_open(self, on: bool) -> None:
        """Affiche/masque le champ sous l'en-tête ; ouvrir donne le focus, fermer efface le filtre."""
        on = bool(on)
        if self.search_btn.isChecked() != on:
            self.search_btn.blockSignals(True)
            self.search_btn.setChecked(on)
            self.search_btn.blockSignals(False)
        if on == self._search_open:
            return
        self._search_open = on
        if not on:
            self.search.clear()                                       # relance _apply_search : arbre complet
            if self.search.hasFocus():
                self.tree.setFocus()
        self._search_collapser.set_open(on)
        if on:
            anim.fade_in(self.search)
            self.search.setFocus()
        self.content_changed.emit()

    def eventFilter(self, obj, ev) -> bool:
        if obj is self.search and ev.type() == QEvent.Type.KeyPress and ev.key() == Qt.Key.Key_Escape:
            self.set_search_open(False)
            return True
        return super().eventFilter(obj, ev)

    def content_height(self) -> int:
        """Hauteur souhaitée du corps : champ de recherche (si ouvert) + toutes les lignes + état d'analyse."""
        m = self.layout().contentsMargins()
        h = m.top() + m.bottom() + self.tree.content_height()
        if self._search_open:
            h += self.search_row.sizeHint().height()
        if not self.status.isHidden() or not self.cancel_btn.isHidden():
            h += self.status.sizeHint().height() + 4
        return h

    def minimumSizeHint(self) -> QSize:
        return QSize(0, ROW)

    def block_menu(self, menu: QMenu) -> None:
        """Entrées du menu « … » du bloc : les actions retirées de l'en-tête restent accessibles ici."""
        menu.addAction(tr("Masquer la recherche") if self._search_open else tr("Rechercher…"),
                       lambda: self.set_search_open(not self._search_open))
        menu.addAction(tr("Nouveau tag…"), lambda: self.create_interactive())
        menu.addAction(tr("Nouvelle famille…"), lambda: self.create_family_interactive())
        ren = menu.addAction(tr("Renommer…"), lambda: self.rename_interactive())
        ren.setEnabled(self.rename_btn.isEnabled())
        dele = menu.addAction(tr("Supprimer…"), lambda: self.delete_interactive())
        dele.setEnabled(self.rename_btn.isEnabled())
        menu.addSeparator()
        vides = menu.addAction(tr("Afficher les familles et tags vides"))
        vides.setCheckable(True)
        vides.setChecked(self.empty_btn.isChecked())
        vides.toggled.connect(self.empty_btn.setChecked)

    # --- arbre ---------------------------------------------------------------------------------
    def _count(self, **crit) -> int:
        return MotifRepo(self._ctx.db).count(Filtres(texte=self._counted_text, inclure_illisibles=False, **crit))

    def _text_moved(self) -> None:
        """La recherche a changé : les compteurs ne portent que sur ses résultats."""
        if self._state.texte.strip() != self._counted_text:
            self.refresh()

    def _item(self, text: str, key: object, *, color: str | None = None, icon: bool = True, flags=(),
              bold: bool = False, tip: str = ""):
        from PySide6.QtWidgets import QTreeWidgetItem
        it = QTreeWidgetItem([text])
        it.setFont(0, style.tabular(it.font(0)))          # compteurs « (12) » alignés
        it.setData(0, ROLE_KEY, key)
        it.setSizeHint(0, QSize(0, ROW))
        base = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        for f in flags:
            base |= f
        it.setFlags(base)
        if icon:
            it.setIcon(0, swatch(color))
        if bold:
            f = it.font(0)
            f.setBold(True)
            it.setFont(0, f)
        if tip:
            it.setToolTip(0, tip)
        return it

    def _set_icon(self, it, name: str) -> None:
        if self.tree.tokens is not None:
            it.setIcon(0, icons.icon(name, self.tree.tokens, 15))

    def _auto_changed(self) -> None:
        self._state.notify_tags()

    def _live_refresh(self) -> None:
        """Compteurs en direct pendant l'analyse ; la grille n'est rechargée que si un filtre de tag est actif
        (et jamais pendant un glisser/clic). Ignoré pendant un renommage en cours."""
        if self.tree.state() == QAbstractItemView.State.EditingState:
            return
        self._state.tags_changed.emit()
        if self._state.tag_filter != TAG_ALL and not QApplication.mouseButtons():
            self._state.reload(keep=True)

    def refresh(self) -> None:
        scroll = self.tree.verticalScrollBar().value()
        sel = to_key(self._state.tag_filter)
        drag, drop = Qt.ItemFlag.ItemIsDragEnabled, Qt.ItemFlag.ItemIsDropEnabled
        tags_repo = self._state.tags
        tags = tags_repo.list()
        families = self._families.list()
        fam_counts = self._families.unit_counts()
        auto_only = tags_repo.auto_only_ids()
        self._counted_text = self._state.texte.strip()
        if self._counted_text:
            motifs = MotifRepo(self._ctx.db)
            crit = Filtres(texte=self._counted_text, inclure_illisibles=False)
            by_tag = motifs.tag_counts(crit)
            tags = [dataclasses.replace(t, count=by_tag.get(t.id, 0)) for t in tags]
            fam_counts = motifs.tag_counts(crit, par_famille=True)
            pending = self._count(a_valider=True)
        else:
            pending = tags_repo.pending_units()
        empties = self._count(seulement_vides=True)
        self._building = True
        self.tree.blockSignals(True)
        self.tree.clear()
        show_empty = self.empty_btn.isChecked()
        by_family: dict[int | None, list] = {}
        for t in tags:
            if not (show_empty or t.count or t.id == sel):      # vides masqués, sauf le tag filtré
                continue
            by_family.setdefault(t.family_id, []).append(t)
        sel_tag = next((t for t in tags if t.id == sel), None) if isinstance(sel, int) else None
        groups = [(f.id, f.name, f.color, f.builtin, label(f)) for f in families]
        if by_family.get(None):
            groups.append((None, label_nofamily(), None, True, label_nofamily()))
        groups = [g for g in groups if show_empty or by_family.get(g[0]) or fam_counts.get(g[0]) or family_key(g[0]) == sel]
        others = TAG_TERMS.all_terms(self._ctx.db.connection())
        for fid, stored, color, builtin, name in groups:
            kids = sorted(by_family.get(fid, []), key=lambda t: fold_text(label(t)))
            node = self._item(f"{name}  ({fam_counts.get(fid, 0)})", family_key(fid), color=color,
                              flags=(drop,) if fid is None else (drag, drop),
                              tip=tr("{name} : {motifs}, {tags}", name=name,
                                     motifs=trn(fam_counts.get(fid, 0), "{n} motif", "{n} motifs"),
                                     tags=trn(len(kids), "{n} tag", "{n} tags"))
                              + ("" if fid is None or builtin else tr(" · famille personnalisée")))
            node.setData(0, ROLE_STORED, stored)
            self.tree.addTopLevelItem(node)
            for t in kids:
                auto = t.id in auto_only
                shown = label(t)
                more = [x for x in others.get(t.id, []) if term_key(x) != term_key(shown)]
                child = self._item(f"{shown}  ({t.count})", t.id, color=t.color,
                                   flags=(drag, drop),
                                   tip=tr("{name} : {motifs}", name=shown, motifs=trn(t.count, "{n} motif", "{n} motifs"))
                                   + (tr(" · posé seulement automatiquement : à valider") if auto else "")
                                   + ("\n" + tr("Autres noms : {names}", names=", ".join(more)) if more else ""))
                child.setData(0, ROLE_STORED, t.name)
                if auto:                                   # posé seulement automatiquement : italique (l'infobulle l'explique)
                    f = child.font(0)
                    f.setItalic(True)
                    child.setFont(0, f)
                node.addChild(child)
            node.setExpanded(fid in self._open or (sel_tag is not None and sel_tag.family_id == fid)
                             or bool(self.search.text().strip()))
        # entrées de classement : sous les familles, séparées par un filet discret
        sep = self._item("", KEY_SEP, icon=False)
        sep.setFlags(Qt.ItemFlag.NoItemFlags)
        self.tree.addTopLevelItem(sep)
        imported = self._item(f"{label_imported()}  ({self._count(importes=True)})", KEY_IMPORTED, icon=False,
                              tip=tr("Motifs venus de l'Explorer, du NAS ou d'un import"))
        self._set_icon(imported, "import")
        self.tree.addTopLevelItem(imported)
        none = self._item(f"{label_none()}  ({self._count(sans_tag=True)})", KEY_NONE, icon=False,
                          tip=tr("Motifs sans aucun tag : à classer"))
        self._set_icon(none, "tag-off")
        self.tree.addTopLevelItem(none)
        if pending or sel == KEY_PENDING:                  # reste visible tant qu'elle est ouverte (« Tout est classé »)
            pend = self._item(f"{label_pending()}  ({pending})", KEY_PENDING, icon=False,
                              tip=tr("Motifs ayant des tags ajoutés automatiquement, pas encore validés"))
            self._set_icon(pend, "clock")
            self.tree.addTopLevelItem(pend)
        if empties or sel == KEY_EMPTY:
            vide = self._item(f"{label_empty()}  ({empties})", KEY_EMPTY, icon=False,
                              tip=tr("Motifs vides ou presque (aucun point ou moins de {max}), masqués des autres vues", max=EMPTY_MAX))
            self._set_icon(vide, "image-off")
            self.tree.addTopLevelItem(vide)
        target = self.tree.find(sel) if sel != KEY_ALL else None
        self._set_selected(target)
        self.tree.blockSignals(False)
        self._building = False
        self._apply_search()
        self.tree.verticalScrollBar().setValue(scroll)
        self._update_buttons()
        self.content_changed.emit()
        if sel != KEY_ALL and target is None:         # le tag ou la famille filtrée a disparu
            self._state.set_tag_filter(TAG_ALL)

    def _set_selected(self, item) -> None:
        """Sélectionne `item` (None : aucune entrée, ni sélection ni courant). Appelé signaux bloqués."""
        self.tree.clearSelection()
        self.tree.setCurrentItem(item)
        if item is None:
            self.tree.selectionModel().clearCurrentIndex()
        else:
            item.setSelected(True)

    def sync_selection(self) -> None:
        """Reflète le filtre actif sans rien déclencher : aucune entrée sélectionnée si le filtre est « aucun »
        (une entrée de la bibliothèque ou un dossier est alors active : navigation exclusive)."""
        sel = to_key(self._state.tag_filter)
        target = self.tree.find(sel) if sel != KEY_ALL else None
        stale_pending = (sel != KEY_PENDING and self.tree.find(KEY_PENDING) is not None
                         and not self._state.tags.pending_units())      # « À valider » ouverte puis quittée : retirée
        if (target is None and sel != KEY_ALL) or stale_pending:
            self.refresh()                           # entrée absente de l'arbre (créée depuis) ou périmée : reconstruit
            return
        self._building = True
        self.tree.blockSignals(True)
        if target is not None and target.parent() is not None:
            target.parent().setExpanded(True)
        self._set_selected(target)
        self.tree.blockSignals(False)
        self._building = False
        self._update_buttons()

    def _toggled(self, item, opened: bool) -> None:
        key = item.data(0, ROLE_KEY)
        if self._building or not is_family_key(key):
            return
        (self._open.add if opened else self._open.discard)(family_of(key))

    def _apply_search(self) -> None:
        q = fold_text(self.search.text().strip())
        for i in range(self.tree.topLevelItemCount()):
            node = self.tree.topLevelItem(i)
            if not is_family_key(node.data(0, ROLE_KEY)):
                node.setHidden(False)
                continue
            if not q:
                node.setHidden(False)
                for j in range(node.childCount()):
                    node.child(j).setHidden(False)
                continue
            fam_hit = q in fold_text(node.text(0)) or q in fold_text(node.data(0, ROLE_STORED))
            hits = 0
            for j in range(node.childCount()):
                ch = node.child(j)
                ok = fam_hit or q in fold_text(ch.text(0)) or q in fold_text(ch.data(0, ROLE_STORED))
                ch.setHidden(not ok)
                hits += ok
            node.setHidden(not (fam_hit or hits))
            if hits:
                node.setExpanded(True)
        self.content_changed.emit()

    def visible_labels(self) -> list[str]:
        """Libellés des éléments visibles (familles puis leurs tags dépliés), pour les tests."""
        out: list[str] = []
        for i in range(self.tree.topLevelItemCount()):
            node = self.tree.topLevelItem(i)
            if node.isHidden():
                continue
            if node.data(0, ROLE_KEY) != KEY_SEP:
                out.append(node.text(0))
            out += [node.child(j).text(0) for j in range(node.childCount()) if not node.child(j).isHidden()]
        return out

    def _current(self, cur, _prev) -> None:
        self._update_buttons()
        if self._building or cur is None or len(self.tree.selectedItems()) > 1:
            return
        self._state.set_tag_filter(to_filter(cur.data(0, ROLE_KEY)))
        if self.tree.hasFocus():                      # navigation au clavier : même effet qu'un clic
            self.filter_activated.emit()

    def _clicked(self) -> None:
        """Clic sur une entrée (même déjà sélectionnée) : la fenêtre bascule sur la grille filtrée."""
        if not self._building and len(self.tree.selectedItems()) <= 1 and self.tree.currentItem() is not None:
            self.filter_activated.emit()

    # --- sélection -------------------------------------------------------------------------------
    def current_tag_id(self) -> int | None:
        it = self.tree.currentItem()
        v = self.tree.key_of(it)
        return v if isinstance(v, int) else None

    def current_family_id(self) -> int | None:
        """Id de la famille courante (None : aucune famille réelle sélectionnée)."""
        v = self.tree.key_of(self.tree.currentItem())
        return family_of(v) if is_family_key(v) else None

    def selected_tag_ids(self) -> list[int]:
        return [k for k in (self.tree.key_of(i) for i in self.tree.selectedItems()) if isinstance(k, int)]

    def _update_buttons(self) -> None:
        on = self.current_tag_id() is not None or self.current_family_id() is not None
        self.rename_btn.setEnabled(on)

    def select_tag(self, tag_id: int) -> None:
        self.select_key(tag_id)

    def select_family(self, family_id: int | None) -> None:
        self.select_key(family_key(family_id))

    def select_key(self, key: object) -> None:
        it = self.tree.find(key)
        if it is None:
            return
        if it.parent() is not None:
            it.parent().setExpanded(True)
        self.tree.clearSelection()
        self.tree.setCurrentItem(it)
        it.setSelected(True)

    # --- tags ------------------------------------------------------------------------------
    def create_interactive(self, name: str | None = None):
        if name is None:
            name = dialogs.ask_text(self, tr("Nouveau tag"), tr("Nom du tag :"))
        if name is None:
            return None
        return self.create(name, self.current_family_id())

    def create(self, name: str, family_id: int | None = None):
        try:
            tag = self._state.tags.create(name, family_id=family_id)
        except TagExists as exc:
            if dialogs.question(self, tr("Tag existant"),
                                tr("Le tag « {name} » existe déjà.", name=label(exc.existing)),
                                tr("Utiliser l'existant"), tr("Annuler")):
                self.select_tag(exc.existing.id)
                return exc.existing
            return None
        except TagError as exc:
            dialogs.notify(self, tr("Tag"), str(exc))
            return None
        if family_id is not None:
            self._open.add(family_id)
        self.empty_btn.setChecked(True)               # le nouveau tag (0 motif) doit rester visible
        self._state.notify_tags()
        return tag

    def rename_interactive(self, tag_id: int | None = None, name: str | None = None) -> bool:
        if tag_id is None and self.current_tag_id() is None and self.current_family_id() is not None:
            return self.rename_family_interactive(self.current_family_id(), name)
        tid = tag_id if tag_id is not None else self.current_tag_id()
        if tid is None:
            return False
        cur = self._state.tags.get(tid)
        if cur is None:
            return False
        if name is None:
            name = dialogs.ask_text(self, tr("Renommer le tag"), tr("Nouveau nom :"), label(cur))
        if name is None:
            return False
        if normalize_spaces(name) == label(cur):         # inchangé (casse comprise : « mon tag » → « Mon tag » est un renommage)
            return True
        try:
            self._state.tags.rename(tid, name)
        except TagExists as exc:
            if dialogs.question(self, tr("Tag existant"), tr("Le tag « {name} » existe déjà.", name=label(exc.existing)),
                                tr("Utiliser l'existant"), tr("Annuler")):
                self.select_tag(exc.existing.id)
            return False
        except TagError as exc:
            dialogs.notify(self, tr("Tag"), str(exc))
            return False
        self._state.notify_tags()
        return True

    def delete_interactive(self, tag_id: int | None = None) -> bool:
        if tag_id is None and self.current_tag_id() is None and self.current_family_id() is not None:
            return self.delete_family_interactive(self.current_family_id())
        tid = tag_id if tag_id is not None else self.current_tag_id()
        tag = self._state.tags.get(tid) if tid is not None else None
        if tag is None:
            return False
        n = next((t.count for t in self._state.tags.list() if t.id == tid), 0)
        if not dialogs.confirm(self, tr("Supprimer le tag"),
                               tr("Supprimer le tag « {name} » ?", name=label(tag)),
                               trn(n, "Il est retiré de {n} motif. Les fichiers ne sont pas modifiés.",
                                   "Il est retiré de {n} motifs. Les fichiers ne sont pas modifiés."),
                               tr("Supprimer")):
            return False
        self._state.tags.delete(tid)
        self._ctx.undo.clear()                      # les commandes mémorisent des id de tags
        self._state.notify_tags()
        return True

    def delete_many_interactive(self, ids: list[int]) -> bool:
        """Une seule confirmation et une seule notification pour plusieurs tags (un seul : chemin habituel)."""
        if len(ids) == 1:
            return self.delete_interactive(ids[0])
        if not dialogs.confirm(self, tr("Supprimer les tags"), tr("Supprimer {n} tags ?", n=len(ids)),
                               tr("Ils sont retirés des motifs. Les fichiers ne sont pas modifiés."), tr("Supprimer")):
            return False
        for i in ids:
            self._state.tags.delete(i)
        self._ctx.undo.clear()
        self._state.notify_tags()
        return True

    def color_interactive(self, tag_id: int | None = None, color: str | None = None) -> bool:
        tid = tag_id if tag_id is not None else self.current_tag_id()
        tag = self._state.tags.get(tid) if tid is not None else None
        if tag is None:
            return False
        if color is None:
            color = dialogs.pick_color(self, tag.color)
        if color is None:
            return False
        self._state.tags.set_color(tid, color)
        self._state.notify_tags()
        return True

    # --- familles --------------------------------------------------------------------------------
    def create_family_interactive(self, name: str | None = None):
        if name is None:
            name = dialogs.ask_text(self, tr("Nouvelle famille"), tr("Nom de la famille :"))
        if name is None:
            return None
        return self.create_family(name)

    def create_family(self, name: str, color: str | None = None):
        try:
            fam = self._families.create(name, color)
        except TagError as exc:                       # FamilyError en est une sous-classe
            dialogs.notify(self, tr("Famille"), str(exc))
            return None
        self._open.add(fam.id)
        self.empty_btn.setChecked(True)               # la nouvelle famille (vide) doit rester visible
        self._state.notify_tags()
        return fam

    def rename_family_interactive(self, family_id: int | None = None, name: str | None = None) -> bool:
        fid = family_id if family_id is not None else self.current_family_id()
        fam = self._families.get(fid) if fid is not None else None
        if fam is None:
            return False
        if name is None:
            name = dialogs.ask_text(self, tr("Renommer la famille"), tr("Nouveau nom :"), label(fam))
        if name is None:
            return False
        if normalize_spaces(name) == label(fam):
            return True
        try:
            self._families.rename(fid, name)
        except TagError as exc:
            dialogs.notify(self, tr("Famille"), str(exc))
            return False
        self._state.notify_tags()
        return True

    def delete_family_interactive(self, family_id: int | None = None) -> bool:
        fid = family_id if family_id is not None else self.current_family_id()
        fam = next((f for f in self._families.list() if f.id == fid), None) if fid is not None else None
        if fam is None:
            return False
        if fam.builtin:
            dialogs.notify(self, tr("Famille"), tr("« {name} » est une famille d'origine : elle ne peut pas être "
                                                   "supprimée (vous pouvez la renommer ou la réordonner).", name=label(fam)))
            return False
        if not dialogs.confirm(self, tr("Supprimer la famille"), tr("Supprimer la famille « {name} » ?", name=label(fam)),
                               tr("Ses tags ({n}) passent dans « {label} » ; aucun motif n'est modifié.",
                                  n=fam.tag_count, label=label_nofamily()), tr("Supprimer")):
            return False
        try:
            self._families.delete(fid)
        except TagError as exc:
            dialogs.notify(self, tr("Famille"), str(exc))
            return False
        self._open.discard(fid)
        self._state.notify_tags()
        return True

    def color_family_interactive(self, family_id: int | None = None, color: str | None = None) -> bool:
        fid = family_id if family_id is not None else self.current_family_id()
        fam = self._families.get(fid) if fid is not None else None
        if fam is None:
            return False
        if color is None:
            color = dialogs.pick_color(self, fam.color)
        if color is None:
            return False
        self._families.set_color(fid, color)
        self._state.notify_tags()
        return True

    def move_family(self, family_id: int, delta: int) -> None:
        self._families.move(family_id, delta)
        self._state.notify_tags()

    # --- rangement et fusion ---------------------------------------------------------------------
    def move_tags(self, tag_ids: list[int], family_id: int | None) -> int:
        """Range les tags dans une famille (None : sans famille) ; retourne le nombre déplacé."""
        n = 0
        for tid in dict.fromkeys(tag_ids):
            tag = self._state.tags.get(tid)
            if tag is None or tag.family_id == family_id:
                continue
            try:
                self._families.set_family(tid, family_id)
                n += 1
            except TagError as exc:
                dialogs.notify(self, tr("Famille"), str(exc))
                break
        if n:
            if family_id is not None:
                self._open.add(family_id)
            self._state.notify_tags()
        return n

    def merge_tags(self, src_ids: list[int], dst_id: int, confirm: bool = True) -> bool:
        """Fusionne les tags `src_ids` dans `dst_id` après confirmation."""
        srcs = [self._state.tags.get(i) for i in dict.fromkeys(src_ids) if i != dst_id]
        srcs = [s for s in srcs if s is not None]
        dst = self._state.tags.get(dst_id)
        if not srcs or dst is None:
            return False
        what = f"“{label(srcs[0])}”" if len(srcs) == 1 else tr("{n} tags", n=len(srcs))
        body = ("Les motifs concernés reçoivent « {dst} » ; ce tag est supprimé et son nom est conservé comme alias. "
                "Cette opération est définitive."
                if len(srcs) == 1 else
                "Les motifs concernés reçoivent « {dst} » ; ces tags sont supprimés et leurs noms sont conservés "
                "comme alias. Cette opération est définitive.")
        if confirm and not dialogs.confirm(
                self, tr("Fusionner des tags"), tr("Fusionner {what} dans “{dst}” ?", what=what, dst=label(dst)),
                tr(body, dst=label(dst)), tr("Fusionner")):
            return False
        for s in srcs:
            try:
                self._families.merge_tags(s.id, dst_id)
            except TagError as exc:
                dialogs.notify(self, tr("Fusion"), str(exc))
                break
            if self._state.tag_filter == s.id:
                self._state.set_tag_filter(dst_id)
        self._ctx.undo.clear()
        self._state.notify_tags()
        return True

    def merge_interactive(self, src_ids: list[int] | None = None, dst_id: int | None = None) -> bool:
        srcs = src_ids if src_ids is not None else self.selected_tag_ids()
        if not srcs:
            return False
        if dst_id is None:
            dst_id = self._choose_tag(exclude=set(srcs))
        if dst_id is None:
            return False
        return self.merge_tags(srcs, dst_id)

    def _choose_tag(self, exclude: set[int]) -> int | None:
        """Boîte « Fusionner dans… » : id du tag choisi (None : annulé)."""
        tags = [t for t in self._state.tags.list() if t.id not in exclude]
        if not tags:
            return None
        shown = [label(t) for t in tags]
        other = lambda t: next((x for x in (t.label_fr, t.label_en, t.name) if x and x != label(t)), t.name)
        names = [f"{n} ({other(t)})" if shown.count(n) > 1 else n for n, t in zip(shown, tags)]   # « Girl (Fille) » / « Girl (Fillette) »
        i = dialogs.pick_item(self, tr("Fusionner dans…"), tr("Fusionner dans le tag :"), names)
        return tags[i].id if i is not None else None

    def merge_families(self, src_id: int, dst_id: int, confirm: bool = True) -> bool:
        """Fusionne la famille `src_id` dans `dst_id` après confirmation."""
        src, dst = self._families.get(src_id), self._families.get(dst_id)
        if src is None or dst is None or src_id == dst_id:
            return False
        if src.builtin:
            dialogs.notify(self, tr("Fusion"), tr("« {name} » est une famille d'origine : elle ne peut pas être "
                                                  "fusionnée dans une autre.", name=label(src)))
            return False
        if confirm and not dialogs.confirm(
                self, tr("Fusionner des familles"),
                tr("Fusionner la famille “{src}” dans “{dst}” ?", src=label(src), dst=label(dst)),
                tr("Ses tags passent dans « {dst} » ; la famille est supprimée et son nom est conservé comme alias. "
                   "Cette opération est définitive.", dst=label(dst)), tr("Fusionner")):
            return False
        try:
            self._families.merge_families(src_id, dst_id)
        except TagError as exc:
            dialogs.notify(self, tr("Fusion"), str(exc))
            return False
        self._open.discard(src_id)
        self._open.add(dst_id)
        self._state.notify_tags()
        return True

    def merge_family_interactive(self, src_id: int | None = None, dst_id: int | None = None) -> bool:
        src_id = src_id if src_id is not None else self.current_family_id()
        if src_id is None:
            return False
        if dst_id is None:
            dst_id = self._choose_family(exclude={src_id})
        if dst_id is None:
            return False
        return self.merge_families(src_id, dst_id)

    def _choose_family(self, exclude: set[int]) -> int | None:
        """Boîte « Fusionner dans… » : id de la famille choisie (None : annulé)."""
        fams = [f for f in self._families.list() if f.id not in exclude]
        if not fams:
            return None
        shown = [label(f) for f in fams]
        other = lambda f: next((x for x in (f.label_fr, f.label_en, f.name) if x and x != label(f)), f.name)
        names = [f"{n} ({other(f)})" if shown.count(n) > 1 else n for n, f in zip(shown, fams)]
        i = dialogs.pick_item(self, tr("Fusionner dans…"), tr("Fusionner dans la famille :"), names)
        return fams[i].id if i is not None else None

    def terms_interactive(self, owner_id: int, family: bool = False) -> bool:
        """Dialogue « Traductions et alias… » d'un tag ou d'une famille."""
        repo = self._families if family else self._state.tags
        obj = repo.get(owner_id)
        if obj is None:
            return False
        if TermsDialog(self, repo, obj).exec() != QDialog.DialogCode.Accepted:
            return False
        self._state.notify_tags()
        return True

    def reorder_family(self, family_id: int, target_id: int, after: bool) -> bool:
        if family_id == target_id:
            return False
        order = [f.id for f in self._families.list()]
        if family_id not in order or target_id not in order:
            return False
        order.remove(family_id)
        order.insert(order.index(target_id) + (1 if after else 0), family_id)
        self._families.reorder(order)
        self._state.notify_tags()
        return True

    def handle_drop(self, dragged: list, target: object, where: str = "on") -> bool:
        """Dépôt de `dragged` (clés d'éléments) sur `target` ; `where` : on | above | below."""
        tags = [k for k in dragged if isinstance(k, int)]
        fams = [family_of(k) for k in dragged if is_family_key(k) and family_of(k) is not None]
        if tags and not fams:
            if is_family_key(target):
                return bool(self.move_tags(tags, family_of(target)))
            if isinstance(target, int):
                if where == "on":
                    return self.merge_tags(tags, target)
                tgt = self._state.tags.get(target)             # entre deux tags : même famille
                return bool(tgt and self.move_tags(tags, tgt.family_id))
            return False
        if len(fams) == 1 and not tags and is_family_key(target) and family_of(target) is not None:
            return self.reorder_family(fams[0], family_of(target), after=where != "above")
        return False

    # --- menu contextuel -------------------------------------------------------------------------
    def _rename_item(self, item) -> None:
        key = self.tree.key_of(item)
        if isinstance(key, int):
            self.rename_interactive(key)
        elif is_family_key(key) and family_of(key) is not None:
            self.rename_family_interactive(family_of(key))

    def build_menu(self, keys: list) -> QMenu:
        """Menu pour les éléments `keys` (tags ou une famille) ; vide de sélection : création seule."""
        menu = QMenu(self)
        tag_ids = [k for k in keys if isinstance(k, int)]
        fam = family_of(keys[0]) if len(keys) == 1 and is_family_key(keys[0]) else None
        if tag_ids:
            n = len(tag_ids)
            if n == 1:
                menu.addAction(tr("Renommer…"), lambda: self.rename_interactive(tag_ids[0]))
                menu.addAction(tr("Couleur…"), lambda: self.color_interactive(tag_ids[0]))
                menu.addAction(tr("Traductions et alias…"), lambda: self.terms_interactive(tag_ids[0]))
            move = menu.addMenu(tr("Déplacer vers ▸") if n == 1 else tr("Déplacer {n} tags vers ▸", n=n))
            move.menuAction().setObjectName("move_menu")
            for f in self._families.list():
                move.addAction(label(f), lambda fid=f.id: self.move_tags(tag_ids, fid))
            move.addAction(label_nofamily(), lambda: self.move_tags(tag_ids, None))
            move.addSeparator()
            move.addAction(tr("Nouvelle famille…"), lambda: self._move_to_new_family(tag_ids))
            menu.addAction(tr("Fusionner dans…"), lambda: self.merge_interactive(tag_ids))
            menu.addSeparator()
            menu.addAction(tr("Supprimer…") if n == 1 else tr("Supprimer {n} tags…", n=n),
                           lambda: self.delete_many_interactive(tag_ids))
        elif fam is not None:
            menu.addAction(tr("Renommer…"), lambda: self.rename_family_interactive(fam))
            menu.addAction(tr("Couleur…"), lambda: self.color_family_interactive(fam))
            menu.addAction(tr("Traductions et alias…"), lambda: self.terms_interactive(fam, family=True))
            menu.addAction(tr("Monter"), lambda: self.move_family(fam, -1))
            menu.addAction(tr("Descendre"), lambda: self.move_family(fam, 1))
            menu.addAction(tr("Nouveau tag dans cette famille…"), lambda: self._new_tag_in(fam))
            merge = menu.addAction(tr("Fusionner dans…"), lambda: self.merge_family_interactive(fam))
            dele = menu.addAction(tr("Supprimer la famille…"), lambda: self.delete_family_interactive(fam))
            if next((f.builtin for f in self._families.list() if f.id == fam), False):
                dele.setEnabled(False)
                dele.setToolTip(tr("Famille d'origine : non supprimable"))
                merge.setEnabled(False)
                merge.setToolTip(tr("Famille d'origine : ne peut pas être fusionnée"))
            menu.addSeparator()
        menu.addAction(tr("Nouveau tag…"), lambda: self.create_interactive())
        menu.addAction(tr("Nouvelle famille…"), lambda: self.create_family_interactive())
        return menu

    def _move_to_new_family(self, tag_ids: list[int]) -> None:
        fam = self.create_family_interactive()
        if fam is not None:
            self.move_tags(tag_ids, fam.id)

    def _new_tag_in(self, family_id: int) -> None:
        name = dialogs.ask_text(self, tr("Nouveau tag"), tr("Nom du tag :"))
        if name is not None:
            self.create(name, family_id)

    def _menu(self, pos) -> None:
        it = self.tree.itemAt(pos)
        if it is not None and not it.isSelected():
            self.tree.clearSelection()
            it.setSelected(True)
        keys = [k for k in (self.tree.key_of(i) for i in self.tree.selectedItems())
                if isinstance(k, int) or (is_family_key(k) and family_of(k) is not None)]
        if it is None:
            keys = []
        elif any(isinstance(k, int) for k in keys):
            keys = [k for k in keys if isinstance(k, int)]
        elif len(keys) > 1:
            keys = keys[:1]
        self.build_menu(keys).exec(self.tree.viewport().mapToGlobal(pos))

    # --- analyse automatique (barre d'état locale) ---------------------------------------------
    def _autotag_cancel(self) -> None:
        self._ctx.autotag.cancel()

    def _auto_started(self) -> None:
        self.status.setText(tr("Analyse des motifs…"))
        self.status.show()
        self.cancel_btn.show()
        self.content_changed.emit()

    def _auto_progress(self, done: int, total: int) -> None:
        self.status.setText(tr("Analyse des motifs : {done} / {total}", done=done, total=total))

    def _auto_finished(self, _res=None) -> None:
        self.cancel_btn.hide()
        self.status.setVisible(False)
        self.status.clear()
        self.content_changed.emit()

    def _auto_failed(self, text: str) -> None:
        self.cancel_btn.hide()
        self.status.setText(text)
        self.status.show()
        self.content_changed.emit()

    def _auto_notice(self, text: str) -> None:
        self.status.setText(text)
        self.status.show()
        self.content_changed.emit()
