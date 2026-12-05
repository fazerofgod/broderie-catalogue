"""Version de l'application : source unique, comparaison sémantique (X.Y.Z[-pré-version]). Sans Qt.

- Mode développement : `VERSION` de `packaging/app.conf` (que lit aussi `packaging/build_app.sh`).
- Application figée (PyInstaller) : `CFBundleShortVersionString` de l'Info.plist du bundle, écrit par
  le build à partir du même `app.conf`.
"""
from __future__ import annotations

import plistlib
import re
import sys
from functools import total_ordering
from pathlib import Path

FALLBACK = "0.0.0"
_RE = re.compile(r"^v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")
_CONF_RE = re.compile(r'^\s*VERSION\s*=\s*"?([^"\s#]+)"?', re.MULTILINE)


@total_ordering
class Version:
    """Version sémantique ; « 1.0 » == « 1.0.0 » ; « 1.2.0-beta.2 » < « 1.2.0 » ; ordre des
    pré-versions comme semver (identifiants numériques < alphanumériques, comparés champ par champ)."""

    __slots__ = ("major", "minor", "patch", "pre", "text")

    def __init__(self, text: str) -> None:
        m = _RE.match((text or "").strip())
        if not m:
            raise ValueError(f"version illisible : {text!r}")
        self.major, self.minor, self.patch = (int(g or 0) for g in m.group(1, 2, 3))
        self.pre: tuple[tuple[int, int | str], ...] = tuple(
            (0, int(p)) if p.isdigit() else (1, p) for p in (m.group(4) or "").split(".") if p)
        self.text = f"{self.major}.{self.minor}.{self.patch}" + (f"-{m.group(4)}" if m.group(4) else "")

    @property
    def prerelease(self) -> bool:
        return bool(self.pre)

    def _key(self):
        # sans pré-version : plus grand que toute pré-version de la même X.Y.Z
        return (self.major, self.minor, self.patch, 1 if not self.pre else 0, self.pre)

    def __eq__(self, other) -> bool:
        return isinstance(other, Version) and self._key() == other._key()

    def __lt__(self, other: "Version") -> bool:
        return self._key() < other._key()

    def __hash__(self) -> int:
        return hash(self._key())

    def __str__(self) -> str:
        return self.text

    def __repr__(self) -> str:
        return f"Version({self.text!r})"


def parse(text: str) -> Version | None:
    """Version lue, ou None si le texte n'en est pas une (jamais d'exception)."""
    try:
        return Version(text)
    except (ValueError, TypeError):
        return None


def compare(a: str, b: str) -> int:
    """-1, 0 ou 1. Une version illisible est considérée plus ancienne que toute version lisible."""
    va, vb = parse(a), parse(b)
    if va is None or vb is None:
        return (va is not None) - (vb is not None)
    return (va > vb) - (va < vb)


def is_newer(candidate: str, current: str) -> bool:
    return compare(candidate, current) > 0


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_bundle_path() -> Path | None:
    """`.app` en cours d'exécution (application figée seulement) : …/X.app/Contents/MacOS/exe."""
    if not is_frozen():
        return None
    try:
        exe = Path(sys.executable).resolve()
        app = exe.parents[2]
        return app if app.suffix == ".app" else None
    except (IndexError, OSError):
        return None


def _from_plist() -> str | None:
    app = app_bundle_path()
    if app is None:
        return None
    try:
        data = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None
    value = str(data.get("CFBundleShortVersionString") or "")
    return value if parse(value) else None


def _from_conf() -> str | None:
    conf = Path(__file__).resolve().parent.parent / "packaging" / "app.conf"
    try:
        m = _CONF_RE.search(conf.read_text(encoding="utf-8"))
    except OSError:
        return None
    return m.group(1) if m and parse(m.group(1)) else None


def current_version() -> str:
    """Version de l'application en cours (relue à chaque appel)."""
    if is_frozen():
        return _from_plist() or FALLBACK
    return _from_conf() or FALLBACK


__version__ = current_version()
