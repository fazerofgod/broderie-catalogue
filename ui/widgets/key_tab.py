"""Onglet « Clé USB » du panneau droit : état de la clé, veille, maintenance (redémarrer, vider, Wi-Fi).

Les actions viennent du widget partagé `key_actions` (mêmes boutons et même état « occupé » que Réglages › Clé) ;
l'état suit les signaux du DongleService (aucun timer)."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QLabel, QProgressBar, QPushButton, QScrollArea, QVBoxLayout, QWidget

from core import i18n
from core.contract import STORAGE_FLASH
from core.i18n import tr, trn
from ui import link as lk, style
from ui.widgets.key_actions import KeyActionsWidget, ops


class KeyTab(QWidget):
    open_requested = Signal()           # « Ouvrir le contenu » (page Relais Wi-Fi USB)
    wifi_requested = Signal()           # « Configurer le Wi-Fi… » (réglages)
    changed = Signal()                  # contenu de la clé modifié ou clé redémarrée : la page doit se relire

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._ops = ops(ctx)

        def section(text: str) -> QLabel:
            lab = QLabel(text)
            lab.setProperty("role", "section")
            return lab

        def value() -> QLabel:
            lab = QLabel()
            lab.setWordWrap(True)
            lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            return lab

        def button(text: str, slot) -> QPushButton:
            b = QPushButton(text)
            b.setAutoDefault(False)
            b.clicked.connect(slot)
            return b

        self.link_label, self.fw_label, self.sleep_label, self.storage_label = value(), value(), value(), value()
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        style.name(self.bar, tr("Espace utilisé sur la carte de la clé"))
        self.refresh_btn = button(tr("Actualiser"), self.refresh_all)
        self.wifi_btn = button(tr("Configurer le Wi-Fi…"), self.wifi_requested)
        self.usage = KeyActionsWidget(ctx, "usage", (self.refresh_btn,))
        self.maintenance = KeyActionsWidget(ctx, "maintenance", (self.wifi_btn,))
        self.usage.open_requested.connect(self.open_requested)
        for name in ("open_btn", "wake_btn", "sleep_btn", "delay_box", "screen_btn", "identify_btn"):
            setattr(self, name, getattr(self.usage, name))
        for name in ("reboot_btn", "wipe_btn", "reset_btn", "status"):
            setattr(self, name, getattr(self.maintenance, name))

        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)
        lay.addWidget(section(tr("État")))
        for lab in (self.link_label, self.fw_label, self.sleep_label, self.bar, self.storage_label):
            lay.addWidget(lab)
        lay.addSpacing(6)
        lay.addWidget(section(tr("Usage")))
        lay.addWidget(self.usage)
        lay.addSpacing(6)
        lay.addWidget(section(tr("Maintenance")))
        lay.addWidget(self.maintenance)
        lay.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(inner)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

        self._ops.changed.connect(self._render)
        self._ops.content_changed.connect(self.changed)       # une action (d'ici ou des Réglages) a modifié la clé
        ctx.key_update.changed.connect(self._render)
        self._render()

    # --- affichage ----------------------------------------------------------------------------------------
    def _render(self) -> None:
        d = self._ctx.dongle
        st = d.state.status
        if d.url is None:
            self.link_label.setText(tr("Aucune clé configurée"))
        else:
            parts = [d.state.label]
            if st is not None:
                parts.append(tr("Wi-Fi de la clé (point d'accès)") if st.network == "ap" else tr("Réseau Wi-Fi"))
                if st.ip:
                    parts.append(st.ip)
                if st.rssi is not None:
                    parts.append(tr("{rssi} dBm · {signal}", rssi=st.rssi, signal=lk.signal_text(lk.signal_bars(st.rssi))))
            self.link_label.setText(" · ".join(parts))
        self.fw_label.setText(self._ctx.key_update.version_line or tr("Logiciel : {v}", v=tr("inconnu") if st is not None else "—"))
        sleeping = st.sleeping if st is not None else None
        self.sleep_label.setText(tr("Veille : {v}", v=tr("non signalée") if sleeping is None else
                                    tr("en veille") if sleeping else tr("éveillée")))
        if st is not None and st.sd.present and st.sd.total:
            self.bar.setRange(0, 1000)
            self.bar.setValue(round(1000 * (st.sd.total - st.sd.free) / st.sd.total))
            n = self._ops.count
            n = "" if n is None else " · " + trn(n, "{n} motif", "{n} motifs")
            if st.storage == STORAGE_FLASH:
                self.storage_label.setText(tr("Stockage : mémoire interne, {free} sur {total} Mo",
                                              free=lk.space_text(st.sd.free), total=round(st.sd.total / 1e6)) + n)
            else:
                total = f"{st.sd.total / (1024 ** 3):.1f}"
                total = total if i18n.language() == "en" else total.replace(".", ",")
                self.storage_label.setText(tr("Stockage : {free} sur {total} Go", free=lk.space_text(st.sd.free), total=total) + n)
        else:
            self.bar.setRange(0, 1)
            self.bar.setValue(0)
            self.storage_label.setText(tr("Stockage : carte absente") if st is not None else tr("Stockage : —"))

    # --- actions (déléguées au widget partagé) ----------------------------------------------------------------
    def refresh(self) -> None:
        self._ops.refresh_count()

    def refresh_all(self) -> None:
        self._ctx.dongle.check_now()
        self._ops.refresh_count()
        self.changed.emit()

    def wake(self) -> bool:
        return self._ops.wake()

    def sleep_now(self) -> bool:
        return self._ops.sleep_now()

    def toggle_screen(self) -> bool:
        return self._ops.toggle_screen()

    def identify(self) -> bool:
        return self._ops.identify()

    def set_delay(self, seconds: int) -> bool:
        return self._ops.set_delay(seconds)

    def reboot(self) -> bool:
        return self._ops.reboot(self)

    def wipe(self) -> bool:
        return self._ops.wipe(self)

    def reset_wifi(self) -> bool:
        return self._ops.reset_wifi(self)
