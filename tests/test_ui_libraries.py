"""Sélecteur de bibliothèque (popup), état vide et glisser-déposer de dossiers.

Aucune modale réelle : `dialogs.*` et les dialogues du module sont remplacés par la fixture `dlg`.
Aucun test ne touche le vrai profil (BRODERIE_DATA_DIR est redirigé par conftest, `documents_dir`
est remplacé par un dossier de tmp_path)."""
import shutil

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QImage
from PySide6.QtTest import QTest

from core import libraries, paths
from core.db import Database
from ui import dialogs
from ui.main_window import MainWindow
from ui.widgets import library_switcher as ls


def ok(cond):
    return lambda: bool(cond())


class Dlg:
    """Réponses programmées aux dialogues ; une modale non prévue renvoie « annulé »."""

    def __init__(self, mp, tmp_path):
        self.texts, self.dirs, self.images, self.items = [], [], [], []
        self.confirm_answer = False
        self.notes, self.confirms, self.starts, self.asked = [], [], [], []
        self.docs = tmp_path / "Docs"
        self.docs.mkdir()
        mp.setattr(dialogs, "ask_text", self._ask)
        mp.setattr(dialogs, "pick_dir", self._dir)
        mp.setattr(dialogs, "pick_image", lambda p, t, s="": self.images.pop(0) if self.images else None)
        mp.setattr(dialogs, "pick_item", lambda p, t, l, items: self.items.pop(0) if self.items else None)
        mp.setattr(dialogs, "confirm", self._confirm)
        mp.setattr(dialogs, "notify", lambda p, title, text, detail="": self.notes.append((title, text, detail)))
        mp.setattr(ls, "documents_dir", lambda: self.docs)

    def _ask(self, parent, title, label, text=""):
        self.asked.append((title, label, text))
        return self.texts.pop(0) if self.texts else None

    def _dir(self, parent, title, start=""):
        self.starts.append(start)
        return self.dirs.pop(0) if self.dirs else None

    def _confirm(self, parent, title, text, detail="", ok_text="OK", cancel_text="Annuler"):
        self.confirms.append((title, text, detail, ok_text, cancel_text))
        return self.confirm_answer


@pytest.fixture
def dlg(monkeypatch, tmp_path):
    return Dlg(monkeypatch, tmp_path)


@pytest.fixture
def win(qtbot, ctx, dlg):
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.show()
    return w


def make_lib(tmp_path, name, motifs=0):
    lib = libraries.create(name, tmp_path / "libs")
    if motifs:
        root = tmp_path / f"motifs_{name}"
        root.mkdir()
        for i in range(motifs):
            (root / f"{name}{i:02d}.exp").write_bytes(f"EXP-{name}-{i}".encode() * 20)
        db = Database(lib.db_path)
        from core.repositories import SourceFolderRepo
        SourceFolderRepo(db).add(root)
        db.close_all()
    return lib


def index_all(qtbot, ctx):
    ctx.indexing.start()
    qtbot.waitUntil(ok(lambda: not ctx.indexing.running and ctx.indexing.last_result), timeout=10000)


def settled(w):
    return ok(lambda: not w.state.query_pending)


def pump(qapp):
    qapp.processEvents()
    qapp.processEvents()


# --- fonctions pures ---------------------------------------------------------------------------
def test_match_score_order(tmp_path):
    def lib(name, d="x"):
        return libraries.Library("i" + name, name, None, tmp_path / d)
    assert ls.match_score(lib("Broderie"), "bro") == 4          # préfixe du nom
    assert ls.match_score(lib("Atelier Broderie"), "bro") == 3  # mot du nom
    assert ls.match_score(lib("Zébroé"), "bro") == 2            # sous-chaîne du nom
    assert ls.match_score(lib("Autre", "mes_bro_dossiers"), "bro") == 1   # chemin
    assert ls.match_score(lib("Autre"), "zzz") == 0
    assert ls.match_score(lib("Épure"), "epu") == 4             # accents ignorés
    libs = [lib("Zébroé"), lib("Atelier Broderie"), lib("Broderie")]
    assert ls.best_match(libs, "bro").name == "Broderie"
    assert ls.best_match(libs, "") is None and ls.best_match(libs, "qqq") is None


