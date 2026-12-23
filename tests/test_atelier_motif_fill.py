"""Atelier : « Remplissage à motif » (type `motif` de ZigZag) avec la bibliothèque de motifs de départ."""
import pyembroidery as pe
import pytest

from core.atelier import docfile, scale
from core.atelier.digitize.params import (
    DISPLAY_ONLY,
    KIND_PARAMS,
    KINDS,
    TILE_KINDS,
    DigitizeParams,
    PathSource,
)
from core.atelier.digitize.swatches import SWATCHES
from core.atelier.document import StitchObject
from core.atelier.zigzag import tokens
from tests.test_ui_atelier_lot6 import needs_zigzag


def square(kind="motif", **stitch) -> StitchObject:
    """Carré plein de 30 mm (tracé, centré sur l'origine comme les objets de l'Atelier), sans points tant qu'il n'est pas régénéré."""
    c = [((0, 0), (10, 0), (20, 0), (30, 0)), ((30, 0), (30, 10), (30, 20), (30, 30)),
         ((30, 30), (20, 30), (10, 30), (0, 30)), ((0, 30), (0, 20), (0, 10), (0, 0))]
    src, _c = PathSource([c], [True], 0xCC3333, DigitizeParams(kind=kind, stitch=dict(stitch), outline=False)).centred()
    return StitchObject(pe.EmbPattern(), "carré", source=src)


def test_swatches_are_valid_motif_tokens():
    assert len(SWATCHES) == 48 and len({v for v, _l in SWATCHES}) == 48 and len({lb for _v, lb in SWATCHES}) == 48
    for value, _label in SWATCHES:
        pts = [tuple(map(float, p.split(":"))) for p in value.split("+")]
        assert len(pts) >= 2 and all(0 <= c <= 13 for p in pts for c in p)          # mm, coin haut-gauche à l'origine


def test_motif_is_a_real_kind_not_a_stub():
    assert "motif" in KINDS and "motif" in TILE_KINDS and "motif" not in DISPLAY_ONLY and "pattern_fill" not in TILE_KINDS
    assert [p.token for p in KIND_PARAMS["motif"]] == ["motif", "layout"]
    p = DigitizeParams(kind="motif", stitch={"motif": SWATCHES[4][0], "layout": "hex"})
    assert tokens(p) == f"motif motif={SWATCHES[4][0]} layout=hex"
    assert tokens(DigitizeParams(kind="motif")) == f"motif motif={SWATCHES[0][0]}"          # jamais de remplissage plein par défaut


def test_project_file_keeps_motif_and_rejects_unknown_swatch():
    p = docfile._params_in({"kind": "motif", "stitch": {"motif": SWATCHES[1][0], "layout": "grid"}})
    assert p.kind == "motif" and p.stitch["layout"] == "grid"
    with pytest.raises(ValueError):
        docfile._params_in({"kind": "motif", "stitch": {"motif": "0:0+999:999"}})


@needs_zigzag
def test_engine_sews_the_motif_in_running_stitch():
    plain, hearts = square("fill"), square(motif=SWATCHES[4][0])
    scale.restitch(plain, {"strict": True})
    scale.restitch(hearts, {"strict": True})
    n_plain, n_hearts = (o.pattern.count_stitch_commands(pe.STITCH) for o in (plain, hearts))
    assert 0 < n_hearts < n_plain / 3                       # des copies du motif au point droit, pas un tatami plein
    grid = square(motif=SWATCHES[4][0], layout="grid")
    scale.restitch(grid, {"strict": True})
    assert grid.pattern.stitches != hearts.pattern.stitches  # la disposition change le placement des copies
