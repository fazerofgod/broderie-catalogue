"""Infobulle enchaînée : sans fondu si la précédente s'est fermée il y a moins de 0,5 s."""
from PySide6.QtCore import QRect

from ui import anim
from ui.widgets import tooltip


def test_chained_tooltip_appears_without_fade(qapp):
    anim.set_enabled(True)
    try:
        b = tooltip.TipBubble()
        b.set_text("Un")
        anchor = QRect(100, 100, 20, 20)
        b.popup(anchor, anchor.center())
        assert b.windowOpacity() < 1.0                       # première ouverture : fondu
        b.dismiss()
        b.popup(anchor, anchor.center())
        assert b.windowOpacity() == 1.0 and b._anim is None  # enchaînée : opacité pleine tout de suite
        b.dismiss()
        b._closed_at -= tooltip.CHAIN_S + 0.1
        b.popup(anchor, anchor.center())
        assert b.windowOpacity() < 1.0                       # trop tard : fondu de nouveau
        b.dismiss()
    finally:
        anim.set_enabled(None)