def test_validate_name():
    assert ls.validate_name("  ") and ls.validate_name("a/b") and ls.validate_name("a:b")
    assert ls.validate_name("Mes motifs") is None


# --- bouton --------------------------------------------------------------------------------------
def test_button_shows_active_library_and_tooltip(win, ctx):
    sw = win.library_switcher
    assert sw.button.text() == "Ma bibliothèque"
    assert sw.button.toolTip() == "Ma bibliothèque : changer la bibliothèque"
    assert "Ma bibliothèque" in sw.button.accessibleName()
    assert win.left_panel._lay.itemAt(0).widget() is sw                 # en tête, au-dessus des blocs
    assert list(win.left_panel.sections) == ["library", "folders", "tags", "machine"]


def test_button_follows_switch_and_rename(win, ctx, tmp_path, dlg):
    b = make_lib(tmp_path, "Atelier")
    assert ctx.switch_library(b.id) is None
    assert win.library_switcher.button.text() == "Atelier"
    dlg.texts.append("Atelier 2")
    assert win.library_switcher.rename_library(b.id)
    assert win.library_switcher.button.text() == "Atelier 2"


# --- popup ------------------------------------------------------------------------------------
def three_libs(tmp_path):
    b = make_lib(tmp_path, "Brode")
    c = make_lib(tmp_path, "Perdue")
    shutil.rmtree(c.data_dir)                                       # dossier absent
    return b, c


def test_popup_lists_libraries_with_check_and_missing(win, ctx, tmp_path, qtbot):
    b, c = three_libs(tmp_path)
    pop = win.library_switcher.open_popup()
    qtbot.waitUntil(pop.isVisible)
    rows = pop.rows()
    assert [r.lib.name for r in rows] == ["Ma bibliothèque", "Brode", "Perdue"]
    assert [r.is_active for r in rows] == [True, False, False]
    assert not rows[0].check.pixmap().isNull() and rows[1].check.pixmap().isNull()
    assert rows[0].path_label.toolTip() == str(ctx.library.data_dir)
    lost = rows[2]
    assert not lost.status_label.isHidden() and lost.status_label.text() == "introuvable"
    assert not lost.name_label.isEnabled() and rows[1].status_label.isHidden()
    assert [b.text() for b in pop.actions.values()] == [
        "Créer une bibliothèque…", "Changer de bibliothèque…", "Vider le cache et recharger",
        "Fusionner des bibliothèques…", "Paramètres…"]
    assert pop.panel.width() == ls.POPUP_W
    pop.close()
    assert win.library_switcher.popup is None


def test_button_click_toggles_popup(win, qtbot):
    sw = win.library_switcher
    sw.button.click()
    assert sw.popup is not None
    sw.button.click()
    assert sw.popup is None


def test_search_keeps_only_best_result_clear_and_enter(win, ctx, tmp_path, qtbot):
    make_lib(tmp_path, "Atelier brode")
    make_lib(tmp_path, "Brode")
    pop = win.library_switcher.open_popup()
    assert len(pop.rows()) == 3 and not pop.clear_action.isVisible()
    pop.search.setText("brod")
    assert [r.lib.name for r in pop.rows()] == ["Brode"]            # préfixe > mot du nom
    pop.search.setText("zzzz")
    assert pop.rows() == [] and not pop.no_result.isHidden()
    pop.clear_action.trigger()
    assert pop.search.text() == "" and len(pop.rows()) == 3 and pop.no_result.isHidden()
    pop.search.setText("brod")
    QTest.keyClick(pop.search, Qt.Key.Key_Return)                   # Entrée : ouvre le résultat
    assert ctx.library.name == "Brode"
    assert win.library_switcher.popup is None


