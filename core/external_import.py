"""Motifs venus d'ailleurs (Explorer, dessins, NAS, fichiers glissés) : rangés dans la collection principale, sous
`_external/{slug}-{id court}/{slug}_{AAAA-MM-JJ}[-n].{ext}`, un dossier par motif avec ses versions et ses compagnons
(.INF / .BMP au même nom de base). Pas de Qt. La source n'est jamais modifiée ; aucun fichier n'est écrasé.

Design : docs/superpowers/specs/2026-12-21-external-import-design.md."""
from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import date, datetime

from core import source_guard
from core.db import Database
from core.formats.registry import is_pattern_name
from core.hashing import sha256_file
from core.i18n import tr
from core.logging_setup import get_logger
from core.repos.origins import Origin
from core.repositories import SourceFolderRepo, is_within
from core.textutil import fold_text

log = get_logger("broderie.external")

EXTERNAL_DIR = source_guard.EXTERNAL_DIR
SITE = "external"                                   # `pattern_origin.site` des fichiers importés
SLUG_MAX = 18                                       # radical <= 32 car. (BERNINA) : slug + « _AAAA-MM-JJ » + « -nn »
_DATE_SUFFIX = re.compile(r"_\d{4}-\d{2}-\d{2}(?:-\d+)?$")
IMPORTED, DUPLICATE, NEW_VERSION, REFUSED = "imported", "duplicate", "new_version", "refused"


def strip_date(title: str) -> str:
    """Titre sans la date finale `_AAAA-MM-JJ` ou `_AAAA-MM-JJ-n` (ajoutée au nom du fichier par l'import)."""
    return _DATE_SUFFIX.sub("", title) or title


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", fold_text(strip_date(text))).strip("-")[:SLUG_MAX].strip("-") or "motif"


def primary_root(db: Database) -> str | None:
    """Collection principale si elle existe et est accessible, sinon None."""
    r = db.connection().execute(
        "SELECT path FROM source_folder WHERE is_primary=1 AND synthetic=0 LIMIT 1").fetchone()
    return r["path"] if r and os.path.isdir(r["path"]) else None


def external_dir(root: str) -> str:
    path = os.path.join(root, EXTERNAL_DIR)
    source_guard.allow_external_write(path, root)
    os.makedirs(path, exist_ok=True)
    return path


def _item_folder(ext_dir: str, slug: str) -> str | None:
    rx = re.compile(re.escape(slug) + r"-[0-9a-f]{4,}")
    return next((os.path.join(ext_dir, n) for n in sorted(os.listdir(ext_dir))
                 if rx.fullmatch(n) and os.path.isdir(os.path.join(ext_dir, n))), None)


def _pattern_files(folder: str) -> list[str]:
    if not os.path.isdir(folder):
        return []
    return [os.path.join(folder, n) for n in sorted(os.listdir(folder)) if is_pattern_name(n)]


def destination(root: str, title: str, ident: str, today: date | None = None) -> tuple[str, str]:
    """(dossier, radical) où ranger un motif : dossier existant du même nom, sinon `{slug}-{4 hex de ident}` ;
    radical `{slug}_{date}` suivi de `-2`, `-3`… s'il est déjà pris. Crée seulement `_external/`."""
    slug = slugify(title)
    ext_dir = external_dir(root)
    folder = _item_folder(ext_dir, slug) or os.path.join(ext_dir, f"{slug}-{ident[:4].lower()}")
    taken = {os.path.splitext(n)[0].casefold() for n in os.listdir(folder)} if os.path.isdir(folder) else set()
    base = f"{slug}_{(today or date.today()).isoformat()}"
    stem, n = base, 1
    while stem.casefold() in taken:
        n += 1
        stem = f"{base}-{n}"
    return folder, stem


@dataclass
class ImportResult:
    status: str
    message: str
    files: list[str] = field(default_factory=list)      # copies (motif en premier, puis compagnons)
    sha256: str = ""
    version: int | None = None
    parent_sha256: str | None = None
    source: str = ""


def _copy(src: str, dest: str, root: str, sha: str | None = None) -> None:
    """Copie vers `.part`, empreinte vérifiée, puis `os.replace` ; jamais d'écrasement."""
    source_guard.allow_external_write(dest, root)
    if os.path.lexists(dest):
        raise FileExistsError(dest)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    part = os.path.join(os.path.dirname(dest), "." + os.path.basename(dest) + ".part")
    try:
        shutil.copyfile(src, part)
        if sha256_file(part) != (sha or sha256_file(src)):
            raise OSError(tr("copie altérée"))
        os.replace(part, dest)
    finally:
        if os.path.lexists(part):
            os.unlink(part)


def import_file(src: str, db: Database, now: datetime | None = None) -> ImportResult:
    """Importe un fichier de motif (et ses compagnons) dans `_external/` ; à appeler hors du fil Qt."""
    from core.transfer import find_companions                # import tardif : transfer est lourd
    name = os.path.basename(src)
    res = lambda status, msg, **kw: ImportResult(status, msg, source=src, **kw)    # noqa: E731
    root = primary_root(db)
    if root is None:
        log.warning("Import refusé (%s) : aucune collection principale accessible", src)
        return res(REFUSED, tr("Aucune collection principale accessible : « {name} » n'est pas importé.", name=name))
    if not is_pattern_name(name) or not os.path.isfile(src):
        return res(REFUSED, tr("« {name} » n'est pas un fichier de motif.", name=name))
    if any(is_within(src, f.path) for f in SourceFolderRepo(db).list()):
        return res(DUPLICATE, tr("Déjà présent : « {name} » est dans une collection.", name=name))
    sha = sha256_file(src)
    if db.connection().execute("SELECT 1 FROM pattern WHERE sha256=?", (sha,)).fetchone():
        return res(DUPLICATE, tr("Déjà présent : {name}", name=name), sha256=sha)
    folder, stem = destination(root, os.path.splitext(name)[0], sha, (now or datetime.now()).date())
    olds = _pattern_files(folder)
    if any(sha256_file(p) == sha for p in olds):
        return res(DUPLICATE, tr("Déjà présent : {name}", name=name), sha256=sha)
    version = len({os.path.splitext(p)[0].casefold() for p in olds}) + 1
    parent = sha256_file(max(olds, key=lambda p: (os.stat(p).st_mtime_ns, p))) if olds else None
    done: list[str] = []
    try:
        for p, want in [(src, sha), *((c.source_path, None) for c in find_companions(src))]:
            dest = os.path.join(folder, stem + os.path.splitext(p)[1])
            _copy(p, dest, root, want)
            done.append(dest)
    except (OSError, source_guard.ExternalWriteRefused) as exc:
        for d in done:
            os.unlink(d)
        log.warning("Import de %s impossible : %s", src, exc)
        return res(REFUSED, tr("« {name} » n'a pas pu être importé : {error}", name=name, error=getattr(exc, "strerror", None) or exc))
    msg = tr("Nouvelle version {n} de « {name} »", n=version, name=name) if olds else tr("Importé : {name}", name=name)
    return res(NEW_VERSION if olds else IMPORTED, msg, files=done, sha256=sha, version=version, parent_sha256=parent)


def origin_of(r: ImportResult) -> Origin:
    """Provenance d'un fichier importé (`pattern_origin`)."""
    return Origin(r.sha256, SITE, parent_sha256=r.parent_sha256, original_path=r.source,
                  content_sha256=r.sha256, source_version=None if r.version is None else str(r.version))
