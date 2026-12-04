"""Tailles de miniatures normalisées (clés du cache disque)."""
THUMB_SIZES = (128, 192, 256, 384, 512)
PREVIEW_SIZE = 768


def bucket(pixels: int) -> int:
    """Plus petite taille normalisée >= pixels (la plus grande si dépassement)."""
    for s in THUMB_SIZES:
        if s >= pixels:
            return s
    return THUMB_SIZES[-1]
