"""Envoi automatique des compagnons .INF/.BMP après l'EXP (même radical, au mieux, jamais bloquant)."""
import hashlib

import pytest

from core import contract as c
from core import paths
from core import transfer as t
from core.key_client import KeyClient
from tests.helpers_send import make_pattern, source_for
from tests.test_link_fake import ok, select, send_action, sd_files, swin, lib  # noqa: F401 - fixtures
from ui import send_queue as sq

NOWAIT = lambda d: False  # noqa: E731
INF = b"[Thread]\r\nCount=2\r\n"
BMP = b"BM" + bytes(60)


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def send(key, sources, **kw):
    cl = KeyClient(key.url)
    try:
        plan = t.build_plan(sources, [f.name for f in cl.files()])
        for it in plan:
            it.confirmed = True
        return plan, t.send_batch(cl, plan, wait=NOWAIT, **kw)
    finally:
        cl.close()


def on_key(key):
    cl = KeyClient(key.url)
    try:
        return {f.name: f for f in cl.files()}
    finally:
        cl.close()


@pytest.fixture
def rose(tmp_path):
    d = tmp_path / "src"
    make_pattern(d / "Rose.exp", 1)
    return d


def test_contract_accepts_three_extensions_but_exp_message_unchanged():
    for n in ("A.EXP", "a.inf", "A1.Bmp"):
        assert c.validate_file_name(n) is None
    assert c.validate_name("A.INF") is not None                      # validate_name reste EXP seulement
    assert c.validate_file_name("A.TXT") == c.validate_name("A.TXT")
    assert c.validate_file_name("CON.INF") is not None


def test_exp_inf_bmp_sent_under_same_stem(key, rose):
    (rose / "Rose.inf").write_bytes(INF)
    (rose / "Rose.bmp").write_bytes(BMP)
    plan, rep = send(key, [source_for(rose / "Rose.exp")])
    assert [(cp.kind, cp.remote_name, cp.size) for cp in plan[0].companions] == [
        ("inf", "ROSE.INF", len(INF)), ("bmp", "ROSE.BMP", len(BMP))]
    assert plan[0].companions[0].source_path.endswith("Rose.inf")
    assert rep.results[0].status == "ok" and not rep.results[0].warnings
    assert rep.results[0].companions_sent == ["INF", "BMP"] and "+ INF, BMP" in rep.results[0].message
    files = on_key(key)
    assert sorted(files) == ["ROSE.BMP", "ROSE.EXP", "ROSE.INF"]
    assert files["ROSE.INF"].sha256 == sha(INF) and files["ROSE.BMP"].sha256 == sha(BMP)


def test_companion_extension_case_insensitive(key, rose):
    (rose / "ROSE.INF").write_bytes(INF)
    (rose / "rose.bmp").write_bytes(BMP)
    plan, rep = send(key, [source_for(rose / "Rose.exp")])
    assert plan[0].companions_label == "INF, BMP"
    assert sorted(on_key(key)) == ["ROSE.BMP", "ROSE.EXP", "ROSE.INF"]


def test_other_stem_is_not_a_companion(key, rose):
    (rose / "Autre.inf").write_bytes(INF)
    plan, rep = send(key, [source_for(rose / "Rose.exp")])
    assert [cp.source_path for cp in plan[0].companions] == ["", ""]        # aucun compagnon trouvé : INF + BMP générés
    assert sorted(on_key(key)) == ["ROSE.BMP", "ROSE.EXP", "ROSE.INF"]


def test_without_companions_behaviour_unchanged(key, rose):
    plan, rep = send(key, [source_for(rose / "Rose.exp")])
    r = rep.results[0]
    assert (r.status, r.message, r.warnings, r.companions_sent) == ("ok", "Envoyé (+ INF, BMP).", [], ["INF", "BMP"])
    assert rep.summary() == "1 envoyé."


def test_rename_for_conflict_is_propagated_to_companions(key, rose, tmp_path):
    other = tmp_path / "o.exp"
    make_pattern(other, 9)
    KeyClient(key.url).upload("ROSE.EXP", other.read_bytes())
    (rose / "Rose.inf").write_bytes(INF)
    (rose / "Rose.bmp").write_bytes(BMP)
    _, rep = send(key, [source_for(rose / "Rose.exp")], on_conflict=lambda i, n: t.RENAME)
    assert rep.results[0].machine_name == "ROSE2.EXP"
    assert sorted(on_key(key)) == ["ROSE.EXP", "ROSE2.BMP", "ROSE2.EXP", "ROSE2.INF"]


def spy_uploads(monkeypatch):
    names = []
    real = KeyClient.upload

    def up(self, name, *a, **k):
        names.append(name)
        return real(self, name, *a, **k)
    monkeypatch.setattr(KeyClient, "upload", up)
    return names


