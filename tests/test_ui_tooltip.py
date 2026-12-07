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


def test_setting_disables_tooltips_and_persists(qtbot, ctx):
    from PySide6.QtGui import QHelpEvent
    from PySide6.QtCore import QEvent, QPoint
    from PySide6.QtWidgets import QPushButton
    from ui.widgets.settings.interface import KEY_TIPS, DisplayOptions
    f = tooltip.install()
    try:
        opts = DisplayOptions(ctx)
        qtbot.addWidget(opts)
        btn = QPushButton("x")
        btn.setToolTip("Aide")
        qtbot.addWidget(btn)
        ev = lambda: QHelpEvent(QEvent.Type.ToolTip, QPoint(2, 2), QPoint(2, 2))
        btn.show()
        assert opts.tips_switch.isChecked() and f.eventFilter(btn, ev()) is True and f._text == "Aide"
        f.hide()
        opts.tips_switch.setChecked(False)
        assert ctx.settings.get(KEY_TIPS) is True and f.eventFilter(btn, ev()) is True and not f._text   # avalé
        opts.reset()
        assert ctx.settings.get(KEY_TIPS) is None and f.eventFilter(btn, ev()) is True and f._text == "Aide"
    finally:
        tooltip.set_enabled(True)
        tooltip.uninstall()
