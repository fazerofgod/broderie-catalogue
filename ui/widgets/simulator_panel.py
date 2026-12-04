"""Réglages du simulateur de clé : en ligne, capacité, latence, débit, panne."""
from __future__ import annotations

from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFormLayout, QSpinBox,
                               QWidget)

from ui import style
from ui.context import AppContext
from ui.widgets.switch import Switch

FAULT_LABELS = {
    "none": "Aucune panne",
    "drop_mid_upload": "Coupure en cours d'envoi",
    "checksum": "Fichier corrompu (somme de contrôle)",
    "io_error": "Erreur d'écriture sur la carte SD",
    "sd_missing": "Carte SD absente",
    "usb_busy": "Clé occupée par la machine à broder",
    "remount_fail": "Échec du remontage USB",
    "crash_before_rename": "Plantage avant la finalisation",
}
MB = 1024 * 1024


class SimulatorPanel(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        cfg = ctx.simulator.config

        self.online = Switch("Clé en ligne")
        self.online.setChecked(not cfg["offline"])
        style.name(self.online, "Clé simulée en ligne",
                   "Décochez pour simuler une clé éteinte ou hors de portée.")
        self.capacity = QSpinBox()
        self.capacity.setRange(1, 4096)
        self.capacity.setSuffix(" Mo")
        self.capacity.setValue(max(1, cfg["capacity"] // MB))
        style.name(self.capacity, "Capacité de la carte SD simulée en mégaoctets")
        self.latency = QDoubleSpinBox()
        self.latency.setRange(0.0, 30.0)
        self.latency.setSingleStep(0.5)
        self.latency.setDecimals(1)
        self.latency.setSuffix(" s")
        self.latency.setValue(cfg["latency_s"])
        style.name(self.latency, "Latence de réponse simulée en secondes")
        self.rate = QSpinBox()
        self.rate.setRange(0, 100_000)
        self.rate.setSuffix(" Ko/s")
        self.rate.setSpecialValueText("Illimité")
        self.rate.setValue(cfg["rate_bps"] // 1024)
        style.name(self.rate, "Débit simulé en kilo-octets par seconde, zéro pour illimité")
        self.fault = QComboBox()
        for code, label in FAULT_LABELS.items():
            self.fault.addItem(label, code)
        self.fault.setCurrentIndex(max(0, self.fault.findData(cfg["fault"])))
        style.name(self.fault, "Panne simulée")

        self.signal = QComboBox()
        for label, rssi in (("Excellent", -52), ("Bon", -62), ("Moyen", -72), ("Faible", -84), ("Non mesuré", None)):
            self.signal.addItem(label, rssi)
        self.signal.setCurrentIndex(max(0, self.signal.findData(cfg.get("rssi"))))
        style.name(self.signal, "Signal Wi-Fi simulé")
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        form.addRow("État :", self.online)
        form.addRow("Signal :", self.signal)
        form.addRow("Capacité :", self.capacity)
        form.addRow("Latence :", self.latency)
        form.addRow("Débit :", self.rate)
        form.addRow("Panne :", self.fault)

        self.online.toggled.connect(self._apply)
        self.capacity.valueChanged.connect(self._apply)
        self.latency.valueChanged.connect(self._apply)
        self.rate.valueChanged.connect(self._apply)
        self.fault.currentIndexChanged.connect(self._apply)
        self.signal.currentIndexChanged.connect(self._apply)

    def current(self) -> dict:
        return {"offline": not self.online.isChecked(), "capacity": self.capacity.value() * MB,
                "latency_s": float(self.latency.value()), "rate_bps": self.rate.value() * 1024,
                "fault": self.fault.currentData(), "rssi": self.signal.currentData()}

    def _apply(self, *_args) -> None:
        self._ctx.simulator.reconfigure(**self.current())
        self._ctx.save_simulator_config()
