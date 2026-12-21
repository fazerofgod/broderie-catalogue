"""Réglages › Exploration : sites d'Explorer (type, ajout testé, export / import, durée du cache des fiches)."""
import json

from PySide6.QtCore import Qt

from core import explore, explore_detail, explore_extract, explore_links, explore_nas, explore_sites_io
from ui import dialogs
from ui.explore_site_dialog import ExploreSiteDialog
from ui.settings import SettingsDialog
from ui.widgets.settings import search as search_page

RULE = {"kind": "cards", "container": "li.product", "link": "a", "img": "img", "title": "h2.t", "price": ""}


DETAIL = {"ok": True, "title": "Fleur 0", "image": "https://x.test/i.jpg", "price": "4 €", "formats": ["pes"],
          "dims": "100x80", "description": "D", "tags": ["Fleurs"]}


def _png() -> bytes:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QColor, QImage
    img = QImage(8, 8, QImage.Format.Format_RGB32)
    img.fill(QColor("red"))
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba)


PNG = _png()


def _res(n=3):
    return [explore.Result("probe", f"k{i}", f"Fleur {i}", f"https://x.test/p{i}", f"https://x.test/t{i}.jpg", price="4 €")
            for i in range(n)]


def _fake_probe(results, rule=RULE):
    def probe(url, q, *, host, session=None, cancel=None):
        n = len(results)
        return {"rule": rule if results else None, "method_fp": explore_extract.fingerprint(rule) if results else "",
                "results": results, "coverage": {k: n for k in ("title", "image", "price", "formats", "dims", "description", "link")},
                "total": n, "error": ""}
    return probe


def _page(qtbot, ctx):
    d = SettingsDialog(ctx)
    qtbot.addWidget(d)
    return d, d.pages["search"]


def _dlg(qtbot, ctx, monkeypatch, results=None, site=None):
    monkeypatch.setattr(explore_extract, "probe", _fake_probe(_res() if results is None else results))
    monkeypatch.setattr(explore_links, "verify", lambda urls, **kw: {u: "ok" for u in urls})
    monkeypatch.setattr(explore_detail, "first_result_report", lambda r, **kw: DETAIL)
    monkeypatch.setattr(explore, "thumbnail", lambda url, source, **kw: PNG)
    dlg = ExploreSiteDialog(ctx, site)
    qtbot.addWidget(dlg)
    return dlg


def _fill(dlg, qtbot):
    dlg.name.setText("Mon site")
    dlg.url.setText("https://x.test/?q={q}")
    dlg.free.setChecked(True)
    dlg.group.buttonClicked.emit(dlg.free)
    dlg.test_btn.click()
    qtbot.waitUntil(lambda: dlg._probe is not None)


def test_page_title_and_rows_show_type(qtbot, ctx):
    d, page = _page(qtbot, ctx)
    assert page.title == "Exploration"
    assert page.sites.sites.count() == len(explore.SOURCES)
    assert page.sites.sites.item(0).text().endswith(" · Gratuit · intégré")
    ctx.settings.set(explore.KEY_SITES, [{"id": explore.custom_id("P", "https://p.test/?q={q}"), "name": "P",
                                          "url": "https://p.test/?q={q}", "enabled": True, "type": "paid"}])
    page.sites.reload()
    assert "P · Payant" in [page.sites.sites.item(i).text() for i in range(page.sites.sites.count())]


def test_toggle_builtin_persists_and_reset(qtbot, ctx):
    _d, page = _page(qtbot, ctx)
    w = page.sites
    w.sites.item(0).setCheckState(Qt.CheckState.Unchecked)
    assert ctx.settings.get(explore.KEY_SITES)[0]["enabled"] is False
    w.sites.setCurrentRow(0)
    assert not w.remove_btn.isEnabled() and not w.edit_btn.isEnabled() and w.edit_btn.toolTip()
    assert page.reset_to_defaults(confirm=False)
    assert w.sites.item(0).checkState() == Qt.CheckState.Checked


