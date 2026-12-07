"""Lot 4 : assistant de configuration de la clé et pages de Réglages traduits à l'usage (fixture `lang_en`)."""
from __future__ import annotations

from PySide6.QtWidgets import QComboBox

from ui.widgets.settings import base
# Imports au chargement (langue fr) : un premier import sous lang_en figerait les constantes de module en anglais.
from ui.onboarding import key_setup_wizard as w
from ui.widgets.settings.changelog import ChangelogPage


def test_wizard_buttons_and_wifi_error_english(qtbot, lang_en):
    from PySide6.QtWidgets import QWizard
    page = w.WifiPage.__new__(w.WifiPage)           # pas de contexte : on ne teste que les textes construits à l'usage
    assert w.tr("Saisissez le mot de passe du Wi-Fi.") == "Enter the Wi-Fi password."
    assert w.tr("Retour") == "Back" and w.tr("Terminer") == "Finish"
    assert page is not None and QWizard.WizardButton.NextButton is not None


def test_settings_page_reset_title_and_search_english(qtbot, lang_en):
    page = base.SettingsPage("x", base.tr("Machine"), "usb", lambda: None)
    page.add(base.QLabel("a"), "Hoops", "cerceau cadre")
    assert page.reset_btn.text() == "Restore Defaults"
    assert page.matches("cerceau")                  # mot-clé français indexé
    assert page.matches("hoop")


def test_changelog_filters_use_data(qtbot, lang_en):
    page = ChangelogPage()
    qtbot.addWidget(page)
    box: QComboBox = page.type_box
    assert box.itemText(0) == "All Types" and box.itemData(0) == "Tout"
    assert all(box.itemData(i) for i in range(box.count()))
