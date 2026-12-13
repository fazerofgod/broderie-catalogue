"""Contenu de la clé, vu à distance : tri, type de fichier, présence des motifs envoyés, suppression.

Sans interface ; chaque fonction reçoit un KeyClient (appelée depuis un fil de travail, jamais le fil UI).
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from pathlib import Path

from core import contract as c
from core import palettes
from core.formats.exp import parse_exp
from core.i18n import tr
from core.inf import read_inf
from core.key_client import (DongleCancelled, DongleError, DongleInvalid, DongleNotFound, DongleTimeout,
                             DongleUnreachable)
from core.preview.renderer import render_design

def _kinds() -> dict:
    return {".EXP": tr("Motif"), ".INF": tr("Couleurs"), ".BMP": tr("Aperçu")}


_ORDER = {".EXP": 0, ".INF": 1, ".BMP": 2}


def ext(name: str) -> str:
    return ("." + name.rsplit(".", 1)[1]).upper() if "." in name else ""


def kind_of(name: str) -> str:
    """« Motif (EXP) », « Couleurs (INF) », « Aperçu (BMP) » ou l'extension seule."""
    e = ext(name)
    return f"{_kinds()[e]} ({e[1:]})" if e in _kinds() else (e[1:] or "—")


def ordered(files: list[c.RemoteFile]) -> list[c.RemoteFile]:
    """Chaque .EXP suivi de ses compagnons .INF/.BMP (même radical) ; le reste par ordre alphabétique."""
    return sorted(files, key=lambda f: (f.name.rsplit(".", 1)[0].casefold(), _ORDER.get(ext(f.name), 3),
                                        f.name.casefold()))


@dataclass(frozen=True)
class KeyGroup:
    """Un motif sur la clé : le .EXP et ses compagnons .INF/.BMP de même radical (un fichier seul : groupe d'un)."""
    files: tuple[c.RemoteFile, ...]

    @property
    def main(self) -> c.RemoteFile:
        return next((f for f in self.files if ext(f.name) == ".EXP"), self.files[0])

    @property
    def stem(self) -> str:
        return self.main.name.rsplit(".", 1)[0]

    @property
    def size(self) -> int:
        return sum(f.size for f in self.files)

    @property
    def names(self) -> list[str]:
        return [f.name for f in self.files]

    def has(self, extension: str) -> bool:
        return any(ext(f.name) == extension for f in self.files)


def group_files(files: list[c.RemoteFile]) -> list[KeyGroup]:
    """Regroupe par radical (sans casse, comme la carte FAT) ; ordre alphabétique, EXP avant ses compagnons."""
    groups: dict[str, list[c.RemoteFile]] = {}
    for f in ordered(files):
        groups.setdefault(f.name.rsplit(".", 1)[0].casefold(), []).append(f)
    return [KeyGroup(tuple(v)) for v in groups.values()]


def presence(files: list[c.RemoteFile], names: list[str]) -> tuple[list[str], list[str]]:
    """(présents, absents) parmi `names` (comparaison sans casse, comme la carte FAT)."""
    on_key = {f.name.casefold() for f in files}
    present = [n for n in names if n.casefold() in on_key]
    return present, [n for n in names if n.casefold() not in on_key]


def listing(client) -> list[c.RemoteFile]:
    """Liste triée ; un seul nouvel essai (après 0,5 s) si la clé ne répond pas, sinon l'erreur remonte."""
    try:
        return ordered(client.files())
    except (DongleTimeout, DongleUnreachable):
        time.sleep(0.5)
        return ordered(client.files())


PROGRESS_STEP = 64 * 1024


