"""Instrumentation de performance de l'Atelier, active seulement avec ATELIER_PERF=1 (sinon : objets neutres, aucun chronométrage).
Une ligne par action utilisateur, sur stderr et dans `atelier-perf.log` (dossier des journaux) :
    atelier-perf action=<nom> total_ms=<x.x> objects=<n> stitches=<n> steps=<étape>:<ms>x<appels>,... (6 plus coûteuses) [clé=valeur ...]
Les étapes sont inclusives (une étape imbriquée est aussi comptée dans son parent)."""
from __future__ import annotations

import os
import sys
import time
from contextlib import nullcontext

ENABLED = os.environ.get("ATELIER_PERF") == "1"
TOP = 6
_NOOP = nullcontext()
_pending: dict[str, float] = {}      # durées mesurées hors du fil de l'interface, versées à la prochaine action
_cur: dict | None = None            # action en cours : {"name", "t0", "steps": {étape: [ms, appels]}}


def _write(line: str) -> None:
    print(line, file=sys.stderr, flush=True)
    try:
        from core import paths
        d = paths.logs_dir()
        d.mkdir(parents=True, exist_ok=True)
        with open(d / "atelier-perf.log", "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


class _Step:
    def __init__(self, name: str, top: bool, doc=None, fields: dict | None = None) -> None:
        self.name, self.top, self.doc, self.fields = name, top, doc, fields

    def __enter__(self):
        global _cur
        if self.top and _cur is None:
            _cur = {"name": self.name, "t0": 0.0, "steps": {k: [v, 1] for k, v in _pending.items()}, "fields": self.fields or {}}
            _pending.clear()
        else:
            self.top = False
        self.t0 = time.perf_counter()

    def __exit__(self, *_exc) -> None:
        global _cur
        dt = (time.perf_counter() - self.t0) * 1000
        if self.top:
            c, _cur = _cur, None
            pages = getattr(self.doc, "page", None)
            objs = pages.objects if pages is not None else []
            n = sum(len(o.pattern.stitches) for o in objs)
            top = sorted(c["steps"].items(), key=lambda kv: -kv[1][0])[:TOP]
            _write(f"atelier-perf action={c['name']} total_ms={dt:.1f} objects={len(objs)} stitches={n} steps="
                   + ",".join(f"{k}:{v[0]:.1f}x{v[1]}" for k, v in top)
                   + "".join(f" {k}={v}" for k, v in c["fields"].items()))
        elif _cur is not None:
            s = _cur["steps"].setdefault(self.name, [0.0, 0])
            s[0] += dt
            s[1] += 1


def action(name: str, doc=None, fields: dict | None = None):
    """Action utilisateur (la plus externe journalise ; imbriquée, elle compte comme une étape). `doc` : AtelierDoc pour les totaux ;
    `fields` : paires clé=valeur ajoutées en fin de ligne."""
    return _Step(name, True, doc, fields) if ENABLED else _NOOP


def step(name: str):
    """Étape chronométrée de l'action en cours (ignorée hors action)."""
    return _Step(name, False) if ENABLED else _NOOP


def timed(name: str):
    """Décorateur équivalent à `with step(name)` ; renvoie la fonction elle-même quand l'instrumentation est coupée."""
    def deco(fn):
        if not ENABLED:
            return fn

        def wrapper(*a, **k):
            with _Step(name, False):
                return fn(*a, **k)
        wrapper.__name__, wrapper.__doc__ = fn.__name__, fn.__doc__
        return wrapper
    return deco


def add(name: str, ms: float) -> None:
    """Ajoute une durée déjà mesurée (ex. calcul en arrière-plan) à la prochaine action : mise en attente puis versée à l'action qui s'ouvre."""
    if ENABLED:
        _pending[name] = _pending.get(name, 0.0) + ms
