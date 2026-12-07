"""Stockage de la carte SD simulée : écriture atomique avec sauvegarde et récupération."""
from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

from core.contract import NAME_ANY_RE

_TMP = ".tmp-"
_BAK = ".bak-"


class SimulatedCrash(Exception):
    """Arrêt brutal simulé (le fichier temporaire reste sur la carte)."""


class IoFailure(Exception):
    """Erreur d'écriture simulée."""


class SdStore:
    def __init__(self, root: Path | str, capacity: int) -> None:
        self.root = Path(root)
        self.capacity = capacity
        self.root.mkdir(parents=True, exist_ok=True)

    # --- lecture ---------------------------------------------------------
    def _entries(self) -> list[Path]:
        out = []
        try:
            children = list(self.root.iterdir())
        except OSError:
            return out
        for p in children:
            try:
                if p.is_file() and not p.name.startswith(".") and NAME_ANY_RE.match(p.name):
                    out.append(p)
            except OSError:
                continue
        return out

    def list(self) -> list[dict]:
        out = []
        for p in sorted(self._entries(), key=lambda q: q.name.lower()):
            try:
                data = p.read_bytes()
            except OSError:          # fichier disparu ou illisible : ignoré
                continue
            out.append({"name": p.name, "size": len(data),
                        "sha256": hashlib.sha256(data).hexdigest()})
        return out

    def find(self, name: str) -> Path | None:
        low = name.lower()
        for p in self._entries():
            if p.name.lower() == low:
                return p
        return None

    def used(self) -> int:
        total = 0
        for p in self._entries():
            try:
                total += p.stat().st_size
            except OSError:
                continue
        return total

    def free(self) -> int:
        return max(0, self.capacity - self.used())

    # --- écriture --------------------------------------------------------
    def write_tmp(self, name: str, data: bytes, fail_io: bool = False) -> Path:
        tmp = self.root / f"{_TMP}{name.lower()}"
        with open(tmp, "wb") as f:
            if fail_io:
                f.write(data[: len(data) // 2])
                f.flush()
                raise IoFailure("erreur d'E/S simulée")
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        return tmp

    def read_back(self, tmp: Path) -> bytes:
        return tmp.read_bytes()

    def discard(self, tmp: Path) -> None:
        tmp.unlink(missing_ok=True)

    def commit(self, tmp: Path, name: str) -> None:
        """Installe tmp sous `name` par os.replace (atomique).

        Un éventuel fichier existant est d'abord sauvegardé par COPIE (il reste en place jusqu'au
        remplacement) ; la sauvegarde est supprimée après succès ou échec. Une interruption
        brutale est traitée par `recover()`.
        """
        existing = self.find(name)
        target = self.root / name
        bak = None
        if existing is not None:
            bak = self.root / f"{_BAK}{existing.name}"
            shutil.copyfile(existing, bak)
            with open(bak, "rb") as f:
                os.fsync(f.fileno())
        try:
            os.replace(tmp, target)
        except OSError:
            if bak is not None:
                bak.unlink(missing_ok=True)       # l'original n'a pas été touché
            raise
        if existing is not None and existing.name != name and existing.exists():
            try:
                if not os.path.samefile(existing, target):    # casse différente sur FS sensible
                    existing.unlink()
            except OSError:
                pass
        self._fsync_dir()
        if bak is not None:
            bak.unlink(missing_ok=True)

    def delete(self, name: str) -> bool:
        p = self.find(name)
        if p is None:
            return False
        p.unlink()
        self._fsync_dir()
        return True

    def wipe(self) -> int:
        """Supprime les fichiers motif et leurs résidus .tmp-/.bak- ; renvoie le nombre supprimé."""
        victims = self._entries() + [p for p in self.root.iterdir()
                                     if p.is_file() and p.name.startswith((_TMP, _BAK))]
        for p in victims:
            p.unlink(missing_ok=True)
        self._fsync_dir()
        return len(victims)

    def rename(self, old: Path, new: str) -> None:
        """Renomme (casse seule comprise) ; l'appelant a vérifié l'absence de conflit."""
        os.replace(old, self.root / new)
        self._fsync_dir()

    def _fsync_dir(self) -> None:
        try:
            fd = os.open(self.root, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError:
            pass

    # --- récupération ----------------------------------------------------
    def recover(self) -> list[str]:
        """Nettoie les temporaires et restaure les sauvegardes orphelines."""
        actions: list[str] = []
        for p in sorted(self.root.iterdir()):
            if p.name.startswith(_TMP):
                p.unlink(missing_ok=True)
                actions.append(f"tmp supprimé : {p.name}")
            elif p.name.startswith(_BAK):
                orig = p.name[len(_BAK):]
                if self.find(orig) is None:
                    os.replace(p, self.root / orig)
                    actions.append(f"restauré : {orig}")
                else:
                    p.unlink(missing_ok=True)
                    actions.append(f"sauvegarde obsolète supprimée : {p.name}")
        return actions
