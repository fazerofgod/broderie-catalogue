"""Panneau droit du MODE CLASSEMENT (entrées « Sans tag » et « À valider ») : classer les visuels vite.

Pas d'onglets. En haut (zone défilante) : NOM, VISUEL, DÉTAILS du fichier, puis le bloc de validation rapide ;
tout le reste (tailles, variantes, fils, couleurs, notes, envoi, historique) est masqué. En bas, HORS zone
de défilement, une barre d'action fixe : compteur « 12 restants » et bouton « Tout valider » (À valider) /
« Valider et suivant » (Sans tag), toujours au même endroit.

Les écritures ne rechargent PAS la grille tant qu'on reste sur le motif (sinon il quitterait la liste en plein
classement) : seule la validation (`advance_requested`) ou un changement de motif relance la requête.

Famille des tags de haut niveau proposés en un clic dans « Sans tag » : « Style » (créée au besoin, famille
personnalisée) : Typographie, Forme géométrique, Motif décoratif, Ornements."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QToolButton,
                               QVBoxLayout, QWidget)

from core import autotags
from core.formats.registry import machine_format
from core.preview.store import ThumbStore
from core.repos import TagError, TagRepo
from core.repos.tag_families import TagFamilyRepo
from core.textutil import fold_text
from ui import anim, dialogs, style
from ui.state import CatalogueState, TAG_NONE, TAG_PENDING
from ui.widgets.cards import NO_EXP, dims_text, ordered_formats
from ui.widgets.flow import FlowLayout
from ui.widgets.properties import PREVIEW_SRC, ElidedLabel, PageStack, PreviewLabel, preview_job
from ui.widgets.tag_chip import AUTO_MARK, source_tip
from ui.widgets.tag_editor import TagInput

MODE_NONE, MODE_PENDING = TAG_NONE, TAG_PENDING
STYLE_FAMILY = "Style"
HIGH_LEVEL = ("Typographie", "Forme géométrique", "Motif décoratif", "Ornements")
FAMILY_FALLBACK = "Personnalisés"
SHORTCUT_TEXT = "⌥↩"
PREVIEW_CLASSIFY_H = 190
PAGE_EMPTY, PAGE_MOTIF, PAGE_DONE = 0, 1, 2


def remaining_text(n: int) -> str:
    return f"{n} restant{'s' if n > 1 else ''}"


def ensure_high_level(db) -> list[int]:
    """Crée (idempotent) la famille « Style » et ses 4 tags de haut niveau ; retourne leurs ids."""
    fams, repo = TagFamilyRepo(db), TagRepo(db)
    fam = fams.by_name(STYLE_FAMILY) or fams.create(STYLE_FAMILY)
    by_key = {fold_text(t.name): t for t in repo.list()}
    ids: list[int] = []
    for name in HIGH_LEVEL:
        t = by_key.get(fold_text(name))
        if t is None:
            t = repo.create(name, family_id=fam.id)
        ids.append(t.id)
    return ids


class ClassifyChip(QFrame):
    """Chip de classement : « proposé » (pointillé, clic = valider, × = rejeter) ou « validé » (plein)."""
    clicked = Signal(int)
    removed = Signal(int)

    def __init__(self, tag, state: str, *, tip: str = "", removable: bool = True, parent=None) -> None:
        super().__init__(parent)
        self.tag_id = tag.id
        self.state = state
        self.setProperty("role", "pchip")
        self.setProperty("state", state)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(9, 1, 2 if removable else 9, 1)
        lay.setSpacing(2)
        ok = state == "ok"
        self.label = QLabel(("✓ " if ok else f"{AUTO_MARK} ") + tag.name)
        self.label.setProperty("role", "pchiptext")
        self.label.setProperty("state", state)
        lay.addWidget(self.label)
        self.x_btn = QToolButton()
        self.x_btn.setText("×")
        self.x_btn.setProperty("role", "chipx")
        self.x_btn.setMinimumSize(24, 24)
        self.x_btn.setVisible(removable)
        if ok:
            style.name(self.x_btn, f"Retirer le tag {tag.name}")
            self.x_btn.setToolTip("Retirer ce tag")
            style.name(self, f"Tag validé {tag.name}")
        else:
            style.name(self.x_btn, f"Rejeter le tag {tag.name}")
            self.x_btn.setToolTip("Rejeter : ce tag ne reviendra plus sur ce motif")
            style.name(self, f"Tag proposé {tag.name} : cliquer pour valider")
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setToolTip((tip + " · " if tip else "") + "Cliquer pour valider")
        self.x_btn.clicked.connect(lambda: self.removed.emit(self.tag_id))
        lay.addWidget(self.x_btn)

    def mouseReleaseEvent(self, e) -> None:
        if (e.button() == Qt.MouseButton.LeftButton and self.state != "ok"
                and self.rect().contains(e.position().toPoint())):
            self.clicked.emit(self.tag_id)
            return
        super().mouseReleaseEvent(e)


def _clear(layout) -> None:
    while layout.count():
        it = layout.takeAt(0)
        w = it.widget()
        if w is not None:
            w.setParent(None)
            w.deleteLater()
        elif it.layout() is not None:
            _clear(it.layout())


class ClassifyPanel(QWidget):
    advance_requested = Signal(int)      # motif classé (id de carte) : la fenêtre sélectionne le suivant
    back_requested = Signal()            # liste vide : retour à la bibliothèque

    def __init__(self, ctx, state: CatalogueState, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("ClassifyPanel")
        self._ctx, self._state = ctx, state
        self.mode: str | None = None
        self._pid: int | None = None
        self._ok: set[int] = set()               # tags validés / posés pendant le passage sur ce motif
        self._dirty = False
        self._preview_key: tuple[int, str] | None = None
        self._preview_token = 0
        self._pulse: int | None = None           # tag dont le chip vient de passer à l'état validé
        self.chips: list[ClassifyChip] = []
        self.group_titles: list[str] = []        # familles affichées (haut en bas), pour les tests

        # --- page « un motif »
        page = QWidget()
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(6)
        self.f_name = QLabel()
        self.f_name.setProperty("role", "title")
        self.f_name.setWordWrap(True)
        self.f_name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        pl.addWidget(self.f_name)
        self.preview = PreviewLabel()
        self.preview.setFixedHeight(PREVIEW_CLASSIFY_H)
        style.name(self.preview, "Aperçu du motif")
        pl.addWidget(self.preview)
        self.f_file, self.f_size, self.f_points = ElidedLabel(), QLabel(), QLabel()
        self.f_format = QLabel()
        self.f_format.setWordWrap(True)
        self.f_format.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        for cap, w in (("Fichier", self.f_file), ("Taille", self.f_size), ("Points", self.f_points),
                       ("Formats", self.f_format)):
            row = QHBoxLayout()
            c = QLabel(cap)
            c.setProperty("role", "secondary")
            c.setMinimumWidth(64)
            c.setAlignment(Qt.AlignmentFlag.AlignTop)
            row.addWidget(c)
            row.addWidget(w, 1)
            pl.addLayout(row)
        self.section = QLabel()
        self.section.setProperty("role", "caption")
        self.section.setProperty("block", "true")
        self.section.setContentsMargins(0, 8, 0, 4)
        pl.addWidget(self.section)
        self.groups = QVBoxLayout()                              # À valider : une rangée de chips par famille
        self.groups.setSpacing(4)
        pl.addLayout(self.groups)
        self.flow_host = QWidget()                               # Sans tag : tags posés
        self.flow = FlowLayout(self.flow_host)
        pl.addWidget(self.flow_host)
        self.hint = QLabel()
        self.hint.setProperty("role", "secondary")
        self.hint.setWordWrap(True)
        pl.addWidget(self.hint)
        self.input = TagInput()
        self.input.setPlaceholderText("Ajouter un tag…")
        self.input.setMinimumWidth(80)
        style.name(self.input, "Ajouter un tag", "Entrée pour ajouter ; les suggestions apparaissent en dessous")
        self.input.chosen.connect(lambda name, fam: self.add_tag(name, fam))
        pl.addWidget(self.input)
        self.sugg_title = QLabel("Tags suggérés")
        self.sugg_title.setProperty("role", "caption")
        self.sugg_title.setContentsMargins(0, 8, 0, 2)
        pl.addWidget(self.sugg_title)
        self.sugg_host = QWidget()
        self.sugg = FlowLayout(self.sugg_host)
        pl.addWidget(self.sugg_host)
        self.sugg_buttons: dict[str, QToolButton] = {}
        for name in HIGH_LEVEL:
            b = QToolButton()
            b.setText(name)
            b.setProperty("role", "suggest")
            b.setToolTip(f"Ajouter « {name} » en un clic")
            style.name(b, f"Ajouter le tag {name}")
            b.clicked.connect(lambda _c=False, n=name: self.add_tag(n, STYLE_FAMILY))
            self.sugg.addWidget(b)
            self.sugg_buttons[name] = b
        pl.addStretch(1)

        # --- page « rien de sélectionné » et page « tout est classé »
        empty = QWidget()
        el = QVBoxLayout(empty)
        self.empty_hint = QLabel("Sélectionnez un visuel dans la grille pour le classer.")
        self.empty_hint.setProperty("role", "secondary")
        self.empty_hint.setWordWrap(True)
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        el.addSpacing(24)
        el.addWidget(self.empty_hint)
        el.addStretch(1)
        done = QWidget()
        dl = QVBoxLayout(done)
        dl.addSpacing(32)
        self.done_label = QLabel("Tout est classé")
        self.done_label.setProperty("role", "classifydone")
        self.done_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        style.name(self.done_label, "Tout est classé")
        self.back_btn = QPushButton("Retour à la bibliothèque")
        style.name(self.back_btn, "Retour à la bibliothèque")
        self.back_btn.clicked.connect(self.back_requested)
        dl.addWidget(self.done_label)
        dl.addWidget(self.back_btn, 0, Qt.AlignmentFlag.AlignCenter)
        dl.addStretch(1)
        self.stack = PageStack()
        for w in (empty, page, done):
            self.stack.addWidget(w)
        self.page_motif = page
        inner = QWidget()
        il = QVBoxLayout(inner)
        il.setContentsMargins(14, 10, 12, 12)
        il.addWidget(self.stack)
        il.addStretch(1)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidget(inner)

        # --- barre d'action FIXE (hors défilement)
        self.bar = QFrame()
        self.bar.setObjectName("ClassifyBar")
        bl = QVBoxLayout(self.bar)
        bl.setContentsMargins(14, 8, 12, 12)
        bl.setSpacing(6)
        self.counter = QLabel()
        self.counter.setProperty("role", "secondary")
        style.name(self.counter, "Nombre de motifs restants à classer")
        self.action_btn = QPushButton()
        self.action_btn.setObjectName("ClassifyAction")
        self.action_btn.setProperty("role", "primary")
        self.action_btn.clicked.connect(self.validate)
        bl.addWidget(self.counter)
        bl.addWidget(self.action_btn)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.scroll, 1)
        lay.addWidget(self.bar)

        state.selection_changed.connect(self.show_selection)
        state.tags_changed.connect(self._external_change)
        state.reset.connect(lambda _r: self._sync_total())
        self.set_mode(None)

    # --- mode ---------------------------------------------------------------------------------------
    def set_mode(self, mode: str | None) -> None:
        """`MODE_NONE` (« Sans tag »), `MODE_PENDING` (« À valider ») ou None (hors classement)."""
        if mode == self.mode and mode is not None:
            return
        self.mode = mode if mode in (MODE_NONE, MODE_PENDING) else None
        pending = self.mode == MODE_PENDING
        self.action_btn.setText("Tout valider" if pending else "Valider et suivant")
        style.name(self.action_btn, "Tout valider les tags proposés" if pending else "Valider et suivant")
        self.section.setText("Tags proposés" if pending else "Tags")
        if self.mode == MODE_NONE:
            try:
                ensure_high_level(self._ctx.db)
            except Exception:  # noqa: BLE001 - base fermée ou nom en conflit : les boutons créeront à la demande
                pass
        self._ok.clear()
        self._dirty = False
        self._pid = None
        self._preview_key = None
        self.stack.setCurrentIndex(PAGE_EMPTY)
        if self.mode is not None:
            self.show_selection(self._state.selection)
        self._sync_total()

    # --- sélection ------------------------------------------------------------------------------------
    def show_selection(self, ids: list[int]) -> None:
        if self.mode is None:
            return
        new = ids[0] if len(ids) == 1 else None
        changed = new != self._pid
        if changed:
            if self._dirty:                      # motif quitté sans « valider » : la liste se met à jour après coup
                self._dirty = False
                QTimer.singleShot(0, self._state.notify_tags)
            self._ok.clear()
        self._pid = new
        if new is None:
            self.stack.setCurrentIndex(PAGE_DONE if self._is_done() else PAGE_EMPTY)
            self._sync_buttons()
            return
        self.stack.setCurrentIndex(PAGE_MOTIF)
        self._load()
        if changed:
            anim.fade_in(self.page_motif, anim.FAST)

    def _is_done(self) -> bool:
        s = self._state
        return self.mode is not None and s.total == 0 and not s.query_pending and not s.debounce.isActive()

    def _sync_total(self) -> None:
        if self.mode is None:
            return
        done = self._is_done()
        self.counter.setText("Tout est classé" if done else remaining_text(self._state.total))
        if self._pid is None:
            self.stack.setCurrentIndex(PAGE_DONE if done else PAGE_EMPTY)
        self._sync_buttons()

    def _external_change(self) -> None:
        if self.mode is not None and self._pid is not None:
            self._load()

    # --- contenu -------------------------------------------------------------------------------------
    def _load(self) -> None:
        m = self._state.motifs.get(self._pid) if self._pid is not None else None
        if m is None:
            self._pid = None
            self.stack.setCurrentIndex(PAGE_EMPTY)
            self._sync_buttons()
            return
        existing = [p for p in m.paths if not p.missing]
        full = existing[0].abs_path if existing else (m.paths[0].abs_path if m.paths else "")
        self.f_name.setText(m.title)
        self.f_file.set_full_text(os.path.basename(full), full)
        self.f_size.setText(dims_text(m) or "—")
        self.f_points.setText(f"{m.stitch_count:,}".replace(",", " ") if m.stitch_count is not None else "—")
        mf = machine_format(self._ctx.settings)
        fmts = sorted(ordered_formats(m), key=lambda f: f != mf)
        self.f_format.setText(", ".join(f.upper() + (" (machine)" if f == mf != "exp" else "") for f in fmts)
                              + ("" if m.has_exp else f" · {NO_EXP}"))
        self._load_preview(m)
        self._fill_chips(m)
        fams = {f.id: f.name for f in TagFamilyRepo(self._ctx.db).list()}
        self.input.set_data(self._state.tags.list(), autotags.dictionary(), fams, [t.id for t in m.tags])
        self._sync_buttons()

    def _families(self) -> dict[int | None, tuple[str, int]]:
        out: dict[int | None, tuple[str, int]] = {}
        for i, f in enumerate(TagFamilyRepo(self._ctx.db).list()):
            out[f.id] = (f.name, i)
        out[None] = ("Sans famille", 10_000)
        return out

    def _fill_chips(self, m) -> None:
        _clear(self.groups)
        _clear(self.flow)
        self.chips, self.group_titles = [], []
        pulse, self._pulse = self._pulse, None

        def add(flow, tag, state: str, tip: str, removable: bool) -> None:
            chip = ClassifyChip(tag, state, tip=tip, removable=removable)
            chip.clicked.connect(self.confirm)
            chip.removed.connect(self.reject if state == "proposed" else self.remove)
            self.chips.append(chip)
            flow.addWidget(chip)
            if tag.id == pulse:                                   # petite animation : le chip vient d'être validé
                QTimer.singleShot(0, lambda c=chip: anim.fade_in(c, anim.NORMAL))

        if self.mode == MODE_PENDING:
            autos = self._state.tags.auto_tags_unit(m.id)
            auto_ids = {a.tag.id for a in autos}
            fams = self._families()
            items = [(a.tag, "proposed", source_tip(a.source, a.confidence)) for a in autos]
            items += [(t, "ok", "") for t in m.tags if t.id in self._ok and t.id not in auto_ids]
            by_fam: dict[int | None, list] = {}
            for it in items:
                by_fam.setdefault(it[0].family_id if it[0].family_id in fams else None, []).append(it)
            for fid in sorted(by_fam, key=lambda k: fams[k][1]):
                title = QLabel(fams[fid][0])
                title.setProperty("role", "secondary")
                self.groups.addWidget(title)
                host = QWidget()
                flow = FlowLayout(host)
                for tag, state, tip in sorted(by_fam[fid], key=lambda x: (x[1] != "proposed", fold_text(x[0].name))):
                    add(flow, tag, state, tip, removable=state == "proposed")
                self.groups.addWidget(host)
                self.group_titles.append(fams[fid][0])
            self.flow_host.setVisible(False)
            if any(c.state == "proposed" for c in self.chips):
                self.hint.setText("Cliquez un tag pour le valider ; × le rejette (il ne reviendra plus).")
            elif self.chips:
                self.hint.setText("Tout est validé pour ce motif : « Tout valider » passe au suivant.")
            else:
                self.hint.setText("Aucun tag proposé pour ce motif : ajoutez-en un ci-dessous ou passez au suivant.")
        else:
            for t in sorted(m.tags, key=lambda t: fold_text(t.name)):
                add(self.flow, t, "ok", "", True)
            self.flow_host.setVisible(bool(m.tags))
            self.hint.setText("Ajoutez au moins un tag, puis « Valider et suivant ».")
        self.hint.setVisible(True)
        in_none = self.mode == MODE_NONE
        self.sugg_title.setVisible(in_none)
        self.sugg_host.setVisible(in_none)
        have = {fold_text(t.name) for t in m.tags}
        for name, b in self.sugg_buttons.items():
            b.setVisible(fold_text(name) not in have)

    def _load_preview(self, m) -> None:
        key = (m.id, m.sha256)
        if key == self._preview_key:
            return
        self._preview_key = key
        self._preview_token += 1
        token = self._preview_token
        self.preview.set_source(None)
        runner = getattr(self._ctx, "runner", None)
        self.preview.setVisible(m.showable and runner is not None)
        if runner is None or not m.showable:
            return
        store = getattr(self._ctx, "thumb_store", None) or getattr(self, "_store", None)
        if store is None:
            store = self._store = ThumbStore(max_bytes=self._ctx.cache_limit_bytes())
        db = self._ctx.db
        runner.submit(lambda _c: preview_job(db, store, m, PREVIEW_SRC), key="classify-preview",
                      on_result=lambda img, t=token: self._preview_done(t, img),
                      on_error=lambda _e, t=token: self._preview_done(t, None))

    def _preview_done(self, token: int, img) -> None:
        if token != self._preview_token:
            return
        if img is None:
            self._preview_key = None
            self.preview.setVisible(False)
            return
        self.preview.set_source(QPixmap.fromImage(img))

    # --- actions ----------------------------------------------------------------------------------------
    def confirm(self, tag_id: int) -> None:
        """Clic sur un tag proposé : validé (devient un tag manuel), le chip passe à l'état « validé »."""
        if self._pid is None:
            return
        self._state.tags.confirm(self._pid, tag_id)
        self._ok.add(tag_id)
        self._pulse = tag_id
        self._dirty = True
        self._load()

    def reject(self, tag_id: int) -> None:
        """× sur un tag proposé : rejeté, il ne revient jamais sur ce motif."""
        if self._pid is None:
            return
        self._state.tags.unassign(tag_id, [self._pid])
        self._dirty = True
        self._load()

    def remove(self, tag_id: int) -> None:
        """× sur un tag posé à la main (Sans tag) : retiré."""
        if self._pid is None:
            return
        self._state.tags.unassign(tag_id, [self._pid])
        self._ok.discard(tag_id)
        self._dirty = True
        self._load()

    def add_tag(self, text: str, family: str | None = None) -> bool:
        """Ajout manuel (champ ou tag suggéré) : tag existant (nom replié) ou créé dans `family`."""
        text = (text or "").strip()
        if not text or self._pid is None:
            return False
        repo = self._state.tags
        key = fold_text(text)
        existing = next((t for t in repo.list() if fold_text(t.name) == key), None)
        try:
            if existing is not None:
                tag = existing
            else:
                fams = TagFamilyRepo(self._ctx.db)
                fam = fams.by_name(family or FAMILY_FALLBACK) or fams.create(family or FAMILY_FALLBACK)
                tag = repo.create(text, family_id=fam.id)
            repo.assign(tag.id, [self._pid])
        except TagError as exc:
            dialogs.notify(self, "Tag", str(exc))
            return False
        self._ok.add(tag.id)
        self._pulse = tag.id
        self._dirty = True
        self.input.clear()
        self._load()
        return True

    @property
    def can_validate(self) -> bool:
        if self.mode is None or self._pid is None:
            return False
        if self.mode == MODE_PENDING:
            return True
        m = self._state.motifs.get(self._pid)
        return bool(m is not None and m.tags)

    def _sync_buttons(self) -> None:
        ok = self.can_validate
        self.action_btn.setEnabled(ok)
        if self.mode is None:
            return
        pending = self.mode == MODE_PENDING
        tip = ("Valider tous les tags proposés de ce motif et passer au suivant" if pending
               else "Valider les tags posés et passer au motif suivant")
        if self.mode == MODE_NONE and self._pid is not None and not ok:
            tip = "Ajoutez d'abord au moins un tag"
        self.action_btn.setToolTip(f"{tip} ({SHORTCUT_TEXT})")

    def validate(self) -> bool:
        """« Tout valider » (valide tous les tags proposés) / « Valider et suivant » ; le motif quitte la liste et la
        fenêtre passe au suivant (`advance_requested`). Retourne False si rien n'a été fait."""
        if not self.can_validate:
            return False
        pid = self._pid
        if self.mode == MODE_PENDING:
            for a in self._state.tags.auto_tags_unit(pid):
                self._state.tags.confirm(pid, a.tag.id)
        self._dirty = False
        self._ok.clear()
        self.advance_requested.emit(pid)
        return True
