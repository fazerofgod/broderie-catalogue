"""Configuration du simulateur de clé."""
from __future__ import annotations

from dataclasses import dataclass, fields

FAULTS = ("none", "drop_mid_upload", "checksum", "io_error", "sd_missing",
          "usb_busy", "remount_fail", "crash_before_rename")


@dataclass
class SimConfig:
    offline: bool = False
    capacity: int = 64 * 1024 * 1024
    latency_s: float = 0.0
    rate_bps: int = 0            # 0 = illimité
    remount_s: float = 0.0
    max_upload: int = 4_194_304
    token: str | None = None
    fault: str = "none"
    read_timeout: float = 5.0
    rssi: int | None = None      # signal simulé (dBm) ; None : non mesuré
    accept_companions: bool = True   # False : simule un firmware qui refuse .INF/.BMP (invalid_name)

    def validate(self) -> None:
        if self.fault not in FAULTS:
            raise ValueError(f"Panne inconnue : {self.fault}")

    def update(self, **changes) -> None:
        names = {f.name for f in fields(self)}
        for k in changes:
            if k not in names:
                raise TypeError(f"Option inconnue : {k}")
        for k, v in changes.items():
            setattr(self, k, v)
        self.validate()
