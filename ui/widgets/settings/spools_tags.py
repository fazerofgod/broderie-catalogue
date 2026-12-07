"""Réglages › Bobines et Tags."""
from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QLabel, QVBoxLayout, QWidget

from core import nuancier, vision
from core.i18n import tr
from ui import style
from ui.widgets.nuancier.drawer import KEY_TEXTURE, KEY_VIEW as KEY_NUANCIER_VIEW
from ui.widgets.settings.base import SettingsPage, row
from ui.widgets.spool_manager import KEY_VIEW as KEY_SPOOL_VIEW, VIEW_RECTS, VIEW_SQUARES
from ui.widgets.switch import Switch


class SpoolViews(QWidget):
    """Texture des fils, vue par défaut du gestionnaire de bobines et du nuancier."""

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        st = ctx.settings
        self.texture_switch = Switch(tr("Aperçu texturé des fils"))
        style.name(self.texture_switch, tr("Aperçu texturé des fils"))
        self.texture_switch.setChecked(bool(st.get(KEY_TEXTURE, True)))
        self.texture_switch.toggled.connect(lambda on: st.set(KEY_TEXTURE, bool(on)))
        self.spool_view = QComboBox()
        style.name(self.spool_view, tr("Vue par défaut du gestionnaire de bobines"))
        for k, text in ((VIEW_RECTS, tr("Rectangles (cartes)")), (VIEW_SQUARES, tr("Carrés"))):
            self.spool_view.addItem(text, k)
        self.spool_view.setCurrentIndex(max(0, self.spool_view.findData(st.get(KEY_SPOOL_VIEW, VIEW_RECTS))))
        self.spool_view.currentIndexChanged.connect(lambda _i: st.set(KEY_SPOOL_VIEW, self.spool_view.currentData()))
        self.nuancier_view = QComboBox()
        style.name(self.nuancier_view, tr("Vue par défaut des nuanciers"))
        for k, text in (("grid", tr("Grille")), ("list", tr("Liste"))):
            self.nuancier_view.addItem(text, k)
        self.nuancier_view.setCurrentIndex(max(0, self.nuancier_view.findData(st.get(KEY_NUANCIER_VIEW, "grid"))))
        self.nuancier_view.currentIndexChanged.connect(
            lambda _i: st.set(KEY_NUANCIER_VIEW, self.nuancier_view.currentData()))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.texture_switch)
        lay.addLayout(row(QLabel(tr("Gestionnaire de bobines")), self.spool_view))
        lay.addLayout(row(QLabel(tr("Nuanciers")), self.nuancier_view))

    def reset(self) -> None:
        self.texture_switch.setChecked(True)
        self.spool_view.setCurrentIndex(self.spool_view.findData(VIEW_RECTS))
        self.nuancier_view.setCurrentIndex(self.nuancier_view.findData("grid"))


def build_spools(ctx, gs) -> SettingsPage:
    def reset() -> None:
        gs.default_brand_box.setCurrentIndex(gs.default_brand_box.findData(nuancier.default_brand(None)))
        page.views.reset()

    page = SettingsPage("spools", tr("Bobines"), "spool", reset, tr("Votre stock de bobines n'est pas touché."))
    page.group(tr("Ajout rapide"))
    page.add(gs.sections["Bobines"], tr("Marque par défaut"), "marque bobine fil madeira ajout rapide nuancier")
    page.group(tr("Affichage"))
    page.views = SpoolViews(ctx)
    page.add(page.views, tr("Texture et vues"), "texture fils vue carrés rectangles grille liste nuancier gestionnaire")
    return page.finish()


def build_tags(ctx, gs) -> SettingsPage:
    def reset() -> None:
        gs.autotag_switch.setChecked(True)
        gs.sens_radios[vision.DEFAULT_SENSITIVITY].click()

    page = SettingsPage("tags", tr("Tags"), "tags", reset, tr("Vos tags (posés ou confirmés) ne sont pas touchés."))
    page.group(tr("Tags automatiques"))
    page.add(gs.sections["Tags automatiques"], tr("Tags automatiques"),
             "analyse sensibilité rescanner effacer non confirmés à valider proposition ia", key="auto")
    return page.finish()
