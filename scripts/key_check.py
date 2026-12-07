"""Diagnostic d'une clé Wi-Fi : `python -m scripts.key_check URL [--write]`.

Avec --write : aller-retour avec de petits fichiers ZZTEST.* (octets arbitraires : la clé ne les interprète
pas), supprimés en fin de test. Code de sortie : 0 tout OK, 1 échec, 2 clé injoignable."""
from __future__ import annotations

import argparse
import hashlib
import sys
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import requests

from core import contract as c
from core.key_client import DongleConflict, DongleError, DongleUnreachable, KeyClient

NAMES = ("ZZTEST.EXP", "ZZTEST.INF", "ZZTEST.BMP")


def _size(n: int) -> str:
    for u in ("o", "Ko", "Mo", "Go"):
        if n < 1024 or u == "Go":
            return f"{n:.1f} {u}" if u != "o" else f"{n} o"
        n /= 1024
    return ""


def _retry(fn, *args, **kw):
    """Une vraie clé répond usb_busy tant que la machine (ou le Mac) lit la carte : on patiente."""
    for _ in range(15):
        try:
            return fn(*args, **kw)
        except DongleConflict as exc:
            if exc.code != c.E_USB_BUSY:
                raise
            time.sleep(exc.retry_after or 1)
    return fn(*args, **kw)


class _Report:
    def __init__(self) -> None:
        self.failed = 0

    def check(self, label: str, fn) -> None:
        """fn() renvoie un détail (str) ou lève AssertionError/DongleError."""
        try:
            detail = fn() or ""
            print(f"OK      {label} {detail}".rstrip())
        except (AssertionError, DongleError, requests.RequestException) as exc:
            self.failed += 1
            print(f"ÉCHEC   {label} : {exc}")


def _read_only(kc: KeyClient) -> None:
    lat = []
    for _ in range(3):
        t = time.perf_counter()
        st = kc.status()
        lat.append((time.perf_counter() - t) * 1000)
    print(f"Latence /status : min {min(lat):.0f} ms, moy {sum(lat) / len(lat):.0f} ms")
    print(f"api {st.api}, firmware {st.firmware or '?'}, mode {st.mode}, réseau {st.network}, ip {st.ip}, "
          f"rssi {st.rssi}")
    print(f"SD : présente {st.sd.present}, total {_size(st.sd.total)}, libre {_size(st.sd.free)}; "
          f"max_upload {_size(st.max_upload)}")
    print(f"Fichiers : {len(kc.files())}")


def _round_trip(kc: KeyClient, url: str, rep: _Report) -> None:
    exp, other = b"EXP-test-" * 50, b"autre contenu"
    sha = hashlib.sha256(exp).hexdigest()

    def new():
        r = _retry(kc.upload, "ZZTEST.EXP", exp)
        assert not r.unchanged and r.sha256 == sha, "devait être un nouveau fichier"

    def same():
        assert _retry(kc.upload, "ZZTEST.EXP", exp, overwrite=True).unchanged, "« unchanged » attendu"

    def conflict():
        try:
            _retry(kc.upload, "ZZTEST.EXP", other)
        except DongleConflict as exc:
            assert exc.code == c.E_EXISTS, f"code {exc.code}"
            return
        raise AssertionError("409 exists attendu")

    def listed():
        got = {f.name: f.sha256 for f in kc.files()}
        assert got.get("ZZTEST.EXP") == sha, "absent ou sha256 différent"

    def companions():
        _retry(kc.upload, "ZZTEST.INF", b"inf" * 10)
        _retry(kc.upload, "ZZTEST.BMP", b"BM" + bytes(100))

    def origin():
        code = requests.get(url + "/status", headers={"Origin": "http://evil"}, timeout=5).status_code
        assert code == 403, f"HTTP {code}"

    def bad_name():  # le client valide le nom en local : requête brute
        r = requests.post(url + "/upload", params={"name": "bad name.EXP", "overwrite": "0"}, data=b"x",
                          headers={"X-Content-SHA256": hashlib.sha256(b"x").hexdigest()}, timeout=5)
        assert r.status_code == 422, f"HTTP {r.status_code}"
        assert r.json().get("error", {}).get("code") == c.E_INVALID_NAME, "code invalid_name attendu"

    for label, fn in (("envoi nouveau", new), ("renvoi identique", same), ("conflit sans écrasement", conflict),
                      ("/files + sha256", listed), ("envoi INF + BMP", companions),
                      ("en-tête Origin refusé (403)", origin), ("nom invalide (422)", bad_name)):
        rep.check(label, fn)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Diagnostic d'une clé Wi-Fi BERNINA.")
    ap.add_argument("url", help="ex. http://bernina.local")
    ap.add_argument("--write", action="store_true", help="test d'écriture (fichiers ZZTEST.*)")
    args = ap.parse_args(argv)
    url = args.url.rstrip("/")
    kc = KeyClient(url)
    rep = _Report()
    try:
        try:
            _read_only(kc)
        except DongleUnreachable as exc:
            print(f"Clé injoignable : {exc}")
            return 2
        except DongleError as exc:
            print(f"ÉCHEC   lecture : {exc}")
            return 1
        if args.write:
            if any(f.name.upper().startswith("ZZTEST.") for f in kc.files()):
                print("Attention : des ZZTEST.* existaient déjà, ils seront écrasés puis supprimés.")
            try:
                _round_trip(kc, url, rep)
            finally:
                for n in NAMES:
                    try:
                        _retry(kc.delete, n)
                    except DongleError as exc:
                        if exc.code != c.E_NOT_FOUND:
                            rep.failed += 1
                            print(f"ÉCHEC   nettoyage {n} : {exc}")
                print("Nettoyage ZZTEST.* terminé")
    finally:
        kc.close()
    return 1 if rep.failed else 0


if __name__ == "__main__":
    sys.exit(main())
