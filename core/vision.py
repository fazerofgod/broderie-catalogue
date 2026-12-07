"""Reconnaissance visuelle locale zero-shot (SigLIP base patch16-224 quantifié) — sans Qt, sans réseau.

Le modèle image (`vision_model_quantized.onnx`) produit un vecteur de 768 dimensions ; le vocabulaire
(`labels.npz` + `labels.json`) contient les vecteurs texte déjà calculés (outil hors exécution :
`scripts/build_vision_labels.py`). Le classement se fait par cosinus (pas de `logit_scale`/`logit_bias`
embarqués) avec seuil absolu + marge sur le 2e candidat, calibrés sur des rendus réels.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import NamedTuple

import numpy as np
from PIL import Image

from core import paths
from core.i18n import tr
from core.logging_setup import get_logger

log = get_logger("vision")

INPUT_SIZE = 224
EMBED_DIM = 768
MODEL_FILE = "vision_model_quantized.onnx"
#: Version de l'espace d'embedding (invalide `pattern_vision.embedding` si le modèle/prétraitement change).
EMBED_VERSION = "siglip-b16-224-q-1"

#: Seuils calibrés sur ~66 rendus (corpus de démo + EXP réels, cf. rapport) : cosinus image/texte
#: minimal, et écart minimal avec le meilleur libellé suivant d'une AUTRE famille.
MIN_SCORE = 0.08
MIN_MARGIN = 0.015
#: Sensibilité réglable (Paramètres › Tags automatiques) : (score minimal, écart minimal). « normale »
#: reprend les seuils calibrés ci-dessus ; « prudente » propose moins, « large » davantage.
SENSITIVITY = {"prudente": (0.10, 0.025), "normale": (MIN_SCORE, MIN_MARGIN), "large": (0.065, 0.008)}
DEFAULT_SENSITIVITY = "normale"
#: Recherche visuelle (barre de recherche) : plus permissive que l'auto-tag. Un motif est retenu pour un
#: libellé si son cosinus >= SEARCH_MIN_SCORE ET s'il est à moins de SEARCH_MARGIN du meilleur libellé du
#: motif (critère relatif : les libellés n'ont pas tous la même échelle de cosinus). Calibré sur ~4 000
#: empreintes réelles (cf. rapport) : meilleur rappel/précision qu'un seuil absolu seul.
SEARCH_MIN_SCORE = 0.05
SEARCH_MARGIN = 0.015


def thresholds(sensitivity: str | None) -> tuple[float, float]:
    """(score minimal, écart minimal) d'une sensibilité ; valeur inconnue ou None : « normale »."""
    return SENSITIVITY.get(sensitivity or DEFAULT_SENSITIVITY, SENSITIVITY[DEFAULT_SENSITIVITY])
#: Familles « exclusives » : au plus un libellé retenu (un seul animal, un seul fruit...).
EXCLUSIVE_FAMILIES = frozenset({
    "Animaux", "Plantes et fleurs", "Personnages", "Bâtiments", "Vêtements et accessoires",
    "Fêtes", "Nourriture", "Véhicules", "Maison",
})
#: Libellés « leurres » (abstraits / ornementaux / lettres) : ils participent au classement mais ne sont
#: jamais proposés ; s'ils arrivent en tête, le motif est jugé abstrait et RIEN n'est tagué. Mesuré : sur
#: les alphabets ornés, « lace doily » arrive en tête à 0,11-0,15 (faux positif sinon) ; les lettres sont
#: taguées par le nom de fichier (core/autotags.py), pas par la vision.
NEUTRAL_KEYS = frozenset({
    "lace doily", "frame", "decorative border", "geometric pattern", "quilt block", "circle",
    "mandala", "cross", "letter", "monogram", "number", "alphabet", "lettering",
})


class VisionError(Exception):
    """Modèle absent, corrompu ou inutilisable (message en français)."""


class Label(NamedTuple):
    key: str
    fr: str
    family: str