def test_insert_variable_replaces_selection_and_fills_query(qtbot, ctx, monkeypatch):
    dlg = _dlg(qtbot, ctx, monkeypatch)
    dlg.url.setText("https://x.test/?q=rose%20rouge&l=fr")
    dlg.url.setSelection(len("https://x.test/?q="), len("rose%20rouge"))
    dlg.var_btn.click()
    assert dlg.url.text() == "https://x.test/?q={q}&l=fr"
    assert dlg.query.text() == "rose rouge"
    dlg.var_btn.click()                                              # déjà présent, rien de sélectionné
    assert dlg.url.text().count("{q}") == 1


def test_save_disabled_until_type_and_test(qtbot, ctx, monkeypatch):
    dlg = _dlg(qtbot, ctx, monkeypatch)
    dlg.name.setText("Mon site")
    dlg.url.setText("http://x.test/?q={q}")
    assert not dlg.test_btn.isEnabled()                              # pas https
    dlg.url.setText("https://x.test/?q={q}")
    assert dlg.test_btn.isEnabled() and not dlg.save_btn.isEnabled()
    dlg.free.setChecked(True)
    assert not dlg.save_btn.isEnabled()                              # pas encore testé
    dlg.test_btn.click()
    qtbot.waitUntil(lambda: dlg._probe is not None)
    assert dlg.save_btn.isEnabled() and dlg.rows.count() == 3 and "3/3" in dlg.pills.layout().itemAt(0).widget().text()
    assert "ok" not in dlg.rows.item(0).text() and "Fleur 0" in dlg.rows.item(0).text()
    dlg.url.setText("https://x.test/?s={q}")                         # modifier l'URL invalide le test
    assert not dlg.save_btn.isEnabled() and not dlg.rows.isVisible()


def test_save_stores_site_and_reuses_method(qtbot, ctx, monkeypatch):
    mid = "m:" + explore_extract.fingerprint(RULE)
    ctx.settings.set("explore_methods", {mid: {"fingerprint": mid[2:], "rule": RULE, "created_at": "x"}})
    dlg = _dlg(qtbot, ctx, monkeypatch)
    got = []
    dlg.saved.connect(got.append)
    _fill(dlg, qtbot)
    assert "réutilisée" in dlg.report.text()
    dlg.save_btn.click()
    site = ctx.settings.get(explore.KEY_SITES)[-1]
    assert site["type"] == "free" and site["method_id"] == mid and site["enabled"] is True
    assert got == [site] and list(ctx.settings.get("explore_methods")) == [mid]


def test_zero_results_saves_browser_link(qtbot, ctx, monkeypatch):
    dlg = _dlg(qtbot, ctx, monkeypatch, results=[])
    _fill(dlg, qtbot)
    assert dlg.save_btn.text() == "Enregistrer (lien navigateur)" and dlg.save_btn.isEnabled()
    dlg.save_btn.click()
    assert ctx.settings.get(explore.KEY_SITES)[-1]["method_id"] == ""


def test_edit_existing_site_keeps_id(qtbot, ctx, monkeypatch):
    sid = explore.custom_id("A", "https://a.test/?q={q}")
    site = {"id": sid, "name": "A", "url": "https://a.test/?q={q}", "enabled": False, "type": "paid", "method_id": ""}
    ctx.settings.set(explore.KEY_SITES, [site])
    dlg = _dlg(qtbot, ctx, monkeypatch, site=site)
    assert dlg.paid.isChecked()
    dlg.name.setText("B")
    dlg.test_btn.click()
    qtbot.waitUntil(lambda: dlg._probe is not None)
    dlg.save_btn.click()
    saved = [s for s in ctx.settings.get(explore.KEY_SITES) if s["id"] == sid]
    assert len(saved) == 1 and saved[0]["name"] == "B" and saved[0]["enabled"] is False and saved[0]["type"] == "paid"


def test_export_import_roundtrip(qtbot, ctx, monkeypatch, tmp_path):
    dlg = _dlg(qtbot, ctx, monkeypatch)
    _fill(dlg, qtbot)
    dlg.save_btn.click()
    _d, page = _page(qtbot, ctx)
    out = tmp_path / "sites.json"
    monkeypatch.setattr(dialogs, "pick_save_file", lambda *a, **k: str(out))
    page.sites.export_btn.click()
    assert json.loads(out.read_text(encoding="utf-8"))["format"] == explore_sites_io.EXPORT_FORMAT
    ctx.settings.set(explore.KEY_SITES, [])
    ctx.settings.set("explore_methods", {})
    page.sites.reload()
    monkeypatch.setattr(search_page, "pick_open", lambda *a, **k: str(out))
    page.sites.import_btn.click()
    assert page.sites.sites.count() == len(explore.SOURCES) + 1
    assert ctx.settings.get(explore.KEY_SITES)[-1]["name"] == "Mon site" and ctx.settings.get("explore_methods")
    bad = tmp_path / "bad.json"
    bad.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(search_page, "pick_open", lambda *a, **k: str(bad))
    page.sites.import_btn.click()
    assert page.sites.status.property("role") == "danger"


