"""Sources intouchables : garde centrale + empreinte avant/après un parcours complet."""
import hashlib
import os
import sqlite3
import unicodedata

import pytest

from core import source_guard as sg
from core.analyzer import Analyzer
from core.exporter import ExportError, export_files
from core.indexer import Indexer
from core.key_client import KeyClient
from core.preview.store import ThumbStore
from core.repos import MotifRepo, TagRepo
from tests.helpers_send import make_pattern, source_for


@pytest.fixture(autouse=True)
def clean_guard():
    sg.unprotect_all()
    yield
    sg.unprotect_all()


def fingerprint(root):
    out = {}
    for dp, dns, fns in os.walk(root):
        for n in dns + fns:
            p = os.path.join(dp, n)
            st = os.lstat(p)
            out[os.path.relpath(p, root)] = (st.st_size, st.st_mtime_ns,
                                             hashlib.sha256(open(p, "rb").read()).hexdigest()
                                             if os.path.isfile(p) else "dir")
    return out


def test_guard_real_paths_case_nfc_symlink_disabled(tmp_path):
    src = tmp_path / "Sources" / unicodedata.normalize("NFC", "Été")
    src.mkdir(parents=True)
    sg.add_provider(lambda: [str(src)])
    link = tmp_path / "lien"
    link.symlink_to(src)
    nfd = tmp_path / "Sources" / unicodedata.normalize("NFD", "Été") / "x.exp"
    for target in (src / "a.exp", src / "sous" / "b.exp", link / "c.exp", tmp_path / "Sources" / "ÉTÉ".replace("TÉ", "té") / "d.exp",
                   str(src) + "/../Été/e.exp", nfd, src):
        with pytest.raises(sg.SourceWriteRefused) as e:
            sg.assert_writable(target)
        assert "dossier source" in str(e.value)
    sg.assert_writable(tmp_path / "ailleurs" / "a.exp")
    sg.assert_writable(tmp_path / "Sources" / "Autre" / "a.exp")


def test_provider_includes_disabled_folders(ctx, corpus, tmp_path):
    f = ctx.folders.add(corpus)
    ctx.folders.set_enabled(f.id, False)
    with pytest.raises(sg.SourceWriteRefused):
        sg.assert_writable(corpus / "nouveau.exp")


def test_guard_keeps_last_roots_when_provider_raises(tmp_path):
    ok = {"v": True}

    def prov():
        if not ok["v"]:
            raise RuntimeError("database is locked")
        return [str(tmp_path)]
    sg.add_provider(prov)
    with pytest.raises(sg.SourceWriteRefused):
        sg.assert_writable(tmp_path / "x.exp")
    ok["v"] = False
    with pytest.raises(sg.SourceWriteRefused):
        sg.assert_writable(tmp_path / "x.exp")


def test_context_keeps_last_folders_when_list_raises(ctx, corpus, monkeypatch):
    ctx.folders.add(corpus)
    assert str(corpus) in ctx._protected_sources()
    monkeypatch.setattr(ctx.folders, "list", lambda: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    assert str(corpus) in ctx._protected_sources()


def test_every_writer_refuses_source(qapp, ctx, corpus, tmp_path, monkeypatch):
    ctx.folders.add(corpus)
    with pytest.raises(ExportError) as e:
        export_files([str(next(corpus.glob("*.exp")))], str(corpus))
    assert "dossier source" in str(e.value)
    from ui import printing
    with pytest.raises(sg.SourceWriteRefused):
        printing.make_pdf_writer(str(corpus / "c.pdf"))
    store = ThumbStore(corpus / "thumbs")
    from PIL import Image
    with pytest.raises(sg.SourceWriteRefused):
        store.put("a" * 64, [1], 64, Image.new("RGB", (4, 4)))
    assert not (corpus / "thumbs").exists()
    assert ctx.validate_source(str(corpus)) is None                       # une source reste ajoutable
    err = ctx.validate_data_dir(str(corpus / "sous"))
    assert err and "dossier source" in err                                 # données/cache/SD refusés dedans
    monkeypatch.setattr("core.paths.simulator_sd_dir", lambda: corpus / "sd")
    errs = []
    ctx.simulator.error.connect(errs.append)
    ctx.simulator.start()
    import time
    for _ in range(60):
        qapp.processEvents()
        time.sleep(0.05)
        if errs:
            break
    assert errs and not (corpus / "sd").exists()


def test_full_walk_leaves_source_untouched(ctx, tmp_path, key, qapp):
    src = tmp_path / "Maman" / "sous dossier"
    for i in range(4):
        make_pattern(src / f"Rose {i}.exp", i + 1)
    make_pattern(src / "Fleur.jef", 9)
    (src / "Notes.txt").write_text("hello")
    root = src.parent
    before = fingerprint(root)
    ctx.folders.add(root)
    Indexer(ctx.db).scan()
    Analyzer(ctx.db).run()
    repo = MotifRepo(ctx.db)
    motifs = repo.query(None, "titre", 0, 100, False)
    assert len(motifs) == 5
    # vignettes (cache hors source)
    from ui import thumbs
    store = ThumbStore(max_bytes=10**7)
    for m in motifs:
        img, cached = thumbs.render_image_ex(ctx.db, store, m, 128)
        assert img is not None and cached
    assert str(store.root).startswith(str(tmp_path / "appdata"))
    # tags, notes, favoris
    tags = TagRepo(ctx.db)
    tg = tags.create("Fleurs")
    tags.assign(tg.id, [m.id for m in motifs])
    repo.set_notes(motifs[0].id, "note")
    repo.set_favorite([motifs[0].id], True)
    # export USB
    usb = tmp_path / "usb"
    usb.mkdir()
    rep = export_files([m.paths[0].abs_path for m in motifs], str(usb))
    assert rep.ok == 5
    # PDF
    from ui import printing
    w = printing.make_pdf_writer(str(tmp_path / "out.pdf"))
    del w
    # envoi (clé simulée)
    from core import transfer as t
    sources = [t.source_from_motif(m) for m in motifs if m.format == "exp"]
    plan = t.build_plan(sources)
    cl = KeyClient(key.url)
    rep2 = t.send_batch(cl, plan, wait=lambda d: False)
    cl.close()
    assert rep2.ok == 4
    assert fingerprint(root) == before
