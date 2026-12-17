"""Cache disque des miniatures : thumbs/<aa>/<sha>-v<version>-<sig palette>-<taille>.png."""
from __future__ import annotations

import hashlib
import io
import os
import threading
from pathlib import Path
from typing import Callable

from PIL import Image

from core import paths, source_guard
from core.formats.design import Design
from core.preview.renderer import RENDER_VERSION, render_design

DEFAULT_MAX_BYTES = 256 * 1024 * 1024


def palette_signature(colors: list[int]) -> str:
    """Signature courte d'une liste de couleurs (change quand la palette change)."""
    raw = ",".join(f"{c & 0xFFFFFF:06x}" for c in colors)
    return hashlib.sha1(raw.encode("ascii")).hexdigest()[:8]


class ThumbStore:
    def __init__(self, root: Path | str | None = None, max_bytes: int = DEFAULT_MAX_BYTES) -> None:
        self.root = Path(root) if root is not None else paths.thumbs_dir()
        self.max_bytes = max_bytes
        self._lock = threading.Lock()
        self._total: int | None = None      # octets du cache, calculé paresseusement par un seul scan
        self.purge_tmp()

    def path_for(self, sha: str, colors: list[int], size: int) -> Path:
        sha = sha.lower()
        name = f"{sha}-v{RENDER_VERSION}-{palette_signature(colors)}-{size}.png"
        return self.root / sha[:2] / name

    def get(self, sha: str, colors: list[int], size: int) -> Path | None:
        p = self.path_for(sha, colors, size)
        if p.is_file():
            try:
                os.utime(p)             # récemment utilisé : protégé de l'éviction
            except OSError:
                pass
            return p
        return None

    def put(self, sha: str, colors: list[int], size: int, image: Image.Image) -> Path:
        """Écriture atomique (fichier temporaire puis os.replace)."""
        p = self.path_for(sha, colors, size)
        source_guard.assert_writable(p)
        p.parent.mkdir(parents=True, exist_ok=True)
        buf = io.BytesIO()
        image.save(buf, "PNG")
        tmp = p.with_name(f".{p.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        data = buf.getvalue()
        try:
            tmp.write_bytes(data)
            with self._lock:
                try:
                    old = p.stat().st_size      # remplacement : on ne compte que le delta
                except OSError:
                    old = 0
                os.replace(tmp, p)
                over = False
                if self._total is not None:
                    self._total += len(data) - old
                    over = self._total > self.max_bytes
        finally:
            tmp.unlink(missing_ok=True)
        # total inconnu (1er put) ou plafond dépassé : scan complet ; sinon rien à faire
        if self._total is None or over:
            self.evict(keep=p)
        return p

    def get_or_render(self, sha: str, colors: list[int], size: int,
                      load_design: Callable[[], Design]) -> Path | None:
        hit = self.get(sha, colors, size)
        if hit is not None:
            return hit
        design = load_design()
        if not design.ok:
            return None
        img = render_design(design, colors, size)
        return None if img is None else self.put(sha, colors, size, img)

    def purge_tmp(self, max_age_s: float = 3600.0) -> int:
        """Supprime les temporaires `.…tmp` orphelins (écriture interrompue) plus vieux que `max_age_s`."""
        import time
        removed = 0
        if not self.root.is_dir():
            return 0
        for f in self.root.glob("*/.*.tmp"):
            try:
                if time.time() - f.stat().st_mtime >= max_age_s:
                    f.unlink()
                    removed += 1
            except OSError:
                pass
        return removed

    def set_max_bytes(self, max_bytes: int) -> int:
        """Change le plafond et applique immédiatement l'éviction LRU ; retourne le nombre supprimé."""
        self.max_bytes = max(0, int(max_bytes))
        self._total = None
        return self.evict()

    def clear(self) -> tuple[int, int]:
        """Supprime toutes les vignettes (et temporaires) ; (fichiers, octets). Le dossier est recréé à
        la demande par `put`. Ne touche à rien d'autre que les fichiers du cache."""
        n = size = 0
        with self._lock:
            self._total = None
            for f in [*self._files(), *(self.root.glob("*/.*.tmp") if self.root.is_dir() else [])]:
                try:
                    sz = f.stat().st_size
                    f.unlink()
                    n, size = n + 1, size + sz
                except OSError:
                    pass
            if self.root.is_dir():
                for d in self.root.iterdir():
                    try:
                        if d.is_dir():
                            d.rmdir()
                    except OSError:
                        pass
        return n, size

    def purge_unknown(self, valid_shas: set[str]) -> tuple[int, int]:
        """Supprime les vignettes dont le sha n'appartient plus à aucun motif ; (fichiers, octets)."""
        valid = {v.lower() for v in valid_shas}
        n = size = 0
        with self._lock:
            self._total = None
            for f in self._files():
                if f.name.rsplit("-", 3)[0] in valid:      # <sha>-v<n>-<sig>-<taille>.png (sha synthétique : tirets)
                    continue
                try:
                    sz = f.stat().st_size
                    f.unlink()
                    n, size = n + 1, size + sz
                except OSError:
                    pass
        return n, size

    def total_size(self) -> int:
        total = 0
        for f in self._files():
            try:
                total += f.stat().st_size
            except OSError:
                pass
        return total

    def _files(self) -> list[Path]:
        if not self.root.is_dir():
            return []
        return [f for f in self.root.glob("*/*.png") if f.is_file()]

    def evict(self, keep: Path | None = None) -> int:
        import time
        if time.monotonic() - getattr(self, '_last_purge', 0.0) > 600:
            self._last_purge = time.monotonic()
            self.purge_tmp()
        """Supprime les plus anciens (mtime) jusqu'à 80 % du plafond ; retourne le nombre supprimé."""
        with self._lock:
            files = []
            for f in self._files():
                try:
                    st = f.stat()
                    files.append((st.st_mtime, st.st_size, f))
                except OSError:
                    pass
            total = sum(s for _, s, _ in files)
            self._total = total
            if total <= self.max_bytes:
                return 0
            removed = 0
            for _, size, f in sorted(files):
                if f == keep:
                    continue
                if total <= self.max_bytes * 0.8:
                    break
                try:
                    f.unlink()
                    total -= size
                    removed += 1
                except OSError:
                    pass
            self._total = total
            return removed
