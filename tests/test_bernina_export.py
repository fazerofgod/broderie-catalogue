"""Brique 1 : trio EXP + INF + BMP (core/bernina_export.py). Données fabriquées dans tmp_path."""
from __future__ import annotations

import hashlib
import os
import struct
import subprocess
import sys
import threading
import types
from pathlib import Path

import pytest

pe = pytest.importorskip("pyembroidery")

from core import bernina_export as be
from core.bernina_export import BerninaExportCancelled, BerninaExportError
from core.contract import validate_name
from core.formats.design import DesignBuilder
from core.formats.exp import parse_exp
from core.formats.reader import read_design
from core.palettes import PaletteEntry, parse_inf

ROOT = Path(__file__).resolve().parent.parent
RED, GREEN, BLUE = 0xFF0000, 0x00FF00, 0x0000FF


# --- fabriques ---------------------------------------------------------------------------------------
def make_pattern(steps, colors=(RED, GREEN, BLUE)):
    p = pe.EmbPattern()
    for c in colors:
        t = pe.EmbThread()
        t.color = c
        t.description = f"fil {c:06X}"
        p.add_thread(t)
    names = {"S": pe.STITCH, "J": pe.JUMP, "T": pe.TRIM, "C": pe.COLOR_CHANGE, "P": pe.STOP}
    for kind, x, y in steps:
        p.add_stitch_absolute(names[kind], x, y)
    p.add_stitch_absolute(pe.END, 0, 0)
    return p


def sample_steps(ox=0, oy=0):
    s = [("J", ox + 100, oy + 80)]
    s += [("S", ox + 100 + 25 * i, oy + 80 + 15 * i) for i in range(8)]
    s += [("C", 0, 0)]
    s += [("S", ox + 300 - 20 * i, oy + 200 + 10 * i) for i in range(6)]
    return s


def write_pattern(tmp_path, ext, steps=None, name="Motif", **kw):
    d = tmp_path / "src"
    d.mkdir(exist_ok=True)
    f = d / f"{name}.{ext}"
    pe.write(make_pattern(steps or sample_steps(), **kw), str(f))
    return f


def exp_bytes(*items):
    """('s', dx, dy) point cousu ; ('c',) couleur ; ('t',) coupe ; ('j', dx, dy) saut (dy vers le haut)."""
    out = bytearray()
    for it in items:
        k = it[0]
        if k == "s":
            out += bytes((it[1] & 255, it[2] & 255))
        elif k == "j":
            out += b"\x80\x04" + bytes((it[1] & 255, it[2] & 255))
        elif k == "c":
            out += b"\x80\x01\x00\x00"
        elif k == "t":
            out += b"\x80\x80\x07\x00"
    return bytes(out)


def sample_exp():
    return exp_bytes(("s", 10, 5), ("s", 20, -3), ("t",), ("c",), ("s", 5, 5), ("s", 1, 1),
                     ("c",), ("s", -4, 2), ("j", -32, -9))


def write_exp(tmp_path, data=None, name="Fleur"):
    d = tmp_path / "src"
    d.mkdir(exist_ok=True)
    f = d / f"{name}.exp"
    f.write_bytes(data if data is not None else sample_exp())
    return f


@pytest.fixture
def dest(tmp_path):
    d = tmp_path / "sortie"
    d.mkdir()
    return d


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def files(d):
    return sorted(os.listdir(d))


def exp_positions(data):
    return [p for b in parse_exp(data).blocks for r in b.runs for p in r]


# --- INF -----------------------------------------------------------------------------------------------
def test_inf_octets_exacts_ecrits_a_la_main():
    t1 = b"Isacord 40\x00Flamingo\x00"
    t2 = b"BERNINA\x00White\x00"
    e1 = struct.pack(">HH", 2 + 2 + 3 + 2 + len(t1), 1) + bytes.fromhex("e46f63") + struct.pack(">H", 1521) + t1
    e2 = struct.pack(">HH", 2 + 2 + 3 + 2 + len(t2), 2) + bytes.fromhex("ffffff") + struct.pack(">H", 15) + t2
    attendu = bytes.fromhex("00000001" "00000008") + struct.pack(">II", 16 + len(e1) + len(e2) - 8, 2) + e1 + e2
    assert attendu[:4] == b"\x00\x00\x00\x01" and attendu[8:12] == bytes.fromhex("0000003c")
    got = be.build_inf([PaletteEntry(0xE46F63, "Flamingo", "Isacord 40", "1521"),
                        PaletteEntry(0xFFFFFF, "White", "BERNINA", "15")])
    assert got == attendu
    assert got[16:18] == b"\x00\x1d" and got[16 + 29:16 + 31] == b"\x00\x17"
    back = parse_inf(got)
    assert [(e.rgb, e.name, e.brand, e.ref) for e in back] == [
        (0xE46F63, "Flamingo", "Isacord 40", "1521"), (0xFFFFFF, "White", "BERNINA", "15")]


