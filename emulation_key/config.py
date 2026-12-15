"""Configuration du simulateur de clé."""
from __future__ import annotations

from dataclasses import dataclass, fields

FAULTS = ("none", "drop_mid_upload", "checksum", "io_error", "sd_missing",
          "usb_busy", "remount_fail", "crash_before_rename", "ota_rollback")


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
    storage: str = "sd"          # support annoncé par /status : « sd » ou « flash » (mémoire interne)
    read_timeout: float = 5.0
    rssi: int | None = None      # signal simulé (dBm) ; None : non mesuré
    sleep_after_s: float | None = None   # veille simulée après N s sans requête autre que /status ; None : jamais
    accept_companions: bool = True   # False : simule un firmware qui refuse .INF/.BMP (invalid_name)

    features_off: tuple = ()         # capacités NON annoncées par /status (simule un firmware ancien)
    firmware: str = "sim-1.0"        # version annoncée ; « tdongle-X.Y.Z » : clé réelle (annonce de mise à jour)
    ota_max: int = 8 * 1024 * 1024   # taille maximale de l'image acceptée par /ota
    reboot_s: float = 1.0            # indisponibilité après une mise à jour (connexions fermées sans réponse)

    def validate(self) -> None:
        if self.fault not in FAULTS:
            raise ValueError(f"Panne inconnue : {self.fault}")
        if self.storage not in ("sd", "flash"):
            raise ValueError(f"Stockage inconnu : {self.storage}")

    def update(self, **changes) -> None:
        names = {f.name for f in fields(self)}
        for k in changes:
            if k not in names:
                raise TypeError(f"Option inconnue : {k}")
        for k, v in changes.items():
            setattr(self, k, v)
        self.validate()