def plan_upload(paths, max_size: int | None = None) -> tuple[list[tuple[Path, int]], list[tuple[str, str]]]:
    """Valide les fichiers avant envoi : ([(chemin, taille)] à envoyer, refus (nom, raison))."""
    todo: list[tuple[Path, int]] = []
    refused: list[tuple[str, str]] = []
    for p in paths:
        p = Path(p)
        try:
            if (msg := c.validate_file_name(p.name)):
                refused.append((p.name, msg))
            elif not p.is_file():
                refused.append((p.name, tr("Ce n'est pas un fichier.")))
            elif max_size is not None and (size := p.stat().st_size) > max_size:
                refused.append((p.name, tr("Fichier trop gros ({size} Ko, maximum {max} Ko).",
                                           size=size // 1024, max=max_size // 1024)))
            else:
                todo.append((p, p.stat().st_size))
        except OSError as exc:
            refused.append((p.name, tr("Lecture impossible ({error}).", error=exc.strerror or exc)))
    return todo, refused


def upload_files(client, paths, overwrite: bool = False, max_size: int | None = None,
                 progress=None, cancel=None) -> tuple[list[str], list[tuple[str, str]]]:
    """Envoie des fichiers (.EXP/.INF/.BMP) sous leur nom de base. Retourne (noms envoyés, refus (nom, raison)).
    Nom ou taille invalide : refus sans envoi. DongleConflict (nom déjà pris) est remonté tel quel : l'UI
    demande l'écrasement puis rappelle avec overwrite=True ; les fichiers déjà envoyés sont alors écrasés
    sans effet (même contenu, `unchanged`).
    `progress(index, count, name, sent, size)` (index à partir de 1) : au début de chaque fichier, tous les
    64 Ko puis à la fin. `cancel` (Event) posé : arrêt propre, on retourne ce qui est déjà parti."""
    todo, refused = plan_upload(paths, max_size)
    sent: list[str] = []
    for i, (p, size) in enumerate(todo, 1):
        if cancel is not None and cancel.is_set():
            break
        last = 0
        if progress:
            progress(i, len(todo), p.name, 0, size)

        def on_bytes(done, _total, i=i, p=p, size=size):
            nonlocal last
            if progress and (done - last >= PROGRESS_STEP or done >= size):
                last = done
                progress(i, len(todo), p.name, done, size)
        try:
            client.upload(p.name, p, overwrite=overwrite, progress=on_bytes if progress else None, cancel=cancel)
            sent.append(p.name)
        except DongleCancelled:
            break
        except OSError as exc:
            refused.append((p.name, tr("Lecture impossible ({error}).", error=exc.strerror or exc)))
    return sent, refused


def delete(client, names: str | list[str]) -> list[c.RemoteFile]:
    """Supprime un ou plusieurs fichiers puis relit la liste. Fichier déjà absent : pas une erreur. Opération
    refusée par la clé (ancienne version sans suppression…) : DongleError avec un message clair."""
    for name in ([names] if isinstance(names, str) else names):
        try:
            client.delete(name)
        except DongleNotFound:
            pass
        except DongleError as exc:
            if exc.status == 405:
                raise DongleError(tr("Cette clé ne permet pas de supprimer des fichiers à distance (logiciel trop "
                                     "ancien)."), code=exc.code, status=405) from exc
            raise
    return listing(client)


def renamed_name(old: str, new: str) -> str:
    """Nom final : l'extension d'origine est gardée si la saisie n'en a pas (« ROSE » pour FLEUR.EXP → ROSE.EXP)."""
    new = new.strip()
    return new if ext(new) in _kinds() else new + ext(old)


def rename(client, old: str, new: str, overwrite: bool = False) -> tuple[list[c.RemoteFile], str, list[str], list[str]]:
    """Renomme `old` en `new`, puis ses compagnons de même radical présents sur la clé (au mieux).
    Retourne (liste relue, nom final, extensions de compagnons renommés, avertissements). Nom invalide : DongleInvalid avant tout appel.
    Erreur sur le fichier principal (DongleNotFound, DongleConflict `exists`…) : remontée telle quelle.
    Un compagnon en échec n'annule rien : il est signalé dans les avertissements."""
    final = renamed_name(old, new)
    if (msg := c.validate_file_name(final)):
        raise DongleInvalid(msg, code=c.E_INVALID_NAME)
    present = {f.name.casefold(): f.name for f in client.files()}
    client.rename(old, final, overwrite=overwrite)
    done: list[str] = []
    warnings: list[str] = []
    stem_old, stem_new = old.rsplit(".", 1)[0], final.rsplit(".", 1)[0]
    if ext(old) == ".EXP" and stem_old != stem_new:      # un compagnon seul n'en entraîne pas d'autres
        for e in (".INF", ".BMP"):
            if (src := present.get((stem_old + e).casefold())) is None:
                continue
            try:
                client.rename(src, stem_new + e, overwrite=overwrite)
                done.append(e)
            except DongleError as exc:
                warnings.append(f"{src} : {exc.message}")
    return listing(client), final, done, warnings


THUMB_PX = 256


def remote_thumb(client, store, exp: c.RemoteFile, inf: c.RemoteFile | None = None) -> Path | None:
    """PNG d'aperçu d'un .EXP de la clé (hors catalogue), couleurs du .INF compagnon si présent.
    Cache disque `store` (ThumbStore) indexé par les empreintes EXP + INF : un fichier déjà vu n'est jamais
    retéléchargé. None : motif illisible. Erreurs de la clé (DongleOutdated…) remontées ; appelée hors thread UI."""
    key = hashlib.sha256(f"{exp.sha256 or exp.name}:{exp.size}:{inf.sha256 if inf else ''}".encode()).hexdigest()
    if (hit := store.get(key, [], THUMB_PX)) is not None:
        return hit
    design = parse_exp(client.download(exp.name))
    if not design.ok:
        return None
    colors: list[int] = []
    if inf is not None:
        try:
            colors = [t.rgb for t in read_inf(client.download(inf.name)).threads]
        except DongleNotFound:                  # INF disparu entre-temps : couleurs par défaut
            pass
    colors = colors or [palettes.default_rgb(i) for i in range(len(design.blocks))]
    img = render_design(design, colors, THUMB_PX)
    return None if img is None else store.put(key, [], THUMB_PX, img)
