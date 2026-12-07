"""Chargement différé des vignettes de la grille : rendus demandés pour la zone visible + marge après un silence de
défilement, demandes hors zone abandonnées, placeholder puis fondu, cache sans fondu, zoom sans rafale."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtGui import QColor, QImage, QPixmap

from core.models import Motif
from core.preview.store import ThumbStore
from ui import anim, thumbs
from ui.state import CatalogueState, QueryResult
from ui.thumbs import ThumbLoader
from ui.widgets import grid as gridmod
from ui.widgets.grid import MotifGrid

N = 900


class FakeRunner:
    """Exécute les rendus à la demande (`flush`) dans le thread du test : on contrôle l'ordre et le moment."""

    def __init__(self) -> None:
        self.queue: list = []
        self.executed: list[tuple[int, int]] = []

    def submit(self, fn, key=None, on_result=None, on_error=None, **_kw):
        self.queue.append((fn, on_result))
        return object()

    def flush(self, n: int | None = None) -> int:
        done = 0
        while self.queue and (n is None or done < n):
            fn, on_result = self.queue.pop(0)
            on_result(fn(None))
            done += 1
        return done


def pixmap(side: int) -> QPixmap:
    img = QImage(side, side, QImage.Format.Format_RGBA8888)
    img.fill(QColor(30, 120, 200))
    return QPixmap.fromImage(img)


@pytest.fixture
def lz(qtbot, ctx, tmp_path, monkeypatch):
    runner = FakeRunner()
    disk = {"hit": False}

    def spy(db, store, motif, size):
        runner.executed.append((motif.id, size))
        thumbs._tls.from_disk = disk["hit"]
        img = QImage(size, size, QImage.Format.Format_RGBA8888)
        img.fill(QColor(200, 60, 60))
        return img

    monkeypatch.setattr(thumbs, "render_image", spy)
    fake_ctx = SimpleNamespace(runner=runner, db=None, cache_limit_bytes=lambda: 10 ** 7)
    loader = ThumbLoader(fake_ctx, store=ThumbStore(tmp_path / "thumbs"))
    state = CatalogueState(ctx)
    g = MotifGrid(state, loader)
    qtbot.addWidget(g)
    g.resize(1100, 700)
    g.show()
    rows = [Motif(id=i + 1, sha256=f"{i:064x}", title=f"Motif {i:04d}", format="jef") for i in range(N)]
    state.reset.emit(QueryResult(1, rows, N, {}))
    qtbot.waitUntil(lambda: g.motifs.rowCount() == N and g.verticalScrollBar().maximum() > 1000, timeout=5000)
    return SimpleNamespace(g=g, loader=loader, runner=runner, state=state, sb=g.verticalScrollBar(), disk=disk)


def settle(qtbot, lz, ms=500):
    qtbot.wait(ms)


def region_rows(lz):
    vis, ring = lz.g._region()
    return [r for r, _ in vis], [r for r, _ in ring]


def wanted_ids(lz) -> set[int]:
    return {k[0] for k in lz.loader._wanted} | {k[0] for k in lz.loader._inflight}


def test_initial_page_requests_the_visible_items_together(qtbot, lz):
    qtbot.waitUntil(lambda: lz.loader.started == thumbs.MAX_INFLIGHT, timeout=3000)           # file à priorité : MAX_INFLIGHT en vol, le reste attend
    qtbot.wait(300)                                            # mise en page stable (la fenêtre vient d'être affichée)
    loader = lz.loader
    lz.runner.queue.clear()
    loader._inflight.clear()
    loader._wanted.clear()
    lz.g._settled()                                            # zone visible demandée en bloc
    vis, ring = region_rows(lz)
    allowed = {lz.g.motifs.rows[r].id for r in vis + ring}
    assert len(vis) >= 8 and wanted_ids(lz) <= allowed
    assert {lz.g.motifs.rows[r].id for r in vis} <= wanted_ids(lz)         # toute la zone visible est demandée
    for _ in range(40):
        if not lz.runner.flush():
            qtbot.wait(20)
            if not lz.runner.queue and not loader.pending:
                break
    size = lz.g.delegate.request_bucket(1.0)
    assert all(loader.peek(lz.g.motifs.rows[r].id, size)[0] for r in vis)


