"""Partage : résolution des fichiers, presse-papiers, zip atomique, menu, feuille native (mockée)."""
import itertools
import threading
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pyembroidery
import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from core import grouping, source_guard
from core.analyzer import Analyzer
from core.indexer import Indexer
from core.repos import MotifRepo
from core.repositories import SourceFolderRepo
from ui import share

_SALT = itertools.count(1)


@pytest.fixture(scope="module", autouse=True)
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _reset():
    share.reset_session()
    yield
    share.reset_session()
    source_guard.unprotect_all()


def write_design(path: Path, w=50, h=50):
    path.parent.mkdir(parents=True, exist_ok=True)
    pat = pyembroidery.EmbPattern()
    s = next(_SALT)
    for x, y in ((0, 0), (w * 10, 0), (w * 10, h * 10), (0, h * 10), (w * 5 + s, h * 5)):
        pat.add_stitch_absolute(pyembroidery.STITCH, x - w * 5, y - h * 5)
    pat.add_command(pyembroidery.END)
    pyembroidery.write(pat, str(path))


class FakeRunner:
    """Exécution synchrone, même contrat que TaskRunner.submit."""

    def __init__(self):
        self.ev = threading.Event()

    def submit(self, fn, *, on_result=None, on_error=None, on_progress=None, **_):
        tc = SimpleNamespace(cancel=self.ev, cancelled=False,
                             progress=lambda d, t, n="": on_progress and on_progress(d, t, n))
        try:
            res = fn(tc)
        except Exception as exc:  # noqa: BLE001
            on_error and on_error(str(exc))
        else:
            on_result and on_result(res)
        return SimpleNamespace(cancel=self.ev.set)


@pytest.fixture
def corpus(db, tmp_path):
    root = tmp_path / "src"
    for ext in ("exp", "pes", "jef"):
        write_design(root / "fleur" / f"Rose.{ext}")
    (root / "fleur" / "Rose.inf").write_bytes(b"INF")
    (root / "fleur" / "Rose.bmp").write_bytes(b"BM")
    write_design(root / "lotus" / "Lotus.pes")
    write_design(root / "elf" / "1-ElfGirl-Legs-5X7-CIS.exp", 100, 150)
    write_design(root / "elf" / "1-ElfGirl-Legs-6X10-CIS.exp", 130, 220)
    SourceFolderRepo(db).add(root)
    Indexer(db).scan()
    Analyzer(db).run()
    grouping.apply(db)
    repo = MotifRepo(db)
    # toutes les cartes (chefs), tailles comprises : la grille n'expose plus que la représentante d'une famille
    cards = {r["title"]: r["id"] for r in db.connection().execute(
        "SELECT id, title FROM pattern WHERE lead_id IS NULL ORDER BY title")}
    ctx = SimpleNamespace(db=db, runner=FakeRunner())
    return SimpleNamespace(root=root, ctx=ctx, cards=cards, repo=repo)


def card(c, part):
    return next(i for t, i in c.cards.items() if part.lower() in t.lower())


def names(s):
    return sorted(p.name for p in s.files)


# --- resolve_files ------------------------------------------------------------------------------------
def test_default_is_exp_plus_companions(corpus):
    s = share.resolve_files(corpus.ctx, [card(corpus, "rose")])
    assert names(s) == ["Rose.bmp", "Rose.exp", "Rose.inf"]
    assert s.missing == [] and s.total_size == sum(p.stat().st_size for p in s.files)
    assert s.title == "Rose" and len(s.groups) == 1 and s.groups[0].name == "Rose"


def test_explicit_formats_and_all(corpus):
    rose = card(corpus, "rose")
    assert names(share.resolve_files(corpus.ctx, [rose], "pes")) == ["Rose.pes"]
    assert names(share.resolve_files(corpus.ctx, [rose], "jef")) == ["Rose.jef"]
    assert names(share.resolve_files(corpus.ctx, [rose], share.FORMAT_ALL)) == [
        "Rose.bmp", "Rose.exp", "Rose.inf", "Rose.jef", "Rose.pes"]
    s = share.resolve_files(corpus.ctx, [card(corpus, "lotus")], "jef")
    assert s.files == [] and any("JEF" in m for m in s.missing)


def test_without_exp_falls_back_to_best_format(corpus):
    s = share.resolve_files(corpus.ctx, [card(corpus, "lotus")])
    assert names(s) == ["Lotus.pes"] and s.missing == []


def test_sizes(corpus):
    sizes = share.sizes_of_card(corpus.ctx.db, card(corpus, "5X7"))
    assert len(sizes) == 2
    one = share.resolve_files(corpus.ctx, [card(corpus, "5X7")])
    assert len(one.files) == 1 and "5X7" in one.files[0].name
    allsz = share.resolve_files(corpus.ctx, [card(corpus, "5X7")], size_choice=share.SIZE_ALL)
    assert len(allsz.files) == 2 and len(allsz.groups) == 2
    assert len({g.name for g in allsz.groups}) == 2
    other = [s.card_id for s in sizes if s.card_id != card(corpus, "5X7")][0]
    pick = share.resolve_files(corpus.ctx, [card(corpus, "5X7")], size_choice=other)
    assert [p.name for p in pick.files] == [p.name for p in share.resolve_files(corpus.ctx, [other]).files]