def test_inf_accents_cp1252_longueurs_en_octets():
    got = be.build_inf([PaletteEntry(0x112233, "Été œuf", "Coton é", "7")])
    texte = "Coton é".encode("cp1252") + b"\x00" + "Été œuf".encode("cp1252") + b"\x00"
    assert b"\xc9t\xe9 \x9cuf" in got
    length = struct.unpack(">H", got[16:18])[0]
    assert length == 9 + len(texte) and len(got) == 16 + length     # octets encodés, pas caractères
    assert parse_inf(got)[0].name == "Été œuf"


def test_inf_caractere_hors_cp1252_remplace():
    got = be.build_inf([PaletteEntry(1, "漢字", "B", None)])
    assert parse_inf(got)[0].name == "??"


def test_inf_reference_superieure_a_65535_ou_inconnue():
    got = be.build_inf([PaletteEntry(1, "a", "b", "65536"), PaletteEntry(2, "a", "b", "65535"),
                        PaletteEntry(3, "a", "b", "abc"), PaletteEntry(4, "a", "b", None)])
    refs = [struct.unpack(">H", got[o + 7:o + 9])[0] for o in _offsets(got)]
    assert refs == [0, 65535, 0, 0]


def _offsets(data):
    o, out = 16, []
    for _ in range(struct.unpack(">I", data[12:16])[0]):
        out.append(o)
        o += struct.unpack(">H", data[o:o + 2])[0]
    return out


def test_inf_vide_refuse():
    with pytest.raises(BerninaExportError, match="INF impossible"):
        be.build_inf([])


# --- BMP -----------------------------------------------------------------------------------------------
def design_L():
    """Motif asymétrique : trait vertical à gauche, trait horizontal en bas (y vers le bas)."""
    b = DesignBuilder("exp")
    for y in range(0, 1001, 50):
        b.stitch(0.0, float(y))
    for x in range(0, 1001, 50):
        b.stitch(float(x), 1000.0)
    return b.finish()


def test_bmp_en_tete_taille_palette_fond():
    data = be.build_bmp(design_L(), [0x000000])
    assert len(data) == 11078 == be.BMP_FILE_SIZE
    assert data[:2] == b"BM"
    assert struct.unpack("<IHHI", data[2:14]) == (11078, 0, 0, 1078)
    champs = struct.unpack("<IiiHHIIiiII", data[14:54])
    assert champs == (40, 100, 100, 1, 8, 0, 10000, 0, 0, 0, 0)
    pal = data[54:1078]
    assert len(pal) == 1024 and pal[255 * 4:256 * 4] == b"\xff\xff\xff\x00"
    assert all(pal[i * 4 + 3] == 0 for i in range(256))
    pixels = data[1078:]
    assert len(pixels) == 10000 and max(pixels) <= 255
    assert pixels.count(255) > 5000                          # le fond domine


def test_bmp_orientation_haut_bas_et_marges():
    data = be.build_bmp(design_L(), [0x000000])
    px = data[1078:]

    def pix(row_from_top, col):
        return px[(99 - row_from_top) * 100 + col]

    # L : vertical à gauche, horizontal en bas -> coin haut-droit blanc, coin bas-droit encré
    assert pix(1, 98) == 255 and pix(5, 90) == 255
    assert any(pix(r, c) != 255 for r in range(90, 99) for c in range(60, 98))
    assert any(pix(r, c) != 255 for r in range(2, 90) for c in range(0, 8))
    # fichier : les premières lignes stockées sont le BAS de l'image (encrées), les dernières le haut
    bas = px[:100 * 10]
    haut = px[-100 * 10:]
    assert bas.count(255) < haut.count(255)
    # marge de 1 à 3 pixels sur le grand côté, motif centré
    lignes = [r for r in range(100) if any(pix(r, c) != 255 for c in range(100))]
    colonnes = [c for c in range(100) if any(pix(r, c) != 255 for r in range(100))]
    assert 1 <= min(lignes) <= 3 and 1 <= 99 - max(lignes) <= 3
    assert 1 <= min(colonnes) <= 3 and 1 <= 99 - max(colonnes) <= 3


def test_bmp_proportions_gardees_et_centrage():
    b = DesignBuilder("exp")
    for x in range(0, 2001, 100):
        b.stitch(float(x), 0.0)
        b.stitch(float(x), 500.0)
    data = be.build_bmp(b.finish(), [0xFF0000])
    px = data[1078:]
    lignes = [r for r in range(100) if any(px[(99 - r) * 100 + c] != 255 for c in range(100))]
    colonnes = [c for c in range(100) if any(px[(99 - r) * 100 + c] != 255 for r in range(100))]
    h, w = max(lignes) - min(lignes) + 1, max(colonnes) - min(colonnes) + 1
    assert w > 3 * h and abs((min(lignes) + max(lignes)) / 2 - 49.5) <= 1.5


def test_bmp_sans_point_refuse():
    d = DesignBuilder("exp").finish()
    with pytest.raises(BerninaExportError):
        be.build_bmp(d, [0])


