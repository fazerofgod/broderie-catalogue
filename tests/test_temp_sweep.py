import os
import time
from pathlib import Path

from core import temp_sweep

NOW = 1_000_000_000.0
H = 3600
DEAD = 4_000_000               # pid inexistant (macOS plafonne à 99999)


def _mk(d: Path, name: str, age_h: float) -> Path:
    p = d / name
    p.write_bytes(b"x")
    os.utime(p, (NOW - age_h * H, NOW - age_h * H))
    return p


def test_old_orphan_dead_pid_removed(tmp_path):
    a = _mk(tmp_path, f".abc.{DEAD}.123456789012.tmp", 7)
    b = _mk(tmp_path, f"x.json.{DEAD}.123456789012.tmp", 7)
    c = _mk(tmp_path, f"y.exp.{DEAD}.123456789012.part", 7)
    d = _mk(tmp_path, ".s.123456789012.%d.tmp" % DEAD, 7)       # sauvegarde : pid en dernier
    assert sorted(temp_sweep.sweep([tmp_path], now=NOW)) == sorted([a, b, c, d])
    assert not any(p.exists() for p in (a, b, c, d))


def test_recent_kept(tmp_path):
    f = _mk(tmp_path, f"x.json.{DEAD}.123456789012.tmp", 1)
    assert temp_sweep.sweep([tmp_path], now=NOW) == [] and f.exists()


def test_live_pid_kept(tmp_path):
    f = _mk(tmp_path, f"x.json.{os.getpid()}.123456789012.tmp", 48)
    assert temp_sweep.sweep([tmp_path], now=NOW) == [] and f.exists()


def test_non_matching_kept(tmp_path):
    fs = [_mk(tmp_path, n, 99) for n in ("notes.tmp.txt", "photo.exp", "a.part.bak", "x.json")]
    assert temp_sweep.sweep([tmp_path], now=NOW) == [] and all(f.exists() for f in fs)


def test_symlink_not_followed(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    target = _mk(out, "cible.txt", 99)
    sdir = tmp_path / "d"
    sdir.mkdir()
    (sdir / f"l.{DEAD}.123456789012.tmp").symlink_to(target)
    os.utime(sdir / f"l.{DEAD}.123456789012.tmp", (NOW - 99 * H,) * 2, follow_symlinks=False)
    assert temp_sweep.sweep([sdir], now=NOW) == [] and target.exists()


def test_updater_part_kept_until_seven_days(tmp_path):
    young = _mk(tmp_path, "App-1.0.dmg.part", 24 * 6)
    old = _mk(tmp_path, "App-0.9.dmg.part", 24 * 8)
    assert temp_sweep.sweep([tmp_path], now=NOW) == [old] and young.exists()


def test_explore_mkstemp_part_age_only(tmp_path):
    f = _mk(tmp_path, "tmpab_12XYz.part", 7)
    assert temp_sweep.sweep([tmp_path], now=NOW) == [f]


def test_idempotent_and_no_raise(tmp_path, monkeypatch):
    _mk(tmp_path, f"x.json.{DEAD}.123456789012.tmp", 9)
    assert len(temp_sweep.sweep([tmp_path, tmp_path / "absent"], now=NOW)) == 1
    assert temp_sweep.sweep([tmp_path], now=NOW) == []
    g = _mk(tmp_path, f"y.json.{DEAD}.123456789012.tmp", 9)
    monkeypatch.setattr(Path, "unlink", lambda *a, **k: (_ for _ in ()).throw(PermissionError()))
    assert temp_sweep.sweep([tmp_path], now=NOW) == [] and g.exists()


def test_default_dirs_covers_cache_subdirs(tmp_path, monkeypatch):
    (tmp_path / "cache" / "updates").mkdir(parents=True)
    monkeypatch.setattr(temp_sweep.paths, "cache_dir", lambda: tmp_path / "cache")
    monkeypatch.setattr(temp_sweep.paths, "data_dir", lambda: tmp_path / "data")
    assert tmp_path / "cache" / "updates" in temp_sweep.default_dirs()
