"""Reconnaissance visuelle locale (core/vision.py) ; tests d'inférence sautés si le modèle est absent."""
import numpy as np
import pytest
from PIL import Image, ImageDraw

from core import vision

needs_model = pytest.mark.skipif(not vision.available(), reason="modèle SigLIP absent")


def test_compose_input_shape_range_and_white_background():
    im = Image.new("RGBA", (300, 150), (0, 0, 0, 0))            # entièrement transparent -> blanc
    x = vision.compose_input(im)
    assert x.shape == (1, 3, 224, 224) and x.dtype == np.float32
    assert np.allclose(x, 1.0)                                  # blanc -> (1-0.5)/0.5
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 300, 150], fill=(0, 0, 0, 255))
    assert np.allclose(vision.compose_input(im)[0, :, 100, 100], -1.0)


def test_pack_unpack_float16_roundtrip():
    v = np.random.default_rng(1).normal(size=vision.EMBED_DIM).astype(np.float32)
    v /= np.linalg.norm(v)
    blob = vision.pack_embedding(v)
    assert len(blob) == vision.EMBED_DIM * 2
    back = vision.unpack_embedding(blob)
    assert abs(float(np.linalg.norm(back)) - 1) < 1e-5 and float(back @ v) > 0.9999
    with pytest.raises(ValueError):
        vision.unpack_embedding(b"\x00\x01")


def test_vocabulary_matches_embedding_dimension():
    voc = vision.load_vocabulary()
    assert voc.vectors.shape == (len(voc.labels), vision.EMBED_DIM)
    assert np.allclose(np.linalg.norm(voc.vectors, axis=1), 1.0, atol=1e-3)
    assert {l.key for l in voc.labels} >= vision.NEUTRAL_KEYS


def test_classify_rules_on_synthetic_embeddings():
    voc = vision.load_vocabulary()
    idx = {l.key: i for i, l in enumerate(voc.labels)}
    assert vision.classify(voc.vectors[idx["rabbit"]], 3, voc)[0][:3] == ("rabbit", "Lapin", "Animaux")
    assert vision.classify(voc.vectors[idx["lace doily"]], 3, voc) == []     # leurre en tête : rien
    out = vision.classify(voc.vectors[idx["rabbit"]] + 0.9 * voc.vectors[idx["dog"]], 5, voc)
    assert sum(1 for k, _, fam, _ in out if fam == "Animaux") <= 1            # un seul animal
    assert vision.classify(np.zeros(vision.EMBED_DIM, np.float32), 3, voc) == []


def test_missing_model_raises_clear_error(tmp_path):
    m = vision.VisionModel(tmp_path)
    with pytest.raises(vision.VisionError, match="introuvable"):
        m.embed(Image.new("RGB", (8, 8)))
    (tmp_path / vision.MODEL_FILE).write_bytes(b"corrompu")
    with pytest.raises(vision.VisionError, match="inutilisable"):
        vision.VisionModel(tmp_path).embed(Image.new("RGB", (8, 8)))


@needs_model
def test_embed_is_normalized_deterministic_and_releasable():
    img = Image.new("RGBA", (224, 224), (0, 0, 0, 0))
    ImageDraw.Draw(img).ellipse([40, 40, 184, 184], fill=(220, 40, 40, 255))
    m = vision.VisionModel(threads=2)
    a, b = m.embed(img), m.embed(img)
    assert a.shape == (vision.EMBED_DIM,) and a.dtype == np.float32
    assert abs(float(np.linalg.norm(a)) - 1) < 1e-4 and np.allclose(a, b, atol=1e-5)
    assert vision.classify(a, 3) == vision.classify(b, 3)                     # déterministe
    assert m.loaded
    m.release()
    assert not m.loaded
    assert np.allclose(m.embed(img), a, atol=1e-4)                            # rechargement à la demande
