"""Lanceur : un sous-processus par scénario (timeout dur), environnement isolé jetable.
Usage : .venv/bin/python -m tests.integration.harness [--strict] [--live] [--only A,B] [--timeout S]"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
PKG = "tests.integration.harness"


def _child(name: str, work: str, live: bool) -> int:
    """Exécute un scénario ; dernière ligne stdout : RESULT:{json}."""
    import traceback
    sys.path.insert(0, str(REPO))
    from tests.integration.harness import scenarios as S
    try:
        S.guard_network(allow=name == "live_nas" and live)
        S.SCENARIOS[name](Path(work), live)
        out = {"status": "PASS", "reason": ""}
    except S.Skip as e:
        out = {"status": "SKIP", "reason": str(e)}
    except BaseException as e:  # noqa: BLE001
        tb = traceback.extract_tb(e.__traceback__)
        where = next((f"{Path(f.filename).relative_to(REPO)}:{f.lineno}" for f in reversed(tb)
                      if str(REPO) in f.filename and ".venv" not in f.filename), "")
        out = {"status": "FAIL", "reason": f"{type(e).__name__}: {e} [{where}]"}
    print("RESULT:" + json.dumps(out, ensure_ascii=False), flush=True)
    sys.stdout.flush()
    os._exit(0)  # pas d'attente de fils résiduels : le parent juge le scénario sur RESULT


def main() -> int:
    ap = argparse.ArgumentParser(prog=PKG)
    ap.add_argument("--strict", action="store_true", help="un SKIP fait échouer")
    ap.add_argument("--live", action="store_true", help="autorise les requêtes réseau réelles (live_nas)")
    ap.add_argument("--only", default="", help="noms séparés par des virgules")
    ap.add_argument("--timeout", type=float, default=60.0)
    ap.add_argument("--child", help=argparse.SUPPRESS)
    ap.add_argument("--work", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.child:
        return _child(a.child, a.work, a.live)

    sys.path.insert(0, str(REPO))
    from tests.integration.harness.scenarios import SCENARIOS
    names = [n for n in a.only.split(",") if n] or list(SCENARIOS)
    unknown = [n for n in names if n not in SCENARIOS]
    if unknown:
        print(f"scénario inconnu : {', '.join(unknown)} (connus : {', '.join(SCENARIOS)})", file=sys.stderr)
        return 2
    root = Path(tempfile.mkdtemp(prefix="bc_harness_"))
    rows = []
    try:
        for n in names:
            work = root / n
            for sub in ("data", "cache", "home", "work"):
                (work / sub).mkdir(parents=True)
            env = dict(os.environ, BRODERIE_DATA_DIR=str(work / "data"), BRODERIE_CACHE_DIR=str(work / "cache"),
                       HOME=str(work / "home"), QT_QPA_PLATFORM="offscreen", PYTHONDONTWRITEBYTECODE="1")
            cmd = [sys.executable, "-m", PKG, "--child", n, "--work", str(work / "work")] + (["--live"] if a.live else [])
            t0 = time.monotonic()
            try:
                p = subprocess.run(cmd, cwd=REPO, env=env, capture_output=True, text=True, timeout=a.timeout)
                line = next((l for l in reversed(p.stdout.splitlines()) if l.startswith("RESULT:")), None)
                if line:
                    r = json.loads(line[7:])
                else:
                    r = {"status": "FAIL", "reason": f"sortie {p.returncode} sans résultat : " + (p.stderr.strip().splitlines() or ["?"])[-1]}
            except subprocess.TimeoutExpired:
                r = {"status": "FAIL", "reason": f"timeout {a.timeout:g}s"}
            rows.append((r["status"], n, time.monotonic() - t0, r["reason"]))
            print(f"{r['status']:<5} {n:<14} {rows[-1][2]:6.2f}s  {r['reason']}", flush=True)
    except KeyboardInterrupt:
        print("interrompu", file=sys.stderr)
        return 130
    finally:
        shutil.rmtree(root, ignore_errors=True)
    c = {s: sum(1 for r in rows if r[0] == s) for s in ("PASS", "FAIL", "SKIP")}
    print(f"\nPASS {c['PASS']}  FAIL {c['FAIL']}  SKIP {c['SKIP']}" + ("  (strict)" if a.strict else ""))
    return 1 if c["FAIL"] or (a.strict and c["SKIP"]) else 0


if __name__ == "__main__":
    sys.exit(main())
