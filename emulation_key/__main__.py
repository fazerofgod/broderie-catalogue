"""Usage autonome : python -m emulation_key --root DOSSIER --port 8080."""
from __future__ import annotations

import argparse
import time

from emulation_key.config import FAULTS, SimConfig
from emulation_key.fake_key import FakeKey


def main() -> int:
    ap = argparse.ArgumentParser(description="Simulateur de clé Wi-Fi pour machine à broder")
    ap.add_argument("--root", required=True, help="dossier représentant la carte SD")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--token", default=None)
    ap.add_argument("--latency", type=float, default=0.0)
    ap.add_argument("--rate", type=int, default=0, help="débit en octets/s (0 = illimité)")
    ap.add_argument("--remount", type=float, default=0.0)
    ap.add_argument("--fault", choices=FAULTS, default="none")
    a = ap.parse_args()
    key = FakeKey(a.root, SimConfig(token=a.token, latency_s=a.latency, rate_bps=a.rate,
                                    remount_s=a.remount, fault=a.fault))
    key._port = a.port or None
    key.start()
    print(f"Simulateur actif sur {key.url} (Ctrl+C pour arrêter)")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        key.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