# --- copie EXP ---------------------------------------------------------------------------------------
def test_exp_copie_identique_trio_et_source_inchangee(tmp_path, dest):
    src = write_exp(tmp_path)
    avant = (sha(src), src.stat().st_mtime_ns)
    r = be.export_trio(src, dest)
    assert (sha(src), src.stat().st_mtime_ns) == avant
    assert files(tmp_path / "src") == ["Fleur.exp"]
    assert r.exp_path.read_bytes() == src.read_bytes()
    assert files(dest) == ["Fleur.BMP", "Fleur.EXP", "Fleur.INF"]
    assert not r.converted and r.blocks == 3 and r.problems == ()
    assert r.sha256[".EXP"] == sha(src) and r.sizes[".BMP"] == 11078
    assert len(parse_inf(r.inf_path.read_bytes())) == parse_exp(sample_exp()).color_changes + 1
    assert be.verify_trio(r.exp_path, r.inf_path, r.bmp_path) == []
    assert any("approximatives" in w for w in r.warnings) and r.color_source == "default"


def test_exp_avec_avertissements_recopie_et_rapporte(tmp_path, dest):
    data = sample_exp() + b"\x80\x55\x01\x01" + b"\x80\x04\x01"          # code inconnu + fin tronquée
    src = write_exp(tmp_path, data)
    r = be.export_trio(src, dest)
    assert r.exp_path.read_bytes() == data
    assert any("inconnu" in w for w in r.warnings) and any("tronqué" in w for w in r.warnings)
    assert r.problems == ()                       # verdict non strict sur l'EXP recopié
    assert be.verify_trio(r.exp_path, r.inf_path, r.bmp_path) != []     # strict : signalé


def test_exp_vide_ou_sans_point_refuse(tmp_path, dest):
    for data in (b"", exp_bytes(("c",))):
        with pytest.raises(BerninaExportError, match="inutilisable"):
            be.export_trio(write_exp(tmp_path, data), dest)
    assert files(dest) == []


def test_vip_et_format_inconnu_refuses(tmp_path, dest):
    d = tmp_path / "src"
    d.mkdir()
    for n in ("a.vip", "b.jpg", "c.pes"):
        (d / n).write_bytes(b"pas de la broderie")
    for n in ("a.vip", "b.jpg", "c.pes"):
        with pytest.raises(BerninaExportError):
            be.export_trio(d / n, dest)
    with pytest.raises(BerninaExportError, match="introuvable"):
        be.export_trio(d / "absent.exp", dest)
    assert files(dest) == []


# --- conversions ----------------------------------------------------------------------------------------
def assert_centered_copy(back, ref):
    """Même taille que la source, boîte cousue centrée sur (0, 0) (calcul indépendant du module)."""
    for lo, hi in ((0, 2), (1, 3)):
        half = (ref.bounds[hi] - ref.bounds[lo]) / 2
        assert abs(back.bounds[lo] + half) <= 1.0 and abs(back.bounds[hi] - half) <= 1.0


@pytest.mark.parametrize("ext", ["pes", "jef", "vp3", "dst"])
def test_conversion_formats(tmp_path, dest, ext):
    src = write_pattern(tmp_path, ext, name="Rôse é")
    avant = sha(src)
    ref = read_design(src)
    assert ref.ok
    r = be.export_trio(src, dest)
    assert sha(src) == avant and r.converted and r.source_format == ext
    back = parse_exp(r.exp_path.read_bytes())
    assert back.ok and not back.warnings
    assert len(back.blocks) == len(ref.blocks) == r.blocks
    assert_centered_copy(back, ref)
    assert back.stitch_count >= ref.stitch_count
    assert len(parse_inf(r.inf_path.read_bytes())) == len(back.blocks)
    assert r.name == "Rose_e" and r.problems == ()
    assert be.verify_trio(r.exp_path, r.inf_path, r.bmp_path) == []


def test_conversion_pes_couleurs_du_fichier(tmp_path, dest):
    src = write_pattern(tmp_path, "pes")
    r = be.export_trio(src, dest)
    attendu = [c.rgb for c in read_design(src).colors]        # PES recale les fils sur sa propre palette
    assert r.color_source == "design" and [e.rgb for e in r.colors] == attendu and len(attendu) == 2


def test_conversion_dst_palette_par_defaut_avec_avertissement(tmp_path, dest):
    r = be.export_trio(write_pattern(tmp_path, "dst"), dest)
    assert r.color_source == "default" and any("approximatives" in w for w in r.warnings)


def test_points_longs_decoupes_positions_exactes():
    steps = [("J", 3000, -2000), ("S", 3000, -2000), ("S", 3500, -1000), ("S", 3490, -1000)]
    b = be.build_exp(make_pattern(steps))
    d = parse_exp(b.data)
    assert not d.warnings
    pts = exp_positions(b.data)
    for sx, sy in b.source_stitches[0]:
        assert (sx, sy) in pts                      # positions exactes (entiers) conservées
    assert len(pts) > 4                             # points ajoutés par le découpage
    # chaque déplacement <= 127 (12,7 mm)
    prev = pts[0]               # le premier point est atteint par des sauts depuis (0, 0)
    for p in pts[1:]:
        assert max(abs(p[0] - prev[0]), abs(p[1] - prev[1])) <= 127
        prev = p
    assert b.offset == (3250, -1500)
    assert d.bounds == (-250.0, -500.0, 250.0, 500.0)     # aucune dérive : pas de point intermédiaire hors boîte


