"""Découverte de la clé sur le réseau local (réseaux privés uniquement)."""
from __future__ import annotations

import ipaddress
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Iterable

import requests

from core import contract as c
from core.i18n import tr

DEFAULT_HOSTNAME = "bernina.local"
MAX_WORKERS = 32


def url_host(host: str) -> str:
    """Hôte pour une URL : une adresse IPv6 s'écrit entre crochets."""
    return f"[{host}]" if ":" in host and not host.startswith("[") else host


def probe(host: str, port: int = 80, timeout: float = 1.0) -> bool:
    """Vrai si GET /status répond un JSON avec api==1 (pas de redirection, pas de proxy)."""
    s = requests.Session()
    s.trust_env = False
    try:
        r = s.get(f"http://{url_host(host)}:{port}/status", timeout=timeout, allow_redirects=False)
        if r.status_code != 200:
            return False
        data = r.json()
        return isinstance(data, dict) and data.get("api") == c.API_VERSION
    except (requests.RequestException, ValueError):
        return False
    finally:
        s.close()


def tcp_open(host: str, port: int, timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def local_private_ip() -> str | None:
    """IP locale privée (sans émettre de paquet), sinon None."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()
    addr = ipaddress.ip_address(ip)
    return ip if addr.is_private and not addr.is_loopback and not addr.is_link_local else None


def subnet_hosts(local_ip: str) -> list[str]:
    """Hôtes du /24 d'une IP privée ; liste vide sinon."""
    addr = ipaddress.ip_address(local_ip)
    if not addr.is_private or addr.is_loopback:
        return []
    net = ipaddress.ip_network(f"{local_ip}/24", strict=False)
    return [str(h) for h in net.hosts() if str(h) != local_ip]


def discover(known_ip: str | None = None, cancel: threading.Event | None = None,
             progress: Callable[[str], None] | None = None, port: int = 80,
             hostname: str = DEFAULT_HOSTNAME, scan_subnet: bool = True,
             local_ip: str | None = None, workers: int = MAX_WORKERS) -> str | None:
    """Retourne l'URL de base de la clé trouvée, ou None."""
    found = discover_all(known_ip, cancel, progress, port, hostname, scan_subnet, local_ip, workers,
                         first_only=True)
    return found[0] if found else None


def discover_all(known_ip: str | None = None, cancel: threading.Event | None = None,
                 progress: Callable[[str], None] | None = None, port: int = 80,
                 hostname: str = DEFAULT_HOSTNAME, scan_subnet: bool = True,
                 local_ip: str | None = None, workers: int = MAX_WORKERS,
                 first_only: bool = False) -> list[str]:
    """URL de base des clés trouvées (nom ou IP connue : une seule ; sinon tout le /24)."""
    def stop() -> bool:
        return cancel is not None and cancel.is_set()

    def url(h: str) -> str:
        h = url_host(h)
        return f"http://{h}" if port == 80 else f"http://{h}:{port}"

    for host in [hostname, known_ip]:
        if stop():
            return []
        if host:
            if progress:
                progress(tr("Test de {host}…", host=host))
            if probe(host, port):
                return [url(host)]
    if not scan_subnet:
        return []
    ip = local_ip or local_private_ip()
    if not ip:
        return []
    hosts = subnet_hosts(ip)
    found: list[str] = []

    def check(h: str) -> None:
        if stop() or (found and first_only):
            return
        if tcp_open(h, port) and not stop() and probe(h, port):
            found.append(h)

    with ThreadPoolExecutor(max_workers=max(1, min(workers, MAX_WORKERS))) as ex:
        for i, _ in enumerate(ex.map(check, hosts)):
            if progress and i % 16 == 0:
                progress(tr("Analyse du réseau… {i}/{total}", i=i, total=len(hosts)))
            if (found and first_only) or stop():
                ex.shutdown(wait=True, cancel_futures=True)
                break
    return [] if stop() else [url(h) for h in sorted(found)]