def test_ttl_spin_persists(qtbot, ctx):
    _d, page = _page(qtbot, ctx)
    assert page.ttl.spin.value() == 24
    page.ttl.spin.setValue(48)
    assert ctx.settings.get("explore_detail_ttl_h") == 48
    page.reset_to_defaults(confirm=False)
    assert page.ttl.spin.value() == 24


def test_indicator_is_themed(qapp):
    from ui.theme import apply, tokens
    assert "QListView::indicator:checked" in apply.build_qss(tokens.NUIT)


def test_import_refuse_fichier_trop_gros_et_enregistre_le_registre(qtbot, ctx, monkeypatch, tmp_path):
    _, page = _page(qtbot, ctx)
    page = page.sites
    big = tmp_path / "gros.json"
    big.write_text(" " * (search_page.MAX_IMPORT_BYTES + 1))
    monkeypatch.setattr(search_page, "pick_open", lambda *a: str(big))
    page.import_btn.click()
    assert ctx.settings.get(explore.KEY_SITES) in (None, []) and "1 Mo" in page.status.text()
    url = "https://reg.test/?q={q}"
    ok = tmp_path / "ok.json"
    ok.write_text(json.dumps({"format": explore_sites_io.EXPORT_FORMAT, "version": 1, "methods": {},
                              "sites": [{"id": "custom:z", "name": "Reg", "url": url, "type": "free", "enabled": True}]}))
    monkeypatch.setattr(search_page, "pick_open", lambda *a: str(ok))
    page.import_btn.click()
    assert explore.site_host(explore.custom_id("Reg", url)) == "reg.test"       # registre à jour sans relancer une recherche


def test_url_privee_refusee_dans_le_dialogue(qtbot, ctx, monkeypatch):
    dlg = _dlg(qtbot, ctx, monkeypatch)
    dlg.url.setText("https://192.168.1.10/?q={q}")
    assert not dlg._url_ok()
    dlg.url.setText("https://x.test/?q={q}")
    assert dlg._url_ok()


def test_premier_resultat_affiche_champs_et_echec_non_bloquant(qtbot, ctx, monkeypatch):
    dlg = _dlg(qtbot, ctx, monkeypatch)
    _fill(dlg, qtbot)
    txt = dlg.first_text.text()
    assert not dlg.first.isHidden() and "Fleur 0" in txt and "4 €" in txt and "100x80" in txt and "Fleurs" in txt
    monkeypatch.setattr(explore_detail, "first_result_report", lambda r, **kw: (_ for _ in ()).throw(RuntimeError("boom")))
    dlg.url.setText("https://x.test/?s={q}")
    dlg.test_btn.click()
    qtbot.waitUntil(lambda: dlg._probe is not None)
    assert dlg.save_btn.isEnabled() and "illisible" in dlg.first_text.text()


