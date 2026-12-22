from types import SimpleNamespace
import pytest
from PySide6.QtGui import QAction, QDesktopServices

from core import changelog as cl, updater
from core.updater import UpdateInfo
from ui.widgets.update_dialog import UpdateDialog

MD = """### 2026-12-01 10:00 · Ajout · Nouvel écran
- **Composant** : App
- **Changement** : un écran neuf
- **Problème** : —
- **Solution** : x
- **Source** : y

### 2026-12-02 · Ajout · Autre ajout
- **Changement** : autre
### 2026-12-03 · Correction · Bug réglé
- **Changement** : réglé
### 2026-12-04 · Mise à jour · Plus rapide
- **Changement** : rapide
"""


def _info(**kw):
    d = dict(version="9.9.9", tag="v9.9.9", prerelease=False, notes="texte brut", html_url="https://github.com/o/r/x",
             published_at="2026-12-05T10:00:00Z", notes_md=MD)
    d.update(kw)
    return UpdateInfo(**d)


def test_group_notes():
    g = dict(cl.group_notes(MD))
    assert [e.title for e in g["Nouveautés"]] == ["Nouvel écran", "Autre ajout"]
    assert len(g["Corrections"]) == 1 and len(g["Améliorations"]) == 1
    assert cl.group_notes("rien") == []


class FakeResp:
    def __init__(self, data=None, body=b"", status=200):
        self._d, self._b, self.status_code, self.headers = data, body, status, {}

    def json(self):
        return self._d

    def iter_content(self, n):
        yield self._b


class FakeSession:
    def __init__(self, routes):
        self.routes = routes

    def get(self, url, **kw):
        return self.routes[url]


@pytest.mark.parametrize("with_src", [True, False])
def test_check_notes_and_source(tmp_path, with_src):
    base = "https://github.com/o/r/releases/download/v2.0.0/"
    assets = [{"name": "SHA256SUMS.txt", "browser_download_url": base + "SHA256SUMS.txt"}]
    if with_src:
        assets.append({"name": "BroderieCatalogue-v2.0.0-source.tar.gz", "browser_download_url": base + "src.tgz"})
    sums = "\n\nEmpreintes SHA-256 :\n\n    " + "a" * 64 + "  BroderieCatalogue-v2.0.0-arm64.dmg\n"
    rel = {"tag_name": "v2.0.0", "body": MD + sums, "html_url": "https://github.com/o/r/x", "assets": assets,
           "tarball_url": "https://api.github.com/repos/o/r/tarball/v2.0.0"}
    s = FakeSession({updater.API_URL: FakeResp([rel]), base + "SHA256SUMS.txt": FakeResp(body=b"")})
    info = updater.check("1.0.0", session=s, cache_file=tmp_path / "c.json")
    assert info.notes_md == MD.strip()                           # bloc « Empreintes SHA-256 » retiré de l'affichage
    assert "SHA" not in info.notes and "a" * 64 not in info.notes
    assert info.source_url == (base + "src.tgz" if with_src else rel["tarball_url"])


def test_display_notes_keeps_only_news():
    raw = MD + "\n\nEmpreintes SHA-256 :\n\n    " + "b" * 64 + "  x.dmg\n    " + "c" * 64 + "  y.tar.gz\n"
    assert updater.display_notes(raw) == MD.strip()
    assert updater.display_notes("Release v1\n" + "d" * 64 + "  z.dmg") == "Release v1"   # empreinte isolée
    assert updater.parse_sums(raw, "x.dmg") == "b" * 64                                     # la vérification lit le brut


def test_dialog_contenu_et_boutons(qtbot, ctx, monkeypatch):
    from ui.update_service import UpdateService
    from types import SimpleNamespace
    JOUR = SimpleNamespace(accent="#c00", text="#111", text2="#555")
    svc = UpdateService(ctx.runner, ctx.settings, current="1.0.0")
    opened = []
    monkeypatch.setattr(UpdateService, "mode", property(lambda s: "archive"))   # indépendant du checkout (.git)
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda u: opened.append(u.toString()) or True)
    dlg = UpdateDialog(svc, _info(), JOUR)
    qtbot.addWidget(dlg)
    assert "9.9.9" in dlg.title.text() and "1.0.0" in dlg.subtitle.text()
    assert [n for n, _ in dlg.groups] == ["Nouveautés", "Améliorations", "Corrections"]
    assert dlg.page_btn.isVisibleTo(dlg) and not dlg.main_btn.isVisibleTo(dlg)
    dlg.page_btn.click()                         # non téléchargeable : page de la release
    assert opened == ["https://github.com/o/r/x"]
    dlg.later_btn.click()
    assert svc.skipped_version is None
    dlg2 = UpdateDialog(svc, _info(notes_md=""), JOUR)
    qtbot.addWidget(dlg2)
    assert dlg2.groups == []
    dlg2.skip_btn.click()
    assert svc.skipped_version == "9.9.9"


def test_fenetre_principale(qtbot, launched_win):
    w = launched_win
    acts = [a for m in w._catalog_menus for a in m.actions() if a.text() == "Vérifier les mises à jour…"]
    assert acts and acts[0].menuRole() == QAction.MenuRole.ApplicationSpecificRole
    assert acts[0] is w.act_check_updates
    w.update_service.available.emit(_info())
    dlg = w.update_dialog
    assert isinstance(dlg, UpdateDialog) and dlg.isVisible()
    w.update_service.available.emit(_info())
    assert w.update_dialog is dlg
    dlg.close()


