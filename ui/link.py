"""Lien avec la machine : un seul état pour l'interface, deux fournisseurs (réel, `fake`).

`RealLink` et `FakeLink` disent comment ouvrir et fermer la connexion ; `MachineLink` choisit le
fournisseur actif et traduit l'état technique de la clé (`DongleState`) en `LinkState` affichable.
Le mode `fake` ne modifie jamais la connexion réelle enregistrée (dongle_mode, dongle_url).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QObject, Signal

from core import i18n
from core.i18n import tr
from ui.dongle_service import DongleState

MACHINE_NAME = "BERNINA B 570 QE"
KEY_FAKE = "fake_mode"
NONE, CONNECTING, READY, BUSY, OFFLINE, ERROR = "none", "connecting", "ready", "busy", "offline", "error"


def _labels() -> dict:
    return {NONE: tr("Non reliée"), CONNECTING: tr("Connexion…"), READY: tr("Connectée"),
               BUSY: tr("Transfert en cours"), OFFLINE: tr("Hors ligne"), ERROR: tr("Carte SD absente")}


_MO = 1024 * 1024
FAKE_DEFAULTS = {"latency_s": 0.12, "rate_bps": 160 * 1024, "rssi": -52}      # vitesse réaliste d'une clé


def signal_bars(rssi: int | None) -> int | None:
    """Barres de signal (1 à 4) ; None si la clé ne mesure rien (jamais inventé)."""
    if rssi is None:
        return None
    return 4 if rssi >= -55 else 3 if rssi >= -67 else 2 if rssi >= -75 else 1


def signal_text(bars: int | None) -> str:
    return {4: tr("Signal excellent"), 3: tr("Bon signal"), 2: tr("Signal moyen"), 1: tr("Signal faible")}.get(bars, "")


def space_text(free: int, short: bool = False) -> str:
    """« 58 Mo libres » (`short` : « 58 Mo »)."""
    if free >= 1024 * _MO:
        v = f"{free / (1024 * _MO):.1f}"
        v = v if i18n.language() == "en" else v.replace(".", ",")
        return tr("{v} Go", v=v) if short else tr("{v} Go libres", v=v)
    v = str(round(free / _MO))
    return tr("{v} Mo", v=v) if short else tr("{v} Mo libres", v=v)


@dataclass(frozen=True)
class LinkState:
    kind: str = NONE
    label: str = field(default_factory=lambda: _labels()[NONE])
    detail: str = ""
    simulated: bool = False
    bars: int | None = None
    rssi: int | None = None
    free: int | None = None
    total: int | None = None
    sleeping: bool = False

    @property
    def can_send(self) -> bool:
        return self.kind == READY

    @property
    def configured(self) -> bool:
        return self.kind != NONE

    @property
    def short(self) -> str:
        """Version courte pour la barre latérale : « Connectée · 58 Mo »."""
        return self._line(short=True)

    @property
    def summary(self) -> str:
        """Ligne synthétique : « Connectée · 58 Mo libres »."""
        return self._line(short=False)

    def _line(self, short: bool) -> str:
        parts = [self.label]
        if self.sleeping and self.kind in (READY, BUSY):
            parts.append(tr("en veille"))
        if self.kind in (READY, BUSY) and self.free is not None:
            parts.append(space_text(self.free, short))
        return " · ".join(parts)


def from_dongle(st: DongleState) -> LinkState:
    kind = {"unconfigured": NONE, "unknown": CONNECTING, "online": READY, "busy": BUSY}.get(st.kind, OFFLINE)
    status = st.status
    rssi = free = total = None
    sleeping = False
    if status is not None and kind in (READY, BUSY):
        rssi = status.rssi
        sleeping = bool(status.sleeping)
        if status.sd.present:
            free, total = status.sd.free, status.sd.total
        else:
            kind = ERROR
    return LinkState(kind, _labels()[kind], st.detail, st.simulated, signal_bars(rssi), rssi, free, total,
                     sleeping and kind in (READY, BUSY))


class RealLink:
    """Clé Wi-Fi enregistrée (ou rien)."""
    simulated = False

    def __init__(self, ctx) -> None:
        self._ctx = ctx

    def open(self) -> None:
        self._ctx.restore_network()

    def close(self) -> None:
        self._ctx.dongle.clear()


class FakeLink:
    """Clé et machine simulées par `emulation_key` (carte SD dans le dossier de données)."""
    simulated = True

    def __init__(self, ctx) -> None:
        self._ctx = ctx

    def open(self) -> None:
        sim = self._ctx.simulator
        if not self._ctx.simulator_configured:
            for k, v in FAKE_DEFAULTS.items():
                sim.config[k] = v
        sim.start(sim.config)

    def close(self) -> None:
        self._ctx.simulator.stop()
        self._ctx.dongle.clear()


class MachineLink(QObject):
    changed = Signal(object)            # LinkState
    fake_changed = Signal(bool)

    def __init__(self, ctx, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.real, self.fake_link = RealLink(ctx), FakeLink(ctx)
        self._fake = False
        self._state = from_dongle(ctx.dongle.state)
        ctx.dongle.state_changed.connect(self._on_dongle)

    @property
    def fake(self) -> bool:
        return self._fake

    @property
    def state(self) -> LinkState:
        return self._state

    def set_fake(self, on: bool, persist: bool = True, reopen: bool = True) -> bool:
        """Entre/sort du mode `fake`. `reopen=False` : l'appelant ouvre lui-même la connexion réelle.
        Refusé pendant un envoi."""
        if self._ctx.sending:
            return False
        if persist:
            self._ctx.settings.set(KEY_FAKE, bool(on))
        if on == self._fake:
            if on and not self._ctx.simulator.running:
                self.fake_link.open()
            return True
        (self.fake_link if self._fake else self.real).close()
        self._fake = on
        if on or reopen:
            (self.fake_link if on else self.real).open()
        self.fake_changed.emit(on)
        return True

    def restore(self, force_fake: bool = False) -> None:
        """Au démarrage : mode `fake` mémorisé (ou --fake, pour la session), sinon connexion réelle."""
        if force_fake or self._ctx.settings.get(KEY_FAKE, False):
            self.set_fake(True, persist=False)
        else:
            self.real.open()

    def _on_dongle(self, st: DongleState) -> None:
        new = from_dongle(st)
        if new != self._state:
            self._state = new
            self.changed.emit(new)


def send_block_reason(state: LinkState) -> str | None:
    """Pourquoi « Envoyer vers la machine » est indisponible ; None si possible."""
    if state.can_send:
        return None
    return {NONE: tr("machine non reliée"), CONNECTING: tr("connexion en cours"), BUSY: tr("transfert en cours"),
            ERROR: tr("carte SD absente")}.get(state.kind, tr("hors ligne"))