def test_retour_a_l_origine_en_fin():
    b = be.build_exp(make_pattern([("J", 900, 700), ("S", 900, 700), ("S", 950, 720)]))
    assert b.data[-4:-2] == b"\x80\x04"
    # relecture : dernier saut -> (0, 0)
    last = None
    from core.formats.exp import iter_exp
    for k, x, y in iter_exp(b.data, []):
        last = (k, x, y)
    assert last == ("jump", 0.0, 0.0)


def test_delta_moins_128_jamais_ecrit_comme_code():
    steps = [("J", 1000, 1000), ("S", 1000, 1000), ("S", 872, 1000), ("S", 872, 1128), ("S", 1000, 1000),
             ("S", 1000, 872), ("S", 744, 872)]
    b = be.build_exp(make_pattern(steps))
    d = parse_exp(b.data)
    assert not d.warnings and d.color_changes == 0
    pts = exp_positions(b.data)
    for s in b.source_stitches[0]:
        assert s in pts
    assert d.bounds == (-128.0, -128.0, 128.0, 128.0)


def test_pas_de_cumul_d_arrondi():
    pts = [("J", 0.4, 0.4)] + [("S", 0.4 + 10.3 * i, 0.4 + 7.7 * i) for i in range(1, 400)]
    b = be.build_exp(make_pattern(pts))
    got = exp_positions(b.data)
    for (sx, sy), (gx, gy) in zip(b.source_stitches[0], got):
        assert abs(sx - gx) <= 0.5 and abs(sy - gy) <= 0.5


def test_motif_loin_de_l_origine_recentre(tmp_path, dest):
    src = write_pattern(tmp_path, "dst", sample_steps(ox=4000, oy=-3500))
    ref = read_design(src)
    r = be.export_trio(src, dest)
    back = parse_exp(r.exp_path.read_bytes())
    assert_centered_copy(back, ref)
    assert ref.bounds[0] > 3000 and ref.bounds[1] < -3000


def test_premier_point_loin_sans_saut_pas_de_fil_cousu_depuis_l_origine(tmp_path, dest):
    # VP3 : pas de saut devant le premier point cousu, très loin de (0, 0)
    steps = [("S", 2000, 1500), ("S", 2030, 1520), ("S", 2600, 1500)]
    src = write_pattern(tmp_path, "vp3", steps)
    r = be.export_trio(src, dest)
    back = parse_exp(r.exp_path.read_bytes())
    ref = read_design(src)
    half = (ref.bounds[2] - ref.bounds[0]) / 2
    assert min(p[0] for p in exp_positions(r.exp_path.read_bytes())) >= -half - 1
    assert_centered_copy(back, ref)


def test_stop_devient_changement_de_couleur_meme_couleur_repetee():
    steps = [("J", 50, 50), ("S", 50, 50), ("S", 80, 60), ("P", 0, 0), ("S", 100, 70), ("C", 0, 0),
             ("S", 120, 90)]
    b = be.build_exp(make_pattern(steps))
    assert b.block_sources == (0, 0, 1)
    d = parse_exp(b.data)
    assert d.color_changes == 2 and len(d.blocks) == 3
    ents = be._try_match([PaletteEntry(RED), PaletteEntry(GREEN)], b.block_sources, [0, 1, 2], 2, [0, 1])
    assert [e.rgb for e in ents] == [RED, RED, GREEN]


def test_stop_fichier_complet_inf_repete_la_couleur(tmp_path, dest, monkeypatch):
    steps = [("J", 50, 50), ("S", 50, 50), ("S", 80, 60), ("P", 0, 0), ("S", 100, 70), ("C", 0, 0),
             ("S", 120, 90)]
    pat = make_pattern(steps)
    src = write_pattern(tmp_path, "pes", [("J", 50, 50), ("S", 50, 50), ("S", 80, 60), ("C", 0, 0),
                                           ("S", 120, 90)])
    monkeypatch.setattr(pe, "read", lambda p, *a, **k: pat)
    monkeypatch.setattr(be, "read_design", lambda p: _design_for(pat))
    r = be.export_trio(src, dest)
    cols = [e.rgb for e in parse_inf(r.inf_path.read_bytes())]
    assert r.blocks == 3 and cols == [RED, RED, GREEN]
    assert r.problems == ()


def _design_for(pat):
    from core.formats.reader import _from_pattern
    return _from_pattern(pat, "pes")


def test_dernier_bloc_vide(tmp_path, dest):
    steps = sample_steps() + [("C", 0, 0)]
    src = write_pattern(tmp_path, "pes", steps)
    ref = read_design(src)
    assert ref.blocks[-1].empty
    r = be.export_trio(src, dest)
    assert r.blocks == len(ref.blocks) == 3
    assert len(parse_inf(r.inf_path.read_bytes())) == 3 and r.problems == ()


def test_trim_conserve_en_conversion():
    b = be.build_exp(make_pattern([("J", 50, 50), ("S", 50, 50), ("T", 0, 0), ("J", 90, 90), ("S", 90, 90)]))
    assert b"\x80\x80\x07\x00" in b.data and parse_exp(b.data).trim_count == 1