def test_multi_selection_and_unknown(corpus):
    ids = [card(corpus, "rose"), card(corpus, "lotus"), 999999]
    s = share.resolve_files(corpus.ctx, ids)
    assert names(s) == ["Lotus.pes", "Rose.bmp", "Rose.exp", "Rose.inf"]
    assert len(s.groups) == 2 and s.title == "" and len(s.missing) == 1
    assert share.default_zip_name(s) == "Motifs (2).zip"


def test_missing_file_is_listed_not_raised(corpus):
    (corpus.root / "fleur" / "Rose.exp").unlink()
    s = share.resolve_files(corpus.ctx, [card(corpus, "rose")])
    assert s.missing and "Rose.exp" in s.missing[0]
    assert names(s) == ["Rose.pes"]                    # repli sur le meilleur format présent
    (corpus.root / "lotus" / "Lotus.pes").unlink()
    s = share.resolve_files(corpus.ctx, [card(corpus, "lotus")])
    assert s.files == [] and s.missing


# --- presse-papiers -----------------------------------------------------------------------------------
def test_copy_puts_urls_on_clipboard(corpus):
    msgs = []
    ctrl = share.ShareController(corpus.ctx, [card(corpus, "rose")], msgs.append)
    ctrl.copy_files()
    urls = [u.toLocalFile() for u in QApplication.clipboard().mimeData().urls()]
    assert sorted(Path(u).name for u in urls) == ["Rose.bmp", "Rose.exp", "Rose.inf"]
    assert msgs == ["3 fichiers copiés"]
    QApplication.clipboard().clear()      # sinon le QMimeData Python survit et bloque la sortie de l'interpréteur


# --- zip ----------------------------------------------------------------------------------------------
def test_zip_content_atomic_and_layout(corpus, tmp_path):
    s = share.resolve_files(corpus.ctx, [card(corpus, "rose"), card(corpus, "lotus")])
    dest = tmp_path / "out" / "x.zip"
    dest.parent.mkdir()
    rep = share.write_zip(s.groups, dest)
    assert rep.count == 4 and not rep.cancelled and dest.exists()
    with zipfile.ZipFile(dest) as z:
        assert sorted(z.namelist()) == ["Lotus/Lotus.pes", "Rose/Rose.bmp", "Rose/Rose.exp", "Rose/Rose.inf"]
        assert z.read("Rose/Rose.inf") == b"INF" and z.testzip() is None
    assert [p.name for p in dest.parent.iterdir()] == ["x.zip"]          # aucun .part résiduel


def test_zip_refuses_source_folder(corpus):
    source_guard.protect(corpus.root)
    s = share.resolve_files(corpus.ctx, [card(corpus, "rose")])
    with pytest.raises(share.ShareError, match="dossier source"):
        share.write_zip(s.groups, corpus.root / "fleur" / "bad.zip")
    assert not (corpus.root / "fleur" / "bad.zip").exists()


def test_zip_cancel_keeps_previous_file(corpus, tmp_path):
    s = share.resolve_files(corpus.ctx, [card(corpus, "rose")])
    dest = tmp_path / "keep.zip"
    dest.write_bytes(b"ancien")
    ev = threading.Event()
    ev.set()
    rep = share.write_zip(s.groups, dest, ev)
    assert rep.cancelled and dest.read_bytes() == b"ancien"
    assert not [p for p in tmp_path.iterdir() if p.name.endswith(".part")]


def test_zip_disk_full_message(corpus, tmp_path, monkeypatch):
    import errno
    s = share.resolve_files(corpus.ctx, [card(corpus, "rose")])
    monkeypatch.setattr(share.os, "replace", lambda *a: (_ for _ in ()).throw(OSError(errno.ENOSPC, "x")))
    with pytest.raises(share.ShareError, match="Disque plein"):
        share.write_zip(s.groups, tmp_path / "full.zip")
    assert not (tmp_path / "full.zip").exists()


def test_export_zip_controller(corpus, tmp_path, monkeypatch):
    monkeypatch.setattr(share.dialogs, "notify", lambda *a, **k: None)
    msgs = []
    ctrl = share.ShareController(corpus.ctx, [card(corpus, "rose")], msgs.append)
    assert ctrl.export_zip(dest=str(tmp_path / "rose")) is True        # extension ajoutée
    assert (tmp_path / "rose.zip").exists() and msgs[-1].startswith("Export terminé : rose.zip (3 fichiers")
    assert ctrl.busy is False and ctrl not in share._LIVE
    source_guard.protect(corpus.root)
    assert ctrl.export_zip(dest=str(corpus.root / "no.zip")) is False
    assert "refusé" in msgs[-1]


# --- menu ---------------------------------------------------------------------------------------------
_MENUS = []


def build(ctx, ids, on_done=None):
    parent = QMenu()
    _MENUS.append(parent)
    return share.build_share_menu(parent, ctx, ids, on_done)


