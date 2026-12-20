"""Vignettes : rendu/lecture du cache ThumbStore hors thread UI, cache mémoire de QPixmap."""
from __future__ import annotations

import math
import os
import threading
from collections import OrderedDict

from PySide6.QtCore import QObject, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QImageReader, QPixmap, QTransform

from core.formats.reader import read_design
from core.hashing import sha256_file
from core.models import Motif
from core.preview.renderer import render_design
from core.preview.sizes import THUMB_SIZES, bucket
from core.preview.store import ThumbStore
from core.repos import MotifRepo
from ui import style

MAX_INFLIGHT = 4
MAX_CACHE = 700
MAX_EXTERNAL = 400                 # vignettes du mode Explore gardées en mémoire
MAX_ROTATED = 800                  # vignettes tournées gardées en mémoire (clé : id, pixmap source, quarts)
LIGHT_THREADS = 0.7               # luminance relative moyenne des fils au-delà de laquelle le papier est foncé
_tls = threading.local()          # le thread de rendu signale « vignette lue dans le cache disque » au loader


def threads_are_light(colors: list[int]) -> bool:
    """Fils majoritairement clairs (jaune, blanc) : presque invisibles sur le papier clair des tuiles."""
    if not colors:
        return False
    return sum(style.relative_luminance(QColor.fromRgb(c)) for c in colors) / len(colors) > LIGHT_THREADS


def _pil_to_qimage(img) -> QImage:
    rgba = img.convert("RGBA")
    return QImage(rgba.tobytes(), rgba.width, rgba.height, rgba.width * 4,
                  QImage.Format.Format_RGBA8888).copy()


def companion_image(path: str, size: int) -> QImage | None:
    """Image compagnon réduite à `size` px au plus grand côté (lecture seule) ; None si illisible."""
    rd = QImageReader(path)
    rd.setAutoTransform(True)
    dims = rd.size()
    if not dims.isValid():
        return None
    if max(dims.width(), dims.height()) > size:
        rd.setScaledSize(dims.scaled(QSize(size, size), Qt.AspectRatioMode.KeepAspectRatio))
    img = rd.read()
    return None if img.isNull() else img


def render_image_ex(db, store: ThumbStore, motif: Motif, size: int,
                    _retry: bool = True) -> tuple[QImage | None, bool]:
    """Bloquant (thread de travail) : (image, mise_en_cache). Le cache disque n'est alimenté que si
    le contenu lu correspond encore à l'empreinte du motif ; sinon l'image est rendue (affichée)
    mais jamais mise en cache."""
    if store is None:
        return None, False
    repo = MotifRepo(db)
    _tls.light = False
    alternate = motif.preview_id is not None or motif.preview_image is not None
    if alternate and not any(c.manual for c in repo.colors(motif.id)):     # couleurs corrigées : le motif lui-même
        if motif.preview_image is not None:
            img = companion_image(motif.preview_image, size)
            if img is not None:
                _tls.from_disk = True
                return img, True
        if motif.preview_id is not None:
            alt = repo.get(motif.preview_id)
            if alt is not None and alt.previewable and any(not p.missing for p in alt.paths):
                res = render_image_ex(db, store, alt, size, _retry)
                if res[0] is not None:
                    return res
    if not motif.previewable:
        return None, False
    colors = [c.rgb for c in repo.colors(motif.id)]
    _tls.light = threads_are_light(colors)
    sources = [p.abs_path for p in motif.paths if not p.missing and os.path.isfile(p.abs_path)]
    hit = store.get(motif.sha256, colors, size)
    _tls.from_disk = hit is not None or getattr(_tls, "from_disk", False)
    if hit is None and sources:
        try:
            st0 = os.stat(sources[0])
            current = sha256_file(sources[0])
        except OSError:
            return None, False
        design = read_design(sources[0])
        try:        # un seul hachage : la modification pendant la lecture se détecte par mtime/taille
            st1 = os.stat(sources[0])
            stable = (st0.st_mtime_ns, st0.st_size) == (st1.st_mtime_ns, st1.st_size)
        except OSError:
            stable = False
        if current != motif.sha256 or not stable:      # fichier modifié depuis l'indexation
            if not design.ok:
                return None, False
            img = render_design(design, colors, size)
            return (None if img is None else _pil_to_qimage(img)), False
        if not design.ok:
            return None, False
        pil = render_design(design, colors, size)
        if pil is None:
            return None, True
        hit = store.put(motif.sha256, colors, size, pil)
    if hit is None:
        return None, True
    img = QImage(str(hit))
    if img.isNull() and _retry:           # cache vidé / fichier supprimé pendant la lecture : on reconstruit
        return render_image_ex(db, store, motif, size, _retry=False)
    return (None if img.isNull() else img), True


def render_image(db, store: ThumbStore, motif: Motif, size: int) -> QImage | None:
    return render_image_ex(db, store, motif, size)[0]


