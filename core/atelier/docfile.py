"""Fichier de projet de l'Atelier (`.atelier`, JSON versionné) : enregistrement atomique et lecture validée. Sans Qt."""
from __future__ import annotations

import json
import math
import os
import tempfile
from dataclasses import asdict, fields, replace

from pyembroidery import EmbPattern, EmbThread

from core.atelier.digitize.params import KIND_PARAMS, KINDS, DigitizeParams, LetteringSource, PathSource, Region, VectorSource
from core.atelier.document import AtelierDoc, DocSettings, Page, StitchObject

SUFFIX = ".atelier"      # absent de core.formats : jamais pris pour un motif de machine
FORMAT, VERSION = "atelier", 1
E_UNREADABLE, E_CORRUPT, E_SAVE = "Fichier illisible", "Projet Atelier corrompu", "Enregistrement impossible"
E_VERSION, E_SOURCE = "Version de projet non prise en charge", "Source d'objet non enregistrable"   # « message : détail »
MAX_BYTES = 200 * 1024 * 1024    # au-delà : refusé avant lecture (fichier non fiable)
FABRICS = ("standard", "light-woven", "thin-cap", "structured-cap", "knit", "performance-knit", "pile", "leather")


class DocFileError(Exception):
    """Fichier absent, illisible ou invalide ; le message est destiné à l'utilisateur."""


def _f(v) -> float:
    """Nombre fini (ni booléen, ni NaN, ni infini) ; ValueError sinon."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(f"nombre invalide : {v!r}")
    return float(v)


def _i(v) -> int:
    if isinstance(v, bool) or not isinstance(v, int):
        raise ValueError(f"entier invalide : {v!r}")
    return v


def _pattern_out(p: EmbPattern) -> dict:
    return {"stitches": [[s[0], s[1], s[2]] for s in p.stitches], "threads": [int(t.color) & 0xFFFFFF for t in p.threadlist]}


def _pattern_in(d: dict) -> EmbPattern:
    p = EmbPattern()
    p.stitches = [[_f(x), _f(y), _i(c)] for x, y, c in d["stitches"]]
    for rgb in d["threads"]:
        t = EmbThread()
        t.color = _i(rgb) & 0xFFFFFF
        p.threadlist.append(t)
    return p


def _source_out(src: object) -> dict | None:
    if src is None:
        return None
    if isinstance(src, VectorSource):
        return {"type": "vector", **asdict(src)}
    if isinstance(src, LetteringSource):
        return {"type": "lettering", **asdict(src)}
    if isinstance(src, PathSource):
        return {"type": "path", **asdict(src)}
    raise DocFileError(f"{E_SOURCE} : {type(src).__name__}")


def _params_in(d: dict) -> DigitizeParams:
    known = {f.name for f in fields(DigitizeParams)}
    p = DigitizeParams(**{k: v for k, v in d.items() if k in known})
    for f in fields(DigitizeParams):
        v = getattr(p, f.name)
        if f.name == "kind":
            if p.kind not in KINDS:
                raise ValueError(f"type de point inconnu : {v!r}")
        elif f.name == "stitch":
            _stitch_in(p)
        elif isinstance(f.default, bool):
            if not isinstance(v, bool):
                raise ValueError(f"booléen invalide : {f.name}")
        else:
            _f(v)
    return p


def _stitch_in(p: DigitizeParams) -> None:
    """Réglages de point : jetons déclarés pour le type, valeurs numériques finies ou choix autorisés."""
    if not isinstance(p.stitch, dict):
        raise ValueError("réglages de point invalides")
    spec = {q.token: q for q in KIND_PARAMS[p.kind]}
    for tok, v in p.stitch.items():
        q = spec.get(tok)
        if q is None:
            raise ValueError(f"jeton inconnu : {tok!r}")
        if q.choices:
            if not any(type(v) is type(c) and v == c for c, _ in q.choices):
                raise ValueError(f"choix invalide : {tok}={v!r}")
        else:
            _f(v)


def _bad(msg: str):
    raise ValueError(msg)


def _pt(p) -> tuple[float, float]:
    return (_f(p[0]), _f(p[1]))


def _source_in(d: dict | None) -> object | None:
    if d is None:
        return None
    if d["type"] == "vector":
        regions = [Region(_i(r["rgb"]), [[_pt(p) for p in c] for c in r["contours"]],
                          [[tuple(_pt(p) for p in cubic) for cubic in ring] for ring in r["beziers"]])
                   for r in d["regions"]]
        return VectorSource(str(d["image_path"]), _params_in(d["params"]), regions)
    if d["type"] == "lettering":
        return LetteringSource(str(d["text"]), str(d["font"]), _f(d["height_mm"]), str(d["align"]), _f(d["arc_mm"]),
                               _i(d["rgb"]), _params_in(d["params"]), [[_pt(p) for p in r] for r in d["rings"]])
    if d["type"] == "path":
        sub = [[tuple(_pt(p) for p in cu) for cu in b] for b in d["subpaths"]]
        closed = [c if isinstance(c, bool) else _bad("booléen invalide") for c in d["closed"]]
        if len(closed) != len(sub) or any(len(cu) != 4 for b in sub for cu in b):
            raise ValueError("tracé invalide")
        return PathSource(sub, closed, _i(d["rgb"]), _params_in(d["params"]))
    raise ValueError(f"source inconnue : {d['type']}")


def _object_out(o: StitchObject) -> dict:
    return {"name": o.name, "visible": o.visible, "locked": o.locked, "dx": o.dx, "dy": o.dy, "angle": o.angle,
            "mirror_x": o.mirror_x, "mirror_y": o.mirror_y, "scale": o.scale, "pattern": _pattern_out(o.pattern),
            "base": _pattern_out(o.base) if o.base is not None else None, "source": _source_out(o.source),
            "trim_after": o.trim_after, "stop_after": o.stop_after}


def _object_in(d: dict) -> StitchObject:
    return StitchObject(_pattern_in(d["pattern"]), str(d["name"]), bool(d["visible"]), bool(d["locked"]),
                        _f(d["dx"]), _f(d["dy"]), _f(d["angle"]), bool(d["mirror_x"]), bool(d["mirror_y"]),
                        _source_in(d["source"]), _f(d["scale"]), _pattern_in(d["base"]) if d["base"] is not None else None,
                        bool(d.get("trim_after", True)), bool(d.get("stop_after", False)))


def _settings_in(d: dict) -> DocSettings:
    known = {f.name for f in fields(DocSettings)}
    s = replace(DocSettings(), **{k: v for k, v in d.items() if k in known})
    if s.fabric not in FABRICS or not isinstance(s.hat, bool) or not isinstance(s.overlaps, bool):
        raise ValueError("réglages du modèle invalides")
    if not 0 <= _f(s.connect_mm) <= 20 or not (s.cloth is None or 0 <= _i(s.cloth) <= 0xFFFFFF):
        raise ValueError("réglages du modèle invalides")
    if not (s.min_stitch_mm is None or 0.1 <= _f(s.min_stitch_mm) <= 1) or not isinstance(s.over_sewn, bool):
        raise ValueError("réglages du modèle invalides")
    return s


def save(doc: AtelierDoc, path: str | os.PathLike) -> None:
    """Écrit le projet (fichier temporaire puis remplacement : un échec ne détruit pas l'ancien fichier)."""
    data = {"format": FORMAT, "version": VERSION, "title": doc.title, "hoop_mm": list(doc.hoop_mm),
            "current": doc.current, "settings": asdict(doc.settings),
            "pages": [{"name": p.name, "objects": [_object_out(o) for o in p.objects]} for p in doc.pages]}
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix=".atelier-", suffix=".tmp", dir=os.path.dirname(os.path.abspath(path)))
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        umask = os.umask(0)
        os.umask(umask)
        os.chmod(tmp, 0o666 & ~umask)       # mkstemp crée en 0600 : droits habituels d'un fichier enregistré
        os.replace(tmp, path)
    except (OSError, TypeError, ValueError) as e:
        raise DocFileError(f"{E_SAVE} : {e}") from e
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)


