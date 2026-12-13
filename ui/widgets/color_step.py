"""Étape « Définition des couleurs » de l'envoi : modèle cliquable, rotation, bobines par partie colorée.

Une page par motif du lot (Précédent / Suivant / Passer cette étape). Les choix sont posés sur le `PlanItem`
(`quarter_turns`, `spool_assignments`) et mémorisés par motif (`SpoolMapRepo`) : ils sont pré-remplis au
prochain envoi. Le fichier envoyé n'est modifié qu'à l'envoi (`transfer.apply_customization`).
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QFrame, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QPushButton, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

from core.i18n import tr
from core import color_parts as cp
from core import spool_inf, spools
from core import transfer as t
from core.i18n import language, tr, trn
from core.formats.exp import parse_exp
from core.logging_setup import get_logger
from core.repos.families import FamilyRepo
from core.repos.motifs import MotifRepo
from core.repos.spool_map import SpoolMapRepo
from core.rotate import expected_size_mm, normalize_turns
from core.thread_usage import LOW, SHORT, thread_lengths, usage_rows
from ui import style
from ui.orientation_service import OrientationService
from ui.theme import tokens as tk
from ui.widgets.color_model import ModelView, hex_rgb, paint_row_state, paint_swatch, tokens_for
from ui.widgets.spool_picker import SpoolPicker

log = get_logger("colorstep")

KEY_COLORS_STEP = "send_colors_step"          # réglage global : proposer l'étape à chaque envoi (défaut : oui)
ROLE_IDX = Qt.ItemDataRole.UserRole
ROLE_FILE = Qt.ItemDataRole.UserRole + 1      # couleur du fichier (0xRRGGBB)
ROLE_SPOOL = Qt.ItemDataRole.UserRole + 2     # couleur de la bobine ou None
ROLE_SUB = Qt.ItemDataRole.UserRole + 3
ROLE_USE = Qt.ItemDataRole.UserRole + 4       # consommation de fil (texte) ; vide tant que non calculée
ROLE_LEVEL = Qt.ItemDataRole.UserRole + 5     # niveau de `thread_usage` (teinte du texte)
_LENGTHS: dict[tuple, dict[int, float]] = {}  # (id du motif, sha) -> mètres par bloc ; {} = illisible
_LENGTHS_MAX = 64
ELIGIBLE_KINDS = ("exp", "sibling", "convert")


def _n(x: int) -> str:
    """Entier avec séparateur de milliers (espace en français)."""
    s = f"{x:,}"
    return s.replace(",", " ") if language() == "fr" else s


def customization_summary(item: t.PlanItem) -> str:
    """« Couleurs : 5 bobines attribuées · tourné 90° » ; vide sans attribution ni rotation."""
    n = len({b for b, s in (item.spool_assignments or {}).items() if s})
    q = item.quarter_turns % 4
    if not n and not q:
        return ""
    bits = [trn(n, "{n} bobine attribuée", "{n} bobines attribuées") if n else tr("couleurs d'origine")]
    if q:
        bits.append(tr("tourné {deg}°", deg=90 * q))
    return tr("Couleurs : {bits}", bits=" · ".join(bits))


def eligible(item: t.PlanItem) -> bool:
    """Motifs dont le fichier à envoyer est déjà un EXP connu (les motifs « à choisir » n'ont pas encore de modèle)."""
    return item.kind in ELIGIBLE_KINDS and not item.needs_choice and not any(
        not b.startswith(t.custom_error()) for b in item.blocking)


class _Model:
    """État d'édition d'un motif : design lu, couleurs d'origine, parties, attributions, rotation."""

    def __init__(self, item: t.PlanItem) -> None:
        self.item = item
        self.error: str | None = None
        self.design = None
        self.base: dict[int, int] = {}
        self.parts: list[cp.ColorPart] = []
        self.selected: int | None = None
        self.q = normalize_turns(item.quarter_turns)
        self.assign: dict[int, str] = {int(b): s for b, s in (item.spool_assignments or {}).items() if s}
        self.orient_source = "manual"
        self.orient_score: float | None = None
        self._load()

    def _load(self) -> None:
        item = self.item
        t.reset_customization(item)                      # toujours partir du fichier d'origine
        raw, err = t._load(item)
        if raw is None:
            self.error = err or tr("Lecture impossible.")
            return
        design = parse_exp(raw)
        if not design.ok or design.bounds is None:
            self.error = tr("Motif illisible : {reason}", reason=tr(design.error) if design.error else tr("aucun point"))
            return
        inf = next((c.source_path for c in item.companions if c.kind == t.KIND_INF and c.source_path), None)
        try:
            base = {i: e.rgb for i, e in enumerate(spool_inf.fallback_entries(design, inf))}
        except Exception:                                # noqa: BLE001 - affichage seulement : couleurs du dessin
            base = {}
        self.design = design
        self.base = {i: base.get(i, cp.current_rgb(design, i)) for i in range(len(design.blocks))}
        self.parts = cp.parts(design, self.base)
        valid = {p.index for p in self.parts}
        self.assign = {b: s for b, s in self.assign.items() if b in valid}
        self.selected = self.parts[0].index if self.parts else None

    def part(self, index: int) -> cp.ColorPart | None:
        return next((p for p in self.parts if p.index == index), None)

    def spool_of(self, index: int, store: spools.SpoolStore) -> spools.Spool | None:
        return store.get(self.assign.get(index))

    def shown_colors(self, store: spools.SpoolStore) -> dict[int, int]:
        out = dict(self.base)
        for b in self.assign:
            sp = store.get(self.assign[b])
            if sp is not None:
                out[b] = sp.rgb
        return out

    def push(self) -> None:
        """Reporte l'état sur le PlanItem (pris en compte par `apply_customization` / l'envoi)."""
        self.item.quarter_turns = self.q
        self.item.spool_assignments = dict(self.assign) or None


PART_H = 44


class _PartDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index) -> QSize:
        return QSize(0, PART_H)

    def paint(self, p: QPainter, option, index) -> None:
        t_ = tokens_for(option.widget)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(option.rect)
        paint_row_state(p, r, t_, selected, hovered)
        small = QFont(option.font)
        small.setPointSizeF(11.0)
        p.setFont(small)
        p.setPen(tk.qcolor(t_.accent if selected else t_.text2))
        num = QRectF(r.x() + 10, r.y(), 20, r.height())
        p.drawText(num, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, str(index.data(ROLE_IDX) + 1))
        x = num.right() + 8
        file_rgb, spool_rgb = index.data(ROLE_FILE), index.data(ROLE_SPOOL)
        cy = r.y() + r.height() / 2
        paint_swatch(p, QRectF(x, cy - 11, 22, 22), file_rgb, t_)
        p.setPen(tk.qcolor(t_.text2))
        p.drawText(QRectF(x + 24, r.y(), 18, r.height()), Qt.AlignmentFlag.AlignCenter, "→")
        sw = QRectF(x + 44, cy - 11, 22, 22)
        paint_swatch(p, sw, spool_rgb, t_)
        tx = sw.right() + 10
        p.setFont(option.font)
        p.setPen(tk.qcolor(t_.text))
        text = index.data(Qt.ItemDataRole.DisplayRole)
        w = int(r.right() - tx - 6)
        p.drawText(QRectF(tx, r.y() + 3, w, r.height() / 2 - 1), Qt.AlignmentFlag.AlignVCenter,
                   option.fontMetrics.elidedText(text, Qt.TextElideMode.ElideRight, w))
        p.setFont(small)
        bot = QRectF(tx, r.y() + r.height() / 2, w, r.height() / 2 - 2)
        use = index.data(ROLE_USE) or ""
        fm = QFontMetrics(small)
        uw = min(fm.horizontalAdvance(use) + 8, w * 0.6) if use else 0
        p.setPen(tk.qcolor(t_.text2))
        p.drawText(bot.adjusted(0, 0, -uw, 0), Qt.AlignmentFlag.AlignVCenter,
                   fm.elidedText(index.data(ROLE_SUB), Qt.TextElideMode.ElideRight, int(w - uw)))
        if use:
            p.setPen(tk.qcolor({SHORT: t_.danger, LOW: t_.warning}.get(index.data(ROLE_LEVEL), t_.text2)))
            p.drawText(bot, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                       fm.elidedText(use, Qt.TextElideMode.ElideLeft, int(uw)))
        p.restore()


