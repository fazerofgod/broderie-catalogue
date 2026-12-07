"""Orientation automatique d'un motif : détecter son « haut » parmi les 4 quarts de tour (sans Qt).

Principe : le motif est rendu sur fond blanc dans ses 4 rotations (0, 90, 180, 270° horaires), chaque
rendu passe dans SigLIP local (`core.vision`, 4 inférences). Deux estimateurs :

1. « head » (défaut s'il est présent) : une tête linéaire softmax (768 x 4, `orientation_head.npz` dans
   le dossier du modèle) prédit, pour chaque rendu, combien de quarts de tour horaires il faut pour le
   remettre à l'endroit ; les 4 prédictions (rendus tournés) sont fusionnées par somme de log-probabilités
   (« test-time augmentation »), d'où une probabilité par réponse. Entraînée sur des rendus de motifs
   réels supposés à l'endroit (voir `fit_head`).
2. « label » (repli sans tête) : rotation dont le meilleur libellé non abstrait de `vision` a le meilleur
   cosinus, avec marge minimale sur la rotation 0. MESURÉ PEU FIABLE (proche du hasard) : confiance
   plafonnée à 0,5.

Convention : `quarter_turns` = nombre de quarts de tour HORAIRES à appliquer au motif donné pour qu'il soit
à l'endroit (compatible `core.rotate.rotate_design`). Sous le seuil de confiance : 0 (ne rien tourner) et
confiance basse. Modèle absent ou en erreur : (0, 0.0). Ne lève jamais.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

import numpy as np
from PIL import Image

from core import vision
from core.formats.design import Design
from core.i18n import tr
from core.logging_setup import get_logger

log = get_logger("orientation")

HEAD_FILE = "orientation_head.npz"
RENDER_SIZE = 224
DEFAULT_THRESHOLD = 0.6          # probabilité minimale (méthode head) ; mesure : voir rapport d'implémentation
LABEL_MARGIN = 0.02              # écart de cosinus minimal vs la rotation 0 (méthode label)
LABEL_MAX_CONFIDENCE = 0.5


@dataclass(frozen=True)
class OrientationGuess:
    quarter_turns: int                                  # 0..3 : quarts de tour horaires à appliquer
    confidence: float                                   # 0..1 (probabilité de la réponse la plus probable)
    scores_by_turn: dict[int, float] = field(default_factory=dict)   # score/probabilité de chaque réponse 0..3
    method: str = "none"                                # head | label | none
    reason: str = ""
    elapsed_s: float = 0.0

    @property
    def decided(self) -> bool:
        """Vrai si une rotation non nulle est proposée avec une confiance suffisante."""
        return self.quarter_turns != 0


def _none() -> OrientationGuess:
    return OrientationGuess(0, 0.0, {}, "none", tr("modèle de reconnaissance indisponible"))


_head_cache: dict[str, tuple[float, tuple[np.ndarray, np.ndarray] | None]] = {}


def head_path(directory: Path | None = None) -> Path:
    return (directory or vision.model_dir()) / HEAD_FILE


def load_head(directory: Path | None = None) -> tuple[np.ndarray, np.ndarray] | None:
    """(W 768x4, b 4) ou None si absente / incompatible avec `vision.EMBED_VERSION`."""
    p = head_path(directory)
    try:
        mtime = p.stat().st_mtime
    except OSError:
        return None
    hit = _head_cache.get(str(p))
    if hit and hit[0] == mtime:
        return hit[1]
    head = None
    try:
        with np.load(p, allow_pickle=False) as z:
            w, b = z["W"].astype(np.float32), z["b"].astype(np.float32)
            ver = str(z["embed_version"]) if "embed_version" in z else ""
        if w.shape == (vision.EMBED_DIM, 4) and b.shape == (4,) and ver == vision.EMBED_VERSION:
            head = (w, b)
        else:
            log.warning("Tête d'orientation incompatible : ignorée")
    except (OSError, ValueError, KeyError):
        log.warning("Tête d'orientation illisible : ignorée")
    _head_cache[str(p)] = (mtime, head)
    return head


# --- rendu ---------------------------------------------------------------------------------------
def _flatten(img: Image.Image) -> Image.Image:
    rgba = img.convert("RGBA")
    bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    bg.alpha_composite(rgba)
    return bg.convert("RGB")


def turn_images(source: "Design | Image.Image | str | Path") -> list[Image.Image]:
    """Les 4 rendus (fond blanc) du motif tourné de 0, 1, 2, 3 quarts de tour horaires ; [] si rien à rendre."""
    if isinstance(source, (str, Path)):
        from core.formats.reader import read_design
        source = read_design(source)
    if isinstance(source, Image.Image):
        base = _flatten(source)
        return [base if k == 0 else base.rotate(-90 * k, expand=True) for k in range(4)]
    from core.preview.renderer import render_design
    from core.rotate import rotate_design
    if not isinstance(source, Design) or not source.ok or source.bounds is None:
        return []
    cols = [c.rgb if c is not None else 0x333333 for c in source.colors] or [0x333333]
    out = []
    for k in range(4):
        img = render_design(rotate_design(source, k) if k else source, cols, size=RENDER_SIZE)
        if img is None:
            return []
        out.append(_flatten(img))
    return out


def embed_turns(source, model: "vision.VisionModel | None" = None) -> np.ndarray | None:
    """Embeddings (4, 768) des 4 rotations ; None si rien à rendre."""
    imgs = turn_images(source)
    if not imgs:
        return None
    m = model or vision.get_model()
    return np.stack([m.embed(im) for im in imgs])


# --- décision ------------------------------------------------------------------------------------
def _log_softmax(z: np.ndarray) -> np.ndarray:
    z = z - z.max(axis=-1, keepdims=True)
    return z - np.log(np.exp(z).sum(axis=-1, keepdims=True))


def head_probabilities(embeddings: np.ndarray, head: tuple[np.ndarray, np.ndarray]) -> np.ndarray:
    """Probabilité de chaque réponse a (0..3 quarts de tour à appliquer au motif DONNÉ), (4,).

    Le rendu k (motif tourné de k) prédit c = quarts restants ; la réponse totale vaut (k + c) % 4."""
    w, b = head
    logp = _log_softmax(np.asarray(embeddings, dtype=np.float32) @ w + b)      # (4 rendus, 4 classes)
    total = np.array([sum(logp[k, (a - k) % 4] for k in range(4)) for a in range(4)])
    p = np.exp(total - total.max())
    return p / p.sum()


def _label_scores(embeddings: np.ndarray) -> np.ndarray:
    voc = vision.get_vocabulary()
    keep = np.array([lab.key not in vision.NEUTRAL_KEYS for lab in voc.labels])
    # rendu a = motif tourné de a quarts : s'il est reconnu le plus nettement, la réponse est a
    return (embeddings @ voc.vectors.T)[:, keep].max(axis=1)


def decide(embeddings: np.ndarray, *, threshold: float = DEFAULT_THRESHOLD,
           head: tuple[np.ndarray, np.ndarray] | None = None) -> OrientationGuess:
    """Décision à partir des 4 embeddings (sans inférence) ; utile pour mesurer/ajuster le seuil."""
    if head is not None:
        p = head_probabilities(embeddings, head)
        best = int(np.argmax(p))
        conf = float(p[best])
        scores = {a: float(p[a]) for a in range(4)}
        if best == 0:
            return OrientationGuess(0, conf, scores, "head", tr("motif jugé à l'endroit"))
        if conf < threshold:
            return OrientationGuess(0, conf, scores, "head", tr("confiance insuffisante : rien n'est tourné"))
        return OrientationGuess(best, conf, scores, "head", tr("haut du motif détecté ({deg}° horaire)", deg=best * 90))
    s = _label_scores(embeddings)
    best = int(np.argmax(s))
    margin = float(s[best] - s[0])
    scores = {a: float(s[a]) for a in range(4)}
    if best == 0 or margin < LABEL_MARGIN:
        return OrientationGuess(0, min(LABEL_MAX_CONFIDENCE, margin / 0.04) if best else 0.0, scores,
                                "label", tr("rien de net : rien n'est tourné"))
    return OrientationGuess(best, min(LABEL_MAX_CONFIDENCE, margin / 0.04), scores, "label",
                            tr("estimation par libellés (peu fiable)"))


def suggest_orientation(design_or_image, model: "vision.VisionModel | None" = None, *,
                        threshold: float = DEFAULT_THRESHOLD, name: str | None = None) -> OrientationGuess:
    """Quarts de tour horaires à appliquer pour remettre le motif à l'endroit, avec confiance.

    `design_or_image` : `Design`, image PIL ou chemin. `model` : `VisionModel` (défaut : modèle partagé,
    2 threads ; un `VisionModel(threads=8)` est ~4x plus rapide). `name` est réservé : aucun indice tiré du
    nom n'est utilisé (les motifs lettres/traits restent non fiables, voir le rapport)."""
    t0 = time.perf_counter()
    try:
        if model is None and not vision.available():
            return _none()
        emb = embed_turns(design_or_image, model)
        if emb is None:
            return OrientationGuess(0, 0.0, {}, "none", tr("rien à analyser"), time.perf_counter() - t0)
        g = decide(emb, threshold=threshold, head=load_head())
        return OrientationGuess(g.quarter_turns, g.confidence, g.scores_by_turn, g.method, g.reason,
                                time.perf_counter() - t0)
    except vision.VisionError as exc:
        return OrientationGuess(0, 0.0, {}, "none", str(exc), time.perf_counter() - t0)
    except Exception as exc:  # noqa: BLE001 - jamais d'exception vers l'appelant (suggestion facultative)
        log.warning("Orientation automatique impossible (%s)", type(exc).__name__)
        return OrientationGuess(0, 0.0, {}, "none", tr("analyse impossible"), time.perf_counter() - t0)


