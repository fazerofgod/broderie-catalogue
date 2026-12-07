"""Wi-Fi de ce Mac : réseau actuel et sa bande, réseaux enregistrés, mot de passe du trousseau.

macOS (14.4+) masque le nom du réseau actuel (« <redacted> » dans system_profiler, ipconfig, scutil ;
`airport` a disparu) sauf pour une app autorisée dans Service de localisation : on le lit donc par CoreWLAN,
après avoir demandé cette autorisation. La bande (canal) reste lisible sans autorisation.
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from typing import Callable

from core.logging_setup import get_logger

log = get_logger("mac_wifi")
Run = Callable[..., subprocess.CompletedProcess]

BAND_24, BAND_5, BAND_6 = "2.4", "5", "6"
_CW_BANDS = {1: BAND_24, 2: BAND_5, 3: BAND_6}        # CWChannelBand
# Autorisation de localisation (CLAuthorizationStatus) : 0 pas encore demandée, 1 restreinte, 2 refusée, 3 accordée.
LOC_UNKNOWN, LOC_DENIED = 0, (1, 2)
# Nom de réseau qui évoque le 5/6 GHz (« Livebox-FB60_5GHz », « Maison-5G »…).
FAST_BAND_NAME = re.compile(r"(?<![0-9])[56] ?G(Hz)?\b|[_-](5|6)G?$", re.I)


@dataclass(frozen=True)
class MacNetwork:
    ssid: str | None = None         # None : pas de Wi-Fi, ou nom masqué par macOS (localisation non autorisée)
    band: str | None = None         # BAND_24 / BAND_5 / BAND_6, ou None


def _run(args: list[str], timeout: float = 30) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def _cls(framework: str, name: str):
    """Classe Objective-C d'un framework système (PyObjC, déjà requis par l'app ; aucun paquet en plus)."""
    import objc
    objc.loadBundle(framework, {}, bundle_path=f"/System/Library/Frameworks/{framework}.framework",
                    scan_classes=False)
    return objc.lookUpClass(name)


def current_network() -> MacNetwork:
    """Réseau auquel ce Mac est connecté (CoreWLAN). Ne demande rien à l'utilisateur."""
    try:
        iface = _cls("CoreWLAN", "CWWiFiClient").sharedWiFiClient().interface()
        if iface is None:
            return MacNetwork()
        ch = iface.wlanChannel()
        return MacNetwork(iface.ssid() or None, _CW_BANDS.get(ch.channelBand()) if ch else None)
    except Exception as exc:                            # framework absent, PyObjC indisponible…
        log.info("Wi-Fi du Mac illisible : %s", exc)
        return MacNetwork()


_manager = None                                         # gardé en vie le temps de la demande d'autorisation


def location_status() -> int | None:
    try:
        return int(_cls("CoreLocation", "CLLocationManager").alloc().init().authorizationStatus())
    except Exception:
        return None


def request_location() -> bool:
    """Demande l'autorisation de localisation (fil principal). False si déjà décidée ou impossible."""
    global _manager
    if location_status() != LOC_UNKNOWN:
        return False
    try:
        _manager = _cls("CoreLocation", "CLLocationManager").alloc().init()
        _manager.requestWhenInUseAuthorization()
        return True
    except Exception as exc:
        log.info("Demande de localisation impossible : %s", exc)
        return False


def wifi_device(run: Run = _run) -> str:
    out = run(["networksetup", "-listallhardwareports"]).stdout
    m = re.search(r"Hardware Port: Wi-Fi\s*\nDevice: (\S+)", out)
    return m.group(1) if m else "en0"


def saved_networks(run: Run = _run) -> list[str]:
    """Réseaux Wi-Fi enregistrés sur ce Mac, dans son ordre de préférence (lisibles sans autorisation)."""
    try:
        r = run(["networksetup", "-listpreferredwirelessnetworks", wifi_device(run)])
    except (OSError, subprocess.SubprocessError):
        return []
    if r.returncode != 0:
        return []
    lines = r.stdout.splitlines()[1:]                 # 1re ligne : « Preferred networks on en0: »
    return [ln.strip() for ln in lines if ln.startswith("\t") and ln.strip()]


def keychain_password(ssid: str, run: Run = _run) -> str | None:
    """Mot de passe Wi-Fi du trousseau ; macOS demande l'autorisation. None : absent, refusé ou annulé."""
    try:
        r = run(["security", "find-generic-password", "-D", "AirPort network password", "-a", ssid, "-w"],
                timeout=180)
    except (OSError, subprocess.SubprocessError):
        return None
    pw = r.stdout.rstrip("\n")
    return pw if r.returncode == 0 and pw else None
