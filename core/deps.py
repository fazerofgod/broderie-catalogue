"""Vérification et installation des dépendances Python (mode source) ; contrôle d'intégrité (mode figé).

Bibliothèque standard uniquement (importée par main.py AVANT Qt). Niveaux :
- REQUIS (`DEPENDENCIES`) : l'application ne peut pas fonctionner sans eux ;
- OPTIONNELS (`OPTIONAL_DEPENDENCIES`, modèle de vision) : fonction dégradée.
Mode source : installation depuis requirements.txt (versions épinglées, jamais de noms nus).
Mode figé (.app PyInstaller) : aucune installation, seulement des constats.
"""
from __future__ import annotations

import importlib
import importlib.metadata as md
import importlib.util
import os
import platform
import plistlib
import re
import shlex
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from core.i18n import tr          # tr() uniquement à l'usage : ce module est importé avant set_language

# (nom pip, module à importer)
DEPENDENCIES: list[tuple[str, str]] = [
    ("PySide6", "PySide6"),
    ("pyembroidery", "pyembroidery"),
    ("Pillow", "PIL"),
    ("numpy", "numpy"),
    ("requests", "requests"),
]
# Fonction dégradée sans eux : vision (tags du nom seulement), feuille de partage native (Copier/.zip).
OPTIONAL_DEPENDENCIES: list[tuple[str, str]] = [
    ("onnxruntime", "onnxruntime"),
    ("pyobjc-framework-Cocoa", "AppKit"),
]
DARWIN_ONLY = frozenset({"pyobjc-framework-cocoa"})      # ignorés hors macOS (marqueur du requirements)
OPTIONAL_LABELS = {
    "onnxruntime": "Reconnaissance visuelle indisponible : composant absent de cette version",
    "pyobjc-framework-cocoa": "Partage natif indisponible : composant absent de cette version "
                              "(Copier et .zip restent disponibles)",
}
MODEL_LABEL = "Modèle de reconnaissance visuelle"
KEY_AUTO_INSTALL = "deps_auto_install"            # réglage global, activé par défaut
ENV_GUARD = "BRODERIE_DEPS_TRIED"                 # garde anti-boucle (installation déjà tentée)
APP_TITLE = "Broderie Catalogue"
INCOMPLETE_MESSAGE = ("L'application est incomplète ou endommagée : reconstruisez-la ou "
                      "réinstallez-la.")


@dataclass(frozen=True)
class DepStatus:
    package: str
    module: str
    installed: bool
    version: str | None
    error: str | None = None
    required: bool = True
    expected: str | None = None        # version épinglée dans requirements.txt (mode source)

    @property
    def outdated(self) -> bool:
        return bool(self.installed and self.expected and self.version and self.version != self.expected)


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def requirements_path() -> Path:
    return Path(__file__).resolve().parent.parent / "requirements.txt"


# --- requirements.txt ---------------------------------------------------------------
@dataclass(frozen=True)
class Req:
    name: str
    spec: str                  # ligne complète sans commentaire (ex. « numpy==2.5.5 ; sys_platform == "darwin" »)
    pinned: str | None         # version après « == », sinon None
    applies: bool = True       # marqueur d'environnement évalué sur cette machine


def _packaging():
    try:
        import packaging.markers as m
        import packaging.requirements as r
        return r, m
    except ImportError:
        try:
            import pip._vendor.packaging.markers as m          # type: ignore[no-redef]
            import pip._vendor.packaging.requirements as r     # type: ignore[no-redef]
            return r, m
        except ImportError:
            return None


def _simple_marker(marker: str) -> bool:
    """Évaluation minimale (sans packaging) : sys_platform / platform_machine == ou !=."""
    env = {"sys_platform": sys.platform, "platform_machine": platform.machine(),
           "os_name": os.name, "platform_system": platform.system()}
    ok = True
    for var, op, val in re.findall(r"(\w+)\s*(==|!=)\s*['\"]([^'\"]*)['\"]", marker):
        if var in env:
            ok = ok and ((env[var] == val) if op == "==" else (env[var] != val))
    return ok