class VisionResult(NamedTuple):
    key: str
    fr: str
    family: str
    score: float


def model_dir() -> Path:
    return paths.resource_path("assets", "models", "siglip")


def available(directory: Path | None = None) -> bool:
    d = directory or model_dir()
    return all((d / n).is_file() for n in (MODEL_FILE, "labels.npz", "labels.json"))


def pack_embedding(vec: np.ndarray) -> bytes:
    """Vecteur -> float16 (1536 octets) pour `pattern_vision.embedding`."""
    return np.asarray(vec, dtype=np.float32).reshape(-1).astype(np.float16).tobytes()


def unpack_embedding(blob: bytes) -> np.ndarray:
    """float16 -> float32 L2-normalisé ; ValueError si la taille est inattendue."""
    v = np.frombuffer(blob, dtype=np.float16).astype(np.float32)
    if v.shape[0] != EMBED_DIM:
        raise ValueError("Empreinte visuelle de taille inattendue.")
    n = float(np.linalg.norm(v))
    return v / n if n > 0 else v


def compose_input(image: Image.Image) -> np.ndarray:
    """Image PIL (RGBA/RGB/L) -> tenseur float32 (1, 3, 224, 224) : fond blanc, bicubique, (x-0.5)/0.5."""
    im = image
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        bg.alpha_composite(im)
        im = bg
    im = im.convert("RGB")
    if im.size != (INPUT_SIZE, INPUT_SIZE):
        # Carré : le dessin est centré sur fond blanc (pas de déformation).
        w, h = im.size
        side = max(w, h)
        if w != h:
            sq = Image.new("RGB", (side, side), (255, 255, 255))
            sq.paste(im, ((side - w) // 2, (side - h) // 2))
            im = sq
        im = im.resize((INPUT_SIZE, INPUT_SIZE), Image.BICUBIC)
    a = np.asarray(im, dtype=np.float32) / 255.0
    a = (a - 0.5) / 0.5
    return np.ascontiguousarray(a.transpose(2, 0, 1)[None])


class Vocabulary:
    def __init__(self, labels: list[Label], vectors: np.ndarray, version: int) -> None:
        self.labels = labels
        self.vectors = vectors
        self.version = version


def load_vocabulary(directory: Path | None = None) -> Vocabulary:
    d = directory or model_dir()
    try:
        meta = json.loads((d / "labels.json").read_text(encoding="utf-8"))
        vectors = np.load(d / "labels.npz")["vectors"].astype(np.float32)
        labels = [Label(x["key"], x["fr"], x["family"]) for x in meta["labels"]]
    except (OSError, ValueError, KeyError) as exc:
        raise VisionError(tr("Vocabulaire visuel illisible : {reason}", reason=exc)) from exc
    if vectors.ndim != 2 or vectors.shape[0] != len(labels) or vectors.shape[1] != EMBED_DIM:
        raise VisionError(tr("Vocabulaire visuel incohérent (dimensions)."))
    return Vocabulary(labels, vectors, int(meta.get("version", 1)))


class VisionModel:
    """Session ONNX paresseuse et libérable ; thread-safe."""

    def __init__(self, directory: Path | None = None, threads: int = 2) -> None:
        self._dir = directory or model_dir()
        self._threads = threads
        self._session = None
        self._input = ""
        self._output = ""
        self._lock = threading.Lock()

    @property
    def loaded(self) -> bool:
        return self._session is not None

    def _ensure(self):
        if self._session is not None:
            return self._session
        path = self._dir / MODEL_FILE
        if not path.is_file():
            raise VisionError(tr("Modèle de reconnaissance visuelle introuvable."))
        try:
            import onnxruntime as ort
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = self._threads
            opts.log_severity_level = 3
            sess = ort.InferenceSession(str(path), sess_options=opts, providers=["CPUExecutionProvider"])
            self._input = sess.get_inputs()[0].name
            names = [o.name for o in sess.get_outputs()]
            self._output = "pooler_output" if "pooler_output" in names else names[-1]
        except Exception as exc:     # fichier corrompu, onnxruntime absent...
            raise VisionError(tr("Modèle de reconnaissance visuelle inutilisable : {reason}", reason=exc)) from exc
        self._session = sess
        return sess

    def embed(self, image: Image.Image) -> np.ndarray:
        """Vecteur (768,) float32 L2-normalisé."""
        with self._lock:
            sess = self._ensure()
            try:
                out = sess.run([self._output], {self._input: compose_input(image)})[0]
            except Exception as exc:
                raise VisionError(tr("Échec de l'inférence : {reason}", reason=exc)) from exc
        v = np.asarray(out, dtype=np.float32).reshape(-1)
        n = float(np.linalg.norm(v))
        return v / n if n > 0 else v

    def release(self) -> None:
        with self._lock:
            self._session = None


_model: VisionModel | None = None
_vocab: Vocabulary | None = None
_glock = threading.Lock()


def get_model() -> VisionModel:
    global _model
    with _glock:
        if _model is None:
            _model = VisionModel()
        return _model


def get_vocabulary() -> Vocabulary:
    global _vocab
    with _glock:
        if _vocab is None:
            _vocab = load_vocabulary()
        return _vocab


def release() -> None:
    """Libère la session ONNX (~100 Mo) ; rechargée à la demande."""
    global _model
    with _glock:
        if _model is not None:
            _model.release()


def embed(image: Image.Image) -> np.ndarray:
    return get_model().embed(image)


def _ranked(embedding: np.ndarray, vocab: Vocabulary | None):
    """(vocabulaire, scores cosinus, indices triés du meilleur au moins bon)."""
    voc = vocab or get_vocabulary()
    emb = np.asarray(embedding, dtype=np.float32).reshape(-1)
    n = float(np.linalg.norm(emb))
    if n > 0:
        emb = emb / n
    scores = voc.vectors @ emb
    return voc, scores, [int(i) for i in np.argsort(-scores, kind="stable")]


def best(embedding: np.ndarray, vocab: Vocabulary | None = None) -> tuple[str, str, float, bool] | None:
    """Meilleur libellé global `(fr, famille, score, neutre?)` (neutre : leurre = motif abstrait)."""
    voc, scores, order = _ranked(embedding, vocab)
    if not order:
        return None
    lab = voc.labels[order[0]]
    return lab.fr, lab.family, float(scores[order[0]]), lab.key in NEUTRAL_KEYS


def classify(embedding: np.ndarray, top_k: int = 5, vocab: Vocabulary | None = None,
             min_score: float = MIN_SCORE, min_margin: float = MIN_MARGIN) -> list[tuple[str, str, str, float]]:
    """Libellés retenus `(key, fr, family, score cosinus)`, meilleur d'abord (au plus `top_k`).

    Règles : le meilleur libellé global ne doit pas être un leurre (abstrait) ; un libellé est retenu si
    score >= `min_score` et s'il devance d'au moins `min_margin` le meilleur libellé suivant d'une autre
    famille ; au plus un libellé par famille exclusive.
    """
    voc, scores, order = _ranked(embedding, vocab)
    if not order or voc.labels[order[0]].key in NEUTRAL_KEYS:
        return []
    out: list[tuple[str, str, str, float]] = []
    seen: set[str] = set()
    for rank, i in enumerate(order):
        sc = float(scores[i])
        if sc < min_score or len(out) >= top_k:
            break
        lab = voc.labels[i]
        if lab.key in NEUTRAL_KEYS or (lab.family in EXCLUSIVE_FAMILIES and lab.family in seen):
            continue
        nxt = next((float(scores[j]) for j in order[rank + 1:] if voc.labels[j].family != lab.family), -1.0)
        if sc - nxt < min_margin:
            continue
        out.append((lab.key, lab.fr, lab.family, sc))
        seen.add(lab.family)
    return out


# --- recherche par empreintes stockées (aucune inférence) ---------------------------------------------
class EmbeddingIndex:
    """Empreintes d'une base en mémoire : cosinus avec chaque libellé du vocabulaire, calculés une fois."""

    def __init__(self, fingerprint: tuple, ids: np.ndarray, scores: np.ndarray, vocab: Vocabulary) -> None:
        self.fingerprint = fingerprint
        self.ids = ids                                  # (n,) pattern_id
        self.scores = scores                            # (n, n_labels) cosinus empreinte/libellé
        self.best = scores.max(axis=1) if scores.size else np.zeros(0, np.float32)
        self.vocab = vocab


_index_cache: dict[str, EmbeddingIndex] = {}
_index_lock = threading.Lock()
#: Empreinte de la table : nombre, tailles, dernier calcul et somme de contrôle de quelques octets.
_FINGERPRINT_SQL = (
    "SELECT count(*), total(length(embedding)), coalesce(max(computed_at), ''), total(pattern_id), "
    "total(unicode(CAST(substr(embedding, 2, 1) AS TEXT)) + 3 * unicode(CAST(substr(embedding, 6, 1) AS TEXT)) "
    "+ 7 * unicode(CAST(substr(embedding, 1000, 1) AS TEXT)) + 11 * unicode(CAST(substr(embedding, 1534, 1) AS TEXT))) "
    "FROM pattern_vision WHERE version=?")


def embedding_index(conn, key: str, vocab: Vocabulary | None = None) -> EmbeddingIndex:
    """Index des empreintes de la base `key` (chemin), rechargé seulement si `pattern_vision` a changé."""
    voc = vocab or get_vocabulary()
    fp = (tuple(conn.execute(_FINGERPRINT_SQL, (EMBED_VERSION,)).fetchone()), id(voc))
    with _index_lock:
        cur = _index_cache.get(key)
        if cur is not None and cur.fingerprint == fp:
            return cur
    ids, blobs = [], []
    for r in conn.execute("SELECT pattern_id, embedding FROM pattern_vision WHERE version=? "
                          "AND length(embedding)=?", (EMBED_VERSION, EMBED_DIM * 2)):
        ids.append(r[0])
        blobs.append(r[1])
    if blobs:
        mat = np.frombuffer(b"".join(blobs), dtype=np.float16).astype(np.float32).reshape(len(blobs), EMBED_DIM)
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        mat /= np.where(norms > 0, norms, 1.0)
        lab = voc.vectors / np.maximum(np.linalg.norm(voc.vectors, axis=1, keepdims=True), 1e-9)
        scores = (mat @ lab.T).astype(np.float32)
    else:
        scores = np.zeros((0, len(voc.labels)), np.float32)
    idx = EmbeddingIndex(fp, np.asarray(ids, dtype=np.int64), scores, voc)
    with _index_lock:
        _index_cache[key] = idx
    return idx


def search_ids(conn, key: str, label_keys, vocab: Vocabulary | None = None,
               min_score: float = SEARCH_MIN_SCORE, margin: float = SEARCH_MARGIN) -> dict[int, float]:
    """`{pattern_id: cosinus}` des motifs dont l'empreinte stockée correspond à l'un des libellés `label_keys`
    (clés anglaises de labels.json). Vide si le vocabulaire est absent ou si aucune clé ne correspond."""
    try:
        idx = embedding_index(conn, key, vocab)
    except VisionError:
        return {}
    pos = {l.key: i for i, l in enumerate(idx.vocab.labels)}
    cols = [pos[k] for k in label_keys if k in pos]
    if not cols or not len(idx.ids):
        return {}
    sc = idx.scores[:, cols].max(axis=1)
    hit = np.nonzero((sc >= min_score) & (sc >= idx.best - margin))[0]
    return {int(idx.ids[i]): float(sc[i]) for i in hit}
