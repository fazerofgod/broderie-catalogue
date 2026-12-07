"""Cache disque des EXP convertis : <root>/<aa>/<sha>-v<CONVERTER_VERSION>.exp (plafond 64 Mio, LRU)."""
from __future__ import annotations

import hashlib
import os
import threading
from pathlib import Path

from core.convert import CONVERTER_VERSION, ConversionResult, convert_to_exp, verify_conversion
from core.i18n import tr
from core.formats import reader

DEFAULT_MAX_BYTES = 64 * 1024 * 1024


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


class ConvertedStore:
    def __init__(self, root: Path | str, max_bytes: int = DEFAULT_MAX_BYTES) -> None:
        self.root = Path(root)
        self.max_bytes = max_bytes
        self._lock = threading.Lock()

    def path_for(self, sha: str) -> Path:
        sha = sha.lower()
        return self.root / sha[:2] / f"{sha}-v{CONVERTER_VERSION}.exp"

    def _cached(self, sha: str, source: str) -> Path | None:
        p = self.path_for(sha)
        try:
            data = p.read_bytes()
        except OSError:
            return None
        try:
            pat = reader._pyembroidery_read(source)
            ok = pat is not None and not verify_conversion(pat, data)
        except Exception:  # noqa: BLE001 - source illisible : le cache ne peut être validé
            ok = False
        if not ok:
            p.unlink(missing_ok=True)        # altéré : reconstruit
            return None
        try:
            os.utime(p)
        except OSError:
            pass
        return p

    def get_or_convert(self, sha: str, path: str | os.PathLike) -> tuple[Path | None, ConversionResult | None]:
        """(fichier en cache, None) si présent et valide ; sinon conversion : (fichier, résultat) ou
        (None, résultat d'erreur). La source n'est jamais écrite."""
        src = str(path)
        sha = sha.lower()
        try:
            if _sha256(src) != sha:
                return None, ConversionResult(error=tr("La source a changé : empreinte différente de celle demandée."))
        except OSError as exc:
            return None, ConversionResult(error=tr("Fichier illisible : {reason}", reason=exc.strerror or exc))
        hit = self._cached(sha, src)
        if hit is not None:
            return hit, None
        res = convert_to_exp(src)
        if not res.ok:
            return None, res
        try:
            if _sha256(src) != sha:          # modifiée pendant la conversion
                return None, ConversionResult(error=tr("La source a changé pendant la conversion."))
            return self._put(sha, res.data), res
        except OSError as exc:
            res.error, res.data = tr("Écriture du cache impossible : {reason}", reason=exc.strerror or exc), None
            return None, res

    def _put(self, sha: str, data: bytes) -> Path:
        p = self.path_for(sha)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f".{p.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            tmp.write_bytes(data)
            os.replace(tmp, p)
        finally:
            tmp.unlink(missing_ok=True)
        self.evict(keep=p)
        return p

    def _files(self) -> list[Path]:
        return [f for f in self.root.glob("*/*.exp") if f.is_file()] if self.root.is_dir() else []

    def total_size(self) -> int:
        total = 0
        for f in self._files():
            try:
                total += f.stat().st_size
            except OSError:
                pass
        return total

    def clear(self) -> int:
        removed = 0
        for f in self._files():
            try:
                f.unlink()
                removed += 1
            except OSError:
                pass
        return removed

    def evict(self, keep: Path | None = None) -> int:
        """Supprime les moins récemment utilisés (mtime) jusqu'à 80 % du plafond."""
        with self._lock:
            files = []
            for f in self._files():
                try:
                    st = f.stat()
                    files.append((st.st_mtime, st.st_size, f))
                except OSError:
                    pass
            total = sum(s for _, s, _ in files)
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
            return removed