def test_widget_reglages_bouton_page(qtbot, ctx, monkeypatch):
    from ui.update_service import UpdateService
    from ui.widgets.settings.general import UpdateWidget
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda u: opened.append(u.toString()) or True)
    monkeypatch.setattr(UpdateService, "mode", property(lambda s: "app" if s.frozen else "archive"))
    svc = UpdateService(ctx.runner, ctx.settings, current="1.0.0")
    w = UpdateWidget(svc)
    qtbot.addWidget(w)
    w.show()
    svc.info = _info()
    w.refresh()
    assert w.page_btn.isVisibleTo(w)
    w.page_btn.click()
    assert opened == ["https://github.com/o/r/x"]
    monkeypatch.setattr(type(svc), "frozen", property(lambda s: True))
    svc.info = _info(asset_name="a.dmg", asset_url="https://github.com/a.dmg", sha256="a" * 64)
    w.refresh()
    assert not w.page_btn.isVisibleTo(w)
    dlg = UpdateDialog(svc, svc.info, SimpleNamespace(accent="#c00", text="#111", text2="#555"))
    qtbot.addWidget(dlg)
    assert dlg.main_btn.isVisibleTo(dlg) and not dlg.page_btn.isVisibleTo(dlg)
    dlg._failed("échec")
    assert dlg.page_btn.isVisibleTo(dlg)


@pytest.mark.parametrize("url", ["file:///etc/passwd", "https://evil.example", "http://github.com/o/r"])
def test_html_url_non_fiable(tmp_path, url):
    base = "https://github.com/o/r/releases/download/v2.0.0/"
    sums = "\n\nEmpreintes SHA-256 :\n\n    " + "a" * 64 + "  BroderieCatalogue-v2.0.0-arm64.dmg\n"
    rel = {"tag_name": "v2.0.0", "body": MD + sums, "html_url": url,
           "assets": [{"name": "SHA256SUMS.txt", "browser_download_url": base + "SHA256SUMS.txt"}]}
    s = FakeSession({updater.API_URL: FakeResp([rel]), base + "SHA256SUMS.txt": FakeResp(body=b"")})
    info = updater.check("1.0.0", session=s, cache_file=tmp_path / "c.json")
    assert info.html_url == ""


def test_dialog_sans_url_bouton_masque(qtbot, ctx, monkeypatch):
    from ui.update_service import UpdateService
    svc = UpdateService(ctx.runner, ctx.settings, current="1.0.0")
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda u: opened.append(u) or True)
    dlg = UpdateDialog(svc, _info(html_url=""), SimpleNamespace(accent="#c00", text="#111", text2="#555"))
    qtbot.addWidget(dlg)
    assert not dlg.page_btn.isVisibleTo(dlg)
    dlg._open_page()
    assert opened == []


@pytest.mark.parametrize("state", ["downloading", "ready"])
def test_dialog_reprend_etat_service(qtbot, ctx, monkeypatch, state):
    from ui.update_service import UpdateService
    monkeypatch.setattr(UpdateService, "frozen", property(lambda s: True))
    svc = UpdateService(ctx.runner, ctx.settings, current="1.0.0")
    svc.info = _info(asset_name="a.dmg", asset_url="https://github.com/a.dmg", sha256="a" * 64)
    svc.state = state
    svc.downloaded_path = "/tmp/x.dmg" if state == "ready" else None
    dlg = UpdateDialog(svc, svc.info, SimpleNamespace(accent="#c00", text="#111", text2="#555"))
    qtbot.addWidget(dlg)
    dlg.show()
    if state == "downloading":
        assert not dlg.main_btn.isEnabled() and dlg.bar.isVisibleTo(dlg) and dlg.bar.maximum() == 0
    else:
        assert dlg.main_btn.isEnabled() and dlg.main_btn.text() == "Mettre à jour"


def test_version_simulee(qtbot, ctx):
    from ui.update_service import UpdateService
    from ui.widgets.settings.general import UpdateWidget
    svc = UpdateService(ctx.runner, ctx.settings)
    real = svc.current_version
    w = UpdateWidget(svc)
    qtbot.addWidget(w)
    w.show()
    assert not w.test_switch.isChecked() and not w.test_box.isVisible()      # désactivé : rien d'affiché
    assert w.test_box.count() > 0 and w.test_box.findText(real) == -1         # versions publiées, sauf la vraie
    w.test_switch.setChecked(True)
    first = w.test_box.itemText(0)
    assert w.test_box.isVisible() and svc.current_version == first and "simulée" in w.version_label.text()
    if w.test_box.count() > 1:
        w.test_box.setCurrentIndex(1)
        assert svc.current_version == w.test_box.itemText(1)
    picked = svc.test_version
    w2 = UpdateWidget(svc)                                                     # réouverture : état restauré
    qtbot.addWidget(w2)
    assert w2.test_switch.isChecked() and w2.test_box.currentText() == picked
    w.test_switch.setChecked(False)
    assert not w.test_box.isVisible()
    assert svc.current_version == real and svc.test_version is None
