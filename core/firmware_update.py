"""Mise à jour du logiciel de la clé par le Wi-Fi (OTA) : détection, envoi de l'image, vérification. Sans Qt."""
from __future__ import annotations

import hashlib
import re
import time
from pathlib import Path
from typing import Callable

from core import contract as c, key_setup
from core.key_client import DongleCancelled, DongleError, KeyClient
from core.i18n import tr
from core.logging_setup import get_logger

log = get_logger("firmware_update")

PREPARE, SEND, REBOOT, VERIFY = "prepare", "send", "reboot", "verify"     # étapes, dans l'ordre
APP_IMAGE = "BerninaKey.ino.bin"                    # image applicative (pas le « merged » : réservé à l'USB)
PROBE_EVERY_S = 1.0                                 # sondage de /status pendant le redémarrage
PROBE_TIMEOUT = (1.5, 3.0)
FIRST_PROBE_S = 2.0                                 # la clé répond 200 puis redémarre : laisse-lui le temps de partir
STABLE_S = 12.0                                     # la clé valide sa nouvelle image après 10 s de bon fonctionnement
_VERSION = re.compile(r"tdongle-(\d+)\.(\d+)\.(\d+)(?:[-+].*)?")


class UpdateError(Exception):
    """Message en français, affichable tel quel."""


class UpdateCancelled(UpdateError):
    pass


def parse_version(text: str | None) -> tuple[int, int, int] | None:
    """« tdongle-1.2.0 » -> (1, 2, 0) ; « sim-1.0 », vide ou inconnue -> None."""
    m = _VERSION.fullmatch((text or "").strip())
    return tuple(int(g) for g in m.groups()) if m else None


def short_version(text: str | None) -> str:
    v = parse_version(text)
    return ".".join(map(str, v)) if v else (text or "?")


def update_available(status: c.KeyStatus | None, expected: str | None) -> bool:
    """Vrai si la clé (réelle) a un logiciel plus ancien que celui fourni avec l'app."""
    if status is None:
        return False
    have, want = parse_version(status.firmware), parse_version(expected)
    return have is not None and want is not None and have < want


def can_ota(status: c.KeyStatus | None) -> bool:
    return status is not None and c.FEATURE_OTA in status.features


def app_image() -> Path | None:
    p = key_setup.build_dir() / APP_IMAGE
    return p if p.is_file() else None


def _probe(factory: Callable[[], KeyClient]) -> c.KeyStatus | None:
    client = factory()
    try:
        client.timeout = PROBE_TIMEOUT
        return client.status()
    except DongleError:
        return None                                  # clé en train de redémarrer
    finally:
        client.close()


def run_update(client_factory: Callable[[], KeyClient], progress: Callable[[int, int], None], cancel, message:
               Callable[[str], None], expected: str, timeout_s: float = 120, stage: Callable[[str], None]
               = lambda _s: None) -> str:
    """Prépare (au besoin), envoie l'image, attend le redémarrage et vérifie la version. Retourne la version
    installée. Annulable (cancel.is_set()) jusqu'à la fin de l'envoi."""
    stage(PREPARE)
    if key_setup.firmware_stale():
        message(tr("Préparation du logiciel…"))
        try:
            key_setup.build_firmware(lambda line: None, cancel)
        except key_setup.SetupError as exc:
            if cancel is not None and cancel.is_set():
                raise UpdateCancelled(tr("Mise à jour annulée.")) from exc
            raise UpdateError(str(exc)) from exc
    image = app_image()
    if image is None:
        raise UpdateError(tr("Le logiciel de la clé n'est pas disponible dans cette application."))
    data = image.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if cancel is not None and cancel.is_set():
        raise UpdateCancelled(tr("Mise à jour annulée."))

    stage(SEND)
    message(tr("Envoi du logiciel à la clé…"))
    client = client_factory()
    try:
        client.ota(data, sha, progress, cancel)
    except DongleCancelled as exc:
        raise UpdateCancelled(tr("Mise à jour annulée : la clé garde son logiciel actuel.")) from exc
    except DongleError as exc:
        raise UpdateError(tr("{message} La clé garde son logiciel actuel.", message=exc.message)) from exc
    finally:
        client.close()

    stage(REBOOT)
    message(tr("La clé redémarre…"))
    deadline = time.monotonic() + timeout_s
    time.sleep(FIRST_PROBE_S)
    went_down, last, seen = False, None, None        # seen : 1re réponse avec la nouvelle version
    while time.monotonic() < deadline:
        st = _probe(client_factory)
        if st is None:
            went_down, seen = True, None              # rechute après la nouvelle version : retour arrière possible
        else:
            last = st
            stage(VERIFY)
            if st.firmware == expected:
                seen = seen if seen is not None else time.monotonic()
                if time.monotonic() - seen >= STABLE_S:   # validée par la clé : elle ne reviendra plus en arrière
                    return st.firmware
                message(tr("Vérification de la nouvelle version…"))
                time.sleep(PROBE_EVERY_S)
                continue
            if went_down and st.ota_rollback:
                raise UpdateError(tr("La nouvelle version n'a pas démarré correctement ; la clé est revenue à "
                                  "l'ancienne (aucune perte)."))
            message(tr("Vérification de la version…"))
        time.sleep(PROBE_EVERY_S)
    if last is not None and went_down:
        raise UpdateError(tr("La clé tourne sur « {current} » au lieu de « {expected} » : relancez la mise "
                             "à jour.", current=last.firmware, expected=expected))
    if last is not None:
        raise UpdateError(tr("La clé n'a pas redémarré : relancez la mise à jour."))
    raise UpdateError(tr("La clé ne répond plus : débranchez-la de la brodeuse et rebranchez-la, puis vérifiez sa "
                      "version."))
