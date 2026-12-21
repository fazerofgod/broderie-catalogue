"""Indexeur CLI de la collection NAS : incrémental, atomique, sans Qt."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from core import indexer
from core.nas import INDEX_DB, MANIFEST, REPORT, THUMBS
from tests.helpers_send import make_pattern

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "index_nas_collection.py"
_spec = importlib.util.spec_from_file_location("index_nas_collection", SCRIPT)
nas = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nas)


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "files"
    make_pattern(root / "Animaux" / "Chats" / "chat_noir.exp", seed=1)
    make_pattern(root / "fleur.exp", seed=2)
    (root / "notes.txt").write_text("x")
    make_pattern(root / ".cache" / "cache.exp")
    make_pattern(root / ".cache.exp")
    return root, tmp_path / "idx"


def _rows(out):
    con = sqlite3.connect(out / INDEX_DB)
    try:
        return {r[0]: r for r in con.execute("SELECT rel_path, stitches, width_mm, tags_text FROM pattern")}
    finally:
        con.close()


def _manifest(out):
    return json.loads((out / MANIFEST).read_text())


def test_index_metadonnees_tags_fts(tree):
    root, out = tree
    s = nas.build_index(root, out)
    assert s["count"] == 2 and s["added"] == 2 and s["errors"] == 0
    rows = _rows(out)
    assert set(rows) == {"Animaux/Chats/chat_noir.exp", "fleur.exp"}
    _, stitches, width, tags = rows["Animaux/Chats/chat_noir.exp"]
    assert stitches > 0 and width > 0
    assert {"animaux", "chats", "exp"} <= set(tags.split())
    con = sqlite3.connect(out / INDEX_DB)
    hit = con.execute("SELECT rel_path FROM pattern_fts WHERE pattern_fts MATCH 'chats'").fetchall()
    con.close()
    assert hit == [("Animaux/Chats/chat_noir.exp",)]
    rep = json.loads((out / REPORT).read_text())
    assert rep["ignored"] == {"txt": 1} and rep["exp_failures"] == []
    assert rep["summary"] == {"patterns": 2, "readable": 2, "exp_convertible": 2, "exp_failed": 0, "unreadable": 0}


def test_incremental(tree, monkeypatch):
    root, out = tree
    nas.build_index(root, out)
    calls = []
    real = indexer.sha256_file
    monkeypatch.setattr(indexer, "sha256_file", lambda p, *a: calls.append(p) or real(p, *a))
    s = nas.build_index(root, out)
    assert calls == [] and s["unchanged"] == 2 and _manifest(out)["version"] == 2
    f = root / "fleur.exp"
    make_pattern(f, seed=5)
    os.utime(f, ns=(1, 1))
    (root / "Animaux" / "Chats" / "chat_noir.exp").unlink()
    s = nas.build_index(root, out)
    assert [os.path.basename(c) for c in calls] == ["fleur.exp"]
    assert s["updated"] == 1 and s["removed"] == 1 and set(_rows(out)) == {"fleur.exp"}


def test_atomicite(tree, monkeypatch):
    root, out = tree
    nas.build_index(root, out)
    before = ((out / INDEX_DB).read_bytes(), (out / MANIFEST).read_bytes())
    make_pattern(root / "autre.exp", seed=3)
    real = os.replace

    def boom(src, dst):
        if str(dst).endswith(INDEX_DB):
            raise OSError("disque plein")
        return real(src, dst)

    monkeypatch.setattr(nas.os, "replace", boom)
    with pytest.raises(OSError):
        nas.build_index(root, out)
    assert ((out / INDEX_DB).read_bytes(), (out / MANIFEST).read_bytes()) == before
    assert not list(out.glob("*.tmp"))


def test_manifest_sha(tree):
    root, out = tree
    nas.build_index(root, out)
    m = _manifest(out)
    assert m["sha256"] == hashlib.sha256((out / INDEX_DB).read_bytes()).hexdigest()
    assert m["count"] == 2 and m["version"] == 1


def test_out_dans_root(tree):
    root, _ = tree
    assert nas.main(["--root", str(root), "--out", str(root / "idx")]) == 2
    assert not (root / "idx").exists()
    assert nas.main(["--root", str(root / "absent"), "--out", str(root.parent / "o")]) == 2


def test_settings_ignore_et_out_sous_settings(tree):
    root, _ = tree
    make_pattern(root / "settings" / "interne.exp", seed=3)
    make_pattern(root / "Animaux" / "settings" / "garde.exp", seed=4)
    out = root / "settings" / "embroidery_index"
    assert nas.main(["--root", str(root), "--out", str(out)]) == 0
    assert set(_rows(out)) == {"Animaux/Chats/chat_noir.exp", "fleur.exp", "Animaux/settings/garde.exp"}
    # --out par défaut = <root>/settings/embroidery_index
    assert nas.main(["--root", str(root)]) == 0
    # une ancienne base de travail contenant settings/ est nettoyée
    con = sqlite3.connect(out / ".work" / "work.sqlite")
    con.execute("INSERT INTO pattern(rel_path, sha256) VALUES('settings/vieux.exp', 'x')")
    con.commit()
    con.close()
    nas.build_index(root, out)
    assert "settings/vieux.exp" not in _rows(out)
    # autre emplacement sous root, ou sous settings voisin : refusé
    assert nas.main(["--root", str(root), "--out", str(root / "Animaux" / "idx")]) == 2
    assert nas.main(["--root", str(root), "--out", str(root / "settings2" / "idx")]) == 2


def test_illisible(tree):
    root, out = tree
    (root / "casse.pes").write_bytes(b"garbage" * 5)
    s = nas.build_index(root, out)
    assert s["errors"] == 1 and "casse.pes" not in _rows(out)
    assert [e["rel_path"] for e in json.loads((out / REPORT).read_text())["errors"]] == ["casse.pes"]


def test_sans_pyside6(tree):
    root, out = tree
    code = ("import sys, importlib.util; sys.modules['PySide6'] = None\n"
            f"s = importlib.util.spec_from_file_location('m', {str(SCRIPT)!r}); m = importlib.util.module_from_spec(s)\n"
            "s.loader.exec_module(m)\n"
            f"assert m.build_index({str(root)!r}, {str(out)!r})['count'] == 2\n")
    r = subprocess.run([sys.executable, "-c", code], check=False, capture_output=True, text=True, cwd=SCRIPT.parent.parent)
    assert r.returncode == 0, r.stderr


def test_thumbs(tree):
    root, out = tree
    nas.build_index(root, out, thumbs=True)
    con = sqlite3.connect(out / INDEX_DB)
    thumbs = [r[0] for r in con.execute("SELECT thumb FROM pattern")]
    con.close()
    assert len(thumbs) == 2 and all(t and (out / THUMBS / t).read_bytes()[:4] == b"\x89PNG" for t in thumbs)


def _modes(out):
    files = [out / INDEX_DB, out / MANIFEST, out / REPORT, *(out / THUMBS).iterdir()]
    return {f.name: f.stat().st_mode & 0o777 for f in files}


def test_modes_0644(tree):
    root, out = tree
    nas.build_index(root, out, thumbs=True)
    modes = _modes(out)
    assert len(modes) == 5 and set(modes.values()) == {0o644}


def test_exp_convertible(tree):
    root, out = tree
    make_pattern(root / "natif.pes", seed=4)
    nas.build_index(root, out)
    con = sqlite3.connect(out / INDEX_DB)
    rows = dict(con.execute("SELECT rel_path, exp_convertible FROM pattern"))
    con.close()
    assert rows["natif.pes"] == 1 and rows["fleur.exp"] == 1


def test_exp_non_convertible(tree, monkeypatch):
    root, out = tree
    from core import embroidery_engine as eng
    from core.convert import ConversionResult
    monkeypatch.setattr(eng, "convert_to_exp", lambda p: ConversionResult(error="écart trop grand"))
    make_pattern(root / "autre.pes", seed=3)
    s = nas.build_index(root, out)
    assert s["exp_failed"] == 1 and s["errors"] == 0
    rep = json.loads((out / REPORT).read_text())
    assert rep["exp_failures"] == [{"rel_path": "autre.pes", "reason": "écart trop grand"}]
    assert rep["summary"]["exp_failed"] == 1 and rep["summary"]["readable"] == 3


def test_reprise_apres_interruption(tree, monkeypatch):
    root, out = tree
    make_pattern(root / "troisieme.exp", seed=9)
    real, seen = nas.analyze, []

    def flaky(path, rel, with_thumb=False):
        if len(seen) == 2:
            raise KeyboardInterrupt
        seen.append(rel)
        return real(path, rel, with_thumb)

    monkeypatch.setattr(nas, "analyze", flaky)
    with pytest.raises(KeyboardInterrupt):
        nas.build_index(root, out)
    assert not (out / INDEX_DB).exists()
    monkeypatch.setattr(nas, "analyze", lambda p, r, with_thumb=False: seen.append(r) or real(p, r, with_thumb))
    s = nas.build_index(root, out)
    assert s["count"] == 3 and s["unchanged"] == 2 and s["added"] == 1 and len(seen) == 3


def test_garde_volume_vide(tree, capsys):
    root, out = tree
    nas.build_index(root, out)
    before = (out / INDEX_DB).read_bytes()
    empty = root.parent / "vide"
    empty.mkdir()
    assert nas.main(["--root", str(empty), "--out", str(out)]) == 3
    assert (out / INDEX_DB).read_bytes() == before and _manifest(out)["count"] == 2
    assert len(_rows(out)) == 2
    # la base de travail n'a pas non plus été vidée : le volume revenu, rien n'est réanalysé
    assert nas.build_index(root, out)["unchanged"] == 2


def test_rel_path_nfd_conserve(tree):
    import unicodedata
    root, out = tree
    name = unicodedata.normalize("NFD", "Éléphant.exp")
    make_pattern(root / name, seed=7)
    if not any(unicodedata.is_normalized("NFD", p.name) and p.name == name for p in root.iterdir()):
        pytest.skip("le système de fichiers normalise les noms")
    nas.build_index(root, out)
    assert name in _rows(out)


def test_limit_dir(tree):
    root, out = tree
    nas.build_index(root, out)
    (root / "fleur.exp").unlink()
    make_pattern(root / "Animaux" / "Chats" / "autre.exp", seed=8)
    (root / "Animaux" / "Chats" / "chat_noir.exp").unlink()
    s = nas.build_index(root, out, limit_dir="Animaux")
    assert s["removed"] == 1 and s["added"] == 1
    assert set(_rows(out)) == {"fleur.exp", "Animaux/Chats/autre.exp"}


def test_vignette_manquante_regeneree(tree):
    root, out = tree
    nas.build_index(root, out)
    s = nas.build_index(root, out, thumbs=True)
    assert s["unchanged"] == 2 and len(list((out / THUMBS).iterdir())) == 2


def test_reanalyse_echecs_si_moteur_change(tree, monkeypatch):
    root, out = tree
    work = out / ".work" / "work.sqlite"
    nas.build_index(root, out)
    con = sqlite3.connect(work)
    con.execute("UPDATE pattern SET exp_convertible=0, exp_error='vieux' WHERE rel_path='fleur.exp'")
    con.execute("INSERT OR REPLACE INTO meta VALUES('engine_version', '1')")
    con.commit()
    con.close()
    real, seen = nas.analyze, []
    monkeypatch.setattr(nas, "analyze", lambda p, r, with_thumb=False: seen.append(r) or real(p, r, with_thumb))
    s = nas.build_index(root, out)
    assert seen == ["fleur.exp"] and s["updated"] == 1 and s["exp_failed"] == 0
    con = sqlite3.connect(work)
    assert con.execute("SELECT value FROM meta WHERE key='engine_version'").fetchone()[0] == str(nas.ENGINE_VERSION)
    con.close()
    seen.clear()
    assert nas.build_index(root, out)["unchanged"] == 2 and seen == []
