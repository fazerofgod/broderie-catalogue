"""Correctifs QA : blocs de barre latérale traduits, mots-clés EN des Réglages, relance figée, recherche d'Activité."""
from __future__ import annotations

from ui import restart
from ui.settings import SettingsDialog
from ui.widgets.general_settings import GeneralSettings
from ui.widgets.sidebar import BLOCKS


def test_sidebar_block_switches_are_translated(qtbot, ctx, lang_en):
    g = GeneralSettings(ctx)
    qtbot.addWidget(g)
    assert g.block_switches["library"].text() == "Library"
    assert g.block_switches["folders"].text() == "Folders"


def test_key_page_matches_english_keywords(qtbot, ctx, lang_en):
    d = SettingsDialog(ctx)
    qtbot.addWidget(d)
    assert d.pages["key"].matches("energy")
    assert d.pages["general"].matches("download")


def test_frozen_without_bundle_uses_executable_alone(monkeypatch):
    monkeypatch.setattr(restart.version, "is_frozen", lambda: True)
    monkeypatch.setattr(restart.version, "app_bundle_path", lambda: None)
    restart.remember_argv(["exe", "--demo"])
    assert restart._command() == (restart.sys.executable, ["--demo"])


def test_spawn_runs_after_shutdown(qapp, monkeypatch):
    order = []
    monkeypatch.setattr(restart, "_armed", False)
    monkeypatch.setattr(restart, "_spawn", lambda: order.append("spawn"))
    monkeypatch.setattr(restart.QApplication, "quit", staticmethod(qapp.aboutToQuit.emit))   # sans quitter vraiment
    shutdown = lambda: order.append("shutdown")                                              # noqa: E731
    qapp.aboutToQuit.connect(shutdown)                    # comme main.py : ctx.shutdown connecté avant relaunch()
    try:
        restart.relaunch()
    finally:
        qapp.aboutToQuit.disconnect(shutdown)
        qapp.aboutToQuit.disconnect()
    assert order == ["shutdown", "spawn"]


def test_question_survives_micro_fx(qtbot):
    """micro_fx invalidait la référence du 1er bouton ajouté → « C++ object already deleted » (changement de langue)."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox
    from ui import dialogs
    from ui.widgets import micro_fx
    micro_fx.install(QApplication.instance())
    seen = {}

    def answer():
        box = QApplication.activeModalWidget()
        seen["default"] = box.buttonRole(box.defaultButton())
        box.defaultButton().click()
    try:
        QTimer.singleShot(50, answer)
        assert dialogs.question(None, "T", "texte", "Oui", "Non") is True
        assert seen["default"] == QMessageBox.ButtonRole.AcceptRole
        QTimer.singleShot(50, lambda: QApplication.activeModalWidget().reject())
        assert dialogs.confirm(None, "T", "texte") is False
    finally:
        micro_fx.uninstall()
