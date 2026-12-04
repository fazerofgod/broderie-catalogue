"""Lecture tolérante des .INF BERNINA, état persisté par motif et indexation (échantillons synthétiques)."""
import os
import random
import struct

import pytest

from core import grouping, palettes
from core.analyzer import Analyzer
from core.indexer import Indexer
from core.inf import INVALID, OK, PARTIAL, read_inf
from core.repos import InfRepo, MotifRepo
from core.repositories import SourceFolderRepo
from tests.test_engine import index_all, mk, write_design


def rec(num, rgb, code, *strings, raw_tail=None):
    tail = raw_tail if raw_tail is not None else b"".join(s + b"\0" for s in strings)
    body = struct.pack(">H", num) + bytes(rgb) + struct.pack(">H", code) + tail
    return struct.pack(">H", len(body) + 2) + body


def binary(*records, n=None):
    body = b"".join(records)
    return struct.pack(">IIII", 1, 8, len(body) + 8, len(records) if n is None else n) + body


V1 = rec(1, (0x28, 0x3C, 0xEF), 1, b"BERNINA", b"Blue")
V2 = rec(2, (234, 232, 238), 1, b"0001", b"RGB(234,232,238)")
V3 = rec(3, (0, 0, 0), 0, raw_tail=b"black\n\0")


# --- binaire --------------------------------------------------------------------------------
def test_binary_three_variants():
    info = read_inf(binary(V1, V2, V3))
    assert info.status == OK and info.format == "binary" and info.color_count == 3
    assert info.error is None and info.warnings == []
    t1, t2, t3 = info.threads
    assert (t1.index, t1.hex, t1.brand, t1.name, t1.ref) == (1, "#283CEF", "BERNINA", "Blue", "1")
    assert (t2.rgb, t2.name, t2.brand, t2.ref) == (0xEAE8EE, None, None, "0001")
    assert (t3.name, t3.brand, t3.ref, t3.rgb) == ("black", None, None, 0)


def test_binary_roundtrip_with_build_inf_and_path(tmp_path):
    ents = [palettes.PaletteEntry(0xFF0000, "Écarlate", "Madeira Rayon", "1147"),
            palettes.PaletteEntry(0x00FF00, "Vert", "Isacord", None)]
    p = tmp_path / "x.INF"
    p.write_bytes(palettes.build_inf(ents))
    info = read_inf(p)
    assert info.status == OK and info.entries() == ents and read_inf(str(p)).status == OK


def test_known_brand_case_and_single_string_heuristics():
    info = read_inf(binary(rec(1, (1, 2, 3), 0, b"isacord"), rec(2, (1, 2, 3), 0, b"1234"),
                           rec(3, (1, 2, 3), 7, b"Mettler", b"Rouge vif")))
    a, b, c = info.threads
    assert (a.brand, a.name) == ("isacord", None)
    assert (b.ref, b.name, b.brand) == ("1234", None, None)
    assert (c.brand, c.name, c.ref) == ("Mettler", "Rouge vif", "7")


def test_truncated_and_trailing_bytes_are_partial():
    data = binary(V1, V2, V3)
    cut = read_inf(data[:-4])
    assert cut.status == PARTIAL and cut.color_count == 2 and cut.warnings
    extra = read_inf(data + b"\0\0\0")
    assert extra.status == PARTIAL and extra.color_count == 3 and "en trop" in extra.warnings[0]
    more = read_inf(binary(V1, V2, n=5))
    assert more.status == PARTIAL and more.color_count == 2


@pytest.mark.parametrize("data", [b"", b"\x00\x01", b"\xff" * 64, bytes(range(256)),
                                  binary(V1)[:17], b"\0\0\0\1" + b"\xff" * 40])
def test_garbage_is_invalid_without_exception(data):
    info = read_inf(data)
    assert info.status == INVALID and info.threads == [] and info.error


def test_random_bytes_never_raise():
    rnd = random.Random(7)
    for _ in range(300):
        data = bytes(rnd.getrandbits(8) for _ in range(rnd.randint(0, 120)))
        if rnd.random() < 0.5:
            data = b"\0\0\0\1" + data
        assert read_inf(data).status in {OK, PARTIAL, INVALID}


def test_missing_file_is_invalid(tmp_path):
    info = read_inf(tmp_path / "nope.inf")
    assert info.status == INVALID and "illisible" in info.error


# --- texte ----------------------------------------------------------------------------------
TEXT = ("; Youpi-INF v1 (non-officiel)\n[THREADS]\n1=255,0,0;name=Red;catalog=Demo-Red\n"
        "2=0,255,0;name=Green;catalog=Demo-Green\n")


def test_text_filled():
    info = read_inf(TEXT.encode())
    assert info.status == OK and info.format == "text" and info.color_count == 2
    assert (info.threads[0].rgb, info.threads[0].name, info.threads[0].ref) == (0xFF0000, "Red", "Demo-Red")
    assert info.threads[1].hex == "#00FF00"


def test_text_empty_section_bom_and_encodings():
    empty = read_inf(b"; Youpi-INF v1\n[THREADS]\n")
    assert empty.status == PARTIAL and empty.threads == [] and empty.warnings
    assert read_inf(b"\xef\xbb\xbf" + TEXT.encode()).color_count == 2
    cp = "[THREADS]\r\n\r\n; note\r\n1=#0000FF;name=Bleu nuit é;brand=Isacord;code=3544\r\n".encode("cp1252")
    t = read_inf(cp).threads[0]
    assert (t.rgb, t.name, t.brand, t.ref) == (0x0000FF, "Bleu nuit é", "Isacord", "3544")
    u16 = read_inf(TEXT.encode("utf-16"))
    assert u16.color_count == 2