def parse_requirements(path: str | os.PathLike | None = None) -> list[Req]:
    """Analyse un requirements.txt (commentaires, marqueurs). Fichier illisible : liste vide."""
    try:
        text = Path(path or requirements_path()).read_text(encoding="utf-8")
    except OSError:
        return []
    pk = _packaging()
    out: list[Req] = []
    for raw in text.splitlines():
        line = re.sub(r"(^|\s)#.*$", "", raw).strip()
        if not line or line.startswith("-"):
            continue
        name = re.split(r"[\s;=<>!~\[]", line, maxsplit=1)[0]
        pinned, applies = None, True
        if pk is not None:
            try:
                req = pk[0].Requirement(line)
                name = req.name
                pins = [s.version for s in req.specifier if s.operator == "=="]
                pinned = pins[0] if len(pins) == 1 else None
                applies = req.marker.evaluate() if req.marker else True
            except Exception:  # noqa: BLE001 - ligne non standard : repli simple
                pk_ok = False
            else:
                pk_ok = True
        else:
            pk_ok = False
        if not pk_ok:
            m = re.match(r"^[^;]*?==\s*([^\s;]+)", line)
            pinned = m.group(1) if m else None
            applies = _simple_marker(line.split(";", 1)[1]) if ";" in line else True
        out.append(Req(name, line, pinned, applies))
    return out


def pinned_versions(path: str | os.PathLike | None = None) -> dict[str, str]:
    return {norm(r.name): r.pinned for r in parse_requirements(path) if r.pinned and r.applies}


def pinned_specs(names: list[str], path: str | os.PathLike | None = None) -> list[str]:
    """Noms → spécifications épinglées du requirements.txt (un nom absent du fichier reste tel quel)."""
    by_name = {norm(r.name): r for r in parse_requirements(path) if r.applies}
    return [by_name[norm(n)].spec.split(";")[0].strip() if norm(n) in by_name else n for n in names]


# --- contrôle ---------------------------------------------------------------------
def _applicable(pkg: str) -> bool:
    return not (norm(pkg) in DARWIN_ONLY and sys.platform != "darwin")


def check(deps: list[tuple[str, str]] | None = None,
          requirements: str | os.PathLike | None = None) -> list[DepStatus]:
    """Statut des composants. Sans argument : requis puis optionnels applicables, avec la version
    attendue (requirements.txt) en mode source."""
    if deps is None:
        items = [(p, m, True) for p, m in DEPENDENCIES] + \
                [(p, m, False) for p, m in OPTIONAL_DEPENDENCIES if _applicable(p)]
    else:
        req_names = {norm(p) for p, _ in DEPENDENCIES}
        items = [(p, m, norm(p) in req_names or all(norm(p) != norm(o) for o, _ in OPTIONAL_DEPENDENCIES))
                 for p, m in deps]
    pins = {} if is_frozen() else pinned_versions(requirements)
    out: list[DepStatus] = []
    for pkg, mod, required in items:
        expected = pins.get(norm(pkg))
        try:
            importlib.import_module(mod)
        except Exception as exc:  # noqa: BLE001
            out.append(DepStatus(pkg, mod, False, None, str(exc), required, expected))
            continue
        ver = None
        if not is_frozen():      # application packagée : détection par import seulement
            try:
                ver = md.version(pkg)
            except Exception:    # noqa: BLE001 - métadonnées absentes ou illisibles : sans effet
                ver = None
        out.append(DepStatus(pkg, mod, True, ver, None, required, expected))
    return out


def missing(deps: list[tuple[str, str]] | None = None) -> list[str]:
    """Paquets REQUIS absents (liste explicite : tous ceux de la liste)."""
    return [s.package for s in check(deps) if not s.installed and (deps is not None or s.required)]


def optional_missing() -> list[str]:
    return [s.package for s in check() if not s.installed and not s.required]


def model_files() -> tuple[Path, list[Path]]:
    from core import vision
    d = vision.model_dir()
    return d, [d / n for n in (vision.MODEL_FILE, "labels.npz", "labels.json")]


