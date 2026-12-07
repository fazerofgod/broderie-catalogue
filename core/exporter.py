"""Copie de motifs vers un dossier choisi (clé USB) : sans écrasement, vérifiée par SHA-256."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import threading
import unicodedata
from dataclasses import dataclass, field
from typing import Callable, Iterable

from core import source_guard
from core.i18n import tr

CHUNK = 1 << 20
MARGIN = 1 << 20                      # marge d'espace libre conservée (1 Mio)
_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)),
             *(f"lpt{i}" for i in range(1, 10))}
MAX_NAME = 120
ProgressCb = Callable[[int, int, str], None]


class ExportError(Exception):
    """Export impossible avant toute copie (message en français)."""


@dataclass
class ExportItem:
    source: str
    name: str | None = None           # nom de destination souhaité (défaut : nom de la source)


@dataclass
class ExportResult:
    source: str
    dest: str | None
    status: str                       # ok | failed | cancelled
    sha256: str | None = None
    size: int = 0
    error: str | None = None
    renamed: bool = False


@dataclass
class ExportReport:
    results: list[ExportResult] = field(default_factory=list)
    cancelled: bool = False

    @property
    def ok(self) -> int:
        return sum(1 for r in self.results if r.status == "ok")

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if r.status == "failed")


def safe_name(name: str) -> str:
    """Nom de fichier sûr (FAT/exFAT/macOS) : sans séparateurs ni caractères interdits."""
    base = unicodedata.normalize("NFC", os.path.basename(name.replace("\\", "/")))
    base = _FORBIDDEN.sub("_", base)
    if re.fullmatch(r"\.[A-Za-z0-9]{1,6}", base):
        base = "motif" + base          # « .exp » : l'extension est conservée
    base = base.strip(" .")
    stem, dot, ext = base.rpartition(".") if "." in base else (base, "", "")
    if not stem:
        stem = "motif"          # « .exp » devient « motif.exp » : l'extension est conservée
    if stem.lower() in _RESERVED:
        stem = "_" + stem
    ext = ("." + ext) if ext else ""
    return stem[:max(1, MAX_NAME - len(ext))] + ext


def unique_name(directory: str, name: str, taken: set[str]) -> str:
    """Nom libre dans `directory` (insensible à la casse) : « a.jef », « a (2).jef »…"""
    stem, ext = os.path.splitext(name)
    existing = {n.casefold() for n in os.listdir(directory)} if os.path.isdir(directory) else set()
    n, cand = 1, name
    while cand.casefold() in existing or cand.casefold() in taken:
        n += 1
        cand = f"{stem} ({n}){ext}"
    return cand


def _sha_file(path: str, cancel: threading.Event | None) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            if cancel is not None and cancel.is_set():
                raise InterruptedError
            h.update(chunk)
    return h.hexdigest()


def export_files(items: Iterable[ExportItem | str], dest_dir: str,
                 cancel: threading.Event | None = None,
                 progress: ProgressCb | None = None) -> ExportReport:
    """Copie chaque fichier dans `dest_dir`. Ne remplace jamais un fichier existant.

    - espace libre contrôlé avant de commencer (ExportError sinon) ;
    - copie dans un fichier créé en mode exclusif, SHA-256 de la source comparé à celui de la copie ;
    - copie incomplète, annulée ou altérée : supprimée ;
    - un rapport par fichier ; une erreur sur un fichier n'arrête pas les autres.
    """
    its = [ExportItem(i) if isinstance(i, str) else i for i in items]
    try:
        source_guard.assert_writable(dest_dir)
    except source_guard.SourceWriteRefused as exc:
        raise ExportError(str(exc)) from exc
    if not os.path.isdir(dest_dir):
        raise ExportError(tr("Le dossier de destination est introuvable."))
    if not os.access(dest_dir, os.W_OK | os.X_OK):
        raise ExportError(tr("Le dossier de destination n'est pas accessible en écriture."))
    sizes = []
    for it in its:
        try:
            sizes.append(os.stat(it.source).st_size)
        except OSError:
            sizes.append(0)
    need = sum(sizes) + MARGIN
    free = shutil.disk_usage(dest_dir).free
    if free < need:
        raise ExportError(tr("Espace insuffisant sur la destination : {need} Kio nécessaires, {free} Kio libres.",
                             need=need // 1024, free=free // 1024))
    report = ExportReport()
    taken: set[str] = set()
    total = len(its)
    for n, it in enumerate(its, 1):
        if cancel is not None and cancel.is_set():
            report.cancelled = True
            report.results += [ExportResult(r.source, None, "cancelled") for r in its[n - 1:]]
            break
        wanted = safe_name(it.name or os.path.basename(it.source))
        final = unique_name(dest_dir, wanted, taken)
        taken.add(final.casefold())
        res = ExportResult(it.source, os.path.join(dest_dir, final), "failed",
                           renamed=final != wanted)
        report.results.append(res)
        if progress:
            progress(n, total, it.source)
        try:
            for _attempt in range(50):
                try:
                    _copy_one(it.source, res, cancel)
                    break
                except FileExistsError:      # créé entre-temps par un autre processus : nouveau nom
                    taken.add(final.casefold())
                    final = unique_name(dest_dir, wanted, taken)
                    taken.add(final.casefold())
                    res.dest, res.renamed = os.path.join(dest_dir, final), True
            else:
                res.error = tr("Impossible de trouver un nom libre.")
        except InterruptedError:
            res.status, res.error = "cancelled", tr("Copie annulée.")
            report.cancelled = True
        except OSError as exc:
            res.error = tr("Erreur d'écriture ou de lecture : {error}", error=exc.strerror or exc)
        except Exception as exc:  # noqa: BLE001
            res.error = tr("Échec : {error}", error=type(exc).__name__)
        if report.cancelled:
            report.results += [ExportResult(r.source, None, "cancelled") for r in its[n:]]
            break
    return report


def _copy_one(src: str, res: ExportResult, cancel: threading.Event | None) -> None:
    dest = res.dest
    assert dest is not None
    h = hashlib.sha256()
    created = False
    try:
        with open(src, "rb") as fin, open(dest, "xb") as fout:      # 'x' : jamais d'écrasement
            created = True
            while chunk := fin.read(CHUNK):
                if cancel is not None and cancel.is_set():
                    raise InterruptedError
                h.update(chunk)
                fout.write(chunk)
                res.size += len(chunk)
            fout.flush()
            os.fsync(fout.fileno())
        copy_sha = _sha_file(dest, cancel)
        if copy_sha != h.hexdigest():
            raise OSError(0, tr("la copie ne correspond pas à l'original (SHA-256 différent)"))
        res.sha256 = copy_sha
        res.status = "ok"
    except BaseException:
        if created:
            try:
                os.unlink(dest)
            except OSError:
                pass
        raise