def test_onglets_et_edition_site_ajoute(qtbot, ctx, monkeypatch):
    sid = explore.custom_id("A", "https://a.test/?q={q}")
    site = {"id": sid, "name": "A", "url": "https://a.test/?q={q}", "enabled": True, "type": "free", "method_id": ""}
    ctx.settings.set(explore.KEY_SITES, [site])
    monkeypatch.setattr(explore_nas, "_url", None)          # désactivé : l'adresse par défaut ferait disparaître l'astuce
    dlg = _dlg(qtbot, ctx, monkeypatch)
    assert [dlg.tabs.tabText(i) for i in range(2)] == ["Ajouter", "Sources"]
    lw = dlg.sites.sites
    texts = [lw.item(i).text() for i in range(lw.count())]
    assert lw.count() == len(explore.SOURCES) + 1 and sum(t.endswith("intégré") for t in texts) == len(explore.SOURCES) - 1     # sauf le Catalogue distant, à configurer
    n = next(i for i, t in enumerate(texts) if not t.endswith("intégré"))     # le site ajouté
    builtin = next(i for i, t in enumerate(texts) if t.endswith("intégré"))
    got = []
    dlg.saved.connect(got.append)
    lw.item(n).setCheckState(Qt.CheckState.Unchecked)                         # activé : persiste et prévient la fenêtre
    mine = next(x for x in ctx.settings.get(explore.KEY_SITES) if x["id"].startswith(explore.CUSTOM_PREFIX))
    assert mine["enabled"] is False and got == [{}]
    lw.setCurrentRow(builtin)
    assert not dlg.sites.edit_btn.isEnabled() and not dlg.sites.remove_btn.isEnabled()   # intégré : non modifiable
    lw.setCurrentRow(n)
    dlg.sites.edit_btn.click()                                                # charge le site et relance le test
    assert dlg.tabs.currentIndex() == 0 and dlg.name.text() == "A"
    qtbot.waitUntil(lambda: dlg._probe is not None)
    dlg.name.setText("B")
    dlg.paid.setChecked(True)
    dlg.group.buttonClicked.emit(dlg.paid)
    dlg.test_btn.click()
    qtbot.waitUntil(lambda: dlg._probe is not None)
    dlg.save_btn.click()
    (saved,) = [s for s in ctx.settings.get(explore.KEY_SITES) if s["id"] == sid]
    assert saved["name"] == "B" and saved["type"] == "paid" and saved["enabled"] is False
    dlg2 = _dlg(qtbot, ctx, monkeypatch)
    dlg2.sites.sites.setCurrentRow(0)
    dlg2.sites.remove_btn.click()
    assert sid not in [x["id"] for x in ctx.settings.get(explore.KEY_SITES)] and dlg2.sites.sites.count() == len(explore.SOURCES)


def test_filtre_liste_sites_nom_url_sans_accent(qtbot, ctx, monkeypatch):
    ctx.settings.set(explore.KEY_SITES, [
        {"id": explore.custom_id(n, u), "name": n, "url": u, "enabled": True, "type": "free", "method_id": ""}
        for n, u in (("Éléphant Broderie", "https://a.test/?q={q}"), ("Rose", "https://fleurs.test/?q={q}"))])
    dlg = _dlg(qtbot, ctx, monkeypatch)
    w = dlg.sites
    vis = lambda: [w.sites.item(i).text().split(" ·")[0] for i in range(w.sites.count())
                   if not w.sites.item(i).isHidden() and not w.sites.item(i).text().endswith("intégré") and not w.sites.item(i).text().startswith("Catalogue distant")]
    assert vis() == ["Éléphant Broderie", "Rose"]
    w.search.setText("ELEPHANT")
    assert vis() == ["Éléphant Broderie"]
    w.search.setText("fleurs.test")
    assert vis() == ["Rose"]
    w.search.setText("")
    assert len(vis()) == 2


def test_history_days_spin_persists(qtbot, ctx):
    from ui.widgets.settings.search import KEY_DAYS, HistoryDays
    w = HistoryDays(ctx)
    qtbot.addWidget(w)
    assert w.spin.value() == 7
    w.spin.setValue(30)
    assert ctx.settings.get(KEY_DAYS) == 30
    w.reset()
    assert ctx.settings.get(KEY_DAYS) == 7 and w.spin.value() == 7


def _strip_ready(qtbot, dlg, n):
    qtbot.waitUntil(lambda: len(dlg.strip.labels) == n)


def test_bandeau_vignettes_avec_echec_et_defilement(qtbot, ctx, monkeypatch):
    from ui import anim
    monkeypatch.setattr(anim, "enabled", lambda: True)
    dlg = _dlg(qtbot, ctx, monkeypatch)
    monkeypatch.setattr(explore, "thumbnail", lambda url, source, **kw: (_ for _ in ()).throw(ValueError("x")) if url.endswith("t1.jpg") else PNG)
    _fill(dlg, qtbot)
    _strip_ready(qtbot, dlg, 3)
    assert not dlg.strip.isHidden() and all(not lab.pixmap().isNull() for lab in dlg.strip.labels)
    assert dlg.strip.labels[1].pixmap().toImage() != dlg.strip.labels[0].pixmap().toImage()      # carré gris barré
    assert dlg.strip.timer.isActive()
    dlg.url.setText("https://x.test/?s={q}")                      # invalide : bandeau vidé
    assert dlg.strip.labels == [] and not dlg.strip.timer.isActive()