def acts(menu):
    return {a.text(): a for a in menu.actions() if a.text()}


def sub(menu, text):
    a = acts(menu)[text]
    _MENUS.append(a)  # garder l'action : PySide6 6.7 invalide le sous-menu quand elle disparaît
    return a.menu()


def test_menu_actions(corpus, monkeypatch):
    monkeypatch.setattr(share, "NATIVE_AVAILABLE", True)
    m = build(corpus.ctx, [card(corpus, "rose")], lambda t: None)
    a = acts(m)
    assert {"Partager…", "Copier les fichiers", "Exporter en .zip…", "Format"} <= set(a)
    assert "Taille" not in a
    assert all(a[k].isEnabled() for k in ("Partager…", "Copier les fichiers", "Exporter en .zip…"))
    fmt = [x.text() for x in a["Format"].menu().actions()]
    assert fmt == ["EXP + compagnons", "PES", "JEF", "Tous les formats"]


def test_menu_size_submenu_and_choice_memory(corpus):
    m = build(corpus.ctx, [card(corpus, "5X7")])
    sizes = acts(sub(m, "Taille"))
    assert len(sizes) == 3 and "Toutes les tailles" in sizes
    sizes["Toutes les tailles"].trigger()
    assert share.SESSION.size == share.SIZE_ALL
    acts(sub(m, "Format"))["PES"].trigger()
    assert share.SESSION.format == "pes"
    m2 = build(corpus.ctx, [card(corpus, "5X7")])      # mémorisé
    assert acts(sub(m2, "Taille"))["Toutes les tailles"].isChecked()
    assert acts(sub(m2, "Format"))["PES"].isChecked()
    assert not acts(m2)["Copier les fichiers"].isEnabled()                              # aucun PES sur Elf


def test_menu_disabled_without_files(corpus):
    (corpus.root / "lotus" / "Lotus.pes").unlink()
    m = build(corpus.ctx, [card(corpus, "lotus")])
    a = acts(m)
    for k in ("Partager…", "Copier les fichiers", "Exporter en .zip…"):
        assert not a[k].isEnabled() and a[k].toolTip()


def test_menu_native_unavailable(corpus, monkeypatch):
    monkeypatch.setattr(share, "NATIVE_AVAILABLE", False)
    a = acts(build(corpus.ctx, [card(corpus, "rose")]))
    assert not a["Partager…"].isEnabled() and a["Partager…"].toolTip() == "Partage macOS indisponible"
    assert a["Copier les fichiers"].isEnabled() and a["Exporter en .zip…"].isEnabled()


# --- feuille native (mockée) ----------------------------------------------------------------------------
@pytest.mark.skipif(not share.NATIVE_AVAILABLE, reason="pyobjc indisponible")
def test_native_share_builds_nsurls_and_calls_picker(tmp_path, monkeypatch):
    f = tmp_path / "a b.exp"
    f.write_bytes(b"x")
    urls = share.make_nsurls([f])
    assert str(urls[0].path()) == str(f) and urls[0].isFileURL()
    calls = []
    monkeypatch.setattr(share, "_native_view", lambda w: "VIEW")
    monkeypatch.setattr(share, "_present_picker", lambda u, v, r: calls.append((u, v, r)))
    w = QWidget()
    w.resize(300, 200)
    assert share.native_share(w, [f], w.mapToGlobal(QPoint(10, 20))) is True
    (u, v, r), = calls
    assert v == "VIEW" and len(u) == 1 and (r.origin.x, r.origin.y) == (10, 20)
    assert share.native_share(w, []) is False


def test_native_share_controller_unavailable_message(corpus, monkeypatch):
    monkeypatch.setattr(share, "NATIVE_AVAILABLE", False)
    msgs = []
    share.ShareController(corpus.ctx, [card(corpus, "rose")], msgs.append, QWidget()).share_native()
    assert msgs == ["Partage macOS indisponible."]


def test_many_files_proposes_zip(corpus, monkeypatch, tmp_path):
    monkeypatch.setattr(share, "MAX_NATIVE_FILES", 2)
    seen = []
    monkeypatch.setattr(share, "_ask_zip_instead", lambda p, n, size: seen.append(n) or None)
    ctrl = share.ShareController(corpus.ctx, [card(corpus, "rose")], lambda t: None, QWidget())
    ctrl.share_native()
    assert seen == [3]


def test_grid_context_menu_has_share_submenu(qtbot, dwin):
    """Clic droit sur une carte : sous-menu « Autres partages » avec ses trois actions."""
    from PySide6.QtCore import QPoint
    dwin.grid.select_all()
    qtbot.waitUntil(lambda: bool(dwin.state.selection), timeout=3000)
    menu = dwin.build_grid_menu(QPoint(10, 10))
    sub_menu = sub(menu, "Autres partages")
    texts = [a.text() for a in sub_menu.actions() if a.text()]
    assert {"Partager…", "Copier les fichiers", "Exporter en .zip…"} <= set(texts)
    QApplication.clipboard().clear()