class ThumbLoader(QObject):
    """Demande asynchrone de vignettes ; `loaded` est émis (thread UI) à chaque vignette prête.

    File à priorité : `request(..., priority)` (plus petit = plus urgent ; sans priorité, la plus récente
    d'abord). `cancel_pending` / `retain` abandonnent les demandes pas encore parties (zone quittée par un
    défilement) ; seuls les rendus déjà lancés (MAX_INFLIGHT) vont à leur terme et alimentent le cache."""
    loaded = Signal(int)
    arrived = Signal(int, bool)          # (id de motif, « rendue maintenant » : False si lue du cache disque)

    def __init__(self, ctx, store: ThumbStore | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.store = store or ThumbStore(max_bytes=ctx.cache_limit_bytes())
        ctx.thumb_store = self.store
        ctx.thumb_loader = self                     # la fiche Explorer relit l'image déjà chargée pour la grille (`external`)
        self._cache: OrderedDict[tuple[int, int], QPixmap | None] = OrderedDict()   # None : indisponible
        self._wanted: dict[tuple[int, int], tuple[float, Motif]] = {}              # clé -> (priorité, motif)
        self._rotated: OrderedDict[tuple[int, int, int], QPixmap] = OrderedDict()
        self._external: OrderedDict[int, QPixmap] = OrderedDict()   # mode Explore : vignettes posées (ids < 0), sans rendu
        self._light: dict[int, bool] = {}          # id de motif -> fils clairs (connu une fois la vignette rendue)
        self._inflight: set[tuple[int, int]] = set()
        self._fails: dict[tuple[int, int], int] = {}                               # échecs de rendu par clé
        self._seq = 0
        self.rendered = 0            # rendus terminés (tests)
        self.started = 0             # rendus lancés (mesure du lazy load)
        self.cancelled = 0           # demandes abandonnées avant leur départ
        self._gen = 0                # change à chaque bibliothèque / vidage : rendus périmés ignorés
        for name in ("library_changed", "thumbs_reset"):
            sig = getattr(ctx, name, None)
            if sig is not None:
                sig.connect(self.reset)

    def reset(self, *_a) -> None:
        """Nouvelle bibliothèque ou cache vidé : oublie caches mémoire et demandes, suit le
        ThumbStore du contexte, puis prévient les vues pour qu'elles redemandent leurs vignettes."""
        self._gen += 1
        self._cache.clear()
        self._light.clear()
        self._rotated.clear()
        self._wanted.clear()
        self._inflight.clear()
        self._fails.clear()
        store = getattr(self._ctx, "thumb_store", None)
        if store is not None:
            self.store = store
        self.loaded.emit(-1)

    def maintain(self) -> None:
        """Hors thread UI : purge les vignettes de motifs inexistants, applique la limite (LRU)."""
        store, ctx, db = self.store, self._ctx, self._ctx.db    # base et cache de la MÊME bibliothèque

        def job(_c):
            n, _ = store.purge_unknown(ctx.known_shas(db))
            store.evict()
            return n

        ctx.runner.submit(job)

    def bucket_for(self, tile_px: int, dpr: float) -> int:
        return bucket(round(tile_px * dpr))

    def is_light(self, motif_id: int) -> bool:
        """Fils clairs ? Faux tant que la vignette n'est pas chargée (papier normal)."""
        return self._light.get(motif_id, False)

    def set_external(self, motif_id: int, pm: QPixmap) -> None:
        """Vignette fournie de l'extérieur (résultat du mode Explore, id négatif) : prioritaire, toutes tailles."""
        self._external[motif_id] = pm
        self._external.move_to_end(motif_id)
        while len(self._external) > MAX_EXTERNAL:
            self._external.popitem(last=False)
        self.loaded.emit(motif_id)

    def external(self, motif_id: int) -> QPixmap | None:
        """Vignette Explorer déjà en mémoire (id < 0), sans déclencher de chargement ; None si absente."""
        return self._external.get(motif_id)

    def drop_external(self, motif_id: int) -> None:
        """Vignette Explorer à recharger (URL d'image changée ou apparue) : l'ancienne n'est plus servie."""
        if self._external.pop(motif_id, None) is not None:
            self.loaded.emit(motif_id)

    def peek(self, motif_id: int, size: int):
        """(trouvé, pixmap|None) sans déclencher de chargement."""
        if motif_id in self._external:
            return True, self._external[motif_id]
        key = (motif_id, size)
        if key in self._cache:
            self._cache.move_to_end(key)
            return True, self._cache[key]
        return False, None

    def rotated(self, motif_id: int, pm: QPixmap, quarter_turns: int) -> QPixmap:
        """`pm` pivoté de `quarter_turns` quarts de tour horaires, à l'affichage seulement (le cache disque et
        le pixmap source restent à l'endroit). Mémorisé : un pixmap n'est pas re-tourné à chaque peinture."""
        qt = quarter_turns % 4
        if qt == 0 or pm.isNull():
            return pm
        key = (motif_id, pm.cacheKey(), qt)
        out = self._rotated.get(key)
        if out is None:
            out = pm.transformed(QTransform().rotate(90 * qt), Qt.TransformationMode.SmoothTransformation)
            out.setDevicePixelRatio(pm.devicePixelRatio())
            self._rotated[key] = out
            while len(self._rotated) > MAX_ROTATED:
                self._rotated.popitem(last=False)
        else:
            self._rotated.move_to_end(key)
        return out

    def best(self, motif_id: int, size: int | None = None) -> QPixmap | None:
        """Meilleure vignette déjà en mémoire : celle dont la taille est la plus proche de `size` (la plus
        grande sans `size`), à mettre à l'échelle en attendant le bon rendu (zoom sans clignotement)."""
        if motif_id in self._external:
            return self._external[motif_id]
        have = [s for s in THUMB_SIZES if self._cache.get((motif_id, s)) is not None]
        if not have:
            return None
        if size is None:
            return self._cache[(motif_id, have[-1])]
        pick = min(have, key=lambda s: (abs(math.log(s / size)), -s))    # égalité : la plus grande reste nette
        return self._cache[(motif_id, pick)]

    def request(self, motif: Motif, size: int, priority: float | None = None) -> None:
        key = (motif.id, size)
        if motif.id < 0:                 # résultat du mode Explore : jamais rendu depuis la base
            return
        if key in self._cache or key in self._inflight:
            return
        self._seq += 1
        prio = -float(self._seq) if priority is None else float(priority)    # sans priorité : le plus récent
        old = self._wanted.get(key)
        if old is not None and old[0] <= prio:
            return
        self._wanted[key] = (prio, motif)
        self._pump()

    @property
    def pending(self) -> int:
        """Demandes en attente de départ."""
        return len(self._wanted)

    def is_wanted(self, motif_id: int, size: int) -> bool:
        return (motif_id, size) in self._wanted or (motif_id, size) in self._inflight

    def cancel_pending(self) -> int:
        """Abandonne toutes les demandes pas encore parties (défilement rapide) ; renvoie leur nombre."""
        n = len(self._wanted)
        self.cancelled += n
        self._wanted.clear()
        return n

    def retain(self, keys: set[tuple[int, int]]) -> int:
        """N'abandonne que les demandes en attente qui ne sont plus dans `keys` (id, taille)."""
        gone = [k for k in self._wanted if k not in keys]
        for k in gone:
            del self._wanted[k]
        self.cancelled += len(gone)
        return len(gone)

    def prune(self, keep_ids: set[int]) -> None:
        for key in [k for k in self._wanted if k[0] not in keep_ids]:
            del self._wanted[key]
            self.cancelled += 1

    def _pump(self) -> None:
        while self._wanted and len(self._inflight) < MAX_INFLIGHT:
            key = min(self._wanted, key=lambda k: self._wanted[k][0])
            _prio, motif = self._wanted.pop(key)
            self._inflight.add(key)
            self.started += 1
            db, store, gen = self._ctx.db, self.store, self._gen

            def job(ctx, m=motif, s=key[1], d=db):
                _tls.from_disk, _tls.light = False, False
                try:
                    img = render_image(d, store, m, s)
                    return img, not _tls.from_disk, _tls.light
                finally:
                    if d is not self._ctx.db:       # base abandonnée (changement de bibliothèque) : pas de fuite
                        d.close_thread()

            self._ctx.runner.submit(
                job,
                on_result=lambda res, k=key, g=gen: self._done(k, res, g),
                on_error=lambda _m, k=key, g=gen: self._failed(k, g))

    def _failed(self, key: tuple[int, int], gen: int) -> None:
        """Erreur de rendu : un 2e échec seulement fixe « indisponible » ; le 1er laisse la vignette redemandable."""
        if gen != self._gen:
            self._pump()
            return
        self._fails[key] = n = self._fails.get(key, 0) + 1
        if n >= 2:
            self._done(key, None, gen)
            return
        self._inflight.discard(key)
        self._pump()

    def _done(self, key: tuple[int, int], result, gen: int | None = None) -> None:
        if gen is not None and gen != self._gen:
            self._pump()                      # rendu d'une autre bibliothèque : jeté
            return
        img, fresh, *rest = result if isinstance(result, tuple) else (result, True)
        self._light[key[0]] = bool(rest and rest[0])
        self._inflight.discard(key)
        self._cache[key] = QPixmap.fromImage(img) if img is not None else None
        while len(self._cache) > MAX_CACHE:
            self._cache.popitem(last=False)
        self.rendered += 1
        self.arrived.emit(key[0], bool(fresh and img is not None))
        self.loaded.emit(key[0])
        self._pump()

    def drop(self, ids) -> None:
        """Oublie tout ce qui concerne ces ids de motif : SQLite réutilise les id après suppression."""
        ids = set(ids)
        for d in (self._cache, self._rotated, self._wanted, self._inflight, self._fails):
            for k in [k for k in d if k[0] in ids]:
                d.pop(k, None) if isinstance(d, dict) else d.discard(k)
        for i in ids:
            self._light.pop(i, None)

    def clear(self) -> None:
        self._cache.clear()
        self._rotated.clear()
        self._wanted.clear()
