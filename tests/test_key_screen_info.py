"""Fiche motif de l'écran de la clé : charge utile (core.key_screen) et poussée après un envoi réussi."""
import pytest

from core import contract as c
from core import key_screen as ks
from core import spools
from core import transfer as t
from core.formats.exp import parse_exp
from tests.helpers_send import make_pattern, source_for


def exp(*blocks):
    """EXP synthétique : chaque bloc = n points de 1 mm en x ; changement de couleur entre les blocs."""
    out = b""
    for i, n in enumerate(blocks):
        out += b"\x80\x01\x00\x00" * (i > 0) + bytes([10, 0]) * n
    return out


@pytest.fixture
def store(tmp_path):
    return spools.SpoolStore(tmp_path / "spools.json")


def test_ascii_text():
    assert ks.ascii_text("Écureuil œuf – « Noël »", 40) == "Ecureuil oeuf - ? Noel ?"
    assert ks.ascii_text("a\tb\n c", 10) == "a b c" and ks.ascii_text(None, 5) == ""
    assert ks.ascii_text("abcdefghij", 4) == "abcd"


def test_payload_order_length_and_assigned_spool(store):
    sp = store.add(rgb="#112233", brand="Éditions Spéciales Très Longues", ref="0020-B",
                   name="Bleu œillet très profond de nuit", length_m=100)
    p = ks.info_payload("Café crème au lait très très long", parse_exp(exp(1000, 500, 200)), {1: sp.id}, store)
    assert p["title"] == "Cafe creme au lait tres"
    cols = p["colors"]
    assert len(cols) == 3
    m = cols[1]
    assert m["rgb"] == "#112233" and m["brand"] == "Editions Spe" and len(m["brand"]) <= 12
    assert m["ref"] == "0020-B" and m["name"] == "Bleu oeillet tres pr" and len(m["name"]) <= 20
    assert m["length_m"] == pytest.approx(0.499 * spools.THREAD_FACTOR, abs=0.06)
    assert cols[0]["length_m"] > cols[1]["length_m"] > cols[2]["length_m"]        # ordre de couture
    for col in cols:
        assert set(col) == {"rgb", "brand", "ref", "name", "length_m"} and col["rgb"].startswith("#")
        assert len(col["rgb"]) == 7 and col["rgb"] == col["rgb"].upper()


def test_payload_max_eight_colors_and_scale(store):
    d = parse_exp(exp(*[300] * 10))
    p = ks.info_payload("Dix", d, None, store)
    assert len(p["colors"]) == 8
    big = ks.info_payload("Dix", d, None, store, scale=2.0)
    assert big["colors"][0]["length_m"] == pytest.approx(2 * p["colors"][0]["length_m"], abs=0.11)
    assert all(0 <= x["length_m"] <= 9999 for x in big["colors"])


def test_payload_accepts_spool_objects_and_path(store, tmp_path):
    sp = store.add(rgb="#ABCDEF", brand="DMC", ref="310", name="Noir", length_m=8)
    f = tmp_path / "Rose.exp"
    make_pattern(f, 1)
    p = ks.info_payload("Rose", str(f), {0: sp}, store)
    assert p["colors"][0]["rgb"] == "#ABCDEF" and p["colors"][0]["brand"] == "DMC"
    assert ks.info_payload("Rose", str(f), {0: "inconnue"}, store)["colors"][0]["brand"] != "DMC"


def test_payload_is_accepted_by_simulator(store, key):
    from core.key_client import KeyClient
    sp = store.add(rgb="#112233", brand="Éditions Spéciales", ref="12", name="Bleu œillet", length_m=5)
    cl = KeyClient(key.url)
    try:
        p = ks.info_payload("Écureuil", parse_exp(exp(100, 50)), {0: sp.id}, store)
        assert cl.screen_info(**p) == 2
    finally:
        cl.close()
    assert key.screen_info["title"] == "Ecureuil"


# --- poussée après un envoi ----------------------------------------------------------------------------
def _send(qtbot, ctx, key, tmp_path, spool_assign=None):
    make_pattern(tmp_path / "Rose.exp", 1)
    ctx.use_network(key.url)
    qtbot.waitUntil(lambda: ctx.dongle.state.kind == "online", timeout=8000)
    plan = t.build_plan([source_for(tmp_path / "Rose.exp", "Rose Écarlate")], [])
    plan[0].confirmed = True
    plan[0].spool_assignments = spool_assign
    assert ctx.sender.start(plan) and ctx.sender.wait(30000)
    return plan


def test_send_pushes_screen_info_and_does_not_deduct(qtbot, ctx, key, tmp_path, monkeypatch):
    st = spools.SpoolStore(tmp_path / "spools.json")
    monkeypatch.setattr(spools, "get_store", lambda: st)
    sp = st.add(rgb="#112233", brand="Madeira", ref="1000", name="Rouge", length_m=10)
    deducted = []
    ctx.sender.thread_deducted.connect(deducted.append)
    _send(qtbot, ctx, key, tmp_path, {0: sp.id})
    qtbot.waitUntil(lambda: key.screen_info is not None, timeout=5000)
    assert key.screen_info["title"] == "Rose Ecarlate"
    first = key.screen_info["colors"][0]
    assert first["rgb"] == "#112233" and first["brand"] == "Madeira" and first["ref"] == "1000"
    assert st.get(sp.id).used_m == 0 and deducted == []          # le fil est déduit au marquage « brodé »


def test_send_without_screen_feature_pushes_nothing(qtbot, ctx, key, tmp_path):
    key.reconfigure(features_off=(c.FEATURE_SCREEN,))
    _send(qtbot, ctx, key, tmp_path)
    qtbot.wait(300)
    assert key.screen_info is None


def test_send_failed_screen_push_is_silent(qtbot, ctx, key, tmp_path, monkeypatch):
    from core.key_client import DongleError, KeyClient
    def boom(self, *a, **k):
        raise DongleError("refus")
    monkeypatch.setattr(KeyClient, "screen_info", boom)
    _send(qtbot, ctx, key, tmp_path)
    assert ctx.sender.last_report.results[0].status == t.ST_OK


def test_send_without_spools_shows_companion_inf_colors(qtbot, ctx, key, tmp_path):
    from core.palettes import PaletteEntry, build_inf
    (tmp_path / "Rose.inf").write_bytes(build_inf([PaletteEntry(0xE8417A, "Rose"), PaletteEntry(0x2B2B6B, "Nuit")]))
    _send(qtbot, ctx, key, tmp_path)
    qtbot.waitUntil(lambda: key.screen_info is not None, timeout=5000)
    assert [col["rgb"] for col in key.screen_info["colors"]] == ["#E8417A", "#2B2B6B"]