def test_identical_companion_not_resent(key, rose, monkeypatch):
    (rose / "Rose.inf").write_bytes(INF)
    KeyClient(key.url).upload("ROSE.INF", INF)
    names = spy_uploads(monkeypatch)
    _, rep = send(key, [source_for(rose / "Rose.exp")])
    assert names == ["ROSE.EXP"] and rep.results[0].status == "ok" and not rep.results[0].warnings
    assert sorted(on_key(key)) == ["ROSE.EXP", "ROSE.INF"]


def test_different_homonym_follows_the_decision(key, rose):
    (rose / "Rose.inf").write_bytes(INF)
    KeyClient(key.url).upload("ROSE.INF", b"vieux")
    _, rep = send(key, [source_for(rose / "Rose.exp")])                       # pas de décision : conservé
    assert rep.results[0].status == "ok" and any("ROSE.INF" in w and "conservé" in w for w in rep.results[0].warnings)
    assert on_key(key)["ROSE.INF"].sha256 == sha(b"vieux")
    cl = KeyClient(key.url)
    cl.delete("ROSE.EXP")
    cl.close()
    _, rep = send(key, [source_for(rose / "Rose.exp")], on_conflict=lambda i, n: t.REPLACE)
    assert not rep.results[0].warnings and on_key(key)["ROSE.INF"].sha256 == sha(INF)


def test_key_refusing_companions_keeps_exp_success_and_warns_once(key, rose, monkeypatch):
    key.config.update(accept_companions=False)
    (rose / "Rose.inf").write_bytes(INF)
    (rose / "Rose.bmp").write_bytes(BMP)
    make_pattern(rose / "Tulipe.exp", 2)
    (rose / "Tulipe.inf").write_bytes(INF)
    names = spy_uploads(monkeypatch)
    refused: set[str] = set()
    plan, rep = send(key, [source_for(rose / "Rose.exp"), source_for(rose / "Tulipe.exp")],
                     refused_kinds=refused)
    assert [r.status for r in rep.results] == ["ok", "ok"]
    assert "La clé n'a pas accepté ROSE.INF : couleurs non transmises" in rep.results[0].warnings
    assert "La clé n'a pas accepté ROSE.BMP : aperçu non transmis" in rep.results[0].warnings
    assert refused == {"inf", "bmp"}
    assert names == ["ROSE.EXP", "ROSE.INF", "ROSE.BMP", "TULIPE.EXP"]    # pas de nouvel essai pour TULIPE.INF
    assert any("TULIPE.INF" in w for w in rep.results[1].warnings)
    assert sorted(on_key(key)) == ["ROSE.EXP", "TULIPE.EXP"]
    assert "avertissement" in rep.summary() and "⚠" in rep.text()


def test_transport_failure_of_companion_is_only_a_warning(key, rose, monkeypatch):
    (rose / "Rose.inf").write_bytes(INF)
    (rose / "Rose.bmp").write_bytes(BMP)
    real = KeyClient.upload

    def up(self, name, *a, **k):
        if not name.endswith(".EXP"):
            from core.key_client import DongleUnreachable
            raise DongleUnreachable("Impossible de joindre la clé.")
        return real(self, name, *a, **k)
    monkeypatch.setattr(KeyClient, "upload", up)
    _, rep = send(key, [source_for(rose / "Rose.exp")])
    r = rep.results[0]
    assert r.status == "ok" and len(r.warnings) == 2 and "ROSE.INF" in r.warnings[0]
    assert sorted(on_key(key)) == ["ROSE.EXP"]


def test_insufficient_space_counts_companions(key, rose):
    big = bytes(40_000)
    (rose / "Rose.inf").write_bytes(big)
    src = source_for(rose / "Rose.exp")
    size = (rose / "Rose.exp").stat().st_size
    key.store.capacity = size + 1000                                         # l'EXP seul tiendrait
    plan, rep = send(key, [src])
    assert plan[0].total_size == size + len(big)
    assert rep.problems and "Espace insuffisant" in rep.problems[0] and rep.results == []
    assert on_key(key) == {}
    (rose / "Rose.inf").unlink()
    key.store.capacity = 10**7
    _, rep = send(key, [source_for(rose / "Rose.exp")])
    assert rep.results[0].status == "ok"


def test_sibling_uses_companions_of_the_sibling_only(key, tmp_path):
    d = tmp_path / "m"
    make_pattern(d / "Fleur.jef", 3)
    make_pattern(d / "Fleur_v2.exp", 3)
    (d / "Fleur.inf").write_bytes(b"inf de la source jef")
    (d / "Fleur_v2.inf").write_bytes(INF)
    plan = t.build_plan([source_for(d / "Fleur.jef")])
    assert plan[0].companions == []                                          # source non-EXP : aucun compagnon
    plan[0].sibling_path = str(d / "Fleur_v2.exp")
    plan[0].use_sibling()
    plan[0].confirmed = True
    assert [cp.source_path for cp in plan[0].companions] == [str(d / "Fleur_v2.inf")]
    cl = KeyClient(key.url)
    rep = t.send_batch(cl, plan, wait=NOWAIT)
    assert rep.results[0].status == "ok"
    assert on_key(key)["FLEUR.INF"].sha256 == sha(INF)


