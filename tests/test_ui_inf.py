"""Indicateur .INF de la grille, fils (.INF) des Propriétés, câblage variante choisie -> aperçu / envoi / source."""
from __future__ import annotations

import pytest
from PySide6.QtWidgets import QMenu
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QFont, QImage, QPainter

from core import palettes
from core.analyzer import Analyzer
from core.indexer import Indexer
from core.models import Motif
from core.palettes import PaletteEntry
from tests.helpers_send import make_pattern
from tests.test_link_fake import ok, sd_files
from ui import link as lk, send_queue as sq
from ui.main_window import GROUPING_VERSION, KEY_GROUPING, MainWindow
from ui.theme import tokens as tk
from ui.widgets import cards
from ui.widgets.inf_section import COLLAPSE_OVER


def entries(n: int, brand="Isacord") -> bytes:
    return palettes.build_inf([PaletteEntry(0x102030 + 0x080808 * i, f"Fil {i + 1}" if i % 2 == 0 else None,
                                            brand, str(1100 + i)) for i in range(n)])


@pytest.fixture
def lib(ctx, tmp_path):
    root = tmp_path / "motifs_inf"
    for name, seed in (("bon", 1), ("tronque", 2), ("illisible", 3), ("sans", 4)):
        make_pattern(root / f"{name}.exp", seed=seed, n=60)
    (root / "bon.inf").write_bytes(entries(3))
    (root / "tronque.inf").write_bytes(entries(3)[:-9])                  # fichier tronqué : partial
    (root / "illisible.inf").write_bytes(b"hello world\nfoo")             # rien d'exploitable : invalid
    for ext in ("jef", "pes", "exp"):                                     # une carte à 3 variantes, .inf sur l'EXP
        make_pattern(root / f"multi.{ext}", seed=7, n=60)
    (root / "multi.inf").write_bytes(entries(2))                  # = 2 blocs : aucun avertissement d'envoi
    make_pattern(root / "longue.exp", seed=8, n=60)
    (root / "longue.inf").write_bytes(entries(14))
    ctx.folders.add(root)
    Indexer(ctx.db).scan()
    Analyzer(ctx.db).run()
    return root


@pytest.fixture
def iwin(qtbot, ctx, lib):
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.resize(1280, 800)
    w.show()
    qtbot.waitUntil(ok(lambda: ctx.settings.get(KEY_GROUPING) == GROUPING_VERSION), timeout=8000)
    qtbot.waitUntil(ok(lambda: w.state.total == 6 and not w.state.query_pending), timeout=8000)
    return w


def card(w, title):
    return next(m for m in w.grid.motifs.rows if m.title == title)


def open_card(qtbot, w, title):
    m = card(w, title)
    w.state.set_selection([m.id])
    pp = w.properties
    qtbot.waitUntil(ok(lambda: pp._pid == m.id and pp.variants.rows), timeout=3000)
    return m, pp


def pick(pp, fmt):
    row = next(r for r in pp.variants.rows if r.motif.format == fmt)
    pp.variants.select(row.motif.id, emit=True)
    return row.motif


# --- 1. indicateur de la grille -----------------------------------------------------------------------------
def test_inf_status_on_cards(qtbot, iwin):
    got = {m.title: m.inf_status for m in iwin.grid.motifs.rows}
    assert got == {"bon": "ok", "tronque": "partial", "illisible": "invalid", "sans": None, "multi": "ok", "longue": "ok"}


def test_inf_status_costs_one_query_per_page(qtbot, iwin, monkeypatch):
    from core.repos import InfRepo
    calls = []
    real = InfRepo.inf_status_by_card
    monkeypatch.setattr(InfRepo, "inf_status_by_card", lambda self, ids: calls.append(1) or real(self, ids))
    iwin.state.motifs.query()
    assert len(calls) == 1