def test_perte_de_point_detectee(tmp_path):
    pat = make_pattern([("J", 50, 50), ("S", 50, 50), ("S", 90, 60)])
    b = be.build_exp(pat)
    mutilé = be.ExpBuild(exp_bytes(("j", 50, -50), ("s", 0, 0)) + b"\x80\x04\x00\x00", b.block_sources,
                         b.source_stitches)
    src = _design_for(pat)
    with pytest.raises(BerninaExportError, match="Contrôle"):
        be._check_roundtrip(mutilé, src)


# --- couleurs ------------------------------------------------------------------------------------------
def test_threads_prioritaires_sur_inf_compagnon(tmp_path, dest):
    src = write_exp(tmp_path)
    (src.parent / "FLEUR.inf").write_bytes(be.build_inf([PaletteEntry(1, "x", "y", None)] * 3))
    th = [PaletteEntry(0x010203, "A", "Isacord 40", "1521"), PaletteEntry(0x040506, "B"),
          PaletteEntry(0x070809, "C", "BERNINA", "3")]
    r = be.export_trio(src, dest, threads=th)
    assert r.color_source == "threads" and [e.rgb for e in r.colors] == [0x010203, 0x040506, 0x070809]
    back = parse_inf(r.inf_path.read_bytes())
    assert back[0].brand == "Isacord 40" and back[0].ref == "1521"


def test_inf_compagnon_utilise(tmp_path, dest):
    src = write_exp(tmp_path)
    comp = [PaletteEntry(0xAA0000, "Rouge", "BERNINA", "5"), PaletteEntry(0x00AA00, "Vert"),
            PaletteEntry(0x0000AA, "Bleu")]
    (src.parent / "fleur.INF").write_bytes(be.build_inf(comp))
    r = be.export_trio(src, dest)
    assert r.color_source == "inf" and [e.rgb for e in r.colors] == [0xAA0000, 0x00AA00, 0x0000AA]
    assert not any("approximatives" in w for w in r.warnings)


def test_inf_compagnon_de_mauvais_nombre_ignore_avec_avertissement(tmp_path, dest):
    src = write_exp(tmp_path)
    (src.parent / "Fleur.inf").write_bytes(be.build_inf([PaletteEntry(1, "x")] * 5))
    r = be.export_trio(src, dest)
    assert r.color_source == "default"
    assert any(".inf compagnon ignoré" in w for w in r.warnings) and r.problems == ()
    assert len(parse_inf(r.inf_path.read_bytes())) == 3
    (src.parent / "Fleur.inf").write_bytes(b"\x00\x01")                  # INF illisible
    r2 = be.export_trio(src, dest)
    assert any("illisible" in w or "trop court" in w for w in r2.warnings)


def test_threads_en_nombre_de_blocs_non_vides(tmp_path, dest):
    data = exp_bytes(("s", 5, 5), ("s", 6, 6), ("c",), ("s", 3, 3), ("c",))         # dernier bloc vide
    r = be.export_trio(write_exp(tmp_path, data), dest,
                       threads=[PaletteEntry(RED, "R"), PaletteEntry(BLUE, "B")])
    assert r.blocks == 3 and [e.rgb for e in r.colors] == [RED, BLUE, BLUE]
    assert len(parse_inf(r.inf_path.read_bytes())) == 3


def test_threads_trop_peu_completes_avec_avertissement(tmp_path, dest):
    r = be.export_trio(write_exp(tmp_path), dest, threads=[PaletteEntry(RED, "Rouge")])
    assert r.blocks == 3 and len(r.colors) == 3 and r.colors[0].rgb == RED
    assert any("complétées" in w for w in r.warnings)
    assert len(parse_inf(r.inf_path.read_bytes())) == 3


def test_threads_trop_nombreux_rejetes_sans_fichier(tmp_path, dest):
    with pytest.raises(BerninaExportError, match="incohérent"):
        be.export_trio(write_exp(tmp_path), dest, threads=[PaletteEntry(i) for i in range(9)])
    assert files(dest) == []


# --- noms ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("brut,attendu", [
    ("Rôse éàç", "Rose_eac"), ("Cœur d'été", "Coeur_d_ete"), ("  a  b  ", "a_b"), ("__-x", "x"),
    ("Ça.v2", "Ca_v2"), ("漢字", "MOTIF"), ("", "MOTIF"), ("CON", "CON_1"), ("lpt1", "lpt1_1"),
    ("Fleur.EXP", "Fleur"), ("a" * 50, "a" * 32), ("ab-" + "c" * 40, "ab-" + "c" * 29)])
def test_sanitize_name(brut, attendu):
    got = be.sanitize_name(brut)
    assert got == attendu
    assert validate_name(got + ".EXP") is None


def test_nom_choisi_et_extensions_majuscules(tmp_path, dest):
    r = be.export_trio(write_exp(tmp_path), dest, name="Mon joli œuvre")
    assert r.name == "Mon_joli_oeuvre"
    assert files(dest) == ["Mon_joli_oeuvre.BMP", "Mon_joli_oeuvre.EXP", "Mon_joli_oeuvre.INF"]
    for p in r.paths:
        assert p.suffix == p.suffix.upper()


