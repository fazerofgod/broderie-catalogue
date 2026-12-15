"""Numériseur interne : image -> Bézier -> points de broderie (Python + numpy + Pillow)."""
from core.atelier.digitize.assemble import digitize, stitch, stitch_polygons, vectorize
from core.atelier.digitize.params import DigitizeParams, LetteringSource, Region, VectorSource

__all__ = ["DigitizeParams", "LetteringSource", "Region", "VectorSource", "vectorize", "stitch", "stitch_polygons",
           "digitize"]
