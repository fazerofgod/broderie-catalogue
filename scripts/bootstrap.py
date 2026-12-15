#!/usr/bin/env python3
"""Prépare l'environnement (.venv + dépendances) puis lance main.py. Stdlib uniquement."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENV = ROOT / ".venv"
MIN_PY = (3, 10)
CHECK_IMPORTS = ["PySide6", "pyembroidery", "PIL", "numpy", "requests"]


def fail(msg: str, code: int = 1) -> "None":
    print(f"Erreur : {msg}", file=sys.stderr)
    sys.exit(code)


def py_version(exe: str) -> tuple[int, int] | None:
    try:
        out = subprocess.run([exe, "-c", "import sys;print(sys.version_info[0],sys.version_info[1])"],
                             capture_output=True, text=True, timeout=20)
        a, b = out.stdout.split()
        return int(a), int(b)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def find_python() -> str:
    candidates = [sys.executable] + [shutil.which(n) or "" for n in
                  ("python3.12", "python3.11", "python3.10", "python3")]
    for exe in candidates:
        if exe:
            v = py_version(exe)
            if v and v >= MIN_PY:
                return exe
    fail(f"Python {MIN_PY[0]}.{MIN_PY[1]} ou plus récent est requis mais introuvable. "
         "Installez-le depuis https://www.python.org ou via Homebrew (brew install python).")


def run(cmd: list[str], what: str) -> None:
    print("->", " ".join(cmd))
    try:
        r = subprocess.run(cmd, cwd=ROOT)
    except OSError as exc:
        fail(f"{what} : {exc}")
    if r.returncode != 0:
        fail(f"{what} a échoué (code {r.returncode}).", r.returncode or 1)


def fingerprint(req: Path) -> str:
    return hashlib.sha256(req.read_bytes()).hexdigest()


def fingerprint_file() -> Path:
    return VENV / ".requirements.sha256"


def read_fingerprint() -> str | None:
    try:
        return fingerprint_file().read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def write_fingerprint(value: str) -> None:
    try:
        fingerprint_file().write_text(value, encoding="utf-8")
    except OSError:
        pass


def bad_imports(venv_py: Path) -> list[str]:
    """Modules de CHECK_IMPORTS qui ne s'importent pas dans le venv (liste vide = tout va bien)."""
    code = ("import importlib,sys\nbad=[]\nfor m in %r:\n try: importlib.import_module(m)\n"
            " except Exception as e: bad.append(f'{m} ({e})')\nprint('\\n'.join(bad))" % CHECK_IMPORTS)
    try:
        r = subprocess.run([str(venv_py), "-c", code], cwd=ROOT, capture_output=True, text=True)
    except OSError as exc:
        return [f"python du venv inutilisable ({exc})"]
    out = [ln for ln in r.stdout.splitlines() if ln.strip()]
    if r.returncode != 0 and not out:
        out = [r.stderr.strip() or f"code {r.returncode}"]
    return out


def pip_install(venv_py: Path, req: Path) -> bool:
    print("->", venv_py, "-m pip install -r", req)
    try:
        return subprocess.run([str(venv_py), "-m", "pip", "install", "-r", str(req)],
                              cwd=ROOT).returncode == 0
    except OSError:
        return False


def ensure_deps(venv_py: Path, req: Path) -> int:
    """pip seulement si un import manque ou si requirements.txt a changé (empreinte).

    Retourne 0 si les imports fonctionnent (éventuellement avec avertissement), 2 sinon.
    """
    fp = fingerprint(req)
    bad = bad_imports(venv_py)
    if not bad and read_fingerprint() == fp:
        return 0                                   # rien à faire : pas de pip
    if pip_install(venv_py, req):
        bad = bad_imports(venv_py)
        if not bad:
            write_fingerprint(fp)
            return 0
    else:
        bad = bad_imports(venv_py)
        if not bad:
            print("Avertissement : pip a échoué (réseau indisponible ?) mais les dépendances "
                  "sont déjà utilisables ; poursuite du lancement.", file=sys.stderr)
            return 0
    print("Erreur : des dépendances sont absentes ou inutilisables : " + "; ".join(bad),
          file=sys.stderr)
    return 2


def fetch_zigzag() -> None:
    """Moteur de broderie zigzag (vendor/zigzag/) : facultatif, l'app a un repli numpy ; jamais bloquant."""
    script = ROOT / "packaging" / "fetch_zigzag.sh"
    try:
        subprocess.run(["bash", str(script)], cwd=ROOT, timeout=300)
    except (OSError, subprocess.SubprocessError):
        pass


def main() -> int:
    venv_py = VENV / "bin" / "python"
    if not venv_py.exists():
        run([find_python(), "-m", "venv", str(VENV)], "Création de l'environnement virtuel")
    req = ROOT / "requirements.txt"
    if not req.exists():
        fail("requirements.txt introuvable.")
    if ensure_deps(venv_py, req) != 0:
        fail("des dépendances sont installées mais inutilisables (voir ci-dessus).", 2)
    fetch_zigzag()
    main_py = ROOT / "main.py"
    if not main_py.exists():
        fail("main.py introuvable à la racine du projet.", 3)
    cmd = [str(venv_py), str(main_py), *sys.argv[1:]]
    if os.environ.get("BRODERIE_DETACH") == "1":
        log = Path.home() / "Library" / "Logs" / "Broderie Catalogue" / "launch.log"
        return launch_detached(cmd, log)
    return subprocess.run(cmd, cwd=ROOT).returncode


def launch_detached(cmd: list[str], log_path: Path, grace: float = 4.0) -> int:
    """Lance l'app sans tty de contrôle (le Terminal peut se fermer sans la tuer).

    Retourne le code de sortie si l'app s'arrête dans `grace` s avec une erreur, sinon 0.
    """
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "wb") as log:
        proc = subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log,
                                stderr=subprocess.STDOUT, start_new_session=True)
        try:
            code = proc.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            return 0
    if code != 0:
        tail = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-30:]
        print("\n".join(tail), file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