def test_text_bad_lines_are_partial_and_unknown_is_invalid():
    info = read_inf(("[THREADS]\n1=1,2,3\nn'importe quoi\n2=300,0,0\n3=#FFFFFF\n").encode())
    assert info.status == PARTIAL and info.color_count == 2 and len(info.warnings) == 2
    assert read_inf(b"hello world\nfoo").status == INVALID


# --- adaptateur rétrocompatible --------------------------------------------------------------
def test_parse_inf_adapter_strict():
    assert [e.rgb for e in palettes.parse_inf(binary(V1, V2))] == [0x283CEF, 0xEAE8EE]
    for bad in (binary(V1, V2)[:-2], binary(V1) + b"\0", b"abc"):
        with pytest.raises(palettes.PaletteError):
            palettes.parse_inf(bad)


# --- intégration -----------------------------------------------------------------------------
def inf_of(*rgbs):
    return palettes.build_inf([palettes.PaletteEntry(c, f"Fil{i}", "Isacord", str(1000 + i))
                               for i, c in enumerate(rgbs)])


def by_title(db):
    return {m.title: m for m in MotifRepo(db).query(limit=50)}


def test_integration_states_and_rescan(db, tmp_path):
    root = tmp_path / "s"
    write_design(root / "avec.pes", n=30)
    write_design(root / "sans.pes", n=31)
    write_design(root / "casse.pes", n=32)
    write_design(root / "majus.pes", n=33)
    write_design(root / "partiel.pes", n=34)
    mk(root, "avec.inf", inf_of(0x112233, 0x445566))
    mk(root, "casse.inf", b"\xff\x00garbage")
    mk(root, "MAJUS.INF", inf_of(0xAA0000, 0x00AA00))
    mk(root, "partiel.inf", binary(V1, V2, V3)[:-5])           # tronqué : 2 entrées lisibles
    res = index_all(db, root)
    assert res.errors == 0
    m = by_title(db)
    assert set(m) == {"avec", "sans", "casse", "majus", "partiel"}
    repo, motifs = InfRepo(db), MotifRepo(db)
    ids = [x.id for x in m.values()]
    st = repo.inf_status_by_pattern(ids)
    assert st == {m["avec"].id: OK, m["casse"].id: INVALID, m["majus"].id: OK, m["partiel"].id: PARTIAL}
    assert m["sans"].id not in st and repo.inf_info(m["sans"].id) is None
    info = repo.inf_info(m["avec"].id)
    assert info.status == OK and info.color_count == 2 and info.threads[0].hex == "#112233"
    assert info.threads[0].brand == "Isacord"
    assert repo.inf_info(m["casse"].id).error
    assert [c.origin for c in motifs.colors(m["avec"].id)] == ["inf", "inf"]
    assert [c.origin for c in motifs.colors(m["majus"].id)] == ["inf", "inf"]       # .INF en majuscules
    assert [c.origin for c in motifs.colors(m["casse"].id)] == ["pes", "pes"]
    assert m["casse"].analyzed_version > 0 and m["casse"].parse_error is None
    assert [c.origin for c in motifs.colors(m["partiel"].id)] == ["inf", "inf"]     # partiel mais accepté
    assert repo.inf_info(m["partiel"].id).warnings
    assert repo.inf_status_by_card([m["avec"].id, m["sans"].id, m["casse"].id]) == {
        m["avec"].id: OK, m["casse"].id: INVALID}

    # modification : le .inf corrompu est remplacé, le valide est supprimé, un nouveau apparaît
    mk(root, "casse.inf", inf_of(0x010203, 0x040506))
    os.remove(root / "avec.inf")
    mk(root, "sans.inf", inf_of(0x0A0B0C, 0x0D0E0F))
    Indexer(db).scan()
    Analyzer(db).run()
    m = by_title(db)
    st = repo.inf_status_by_pattern([x.id for x in m.values()])
    assert st[m["casse"].id] == OK and st[m["sans"].id] == OK and m["avec"].id not in st
    assert repo.inf_info(m["avec"].id) is None
    assert [c.origin for c in motifs.colors(m["avec"].id)] == ["pes", "pes"]
    assert motifs.colors(m["casse"].id)[0].rgb == 0x010203
    # contenu modifié (mtime changé) sans changement de nom
    p = root / "sans.inf"
    p.write_bytes(b"")
    os.utime(p, ns=(1_000_000_000, 2_000_000_000))
    Indexer(db).scan()
    Analyzer(db).run()
    m = by_title(db)
    assert repo.inf_status_by_pattern([m["sans"].id]) == {m["sans"].id: INVALID}


def test_inf_card_status_covers_variants(db, tmp_path):
    root = tmp_path / "s"
    write_design(root / "fleur.pes")
    write_design(root / "fleur.jef")
    mk(root, "fleur.inf", inf_of(0x112233, 0x445566))
    index_all(db, root)
    grouping.apply(db)
    repo = InfRepo(db)
    rows = db.connection().execute("SELECT id, card_id, format FROM pattern").fetchall()
    card = {r["card_id"] for r in rows}
    assert len(rows) == 2 and len(card) == 1
    assert repo.inf_status_by_card(card) == {next(iter(card)): OK}      # carte : via l'une de ses variantes


def test_unicode_digit_rgb_only_invalidates_the_line():
    info = read_inf("[THREADS]\n1=1,2,3\n2=²,0,0\n٣=1,1,1\n3=#FFFFFF\n".encode())
    assert info.status == PARTIAL and info.color_count == 2 and len(info.warnings) == 2