def test_inf_badge_text_tooltip_and_accessibility(qtbot, iwin):
    model = iwin.grid.motifs
    texts = {}
    for title in ("bon", "tronque", "illisible", "sans"):
        idx = model.index(model.row_of(card(iwin, title).id))
        texts[title] = (idx.data(Qt.ItemDataRole.ToolTipRole),)
    assert "Palette .INF présente" in texts["bon"][0]
    assert "Palette .INF incomplète" in texts["tronque"][0]
    assert "Palette .INF illisible" in texts["illisible"][0]
    assert "INF" not in texts["sans"][0]
    acc = model.index(model.row_of(card(iwin, "bon").id)).data(Qt.ItemDataRole.AccessibleTextRole)
    assert "palette .inf présente" in acc
    assert cards.inf_label("ok") == "INF" and cards.inf_label("partial") == "INF !" and cards.inf_label(None) == ""


def _badge_image(m: Motif, width: int) -> tuple[QImage, int]:
    img = QImage(width, 16, QImage.Format.Format_ARGB32)
    img.fill(0)
    p = QPainter(img)
    p.setFont(QFont())
    used = cards.paint_badges(p, QRect(0, 0, width, 16), m, tk.JOUR)
    p.end()
    return img, used


def test_badges_never_overflow_with_inf(qtbot):
    base = dict(id=1, sha256="x", title="t", format="exp", formats=("exp", "jef", "pes", "vp3", "hus", "sew"))
    for status in (None, "ok", "partial", "invalid"):
        for width in (40, 60, 90, 140, 400):
            _img, used = _badge_image(Motif(**base, inf_status=status), width)
            assert used <= width
    # assez large : tout est dessiné, l'INF occupe plus de place que sans
    assert _badge_image(Motif(**base, inf_status="ok"), 400)[1] > _badge_image(Motif(**base), 400)[1]
    # étroit : « +n » reste le mécanisme de repli, l'INF cède avant lui
    narrow = Motif(**base, inf_status="ok")
    assert _badge_image(narrow, 70)[1] <= 70


# --- 2. Propriétés : fils du .INF -------------------------------------------------------------------------------
def test_properties_show_thread_sequence_for_variant(qtbot, iwin):
    m, pp = open_card(qtbot, iwin, "longue")
    inf = pp.inf
    assert inf.status.text().startswith(".INF présent") and "14 fils" in inf.status.text()
    assert [r._th.index for r in inf.rows] == list(range(1, 15))              # ordre de couture
    assert inf.rows[0]._th.name == "Fil 1" and inf.rows[0]._th.brand == "Isacord"
    assert inf.rows[1]._th.name is None and "#" in inf.rows[1].toolTip()       # hex si pas de nom
    assert "Isacord 1100" in inf.rows[0].toolTip()
    assert len(inf.rows) > COLLAPSE_OVER and inf.toggle.isVisible() and not inf.list.isVisible()
    assert inf.toggle.text() == "Afficher les 14 fils"
    inf.toggle.setChecked(True)
    qtbot.waitUntil(ok(inf.list.isVisible), timeout=2000)
    assert inf.toggle.text() == "Masquer les 14 fils"
    m, pp = open_card(qtbot, iwin, "multi")
    pick(pp, "jef")                                  # le .inf du radical est aussi compagnon des autres variantes
    assert inf.status.text().startswith(".INF présent · 2 fils") and len(inf.rows) == 2
    assert inf.toggle.isVisible()                                          # l'ouverture choisie est conservée


def test_properties_fallback_without_inf(qtbot, iwin):
    _m, pp = open_card(qtbot, iwin, "sans")
    assert pp.inf.status.text().startswith("Pas de fichier .INF — couleurs issues de ")
    assert pp.inf.status.property("role") == "secondary" and not pp.inf.rows
    pick(pp, "exp")
    assert pp.inf.status.text().startswith("Pas de fichier .INF") and not pp.inf.rows