def test_collisions_insensibles_a_la_casse_sur_les_trois(tmp_path, dest):
    src = write_exp(tmp_path)
    (dest / "fleur.inf").write_bytes(b"autre")                   # seul l'INF existe, casse différente
    r1 = be.export_trio(src, dest)
    r2 = be.export_trio(src, dest)
    assert (r1.name, r2.name) == ("Fleur_2", "Fleur_3")
    assert (dest / "fleur.inf").read_bytes() == b"autre"
    assert len(files(dest)) == 7


def test_collision_respecte_32_caracteres(tmp_path, dest):
    nom = "n" * 32
    src = write_exp(tmp_path, name=nom)
    r1, r2 = be.export_trio(src, dest), be.export_trio(src, dest)
    assert r1.name == nom and r2.name == "n" * 30 + "_2" and len(r2.name) == 32
    assert validate_name(r2.name + ".EXP") is None


def test_collision_de_derniere_minute_rollback_et_nouveau_nom(tmp_path, dest, monkeypatch):
    src = write_exp(tmp_path)
    reel = be._publish
    etat = {"n": 0}

    def piege(tmp, final, data):
        etat["n"] += 1
        if etat["n"] == 2:                               # un autre processus prend le BMP entre-temps
            final.write_bytes(b"autre")
        return reel(tmp, final, data)

    monkeypatch.setattr(be, "_publish", piege)
    r = be.export_trio(src, dest)
    assert r.name == "Fleur_2"
    assert (dest / "Fleur.BMP").read_bytes() == b"autre"
    assert not (dest / "Fleur.INF").exists() and not (dest / "Fleur.EXP").exists()
    assert not [n for n in files(dest) if n.startswith(".")]


# --- écriture sûre ---------------------------------------------------------------------------------------
def test_jamais_d_ecrasement(tmp_path, dest):
    src = write_exp(tmp_path)
    for ext in be.EXTS:
        (dest / ("Fleur" + ext)).write_bytes(b"precieux" + ext.encode())
    r = be.export_trio(src, dest)
    assert r.name == "Fleur_2"
    for ext in be.EXTS:
        assert (dest / ("Fleur" + ext)).read_bytes() == b"precieux" + ext.encode()


def test_annulation_avant(tmp_path, dest):
    ev = threading.Event()
    ev.set()
    with pytest.raises(BerninaExportCancelled):
        be.export_trio(write_exp(tmp_path), dest, cancel=ev)
    assert files(dest) == []


@pytest.mark.parametrize("quand", [1, 2, 3])
def test_annulation_en_plein_milieu_rien_ne_reste(tmp_path, dest, monkeypatch, quand):
    ev = threading.Event()
    reel = be._publish
    etat = {"n": 0}

    def annule(tmp, final, data):
        etat["n"] += 1
        if etat["n"] == quand:
            ev.set()
        return reel(tmp, final, data)

    monkeypatch.setattr(be, "_publish", annule)
    if quand == 3:       # annulation pendant la dernière publication : tout est déjà posé -> succès complet
        r = be.export_trio(write_exp(tmp_path), dest, cancel=ev)
        assert len(files(dest)) == 3 and r.problems == ()
        return
    with pytest.raises(BerninaExportCancelled):
        be.export_trio(write_exp(tmp_path), dest, cancel=ev)
    assert files(dest) == []


def test_annulation_pendant_ecriture_des_temporaires(tmp_path, dest, monkeypatch):
    ev = threading.Event()
    reel = be._write_tmp
    etat = {"n": 0}

    def tmp(d, data):
        etat["n"] += 1
        if etat["n"] == 2:
            ev.set()
        return reel(d, data)

    monkeypatch.setattr(be, "_write_tmp", tmp)
    with pytest.raises(BerninaExportCancelled):
        be.export_trio(write_exp(tmp_path), dest, cancel=ev)
    assert files(dest) == []


@pytest.mark.parametrize("quand", [1, 2, 3])
def test_echec_en_plein_milieu_rien_ne_reste(tmp_path, dest, monkeypatch, quand):
    reel = be._publish
    etat = {"n": 0}

    def casse(tmp, final, data):
        etat["n"] += 1
        if etat["n"] == quand:
            raise OSError(28, "No space left on device")
        return reel(tmp, final, data)

    monkeypatch.setattr(be, "_publish", casse)
    with pytest.raises(BerninaExportError, match="Écriture impossible"):
        be.export_trio(write_exp(tmp_path), dest)
    assert files(dest) == []


def test_echec_fsync_ou_ecriture_temporaire(tmp_path, dest, monkeypatch):
    etat = {"n": 0}
    reel = os.fsync

    def fsync(fd):
        etat["n"] += 1
        if etat["n"] == 2:
            raise OSError(5, "Input/output error")
        return reel(fd)

    monkeypatch.setattr(os, "fsync", fsync)
    with pytest.raises(BerninaExportError):
        be.export_trio(write_exp(tmp_path), dest)
    assert files(dest) == []


def test_sha256_relus_detecte_une_corruption(tmp_path, dest, monkeypatch):
    reel = be._publish

    def corrompt(tmp, final, data):
        reel(tmp, final, data)
        if final.suffix == ".INF":
            final.unlink()                               # simule un fichier remplacé par un autre contenu
            final.write_bytes(b"corrompu")

    monkeypatch.setattr(be, "_publish", corrompt)
    with pytest.raises(BerninaExportError, match="SHA-256"):
        be.export_trio(write_exp(tmp_path), dest)
    assert files(dest) == []


