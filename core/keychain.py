"""Secrets dans le Trousseau macOS via la CLI `security` (bloquant : jamais sur le fil Qt). Sans Qt.

Hors macOS ou en cas d'échec : lecture None, écriture sans effet. La valeur n'est jamais journalisée.
"""
from __future__ import annotations

import subprocess
import sys

SERVICE = "BroderieCatalogue"
NAS_TOKEN = "nas_collection_token"
_TIMEOUT = 10


def _run(args: list[str], stdin: str | None = None) -> subprocess.CompletedProcess | None:
    if sys.platform != "darwin":
        return None
    try:
        return subprocess.run(["security", *args], input=stdin, capture_output=True, text=True, timeout=_TIMEOUT, check=False)
    except (OSError, subprocess.SubprocessError):
        return None


def get_secret(account: str) -> str | None:
    r = _run(["find-generic-password", "-s", SERVICE, "-a", account, "-w"])
    return r.stdout.rstrip("\n") or None if r and r.returncode == 0 else None


def set_secret(account: str, value: str) -> None:
    if not value or any(c in value for c in "\r\n\0"):
        return
    # Mode interactif de `security` : la commande passe par stdin, donc la valeur reste hors de `ps`.
    q = value.replace("\\", "\\\\").replace('"', '\\"')
    _run(["-i"], f'add-generic-password -U -s {SERVICE} -a {account} -w "{q}"\n')


def delete_secret(account: str) -> None:
    _run(["delete-generic-password", "-s", SERVICE, "-a", account])
