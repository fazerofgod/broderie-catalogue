"""Infrastructure i18n : tr/trn/resolve, catalogues, sélecteur de langue, relance."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QProcess

from core import i18n
from core.locales import en as en_mod
from ui import restart
from ui.widgets.settings import language as language_mod
from ui.widgets.settings.language import LanguageWidget


def test_tr_fr_returns_key_and_formats():
    assert i18n.tr("Plus tard") == "Plus tard"
    assert i18n.tr("Langue actuelle : {lang}", lang="X") == "Langue actuelle : X"


def test_tr_en_and_missing(lang_en):
    assert i18n.tr("Plus tard") == "Later"
    assert i18n.tr("Langue actuelle : {lang}", lang="English") == "Current language: English"
    assert i18n.tr("Inconnue {x}", x=1) == "Inconnue 1"
    assert "Inconnue {x}" in i18n.missing()


def test_trn_plural_rules(monkeypatch):
    assert i18n.trn(0, "{n} motif", "{n} motifs") == "0 motif"
    assert i18n.trn(1, "{n} motif", "{n} motifs") == "1 motif"
    assert i18n.trn(2, "{n} motif", "{n} motifs") == "2 motifs"
    i18n.set_language("en")
    monkeypatch.setitem(en_mod.EN, "{n} motif", "{n} pattern")
    monkeypatch.setitem(en_mod.EN, "{n} motifs", "{n} patterns")
    assert i18n.trn(0, "{n} motif", "{n} motifs") == "0 patterns"
    assert i18n.trn(1, "{n} motif", "{n} motifs") == "1 pattern"


def test_resolve(monkeypatch):
    assert i18n.resolve("fr") == "fr" and i18n.resolve("en") == "en"
    for sysl, want in ((["fr-FR", "en-US"], "fr"), (["en-GB", "fr"], "en"), (["de"], "en"), ([], "en")):
        monkeypatch.setattr(i18n, "_system_languages", lambda v=sysl: v)
        assert i18n.resolve("auto") == want
        assert i18n.resolve(None) == want


def test_set_language_invalid_falls_back_to_fr():
    i18n.set_language("zz")
    assert i18n.language() == "fr"


def test_merge_conflict_and_duplicates_ok():
    assert en_mod.merge({"a": {"x": "1"}, "b": {"x": "1", "y": "2"}}) == {"x": "1", "y": "2"}
    with pytest.raises(ValueError, match="x"):
        en_mod.merge({"a": {"x": "1"}, "b": {"x": "2"}})


def test_catalog_includes_common():
    assert en_mod.EN["Redémarrer maintenant"] == "Restart now"


# --- LanguageWidget ---------------------------------------------------------------
def test_language_widget_writes_setting_and_asks_restart(qtbot, ctx, monkeypatch):
    asked = []
    monkeypatch.setattr(i18n, "_system_languages", lambda: ["fr-FR"])
    monkeypatch.setattr(restart, "ask_restart", lambda parent: asked.append(parent) or False)
    w = LanguageWidget(ctx)
    qtbot.addWidget(w)
    assert w.combo.currentData() == "auto" and w.note.isHidden()
    w.combo.setCurrentIndex(w.combo.findData("en"))
    assert ctx.settings.get("ui_language") == "en"
    assert asked == [w]
    assert not w.note.isHidden() and "Français" in w.note.text()      # relance en attente (langue active : fr)


def test_language_widget_same_language_no_popin(qtbot, ctx, monkeypatch):
    asked = []
    monkeypatch.setattr(restart, "ask_restart", lambda parent: asked.append(1))
    w = LanguageWidget(ctx)
    qtbot.addWidget(w)
    w.combo.setCurrentIndex(w.combo.findData("fr"))
    assert ctx.settings.get("ui_language") == "fr" and not asked


def test_language_widget_reads_setting(qtbot, ctx):
    ctx.settings.set("ui_language", "en")
    w = LanguageWidget(ctx)
    qtbot.addWidget(w)
    assert w.combo.currentData() == "en"
    assert language_mod.KEY_LANGUAGE == "ui_language"


# --- relance ----------------------------------------------------------------------
def _capture(monkeypatch):
    calls = []
    monkeypatch.setattr(QProcess, "startDetached", staticmethod(lambda p, a: calls.append((p, list(a))) or True))
    return calls


def test_spawn_source_mode(monkeypatch):
    calls = _capture(monkeypatch)
    monkeypatch.setattr(restart.version, "is_frozen", lambda: False)
    restart.remember_argv(["main.py", "--fake"])
    restart._spawn()
    prog, args = calls[0]
    assert prog == restart.sys.executable and args[0].endswith("main.py") and args[1:] == ["--fake"]


def test_spawn_frozen_mode(monkeypatch, tmp_path):
    calls = _capture(monkeypatch)
    monkeypatch.setattr(restart.version, "is_frozen", lambda: True)
    monkeypatch.setattr(restart.version, "app_bundle_path", lambda: tmp_path / "X.app")
    restart.remember_argv(["exe", "--demo"])
    restart._spawn()
    assert calls == [("/usr/bin/open", ["-n", str(tmp_path / "X.app"), "--args", "--demo"])]


def test_spawn_failure_notifies(monkeypatch):
    monkeypatch.setattr(QProcess, "startDetached", staticmethod(lambda p, a: False))
    shown = []
    monkeypatch.setattr(restart.dialogs, "notify", lambda parent, title, text, detail="": shown.append(text))
    restart.remember_argv(["main.py"])
    restart._spawn()
    assert shown == ["Relancez l'application manuellement."]


def test_relaunch_connects_once_and_quits(qapp, monkeypatch):
    quits = []
    monkeypatch.setattr(restart.QApplication, "quit", staticmethod(lambda: quits.append(1)))
    monkeypatch.setattr(restart, "_armed", False)
    restart.relaunch()
    restart.relaunch()
    assert len(quits) == 2 and restart._armed
    qapp.aboutToQuit.disconnect(restart._spawn)


def test_ask_restart_choices(monkeypatch):
    launched = []
    monkeypatch.setattr(restart, "relaunch", lambda: launched.append(1))
    monkeypatch.setattr(restart.dialogs, "question", lambda *a, **k: True)
    assert restart.ask_restart(None) is True and launched
    launched.clear()
    monkeypatch.setattr(restart.dialogs, "question", lambda *a, **k: False)
    assert restart.ask_restart(None) is False and not launched