def check_model() -> DepStatus:
    """Fichiers du modèle de vision : présents ET lisibles (ce n'est pas un paquet pip)."""
    try:
        d, files = model_files()
        bad = [f.name for f in files if not (f.is_file() and os.access(f, os.R_OK))]
    except Exception as exc:  # noqa: BLE001
        return DepStatus(MODEL_LABEL, "assets/models/siglip", False, None, str(exc), False)
    if bad:
        return DepStatus(MODEL_LABEL, "assets/models/siglip", False, None,
                         tr("absent ou illisible : {files}", files=", ".join(bad)), False)
    return DepStatus(MODEL_LABEL, "assets/models/siglip", True, None, None, False)


@dataclass
class Plan:
    required_missing: list[str] = field(default_factory=list)
    optional_missing: list[str] = field(default_factory=list)
    outdated: list[tuple[str, str, str]] = field(default_factory=list)      # (paquet, installée, attendue)
    outdated_required: list[str] = field(default_factory=list)
    model_missing: str | None = None                                        # détail, None si OK

    @property
    def to_install(self) -> list[str]:
        """Paquets que pip peut corriger (le modèle de vision n'en fait pas partie)."""
        return [*self.required_missing, *self.optional_missing, *(o[0] for o in self.outdated)]

    @property
    def needs_install(self) -> bool:
        return bool(self.to_install)

    @property
    def blocks(self) -> bool:
        """Un composant REQUIS manque ou n'est pas à la bonne version."""
        return bool(self.required_missing or self.outdated_required)


def plan(requirements: str | os.PathLike | None = None) -> Plan:
    p = Plan()
    for s in check(requirements=requirements):
        if not s.installed:
            (p.required_missing if s.required else p.optional_missing).append(s.package)
        elif s.outdated:
            p.outdated.append((s.package, s.version or "?", s.expected or "?"))
            if s.required:
                p.outdated_required.append(s.package)
    m = check_model()
    if not m.installed:
        p.model_missing = m.error or tr("absent")
    return p


def install_command(requirements: str | os.PathLike | None = None) -> list[str]:
    return [sys.executable, "-m", "pip", "install", "-r", str(requirements or requirements_path())]


def manual_command(requirements: str | os.PathLike | None = None) -> str:
    return " ".join(shlex.quote(c) for c in install_command(requirements))


def _run_pip(cmd: list[str], callback: Callable[[str], None] | None,
             cancel: threading.Event | None) -> int:
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, bufsize=1)
    assert proc.stdout is not None
    cancelled = False
    try:
        for line in proc.stdout:
            if callback:
                callback(line.rstrip("\n"))
            if cancel is not None and cancel.is_set():
                cancelled = True
                proc.terminate()
                break
    finally:
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        proc.stdout.close()
    return -1 if cancelled else proc.returncode


def install(packages: list[str] | None = None, callback: Callable[[str], None] | None = None,
            cancel: threading.Event | None = None,
            requirements: str | os.PathLike | None = None) -> int:
    """Installe via pip ; retourne le code de sortie (-1 si annulé).

    `packages=None` : `pip install -r requirements.txt` (cas normal). Liste de noms : remplacés par
    leurs spécifications épinglées du requirements.txt (jamais de nom nu pour un paquet connu)."""
    if is_frozen():
        raise RuntimeError(tr("L'installation de dépendances est désactivée dans l'application packagée."))
    if packages is None:
        cmd = install_command(requirements)
    elif not packages:
        return 0
    else:
        cmd = [sys.executable, "-m", "pip", "install", *pinned_specs(packages, requirements)]
    return _run_pip(cmd, callback, cancel)


# --- mode figé ----------------------------------------------------------------------
def frozen_problems() -> tuple[list[str], list[str]]:
    """(requis manquants/illisibles avec détail, mentions pour les optionnels absents)."""
    required: list[str] = []
    notes: list[str] = []
    for s in check():
        if s.installed:
            continue
        if s.required:
            required.append(f"{s.package} ({s.error or tr('absent')})")
        else:
            label = OPTIONAL_LABELS.get(norm(s.package))
            notes.append(tr(label) if label else tr("{package} : composant absent", package=s.package))
    m = check_model()
    if not m.installed:
        notes.append(tr("Reconnaissance visuelle indisponible : composant absent de cette version"))
    return required, list(dict.fromkeys(notes))