def test_properties_chef_uses_card_inf_and_short_list_is_open(qtbot, iwin):
    m, pp = open_card(qtbot, iwin, "bon")
    inf = pp.inf
    assert pp.selected_variant_id is None and len(inf.rows) == 3
    assert inf.toggle.isVisible() and not inf.list.isVisible()            # repliée par défaut
    assert inf.status.text().startswith(".INF présent · 3 fils")
    m2, _ = open_card(qtbot, iwin, "sans")
    assert "Pas de fichier .INF" in inf.status.text() and not inf.rows


def test_properties_partial_and_invalid_messages(qtbot, iwin):
    _m, pp = open_card(qtbot, iwin, "tronque")
    assert pp.inf.status.text().startswith(".INF incomplet : ") and pp.inf.status.property("role") == "warning"
    assert pp.inf.rows                                                       # fils lisibles quand même
    open_card(qtbot, iwin, "illisible")
    assert pp.inf.status.text().startswith(".INF illisible : ") and not pp.inf.rows


# --- 3. câblage de la variante choisie ----------------------------------------------------------------------------
def test_preview_shows_chosen_variant_else_chef(qtbot, iwin):
    m, pp = open_card(qtbot, iwin, "multi")
    iwin.open_preview(m.id)
    assert iwin.preview_dialog.motif.id == m.id                              # aucune variante choisie : le chef
    v = pick(pp, "pes" if m.format != "pes" else "jef")
    iwin.open_preview(m.id)
    dlg = iwin.preview_dialog
    assert dlg.motif.id == v.id and dlg.motif.has_exp                         # la variante, formats de la carte
    iwin._preview_current()
    assert dlg.motif.id == v.id
    # une autre carte : la variante choisie ne la concerne pas
    other = card(iwin, "bon")
    iwin.open_preview(other.id)
    assert iwin.preview_dialog.motif.id == other.id


def test_reveal_uses_chosen_variant(qtbot, iwin, monkeypatch):
    seen = []
    monkeypatch.setattr("ui.main_window.reveal", lambda p: seen.append(p) or True)
    m, pp = open_card(qtbot, iwin, "multi")
    assert iwin.reveal_selection()
    v = pick(pp, "pes" if m.format != "pes" else "jef")
    assert iwin.reveal_selection() and seen[-1].endswith("." + v.format)


def test_send_chosen_exp_variant_with_its_inf_in_simulation(qtbot, ctx, iwin):
    ctx.settings.set("send_colors_step", False)         # envoi direct : pas d'étape « couleurs »
    ctx.link.set_fake(True)
    qtbot.waitUntil(ok(lambda: ctx.link.state.kind == lk.READY), timeout=8000)
    m, pp = open_card(qtbot, iwin, "multi")
    pick(pp, "exp")
    assert sd_files() == []
    iwin.act_send.trigger()
    assert len(ctx.queue.jobs) == 1
    job = ctx.queue.jobs[0]
    assert job.plan[0].source.path.lower().endswith("multi.exp")
    qtbot.waitUntil(ok(lambda: job.status == sq.DONE), timeout=15000)
    name = job.plan[0].machine_name
    stem = name.rsplit(".", 1)[0]
    assert sd_files() == sorted([name, stem + ".INF"])                       # l'EXP choisi + son .INF


def test_send_non_exp_variant_keeps_plan_logic(qtbot, ctx, iwin):
    m, pp = open_card(qtbot, iwin, "multi")
    pick(pp, "jef" if m.format != "jef" else "pes")
    assert iwin._send_target(m.id) == m.id                                   # pas un EXP : logique de carte inchangée
    exp_id = next(r.motif.id for r in pp.variants.rows if r.motif.format == "exp")
    pp.variants.select(exp_id, emit=True)
    assert iwin._send_target(m.id) == exp_id
    iwin.state.set_selection([m.id, card(iwin, "bon").id])                   # multiple : inchangé
    assert iwin.chosen_variant(m.id) is None and iwin._send_target(m.id) == m.id