def test_fallback_sans_lien_dur(tmp_path, dest, monkeypatch):
    def pas_de_lien(a, b):
        raise OSError(1, "Operation not permitted")

    monkeypatch.setattr(os, "link", pas_de_lien)
    r = be.export_trio(write_exp(tmp_path), dest)
    assert files(dest) == ["Fleur.BMP", "Fleur.EXP", "Fleur.INF"] and r.problems == ()
    (dest / "x").mkdir()
    # le repli ne remplace jamais non plus
    r2 = be.export_trio(write_exp(tmp_path), dest)
    assert r2.name == "Fleur_2"


def test_destination_invalide(tmp_path, dest, monkeypatch):
    src = write_exp(tmp_path)
    with pytest.raises(BerninaExportError, match="introuvable"):
        be.export_trio(src, tmp_path / "absent")
    with pytest.raises(BerninaExportError, match="dossier du fichier source"):
        be.export_trio(src, src.parent)
    assert files(src.parent) == ["Fleur.exp"]
    monkeypatch.setattr(be.shutil, "disk_usage", lambda p: types.SimpleNamespace(free=10))
    with pytest.raises(BerninaExportError, match="Espace libre"):
        be.export_trio(src, dest)
    assert files(dest) == []


@pytest.mark.skipif(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), reason="droits POSIX")
def test_destination_sans_droit_d_ecriture(tmp_path, dest):
    src = write_exp(tmp_path)
    dest.chmod(0o500)
    try:
        with pytest.raises(BerninaExportError, match="Droits"):
            be.export_trio(src, dest)
    finally:
        dest.chmod(0o700)
    assert files(dest) == []


# --- verify_trio -----------------------------------------------------------------------------------------
@pytest.fixture
def trio(tmp_path, dest):
    r = be.export_trio(write_exp(tmp_path), dest)
    return r.exp_path.read_bytes(), r.inf_path.read_bytes(), r.bmp_path.read_bytes(), r


def test_verify_conforme(trio):
    exp, inf, bmp, r = trio
    assert be.verify_trio(exp, inf, bmp) == []
    assert be.verify_trio(r.exp_path, r.inf_path, str(r.bmp_path)) == []


def test_verify_exp_alteres(trio):
    exp, inf, bmp, _ = trio
    assert any("EXP" in p for p in be.verify_trio(b"", inf, bmp))
    assert any("tronqué" in p for p in be.verify_trio(exp + b"\x80\x04\x01", inf, bmp))
    assert any("inconnu" in p for p in be.verify_trio(exp + b"\x80\x66\x00\x00", inf, bmp))
    assert any("EXP" in p for p in be.verify_trio(exp_bytes(("c",)), inf, bmp))


def test_verify_nombre_de_couleurs_different(trio):
    exp, inf, bmp, _ = trio
    exp4 = exp + exp_bytes(("c",), ("s", 1, 1))
    assert any("couleurs pour" in p for p in be.verify_trio(exp4, inf, bmp))
    inf2 = be.build_inf([PaletteEntry(1, "a", "b")] * 2)
    assert any("couleurs pour" in p for p in be.verify_trio(exp, inf2, bmp))


def test_verify_inf_alteres(trio):
    exp, inf, bmp, _ = trio
    mut = lambda b, i, v: b[:i] + bytes([v]) + b[i + 1:]      # noqa: E731
    cas = {
        "taille": mut(inf, 11, inf[11] ^ 1),
        "en-tête": mut(inf, 3, 2),
        "tronqué": inf[:-3],
        "en trop": inf + b"\x00",
        "numéro": mut(inf, 19, 9),
        "longueur": mut(inf, 17, 1),
        "texte": inf[:-1] + b"X",
        "court": inf[:10],
    }
    for nom, bad in cas.items():
        assert be.verify_trio(exp, bad, bmp), nom
    assert any("numéro" in p for p in be.verify_trio(exp, cas["numéro"], bmp))
    assert any("taille déclarée" in p for p in be.verify_trio(exp, cas["taille"], bmp))
    assert any("illisible" in p or "mal formés" in p for p in be.verify_trio(
        exp, be.build_inf([PaletteEntry(1, "a", "b")] * 3)[:16] + b"\x00\x0b\x00\x01\x00\x00\x00\x00\x00\xff\xfe", bmp))


def test_verify_bmp_alteres(trio):
    exp, inf, bmp, _ = trio
    mut = lambda b, i, v: b[:i] + bytes([v]) + b[i + 1:]      # noqa: E731
    cas = {
        "taille": bmp + b"\x00",
        "taille courte": bmp[:-1],
        "signature": b"XX" + bmp[2:],
        "offset": mut(bmp, 10, 0),
        "largeur": mut(bmp, 18, 99),
        "bits": mut(bmp, 28, 24),
        "compression": mut(bmp, 30, 1),
        "sizeimage": mut(bmp, 34, 0),
        "ppm": mut(bmp, 38, 1),
        "clrused": mut(bmp, 46, 1),
        "palette": mut(bmp, 54 + 5, bmp[59] ^ 1),
    }
    for nom, bad in cas.items():
        assert any("BMP" in p for p in be.verify_trio(exp, inf, bad)), nom


