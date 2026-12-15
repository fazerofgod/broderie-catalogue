"""Bloc Machine : vignette B 570 QE, nom, et le lien Wi-Fi réduit à une ligne d'état."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QKeyEvent, QPainter
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMenu, QSizePolicy, QStackedLayout, QVBoxLayout,
                               QWidget)

from core.i18n import tr
from core.key_client import DongleError
from ui import anim, link as lk, style
from ui.theme import icons, machine_art, tokens as tk
from ui.widgets import motif_drag

KEY_IMAGE = "machine_image"               # chemin d'une image choisie dans Paramètres
TILE = 36                                 # tuile « soft » : icône clé, ou image choisie dans Paramètres
_TONE = {lk.READY: "success", lk.BUSY: "accent", lk.CONNECTING: "text2", lk.OFFLINE: "text2",
         lk.ERROR: "danger", lk.NONE: "text2"}


class SignalGlyph(QWidget):
    """Point d'état (plein ou anneau selon l'état) ou, avec `bars`, jauge de signal à quatre barres de 3 px."""

    def __init__(self, bars: bool = False) -> None:
        super().__init__()
        self._st = lk.LinkState()
        self._t: tk.Tokens = tk.JOUR
        self._bars = bars
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setFixedSize(QSize(18, 14) if bars else QSize(9, 12))

    def show_state(self, st: lk.LinkState, t: tk.Tokens) -> None:
        self._st, self._t = st, t
        if self._bars:
            self.setVisible(bool(st.bars))
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._bars:
            p.setPen(Qt.PenStyle.NoPen)
            for i, h in enumerate((5, 8, 11, 14)):
                p.setBrush(tk.qcolor(self._t.accent) if i < (self._st.bars or 0) else tk.qcolor(self._t.border_strong))
                p.drawRoundedRect(QRectF(i * 5, 14 - h, 3, h), 1, 1)
            p.end()
            return
        color = getattr(self._t, _TONE[self._st.kind])
        r = QRectF(1, 2.5, 7, 7)
        if self._st.kind in (lk.READY, lk.BUSY, lk.ERROR):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(tk.qcolor(color))
        else:                                      # anneau : non relié, hors ligne, connexion
            p.setPen(tk.qcolor(color))
            p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(r)
        p.end()


class MachineCard(QWidget):
    configure_requested = Signal()
    setup_requested = Signal()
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
        self.art.setObjectName("MachineTile")
        self.art.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.art.setFixedSize(TILE, TILE)
        style.name(self.art, tr("Illustration de la machine {machine}", machine=lk.MACHINE_NAME))
        self.name_label = style.ElidedLabel("strongSmall")   # 11 pt gras ; élidé si la fenêtre est étroite
        self.name_label.set_full(lk.MACHINE_NAME)
        self.glyph = SignalGlyph()
        self.bars = SignalGlyph(bars=True)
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
        self.update_label = QLabel(tr("Mise à jour disponible"))       # rappel discret (la carte ouvre la page « Relais Wi-Fi USB »)
        self.update_label.setProperty("role", "tone")
        self.update_label.setProperty("tone", "warn")
        self.update_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        col.addWidget(self.name_label)
        col.addLayout(line)
        col.addWidget(self.update_label)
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
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(10)
        lay.addWidget(self.art, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(self.right, 1)
        lay.addWidget(self.bars, 0, Qt.AlignmentFlag.AlignVCenter)
        ctx.link.changed.connect(self.show_state)
        ctx.key_update.changed.connect(self._show_update)
        self._show_update()
        self.show_state(ctx.link.state)

    def _show_update(self) -> None:
        ku = self._ctx.key_update
        self.update_label.setVisible(ku.pending)
        self.update_label.setToolTip(ku.text if ku.pending else "")

    def set_tokens(self, t) -> None:
        self._t = t
        self.refresh_art()
        self.show_state(self._ctx.link.state)

    def refresh_art(self) -> None:
        custom = self._ctx.settings.get(KEY_IMAGE)
        if isinstance(custom, str) and custom:
            self.art.setPixmap(machine_art.pixmap(self._t, TILE - 6, max(2.0, self.devicePixelRatioF()), custom))
        else:
            self.art.setPixmap(icons.pixmap("usb", self._t.accent, 20))

    def show_state(self, st: lk.LinkState) -> None:
        self.glyph.show_state(st, self._t)
        self.bars.show_state(st, self._t)
        self.state_label.setText(st.short)
        tip = [st.summary]
        if st.bars:
            tip.append(tr("{signal} ({rssi} dBm)", signal=lk.signal_text(st.bars), rssi=st.rssi))
        if st.sleeping:
            tip.append(tr("La clé économise l'énergie (écran éteint) ; elle se réveille seule au prochain envoi."))
        if st.detail:
            tip.append(st.detail)
        if st.simulated:
            tip.append(tr("Simulation : machine et clé fictives"))
        tip.append(tr("Cliquer pour voir le contenu de la clé") if st.configured else tr("Cliquer pour relier une clé"))
        self.setToolTip("\n".join(tip))
        style.name(self, f"{lk.MACHINE_NAME}, {st.summary}" + (", " + tr("simulation") if st.simulated else ""),
                   tr("Entrée : voir le contenu de la clé") if st.configured else tr("Entrée : configurer le lien"))

    def activate(self) -> None:
        """Clic ou Entrée : contenu de la clé si elle est reliée (l'explorateur dit si elle est injoignable),
        sinon réglage du lien."""
        if self._ctx.link.state.configured:
            self.files_requested.emit()
        else:
            self.configure_requested.emit()

    def build_menu(self, menu: QMenu | None = None) -> QMenu:
        """Actions du lien, dans un nouveau menu ou à la suite de celui du bloc."""
        st = self._ctx.link.state
        menu = menu or QMenu(self)
        menu.addAction(tr("Configurer une nouvelle clé…"), self.setup_requested.emit)
        if self._ctx.key_update.offer:
            upd = menu.addAction(self._ctx.key_update.button_label, self._ctx.key_update.request)
            upd.setEnabled(not self._ctx.sending and not self._ctx.key_busy)
        menu.addAction(tr("Configurer le lien…"), self.configure_requested.emit)
        if st.configured:
            menu.addAction(tr("Vérifier la connexion"), self.retry_requested.emit)
            files = menu.addAction(tr("Voir le contenu de la clé…"), self.files_requested.emit)
            files.setEnabled(not self._ctx.sending)
            ident = menu.addAction(tr("Identifier la clé"), self.identify)
            ident.setEnabled(not self._ctx.sending and not self._ctx.key_busy)
        menu.addSeparator()
        fake = menu.addAction(tr("Quitter le mode simulation") if self._ctx.link.fake else tr("Passer en mode simulation"),
                              lambda: self.fake_requested.emit(not self._ctx.link.fake))
        fake.setEnabled(not self._ctx.sending)
        return menu

    def identify(self) -> None:
        """Fait clignoter l'écran de la clé (hors fil UI ; clé trop ancienne ou injoignable : silencieux)."""
        ctx = self._ctx

        def work(_tc):
            client = ctx.dongle.make_client()
            try:
                client.screen(identify=True)
            except DongleError:
                pass
            finally:
                client.close()

        ctx.runner.submit(work, key="key-identify")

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
            self._set_drop("error", tr("Envoi impossible : {reason}", reason=self._drop_reason))
        else:
            self._set_drop("ok", tr("Déposer pour envoyer à la {machine}", machine=lk.MACHINE_NAME))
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
            p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)
            p.end()

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.activate()
        super().mouseReleaseEvent(e)

    def contextMenuEvent(self, e) -> None:
        self.build_menu().exec(e.globalPos())

    def keyPressEvent(self, e: QKeyEvent) -> None:
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.activate()
            return
        super().keyPressEvent(e)
