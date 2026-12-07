"""Familles de tailles dans l'interface : une vignette par famille, badge « n tailles », aperçu à tailles,
bouton d'envoi scindé, Propriétés « Tailles », favoris/tags portés par la famille, notes propres à chaque taille."""
from __future__ import annotations

import itertools
import math

import pyembroidery
import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QFont, QFontMetrics, QImage, QPainter
from PySide6.QtTest import QTest

from core import grouping, palettes
from core.analyzer import Analyzer
from core.indexer import Indexer
from core.models import Filtres, Motif
from core.palettes import PaletteEntry
from core.repos import MotifRepo
from core.repos.families import FamilyRepo
from tests.test_link_fake import ok, sd_files
from tests.test_sizes import ELF
from ui import link as lk, send_queue as sq
from ui.main_window import GROUPING_VERSION, KEY_GROUPING, MainWindow
from ui.theme import tokens as tk
from ui.widgets import cards
from ui.widgets.grid import MotifRole
from ui.widgets.size_widgets import size_menu_text

LABELS = ["5X7", "6X10", "8X12", "10X16"]
_SALT = itertools.count(1)


def write_exp(path, w, h):
    """Ellipse de w × h mm exactement (361 points, un point intérieur propre à chaque fichier : sha256 distincts)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    pat = pyembroidery.EmbPattern()
    for i in range(361):
        a = math.radians(i)
        pat.add_stitch_absolute(pyembroidery.STITCH, round(w * 5 * math.cos(a)), round(h * 5 * math.sin(a)))
    pat.add_stitch_absolute(pyembroidery.STITCH, next(_SALT), 0)
    pat.add_stitch_absolute(pyembroidery.STITCH, 0, h * 2)
    pat.add_command(pyembroidery.END)
    pyembroidery.write(pat, str(path))


@pytest.fixture
def lib(ctx, tmp_path):
    root = tmp_path / "motifs_tailles"
    for part in ("1-ElfGirl-Legs", "2-ElfGirl-Arms"):
        for _, lab, w, h in ELF:
            write_exp(root / "ElfGirl" / f"{part}-{lab}-CIS.exp", w, h)
    write_exp(root / "ElfGirl" / "1-ElfGirl-Legs-10X16-CIS.pes", 230, 380)      # un PES : seulement sur la grande taille
    (root / "ElfGirl" / "1-ElfGirl-Legs-5X7-CIS.inf").write_bytes(palettes.build_inf(
        [PaletteEntry(0x102030, "Fil 1", "Isacord", "1100")]))
    write_exp(root / "petits" / "Rose-4X4-CIS.exp", 85, 85)                       # petite famille : envoi direct possible
    write_exp(root / "petits" / "Rose-5X5-CIS.exp", 115, 115)
    (root / "petits" / "Rose-4X4-CIS.inf").write_bytes(palettes.build_inf([PaletteEntry(0x203040, "Fil 1", "Isacord", "1100")]))
    write_exp(root / "simples" / "Fleur.exp", 60, 60)
    write_exp(root / "simples" / "Poire.exp", 80, 70)
    write_exp(root / "simples" / "Poire.pes", 80, 70)
    ctx.folders.add(root)
    Indexer(ctx.db).scan()
    Analyzer(ctx.db).run()
    grouping.apply(ctx.db)
    return root


@pytest.fixture
def swin(qtbot, ctx, lib):
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.resize(1280, 800)
    w.show()
    qtbot.waitUntil(ok(lambda: ctx.settings.get(KEY_GROUPING) == GROUPING_VERSION), timeout=8000)
    qtbot.waitUntil(ok(lambda: w.state.total == 5 and not w.state.query_pending), timeout=8000)
    return w


def row(w, needle):
    return next(m for m in w.grid.motifs.rows if needle in m.title)


def legs(w):
    return row(w, "Legs")


def rose(w):
    return row(w, "Rose")


def size_cards(w, m=None):
    return {s.size_label: s.card_id for s in FamilyRepo(w._ctx.db).sizes_of((m or legs(w)).id)}


# --- 1. grille par unité -----------------------------------------------------------------------------------
def test_one_tile_per_family_with_representative(swin):
    titles = [m.title for m in swin.grid.motifs.rows]
    assert len(titles) == 5 and sum("ElfGirl" in t for t in titles) == 2
    m = legs(swin)
    assert "6X10" in m.title and m.family_id == m.id and m.size_label == "6X10"        # représentante : 6X10
    assert m.n_sizes == 4 and m.size_labels == tuple(LABELS)
    assert m.unit_formats == ("exp", "pes") and m.formats == ("exp",)                  # carte seule : EXP
    single = row(swin, "Fleur")
    assert single.n_sizes == 1 and single.size_labels == () and single.unit_formats == () and single.family_id is None


def test_counts_are_per_unit_everywhere(swin, ctx):
    from ui import startup
    from ui.widgets.folders_tree import build_counts
    repo = MotifRepo(ctx.db)
    assert repo.count() == 5 and swin.state.total == 5
    assert startup.snapshot(ctx).patterns == 5
    assert max(len(v) for v in build_counts(ctx.db).values()) == 5
    assert repo.counts_by_type() == {"exp": 5, "pes": 2}                  # Legs (10X16 en PES) et Poire
    assert "5 motifs" in swin.count_label.text()


def test_filters_satisfied_by_any_size_or_format(swin, ctx):
    repo = MotifRepo(ctx.db)
    pes = repo.query(Filtres(types=("pes",)))
    assert sorted(m.title.split("-")[1] if "Elf" in m.title else m.title for m in pes) == ["ElfGirl", "Poire"]
    assert repo.count(Filtres(types=("pes",))) == 2
    assert [m.id for m in repo.query(Filtres(texte="Legs 10x16"))] == [legs(swin).id]     # titre d'une autre taille
    assert repo.count(Filtres(texte="10x16")) == 2                                         # Legs et Arms
    assert repo.count(Filtres(sans_tag=True)) == 5


def test_favorite_and_tags_are_carried_by_the_family(swin, ctx):
    repo, m = MotifRepo(ctx.db), legs(swin)
    cards_ = size_cards(swin)
    repo.set_favorite([m.id], True)
    assert all(repo.get(c).favorite for c in cards_.values())
    assert repo.count(Filtres(favoris=True)) == 1
    repo.set_favorite([cards_["8X12"]], False)                                             # retrait depuis une autre taille
    assert not any(repo.get(c).favorite for c in cards_.values()) and repo.count(Filtres(favoris=True)) == 0
    tags = swin.state.tags
    tag = tags.create("jambes")
    assert tags.assign(tag.id, [m.id]) == 1
    assert all(t.name == "jambes" for c in cards_.values() for t in repo.get(c).tags)
    assert next(t for t in tags.list() if t.id == tag.id).count == 1                       # une unité, pas quatre
    assert repo.count(Filtres(tags_tous=(tag.id,))) == 1 and repo.count(Filtres(sans_tag=True)) == 4
    tags.unassign(tag.id, [cards_["10X16"]])
    assert not any(repo.get(c).tags for c in cards_.values())


def test_notes_stay_with_their_size(swin, ctx):
    repo = MotifRepo(ctx.db)
    c = size_cards(swin)
    repo.set_notes(c["6X10"], "fil rouge")
    repo.set_notes(c["8X12"], "fil bleu")
    assert repo.get(c["6X10"]).notes == "fil rouge" and repo.get(c["8X12"]).notes == "fil bleu"
    assert repo.get(c["5X7"]).notes == ""
    repo.set_notes(c["6X10"], "")
    assert repo.get(c["8X12"]).notes == "fil bleu"                                          # jamais vidée par une autre taille
    repo.set_favorite([c["6X10"]], True)
    assert repo.get(c["8X12"]).notes == "fil bleu"


# --- 2. carte ------------------------------------------------------------------------------------------------------
def _badges(m: Motif, width: int):
    img = QImage(width, 16, QImage.Format.Format_ARGB32)
    img.fill(0)
    p = QPainter(img)
    p.setFont(QFont())
    used = cards.paint_badges(p, QRect(0, 0, width, 16), m, tk.JOUR)
    p.end()
    return used


def test_size_badge_text_tooltip_and_no_overflow(swin):
    m = legs(swin)
    fm = QFontMetrics(cards.badge_font(QFont()))
    assert cards.size_badge(m, fm, 400) == "4 tailles" and cards.size_badge(m, fm, 90) == "×4"
    assert cards.size_badge(row(swin, "Fleur"), fm, 400) == ""
    assert cards.sizes_text(m) == "4 tailles : 5X7, 6X10, 8X12, 10X16 · formats EXP, PES"
    idx = swin.grid.motifs.index(swin.grid.motifs.row_of(m.id))
    assert cards.sizes_text(m) in idx.data(Qt.ItemDataRole.ToolTipRole)
    assert "4 tailles" in idx.data(Qt.ItemDataRole.AccessibleTextRole)
    fl = swin.grid.motifs.index(swin.grid.motifs.row_of(row(swin, "Fleur").id))
    assert "tailles" not in fl.data(Qt.ItemDataRole.ToolTipRole) and "tailles" not in fl.data(
        Qt.ItemDataRole.AccessibleTextRole)
    import dataclasses
    for status in (None, "ok", "invalid"):
        for width in (30, 50, 70, 90, 140, 400):
            assert _badges(dataclasses.replace(m, inf_status=status), width) <= width
    assert _badges(m, 400) > _badges(row(swin, "Fleur"), 400) - 1                           # le badge de tailles occupe de la place


def test_rows_data_costs_no_query_per_card(swin, ctx):
    n = []
    ctx.db.connection().set_trace_callback(lambda sql: n.append(sql))
    try:
        MotifRepo(ctx.db).query(Filtres(), "titre", 0, 100)
    finally:
        ctx.db.connection().set_trace_callback(None)
    assert len([s for s in n if "size_label" in s and "size_area" in s]) == 1              # une requête de tailles par page


# --- 3. aperçu -----------------------------------------------------------------------------------------------------
def open_preview(qtbot, w, m):
    w.state.set_selection([m.id])
    w.open_preview(m.id)
    dlg = w.preview_dialog
    qtbot.waitUntil(ok(lambda: dlg.image.pixmap() is not None), timeout=8000)
    return dlg


def test_preview_size_selector_and_page_keys(qtbot, swin):
    m = legs(swin)
    c = size_cards(swin)
    dlg = open_preview(qtbot, swin, m)
    assert dlg.size_picker.isVisibleTo(dlg) and list(dlg.size_picker.buttons) == [c[x] for x in LABELS]
    assert [b.text() for b in dlg.size_picker.buttons.values()] == LABELS
    assert dlg.card_id == c["6X10"] and dlg.size_picker.buttons[c["6X10"]].isChecked()
    assert "6X10" in dlg.info.text() and "130 × 220 mm" in dlg.info.text()
    got = []
    dlg.size_changed.connect(got.append)
    QTest.keyClick(dlg, Qt.Key.Key_PageDown)
    assert dlg.card_id == c["8X12"] and dlg.size_picker.buttons[c["8X12"]].isChecked() and got == [c["8X12"]]
    assert "180 × 280 mm" in dlg.info.text() and dlg.windowTitle() == swin.state.motifs.get(c["8X12"]).title
    QTest.keyClick(dlg, Qt.Key.Key_PageDown)
    QTest.keyClick(dlg, Qt.Key.Key_PageDown)                                               # fin de liste : sans effet
    assert dlg.card_id == c["10X16"] and got[-1] == c["10X16"] and len(got) == 2
    QTest.keyClick(dlg, Qt.Key.Key_PageUp)
    assert dlg.card_id == c["8X12"]
    qtbot.waitUntil(ok(lambda: dlg.image.pixmap() is not None))
    tgt, box = dlg.image.target(), dlg.image.rect()
    assert box.contains(tgt.toRect()) and tgt.width() > 0                                  # image ajustée au cadre
    dlg.resize(420, 400)
    qtbot.wait(50)
    assert dlg.image.rect().contains(dlg.image.target().toRect())
    dlg.size_picker.buttons[c["5X7"]].click()                                              # clic sur un segment
    assert dlg.card_id == c["5X7"]
    dlg.close()


def test_preview_arrows_change_motif_and_keep_size_label(qtbot, swin):
    c = size_cards(swin)
    dlg = open_preview(qtbot, swin, legs(swin))
    dlg.show_size(c["8X12"])
    seen = {dlg.motif.title}
    for _ in range(6):                                                                     # parcourt les motifs
        if not dlg.step(1):
            break
        seen.add(dlg.motif.title)
        if "Arms" in dlg.motif.title:
            assert dlg.size_label == "8X12" and "8X12" in dlg.motif.title                  # même taille retrouvée
            assert dlg.size_picker.isVisibleTo(dlg) and dlg.send_btn.text() == "Envoyer · 8X12"
        if "Fleur" in dlg.motif.title or "Poire" in dlg.motif.title:
            assert not dlg.size_picker.isVisibleTo(dlg) and dlg.size_label is None
            assert dlg.send_btn.text() == "Envoyer vers ma machine" and not dlg.send_split.arrow.isVisibleTo(dlg)
            assert dlg.step_size(1) is False
    assert any("Arms" in t for t in seen) and len(seen) == 5
    before = dlg.motif.title
    QTest.keyClick(dlg, Qt.Key.Key_Left)                                                   # ←/→ restent des touches de motif
    assert dlg.motif.title != before
    dlg.close()


def test_preview_split_button_menu(qtbot, swin):
    m = legs(swin)
    c = size_cards(swin)
    dlg = open_preview(qtbot, swin, m)
    sp = dlg.send_split
    assert sp.arrow.isVisibleTo(dlg) and sp.main.text() == "Envoyer · 6X10"
    acts = sp.menu.actions()
    assert [a.text().split(" · ")[0] for a in acts] == LABELS
    assert acts[2].text().startswith("8X12 · 180 × 280 mm · EXP")
    assert [a.isEnabled() for a in acts] == [True, True, False, False]                      # 8X12 et 10X16 : aucun cerceau
    assert "cerceau" in acts[2].toolTip().lower() and "cerceau" in acts[2].text().lower()
    assert [a.isChecked() for a in acts] == [False, True, False, False]
    QTest.keyClick(dlg, Qt.Key.Key_PageUp)
    assert sp.main.text() == "Envoyer · 5X7" and sp.menu.actions()[0].isChecked()
    dlg.set_send_state("envoi en cours")
    assert not sp.main.isEnabled() and not sp.arrow.isEnabled() and "envoi en cours" in sp.arrow.toolTip()
    assert dlg.send_note.text() == "Envoi indisponible : envoi en cours." and not dlg.send_note.isHidden()
    dlg.set_send_state(None)
    assert sp.main.isEnabled() and sp.arrow.isEnabled() and dlg.send_note.isHidden()
    dlg.close()


def test_preview_menu_without_exp_is_greyed_with_reason(qtbot, swin, ctx):
    ctx.db.connection().execute("UPDATE pattern SET format='jef' WHERE id=?", (size_cards(swin)["5X7"],))
    s = next(x for x in FamilyRepo(ctx.db).sizes_of(legs(swin).id) if x.size_label == "5X7")
    assert not s.has_exp and "pas de fichier EXP pour cette taille" in size_menu_text(s)


# --- 4. envoi (simulation) ----------------------------------------------------------------------------------------
@pytest.fixture
def sim(qtbot, ctx, swin):
    ctx.settings.set("send_colors_step", False)         # envoi direct (sans l'étape « couleurs » du dialogue)
    ctx.link.set_fake(True)
    qtbot.waitUntil(ok(lambda: ctx.link.state.kind == lk.READY), timeout=8000)
    assert sd_files() == []
    return swin


def _finish(qtbot, ctx, n=1):
    qtbot.waitUntil(ok(lambda: len(ctx.queue.jobs) == n and all(j.status == sq.DONE for j in ctx.queue.jobs)),
                    timeout=15000)
    return ctx.queue.jobs[-1]


def test_preview_menu_sends_chosen_size_with_its_inf(qtbot, ctx, sim):
    r = rose(sim)
    c = size_cards(sim, r)
    assert c["4X4"] != r.id                                                                # la représentante est l'autre taille
    dlg = open_preview(qtbot, sim, r)
    acts = dlg.send_split.menu.actions()
    assert [a.text().split(" · ")[0] for a in acts] == ["4X4", "5X5"] and all(a.isEnabled() for a in acts)
    acts[0].trigger()                                                                      # 4X4 (a un .INF)
    job = _finish(qtbot, ctx)
    assert job.plan[0].source.path.endswith("Rose-4X4-CIS.exp") and job.plan[0].source.pattern_id == c["4X4"]
    name = job.plan[0].machine_name
    assert sd_files() == sorted([name, name.rsplit(".", 1)[0] + ".INF"])                   # le bon EXP et son .INF
    assert dlg.card_id == c["4X4"]
    dlg.close()


def test_preview_main_click_sends_displayed_size(qtbot, ctx, sim):
    r = rose(sim)
    c = size_cards(sim, r)
    dlg = open_preview(qtbot, sim, r)
    dlg.send_btn.click()                                                                   # taille affichée = représentante
    job = _finish(qtbot, ctx)
    assert job.plan[0].source.pattern_id == r.id
    QTest.keyClick(dlg, Qt.Key.Key_PageUp)
    assert dlg.card_id == c["4X4"]
    dlg.send_btn.click()
    job = _finish(qtbot, ctx, 2)
    assert job.plan[0].source.pattern_id == c["4X4"]
    dlg.close()


def test_default_send_is_representative_and_multi_selection(qtbot, ctx, sim):
    r, f = rose(sim), row(sim, "Fleur")
    sim.state.set_selection([r.id])
    assert sim._send_target(r.id) == r.id
    sim.state.set_selection([r.id, f.id])
    assert sim._send_target(r.id) == r.id and sim.chosen_size(r.id) is None
    sim.act_send.trigger()
    job = _finish(qtbot, ctx)
    assert {it.source.pattern_id for it in job.plan} == {r.id, f.id}                       # la représentante de chaque unité


def test_properties_chosen_size_is_what_ctrl_return_sends(qtbot, ctx, sim):
    r = rose(sim)
    c = size_cards(sim, r)
    pp = open_props(qtbot, sim, r)
    pp.sizes_list.select(c["4X4"], emit=True)
    sim.act_send.trigger()
    job = _finish(qtbot, ctx)
    assert job.plan[0].source.pattern_id == c["4X4"]
    name = job.plan[0].machine_name
    assert sd_files() == sorted([name, name.rsplit(".", 1)[0] + ".INF"])


def test_properties_menu_sends_chosen_size_through_the_dialog(qtbot, ctx, sim):
    r = rose(sim)
    c = size_cards(sim, r)
    pp = open_props(qtbot, sim, r)
    acts = pp.send_split.menu.actions()
    assert [a.text().split(" · ")[0] for a in acts] == ["4X4", "5X5"]
    acts[0].trigger()                                                                      # même flux que le bouton Envoyer
    assert pp.selected_size_id == c["4X4"] and pp.send_btn.text() == "Envoyer · 4X4"
    qtbot.waitUntil(ok(lambda: sim.send_dialog is not None and sim.send_dialog._loaded), timeout=8000)
    assert [it.source.pattern_id for it in sim.send_dialog.plan] == [c["4X4"]]
    sim.send_dialog.reject()


def test_context_menu_send_in_size(qtbot, ctx, sim):
    r = rose(sim)
    c = size_cards(sim, r)
    sim.state.set_selection([r.id])
    menu = sim.build_grid_menu()
    sub_act = next(a for a in menu.actions() if a.text() == "Envoyer en")
    sub = sub_act.menu()  # garder l'action : PySide6 6.7 invalide le sous-menu quand elle disparaît
    acts = sub.actions()
    assert [a.text().split(" · ")[0] for a in acts] == ["4X4", "5X5"] and all(a.isEnabled() for a in acts)
    acts[0].trigger()
    job = _finish(qtbot, ctx)
    assert job.plan[0].source.pattern_id == c["4X4"]
    name = job.plan[0].machine_name
    assert sd_files() == sorted([name, name.rsplit(".", 1)[0] + ".INF"])
    big = legs(sim)                                                                         # 8X12 / 10X16 : grisées avec raison
    sim.state.set_selection([big.id])
    menu = sim.build_grid_menu()
    sub_act = next(a for a in menu.actions() if a.text() == "Envoyer en")
    acts = sub_act.menu().actions()
    assert [a.text().split(" · ")[0] for a in acts] == LABELS
    assert [a.isEnabled() for a in acts] == [True, True, False, False] and acts[3].toolTip()
    sim.state.set_selection([row(sim, "Fleur").id])                                         # sans famille : pas de sous-menu
    assert not any(a.text() == "Envoyer en" for a in sim.build_grid_menu().actions())
    sim.state.set_selection([r.id, row(sim, "Fleur").id])
    assert not any(a.text() == "Envoyer en" for a in sim.build_grid_menu().actions())


# --- 5. Propriétés --------------------------------------------------------------------------------------------------
def open_props(qtbot, w, m):
    w.state.set_selection([m.id])
    pp = w.properties
    qtbot.waitUntil(ok(lambda: pp._pid == m.id and pp.variants.rows), timeout=3000)
    return pp


def test_properties_sizes_section_drives_the_sheet(qtbot, swin):
    m = legs(swin)
    c = size_cards(swin)
    pp = open_props(qtbot, swin, m)
    assert not pp.sizes_list.isHidden() and pp.sizes_title.text() == "Tailles (4)"
    assert [r.size.size_label for r in pp.sizes_list.rows] == LABELS
    assert pp.sizes_list.selected_id == m.id and pp.selected_size_id is None
    assert pp.send_btn.text() == "Envoyer · 6X10" and not pp.send_split.arrow.isHidden()
    got = []
    pp.size_selected.connect(got.append)
    row10 = next(r for r in pp.sizes_list.rows if r.size.size_label == "5X7")
    QTest.mouseClick(row10, Qt.MouseButton.LeftButton)
    assert got == [c["5X7"]] and pp.selected_size_id == c["5X7"] and row10.property("selected") is True
    assert pp.f_size.text() == "100 × 150 mm" and pp.f_file.toolTip().endswith("5X7-CIS.exp")
    assert [r.motif.id for r in pp.variants.rows] == [c["5X7"]]                              # variantes de CETTE taille
    assert pp.inf.rows and pp.inf.status.text().startswith(".INF présent")                    # fils de la taille 5X7
    assert pp.send_btn.text() == "Envoyer · 5X7" and swin._send_target(m.id) == c["5X7"]
    assert swin.chosen_size(m.id) == c["5X7"] and swin.chosen_variant(m.id) is None
    QTest.keyClick(pp.sizes_list, Qt.Key.Key_Down)                                           # ↓ : taille suivante
    assert pp.selected_size_id == c["6X10"] and not pp.inf.rows
    pp.sizes_list.select(c["10X16"], emit=True)
    pp.formats_btn.click()
    assert "PES" in pp.f_format.text() and any(r.motif.format == "pes" for r in pp.variants.rows)
    assert swin.reveal_selection() is not None
    other = row(swin, "Fleur")
    swin.state.set_selection([other.id])
    assert pp.selected_size_id is None and pp.sizes_list.isHidden() and pp.send_btn.text() == "Envoyer vers ma machine"
    assert pp.send_split.arrow.isHidden() and pp.sizes_title.isHidden()


def test_properties_notes_belong_to_the_displayed_size(qtbot, swin, ctx):
    m = legs(swin)
    c = size_cards(swin)
    pp = open_props(qtbot, swin, m)
    pp.notes.setPlainText("note 6X10")
    pp.sizes_list.select(c["8X12"], emit=True)                                              # flush de la taille quittée
    repo = MotifRepo(ctx.db)
    assert repo.get(c["6X10"]).notes == "note 6X10" and repo.get(c["8X12"]).notes == ""
    assert pp.notes.toPlainText() == ""
    pp.notes.setPlainText("note 8X12")
    pp.flush()
    assert repo.get(c["8X12"]).notes == "note 8X12" and repo.get(c["6X10"]).notes == "note 6X10"
    pp.sizes_list.select(c["6X10"], emit=True)
    assert pp.notes.toPlainText() == "note 6X10"


def test_properties_favorite_and_tags_apply_to_the_family(qtbot, swin, ctx):
    m = legs(swin)
    c = size_cards(swin)
    pp = open_props(qtbot, swin, m)
    pp.sizes_list.select(c["10X16"], emit=True)
    pp._toggle_fav()
    repo = MotifRepo(ctx.db)
    assert all(repo.get(x).favorite for x in c.values())
    assert pp.add_tag_text("elfe")
    assert all([t.name for t in repo.get(x).tags] == ["elfe"] for x in c.values())
    pp.sizes_list.select(c["5X7"], emit=True)
    assert [t.name for t, _n in [(t, 1) for t in pp.current_motif().tags]] == ["elfe"]
    assert pp.fav_btn.text() == "Retirer le favori"


def test_cards_without_family_behave_as_before(qtbot, swin):
    m = row(swin, "Poire")
    assert m.n_sizes == 1 and m.formats == ("exp", "pes") and m.unit_formats == ()
    assert cards.unit_formats(m) == ["exp", "pes"] and cards.sizes_text(m) == ""
    pp = open_props(qtbot, swin, m)
    assert pp.sizes_list.isHidden() and pp.send_split.arrow.isHidden()
    assert pp.send_btn.text() == "Envoyer vers ma machine" and len(pp.variants.rows) == 2
    assert swin._send_target(m.id) == m.id and swin.chosen_size(m.id) is None
    dlg = open_preview(qtbot, swin, m)
    assert not dlg.size_picker.isVisibleTo(dlg) and dlg.send_btn.text() == "Envoyer vers ma machine"
    assert not dlg.send_split.arrow.isVisibleTo(dlg)
    QTest.keyClick(dlg, Qt.Key.Key_PageDown)
    assert dlg.card_id == m.id
    dlg.close()
    assert _badges(m, 200) > 0
    assert not any(a.text() == "Envoyer en" for a in (swin.state.set_selection([m.id]) or swin.build_grid_menu()).actions())


def test_folder_view_selects_the_file_card_not_the_unit(qtbot, swin):
    """Vue Dossiers : l'id sélectionné est celui de la carte (taille) du fichier cliqué ; Propriétés l'affiche telle quelle."""
    from ui import folder_query as fq
    c = size_cards(swin)
    pid = swin.state.motifs.variants(c["8X12"])[0].id
    assert fq.card_ids(swin._ctx.db, [pid, c["10X16"]]) == [c["8X12"], c["10X16"]]
    pp = open_props(qtbot, swin, swin.state.motifs.get(c["8X12"]))
    assert pp.current_motif().id == c["8X12"] and pp.sizes_list.selected_id == c["8X12"]
    assert pp.send_btn.text() == "Envoyer · 8X12" and swin._send_target(c["8X12"]) == c["8X12"]
    assert [r.size.size_label for r in pp.sizes_list.rows] == LABELS


# --- 7. orientation reportée sur les vignettes ---------------------------------------------------------------------
def test_rotating_in_preview_turns_the_thumbnail_everywhere(qtbot, swin, ctx):
    """Tourner dans l'aperçu : Motif.quarter_turns, dataChanged ciblé (sélection/défilement intacts), pixmap tourné aux
    dimensions échangées, cache disque inchangé, réinitialisation -> 0."""
    from PySide6.QtCore import QModelIndex
    from PySide6.QtGui import QPixmap
    from ui.orientation_service import OrientationService
    m, c = legs(swin), size_cards(swin)
    changed: list[int] = []
    swin.grid.motifs.dataChanged.connect(lambda a, b, _r=None: changed.append(a.row()))
    r_legs = swin.grid.motifs.row_of(m.id)
    assert m.quarter_turns == 0
    dlg = open_preview(qtbot, swin, m)
    sel_before = swin.grid.selected_ids()
    dlg.rotate(+1)
    assert changed == [r_legs]                                         # seule la ligne de la famille est notifiée
    assert legs(swin).quarter_turns == 1 and swin.state.motifs.get(m.id).quarter_turns == 1
    assert swin.state.motifs.get(c["5X7"]).quarter_turns == 1          # toute la famille
    assert swin.grid.selected_ids() == sel_before                       # sélection conservée
    loader, dg = swin.loader, swin.grid.delegate
    src = QPixmap(60, 30)
    rot = loader.rotated(m.id, src, 1)
    assert (rot.width(), rot.height()) == (30, 60) and loader.rotated(m.id, src, 1) is rot      # mémorisé
    assert loader.rotated(m.id, src, 0) is src and loader.rotated(m.id, src, 4) is src
    dlg.rotate(+1)
    assert legs(swin).quarter_turns == 2
    dlg.reset_orientation()
    assert legs(swin).quarter_turns == 0 and swin.state.motifs.get(m.id).quarter_turns == 0
    changed.clear()
    OrientationService(ctx).save([c["8X12"]], 3, "manual")             # une seule taille renseignée : reprise tout de même
    assert changed == [r_legs] and legs(swin).quarter_turns == 3
    OrientationService(ctx).reset([c["8X12"]])
    assert legs(swin).quarter_turns == 0
    dlg.close()


def test_turned_thumbnail_swaps_dimensions_in_delegate_and_favorites(qtbot, swin, ctx):
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QColor, QImage, QPixmap
    from ui.orientation_service import OrientationService
    m = legs(swin)
    swin.state.motifs.set_favorite([m.id], True)
    swin.state.data_changed.emit()
    qtbot.waitUntil(lambda: swin.favorites.model.rowCount() == 1, timeout=5000)
    img = QImage(80, 40, QImage.Format.Format_RGBA8888)
    img.fill(QColor(200, 30, 30))
    swin.loader._cache[(m.id, swin.grid.delegate.request_bucket(swin.grid.devicePixelRatioF()))] = QPixmap.fromImage(img)
    seen: list[tuple[int, int]] = []
    orig = swin.loader.rotated

    def spy(mid, pm, qt):
        out = orig(mid, pm, qt)
        seen.append((out.width(), out.height()))
        return out

    swin.loader.rotated = spy
    OrientationService(ctx).save([s for s in size_cards(swin).values()], 1, "manual")
    assert swin.favorites.model.rows[0].quarter_turns == 1             # Favoris mis à jour sur place
    swin.grid.viewport().grab()
    swin.favorites.view.viewport().grab()
    assert seen and (40, 80) in seen                                    # 80 × 40 -> 40 × 80
    folder_turns = swin.folder_view._read_turns()
    swin.folder_view._turns_changed()
    assert swin.folder_view.delegate.turns == folder_turns


def test_render_image_ex_without_store_is_none(db):
    from ui.thumbs import render_image_ex
    assert render_image_ex(db, None, None, 64) == (None, False)
