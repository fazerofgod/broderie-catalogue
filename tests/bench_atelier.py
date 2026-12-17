"""Banc de mesure manuel de l'Atelier (non collecté par pytest) :
    QT_QPA_PLATFORM=offscreen python tests/bench_atelier.py
Document synthétique : 20 objets, ~100 000 points ; médiane de plusieurs essais par scénario."""
import math
import os
import statistics
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pyembroidery as pe
from pyembroidery import EmbPattern, EmbThread
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from core.atelier.document import StitchObject, new_doc, thread_pileup
from ui.atelier.page import AtelierPage

N_OBJ, N_STITCH, RUNS = 20, 5000, 7


def make_obj(i: int, n: int = N_STITCH) -> StitchObject:
    pat = EmbPattern()
    t = EmbThread()
    t.color = 0x2030C0 + i * 0x0A0A05
    pat.threadlist.append(t)
    r = 30 + (i % 5) * 8
    for k in range(n):                                  # spirale serrée : beaucoup de recouvrement (cumul de fil)
        a = k * 0.35
        rr = r * (0.2 + 0.8 * (k / n))
        pat.stitches.append([rr * math.cos(a) * 10 / 3, rr * math.sin(a) * 10 / 3, pe.STITCH])
    pat.stitches.append([0, 0, pe.END])
    return StitchObject(pat, f"obj{i}", dx=(i % 5 - 2) * 300.0, dy=(i // 5 - 2) * 300.0)


def settle(page, app) -> None:
    getattr(page, "flush", lambda: None)()              # rafraîchissements regroupés (si la page en a)
    app.processEvents()


def med(fn, runs: int = RUNS) -> float:
    ts = []
    for _ in range(runs):
        t0 = time.perf_counter()
        fn()
        ts.append((time.perf_counter() - t0) * 1000)
    return statistics.median(ts)


def main() -> None:
    app = QApplication.instance() or QApplication([])
    page = AtelierPage()
    page.resize(1100, 700)
    page.show()
    doc = new_doc("bench")
    doc.page.objects = [make_obj(i) for i in range(N_OBJ)]
    page.docs.clear()
    page._add(doc)
    page.tabs.setCurrentIndex(0)
    page._reload()
    settle(page, app)
    objs, view = doc.page.objects, page.view
    total = sum(o.pattern.count_stitches() for o in objs)
    cnt = [0]

    def one_select():
        cnt[0] += 1
        page.select([objs[cnt[0] % N_OBJ]])
        settle(page, app)

    def rubber():
        for it in view.stitch_items():
            it.setSelected(False)
        settle(page, app)
        view._gesture = True                            # bouton gauche enfoncé : la page regroupe les mises à jour de sélection
        for it in view.stitch_items()[:10]:             # un mouvement de souris : un objet de plus dans le rectangle
            it.setSelected(True)
            app.processEvents()
        view._gesture = False
        settle(page, app)

    def move():
        page.select([doc.page.objects[3]])
        settle(page, app)
        it = view.item_for(doc.page.objects[3])
        it.setPos(40, 25)
        ev = QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(10, 10), QPointF(10, 10), Qt.MouseButton.LeftButton,
                         Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
        t0 = time.perf_counter()
        view.mouseReleaseEvent(ev)
        settle(page, app)
        return (time.perf_counter() - t0) * 1000

    def timed_move():
        return move()

    def undo():
        t0 = time.perf_counter()
        page.undo()
        settle(page, app)
        return (time.perf_counter() - t0) * 1000

    mv, un = [], []
    for _ in range(RUNS):
        mv.append(timed_move())
        un.append(undo())
    big = max(doc.page.objects, key=lambda o: o.pattern.count_stitches())
    rows = [("selection (1 changement)", med(one_select)),
            ("rectangle (10 changements)", med(rubber)),
            ("deplacement valide", statistics.median(mv)),
            ("annuler", statistics.median(un)),
            ("thread_pileup (plus gros objet)", med(lambda: thread_pileup(big))),
            ("grab viewport complet", med(lambda: view.viewport().grab()))]
    print(f"{N_OBJ} objets, {total} points, {RUNS} essais (mediane, ms)")
    for name, v in rows:
        print(f"{name:<36}{v:10.1f}")


if __name__ == "__main__":
    main()