def load(path: str | os.PathLike) -> AtelierDoc:
    """Lit un projet ; DocFileError (message en français) si le fichier est illisible, d'un autre format ou d'une version inconnue."""
    try:
        if os.path.getsize(path) > MAX_BYTES:
            raise DocFileError("Fichier trop volumineux pour un projet Atelier.")
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, UnicodeDecodeError, ValueError, RecursionError, OverflowError, MemoryError) as e:
        raise DocFileError(f"{E_UNREADABLE} : {e}") from e
    if not isinstance(d, dict) or d.get("format") != FORMAT:
        raise DocFileError("Ce fichier n'est pas un projet Atelier.")
    if d.get("version") != VERSION:
        raise DocFileError(f"{E_VERSION} : {d.get('version')}.")
    try:
        pages = [Page(str(p["name"]), [_object_in(o) for o in p["objects"]]) for p in d["pages"]]
        if not pages:
            raise ValueError("aucune page")
        hoop = (_f(d["hoop_mm"][0]), _f(d["hoop_mm"][1]))
        if hoop[0] <= 0 or hoop[1] <= 0:
            raise ValueError("cadre invalide")
        return AtelierDoc(str(d["title"]), pages, hoop, None, False, min(max(_i(d["current"]), 0), len(pages) - 1),
                          _settings_in(d["settings"]))
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, RecursionError, OverflowError, MemoryError) as e:
        raise DocFileError(f"{E_CORRUPT} : {e!r}") from e
