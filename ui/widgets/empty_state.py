"""État vide (illustration au trait du design Lovable, « Glisser-déposer ») et surbrillance de dépôt."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from core.i18n import tr
from ui import style
from ui.theme import icons, illustrations, tokens as tk

def title_text() -> str:
    return tr("Glisser-déposer")


def subtitle_text() -> str:
    return tr("Glissez-déposez des dossiers de motifs sur cette fenêtre pour les ajouter.")


def text_no_library() -> str:
    return tr("Aucune bibliothèque.\nCréez-en une pour commencer.")


def text_no_folder() -> str:
    return tr("Aucun dossier source.\nAjoutez un dossier contenant vos motifs.")


def btn_no_library() -> str:
    return tr("Ajouter une bibliothèque")


def btn_no_folder() -> str:
    return tr("Ajouter un dossier…")


DEFAULT_GLYPHS = ("grid", "heart", "folder-plus")
ILLU_W = 92


class Pictos(QWidget):
    """Illustration au trait `assets/illustrations/<illustration>.svg` en couleur `disabled` ;
    à défaut, trois pictogrammes arrondis qui se chevauchent (estompés)."""

    def __init__(self, glyphs: tuple[str, str, str] = DEFAULT_GLYPHS, illustration: str = "library") -> None:
        super().__init__()
        self._t: tk.Tokens = tk.JOUR
        self._glyphs = glyphs
        self._illustration = illustration
        self.setFixedSize(QSize(230, 140))
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_tokens(self, t: tk.Tokens) -> None:
        self._t = t
        self.update()

    def paintEvent(self, _e) -> None:
        t = self._t
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        art = illustrations.pixmap(self._illustration, ILLU_W, t.disabled)
        if not art.isNull():
            p.drawPixmap(round((self.width() - ILLU_W) / 2), round((self.height() - ILLU_W) / 2), art)
            return
        cx, cy = self.width() / 2, self.height() / 2 + 4
        left, right, mid = self._glyphs
        for dx, dy, angle, fill, glyph in ((-62, 8, -11, 0.08, left), (62, 8, 11, 0.08, right),
                                           (0, 0, 0, 0.15, mid)):
            p.save()
            p.translate(cx + dx, cy + dy)
            p.rotate(angle)
            r = QRectF(-44, -44, 88, 88)
            p.setBrush(tk.mix(t.left_b, t.text2, fill))   # opaque : la pile se lit comme des cartes superposées
            pen = QPen(tk.alpha(t.text2, 0.38))
            pen.setWidthF(1.4)
            p.setPen(pen)
            p.drawRoundedRect(r, 20, 20)
            gp = icons.pixmap(glyph, t.text2, 36)
            p.setOpacity(0.7 if glyph == mid else 0.45)
            p.drawPixmap(int(-18), int(-18), gp)
            p.restore()


class EmptyState(QFrame):
    """Page « rien à afficher » : sans bibliothèque ou sans dossier source."""

    def __init__(self, glyphs: tuple[str, str, str] = DEFAULT_GLYPHS, illustration: str = "library") -> None:
        super().__init__()
        self.setProperty("role", "empty")
        self.pictos = Pictos(glyphs, illustration)
        self.title = QLabel(title_text())
        self.title.setProperty("role", "title")
        self.subtitle = QLabel(subtitle_text())
        self.subtitle.setProperty("role", "secondary")
        self.label = QLabel()                              # état précis (sans bibliothèque / sans dossier)
        self.label.setProperty("role", "secondary")
        self.button = QPushButton(btn_no_folder())
        self.button.setProperty("role", "primary")
        style.name(self.button, tr("Ajouter un dossier ou une bibliothèque"))
        for w in (self.title, self.subtitle, self.label):
            w.setAlignment(Qt.AlignmentFlag.AlignCenter)
            w.setWordWrap(True)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.addStretch(1)
        lay.addWidget(self.pictos, 0, Qt.AlignmentFlag.AlignCenter)
        lay.addSpacing(8)
        lay.addWidget(self.title, 0, Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.subtitle)
        lay.addSpacing(4)
        lay.addWidget(self.label)
        lay.addWidget(self.button, 0, Qt.AlignmentFlag.AlignCenter)
        lay.addStretch(1)
        self.set_mode(True)

    def set_mode(self, has_library: bool) -> None:
        self.label.setText(text_no_folder() if has_library else text_no_library())
        self.button.setText(btn_no_folder() if has_library else btn_no_library())

    def set_tokens(self, t: tk.Tokens) -> None:
        self.pictos.set_tokens(t)


class DropOverlay(QWidget):
    """Cadre en pointillés posé sur le centre pendant le survol d'un glisser-déposer (ne capte rien)."""

    def __init__(self, host: QWidget) -> None:
        super().__init__(host)
        self._t: tk.Tokens = tk.JOUR
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    def set_tokens(self, t: tk.Tokens) -> None:
        self._t = t
        self.update()

    def show_over(self, host: QWidget) -> None:
        self.setGeometry(host.rect())
        self.show()
        self.raise_()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(10, 10, -10, -10)
        p.setBrush(tk.alpha(self._t.accent, 0.10))
        pen = QPen(tk.alpha(self._t.accent, 0.85), 2.0, Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.drawRoundedRect(r, 16, 16)