def test_search_matches_path(win, ctx, tmp_path):
    make_lib(tmp_path, "Zeta")
    pop = win.library_switcher.open_popup()
    pop.search.setText("zeta.broderielib")
    assert [r.lib.name for r in pop.rows()] == ["Zeta"]
    pop.close()


def test_arrow_keys_navigate_when_field_empty_and_escape_closes(win, ctx, tmp_path):
    make_lib(tmp_path, "Brode")
    pop = win.library_switcher.open_popup()
    assert pop.current_library().name == "Ma bibliothèque"          # l'active est surlignée
    QTest.keyClick(pop.search, Qt.Key.Key_Down)
    assert pop.current_library().name == "Brode"
    QTest.keyClick(pop.search, Qt.Key.Key_Down)
    assert pop.current_library().name == "Brode"                    # bornée
    QTest.keyClick(pop.search, Qt.Key.Key_Up)
    assert pop.current_library().name == "Ma bibliothèque"
    QTest.keyClick(pop.search, Qt.Key.Key_Down)
    QTest.keyClick(pop.search, Qt.Key.Key_Return)
    assert ctx.library.name == "Brode"
    pop2 = win.library_switcher.open_popup()
    QTest.keyClick(pop2.search, Qt.Key.Key_Escape)
    assert win.library_switcher.popup is None


def test_click_row_switches_patterns_and_keeps_global_settings(qtbot, ctx, win, tmp_path, corpus):
    ctx.folders.add(corpus)
    index_all(qtbot, ctx)
    win.reload()
    qtbot.waitUntil(ok(lambda: win.state.total == 12 and not win.state.query_pending), timeout=8000)
    b = make_lib(tmp_path, "Brode", motifs=5)
    ctx.settings.set("theme_mode", "nuit")
    pop = win.library_switcher.open_popup()
    row = next(r for r in pop.rows() if r.lib.id == b.id)
    QTest.mouseClick(row, Qt.MouseButton.LeftButton, pos=QPoint(40, 10))
    assert ctx.library.id == b.id and win.library_switcher.popup is None
    index_all(qtbot, ctx)
    qtbot.waitUntil(ok(lambda: win.state.total == 5 and not win.state.query_pending), timeout=8000)
    assert ctx.settings.get("theme_mode") == "nuit"                 # réglage global conservé
    assert win.library_switcher.button.text() == "Brode"


def test_click_active_row_just_closes_and_refusal_shows_toast(win, ctx, tmp_path, monkeypatch):
    b = make_lib(tmp_path, "Brode")
    pop = win.library_switcher.open_popup()
    pop.choose(ctx.library.id)
    assert win.library_switcher.popup is None and ctx.library.name == "Ma bibliothèque"
    monkeypatch.setattr(ctx, "switch_library", lambda i: "Indexation en cours : patientez.")
    win.library_switcher.open_popup().choose(b.id)
    assert "Indexation en cours" in win.toast.label.text()


def test_unavailable_library_click_gives_message(win, ctx, tmp_path):
    _b, c = three_libs(tmp_path)
    win.library_switcher.open_popup().choose(c.id)
    assert "introuvable" in win.toast.label.text() and ctx.library.name == "Ma bibliothèque"


# --- menu « … » ----------------------------------------------------------------------------------
def row_menu(win, lib_id):
    pop = win.library_switcher.open_popup()
    return pop, pop.build_row_menu(libraries.get(lib_id))


def trigger(win, qapp, menu, text):
    act = next(a for a in menu.actions() if a.text() == text)
    act.trigger()
    pump(qapp)


def test_row_menu_entries(win, ctx, tmp_path):
    b = make_lib(tmp_path, "Brode")
    _pop, menu = row_menu(win, b.id)
    assert [a.text() for a in menu.actions() if a.text()] == [
        "Changer l'icône…", "Afficher dans le Finder", "Renommer…", "Retirer de la liste…"]


