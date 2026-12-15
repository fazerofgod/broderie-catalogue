import pyembroidery
from PySide6.QtCore import Qt

from core.preview.playback import load_playback, playback_from_exp
from ui.widgets.stitch_player import StitchPlayer

# point, point, saut, coupe, changement de couleur, point
EXP = bytes([10, 0, 10, 0, 0x80, 0x04, 20, 0, 0x80, 0x80, 0, 0, 0x80, 0x01, 5, 0, 3, 0])


def test_exp_steps_in_order():
    pb = playback_from_exp(EXP)
    assert [s[0] for s in pb.steps] == ["stitch", "stitch", "jump", "trim", "color", "stitch"]
    assert [s[3] for s in pb.steps] == [0, 0, 0, 0, 1, 1]
    assert pb.stitched[-1] == 3 and pb.trims[-1] == 1 and len(pb.rgbs) == 2


def test_load_playback(tmp_path):
    f = tmp_path / "a.exp"
    f.write_bytes(EXP)
    assert load_playback(str(f)) is not None
    pat = pyembroidery.EmbPattern()
    pat.add_stitch_absolute(pyembroidery.STITCH, 0, 0)
    pat.add_stitch_absolute(pyembroidery.STITCH, 50, 0)
    pat.add_command(pyembroidery.END)
    pyembroidery.write(pat, str(tmp_path / "b.dst"))
    assert len(load_playback(str(tmp_path / "b.dst")).steps) == 2
    assert load_playback(str(tmp_path / "missing.exp")) is None


def test_player_slider_and_play(qtbot):
    w = StitchPlayer(playback_from_exp(EXP))
    qtbot.addWidget(w)
    w.resize(400, 300)
    w.show()
    w.slider.setValue(4)
    assert w.pos == 4 and "Point 2 / 3" in w.label.text()
    w.grab()
    w.slider.setValue(1)            # retour en arrière : repeint
    w.grab()
    w.toggle()
    assert w.playing
    qtbot.waitUntil(lambda: not w.playing, timeout=3000)
    assert w.pos == 6
    w.toggle()
    w.toggle()
    assert not w.playing