# --- entraînement (hors exécution) ---------------------------------------------------------------
def fit_head(embeddings_by_turn: Sequence[np.ndarray], lam: float = 1e-4, iters: int = 1500,
             lr: float = 1.0) -> tuple[np.ndarray, np.ndarray]:
    """Apprend la tête (W, b) : chaque élément est (4, 768) = embeddings d'un motif À L'ENDROIT tourné de
    0..3 quarts (`embed_turns`). Régression softmax L2, descente de gradient. Enregistrer avec
    `np.savez(head_path(), W=W, b=b, embed_version=vision.EMBED_VERSION)`."""
    x = np.array([e[j] for e in embeddings_by_turn for j in range(4)], dtype=np.float64)
    y = np.array([(4 - j) % 4 for _ in embeddings_by_turn for j in range(4)])
    n, d = x.shape
    w, b, yo = np.zeros((d, 4)), np.zeros(4), np.eye(4)[y]
    for _ in range(iters):
        z = x @ w + b
        z -= z.max(1, keepdims=True)
        p = np.exp(z)
        p /= p.sum(1, keepdims=True)
        g = (p - yo) / n
        w -= lr * (x.T @ g + lam * w)
        b -= lr * g.sum(0)
    return w.astype(np.float32), b.astype(np.float32)