def test_change_icon_shape_image_and_remove(win, ctx, tmp_path, monkeypatch, qapp):
    b = make_lib(tmp_path, "Brode")
    _pop, menu = row_menu(win, b.id)
    monkeypatch.setattr(ls, "pick_icon", lambda parent, lib: ("set", "star:vert"))
    trigger(win, qapp, menu, "Changer l'icône…")
    assert libraries.get(b.id).icon == "star:vert"
    src = tmp_path / "logo.png"
    img = QImage(300, 200, QImage.Format.Format_RGB32)
    img.fill(Qt.GlobalColor.red)
    assert img.save(str(src))
    monkeypatch.setattr(ls, "pick_icon", lambda parent, lib: ("image", str(src)))
    assert win.library_switcher.change_icon(b.id)
    icon = libraries.get(b.id).icon
    assert icon.endswith("library_icons/" + b.id + ".png") and QImage(icon).width() == 128
    assert not ls.library_pixmap(icon, 30).isNull()
    monkeypatch.setattr(ls, "pick_icon", lambda parent, lib: ("none", None))
    assert win.library_switcher.change_icon(b.id)
    assert libraries.get(b.id).icon is None
    monkeypatch.setattr(ls, "pick_icon", lambda parent, lib: ("image", str(tmp_path / "absent.png")))
    assert not win.library_switcher.change_icon(b.id) and "illisible" in win.toast.label.text()


def test_icon_picker_dialog_results(qtbot, ctx, tmp_path, dlg):
    lib = make_lib(tmp_path, "Brode")
    d = ls.IconPickerDialog(lib)
    qtbot.addWidget(d)
    d._shape_btns["flower"].click()
    d._color_btns["rose"].click()
    d.buttons.accepted.emit()
    assert d.result_value == ("set", "flower:rose")
    d2 = ls.IconPickerDialog(lib)
    qtbot.addWidget(d2)
    d2.remove_btn.click()
    assert d2.result_value == ("none", None)
    d3 = ls.IconPickerDialog(lib)
    qtbot.addWidget(d3)
    dlg.images.append("/tmp/x.png")
    d3.image_btn.click()
    assert d3.result_value == ("image", "/tmp/x.png")


def test_reveal_in_finder(win, ctx, tmp_path, monkeypatch, qapp):
    b = make_lib(tmp_path, "Brode")
    seen = []
    monkeypatch.setattr(ls, "reveal", lambda p: seen.append(p) or True)
    _pop, menu = row_menu(win, b.id)
    trigger(win, qapp, menu, "Afficher dans le Finder")
    assert seen == [str(b.data_dir)]
    shutil.rmtree(b.data_dir)
    monkeypatch.setattr(ls, "reveal", lambda p: False)
    assert not win.library_switcher.reveal_library(b.id) and "introuvable" in win.toast.label.text()


def test_rename_via_menu_and_errors(win, ctx, tmp_path, dlg, qapp):
    b = make_lib(tmp_path, "Brode")
    make_lib(tmp_path, "Autre")
    dlg.texts += ["Autre"]                                  # doublon : refusé par le moteur
    _pop, menu = row_menu(win, b.id)
    trigger(win, qapp, menu, "Renommer…")
    assert libraries.get(b.id).name == "Brode" and dlg.notes and "Autre" in dlg.notes[-1][1]
    dlg.texts += ["a/b", "Brode renommée"]                  # nom invalide puis valide
    assert win.library_switcher.rename_library(b.id)
    assert libraries.get(b.id).name == "Brode renommée" and len(dlg.notes) == 2
    assert dlg.asked[-1][2] == "a/b"                        # la saisie est conservée à la redemande


def test_remove_needs_yes_and_does_not_delete_files(win, ctx, tmp_path, dlg, qapp):
    b = make_lib(tmp_path, "Brode")
    _pop, menu = row_menu(win, b.id)
    dlg.confirm_answer = False                              # « Non » : rien ne change
    trigger(win, qapp, menu, "Retirer de la liste…")
    assert libraries.get(b.id) is not None
    title, text, detail, yes, no = dlg.confirms[-1]
    assert text == "Êtes-vous sûr ?" and (yes, no) == ("Oui", "Non") and "ne sont pas supprimés" in detail
    dlg.confirm_answer = True
    assert win.library_switcher.remove_flow(b.id)
    assert libraries.get(b.id) is None and b.data_dir.is_dir()      # fichiers conservés