def _mac_tuple(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", version)[:3])


def bundle_min_macos() -> str | None:
    """LSMinimumSystemVersion de l'Info.plist du bundle (lecture seule), None si introuvable."""
    base = [Path(sys.executable).resolve().parent.parent]          # Contents/MacOS -> Contents
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        base += [Path(meipass).parent, Path(meipass).parent.parent]
    for d in base:
        try:
            with open(d / "Info.plist", "rb") as fh:
                value = plistlib.load(fh).get("LSMinimumSystemVersion")
        except (OSError, ValueError, plistlib.InvalidFileException):
            continue
        if isinstance(value, str) and value:
            return value
    return None


def macos_problem() -> str | None:
    """Message si macOS est plus ancien que le minimum du bundle (filet : macOS refuse déjà)."""
    minimum = bundle_min_macos()
    current = platform.mac_ver()[0]
    if not minimum or not current:
        return None
    try:
        if _mac_tuple(current) < _mac_tuple(minimum):
            return tr("Cette version de {app} nécessite macOS {minimum} ou plus récent (version installée : {current}).",
                      app=APP_TITLE, minimum=minimum, current=current)
    except ValueError:
        return None
    return None


# --- avant Qt (main.py) -----------------------------------------------------------
def has_console() -> bool:
    try:
        return bool(sys.stderr and sys.stderr.isatty()) or bool(sys.stdout and sys.stdout.isatty())
    except (OSError, ValueError):
        return False


def _osascript(script: str) -> None:
    if sys.platform != "darwin" or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        return
    try:
        subprocess.run(["osascript", "-e", script], timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        pass


def _q(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def notify(message: str) -> None:
    """Notification macOS (sans console : lancement par double-clic) ; sinon simple message terminal."""
    print(message, file=sys.stderr, flush=True)
    if not has_console():
        _osascript(f'display notification "{_q(message)}" with title "{APP_TITLE}"')


def alert(message: str) -> None:
    print(f"Erreur : {message}", file=sys.stderr, flush=True)
    _osascript(f'display alert "{APP_TITLE}" message "{_q(message)}" as critical')


def restart(argv: list[str] | None = None) -> None:
    """Relance le processus courant (ne retourne pas)."""
    os.execv(sys.executable, [sys.executable, *(sys.argv if argv is None else argv)])


def _import_available(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def preflight() -> int | None:
    """À appeler en tout premier dans main.py (avant Qt). None : continuer ; entier : code de sortie.

    Source : un paquet REQUIS absent (donc pas de Qt possible) → `pip install -r requirements.txt` (sortie
    dans le terminal, notifications sinon), puis relance une seule fois (garde ENV_GUARD).
    Figé : contrôle d'intégrité et de version de macOS, jamais d'installation."""
    if os.environ.get("BRODERIE_SKIP_PREFLIGHT"):
        return None
    if is_frozen():
        required, _notes = frozen_problems()
        if required:
            alert(f"{INCOMPLETE_MESSAGE}\n\nComposant : " + ", ".join(required))
            return 1
        problem = macos_problem()
        if problem:
            alert(problem)
            return 1
        return None
    absent = [p for p, m in DEPENDENCIES if not _import_available(m)]
    if not absent:
        return None
    cmd = manual_command()
    if os.environ.get(ENV_GUARD):
        alert("Des composants requis restent introuvables après une tentative d'installation : "
              + ", ".join(absent) + f".\n\nLancez à la main :\n{cmd}")
        return 1
    if not requirements_path().is_file():
        alert(f"Composants manquants ({', '.join(absent)}) et requirements.txt est introuvable.")
        return 1
    os.environ[ENV_GUARD] = "1"
    notify("Installation des composants…")
    try:
        code = install(None, callback=lambda line: print(line, file=sys.stderr, flush=True))
    except Exception as exc:  # noqa: BLE001 - pip absent, droits…
        print(f"Installation impossible : {exc}", file=sys.stderr)
        code = 1
    if code != 0:
        alert("L'installation automatique des composants a échoué (réseau requis).\n\n"
              f"Lancez à la main :\n{cmd}")
        return 1
    notify("Composants installés. Redémarrage…")
    restart()
    return 0            # atteint seulement si restart est neutralisé (tests)
