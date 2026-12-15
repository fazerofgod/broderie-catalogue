"""L'en-tête de la grille défile avec elle (non docké) : molette = repli d'abord, retour en haut = dépliage."""
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication, QLabel, QListWidget, QVBoxLayout, QWidget

from ui.widgets.collapsing_header import CollapsingHeader


def _wheel(view, dy):
    e = QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(0, dy), QPoint(0, 0), Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(view.viewport(), e)


def test_header_collapses_before_content_and_reopens_at_top(qtbot):
    host = QWidget()
    lay = QVBoxLayout(host)
    head = QLabel("Ma bibliothèque\nTous les motifs")
    view = QListWidget()
    view.addItems([f"motif {i}" for i in range(300)])
    lay.addWidget(head)
    lay.addWidget(view)
    qtbot.addWidget(host)
    host.resize(300, 400)
    host.show()
    ch = CollapsingHeader(head, view)
    full = ch.full()
    assert full > 0 and ch.shown() == full
    _wheel(view, -10)                                   # vers le bas : l'en-tête se replie, la liste ne bouge pas
    assert ch.shown() == full - 10 and view.verticalScrollBar().value() == 0
    _wheel(view, -1000)
    assert ch.shown() == 0
    view.verticalScrollBar().setValue(50)
    view.verticalScrollBar().setValue(0)                 # revenu en haut : dépliée
    assert ch.shown() == full
    view.verticalScrollBar().setValue(30)                # barre / clavier : repli d'un coup
    assert ch.shown() == 0