def test_remove_impossible_for_only_library(win, ctx, dlg, qapp):
    only = ctx.library
    _pop, menu = row_menu(win, only.id)
    rm = next(a for a in menu.actions() if a.text() == "Retirer de la liste…")
    assert not rm.isEnabled()
    dlg.confirm_answer = True
    assert not win.library_switcher.remove_flow(only.id)
    assert libraries.get(only.id) is not None and "seule" in win.toast.label.text()


def test_remove_active_switches_to_other(win, ctx, tmp_path, dlg):
    b = make_lib(tmp_path, "Brode")
    dlg.confirm_answer = True
    active = ctx.library.id
    assert win.library_switcher.remove_flow(active)
    assert ctx.library.id == b.id and libraries.get(active) is None


def test_remove_active_asks_which_when_several(win, ctx, tmp_path, dlg):
    b = make_lib(tmp_path, "Brode")
    c = make_lib(tmp_path, "Cèdre")
    dlg.confirm_answer = True
    dlg.items.append(1)                                     # second candidat de la liste
    assert win.library_switcher.remove_flow(ctx.library.id)
    assert ctx.library.id == c.id and libraries.get(b.id) is not None


# --- actions globales ----------------------------------------------------------------------------
def test_create_library_asks_name_then_folder_in_documents(win, ctx, tmp_path, dlg, qapp):
    out = tmp_path / "sortie"
    out.mkdir()
    dlg.texts += ["", "a/b", "Ma nouvelle"]
    dlg.dirs.append(str(out))
    pop = win.library_switcher.open_popup()
    pop.actions["create"].click()
    pump(qapp)
    assert dlg.starts == [str(dlg.docs)]                    # dossier ouvert par défaut : ~/Documents
    assert len(dlg.notes) == 2 and dlg.notes[0][0] == "Nom invalide"
    assert ctx.library.name == "Ma nouvelle"
    assert ctx.library.data_dir.parent == out and ctx.library.data_dir.name == "Ma nouvelle.broderielib"
    assert win.library_switcher.button.text() == "Ma nouvelle"
    assert "créée" in win.toast.label.text()


def test_create_library_cancelled(win, ctx, dlg):
    before = len(libraries.list_libraries())
    assert win.library_switcher.create_library_flow() is None            # nom annulé
    dlg.texts.append("X")
    assert win.library_switcher.create_library_flow() is None            # dossier annulé
    assert len(libraries.list_libraries()) == before and dlg.starts == [str(dlg.docs)]


def test_create_library_engine_error_is_reported(win, ctx, dlg, tmp_path):
    dlg.texts.append("Ma bibliothèque")                                  # existe déjà
    dlg.dirs.append(str(tmp_path))
    assert win.library_switcher.create_library_flow() is None
    assert dlg.notes[-1][0] == "Bibliothèque non créée"


def test_open_existing_adds_and_switches(win, ctx, tmp_path, dlg, qapp):
    folder = tmp_path / "ailleurs" / "Archive.broderielib"
    folder.mkdir(parents=True)
    Database(folder / "catalogue.sqlite3").close_all()
    dlg.dirs += [str(folder), str(folder)]
    pop = win.library_switcher.open_popup()
    pop.actions["open"].click()
    pump(qapp)
    assert dlg.starts[0] == str(dlg.docs)
    assert ctx.library.name == "Archive" and ctx.library.data_dir == folder
    first = ctx.library.id
    assert ctx.switch_library(libraries.list_libraries()[0].id) is None
    assert win.library_switcher.open_existing_flow()                     # déjà connue : on l'ouvre simplement
    assert ctx.library.id == first and len(libraries.list_libraries()) == 2


