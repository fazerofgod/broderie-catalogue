"""Bloc Machine : vignette B 570 QE, nom, et le lien Wi-Fi réduit à une ligne d'état."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QKeyEvent, QPainter
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMenu, QSizePolicy, QStackedLayout, QVBoxLayout,
                               QWidget)

from ui import anim, link as lk, style
from ui.theme import machine_art, tokens as tk
from ui.widgets import motif_drag

KEY_IMAGE = "machine_image"               # chemin d'une image choisie dans Paramètres
ART_W = 42
_TONE = {lk.READY: "success", lk.BUSY: "accent", lk.CONNECTING: "text2", lk.OFFLINE: "text2",
         lk.ERROR: "danger", lk.NONE: "text2"}


class SignalGlyph(QWidget):
    """Pastille (forme selon l'état) et, si la clé mesure son signal, quatre barres."""

    def __init__(self) -> None:
        super().__init__()
        self._st = lk.LinkState()
        self._t: tk.Tokens = tk.JOUR
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def show_state(self, st: lk.LinkState, t: tk.Tokens) -> None:
        self._st, self._t = st, t
        self.setFixedSize(self.sizeHint())
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(18 if self._st.bars else 9, 12)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = getattr(self._t, _TONE[self._st.kind])
        if self._st.bars:
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(4):
                h = 3 + i * 3
                p.setBrush(tk.qcolor(color) if i < self._st.bars else tk.alpha(color, 0.25))
                p.drawRoundedRect(QRectF(i * 4.5, 12 - h, 3, h), 1, 1)
        else:
            r = QRectF(1, 2.5, 7, 7)
            if self._st.kind in (lk.READY, lk.BUSY, lk.ERROR):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(tk.qcolor(color))
            else:                                  # anneau : non relié, hors ligne, connexion
                p.setPen(tk.qcolor(color))
                p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(r)
        p.end()


class MachineCard(QWidget):
    configure_requested = Signal()
    files_requested = Signal()
    retry_requested = Signal()
    fake_requested = Signal(bool)
    motifs_dropped = Signal(list)           # ids de motifs déposés (envoi possible, vérifié par `drop_check`)

    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.drop_check = None              # fonction(ids) -> raison d'impossibilité d'envoi | None
        self._drop_state = ""               # "" | "ok" | "error"
        self._drop_reason: str | None = None
        self._pulse = 0.0
        self._pulse_anim = None
        self.setAcceptDrops(True)
        self._t: tk.Tokens = tk.JOUR
        self.setObjectName("MachineCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.art = QLabel()
        self.art.setFixedSize(ART_W, round(ART_W / machine_art.RATIO))
        style.name(self.art, "Illustration de la machine BERNINA B 570 QE")
        self.name_label = QLabel(lk.MACHINE_NAME)
        self.name_label.setProperty("role", "strongSmall")   # 11 pt gras : le nom complet tient à côté de l'illustration
        self.name_label.setToolTip(lk.MACHINE_NAME)
        self.name_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.glyph = SignalGlyph()
        self.state_label = QLabel()
        self.state_label.setProperty("role", "secondary")
        self.state_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        line = QHBoxLayout()
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(6)
        line.addWidget(self.glyph)
        line.addWidget(self.state_label, 1)
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(1)
        col.addWidget(self.name_label)
        col.addLayout(line)
        info = QWidget()
        info.setLayout(col)
        self.drop_label = QLabel()                          # remplace nom + état pendant un glissement
        self.drop_label.setWordWrap(True)
        self.drop_label.setProperty("role", "strongSmall")
        self.drop_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.right = QStackedLayout()
        self.right.addWidget(info)
        self.right.addWidget(self.drop_label)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 4, 4, 4)
        lay.setSpacing(8)
        lay.addWidget(self.art, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(self.right, 1)
        ctx.link.changed.connect(self.show_state)
        self.show_state(ctx.link.state)

    def set_tokens(self, t) -> None:
        self._t = t
        self.refresh_art()
        self.show_state(self._ctx.link.state)

    def refresh_art(self) -> None:
        custom = self._ctx.settings.get(KEY_IMAGE)
        self.art.setPixmap(machine_art.pixmap(self._t, ART_W, max(2.0, self.devicePixelRatioF()),
                                              custom if isinstance(custom, str) else None))

    def show_state(self, st: lk.LinkState) -> None:
        self.glyph.show_state(st, self._t)
        self.state_label.setText(st.short)
        tip = [st.summary]
        if st.bars:
            tip.append(f"{lk.signal_text(st.bars)} ({st.rssi} dBm)")
        if st.detail:
            tip.append(st.detail)
        if st.simulated:
            tip.append("Simulation : machine et clé fictives")
        tip.append("Cliquer pour configurer le lien")
        self.setToolTip("\n".join(tip))
        style.name(self, f"{lk.MACHINE_NAME}, {st.summary}" + (", simulation" if st.simulated else ""),
                   "Entrée : configurer le lien")

    def build_menu(self, menu: QMenu | None = None) -> QMenu:
        """Actions du lien, dans un nouveau menu ou à la suite de celui du bloc."""
        st = self._ctx.link.state
        menu = menu or QMenu(self)
        menu.addAction("Configurer le lien…", self.configure_requested.emit)
        if st.configured:
            menu.addAction("Vérifier la connexion", self.retry_requested.emit)
            files = menu.addAction("Fichiers sur la clé…", self.files_requested.emit)
            files.setEnabled(not self._ctx.sending)
        menu.addSeparator()
        fake = menu.addAction("Quitter le mode simulation" if self._ctx.link.fake else "Passer en mode simulation",
                              lambda: self.fake_requested.emit(not self._ctx.link.fake))
        fake.setEnabled(not self._ctx.sending)
        return menu

    # --- glisser-déposer de motifs : surbrillance, refus motivé, pulsation -----------------------------------
    @property
    def drop_state(self) -> str:
        return self._drop_state

    def _set_drop(self, state: str, text: str = "") -> None:
        self._drop_state = state
        self.right.setCurrentIndex(1 if state else 0)
        self.drop_label.setText(text)
        self.setProperty("drop", state or None)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def _check(self, ids: list[int]) -> str | None:
        return self.drop_check(ids) if self.drop_check is not None else None

    def dragEnterEvent(self, e) -> None:
        ids = motif_drag.decode(e.mimeData())
        if not ids:
            e.ignore()                                      # type étranger : pas de surbrillance
            return
        self._drop_reason = self._check(ids)
        if self._drop_reason:
            self._set_drop("error", f"Envoi impossible : {self._drop_reason}")
        else:
            self._set_drop("ok", f"Déposer pour envoyer à la {lk.MACHINE_NAME}")
        e.acceptProposedAction()

    def dragMoveEvent(self, e) -> None:
        if self._drop_state and not self._drop_reason:
            e.acceptProposedAction()
        else:
            e.ignore()                                      # curseur « interdit » : le dépôt n'est pas livré

    def dragLeaveEvent(self, e) -> None:
        self._drop_reason = None
        self._set_drop("")
        super().dragLeaveEvent(e)

    def dropEvent(self, e) -> None:
        ids = motif_drag.decode(e.mimeData())
        reason = self._check(ids) if ids else "aucun motif"
        self._drop_reason = None
        self._set_drop("")
        if reason:
            e.ignore()
            return
        e.acceptProposedAction()
        self.motifs_dropped.emit(ids)

    def pulse(self) -> None:
        """Brève pulsation d'accent : le bloc vient d'être mis en avant par un dépôt."""
        anim.stop(self._pulse_anim)
        self._pulse_anim = anim.value(self, 0.0, 1.0, self._pulse_step, ms=520)

    def _pulse_step(self, v: float) -> None:
        self._pulse = 0.0 if v >= 0.999 else 1.0 - abs(2 * v - 1.0)      # aller-retour 0 -> 1 -> 0
        self.update()

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        if self._pulse > 0.01:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(tk.alpha(self._t.accent, 0.28 * self._pulse))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
            p.end()

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.configure_requested.emit()
        super().mouseReleaseEvent(e)

    def contextMenuEvent(self, e) -> None:
        self.build_menu().exec(e.globalPos())

    def keyPressEvent(self, e: QKeyEvent) -> None:
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.configure_requested.emit()
            return
        super().keyPressEvent(e)