def test_bandeau_statique_si_animations_reduites(qtbot, ctx, monkeypatch):
    from ui import anim
    monkeypatch.setattr(anim, "enabled", lambda: False)
    dlg = _dlg(qtbot, ctx, monkeypatch)
    _fill(dlg, qtbot)
    _strip_ready(qtbot, dlg, 3)
    assert not dlg.strip.timer.isActive()


def test_pastilles_couverture_liens_et_cible(qtbot, ctx, monkeypatch):
    res = _res(10)

    def probe(url, q, *, host, session=None, cancel=None):
        cov = {"title": 10, "image": 5, "price": 0, "formats": 8, "dims": 0, "description": 1, "link": 10}
        return {"rule": RULE, "method_fp": explore_extract.fingerprint(RULE), "results": res, "coverage": cov,
                "total": 10, "error": "", "via_browser": True}
    dlg = _dlg(qtbot, ctx, monkeypatch)
    monkeypatch.setattr(explore_extract, "probe", probe)
    monkeypatch.setattr(explore_links, "verify", lambda urls, **kw: {u: ("ok" if i < 7 else "dead") for i, u in enumerate(urls)})
    _fill(dlg, qtbot)
    lay = dlg.pills.layout()
    levels = [lay.itemAt(i).widget().property("level") for i in range(6)]
    assert levels == ["good", "mid", "bad", "good", "bad", "mid"]
    assert "Liens ✓ 7/8 valides" in dlg.links_line.text() and dlg.rows.isHidden()
    dlg.links_toggle.setChecked(True)
    assert not dlg.rows.isHidden() and dlg.rows.count() == 8
    assert "navigateur intégré" in dlg.report.text() and "10 résultats" in dlg.report.text()
    assert "Fleur 0" in dlg.first_text.text()
    _strip_ready(qtbot, dlg, 10)



# --- sources : tout (dé)sélectionner, Catalogue distant, boutons fixés dans la popin ------------------
def _checked(w):
    return {w.sites.item(i).data(search_page.ROLE_ID)[0]: w.sites.item(i).checkState() == Qt.CheckState.Checked
            for i in range(w.sites.count())}


def test_sources_tout_selectionner_et_desselectionner(qtbot, ctx):
    w = search_page.ExploreSites(ctx)
    qtbot.addWidget(w)
    saves = []
    w.changed.connect(lambda: saves.append(1))
    w.none_btn.click()
    assert not any(_checked(w).values()) and len(saves) == 1
    assert not any(s["enabled"] for s in explore.normalize_sites(ctx.settings.get(explore.KEY_SITES, [])))
    w.all_btn.click()
    assert all(_checked(w).values()) and len(saves) == 2
    assert all(s["enabled"] for s in explore.normalize_sites(ctx.settings.get(explore.KEY_SITES, [])))


def test_catalogue_distant_liste_et_coche_par_defaut(qtbot, ctx, lang_en, monkeypatch):
    monkeypatch.setattr(explore_nas, "_url", None)
    for w in (search_page.ExploreSites(ctx), ExploreSiteDialog(ctx).sites):
        qtbot.addWidget(w)
        assert _checked(w)[explore.NAS_SITE] is True
        texts = [w.sites.item(i).text() for i in range(w.sites.count())]
        assert any(t.startswith("Remote Catalog") and "Settings" in t for t in texts)      # non configuré : astuce


def test_catalogue_distant_nom_fr(ctx):
    assert explore.source_names()[explore.NAS_SITE] == "Catalogue distant"


def test_popin_boutons_hors_zone_defilante(qtbot, ctx):
    from PySide6.QtWidgets import QScrollArea
    dlg = ExploreSiteDialog(ctx)
    qtbot.addWidget(dlg)
    for b in (dlg.save_btn, dlg.footer):
        w = b
        while w is not None:
            assert not isinstance(w, QScrollArea)
            w = w.parentWidget()
    assert dlg.sites.sites.maximumHeight() > 10000          # la liste suit la hauteur de la popin