def test_open_existing_rejects_non_library(win, ctx, tmp_path, dlg):
    dlg.dirs.append(str(tmp_path))
    assert not win.library_switcher.open_existing_flow()
    assert dlg.notes[-1][0] == "Bibliothèque non ajoutée"


def test_empty_cache_from_popup_toasts_count(qtbot, win, ctx, qapp):
    from PIL import Image
    qtbot.wait(600)         # la purge de démarrage (loader.maintain, hors thread UI) retirerait sinon cette vignette « inconnue »
    win.loader.store.put("ab" * 32, [1], 64, Image.new("RGB", (8, 8)))
    resets = []
    ctx.thumbs_reset.connect(lambda: resets.append(1))
    pop = win.library_switcher.open_popup()
    pop.actions["cache"].click()
    pump(qapp)
    assert resets == [1]
    assert win.toast.label.text().replace("\u00a0", " ").replace("\u202f", " ").startswith("Cache vidé : 1 vignette (")
    assert win.loader.store.get("ab" * 32, [1], 64) is None


def test_empty_cache_and_reload_in_settings(qtbot, ctx, win, tmp_path):
    from PIL import Image
    win.loader.store.put("cd" * 32, [1], 64, Image.new("RGB", (8, 8)))
    win.open_settings()
    st = win.settings_dialog.storage
    resets = []
    ctx.thumbs_reset.connect(lambda: resets.append(1))
    st.reload_btn.click()
    qtbot.waitUntil(ok(lambda: "rechargées" in st.status.text() and st.reload_btn.isEnabled()), timeout=5000)
    assert resets and win.loader.store.get("cd" * 32, [1], 64) is None
    b = make_lib(tmp_path, "Brode")                         # le panneau suit la bibliothèque ouverte
    assert ctx.switch_library(b.id) is None
    assert st.store is ctx.thumb_store and st.path_label.text() == str(ctx.thumb_store.root)


# --- fusion --------------------------------------------------------------------------------------
def test_merge_flow_report(qtbot, win, ctx, tmp_path, dlg, monkeypatch):
    b = make_lib(tmp_path, "Brode", motifs=3)
    monkeypatch.setattr(ls, "pick_merge", lambda parent, libs, active: (b.id, ctx.library.id))
    dlg.confirm_answer = False
    assert not win.library_switcher.merge_flow()                         # confirmation refusée : rien
    assert libraries.get(b.id) is not None and not ctx.folders.list()
    dlg.confirm_answer = True
    assert win.library_switcher.merge_flow()
    title, text, detail, yes, _no = dlg.confirms[-1]
    assert "Brode" in text and yes == "Fusionner"
    assert dlg.notes[-1][0] == "Fusion terminée" and "Dossiers ajoutés : 1" in dlg.notes[-1][2]
    assert len(ctx.folders.list()) == 1 and libraries.get(b.id) is None
    qtbot.waitUntil(ok(lambda: not ctx.indexing.running), timeout=10000)


def test_merge_needs_two_libraries_and_reports_engine_error(win, ctx, tmp_path, dlg, monkeypatch):
    assert not win.library_switcher.merge_flow() and "deux bibliothèques" in win.toast.label.text()
    b = make_lib(tmp_path, "Brode")
    monkeypatch.setattr(ls, "pick_merge", lambda parent, libs, active: (b.id, ctx.library.id))
    monkeypatch.setattr(ctx, "merge_libraries", lambda s, t: "Fusion refusée.")
    dlg.confirm_answer = True
    assert not win.library_switcher.merge_flow()
    assert dlg.notes[-1] == ("Fusion impossible", "Fusion refusée.", "")


