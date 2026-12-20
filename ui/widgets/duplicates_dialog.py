"""« Doublons » : motifs de même contenu sous des noms différents, fusion non destructive et annulation.

La recherche tourne en arrière-plan (progression, annulation). Fusionner masque le doublon du catalogue et reprend
ses tags, favori, notes et historique : aucun fichier n'est modifié ni supprimé. L'onglet « Fusions faites » permet de
revenir en arrière. `changed` est émis après chaque fusion ou annulation : le catalogue doit se recharger."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QDialog, QFrame, QHBoxLayout, QLabel, QListWidgetItem,
                               QProgressBar, QPushButton, QRadioButton, QVBoxLayout, QWidget)

from core import duplicates, embroidery
from core.i18n import tr, trn
from core.repos import MergeRepo, MotifRepo
from core.repositories import RepoError
from ui.widgets.fit_list import FitList, FitScroll, FitTabs
from ui import popin
from ui import dialogs, style

THUMB = 64


def info_text() -> str:
    return tr("Les fichiers ne sont pas modifiés ; le doublon est masqué du catalogue et ses tags, favoris, notes, historique sont repris.")


def default_keeper(motifs) -> int:
    """Motif à garder par défaut : le plus de métadonnées (favori, tags, notes), à égalité le plus ancien."""
    return max(motifs, key=lambda m: (m.favorite, len(m.tags), bool(m.notes.strip()), -m.id)).id


def _info(m, path: str | None) -> str:
    dims = f"{m.width_mm:.0f} × {m.height_mm:.0f} mm" if m.width_mm and m.height_mm else ""
    pts = trn(m.stitch_count, "{n} point", "{n} points") if m.stitch_count is not None else ""
    return "\n".join(x for x in (m.title, path or tr("fichier absent"), " · ".join(x for x in (dims, pts) if x)) if x)


class _Group(QFrame):
    """Un groupe de doublons : un bouton radio par motif (celui à garder) et « Fusionner »."""
    merge_requested = Signal(object)

    def __init__(self, n: int, rows: list, loader, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("role", "card")
        self.rows = rows                                   # [(Motif, chemin)]
        self.radios: dict[int, QRadioButton] = {}
        self.thumbs: dict[int, QLabel] = {}
        self._buttons = QButtonGroup(self)
        keep = default_keeper([m for m, _p in rows])
        lay = QVBoxLayout(self)
        head = QLabel(trn(len(rows), "Groupe {g} : {n} motif identique", "Groupe {g} : {n} motifs identiques", g=n))
        head.setProperty("role", "strong")
        lay.addWidget(head)
        for m, path in rows:
            line = QHBoxLayout()
            radio = QRadioButton(tr("Garder"))
            radio.setChecked(m.id == keep)
            style.name(radio, tr("Garder {title}", title=m.title), tr("Le motif conservé reprend les métadonnées des autres"))
            self._buttons.addButton(radio)
            self.radios[m.id] = radio
            th = QLabel()
            th.setFixedSize(THUMB, THUMB)
            th.setAlignment(Qt.AlignmentFlag.AlignCenter)
            style.name(th, tr("Aperçu de {title}", title=m.title))
            self.thumbs[m.id] = th
            text = QLabel(_info(m, path))
            text.setProperty("role", "secondary")
            text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            line.addWidget(radio)
            line.addWidget(th)
            line.addWidget(text, 1)
            lay.addLayout(line)
        self.merge_btn = QPushButton(tr("Fusionner"))
        style.name(self.merge_btn, tr("Fusionner le groupe {n}", n=n))
        self.merge_btn.clicked.connect(lambda: self.merge_requested.emit(self))
        foot = QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(self.merge_btn)
        lay.addLayout(foot)
        self._loader = loader
        self.fill_thumbs()

    @property
    def kept(self) -> int:
        return next(i for i, r in self.radios.items() if r.isChecked())

    @property
    def others(self) -> list[int]:
        return [m.id for m, _p in self.rows if m.id != self.kept]

    def fill_thumbs(self) -> None:
        if self._loader is None:
            return
        size = self._loader.bucket_for(THUMB, self.devicePixelRatioF())
        for m, _p in self.rows:
            pm = self._loader.best(m.id, size)
            if pm is None:
                self._loader.request(m, size)
            else:
                self.thumbs[m.id].setPixmap(pm.scaled(QSize(THUMB, THUMB), Qt.AspectRatioMode.KeepAspectRatio,
                                                      Qt.TransformationMode.SmoothTransformation))


class DuplicatesDialog(QDialog):
    changed = Signal()                  # fusion ou annulation faite : recharger le catalogue

    def __init__(self, ctx, parent: QWidget | None = None, loader=None) -> None:
        super().__init__(parent)
        self._ctx, self._loader = ctx, loader
        self._worker = None
        self.groups: list[_Group] = []
        self.setWindowTitle(tr("Doublons"))
        self.setMinimumWidth(760)               # la hauteur suit les groupes (popin) ; ils défilent au plafond
        # --- onglet « Doublons »
        self.status = QLabel()
        self.status.setProperty("role", "secondary")
        self.status.setWordWrap(True)
        style.name(self.status, tr("État de la recherche de doublons"))
        self.progress = QProgressBar()
        style.name(self.progress, tr("Progression de la recherche"))
        self.cancel_btn = QPushButton(tr("Annuler la recherche"))
        self.cancel_btn.clicked.connect(self._cancel)
        self.again_btn = QPushButton(tr("Relancer la recherche"))
        self.again_btn.clicked.connect(self.search)
        top = QHBoxLayout()
        top.addWidget(self.progress, 1)
        top.addWidget(self.cancel_btn)
        self.empty = QLabel(tr("Aucun doublon trouvé"))
        self.empty.setProperty("role", "secondary")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.hide()
        self._box = QVBoxLayout()
        self._box.setAlignment(Qt.AlignmentFlag.AlignTop)
        holder = QWidget()
        holder.setLayout(self._box)
        self.scroll = FitScroll()
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidget(holder)
        style.name(self.scroll, tr("Groupes de doublons"))
        self.all_btn = QPushButton(tr("Tout fusionner"))
        style.name(self.all_btn, tr("Fusionner tous les groupes"), tr("Garde le motif choisi dans chaque groupe"))
        self.all_btn.clicked.connect(self.merge_all)
        foot = QHBoxLayout()
        foot.addWidget(self.again_btn)
        foot.addStretch(1)
        foot.addWidget(self.all_btn)
        info = QLabel(info_text())
        info.setWordWrap(True)
        info.setProperty("role", "secondary")
        page = QWidget()
        pl = QVBoxLayout(page)
        for w in (info, self.status):
            pl.addWidget(w)
        pl.addLayout(top)
        pl.addWidget(self.empty)
        pl.addWidget(self.scroll, 1)
        pl.addLayout(foot)
        # --- onglet « Fusions faites »
        self.done_list = FitList()
        style.name(self.done_list, tr("Fusions faites"))
        self.done_empty = QLabel(tr("Aucune fusion"))
        self.done_empty.setProperty("role", "secondary")
        self.undo_btn = QPushButton(tr("Annuler la fusion"))
        style.name(self.undo_btn, tr("Annuler la fusion sélectionnée"), tr("Le motif masqué réapparaît dans le catalogue"))
        self.undo_btn.setEnabled(False)
        self.undo_btn.clicked.connect(self.undo_selected)
        self.done_list.itemSelectionChanged.connect(lambda: self.undo_btn.setEnabled(bool(self.done_list.selectedItems())))
        page2 = QWidget()
        p2 = QVBoxLayout(page2)
        p2.addWidget(self.done_empty)
        p2.addWidget(self.done_list, 1)
        p2.addWidget(self.undo_btn, 0, Qt.AlignmentFlag.AlignRight)
        self.tabs = FitTabs()
        self.tabs.addTab(page, tr("Doublons"))
        self.tabs.addTab(page2, tr("Fusions faites"))
        lay = QVBoxLayout(self)
        lay.addWidget(self.tabs)
        if loader is not None:
            loader.loaded.connect(self._thumb_loaded)
        self.refresh_merges()
        self.search()

    # --- recherche (hors thread UI) -----------------------------------------------------------
        popin.embed(self)
    @property
    def searching(self) -> bool:
        return self._worker is not None

    def search(self) -> None:
        for g in self.groups:
            g.deleteLater()
        self.groups = []
        self.empty.hide()
        self.all_btn.setEnabled(False)
        self.again_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.show()
        self.progress.setRange(0, 0)                         # indéterminée tant que le total est inconnu
        self.progress.show()
        self.status.setText(tr("Recherche en cours…"))
        db = self._ctx.db

        def job(c):
            found = duplicates.find_duplicates(db, progress=lambda d, t: c.progress(d, t), cancel=c.cancel)
            repo = MotifRepo(db)
            out = []
            for ids in found:
                rows = [(m, embroidery.pattern_path(db, m.id)) for m in map(repo.get, ids) if m is not None]
                if len(rows) > 1:
                    out.append(rows)
            return out, c.cancelled

        self._worker = self._ctx.runner.submit(job, key="duplicates", on_result=self._found, on_error=self._failed,
                                               on_progress=self._progress)

    def _progress(self, done: int, total: int, _text: str) -> None:
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(done)
        self.status.setText(tr("Analyse des motifs : {done} sur {total}", done=done, total=total))

    def _finish_search(self) -> None:
        self._worker = None
        self.progress.hide()
        self.cancel_btn.hide()
        self.again_btn.setEnabled(True)

    def _failed(self, msg: str) -> None:
        self._finish_search()
        self.status.setText(tr("La recherche a échoué : {msg}", msg=msg))

    def _found(self, res) -> None:
        groups, cancelled = res
        self._finish_search()
        for n, rows in enumerate(groups, 1):
            g = _Group(n, rows, self._loader)
            g.merge_requested.connect(self.merge_group)
            self._box.addWidget(g)
            self.groups.append(g)
        self._sync_state(cancelled)

    def _sync_state(self, cancelled: bool = False) -> None:
        n = len(self.groups)
        self.empty.setVisible(not n and not cancelled)
        self.all_btn.setEnabled(n > 0)
        self.status.setText((tr("Recherche annulée : résultats partiels. ") if cancelled else "")
                            + (trn(n, "{n} groupe de doublons", "{n} groupes de doublons") if n else ""))

    def _cancel(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
            self.cancel_btn.setEnabled(False)

    def done(self, r: int) -> None:
        self._cancel()
        super().done(r)

    def _thumb_loaded(self, _motif_id: int) -> None:
        for g in self.groups:
            g.fill_thumbs()

    # --- fusion -----------------------------------------------------------------------------------
    def _merge(self, g: _Group) -> bool:
        try:
            duplicates.merge(self._ctx.db, g.kept, g.others)
        except RepoError as exc:
            dialogs.notify(self, tr("Fusion impossible"), str(exc))
            return False
        return True

    def merge_group(self, g: _Group) -> None:
        if not self._merge(g):
            return
        self.groups.remove(g)
        g.deleteLater()
        self._after_merge()

    def merge_all(self) -> None:
        n = len(self.groups)
        if not n or not dialogs.confirm(
                self, tr("Tout fusionner"), trn(n, "Fusionner {n} groupe de doublons ?", "Fusionner {n} groupes de doublons ?"),
                info_text(), ok_text=tr("Tout fusionner")):
            return
        for g in list(self.groups):
            if self._merge(g):
                self.groups.remove(g)
                g.deleteLater()
        self._after_merge()

    def _after_merge(self) -> None:
        self._sync_state()
        self.refresh_merges()
        self.changed.emit()

    # --- fusions faites ----------------------------------------------------------------------------
    def refresh_merges(self) -> None:
        recs = MergeRepo(self._ctx.db).list()
        self.done_list.clear()
        for r in recs:
            it = QListWidgetItem(tr("« {merged} » fusionné dans « {kept} »  ·  {when}", merged=r.merged_title or r.merged_sha[:8],
                                  kept=r.kept_title or r.kept_sha[:8], when=r.merged_at))
            it.setData(Qt.ItemDataRole.UserRole, r.merged_sha)
            self.done_list.addItem(it)
        self.done_list.setVisible(bool(recs))
        self.done_empty.setVisible(not recs)

    def undo_selected(self) -> None:
        sel = self.done_list.selectedItems()
        if sel and duplicates.unmerge(self._ctx.db, sel[0].data(Qt.ItemDataRole.UserRole)):
            self.refresh_merges()
            self.changed.emit()
