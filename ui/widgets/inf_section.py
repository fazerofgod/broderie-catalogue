"""Sous-section « Fils (.INF) » du panneau Propriétés : état du .INF et séquence des fils (ordre de couture)."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QFontMetrics, QPainter
from PySide6.QtWidgets import QLabel, QSizePolicy, QToolButton, QVBoxLayout, QWidget

from core.i18n import tr, trn
from core.inf import INVALID, OK, InfInfo, InfThread
from ui import anim, style
from ui.theme import icons, tokens as tk

COLLAPSE_OVER = 0                   # au-delà, la liste des fils est repliée par défaut (0 : toujours)
ROW_H, NUM_W, DOT = 22, 24, 12
ROW_H2 = 38                         # ligne à deux étages (nom ; marque · référence)


def thread_label(t: InfThread) -> str:
    return t.name or t.hex


def thread_detail(t: InfThread) -> str:
    """Marque + code en secondaire (« Isacord 1176 ») ; vide si le fichier ne les donne pas."""
    return " ".join(x for x in (t.brand, t.ref) if x)


def detail_line(t: InfThread) -> str:
    """Second étage : « marque · référence »."""
    return " · ".join(x for x in (t.brand, t.ref) if x)


def status_text(info: InfInfo | None, fallback: str) -> tuple[str, str]:
    """(texte, rôle de style) de l'état : « secondary » si tout va bien, « warning » sinon."""
    if info is None:
        return fallback, "secondary"
    if info.status == INVALID:
        return tr(".INF illisible : {reason}", reason=info.error or tr("contenu non reconnu")), "warning"
    if info.status == OK:
        return tr(".INF présent"), "secondary"
    return tr(".INF incomplet : {reason}", reason=" ".join(info.warnings) or tr("lecture partielle")), "warning"


class ThreadRow(QWidget):
    """Un fil : n° d'ordre, pastille, nom (ou hex), marque + code. Dessiné d'un trait (net en Retina)."""

    def __init__(self, thread: InfThread, t: tk.Tokens) -> None:
        super().__init__()
        self._th, self._t = thread, t
        detail = thread_detail(thread)
        self.setFixedHeight(ROW_H2 if detail else ROW_H)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setToolTip(f"{thread.index}. {thread_label(thread)} · {thread.hex}" + (f" · {detail}" if detail else ""))
        style.name(self, tr("Fil {index} : {name}", index=thread.index, name=thread_label(thread)) + (f", {detail}" if detail else ""))

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t, th = self._t, self._th
        fm = QFontMetrics(self.font())
        cy = self.height() / 2
        p.setPen(tk.qcolor(t.text2))
        p.drawText(QRectF(0, 0, NUM_W - 6, self.height()),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, str(th.index))
        p.setBrush(tk.qcolor(f"#{th.rgb & 0xFFFFFF:06x}"))
        p.drawEllipse(QRectF(NUM_W + .5, cy - DOT / 2 + .5, DOT - 1, DOT - 1))
        x = NUM_W + DOT + 8
        detail = thread_detail(th)
        w = max(10, self.width() - x)
        h = self.height() / 2 if detail else self.height()
        left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        p.setPen(tk.qcolor(t.text))
        p.drawText(QRectF(x, 0, w, h), left, fm.elidedText(thread_label(th), Qt.TextElideMode.ElideRight, w))
        if detail:
            p.setPen(tk.qcolor(t.text2))
            p.drawText(QRectF(x, h, w, h), left, fm.elidedText(detail_line(th), Qt.TextElideMode.ElideRight, w))
        p.end()


class InfSection(QWidget):
    """État du .INF puis liste des fils ; repliable au-delà de COLLAPSE_OVER fils."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._t: tk.Tokens = tk.JOUR
        self._info: InfInfo | None = None
        self._fallback = ""
        self._note = ""
        self.rows: list[ThreadRow] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.title = QLabel(tr("Fils (.INF)"))
        self.title.setProperty("role", "caption")
        self.title.setProperty("block", "true")
        self.title.setContentsMargins(0, 8, 0, 4)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.toggle = QToolButton()
        self.toggle.setCheckable(True)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setIconSize(QSize(12, 12))
        self.toggle.toggled.connect(self._toggled)
        self.list = QWidget()
        self._list_lay = QVBoxLayout(self.list)
        self._list_lay.setContentsMargins(0, 2, 0, 2)
        self._list_lay.setSpacing(0)
        self._collapser = anim.Collapser(self.list)
        for w in (self.title, self.status, self.toggle, self.list):
            lay.addWidget(w)
        style.name(self.list, tr("Séquence des fils du fichier .INF"), tr("Dans l'ordre de couture"))
        self.show_info(None, "")

    def set_tokens(self, t: tk.Tokens) -> None:
        self._t = t
        self.show_info(self._info, self._fallback, self._note)

    def show_info(self, info: InfInfo | None, fallback: str, note: str = "") -> None:
        """`fallback` : texte affiché sans .INF ; `note` : précision sur la provenance (variante, etc.)."""
        self._info, self._fallback, self._note = info, fallback, note
        opened = self.toggle.isChecked()
        for r in self.rows:
            self._list_lay.removeWidget(r)
            r.hide()
            r.deleteLater()
        self.rows = []
        text, role = status_text(info, fallback)
        if info is not None and info.status == OK and info.color_count:
            text += trn(info.color_count, " · {n} fil", " · {n} fils")
        if note:
            text += f" ({note})"
        self.status.setText(text)
        self.status.setProperty("role", role)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        style.name(self.status, tr("État du fichier .INF : {text}", text=text))
        threads = info.threads if info is not None else []
        for th in threads:
            row = ThreadRow(th, self._t)
            self._list_lay.addWidget(row)
            self.rows.append(row)
        long = len(threads) > COLLAPSE_OVER
        self.toggle.setVisible(long)
        self.toggle.blockSignals(True)
        self.toggle.setChecked(long and opened)
        self.toggle.blockSignals(False)
        self._sync_toggle()
        self.list.setVisible(bool(threads) and (not long or self.toggle.isChecked()))
        self.list.setMaximumHeight(anim.MAX_H)

    def _sync_toggle(self) -> None:
        on = self.toggle.isChecked()
        n = len(self.rows)
        if n == 1:
            label = tr("Masquer le fil") if on else tr("Afficher le fil")
        else:
            label = tr("Masquer les {n} fils", n=n) if on else tr("Afficher les {n} fils", n=n)
        self.toggle.setText(label)
        self.toggle.setIcon(icons.icon("chevron-down" if on else "chevron-right", self._t, 12))
        style.name(self.toggle, self.toggle.text())

    def _toggled(self, on: bool) -> None:
        self._collapser.set_open(on)
        self._sync_toggle()