def test_merge_dialog_validation_and_report_text(qtbot, ctx, tmp_path):
    b = make_lib(tmp_path, "Brode")
    c = make_lib(tmp_path, "Perdue")
    shutil.rmtree(c.data_dir)
    d = ls.MergeDialog(libraries.list_libraries(), ctx.library.id)
    qtbot.addWidget(d)
    assert d.target.currentData() == ctx.library.id and d.source.currentData() == b.id
    assert d.ok_btn.isEnabled()
    d.source.setCurrentIndex(d.source.findData(ctx.library.id))
    assert not d.ok_btn.isEnabled() and "différentes" in d.error.text()
    d.source.setCurrentIndex(d.source.findData(c.id))
    assert not d.ok_btn.isEnabled() and "introuvable" in d.error.text()
    from core.library_merge import MergeReport
    rep = MergeReport("a", "b", added_folders=["/x"], skipped_folders=[("/y", "déjà présent")],
                      matched_patterns=2, pending_patterns=3)
    head, detail = ls.merge_report_text(rep, "A", "B")
    assert "« A »" in head and "Dossiers ajoutés : 1" in detail and "Dossiers ignorés : 1" in detail
    assert "3 motifs attendent" in detail


# --- état vide -----------------------------------------------------------------------------------
def test_empty_state_library_without_folder(win, ctx, dlg, corpus, qtbot):
    assert win.center.currentIndex() == 0
    assert "Aucun dossier source" in win.empty_label.text()
    assert win.empty_btn.text() == "Ajouter un dossier…"
    assert win.empty_state.title.text() == "Glisser-déposer"
    assert win.empty_state.subtitle.text() == "Glissez-déposez des dossiers de motifs sur cette fenêtre pour les ajouter."
    dlg.dirs.append(str(corpus))
    win.empty_btn.click()                                   # garde son comportement : ajoute un dossier
    assert [f.path for f in ctx.folders.list()] == [str(corpus)]
    qtbot.waitUntil(ok(lambda: not ctx.indexing.running), timeout=10000)


def test_empty_state_without_library(win, ctx, dlg, qtbot):
    ctx.library = None                                      # repli de session : aucune bibliothèque configurée
    win._refresh_page()
    assert win.center.currentIndex() == 0
    assert win.empty_btn.text() == "Ajouter une bibliothèque"
    assert "Aucune bibliothèque" in win.empty_label.text()
    dlg.texts.append("Première")
    dlg.dirs.append(str(dlg.docs))
    win.empty_btn.click()
    assert ctx.library is not None and ctx.library.name == "Première"
    assert dlg.starts == [str(dlg.docs)]


# --- glisser-déposer -----------------------------------------------------------------------------
def mime_of(*paths_):
    m = QMimeData()
    m.setUrls([QUrl.fromLocalFile(str(p)) for p in paths_])
    return m


def enter(win, mime):
    ev = QDragEnterEvent(QPoint(30, 30), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier)
    win.dragEnterEvent(ev)
    return ev


def drop(win, mime):
    ev = QDropEvent(QPointF(30, 30), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier)
    win.dropEvent(ev)
    return ev


def test_drag_enter_accepts_only_folders_and_highlights(win, tmp_path, corpus):
    f = tmp_path / "seul.exp"
    f.write_bytes(b"x")
    m_dir, m_file = mime_of(corpus), mime_of(f)
    remote = QMimeData()
    remote.setUrls([QUrl("https://exemple.org/x")])
    assert enter(win, m_dir).isAccepted() and win.drop_overlay.isVisible()
    win.dragLeaveEvent(None)
    assert not win.drop_overlay.isVisible()
    assert not enter(win, m_file).isAccepted() and not win.drop_overlay.isVisible()
    assert not enter(win, remote).isAccepted()
    assert not enter(win, QMimeData()).isAccepted()
    assert enter(win, mime_of(f, corpus)).isAccepted()      # mélange : les dossiers sont retenus
    win.dragLeaveEvent(None)