def test_converted_exp_never_sends_companions(key, tmp_path, monkeypatch):
    monkeypatch.setattr(t, "CONVERSION_ENABLED", True)
    d = tmp_path / "m"
    make_pattern(d / "Sans.jef", 4)
    (d / "Sans.inf").write_bytes(INF)
    (d / "Sans.bmp").write_bytes(BMP)
    plan = t.build_plan([source_for(d / "Sans.jef")])
    plan[0].use_conversion()
    plan[0].confirmed = True
    assert plan[0].kind == "convert" and plan[0].companions == []
    rep = t.send_batch(KeyClient(key.url), plan, wait=NOWAIT)
    assert rep.results[0].status == "ok" and sorted(on_key(key)) == ["SANS.EXP"]


def test_same_content_exp_already_on_key_still_completes_companions(key, rose):
    send(key, [source_for(rose / "Rose.exp")])
    cl = KeyClient(key.url)
    cl.delete("ROSE.INF")
    cl.delete("ROSE.BMP")
    cl.close()
    (rose / "Rose.inf").write_bytes(INF)
    _, rep = send(key, [source_for(rose / "Rose.exp")])
    assert rep.results[0].status == "skipped" and rep.results[0].companions_sent == ["INF"]
    assert sorted(on_key(key)) == ["ROSE.EXP", "ROSE.INF"]


def test_fake_mode_end_to_end_via_queue_finds_three_files_on_simulated_sd(qtbot, ctx, swin, lib):  # noqa: F811
    (lib / "alpha.inf").write_bytes(INF)
    (lib / "ALPHA.BMP").write_bytes(BMP)
    ctx.settings.set("send_colors_step", False)                        # envoi direct : pas d'étape « couleurs »
    (pid,) = select(swin, {"alpha"})
    qtbot.waitUntil(ok(lambda: swin.state.selection == [pid]), timeout=3000)
    send_action(swin).trigger()
    job = ctx.queue.jobs[0]
    qtbot.waitUntil(ok(lambda: job.status == sq.DONE), timeout=15000)
    name = job.plan[0].machine_name
    stem = name[:-4]
    assert sd_files() == sorted([name, stem + ".BMP", stem + ".INF"])
    assert (paths.simulator_sd_dir() / (stem + ".INF")).read_bytes() == INF
    assert job.warnings == []
    recs = ctx.history.for_pattern(pid)
    assert len(recs) == 1 and recs[0].status == "ok"                         # l'historique ne garde que l'EXP


# --- exp_only / want_inf / inf_origin -------------------------------------------------------------
def _item(rose, inf=False):
    if inf:
        (rose / "Rose.inf").write_bytes(INF)
    return t.build_plan([source_for(rose / "Rose.exp")], [])[0]


def test_inf_origin_found_generated_none(rose):
    it = _item(rose, inf=True)
    assert it.inf_origin == "found"
    it.want_inf = True
    assert t.apply_customization(it) and it.inf_origin == "generated"
    t.reset_customization(it)
    assert it.inf_origin == "found"
    bare = t.build_plan([source_for(rose / "Rose.exp")], [])[0]
    bare.companions = []
    assert bare.inf_origin is None


def test_want_inf_generates_without_rotation_or_spools(rose):
    it = _item(rose)
    assert it.companions == []
    it.want_inf = True
    assert t.apply_customization(it)
    assert {cp.kind for cp in it.companions} >= {"inf"} and it.inf_origin == "generated"


def test_exp_only_drops_companions_and_resets(rose):
    it = _item(rose, inf=True)
    it.exp_only = True
    assert t.apply_customization(it) and it.companions == [] and it.total_size == it.size
    it.want_inf = True                       # la clé de cache change : recalcul, toujours sans compagnon
    assert t.apply_customization(it) and it.companions == []
    t.reset_customization(it)
    assert it.inf_origin == "found"


def test_plan_item_stores_hoop_and_estimates_stock(rose, tmp_path):
    from core import spools
    it = t.build_plan([source_for(rose / "Rose.exp")], [])[0]
    assert it.hoop is not None
    st = spools.SpoolStore(tmp_path / "s.json")
    from core.color_parts import parts
    from core.formats.reader import read_design
    rgb = parts(read_design(str(rose / "Rose.exp")))[0].rgb
    st.add(rgb=rgb, name="proche", length_m=0.01, merge=False)       # 1 cm restant : forcément insuffisant
    assert t.apply_customization(it, st) and len(it.notices) == 1 and "peut-être" in it.notices[0]
    assert t.apply_customization(it, st) and len(it.notices) == 1    # idempotent : pas de doublon
    it.want_inf = True                                               # chemin « personnalisé » : une seule remarque
    assert t.apply_customization(it, st) and len(it.notices) == 1
    t.reset_customization(it)
    assert it.notices == []