class ColorStepPage(QWidget):
    """Page « Définition des couleurs » (un motif à la fois)."""

    step_done = Signal()                 # « Suivant » sur le dernier motif, ou « Passer cette étape »
    cancel_requested = Signal()
    manage_requested = Signal()
    changed = Signal()                   # un choix a changé (le dialogue met son récapitulatif à jour)

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._models: dict[int, _Model] = {}
        self._items: list[t.PlanItem] = []
        self._index = 0
        self._orient_busy: set[int] = set()
        self._orient_tasks: dict[int, object] = {}      # id(item) -> tâche d'analyse en cours (annulable)
        self._orient_epoch = 0                           # change quand l'étape/le motif est quitté : résultat périmé
        self._hover_part: int | None = None
        self.title = QLabel(tr("Définition des couleurs"))         # caché : le fil d'étapes du dialogue le dit
        self.title.setProperty("role", "title")
        self.title.setVisible(False)
        self.subtitle = QLabel("")
        self.subtitle.setProperty("role", "section")
        hint = style.secondary_label(tr("Survolez une partie du motif pour la repérer, cliquez dessus pour choisir sa "
                                         "bobine. Sans choix, le fichier garde ses couleurs."))
        # --- modèle -------------------------------------------------------------------------------------
        self.view = ModelView()
        self.view.tip = self._tip
        self.rot_left = QPushButton(tr("↺ Tourner à gauche"))
        self.rot_right = QPushButton(tr("Tourner à droite ↻"))
        self.auto_btn = QPushButton(tr("Orienter automatiquement"))
        for b, tip, name in ((self.rot_left, tr("Tourner le motif d'un quart de tour vers la gauche"),
                              tr("Tourner à gauche")),
                             (self.rot_right, tr("Tourner le motif d'un quart de tour vers la droite"),
                              tr("Tourner à droite")),
                             (self.auto_btn, tr("Laisser l'application proposer l'orientation (analyse du dessin)"),
                              tr("Orienter automatiquement"))):
            b.setToolTip(tip)
            style.name(b, name)
        self.rot_label = QLabel("")
        self.rot_label.setProperty("role", "secondary")
        self.rot_label.setWordWrap(True)
        self.recap = QLabel("")
        self.recap.setProperty("role", "strongSmall")
        self.recap.setWordWrap(True)
        rot = QHBoxLayout()
        rot.setSpacing(6)
        rot.addWidget(self.rot_left)
        rot.addWidget(self.rot_right)
        rot.addWidget(self.auto_btn)
        rot.addStretch(1)
        left = QVBoxLayout()
        left.setSpacing(6)
        left.addWidget(self.view, 1)
        left.addLayout(rot)
        left.addWidget(self.rot_label)
        left.addWidget(self.recap)
        # --- parties et bobines -------------------------------------------------------------------------
        self.parts_title = QLabel(tr("Parties du motif, dans l'ordre de couture"))
        self.parts_title.setProperty("role", "caption")
        self.parts = QListWidget()
        self.parts.setItemDelegate(_PartDelegate(self.parts))
        self.parts.setMouseTracking(True)
        self.parts.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        style.name(self.parts, tr("Parties colorées du motif"))
        self.parts.viewport().installEventFilter(self)
        self.pick_title = QLabel(tr("Bobine de la partie sélectionnée"))
        self.pick_title.setProperty("role", "caption")
        self.picker = SpoolPicker()
        self.auto_assign_btn = QPushButton(tr("Attribuer automatiquement les plus proches"))
        self.auto_assign_btn.setToolTip(tr("Pour chaque partie sans bobine : la bobine la plus proche de sa couleur"))
        style.name(self.auto_assign_btn, tr("Attribuer automatiquement les plus proches"))
        self.parts.setFrameShape(QFrame.Shape.NoFrame)
        self.picker.list.setFrameShape(QFrame.Shape.NoFrame)
        self.side = QFrame()                             # colonne droite : une carte délimitée
        self.side.setProperty("role", "panel")
        right = QVBoxLayout(self.side)
        right.setContentsMargins(12, 12, 12, 12)
        right.setSpacing(8)
        right.addWidget(self.parts_title)
        right.addWidget(self.parts)
        sep = QFrame()
        sep.setProperty("role", "sep")
        sep.setFixedHeight(1)
        right.addWidget(sep)
        right.addWidget(self.pick_title)
        right.addWidget(self.picker, 1)
        right.addWidget(self.auto_assign_btn)
        body = QHBoxLayout()
        body.setSpacing(16)
        body.addLayout(left, 5)
        body.addWidget(self.side, 4)
        # --- navigation ---------------------------------------------------------------------------------------
        self.always_box = QCheckBox(tr("Proposer cette étape à chaque envoi"))
        self.always_box.setChecked(bool(ctx.settings.get(KEY_COLORS_STEP, True)))
        self.always_box.setToolTip(tr("Décoché : le dialogue s'ouvre directement sur la confirmation d'envoi ; "
                                       "« Définir les couleurs… » reste disponible."))
        style.name(self.always_box, tr("Proposer l'étape des couleurs à chaque envoi"))
        self.cancel_btn = QPushButton(tr("Annuler"))
        self.prev_btn = QPushButton(tr("Précédent"))
        self.skip_btn = QPushButton(tr("Passer cette étape"))
        self.skip_btn.setToolTip(tr("Garder les couleurs actuelles et passer à la confirmation d'envoi"))
        self.next_btn = QPushButton(tr("Suivant"))
        for b in (self.rot_left, self.rot_right, self.auto_btn, self.auto_assign_btn, self.cancel_btn,
                  self.prev_btn, self.skip_btn, self.picker.manage_btn):
            b.setAutoDefault(False)              # seul « Suivant » répond à Entrée
        self.next_btn.setDefault(True)
        nav = QHBoxLayout()
        nav.addWidget(self.always_box)
        nav.addStretch(1)
        for b in (self.cancel_btn, self.prev_btn, self.skip_btn, self.next_btn):
            nav.addWidget(b)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addWidget(self.title)
        lay.addWidget(self.subtitle)
        lay.addWidget(hint)
        lay.addLayout(body, 1)
        lay.addLayout(nav)
        # --- liens -----------------------------------------------------------------------------------------------
        self.view.hovered.connect(self._view_hovered)
        self.view.clicked.connect(self._view_clicked)
        self.parts.currentItemChanged.connect(self._list_chosen)
        self.parts.itemEntered.connect(lambda it: self._set_hover(it.data(ROLE_IDX)))
        self.picker.chosen.connect(self._spool_chosen)
        self.picker.manage_requested.connect(self.manage_requested)
        self.rot_left.clicked.connect(lambda: self.rotate(-1))
        self.rot_right.clicked.connect(lambda: self.rotate(1))
        self.auto_btn.clicked.connect(self.auto_orient)
        self.auto_assign_btn.clicked.connect(self.auto_assign)
        self.always_box.toggled.connect(lambda on: ctx.settings.set(KEY_COLORS_STEP, bool(on)))
        self.cancel_btn.clicked.connect(self.cancel_requested)
        self.prev_btn.clicked.connect(lambda: self.go(-1))
        self.next_btn.clicked.connect(lambda: self.go(1))
        self.skip_btn.clicked.connect(self._skip)

    # --- accès ----------------------------------------------------------------------------------------------------
    @property
    def store(self) -> spools.SpoolStore:
        return spools.get_store()

    @property
    def current(self) -> _Model | None:
        return self._models.get(id(self._items[self._index])) if self._items else None

    def models(self) -> list[_Model]:
        return [self._models[id(i)] for i in self._items if id(i) in self._models]

    def _skip(self) -> None:
        self._stop_orient()
        self.step_done.emit()

    def _stop_orient(self) -> None:
        """Annule les analyses d'orientation en cours et ignore leurs résultats tardifs."""
        self._orient_epoch += 1
        for task in list(self._orient_tasks.values()):
            try:
                task.cancel()
            except Exception:  # noqa: BLE001 - annulation au mieux
                pass
        self._orient_tasks.clear()
        self._orient_busy.clear()

    def hideEvent(self, e) -> None:
        self._stop_orient()                       # étape quittée (envoi, fermeture du dialogue…)
        super().hideEvent(e)

    def set_items(self, items: list[t.PlanItem]) -> None:
        """Motifs de l'étape (ceux dont le modèle est connu). Les choix déjà faits dans ce dialogue sont gardés."""
        self._stop_orient()
        self._items = list(items)
        for it in self._items:
            m = self._models.get(id(it))
            if m is None or m.error:
                self._models[id(it)] = _Model(it)
            else:
                t.reset_customization(it)             # retour sur l'étape : fichier d'origine, état d'édition conservé
        self._index = 0
        self._show()

    def refresh_spools(self) -> None:
        """La collection a pu changer (gestionnaire de bobines) : liste, suggestions et rendu à jour."""
        store = self.store
        for m in self._models.values():
            m.assign = {b: s for b, s in m.assign.items() if store.get(s) is not None}
            m.push()
        m = self.current
        if m is None or m.error or not self.isVisible():
            return
        self._fill_parts()
        self._render()
        self._sync_picker()
        self._sync_labels()

    # --- affichage ---------------------------------------------------------------------------------------------------
    def _show(self) -> None:
        m, n = self.current, len(self._items)
        self.prev_btn.setEnabled(self._index > 0)
        self.next_btn.setText(tr("Suivant") if self._index < n - 1 else tr("Continuer vers l'envoi"))
        if m is None:
            return
        title = m.item.source.title
        self.subtitle.setText(tr("Motif {i} / {n} : {title}", i=self._index + 1, n=n, title=title) if n > 1 else title)
        self.view.set_design(m.design)
        self.parts.blockSignals(True)
        self.parts.clear()
        self.parts.blockSignals(False)
        self._hover_part = None
        if m.error:
            self.rot_label.setText(m.error)
            self.recap.setText("")
            for w in (self.rot_left, self.rot_right, self.auto_btn, self.auto_assign_btn, self.picker):
                w.setEnabled(False)
            self.view.show_scene({}, 0, None)
            return
        for w in (self.rot_left, self.rot_right, self.auto_btn, self.auto_assign_btn, self.picker):
            w.setEnabled(True)
        self._fill_parts()
        self._render()
        self._sync_picker()
        self._sync_labels()
        self._request_lengths(m)

    def _lengths_key(self, m: _Model) -> tuple:
        """(bibliothèque, motif, sha) : un même id dans une autre bibliothèque est un autre motif."""
        db = getattr(self._ctx, "db", None)
        return str(getattr(db, "path", "")), m.item.source.pattern_id, m.item.source.sha256, self._fix_scale(m)

    @staticmethod
    def _fix_scale(m: _Model) -> float:
        fx = m.item.source.fix
        return float(fx.scale) if fx is not None and fx.applicable else 1.0

    def _request_lengths(self, m: _Model) -> None:
        """Longueurs de fil par bloc : calculées hors thread UI, mises en cache par (motif, sha)."""
        key, runner = self._lengths_key(m), getattr(self._ctx, "runner", None)
        if key in _LENGTHS:
            return
        self._lengths_failed = None

        def done(res, cache: bool = True) -> None:
            if cache:
                if len(_LENGTHS) >= _LENGTHS_MAX:
                    _LENGTHS.pop(next(iter(_LENGTHS)))
                _LENGTHS[key] = res or {}
            else:                                         # échec : « inconnue » ici, mais rien en cache (réessai)
                self._lengths_failed = key
            if self.current is m and not m.error:
                self._fill_parts()

        path, scale = m.item.source.path, self._fix_scale(m)
        if runner is None:
            _LENGTHS[key] = {}
        else:     # tâche refusée (runner fermé) : rien en cache, un nouvel essai reste possible
            runner.submit(lambda _c: thread_lengths(path, scale), key=f"lengths-{key}",
                          on_result=done, on_error=lambda _e: done({}, cache=False))

    def _fill_parts(self) -> None:
        m, store = self.current, self.store
        key = self._lengths_key(m)
        lens = {} if getattr(self, "_lengths_failed", None) == key else _LENGTHS.get(key)   # None : calcul en cours
        # Les longueurs (cache) intègrent l'échelle de la correction enregistrée ; la rotation ne les change pas.
        by_idx = {i: m.spool_of(i, store) for i in m.assign}
        by_idx = {i: sp for i, sp in by_idx.items() if sp is not None}
        use = {} if lens is None else {u.index: u for u in usage_rows(lens, by_idx, [p.index for p in m.parts])}
        self.parts.blockSignals(True)
        self.parts.clear()
        for p in m.parts:
            sp = m.spool_of(p.index, store)
            it = QListWidgetItem(sp.label if sp else tr("Couleur du fichier"))
            it.setData(ROLE_IDX, p.index)
            it.setData(ROLE_FILE, p.rgb)
            it.setData(ROLE_SPOOL, sp.rgb if sp else None)
            it.setData(ROLE_SUB, tr("{count} points", count=_n(p.stitch_count)) + f" · {hex_rgb(p.rgb)}")
            u = use.get(p.index)
            it.setData(ROLE_USE, u.text if u else "")
            it.setData(ROLE_LEVEL, u.level if u else None)
            it.setToolTip(self._tip(p.index))
            self.parts.addItem(it)
            if p.index == m.selected:
                self.parts.setCurrentItem(it)
        self.parts.setFixedHeight(min(PART_H * 5, PART_H * len(m.parts) + 4))     # le reste de la hauteur va au choix de bobine
        self.parts.blockSignals(False)

    def _render(self) -> None:
        m = self.current
        if m is None or m.error:
            return
        hl = self._hover_part if self._hover_part is not None else m.selected
        self.view.tip = self._tip
        self.view.show_scene(m.shown_colors(self.store), m.q, hl if len(m.parts) > 1 else None)

    def _sync_picker(self) -> None:
        m = self.current
        if m is None or m.error or m.selected is None:
            self.picker.set_target(None, None)
            return
        part = m.part(m.selected)
        self.pick_title.setText(tr("Bobine de la partie {n}", n=m.selected + 1))
        self.picker.set_target(part.rgb if part else None, m.assign.get(m.selected))

    def _sync_labels(self) -> None:
        m = self.current
        if m is None or m.error:
            return
        d = m.design
        w, h = expected_size_mm(d.width_mm, d.height_mm, m.q) if d.width_mm and d.height_mm else (0, 0)
        dims = f" · {round(w)} × {round(h)} mm" if w and h else ""
        base = tr("Orientation d'origine") if not m.q else tr("Tourné de {deg}° dans le sens horaire", deg=90 * m.q)
        busy = tr(" · analyse en cours…") if id(m.item) in self._orient_busy else ""
        self.rot_label.setText(base + dims + busy)
        m.push()
        self.recap.setText(customization_summary(m.item))
        self.auto_btn.setEnabled(id(m.item) not in self._orient_busy)

    def _tip(self, index: int) -> str:
        m = self.current
        part = m.part(index) if m else None
        if part is None:
            return ""
        sp = m.spool_of(index, self.store)
        color = hex_rgb(sp.rgb) if sp else hex_rgb(part.rgb)
        extra = f" ({sp.label})" if sp else tr(" (couleur du fichier)")
        return tr("Bloc {n} · {color}{extra} · {count} points", n=index + 1, color=color, extra=extra,
                  count=_n(part.stitch_count))

    # --- interactions ---------------------------------------------------------------------------------------------------
    def eventFilter(self, obj, e) -> bool:
        if obj is self.parts.viewport() and e.type() == QEvent.Type.Leave:
            self._set_hover(None)
        return super().eventFilter(obj, e)

    def _view_hovered(self, idx) -> None:
        self._set_hover(idx)

    def _set_hover(self, idx: int | None) -> None:
        if idx != self._hover_part:
            self._hover_part = idx
            self._render()

    def _view_clicked(self, idx) -> None:
        if idx is not None:
            self.select_part(idx)

    def _list_chosen(self, cur, _prev) -> None:
        if cur is not None:
            self.select_part(cur.data(ROLE_IDX))

    def select_part(self, index: int) -> None:
        m = self.current
        if m is None or m.error or m.part(index) is None:
            return
        m.selected = index
        for i in range(self.parts.count()):
            if self.parts.item(i).data(ROLE_IDX) == index and self.parts.currentRow() != i:
                self.parts.blockSignals(True)
                self.parts.setCurrentRow(i)
                self.parts.blockSignals(False)
        self._render()
        self._sync_picker()

    def _spool_chosen(self, sid) -> None:
        m = self.current
        if m is None or m.selected is None:
            return
        self.assign_spool(m.selected, sid)

    def assign_spool(self, index: int, spool_id: str | None) -> None:
        """Attribue (ou retire, avec None) la bobine d'une partie ; mémorisé pour le motif."""
        m = self.current
        if m is None or m.part(index) is None:
            return
        if spool_id:
            m.assign[index] = spool_id
        else:
            m.assign.pop(index, None)
        self._after_assign(m)

    def _after_assign(self, m: _Model) -> None:
        self._save_assignments(m)
        self._fill_parts()
        self._render()
        self._sync_picker()
        self._sync_labels()
        self.changed.emit()

    def auto_assign(self) -> int:
        """Bobine la plus proche pour chaque partie sans bobine ; retourne le nombre de parties attribuées."""
        m, store = self.current, self.store
        if m is None or m.error:
            return 0
        if len(store) == 0:
            self.rot_label.setText(tr("Votre collection est vide : ajoutez des bobines pour les attribuer."))
            return 0
        n = 0
        for p in m.parts:
            if store.get(m.assign.get(p.index)) is None:
                near = store.nearest(p.rgb, 1)
                if near:
                    m.assign[p.index] = near[0][0].id
                    n += 1
        self._after_assign(m)
        self.rot_label.setText(trn(n, "{n} partie attribuée automatiquement.", "{n} parties attribuées automatiquement.")
                               if n else tr("Toutes les parties ont déjà une bobine."))
        return n

    def rotate(self, delta: int, source: str = "manual", score: float | None = None) -> None:
        m = self.current
        if m is None or m.error:
            return
        self.set_rotation(m, m.q + delta, source, score)

    def set_rotation(self, m: _Model, q: int, source: str = "manual", score: float | None = None) -> None:
        m.q = normalize_turns(q)
        self._save_orientation(m, source, score)
        m.push()
        if m is self.current:
            self._render()
            self._sync_labels()
        self.changed.emit()

    def auto_orient(self) -> bool:
        """Suggestion d'orientation en tâche de fond (~1 s) ; appliquée à l'arrivée si elle est décidée."""
        m = self.current
        if m is None or m.error or id(m.item) in self._orient_busy:
            return False
        design, key, epoch = m.design, id(m.item), self._orient_epoch
        self._orient_busy.add(key)
        self._sync_labels()

        def job(_c):
            from core import orientation
            return orientation.suggest_orientation(design)

        def stale() -> bool:
            return epoch != self._orient_epoch

        def done(g) -> None:
            if stale():
                return                              # étape / motif quitté entre-temps : on ignore
            self._orient_busy.discard(key)
            self._orient_tasks.pop(key, None)
            model = self._models.get(key)
            if model is None:
                return
            if g.method == "none" and g.quarter_turns == 0:
                self._note(model, tr("Orientation automatique : {reason}.", reason=g.reason or tr("aucune suggestion")))
            elif g.quarter_turns == 0:
                self.set_rotation(model, 0, "auto", g.confidence)
                self._note(model, tr("Le motif semble déjà à l'endroit."))
            else:
                self.set_rotation(model, g.quarter_turns, "auto", g.confidence)
                self._note(model, tr("Orientation proposée : {deg}° (confiance {pct} %).",
                                     deg=90 * g.quarter_turns, pct=round(g.confidence * 100)))

        def failed(_msg: str) -> None:
            if stale():
                return
            self._orient_busy.discard(key)
            self._orient_tasks.pop(key, None)
            model = self._models.get(key)
            if model is not None:
                self._note(model, tr("Orientation automatique impossible."))

        task = self._ctx.runner.submit(job, key=f"orient-{key}", on_result=done, on_error=failed)
        if task is None:
            self._orient_busy.discard(key)
            return False
        self._orient_tasks[key] = task
        return True

    def _note(self, m: _Model, text: str) -> None:
        if m is self.current:
            self._sync_labels()
            self.rot_label.setText(self.rot_label.text() + "\n" + text)

    def go(self, step: int) -> None:
        j = self._index + step
        if j < 0:
            return
        self._stop_orient()                       # on quitte ce motif (ou l'étape) : analyse annulée
        if j >= len(self._items):
            self.step_done.emit()
            return
        self._index = j
        self._show()

    # --- mémorisation ------------------------------------------------------------------------------------------------------
    def _repo(self) -> SpoolMapRepo | None:
        db = getattr(self._ctx, "db", None)
        return SpoolMapRepo(db) if db is not None else None

    def _save_assignments(self, m: _Model) -> None:
        pid, repo = m.item.source.pattern_id, self._repo()
        if pid is None or repo is None:
            return
        try:
            repo.set_assignments(pid, dict(m.assign), replace_all=True)
        except Exception as exc:                          # noqa: BLE001 - la mémorisation ne doit pas bloquer l'envoi
            log.warning("Attributions non mémorisées (%s)", type(exc).__name__)

    def _save_orientation(self, m: _Model, source: str, score: float | None) -> None:
        pid = m.item.source.pattern_id
        if pid is None or getattr(self._ctx, "db", None) is None:
            return
        ids = [pid]
        try:                                              # toutes les tailles de la famille, comme l'aperçu
            unit = MotifRepo(self._ctx.db).unit_of(pid)
            ids = [s.card_id for s in FamilyRepo(self._ctx.db).sizes_of(unit)] or [pid]
        except Exception:  # noqa: BLE001 - base fermée / motif inconnu : carte seule
            pass
        if pid not in ids:
            ids.append(pid)
        OrientationService(self._ctx).save(ids, m.q, source, score)