def test_drop_folders_adds_them_and_indexes(qtbot, win, ctx, tmp_path, corpus):
    other = tmp_path / "autres"
    other.mkdir()
    (other / "Z.exp").write_bytes(b"EXP-Z" * 30)
    m = mime_of(corpus, other)
    assert enter(win, m).isAccepted()
    drop(win, m)
    assert not win.drop_overlay.isVisible()
    assert {f.path for f in ctx.folders.list()} == {str(corpus), str(other)}
    assert "2 dossiers ajoutés" in win.toast.label.text()
    qtbot.waitUntil(ok(lambda: not ctx.indexing.running and ctx.indexing.last_result), timeout=10000)
    qtbot.waitUntil(ok(lambda: win.state.total == 13 and not win.state.query_pending), timeout=8000)
    assert win.center.currentIndex() != 0


def test_drop_during_conversion_defers_indexing_then_runs_it(qtbot, win, ctx, corpus):
    from ui.convert_service import ConvertSummary
    win.convert._worker = object()                           # conversion « en cours »
    win.convert.db = ctx.db
    drop(win, mime_of(corpus))
    assert [f.path for f in ctx.folders.list()] == [str(corpus)]     # dossier ajouté…
    assert not ctx.indexing.running and win._index_pending            # …indexation différée
    assert "indexation après la conversion" in win.toast.label.text()
    win.convert._worker = None                                # fin de la conversion
    win._convert_finished(ConvertSummary())
    assert not win._index_pending
    qtbot.waitUntil(ok(lambda: not ctx.indexing.running and ctx.indexing.last_result), timeout=10000)
    assert ctx.indexing.last_result.cancelled is False


def test_index_requested_during_conversion_is_deferred_not_lost(win, ctx, corpus):
    ctx.folders.add(corpus)
    win.convert._worker = object()
    try:
        assert win.request_index() is False and win._index_pending and not ctx.indexing.running
    finally:
        win.convert._worker = None
        win._index_pending = False


def test_drop_files_only_is_ignored_with_message(win, ctx, tmp_path):
    f = tmp_path / "seul.exp"
    f.write_bytes(b"x")
    drop(win, mime_of(f))
    assert not ctx.folders.list()
    assert "1 fichier ignoré" in win.toast.label.text()


def test_drop_mixed_reports_ignored_files(qtbot, win, ctx, tmp_path, corpus):
    f = tmp_path / "seul.exp"
    f.write_bytes(b"x")
    drop(win, mime_of(corpus, f))
    assert [x.path for x in ctx.folders.list()] == [str(corpus)]
    assert "1 dossier ajouté" in win.toast.label.text() and "1 fichier ignoré" in win.toast.label.text()
    qtbot.waitUntil(ok(lambda: not ctx.indexing.running), timeout=10000)


def test_drop_overlapping_folder_is_refused_and_reported(qtbot, win, ctx, dlg, corpus):
    ctx.folders.add(corpus)
    drop(win, mime_of(corpus / "sous"))
    assert len(ctx.folders.list()) == 1
    assert dlg.notes and dlg.notes[-1][0] == "Dossiers non ajoutés" and str(corpus / "sous") in dlg.notes[-1][1]


def test_drop_without_library_asks_name_in_documents(qtbot, win, ctx, dlg, corpus):
    ctx.library = None
    win._refresh_page()
    dlg.texts.append("Depuis le Finder")
    dlg.dirs.append(str(dlg.docs))
    drop(win, mime_of(corpus))
    assert dlg.starts == [str(dlg.docs)]
    assert ctx.library is not None and ctx.library.name == "Depuis le Finder"
    assert [f.path for f in ctx.folders.list()] == [str(corpus)]
    qtbot.waitUntil(ok(lambda: not ctx.indexing.running), timeout=10000)


def test_drop_without_library_cancelled_adds_nothing(win, ctx, dlg, corpus):
    ctx.library = None
    drop(win, mime_of(corpus))                              # nom annulé
    assert not ctx.folders.list()


def test_tests_never_touch_real_profile(ctx, tmp_path):
    for lib in libraries.list_libraries():
        assert str(lib.data_dir).startswith(str(tmp_path))
    assert str(paths.base_dir()).startswith(str(tmp_path))
