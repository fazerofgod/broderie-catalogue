"""Panneau Étiquettes : arbre de familles (repliables) et d'étiquettes, filtrage, rangement manuel.

Gestes : clic = filtre (étiquette, famille = au moins une de ses étiquettes, « À valider ») ; glisser une
étiquette sur une famille = la ranger ; glisser une étiquette sur une autre = fusionner (confirmation) ;
glisser une famille entre deux familles = réordonner ; double-clic = renommer ; clic droit = tout le reste."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu,
                               QToolButton, QVBoxLayout, QWidget)

from core.repos import TagError, TagExists
from core.repos.tag_families import FamilyError, TagFamilyRepo
from core.textutil import fold_text
from ui import dialogs, style
from ui.state import CatalogueState, TAG_ALL, TAG_NONE, TAG_PENDING, family_filter, is_family_filter
from ui.theme import tokens as tk
from ui.widgets.tag_tree import ROLE_KEY, TagTree, family_key, family_of, is_family_key

LABEL_ALL = "Toutes"
LABEL_NONE = "Sans étiquette"
LABEL_PENDING = "À valider"
LABEL_NOFAMILY = "Sans famille"
AUTO_MARK = "✦"
ROW = 24
KEY_ALL, KEY_NONE, KEY_PENDING = "all", "none", "pending"
_SPECIAL = {TAG_ALL: KEY_ALL, TAG_NONE: KEY_NONE, TAG_PENDING: KEY_PENDING}


def swatch(color: str | None, size: int = 14) -> QIcon:
    dpr = max(2.0, QGuiApplication.primaryScreen().devicePixelRatio() if QGuiApplication.primaryScreen() else 2.0)
    px = QPixmap(round(size * dpr), round(size * dpr))
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(dpr / 2, dpr / 2)
    p.setBrush(tk.qcolor(color or tk.TAG_NEUTRAL))
    p.setPen(tk.qcolor(tk.GRID_TEXT2))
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
    def __init__(self, ctx, state: CatalogueState, parent=None) -> None:
        super().__init__(parent)
        self._ctx, self._state = ctx, state
        self._building = False
        self._open: set[int | None] = set()          # familles dépliées par l'utilisateur
        self.add_btn = self._btn("plus", "Ajouter un mot-clé", "Ajouter un mot-clé")
        self.rename_btn = self._btn("edit", "Renommer le mot-clé ou la famille", "Renommer le mot-clé")
        self.delete_btn = self._btn("trash", "Supprimer le mot-clé ou la famille", "Supprimer le mot-clé")
        self.family_btn = self._btn("folder-plus", "Nouvelle famille", "Nouvelle famille de mots-clés")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filtrer les mots-clés…")
        self.search.setClearButtonEnabled(True)
        style.name(self.search, "Filtrer les mots-clés", "Filtre l'arbre des familles et des mots-clés")
        for b in self.search.findChildren(QToolButton):              # bouton « effacer » interne du champ
            style.name(b, "Effacer le filtre des mots-clés")
        self.tree = TagTree()
        self.list = self.tree                        # alias historique
        self.tree.setIconSize(QSize(14, 14))
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        style.name(self.tree, "Familles de mots-clés",
                   "Cliquer filtre la grille ; glisser un mot-clé sur une famille le range, sur un autre le fusionne")
        self.status = QLabel()
        self.status.setProperty("role", "secondary")
        self.status.setWordWrap(True)
        self.status.hide()
        style.name(self.status, "Analyse automatique des motifs")
        self.cancel_btn = self._btn("x", "Interrompre l'analyse", "Interrompre l'analyse automatique")
        self.cancel_btn.hide()
        top = QHBoxLayout()
        top.setContentsMargins(0, 2, 0, 4)
        top.setSpacing(4)
        top.addWidget(self.search, 1)
        top.addWidget(self.family_btn)
        bottom = QHBoxLayout()
        bottom.setContentsMargins(2, 2, 0, 2)
        bottom.addWidget(self.status, 1)
        bottom.addWidget(self.cancel_btn)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 0, 6, 0)
        lay.setSpacing(0)
        lay.addLayout(top)
        lay.addWidget(self.tree, 1)
        lay.addLayout(bottom)
        self.add_btn.clicked.connect(lambda: self.create_interactive())
        self.rename_btn.clicked.connect(lambda: self.rename_interactive())
        self.delete_btn.clicked.connect(lambda: self.delete_interactive())
        self.family_btn.clicked.connect(lambda: self.create_family_interactive())
        self.cancel_btn.clicked.connect(lambda: self._autotag_cancel())
        self.search.textChanged.connect(lambda _t: self._apply_search())
        self.tree.currentItemChanged.connect(self._current)
        self.tree.itemDoubleClicked.connect(lambda it, _c: self._rename_item(it))
        self.tree.itemExpanded.connect(lambda it: self._toggled(it, True))
        self.tree.itemCollapsed.connect(lambda it: self._toggled(it, False))
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.drop_requested.connect(lambda dragged, target, where: self.handle_drop(dragged, target, where))
        state.tags_changed.connect(self.refresh)
        auto = getattr(ctx, "autotag", None)
        if auto is not None:
            auto.started.connect(self._auto_started)
            auto.progress.connect(self._auto_progress)
            auto.finished.connect(self._auto_finished)
            auto.changed.connect(lambda: self._state.notify_tags())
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
        b.setFixedSize(22, 22)
        style.name(b, name)
        return b

    def set_tokens(self, t) -> None:
        from ui.theme import icons
        for b in (self.add_btn, self.rename_btn, self.delete_btn, self.family_btn, self.cancel_btn):
            b.setIcon(icons.icon(b.property("iconname"), t, 14))
        self.refresh()

    # --- arbre ---------------------------------------------------------------------------------
    def _none_count(self) -> int:
        return self._ctx.db.connection().execute(
            "SELECT count(DISTINCT p.unit_id) FROM pattern p WHERE EXISTS (SELECT 1 FROM pattern_file f WHERE "
            "f.pattern_id=p.id AND f.missing_since IS NULL AND f.folder_id IN "
            "(SELECT id FROM source_folder WHERE enabled=1)) AND p.unit_id NOT IN "
            "(SELECT q.unit_id FROM pattern q JOIN pattern_tag t ON t.pattern_id=q.id AND t.rejected=0) AND p.unit_id IN "
            "(SELECT unit_id FROM pattern WHERE parse_error IS NULL AND format<>'vip')").fetchone()[0]

    def _item(self, text: str, key: object, *, color: str | None = None, icon: bool = True, flags=(),
              bold: bool = False, tip: str = ""):
        from PySide6.QtWidgets import QTreeWidgetItem
        it = QTreeWidgetItem([text])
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

    def _live_refresh(self) -> None:
        """Compteurs en direct pendant l'analyse ; la grille n'est rechargée que si un filtre d'étiquette est actif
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
        pending = tags_repo.pending_units()
        self._building = True
        self.tree.blockSignals(True)
        self.tree.clear()
        top = [self._item(LABEL_ALL, KEY_ALL, icon=False),
               self._item(f"{LABEL_NONE}  ({self._none_count()})", KEY_NONE, icon=False)]
        if pending:
            top.append(self._item(f"{AUTO_MARK} {LABEL_PENDING}  ({pending})", KEY_PENDING, icon=False,
                                  tip="Motifs ayant des tags ajoutés automatiquement, pas encore confirmés"))
        for it in top:
            self.tree.addTopLevelItem(it)
        by_family: dict[int | None, list] = {}
        for t in tags:
            by_family.setdefault(t.family_id, []).append(t)
        sel_tag = next((t for t in tags if t.id == sel), None) if isinstance(sel, int) else None
        groups = [(f.id, f.name, f.color, f.builtin) for f in families]
        if by_family.get(None):
            groups.append((None, LABEL_NOFAMILY, None, True))
        for fid, name, color, builtin in groups:
            kids = by_family.get(fid, [])
            node = self._item(f"{name}  ({fam_counts.get(fid, 0)})", family_key(fid), color=color, bold=True,
                              flags=(drop,) if fid is None else (drag, drop),
                              tip=f"{name} : {fam_counts.get(fid, 0)} motif(s), {len(kids)} mot(s)-clé(s)"
                              + ("" if fid is None or builtin else " · famille personnalisée"))
            self.tree.addTopLevelItem(node)
            for t in kids:
                auto = t.id in auto_only
                child = self._item(f"{AUTO_MARK} " * auto + f"{t.name}  ({t.count})", t.id, color=t.color,
                                   flags=(drag, drop),
                                   tip=f"{t.name} : {t.count} motif(s)" + (" · posé seulement automatiquement : à valider"
                                                                         if auto else ""))
                node.addChild(child)
            node.setExpanded(fid in self._open or (sel_tag is not None and sel_tag.family_id == fid)
                             or bool(self.search.text().strip()))
        target = self.tree.find(sel) or self.tree.topLevelItem(0)
        self.tree.setCurrentItem(target)
        self.tree.clearSelection()
        target.setSelected(True)
        self.tree.blockSignals(False)
        self._building = False
        self._apply_search()
        self.tree.verticalScrollBar().setValue(scroll)
        self._update_buttons()
        if self.tree.key_of(target) != sel:           # l'étiquette ou la famille filtrée a disparu
            self._state.set_tag_filter(TAG_ALL)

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
            fam_hit = q in fold_text(node.text(0).replace(AUTO_MARK, ""))
            hits = 0
            for j in range(node.childCount()):
                ch = node.child(j)
                ok = fam_hit or q in fold_text(ch.text(0).replace(AUTO_MARK, ""))
                ch.setHidden(not ok)
                hits += ok
            node.setHidden(not (fam_hit or hits))
            if hits:
                node.setExpanded(True)

    def visible_labels(self) -> list[str]:
        """Libellés des éléments visibles (familles puis leurs étiquettes dépliées), pour les tests."""
        out: list[str] = []
        for i in range(self.tree.topLevelItemCount()):
            node = self.tree.topLevelItem(i)
            if node.isHidden():
                continue
            out.append(node.text(0))
            out += [node.child(j).text(0) for j in range(node.childCount()) if not node.child(j).isHidden()]
        return out

    def _current(self, cur, _prev) -> None:
        self._update_buttons()
        if self._building or cur is None or len(self.tree.selectedItems()) > 1:
            return
        self._state.set_tag_filter(to_filter(cur.data(0, ROLE_KEY)))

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
        self.delete_btn.setEnabled(on)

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

    # --- étiquettes ------------------------------------------------------------------------------
    def create_interactive(self, name: str | None = None):
        if name is None:
            name = dialogs.ask_text(self, "Nouveau mot-clé", "Nom du mot-clé :")
        if name is None:
            return None
        return self.create(name, self.current_family_id())

    def create(self, name: str, family_id: int | None = None):
        try:
            tag = self._state.tags.create(name, family_id=family_id)
        except TagExists as exc:
            if dialogs.question(self, "Mot-clé existant",
                                f"Le mot-clé « {exc.existing.name} » existe déjà.",
                                "Utiliser l'existant", "Annuler"):
                self.select_tag(exc.existing.id)
                return exc.existing
            return None
        except TagError as exc:
            dialogs.notify(self, "Mot-clé", str(exc))
            return None
        if family_id is not None:
            self._open.add(family_id)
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
            name = dialogs.ask_text(self, "Renommer le mot-clé", "Nouveau nom :", cur.name)
        if name is None:
            return False
        try:
            self._state.tags.rename(tid, name)
        except TagExists as exc:
            if dialogs.question(self, "Mot-clé existant", f"Le mot-clé « {exc.existing.name} » existe déjà.",
                                "Utiliser l'existant", "Annuler"):
                self.select_tag(exc.existing.id)
            return False
        except TagError as exc:
            dialogs.notify(self, "Mot-clé", str(exc))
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
        if not dialogs.confirm(self, "Supprimer le mot-clé",
                               f"Supprimer le mot-clé « {tag.name} » ?",
                               f"Il est retiré de {n} motif(s). Les fichiers ne sont pas modifiés.",
                               "Supprimer"):
            return False
        self._state.tags.delete(tid)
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
            name = dialogs.ask_text(self, "Nouvelle famille", "Nom de la famille :")
        if name is None:
            return None
        return self.create_family(name)

    def create_family(self, name: str, color: str | None = None):
        try:
            fam = self._families.create(name, color)
        except TagError as exc:                       # FamilyError en est une sous-classe
            dialogs.notify(self, "Famille", str(exc))
            return None
        self._open.add(fam.id)
        self._state.notify_tags()
        return fam

    def rename_family_interactive(self, family_id: int | None = None, name: str | None = None) -> bool:
        fid = family_id if family_id is not None else self.current_family_id()
        fam = self._families.get(fid) if fid is not None else None
        if fam is None:
            return False
        if name is None:
            name = dialogs.ask_text(self, "Renommer la famille", "Nouveau nom :", fam.name)
        if name is None:
            return False
        try:
            self._families.rename(fid, name)
        except TagError as exc:
            dialogs.notify(self, "Famille", str(exc))
            return False
        self._state.notify_tags()
        return True

    def delete_family_interactive(self, family_id: int | None = None) -> bool:
        fid = family_id if family_id is not None else self.current_family_id()
        fam = next((f for f in self._families.list() if f.id == fid), None) if fid is not None else None
        if fam is None:
            return False
        if fam.builtin:
            dialogs.notify(self, "Famille", f"« {fam.name} » est une famille d'origine : elle ne peut pas être "
                                            "supprimée (vous pouvez la renommer ou la réordonner).")
            return False
        if not dialogs.confirm(self, "Supprimer la famille", f"Supprimer la famille « {fam.name} » ?",
                               f"Ses {fam.tag_count} mot(s)-clé(s) passent dans « {LABEL_NOFAMILY} » ; "
                               "aucun motif n'est modifié.", "Supprimer"):
            return False
        try:
            self._families.delete(fid)
        except TagError as exc:
            dialogs.notify(self, "Famille", str(exc))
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
        """Range les étiquettes dans une famille (None : sans famille) ; retourne le nombre déplacé."""
        n = 0
        for tid in dict.fromkeys(tag_ids):
            tag = self._state.tags.get(tid)
            if tag is None or tag.family_id == family_id:
                continue
            try:
                self._families.set_family(tid, family_id)
                n += 1
            except TagError as exc:
                dialogs.notify(self, "Famille", str(exc))
                break
        if n:
            if family_id is not None:
                self._open.add(family_id)
            self._state.notify_tags()
        return n

    def merge_tags(self, src_ids: list[int], dst_id: int, confirm: bool = True) -> bool:
        """Fusionne les étiquettes `src_ids` dans `dst_id` après confirmation."""
        srcs = [self._state.tags.get(i) for i in dict.fromkeys(src_ids) if i != dst_id]
        srcs = [s for s in srcs if s is not None]
        dst = self._state.tags.get(dst_id)
        if not srcs or dst is None:
            return False
        what = f"“{srcs[0].name}”" if len(srcs) == 1 else f"{len(srcs)} mots-clés"
        if confirm and not dialogs.confirm(
                self, "Fusionner des mots-clés", f"Fusionner {what} dans “{dst.name}” ?",
                "Les motifs concernés reçoivent « " + dst.name + " » ; "
                + ("ce mot-clé est supprimé." if len(srcs) == 1 else "ces mots-clés sont supprimés.")
                + " Cette opération est définitive.", "Fusionner"):
            return False
        for s in srcs:
            try:
                self._families.merge_tags(s.id, dst_id)
            except TagError as exc:
                dialogs.notify(self, "Fusion", str(exc))
                break
            if self._state.tag_filter == s.id:
                self._state.set_tag_filter(dst_id)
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
        """Boîte « Fusionner dans… » : id de l'étiquette choisie (None : annulé)."""
        tags = [t for t in self._state.tags.list() if t.id not in exclude]
        if not tags:
            return None
        names = [t.name for t in tags]
        name, ok = QInputDialog.getItem(self, "Fusionner dans…", "Fusionner dans le mot-clé :", names, 0, False)
        return tags[names.index(name)].id if ok and name in names else None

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
                tgt = self._state.tags.get(target)             # entre deux étiquettes : même famille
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
        """Menu pour les éléments `keys` (étiquettes ou une famille) ; vide de sélection : création seule."""
        menu = QMenu(self)
        tag_ids = [k for k in keys if isinstance(k, int)]
        fam = family_of(keys[0]) if len(keys) == 1 and is_family_key(keys[0]) else None
        if tag_ids:
            n = len(tag_ids)
            if n == 1:
                menu.addAction("Renommer…", lambda: self.rename_interactive(tag_ids[0]))
                menu.addAction("Couleur…", lambda: self.color_interactive(tag_ids[0]))
            move = menu.addMenu("Déplacer vers ▸" if n == 1 else f"Déplacer {n} mots-clés vers ▸")
            move.menuAction().setObjectName("move_menu")
            for f in self._families.list():
                move.addAction(f.name, lambda fid=f.id: self.move_tags(tag_ids, fid))
            move.addAction(LABEL_NOFAMILY, lambda: self.move_tags(tag_ids, None))
            move.addSeparator()
            move.addAction("Nouvelle famille…", lambda: self._move_to_new_family(tag_ids))
            menu.addAction("Fusionner dans…", lambda: self.merge_interactive(tag_ids))
            menu.addSeparator()
            menu.addAction("Supprimer…" if n == 1 else f"Supprimer {n} mots-clés…",
                           lambda: [self.delete_interactive(i) for i in tag_ids])
        elif fam is not None:
            menu.addAction("Renommer…", lambda: self.rename_family_interactive(fam))
            menu.addAction("Couleur…", lambda: self.color_family_interactive(fam))
            menu.addAction("Monter", lambda: self.move_family(fam, -1))
            menu.addAction("Descendre", lambda: self.move_family(fam, 1))
            menu.addAction("Nouveau mot-clé dans cette famille…", lambda: self._new_tag_in(fam))
            dele = menu.addAction("Supprimer la famille…", lambda: self.delete_family_interactive(fam))
            if next((f.builtin for f in self._families.list() if f.id == fam), False):
                dele.setEnabled(False)
                dele.setToolTip("Famille d'origine : non supprimable")
            menu.addSeparator()
        menu.addAction("Nouveau mot-clé…", lambda: self.create_interactive())
        menu.addAction("Nouvelle famille…", lambda: self.create_family_interactive())
        return menu

    def _move_to_new_family(self, tag_ids: list[int]) -> None:
        fam = self.create_family_interactive()
        if fam is not None:
            self.move_tags(tag_ids, fam.id)

    def _new_tag_in(self, family_id: int) -> None:
        name = dialogs.ask_text(self, "Nouveau mot-clé", "Nom du mot-clé :")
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
        self.status.setText("Analyse des motifs…")
        self.status.show()
        self.cancel_btn.show()

    def _auto_progress(self, done: int, total: int) -> None:
        self.status.setText(f"Analyse des motifs : {done} / {total}")

    def _auto_finished(self, _res=None) -> None:
        self.cancel_btn.hide()
        self.status.setVisible(False)
        self.status.clear()

    def _auto_failed(self, text: str) -> None:
        self.cancel_btn.hide()
        self.status.setText(text)
        self.status.show()

    def _auto_notice(self, text: str) -> None:
        self.status.setText(text)
        self.status.show()