def test_send_dialog_uses_chosen_exp_variant(qtbot, ctx, iwin):
    m, pp = open_card(qtbot, iwin, "multi")
    exp_id = next(r.motif.id for r in pp.variants.rows if r.motif.format == "exp")
    pp.variants.select(exp_id, emit=True)
    ctx.link.set_fake(False, reopen=False)
    dlg = iwin.open_send()
    assert dlg is not None
    try:
        assert [it.source.pattern_id for it in dlg.plan] == [exp_id]
    finally:
        dlg.close()


# --- 4. toast ------------------------------------------------------------------------------------------------------------
def test_job_finished_toast_mentions_warnings(qtbot, iwin):
    said = []
    iwin.toast.say = said.append
    job = sq.Job("Rose", status=sq.DONE, warnings=["BMP refusé"])
    iwin._job_finished(job)
    assert said[-1] == "« Rose » envoyé · 1 avertissement"
    job.warnings = ["a", "b"]
    iwin._job_finished(job)
    assert said[-1] == "« Rose » envoyé · 2 avertissements"
    job.warnings = []
    iwin._job_finished(job)
    assert said[-1] == "« Rose » envoyé"


# --- format par défaut de la machine & document PDF du dossier ----------------------------------------------
def test_machine_format_setting_and_share_default(qtbot, ctx):
    from core.formats.registry import machine_format
    from ui import share
    from ui.widgets.general_settings import GeneralSettings
    assert machine_format(ctx.settings) == "exp"
    ctx.settings.set("machine_format", "zzz")
    assert machine_format(ctx.settings) == "exp"                    # valeur inconnue : repli EXP
    g = GeneralSettings(ctx)
    qtbot.addWidget(g)
    g.format_box.setCurrentIndex(g.format_box.findData("jef"))
    assert ctx.settings.get("machine_format") == "jef"
    share.reset_session()
    assert share.session_format(ctx) == "jef"                       # le partage propose le format machine
    share.SESSION.format = "pes"
    assert share.session_format(ctx) == "pes"                       # un choix explicite de session prime
    share.reset_session()


def test_reveal_prefers_machine_format(qtbot, ctx, iwin, monkeypatch):
    seen = []
    monkeypatch.setattr("ui.main_window.reveal", lambda p: seen.append(p) or True)
    ctx.settings.set("machine_format", "jef")
    m, pp = open_card(qtbot, iwin, "multi")
    assert iwin.reveal_selection() and seen[-1].endswith(".jef")
    pp.formats_btn.click()
    assert "JEF (machine)" in pp.f_format.text()


def test_pdf_button_only_when_pdf_in_folder(qtbot, iwin, lib, monkeypatch):
    from PySide6.QtGui import QDesktopServices
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", staticmethod(lambda u: opened.append(u.toLocalFile()) or True))
    m, pp = open_card(qtbot, iwin, "multi")
    assert pp.pdf_btn.isHidden()
    (lib / "notice.pdf").write_bytes(b"%PDF-1.4")
    (lib / "multi.pdf").write_bytes(b"%PDF-1.4")
    pp._load_one()
    assert not pp.pdf_btn.isHidden() and not pp.pdf_arrow.isHidden()           # bouton partagé
    assert [t for t, _ in pp.pdf_menu_entries()] == ["multi.pdf", "notice.pdf"]   # même nom d'abord
    pp._pdf_menu()
    menu = pp.findChildren(QMenu)[-1]
    menu.actions()[1].trigger()
    assert opened[-1].endswith("notice.pdf")
    (lib / "notice.pdf").unlink()
    pp._load_one()
    assert pp.pdf_arrow.isHidden()
    pp.pdf_btn.click()
    assert opened[-1].endswith("multi.pdf")
    from ui import workshop_sheet as ws                                          # fiche atelier enregistrée ailleurs
    sheet = lib.parent / "fiche.pdf"
    sheet.write_bytes(b"%PDF-1.4")
    ws.remember_sheet(iwin._ctx.settings, [pp._cid], str(sheet))
    pp.refresh_pdfs()
    assert not pp.pdf_arrow.isHidden()
    assert [t for t, _ in pp.pdf_menu_entries()] == ["multi.pdf", "Fiche atelier : fiche.pdf"]
