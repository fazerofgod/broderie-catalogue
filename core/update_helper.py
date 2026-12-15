"""Installeur détaché des mises à jour en mode sources (copié hors du dépôt par core/updater.py, lancé avec
`python -I`). Stdlib uniquement : il remplace les fichiers du dépôt et ne doit donc rien en importer.

Plan (JSON, argument unique) : mode (« git » | « archive »), pid, root, staging (dossier d'extraction),
staged (arborescence extraite), backup, ref, relaunch (argv),
log, fail (fichier d'échec relu par l'app au lancement suivant), sdir (dossier temporaire à supprimer).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time

# jamais remplacés même s'ils figuraient dans l'archive : environnement, dépôt, builds, réglages locaux
PROTECTED = {".venv", ".git", "dist", "build", "build-intel", "logs", ".claude", ".claude-handoff.md"}
STAGING_PREFIX = ".update-staging-"          # dossier d'extraction dans la racine (même volume : renommages atomiques)


def wait_pid(pid: int, timeout: float = 120.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            pass
        time.sleep(0.25)
    return False


def _remove(path: str) -> None:
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    else:
        os.unlink(path)


def swap_tree(root: str, staged: str, backup: str) -> None:
    """Remplace dans `root` chaque entrée de premier niveau de `staged` (renommages sur le même volume) ;
    les entrées absentes de `staged` (.venv, fichiers locaux) restent. Échec : état initial rétabli, puis
    l'exception remonte."""
    os.makedirs(backup, exist_ok=True)
    moved: list[str] = []
    placed: list[str] = []
    try:
        for name in sorted(os.listdir(staged)):
            if name in PROTECTED:
                continue
            dst = os.path.join(root, name)
            if os.path.lexists(dst):
                os.rename(dst, os.path.join(backup, name))
                moved.append(name)
            os.rename(os.path.join(staged, name), dst)
            placed.append(name)
    except OSError:
        for name in reversed(placed):
            _remove(os.path.join(root, name))
        for name in reversed(moved):
            os.rename(os.path.join(backup, name), os.path.join(root, name))
        shutil.rmtree(backup, ignore_errors=True)
        raise
    shutil.rmtree(backup, ignore_errors=True)


def run(plan: dict, out=None) -> bool:
    out = out or sys.stdout
    say = lambda text: print(f"{time.strftime('%F %T')} {text}", file=out, flush=True)  # noqa: E731
    ok = False
    say(f"== mise à jour des sources ({plan['mode']}) dans {plan['root']}")
    try:
        if not wait_pid(int(plan["pid"])):
            raise RuntimeError("L'application ne s'est pas fermée : abandon.")
        if plan["mode"] == "git":
            r = subprocess.run(["git", "-C", plan["root"], "merge", "--ff-only", plan["ref"]],
                               capture_output=True, text=True, timeout=300)
            if r.returncode != 0:
                raise RuntimeError(f"git merge --ff-only a échoué : {(r.stderr or r.stdout).strip()}")
        else:
            swap_tree(plan["root"], plan["staged"], plan["backup"])
        ok = True
        say("Installation terminée.")
        if plan.get("archive"):
            try:
                os.remove(plan["archive"])
            except OSError:
                pass
    except Exception as exc:  # noqa: BLE001 - tout échec : l'ancienne version reste, on relance quand même
        say(f"Échec : {exc}")
        if plan.get("fail"):
            try:
                with open(plan["fail"], "w", encoding="utf-8") as f:
                    f.write(str(exc))
            except OSError:
                pass
    finally:
        staging = plan.get("staging") or ""
        if os.path.basename(staging).startswith(STAGING_PREFIX):     # garde-fou : jamais la racine du dépôt
            shutil.rmtree(staging, ignore_errors=True)
        if plan.get("relaunch"):
            try:
                subprocess.Popen(plan["relaunch"], cwd=plan["root"], stdin=subprocess.DEVNULL, stdout=out,
                                 stderr=out, start_new_session=True, close_fds=True)
            except OSError as exc:
                say(f"Relance impossible : {exc}")
        if plan.get("sdir"):
            shutil.rmtree(plan["sdir"], ignore_errors=True)
    return ok


def main(argv: list[str]) -> int:
    with open(argv[1], encoding="utf-8") as f:
        plan = json.load(f)
    with open(plan["log"], "a", encoding="utf-8") as out:
        return 0 if run(plan, out) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
