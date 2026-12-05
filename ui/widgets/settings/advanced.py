"""Réglages › Avancé et À propos."""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QLabel, QVBoxLayout, QWidget

from core import diagnostics, updater, version
from ui import style
from ui.widgets.settings.base import SettingsPage, box, button, row

REPO_URL = f"https://github.com/{updater.REPO}"
LICENSES = (("PySide6 (Qt for Python)", "LGPL v3"), ("onnxruntime", "MIT"), ("pyembroidery", "MIT"),
            ("Pillow", "HPND (type MIT)"), ("NumPy", "BSD 3 clauses"), ("Requests", "Apache 2.0"))


class Diagnostics(QWidget):
    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.open_btn = button("Ouvrir les journaux", self.open_logs)
        self.export_btn = button("Exporter un rapport…", self.export)
        self.status = style.secondary_label()
        style.name(self.status, "État du diagnostic")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(style.secondary_label("Le rapport (archive .zip) contient la version, la configuration et les "
                                            "journaux récents ; il ne contient ni motif ni mot de passe."))
        lay.addLayout(row(self.open_btn, self.export_btn))
        lay.addWidget(self.status)

    def open_logs(self) -> bool:
        ok = diagnostics.open_logs()
        self.status.setText("" if ok else "Impossible d'ouvrir le dossier des journaux.")
        return ok

    def export(self) -> bool:
        name = f"Diagnostic-BroderieCatalogue-{datetime.now():%Y%m%d-%H%M%S}.zip"
        dest, _f = QFileDialog.getSaveFileName(self, "Exporter un rapport de diagnostic", name, "Archive (*.zip)")
        if not dest:
            return False
        try:
            out = diagnostics.export_report(dest, self._ctx.settings.globals)
        except OSError as exc:
            self.status.setText(f"Échec de l'export : {exc}")
            return False
        self.status.setText(f"Rapport enregistré : {out.name}")
        return True


def build_advanced(ctx, gs, key, on_wizard) -> SettingsPage:
    def reset() -> None:
        gs.fake_switch.setChecked(False)

    page = SettingsPage("advanced", "Avancé", "wand", reset, "La connexion réelle enregistrée est conservée.")
    page.group("Simulation")
    page.add(box(gs.sections["Simulation"], key.sim_panel), "Simulation",
             "mode simulation fictif clé machine simulateur capacité latence débit panne signal", key="simulation")
    page.group("Journaux et diagnostic")
    page.diagnostics = Diagnostics(ctx)
    page.add(page.diagnostics, "Journaux et diagnostic", "journal log rapport erreur support exporter dossier")
    page.group("Assistant de première utilisation")
    page.replay_btn = button("Relancer l'assistant…", on_wizard, "Relancer l'assistant de première utilisation")
    page.add(box(style.secondary_label("Rejouez l'assistant pour revoir les composants, les dossiers, la clé et le "
                                       "Wi-Fi."), page.replay_btn), "Assistant", "relancer assistant première "
             "utilisation onboarding", key="wizard")
    return page.finish()


def build_about() -> SettingsPage:
    page = SettingsPage("about", "À propos", "info")
    page.group("Broderie Catalogue")
    name = QLabel("Broderie Catalogue")
    name.setProperty("role", "strong")
    ver = QLabel(f"Version {version.current_version()}")
    ver.setTextInteractionFlags(ver.textInteractionFlags().TextSelectableByMouse)
    style.name(ver, "Version de l'application")
    page.add(box(name, ver, style.secondary_label("Catalogue de motifs de broderie pour BERNINA B 570 QE. "
                                                  "Vos données restent sur cet ordinateur.")),
             "Version", f"nom version {version.current_version()} broderie catalogue")
    page.group("Liens")
    repo = button("Dépôt GitHub", lambda: QDesktopServices.openUrl(QUrl(REPO_URL)), "Ouvrir le dépôt GitHub")
    notes = button("Notes de version", lambda: QDesktopServices.openUrl(QUrl(REPO_URL + "/releases")),
                   "Ouvrir les notes de version")
    page.add(row(repo, notes), "Liens", "github dépôt code source notes de version releases")
    page.group("Licences des composants")
    lic = box(*[QLabel(f"{n} — {l}") for n, l in LICENSES])
    page.add(lic, "Licences", "licences composants pyside6 onnxruntime pyembroidery pillow numpy qt open source")
    return page.finish()
