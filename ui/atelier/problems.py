"""Problèmes de la page (fil accumulé, objet hors du cadre) : liste, correction en un clic et bouton de la barre d'état."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QMenu, QToolButton

from core.atelier import scale
from core.atelier.digitize import LetteringSource, PathSource, VectorSource
from core.atelier.digitize.params import KIND_PARAMS, default_of
from core.atelier.document import cached_pileup
from core.i18n import tr
from ui import style
from ui.atelier.sections import kind_of
from ui.theme import icons, tokens as tk

PILE_FACTOR = 1.25              # « Résoudre » espace les points de 25 %


@dataclass
class Problem:
    obj: object
    text: str
    tip: str
    resolve: Callable[[], None] | None = None


def _name(o) -> str:
    return o.name or tr("Objet")


def _spacing(o):
    """(paramètre « espacement » du type de point, valeur actuelle) si l'objet est une source vectorielle réglable."""
    if not isinstance(o.source, (VectorSource, LetteringSource, PathSource)):
        return None
    p = next((p for p in KIND_PARAMS.get(kind_of(o), []) if p.token == "s"), None)
    return (p, o.source.params.stitch.get("s", default_of(o.source.params, p))) if p else None


def _widen(page, o, p, cur: float) -> None:
    """Même chemin que le réglage de point du panneau : copies recalculées en arrière-plan, une entrée d'historique."""
    new = min(cur * PILE_FACTOR, p.hi)
    opts = {**page.stitch_opts(), "strict": True}

    def work(copies: list) -> list:
        errs = []
        for c in copies:
            try:
                c.source.params.stitch["s"] = new
                scale.restitch(c, opts)
                errs.append(None)
            except Exception as exc:  # noqa: BLE001 - l'objet garde ses points et ses réglages
                errs.append(str(exc))
        return errs
    page.recompute(tr("Réglage de point"), [o], work)


def _into_hoop(page, o) -> None:
    page.select([o])
    w, h = page.doc.hoop_mm
    r = page.view.objects_rect([o])
    if r.width() <= w * 10 and r.height() <= h * 10:
        page.center_selection()
    else:
        page.fit_selection_to_frame()


def collect(page) -> list[Problem]:
    doc = page.doc
    out: list[Problem] = []
    for o in (doc.page.objects if doc is not None else []):
        if not o.visible:
            continue
        area = cached_pileup(o)
        if area > 0:
            sp = _spacing(o)
            ok = not o.locked and sp is not None and min(sp[1] * PILE_FACTOR, sp[0].hi) > sp[1] + 1e-9
            out.append(Problem(o, tr("Fil accumulé sur {a} mm² : {n}", a=f"{area:.2f}", n=_name(o)),
                               tr("Le fil s'accumule : points trop denses ou qui se chevauchent. Augmentez l'espacement dans Point ou réduisez les chevauchements."),
                               (lambda o=o, sp=sp: _widen(page, o, *sp)) if ok else None))
        it = page.view.item_for(o)
        if it is not None and it.out:
            out.append(Problem(o, tr("Hors du cadre : {n}", n=_name(o)),
                               tr("L'objet dépasse du cadre et ne pourra pas être brodé. Déplacez-le dans le cadre ou réduisez-le."),
                               None if o.locked else (lambda o=o: _into_hoop(page, o))))
    return out


class ProblemsButton(QToolButton):
    """Icône colorée selon le pire niveau + nombre ; clic : liste, sélection de l'objet, correction."""

    def __init__(self, page) -> None:
        super().__init__()
        self.page = page
        self.t = tk.for_palette(self.palette())
        self.count = 0
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setAutoRaise(True)
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.menu_ = QMenu(self)
        self.menu_.setToolTipsVisible(True)
        self.menu_.aboutToShow.connect(self._fill)
        self.setMenu(self.menu_)
        style.name(self, tr("Problèmes"))
        self.refresh()

    def set_tokens(self, t: tk.Tokens) -> None:
        self.t = t
        self.refresh()

    def refresh(self) -> None:
        n = self.count = len(collect(self.page))
        self.setIcon(QIcon(icons.pixmap("warning" if n else "check", self.t.warning if n else self.t.success, 16)))
        self.setText(str(n))
        self.setToolTip(tr("{n} problème(s) à corriger", n=n) if n else tr("Aucun problème"))

    def _fill(self) -> None:
        self.menu_.clear()
        probs = collect(self.page)
        if not probs:
            self.menu_.addAction(tr("Aucun problème")).setEnabled(False)
        for pb in probs:
            a = self.menu_.addAction(pb.text)
            a.setToolTip(pb.tip)
            a.triggered.connect(lambda _c=False, o=pb.obj: self.page.select([o]))
            if pb.resolve:
                r = self.menu_.addAction("    " + tr("Résoudre"))
                r.setToolTip(pb.tip)
                r.triggered.connect(lambda _c=False, f=pb.resolve: f())