def test_requests_start_with_the_center_of_the_visible_area(qtbot, lz):
    qtbot.waitUntil(lambda: lz.loader.started == thumbs.MAX_INFLIGHT, timeout=3000)
    qtbot.wait(200)                                            # mise en page stable
    loader = lz.loader
    lz.runner.queue.clear()
    loader._inflight.clear()
    loader._wanted.clear()
    loader.started = 0
    lz.g._settled()                                            # nouvelle demande de la zone visible
    vis, _ring = lz.g._region()
    dist = {lz.g.motifs.rows[r].id: d for r, d in vis}
    third = sorted(dist.values())[thumbs.MAX_INFLIGHT - 1]
    assert loader.started == thumbs.MAX_INFLIGHT and all(dist[k[0]] <= third + 1e-6 for k in loader._inflight)


def test_fast_scroll_top_to_bottom_requests_few_renders(qtbot, lz):
    qtbot.waitUntil(lambda: lz.loader.started == thumbs.MAX_INFLIGHT, timeout=3000)
    qtbot.wait(300)
    lz.runner.flush()
    qtbot.wait(300)
    lz.runner.flush()
    base = lz.loader.started
    sb, steps = lz.sb, 120
    for k in range(steps + 1):                                 # ~0,6 s : défilement très rapide
        sb.setValue(sb.maximum() * k // steps)
        qtbot.wait(5)
    assert lz.loader.started == base                            # aucun rendu pour les lignes traversées
    assert lz.loader.pending == 0
    qtbot.wait(gridmod.SETTLE_MS + 150)
    lz.runner.flush()
    qtbot.wait(gridmod.PREFETCH_MS + 150)
    for _ in range(20):
        if not lz.runner.flush():
            break
    launched = lz.loader.started - base
    vis, ring = region_rows(lz)
    # visible + une marge d'un écran ; l'ancienne méthode en lançait plus de 300 pour ce même défilement
    assert 0 < launched <= len(vis) + len(ring) and launched < 100
    done_rows = {lz.g.motifs.row_of(i) for i, _s in lz.runner.executed[-launched:]}
    assert done_rows <= set(vis + ring) and min(done_rows) > N - 200


def test_pending_requests_leaving_the_zone_are_abandoned(qtbot, lz):
    qtbot.waitUntil(lambda: lz.loader.started == thumbs.MAX_INFLIGHT, timeout=3000)
    qtbot.wait(300)                                            # marge préchargée : beaucoup en file (rien ne rend)
    assert lz.loader.pending >= 10
    queued_before, cancelled_before = lz.loader.pending, lz.loader.cancelled
    lz.sb.setValue(lz.sb.maximum() // 2)                       # saut après une pause : « lent », la file est élaguée à l'arrêt
    qtbot.wait(gridmod.SETTLE_MS + 100)
    assert lz.loader.cancelled >= cancelled_before + queued_before
    vis, ring = region_rows(lz)
    allowed = {lz.g.motifs.rows[r].id for r in vis + ring}
    assert lz.loader.pending > 0 and {k[0] for k in lz.loader._wanted} <= allowed
    qtbot.wait(gridmod.PREFETCH_MS + 100)                       # puis la zone voisine, toujours dans la marge
    assert {k[0] for k in lz.loader._wanted} <= allowed


def test_slow_scroll_loads_without_waiting_for_a_stop(qtbot, lz):
    qtbot.waitUntil(lambda: lz.loader.started == thumbs.MAX_INFLIGHT, timeout=3000)
    qtbot.wait(300)
    lz.runner.flush()
    qtbot.wait(100)
    lz.runner.flush()
    t = [100.0]
    lz.g.clock = lambda: t[0]
    lz.g._last_load = t[0] - 5
    base = lz.loader.started
    for _ in range(40):                                        # 60 px toutes les 100 ms = 600 px/s : lent, 2 400 px au total
        t[0] += 0.1
        lz.sb.setValue(lz.sb.value() + 60)
        lz.runner.flush()
    assert lz.loader.started > base                             # a chargé en défilant, sans attendre l'arrêt


def test_placeholder_is_stable_then_fades_in(qtbot, lz, monkeypatch):
    monkeypatch.setattr(anim, "_enabled", True)
    g, d = lz.g, lz.g.delegate
    qtbot.waitUntil(lambda: lz.loader.started == thumbs.MAX_INFLIGHT, timeout=3000)
    first = g.motifs.rows[0]
    g.viewport().grab()
    assert first.id in d.placeholders                          # placeholder : papier + forme discrète
    img = g.viewport().grab().toImage()
    cell = g.visualRect(g.motifs.index(0))
    c = d.paper_rect(cell).center()
    px = img.pixelColor(c.x(), c.y())
    assert abs(px.red() - 0xf6) < 40 and abs(px.blue() - 0xf4) < 40 and px.red() > 150    # clair, pas de vignette
    seen = []
    lz.loader.arrived.connect(lambda mid, fresh: seen.append((mid, fresh)))
    lz.runner.flush(1)                                         # le plus central arrive (rendu frais)
    mid, fresh = seen[0]
    assert fresh and d.fade.get(mid) is not None and 0.0 <= d.fade[mid] < 1.0 and mid not in d.placeholders
    g.viewport().grab()                                        # dessin pendant le fondu : sans erreur
    qtbot.waitUntil(lambda: mid not in d.fade, timeout=1500)   # ~120 ms, puis plus d'état de fondu
    size = d.request_bucket(1.0)
    assert lz.loader.peek(mid, size)[1] is not None


def test_cached_thumbnails_appear_without_fade(qtbot, lz, monkeypatch):
    monkeypatch.setattr(anim, "_enabled", True)
    g, d, loader = lz.g, lz.g.delegate, lz.loader
    size = d.request_bucket(1.0)
    vis, _ = region_rows(lz)
    for r in vis:                                              # cache mémoire : prêt avant le premier dessin
        loader._cache[(g.motifs.rows[r].id, size)] = pixmap(size)
    loader._wanted.clear()
    g.viewport().update()
    g.viewport().grab()
    assert not d.placeholders and not d.fade                   # affichage immédiat, jamais de placeholder
    # cache disque : arrive en différé mais sans fondu (`fresh` faux)
    lz.disk["hit"] = True
    other = g.motifs.rows[len(vis) + 5]
    d.placeholders.add(other.id)
    loader.request(other, size, 0.0)
    lz.runner.flush()
    assert other.id not in d.fade and other.id not in d.placeholders


def test_without_animations_the_thumbnail_appears_immediately(qtbot, lz):
    d = lz.g.delegate
    qtbot.waitUntil(lambda: lz.loader.started == thumbs.MAX_INFLIGHT, timeout=3000)
    lz.g.viewport().grab()
    lz.runner.flush(1)
    assert not d.fade                                          # animations coupées (offscreen / réduire les animations)


def test_zoom_burst_does_not_trigger_a_render_burst(qtbot, lz):
    g, d, loader, state = lz.g, lz.g.delegate, lz.loader, lz.state
    qtbot.waitUntil(lambda: lz.loader.started == thumbs.MAX_INFLIGHT, timeout=3000)
    old = d.request_bucket(1.0)
    for m in g.motifs.rows[:300]:                              # vignettes déjà là, à la taille actuelle
        loader._cache[(m.id, old)] = pixmap(old)
    loader._wanted.clear()
    base = loader.started
    for z in range(160, 300, 10):                              # pincement : une salve de changements de taille
        state.set_zoom(z)
        qtbot.wait(4)
    assert d.request_bucket(1.0) > old
    assert loader.started == base and loader.pending == 0      # aucun rendu pendant le zoom
    vis_now, _ = region_rows(lz)
    first = g.motifs.rows[vis_now[0]].id
    assert loader.best(first, d.request_bucket(1.0)) is not None   # en attendant : taille voisine, mise à l'échelle
    d.placeholders.clear()
    g.viewport().grab()
    assert not d.placeholders                                  # jamais de retour au placeholder pendant le zoom
    qtbot.wait(gridmod.SETTLE_MS + 150)
    assert 0 < len(loader._wanted) + (loader.started - base) <= len(vis_now) + len(region_rows(lz)[1]) + 3


def test_best_picks_the_closest_size_in_memory(qapp, tmp_path):
    loader = ThumbLoader(SimpleNamespace(runner=None, db=None, cache_limit_bytes=lambda: 1),
                         store=ThumbStore(tmp_path / "t"))
    assert loader.best(1, 256) is None
    loader._cache[(1, 128)] = pixmap(128)
    loader._cache[(1, 512)] = pixmap(512)
    assert loader.best(1, 192).width() == 128               # 192 plus proche de 128 que de 512
    assert loader.best(1, 384).width() == 512
    assert loader.best(1).width() == 512                    # sans taille : la plus grande
    loader._cache[(1, 256)] = pixmap(256)
    assert loader.best(1, 256).width() == 256


def test_loader_priority_queue_and_cancel(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(thumbs, "render_image", lambda db, store, motif, size: None)
    runner = FakeRunner()
    loader = ThumbLoader(SimpleNamespace(runner=runner, db=None, cache_limit_bytes=lambda: 1),
                         store=ThumbStore(tmp_path / "t"))
    ms = [Motif(id=i, sha256=f"{i:064x}", title="m", format="jef") for i in range(1, 12)]
    for m in ms[:thumbs.MAX_INFLIGHT]:                         # remplit les places « en vol »
        loader.request(m, 128, 0.0)
    ms = ms[thumbs.MAX_INFLIGHT - 3:]                          # ms[3..5] : les 3 suivantes, hors des places en vol
    for m, prio in ((ms[3], 50.0), (ms[4], 5.0), (ms[5], 20.0)):
        loader.request(m, 128, prio)
    loader.request(ms[3], 128, 1.0)                            # priorité améliorée d'une demande existante
    loader.request(ms[3], 128, 99.0)                           # jamais dégradée
    assert loader.pending == 3 and loader.started == thumbs.MAX_INFLIGHT
    assert loader.retain({(ms[3].id, 128), (ms[4].id, 128)}) == 1 and loader.pending == 2
    runner.flush(1)                                            # une place se libère : la demande la plus urgente part
    assert loader.started == thumbs.MAX_INFLIGHT + 1 and (ms[3].id, 128) in loader._inflight
    assert loader.cancel_pending() == 1 and loader.pending == 0 and loader.cancelled == 2


def test_hidden_grid_requests_nothing_until_shown_again(qtbot, lz):
    qtbot.waitUntil(lambda: lz.loader.started == thumbs.MAX_INFLIGHT, timeout=3000)
    lz.g.hide()
    lz.runner.queue.clear()
    lz.loader._inflight.clear()
    lz.loader._wanted.clear()
    base = lz.loader.started
    lz.state.set_zoom(220)
    lz.sb.setValue(lz.sb.maximum() // 3)
    qtbot.wait(gridmod.SETTLE_MS + gridmod.PREFETCH_MS + 150)
    assert lz.loader.started == base and lz.loader.pending == 0          # page masquée (vue Dossiers) : rien à rendre
    lz.g.show()
    qtbot.waitUntil(lambda: lz.loader.started > base, timeout=2000)


def test_threads_are_light_flags_yellow_and_white_only():
    assert thumbs.threads_are_light([0xFFE000, 0xFFFFFF]) and thumbs.threads_are_light([0xF5F5DC])
    assert not thumbs.threads_are_light([0x1B2A49, 0x8B0000, 0xFFE000]) and not thumbs.threads_are_light([])


def test_loader_exposes_light_only_once_loaded(qapp, ctx):
    loader = ThumbLoader(ctx)
    assert not loader.is_light(7)                                     # pas encore chargée : papier normal
    img = QImage(4, 4, QImage.Format.Format_RGBA8888)
    loader._done((7, 256), (img, True, True))
    loader._done((8, 256), (img, True, False))
    assert loader.is_light(7) and not loader.is_light(8)


def test_slow_scroll_keeps_the_pending_queue(qtbot, lz):
    qtbot.waitUntil(lambda: lz.loader.started == thumbs.MAX_INFLIGHT, timeout=3000)
    qtbot.wait(300)
    assert lz.loader.pending >= 10
    lz.g._speed, lz.g._last_t = 0.0, lz.g.clock()
    before = lz.loader.cancelled
    lz.g._scrolled(lz.sb.value())                              # tick lent : rien n'est abandonné
    assert lz.loader.cancelled == before
    lz.g._speed = gridmod.SLOW_PX_S * 10
    lz.g._last_t = lz.g.clock()
    lz.g._scrolled(lz.sb.value() + 5000)                       # rapide : file vidée
    assert lz.loader.pending == 0


def test_render_error_is_retried_once_then_cached_as_unavailable(qapp, tmp_path):
    runner = FakeRunner()
    errs = []
    runner.submit = lambda fn, key=None, on_result=None, on_error=None, **_k: errs.append(on_error)
    loader = ThumbLoader(SimpleNamespace(runner=runner, db=None, cache_limit_bytes=lambda: 1),
                         store=ThumbStore(tmp_path / "t"))
    m = Motif(id=1, sha256="0" * 64, title="m", format="jef")
    loader.request(m, 128)
    errs.pop()("boom")
    assert loader.peek(1, 128)[0] is False and not loader.is_wanted(1, 128)   # pas de None mis en cache
    loader.request(m, 128)                                     # redemandable
    assert loader.is_wanted(1, 128)
    errs.pop()("boom")
    assert loader.peek(1, 128) == (True, None)                 # 2e échec : « indisponible »
