"""Réglages › Avancé et À propos."""
from __future__ import annotations

import contextlib
from datetime import datetime

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QLabel, QVBoxLayout, QWidget

from core import diagnostics, updater, version
from core.i18n import tr
from ui import style
from ui.theme.illustrations import BRANDING, pixmap
from ui.theme.tokens import JOUR
from ui.widgets.settings.base import SettingsPage, box, button, row

REPO_URL = f"https://github.com/{updater.REPO}"
LICENSES = (("PySide6 (Qt for Python)", "LGPL v3"), ("onnxruntime", "MIT"), ("pyembroidery", "MIT"),
            ("Pillow", "HPND (type MIT)"), ("NumPy", "BSD 3 clauses"), ("Requests", "Apache 2.0"))


class Diagnostics(QWidget):
    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.open_btn = button(tr("Ouvrir les journaux"), self.open_logs)
        self.export_btn = button(tr("Exporter un rapport…"), self.export)
        self.status = style.secondary_label()
        style.name(self.status, tr("État du diagnostic"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(style.secondary_label(tr("Le rapport (archive .zip) contient la version, la configuration et les "
                                                "journaux récents ; il ne contient ni motif ni mot de passe.")))
        lay.addLayout(row(self.open_btn, self.export_btn))
        lay.addWidget(self.status)

    def open_logs(self) -> bool:
        ok = diagnostics.open_logs()
        self.status.setText("" if ok else tr("Impossible d'ouvrir le dossier des journaux."))
        return ok

    def export(self) -> bool:
        name = f"Diagnostic-BroderieCatalogue-{datetime.now():%Y%m%d-%H%M%S}.zip"
        dest, _f = QFileDialog.getSaveFileName(self, tr("Exporter un rapport de diagnostic"), name, "Archive (*.zip)")
        if not dest:
            return False
        try:
            out = diagnostics.export_report(dest, self._ctx.settings.globals)
        except OSError as exc:
            self.status.setText(tr("Échec de l'export : {err}", err=exc))
            return False
        self.status.setText(tr("Rapport enregistré : {name}", name=out.name))
        return True


def build_advanced(ctx, gs, key, on_wizard) -> SettingsPage:
    def reset() -> None:
        gs.fake_switch.setChecked(False)

    page = SettingsPage("advanced", tr("Avancé"), "wand", reset, tr("La connexion réelle enregistrée est conservée."))
    page.group(tr("Simulation"))
    page.add(box(gs.sections["Simulation"], key.sim_panel), tr("Simulation"),
             "mode simulation fictif clé machine simulateur capacité latence débit panne signal", key="simulation")
    page.group(tr("Journaux et diagnostic"))
    page.diagnostics = Diagnostics(ctx)
    page.add(page.diagnostics, tr("Journaux et diagnostic"), "journal log rapport erreur support exporter dossier")
    page.group(tr("Assistant de première utilisation"))
    page.replay_btn = button(tr("Relancer l'assistant…"), on_wizard, tr("Relancer l'assistant de première utilisation"))
    page.add(box(style.secondary_label(tr("Rejouez l'assistant pour revoir les composants, les dossiers, la clé et le "
                                           "Wi-Fi.")), page.replay_btn), tr("Assistant"), "relancer assistant première "
             "utilisation onboarding", key="wizard")
    return page.finish()


def build_about(on_notes=None, theme=None) -> SettingsPage:
    page = SettingsPage("about", tr("À propos"), "info")
    page.group("Broderie Catalogue")
    logo = QLabel()
    logo.setAlignment(Qt.AlignmentFlag.AlignLeft)

    def recolor(*_a) -> None:
        logo.setPixmap(pixmap("logo-mark", 64, (theme.tokens if theme is not None else JOUR).accent, BRANDING))

    recolor()
    if theme is not None:
        theme.changed.connect(recolor)

        def unhook(*_a) -> None:                # le thème survit d'ordinaire au dialogue (sauf en fin de test)
            with contextlib.suppress(RuntimeError):
                theme.changed.disconnect(recolor)

        logo.destroyed.connect(unhook)
    style.name(logo, "Broderie Catalogue")
    name = QLabel("Broderie Catalogue")
    name.setProperty("role", "strong")
    ver = QLabel(tr("Version {v}", v=version.current_version()))
    ver.setTextInteractionFlags(ver.textInteractionFlags().TextSelectableByMouse)
    style.name(ver, tr("Version de l'application"))
    page.add(box(logo, name, ver, style.secondary_label(tr("Catalogue de motifs de broderie pour BERNINA B 570 QE. "
                                                      "Vos données restent sur cet ordinateur."))),
             tr("Version"), f"nom version {version.current_version()} broderie catalogue {tr('nom broderie catalogue')}")
    page.group(tr("Liens"))
    repo = button(tr("Dépôt GitHub"), lambda: QDesktopServices.openUrl(QUrl(REPO_URL)), tr("Ouvrir le dépôt GitHub"))
    page.notes_btn = button(tr("Notes de version"), on_notes, tr("Ouvrir les notes de version"))
    releases = button(tr("Versions publiées (GitHub)"), lambda: QDesktopServices.openUrl(QUrl(REPO_URL + "/releases")),
                      tr("Ouvrir les versions publiées sur GitHub"))
    page.add(row(repo, page.notes_btn, releases), tr("Liens"), "github dépôt code source notes de version releases")
    page.group(tr("Licences des composants"))
    lic = box(*[QLabel(f"{n} — {l}") for n, l in LICENSES])
    page.add(lic, tr("Licences"), "licences composants pyside6 onnxruntime pyembroidery pillow numpy qt open source")
    return page.finish()
