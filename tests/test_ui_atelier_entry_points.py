"""Points d'entrée vers l'Atelier : menu clic droit, panneau droit, aperçu, dépôt sur la barre latérale."""
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QPushButton

from core.i18n import tr
from ui import dialogs
from ui.state import SCOPE_ATELIER
from ui.widgets import motif_drag

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")
CP = Qt.DropAction.CopyAction


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(dialogs, "notify", lambda *a, **k: None)


def _drop(lib, item, ids):
    mime = motif_drag.encode(ids)               # référence gardée : l'évènement ne possède pas le QMimeData
    ev = QDropEvent(QPointF(lib.visualItemRect(item).center()), CP, mime,
                    Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    lib.dropEvent(ev)
    ev.mime = mime
    return ev


def test_menu_order(dwin):
    dwin.state.set_selection([dwin.grid.motifs.rows[0].id])
    acts = dwin.build_grid_menu().actions()
    assert acts.index(dwin.act_open_atelier) == acts.index(dwin.act_preview) + 1
    assert acts.index(dwin.act_reveal) == acts.index(dwin.act_open_atelier) + 1
    assert not dwin.act_open_atelier.icon().isNull()


def test_properties_button(dwin, monkeypatch):
    seen = []
    monkeypatch.setattr(dwin.atelier, "open_path", seen.append)
    dwin.state.set_selection([dwin.grid.motifs.rows[0].id])
    b = dwin.properties.atelier_btn
    assert b.text() == tr("Ouvrir dans l'Atelier") and not b.icon().isNull() and b.isEnabled()
    b.click()
    assert dwin.state.scope == SCOPE_ATELIER and len(seen) == 1


def test_preview_button_opens_and_closes(dwin, qtbot, monkeypatch):
    seen = []
    monkeypatch.setattr(dwin.atelier, "open_path", seen.append)
    m = dwin.grid.motifs.rows[0]
    dwin.open_preview(m.id)
    dlg = dwin.preview_dialog
    assert not dlg.atelier_btn.icon().isNull() and dlg.atelier_btn.isEnabled()
    dlg.atelier_btn.click()
    assert dwin.state.scope == SCOPE_ATELIER and len(seen) == 1 and not dlg.isVisible()


def test_drop_on_atelier_opens_motifs(dwin, qtbot, monkeypatch):
    seen = []
    monkeypatch.setattr(dwin.atelier, "open_path", seen.append)
    lib = dwin.library
    ids = [m.id for m in dwin.grid.motifs.rows[:2]]
    assert _drop(lib, lib.atelier_item, ids).isAccepted()
    qtbot.waitUntil(lambda: len(seen) == 2, timeout=3000)
    assert dwin.state.scope == SCOPE_ATELIER


def test_drop_on_relay_refused_when_key_not_detected(dwin):
    lib = dwin.library
    got = []
    lib.motifs_dropped_on_key.connect(got.append)
    ev = _drop(lib, lib.keyfiles_item, [dwin.grid.motifs.rows[0].id])
    assert not ev.isAccepted() and got == []
    motif_drag.notifier().started.emit()
    assert not lib._key_online()
    assert lib.atelier_item.flags() & Qt.ItemFlag.ItemIsEnabled
    motif_drag.notifier().ended.emit()


def test_drag_mode_dims_incompatible_and_restores(dwin):
    lib, tags = dwin.library, dwin.left_panel.sections["tags"]
    before = {it: it.flags() for it in map(lib.topLevelItem, range(lib.topLevelItemCount()))}
    motif_drag.notifier().started.emit()
    assert tags.graphicsEffect() is not None and not tags.isEnabled()
    assert lib.atelier_item.flags() & Qt.ItemFlag.ItemIsEnabled and lib.atelier_item not in lib._dimmed
    assert lib.all_item in lib._dimmed and not lib.all_item.flags() & Qt.ItemFlag.ItemIsEnabled
    lib.set_drop_hover(lib.atelier_item)
    assert lib._drop_item is lib.atelier_item
    motif_drag.notifier().ended.emit()
    assert tags.graphicsEffect() is None and tags.isEnabled()
    assert not lib._dimmed and lib._drop_item is None
    assert {it: it.flags() for it in before} == before


def test_drop_on_open_atelier_page_opens_motifs(dwin, qtbot, monkeypatch):
    """Motif glissé directement sur l'Atelier ouvert (canevas) : le canevas l'ignore, la page l'ouvre."""
    from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent
    from PySide6.QtWidgets import QApplication
    seen = []
    monkeypatch.setattr(dwin.atelier, "open_path", seen.append)
    dwin.state.set_scope(SCOPE_ATELIER)
    dwin.show()
    qtbot.waitExposed(dwin)
    vp = dwin.atelier.view.viewport()
    pos = vp.rect().center()
    mime = motif_drag.encode([dwin.grid.motifs.rows[0].id])
    for cls in (QDragEnterEvent, QDragMoveEvent):
        ev = cls(pos, CP, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(vp, ev)
        assert ev.isAccepted(), cls.__name__
    drop = QDropEvent(QPointF(pos), CP, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(vp, drop)
    assert drop.isAccepted()
    qtbot.waitUntil(lambda: len(seen) == 1, timeout=3000)


def test_atelier_page_refuses_foreign_drops(dwin):
    from PySide6.QtCore import QMimeData
    mime = QMimeData()
    mime.setText("pas un motif")
    ev = QDropEvent(QPointF(5, 5), CP, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    dwin.atelier.dropEvent(ev)
    assert not ev.isAccepted()