def test_verify_noms_et_extensions(tmp_path, trio):
    _, _, _, r = trio
    d = r.exp_path.parent
    autre = d / "Autre.BMP"
    autre.write_bytes(r.bmp_path.read_bytes())
    assert any("même nom" in p for p in be.verify_trio(r.exp_path, r.inf_path, autre))
    mini = d / "Fleur.bmp"
    mini.write_bytes(r.bmp_path.read_bytes())
    assert any("Extension" in p for p in be.verify_trio(r.exp_path, r.inf_path, mini))
    assert any("illisible" in p for p in be.verify_trio(r.exp_path, d / "Absent.INF", r.bmp_path))
    long = d / ("x" * 33 + ".EXP")
    long.write_bytes(r.exp_path.read_bytes())
    (d / ("x" * 33 + ".INF")).write_bytes(r.inf_path.read_bytes())
    (d / ("x" * 33 + ".BMP")).write_bytes(r.bmp_path.read_bytes())
    assert any("contrat" in p for p in be.verify_trio(long, d / ("x" * 33 + ".INF"), d / ("x" * 33 + ".BMP")))


# --- CLI -------------------------------------------------------------------------------------------------
def test_cli_succes(tmp_path, dest, capsys):
    src = write_exp(tmp_path)
    assert be.main([str(src), str(dest), "--name", "Mon motif"]) == 0
    out = capsys.readouterr().out
    assert "Mon_motif.EXP" in out and "Verdict : conforme" in out and "Avertissement" in out
    assert files(dest) == ["Mon_motif.BMP", "Mon_motif.EXP", "Mon_motif.INF"]


def test_cli_echec_code_non_nul(tmp_path, dest, capsys):
    assert be.main([str(tmp_path / "absent.exp"), str(dest)]) == 1
    assert "Échec" in capsys.readouterr().err
    assert files(dest) == []


def test_cli_verdict_non_conforme(tmp_path, dest, capsys):
    src = write_exp(tmp_path, sample_exp() + b"\x80\x66\x00\x00")
    assert be.main([str(src), str(dest)]) == 3
    assert "NON CONFORME" in capsys.readouterr().out


def test_cli_module_executable(tmp_path, dest):
    src = write_exp(tmp_path)
    p = subprocess.run([sys.executable, "-m", "core.bernina_export", str(src), str(dest)],
                       cwd=ROOT, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert "Verdict : conforme" in p.stdout
    p2 = subprocess.run([sys.executable, "-m", "core.bernina_export", str(src), str(tmp_path / "nope")],
                        cwd=ROOT, capture_output=True, text=True)
    assert p2.returncode != 0


def test_refuses_any_protected_source_folder(tmp_path):
    """Garde centrale : refus même si la destination n'est pas le dossier du fichier exporté."""
    import pyembroidery as pe
    from core import bernina_export as be, source_guard as sg
    src, protected = tmp_path / "a", tmp_path / "protege" / "sous"
    src.mkdir()
    protected.mkdir(parents=True)
    pat = pe.EmbPattern()
    for x, y in ((0, 0), (50, 0), (50, 50)):
        pat.add_stitch_absolute(pe.STITCH, x, y)
    pat.add_command(pe.END)
    pe.write(pat, str(src / "m.exp"))
    sg.protect(tmp_path / "protege")
    try:
        with pytest.raises(be.BerninaExportError, match="dossier source"):
            be.export_trio(src / "m.exp", protected)
        assert list(protected.iterdir()) == []
    finally:
        sg.unprotect_all()


def test_centrage_ignore_les_sauts():
    """Un saut très loin ne doit pas décaler le centre : seuls les points cousus comptent."""
    b = be.build_exp(make_pattern([("J", 9000, 9000), ("J", 100, 100), ("S", 100, 100), ("S", 200, 100),
                                   ("S", 200, 300)]))
    assert b.offset == (150, 200) and parse_exp(b.data).bounds == (-50.0, -100.0, 50.0, 100.0)


def test_centrage_taille_impaire_a_une_unite_pres():
    b = be.build_exp(make_pattern([("J", 10, 10), ("S", 10, 10), ("S", 21, 10), ("S", 21, 17)]))
    d = parse_exp(b.data)
    assert all(isinstance(v, int) for v in b.offset)
    assert abs(d.bounds[0] + d.bounds[2]) <= 1 and abs(d.bounds[1] + d.bounds[3]) <= 1


def test_premier_point_toujours_atteint_par_saut():
    """Même tout près de l'origine, l'EXP commence par un saut (80 04), comme les fichiers réels."""
    b = be.build_exp(make_pattern([("S", 0, 0), ("S", 40, 0), ("S", 40, 30)]))
    assert b.data[:2] == b"\x80\x04"
    assert parse_exp(b.data).stitch_count == 3


def test_exp_source_decentre_recopie_sans_recentrage(tmp_path, dest):
    src = write_pattern(tmp_path, "exp", sample_steps(ox=700, oy=-500))
    r = be.export_trio(src, dest)
    assert r.exp_path.read_bytes() == src.read_bytes() and not r.converted
