"""Applique un jeu de jetons : QPalette, colorScheme Qt et feuille de style globale ciblée.

C'est le SEUL module qui produit du QSS (jamais de setStyleSheet sur un widget isolé).
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

import os
import re
import tempfile

from core.i18n import tr
from ui import style
from ui.theme import icons
from ui.theme.style_proxy import AppStyle
from ui.theme.tokens import RADIUS_L, RADIUS_M, RADIUS_S, Tokens, alpha, mix

FS_TITLE, FS_SECTION, FS_BODY, FS_SMALL = 16, 13, 13, 11       # points
_MIN_TARGET = MIN_TARGET = 26                                  # cible de clic minimale (px)

# Réglages › Interface : densité (espacements, hauteurs de ligne) et taille du texte (facteur sur tous les « pt »).
KEY_DENSITY, KEY_TEXT_SIZE = "ui_density", "ui_text_size"


def densities() -> tuple:
    return (("confortable", tr("Confortable")), ("compacte", tr("Compacte")))


def text_sizes() -> tuple:
    return (("petite", tr("Petite")), ("normale", tr("Normale")), ("grande", tr("Grande")))


TEXT_FACTORS = {"petite": 0.9, "normale": 1.0, "grande": 1.15}
_density, _text_size = "confortable", "normale"


def set_scale(density: str | None = None, text_size: str | None = None) -> None:
    """Mémorise densité et taille du texte (valeurs inconnues : défauts) ; appliqué au prochain `apply_theme`."""
    global _density, _text_size
    _density = density if density in dict(densities()) else "confortable"
    _text_size = text_size if text_size in TEXT_FACTORS else "normale"


def load_scale(settings) -> None:
    set_scale(settings.get(KEY_DENSITY), settings.get(KEY_TEXT_SIZE))


def _scale_pt(qss: str, factor: float) -> str:
    return re.sub(r"(\d+(?:\.\d+)?)pt", lambda m: f"{round(float(m.group(1)) * factor * 2) / 2:g}pt", qss)   # demi-points


def build_palette(t: Tokens) -> QPalette:
    p = QPalette()
    c = QColor
    roles = {
        QPalette.ColorRole.Window: t.left_b, QPalette.ColorRole.WindowText: t.text,
        QPalette.ColorRole.Base: t.field, QPalette.ColorRole.AlternateBase: t.hover,
        QPalette.ColorRole.Text: t.text, QPalette.ColorRole.Button: t.bar_b,
        QPalette.ColorRole.ButtonText: t.text, QPalette.ColorRole.BrightText: t.danger,
        QPalette.ColorRole.Highlight: t.selection, QPalette.ColorRole.HighlightedText: t.selection_text,
        QPalette.ColorRole.PlaceholderText: t.text2, QPalette.ColorRole.ToolTipBase: t.right_b,
        QPalette.ColorRole.ToolTipText: t.text2, QPalette.ColorRole.Link: t.accent,
        QPalette.ColorRole.Mid: t.control_border, QPalette.ColorRole.Dark: t.border,
        QPalette.ColorRole.Light: t.hover, QPalette.ColorRole.Midlight: t.hover,
        QPalette.ColorRole.Shadow: t.border,
    }
    for role, value in roles.items():
        p.setColor(QPalette.ColorGroup.All, role, c(value))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role, c(t.disabled))
    p.setColor(QPalette.ColorGroup.Inactive, QPalette.ColorRole.Highlight, c(t.selection_inactive))
    p.setColor(QPalette.ColorGroup.Inactive, QPalette.ColorRole.HighlightedText, c(t.text))
    return p


def check_icon_url(t: Tokens) -> str:
    """PNG de la coche (couleur du texte de sélection) écrit dans le dossier temporaire, pour le QSS."""
    d = os.path.join(tempfile.gettempdir(), "broderie_catalogue_theme")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"check-{t.name}-{t.selection_text.lstrip('#')}.png")
    if not os.path.isfile(path):
        icons.pixmap("check", t.selection_text, 14, 2.0).save(path, "PNG")
    return path.replace(os.sep, "/")


def arrow_icon_url(t: Tokens) -> str:
    d = os.path.join(tempfile.gettempdir(), "broderie_catalogue_theme")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"arrow-{t.name}-{t.text.lstrip('#')}.png")
    if not os.path.isfile(path):
        icons.pixmap("chevron-down", t.text, 12, 2.0).save(path, "PNG")
    return path.replace(os.sep, "/")


def build_qss(t: Tokens) -> str:
    check = check_icon_url(t)
    arrow = arrow_icon_url(t)
    MIN_TARGET = _MIN_TARGET - (4 if _density == "compacte" else 0)      # noqa: N806 - densité compacte
    primary_hover = mix(t.selection, t.selection_text, 0.12).name()     # « brightness 110 % » du primaire
    accent30 = alpha(t.accent, 0.3).name(QColor.NameFormat.HexArgb)
    seg_on = t.hover_strong if t.dark else t.surface_raised             # segment actif (nuit : hover-strong)
    set_card = mix(t.right_b, t.text, 0.03).name()                      # carte de réglages : à peine contrastée
    set_danger = mix(set_card, t.danger_soft, 0.5).name()
    danger35 = alpha(t.danger, 0.35).name(QColor.NameFormat.HexArgb)
    block_head = mix(t.surface_raised, t.text, 0.04).name()            # bandeau d'en-tête d'un bloc de panneau
    qss = f"""
* {{ font-size: {FS_BODY}pt; }}
QToolTip {{ background: {t.right_b}; color: {t.text}; border: 1px solid {t.border}; padding: 4px 6px; }}
QMainWindow, QDialog, QWizard, QWizardPage {{ background: {t.left_b}; }}
QToolButton {{ color: {t.text}; background: transparent; border: 1px solid transparent; border-radius: {RADIUS_S}px;
    padding: 3px; }}
QToolButton:pressed, QToolButton:checked {{ background: {t.soft}; color: {t.accent}; }}
QToolButton:disabled {{ color: {t.disabled}; }}
QToolButton:focus {{ border: 1px solid {t.focus}; }}
QWidget[role="atelier-bar"] {{ background: {t.bar_a}; }}
QWidget#AtelierRail {{ background: {t.bar_a}; border-right: 1px solid {t.border}; }}
QToolButton::menu-indicator {{ image: none; }}
QToolButton[tile="true"] {{ font-size: {style.TILE_PT}pt; }}
QToolButton[role="section"] {{ border: 0; font-size: {FS_SMALL}pt; font-weight: 600; color: {t.text2};
    text-align: left; padding: 0 4px; }}
QToolButton[role="section"]:hover {{ color: {t.text}; background: transparent; }}
QToolButton[role="section"]:checked {{ background: transparent; color: {t.text2}; }}
QLabel[block="true"] {{ border-top: 1px solid {t.border}; }}
QFrame#Separator {{ background: {t.border}; border: 0; min-height: 1px; max-height: 1px; }}
QWidget#LeftPanel {{ background: {t.left_a}; border-right: 1px solid {t.border}; }}
QWidget#RightPanel {{ background: {t.right_a}; border-left: 1px solid {t.border}; }}
QWidget#CenterPanel {{ background: {t.left_b}; }}
QWidget#FilterBar {{ background: {t.left_b}; }}
QWidget#MachineCard {{ background: {t.surface_raised}; border: 1px solid {t.border}; border-radius: {RADIUS_M}px; }}
QWidget#MachineCard:hover {{ border-color: {t.border_strong}; }}
QWidget#AtelierPanels {{ background: {t.right_a}; }}
QScrollArea#AtelierInspector, QScrollArea#AtelierInspector > QWidget#qt_scrollarea_viewport,
    QWidget#AtelierInspectorHost {{ background: transparent; }}
QWidget[role="panel-block"] {{ background: {t.surface_raised}; border: 1px solid {t.border}; border-radius: {RADIUS_M}px; }}
QWidget[role="panel-block-head"] {{ background: {block_head}; border: 0; border-bottom: 1px solid {t.border};
    border-top-left-radius: {RADIUS_M - 1}px; border-top-right-radius: {RADIUS_M - 1}px; }}
QWidget[role="panel-block-head"][open="false"] {{ border-bottom: 0; border-bottom-left-radius: {RADIUS_M - 1}px;
    border-bottom-right-radius: {RADIUS_M - 1}px; }}
QPushButton[size="small"] {{ padding: 1px 10px; min-height: 20px; font-size: {FS_SMALL}pt; }}
QLabel#MachineTile {{ background: {t.soft}; border-radius: {RADIUS_M}px; }}
QWidget#MachineCard[drop="ok"] {{ background: {t.soft}; border: 2px solid {t.accent}; }}
QWidget#MachineCard[drop="error"] {{ background: {t.field}; border: 2px solid {t.danger}; }}
QFrame[role="dropzone"] {{ border: 2px dashed {t.border_strong}; border-radius: {RADIUS_L}px; }}
QFrame[role="dropzone"][drop="ok"] {{ background: {t.soft}; border: 2px solid {t.accent}; border-radius: {RADIUS_L}px; }}
QFrame[role="empty"] {{ background: transparent; border: 0; }}
QFrame[role="card"] {{ background: {t.surface_raised}; border: 1px solid {t.border}; border-radius: {RADIUS_L}px; }}
QFrame[role="card"]:hover {{ border-color: {t.border_strong}; }}
QFrame[role="card"][selected="true"] {{ background: {t.soft}; border: 1px solid {t.accent}; }}
QFrame[role="toast"] {{ background: {t.right_b}; border: 1px solid {t.border}; border-radius: {RADIUS_L}px; }}
/* Envoi vers la machine : cartes délimitées, bandeau de rapport, étapes. */
QFrame[role="panel"] {{ background: {t.surface_raised}; border: 1px solid {t.border}; border-radius: {RADIUS_L}px; }}
QFrame[role="panel"] QFrame[role="sep"] {{ background: {t.border}; border: 0; }}
QFrame[role="banner"] {{ background: {t.field}; border: 1px solid {t.border}; border-radius: {RADIUS_M}px; padding: 8px 12px;
    min-height: 40px; }}
QFrame[role="banner"][tone="ok"] {{ background: {t.success_soft}; border-color: {t.success}; }}
QFrame[role="banner"][tone="warn"] {{ border: 1px solid {t.warning}; }}
QFrame[role="banner"][tone="error"] {{ background: {t.danger_soft}; border: 1px solid {t.danger}; }}
QLabel[role="step"] {{ color: {t.text2}; font-size: {FS_SMALL}pt; }}
QLabel[role="step"][state="current"] {{ color: {t.accent}; font-weight: 600; }}
QLabel[role="step"][state="done"] {{ color: {t.text}; }}
QLabel[role="tone"][tone="ok"] {{ color: {t.success}; font-weight: 600; }}
QLabel[role="tone"][tone="warn"] {{ color: {t.warning}; font-weight: 600; }}
QLabel[role="tone"][tone="error"] {{ color: {t.danger}; font-weight: 600; }}
QLabel[role="tone"][tone="neutral"] {{ color: {t.text2}; font-weight: 600; }}
QLabel {{ color: {t.text}; background: transparent; }}
QLabel[role="pageTitle"] {{ font-size: 22pt; font-weight: 600; color: {t.text}; }}
QLabel[role="title"] {{ font-size: {FS_TITLE}pt; font-weight: 600; }}
QLabel[role="section"] {{ font-size: {FS_SECTION}pt; font-weight: 600; }}
QLabel[role="caption"] {{ font-size: {FS_SMALL}pt; font-weight: 600; color: {t.text2}; }}
QLabel[role="strong"] {{ font-weight: 600; }}
QLabel[role="error"] {{ color: {t.danger}; }}
QLabel[role="strongSmall"] {{ font-size: {FS_SMALL}pt; font-weight: 600; }}
QLabel[role="small"] {{ font-size: {FS_SMALL}pt; }}
QLabel[role="secondary"] {{ color: {t.text2}; font-size: {FS_SMALL}pt; }}
QLabel[role="warning"] {{ color: {t.warning}; font-size: {FS_SMALL}pt; }}
QLabel[role="danger"] {{ color: {t.danger}; }}
QLabel[role="success"] {{ color: {t.success}; }}
QLabel[role="accent"] {{ color: {t.accent}; }}
/* rayons conservés (11/9/13/10/14/16/12/8/7/4/3/2px) : moitié d'une hauteur fixe (pilules, cercles) ou micro-contrôles */
QLabel[role="badge"] {{ background: {t.soft}; color: {t.accent}; border-radius: 11px; padding: 0 8px; min-height: 22px;
    font-size: 11.5pt; font-weight: 500; }}
QLabel[role="count"] {{ background: {t.soft}; color: {t.accent}; border-radius: 9px; padding: 0 6px; min-width: 18px;
    min-height: 18px; font-size: {FS_SMALL}pt; font-weight: 600; }}
QLabel[role="format"] {{ background: {t.badge}; color: {t.badge_text}; border-radius: {RADIUS_S}px; padding: 1px 6px;
    font-size: {FS_SMALL}pt; font-weight: 600; }}
QLabel[role="formatExp"] {{ background: {t.soft}; color: {t.accent}; border-radius: {RADIUS_S}px; padding: 1px 6px;
    font-size: {FS_SMALL}pt; font-weight: 600; }}
QLabel[role="simbadge"] {{ background: {t.warning}; color: {t.left_b}; border-radius: 11px; padding: 0 8px;
    min-height: 22px; font-size: 11.5pt; font-weight: 500; }}
QLabel[role="realbadge"] {{ background: {t.success}; color: {t.left_b}; border-radius: 11px; padding: 0 8px;
    min-height: 22px; font-size: 11.5pt; font-weight: 500; }}
QLabel[role="mutedbadge"] {{ background: {t.badge}; color: {t.badge_text}; border-radius: 11px; padding: 0 8px;
    min-height: 22px; font-size: 11.5pt; font-weight: 500; }}
QLabel[role="tagbadge"] {{ background: {t.badge}; color: {t.badge_text}; border-radius: 11px; padding: 0 8px;
    min-height: 22px; font-size: 11.5pt; font-weight: 500; }}
QLabel[role="tagbadge"][tone="ok"] {{ background: {t.success_soft}; color: {t.success}; }}
QLabel[role="tagbadge"][tone="warn"] {{ background: {t.warning_soft}; color: {t.warning}; }}
QPushButton, QToolButton[role="control"] {{ background: {t.surface_raised}; color: {t.text};
    border: 1px solid {t.control_border}; border-radius: {RADIUS_M}px; padding: 3px 14px; min-height: {MIN_TARGET - 2}px; }}
QPushButton:hover, QToolButton[role="control"]:hover {{ background: {t.hover}; }}
QPushButton:pressed, QToolButton[role="control"]:pressed {{ background: {t.hover_strong}; }}
QPushButton:checked, QToolButton[role="control"]:checked {{ background: {t.selection};
    color: {t.selection_text}; border-color: {t.selection}; }}
QPushButton:disabled {{ background: {t.field}; color: {t.disabled}; }}
QPushButton:default, QPushButton[role="primary"] {{ background: {t.selection}; color: {t.selection_text};
    border-color: {t.selection}; }}
QPushButton:default:hover, QPushButton[role="primary"]:hover {{ background: {primary_hover}; border-color: {t.focus}; }}
QPushButton:default:pressed, QPushButton[role="primary"]:pressed {{ background: {t.selection}; }}
QPushButton:default:disabled, QPushButton[role="primary"]:disabled {{ background: {t.field}; color: {t.disabled};
    border-color: {t.border}; }}
QPushButton:focus {{ border: 2px solid {t.focus}; padding: 2px 13px; }}
QPushButton[split="main"] {{ border-top-right-radius: 0; border-bottom-right-radius: 0; }}
QPushButton[split="arrow"] {{ border-top-left-radius: 0; border-bottom-left-radius: 0; border-left: 1px solid {t.border};
    padding: 3px 0; }}
QPushButton[role="link"] {{ border: 0; background: transparent; color: {t.accent}; padding: 2px 4px; }}
QPushButton[role="link"]:hover {{ text-decoration: underline; }}
QPushButton[role="danger"] {{ background: transparent; color: {t.danger}; border: 1px solid {t.border_strong}; }}
QPushButton[role="danger"]:hover {{ border-color: {t.danger}; }}
QToolButton[role="framed"] {{ background: {t.surface_raised}; border: 1px solid {t.border_strong}; border-radius: {RADIUS_M}px;
    padding: 0; }}
QToolButton[role="framed"]:hover {{ background: {t.hover}; border-color: {t.control_border}; }}
QToolButton[role="framed"]:focus {{ border: 2px solid {t.focus}; }}
QToolButton[role="framed"]:checked {{ background: {t.soft}; border-color: {t.accent}; color: {t.accent}; }}
QToolButton[role="framed"][seg] {{ background: {t.field}; border-color: {t.border}; color: {t.text2}; }}
QToolButton[role="framed"][seg]:hover {{ background: {t.hover}; }}
QToolButton[role="framed"][seg]:checked {{ background: {seg_on}; border-color: {t.border_strong};
    color: {t.text}; }}
QToolButton[role="framed"][seg="left"] {{ border-top-right-radius: 0; border-bottom-right-radius: 0; }}
QToolButton[role="framed"][seg="right"] {{ border-top-left-radius: 0; border-bottom-left-radius: 0; }}
QToolButton[role="framed"][seg="mid"] {{ border-radius: 0; }}
QToolButton[role="drawertab"] {{ background: {t.right_b}; border: 0; border-top: 1px solid {t.border};
    border-top-left-radius: 16px; border-top-right-radius: 16px;
    border-bottom-left-radius: 0; border-bottom-right-radius: 0; padding: 0 24px; color: {t.text}; font-weight: 600; }}
QLabel[role="tabTitle"] {{ color: {t.text}; font-size: 14pt; font-weight: 600; }}
QLabel[role="drawerTitle"] {{ font-size: 18pt; font-weight: 600; }}
QLabel[role="emptyText"] {{ color: {t.text2}; font-size: 13pt; }}
QFrame[role="viewswitch"] {{ background: {t.field}; border: 1px solid {t.border}; border-radius: {RADIUS_M}px; padding: 2px; }}
QToolButton[role="viewbtn"] {{ background: transparent; border: 1px solid transparent; border-radius: {RADIUS_M}px; padding: 0;
    color: {t.text2}; }}
QToolButton[role="viewbtn"]:hover {{ background: {t.hover}; }}
QToolButton[role="viewbtn"]:focus {{ border-color: {t.focus}; }}
QToolButton[role="viewbtn"]:checked {{ background: {seg_on}; border-color: {t.border_strong}; color: {t.text}; }}
QToolButton[role="viewbtn"][seglabel="true"] {{ padding: 0 6px; }}
QFrame[role="viewswitch"]:focus {{ border-color: {t.focus}; }}
QToolButton[role="headpick"], QComboBox[role="headpick"] {{ background: {t.field}; color: {t.text}; border: 1px solid {t.border};
    border-radius: {RADIUS_M}px; padding: 0 8px; min-height: 30px; max-height: 30px; }}
QToolButton[role="headpick"]:hover, QComboBox[role="headpick"]:hover {{ background: {t.hover}; border-color: {t.border}; }}
QToolButton[role="headpick"]:pressed {{ background: {t.hover_strong}; }}
QToolButton[role="headpick"]:disabled, QComboBox[role="headpick"]:disabled {{ color: {t.disabled}; }}
QToolButton[role="headpick"]::menu-indicator {{ image: none; width: 0; }}
QComboBox[role="headpick"]::drop-down {{ border: 0; width: 0; }}
QComboBox[role="headpick"]::down-arrow {{ image: none; width: 0; height: 0; }}
QToolButton[role="huechip"] {{ background: transparent; border: 1px solid {t.border}; border-radius: 14px;
    padding: 0 10px 0 6px; color: {t.text}; }}
QToolButton[role="huechip"]:hover {{ background: {t.hover}; border-color: {t.control_border}; }}
QFrame[role="nucard"] {{ background: {t.surface_raised}; border: 1px solid {t.border}; border-radius: {RADIUS_L}px; }}
QFrame[role="rule"] {{ background: {t.border}; border: 0; }}
QFrame[role="nuchip"] {{ background: {t.field}; border: 0; border-radius: {RADIUS_M}px; }}
QListView#NuancierList {{ background: transparent; border: 0; outline: 0; }}
QListView#NuancierGrid {{ background: transparent; border: 0; outline: 0; }}
QSplitter#NuancierSplit::handle {{ background: transparent; }}
QToolButton[role="chipx"] {{ border: 0; padding: 0 4px; font-weight: 700; }}
QToolButton[role="chipx"]:hover {{ color: {t.danger}; background: transparent; }}
QFrame[role="chip"] {{ background: {t.soft}; border: 1px solid {accent30}; border-radius: 13px; min-height: 26px; }}
QFrame[role="chip"] QLabel {{ color: {t.accent}; }}
QFrame[role="chip"][compact="true"] {{ border-radius: 10px; min-height: 20px; }}
QToolButton[role="suggest"] {{ background: transparent; border: 1px dashed {t.control_border}; border-radius: 11px;
    padding: 1px 9px; color: {t.text}; }}
QToolButton[role="suggest"]:hover {{ background: {t.hover}; border-color: {t.accent}; }}
QLabel[role="preview"] {{ background: {t.paper}; border-radius: {RADIUS_M}px; }}   /* papier clair : traits lisibles en nuit */
QFrame[role="chip"][auto="true"] {{ background: transparent; border: 1px dashed {t.accent}; }}
QToolButton[role="chipok"] {{ border: 0; padding: 0 4px; font-weight: 700; }}
QToolButton[role="chipok"]:hover {{ color: {t.success}; background: transparent; }}
QFrame[role="chip"][auto="true"][hot="false"] QToolButton {{ color: transparent; }}
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{ background: {t.input_bg};
    color: {t.text}; border: 1px solid {t.control_border}; border-radius: {RADIUS_M}px; padding: 3px 8px;
    min-height: {MIN_TARGET - 2}px; selection-background-color: {t.selection};
    selection-color: {t.selection_text}; }}
QLineEdit:hover, QComboBox:hover {{ background: {t.input_bg}; border-color: {t.text2}; }}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border: 2px solid {t.focus}; padding: 2px 7px; background: {t.input_bg}; }}
QLineEdit[invalid="true"], QLineEdit[invalid="true"]:focus {{ border: 1px solid {t.danger}; }}
QLineEdit[role="search"] {{ border-radius: {RADIUS_M}px; padding: 3px 8px; }}
QLineEdit:disabled, QComboBox:disabled {{ color: {t.disabled}; }}
QComboBox::drop-down {{ border: 0; width: 20px; }}
QComboBox::down-arrow {{ image: url({arrow}); width: 11px; height: 11px; }}
QFrame#QuickAdd {{ background: {t.input_bg}; border: 1px solid {t.control_border}; border-radius: {RADIUS_M}px; }}
QFrame#QuickAdd[focused="true"] {{ border: 1px solid {t.focus}; }}
QFrame#QuickAdd[state="ok"] {{ border: 1px solid {t.success}; background: {t.success_soft}; }}
QFrame#QuickAdd[state="error"] {{ border: 1px solid {t.danger}; }}
QFrame#QuickAdd QComboBox, QFrame#QuickAdd QComboBox:hover, QFrame#QuickAdd QComboBox:focus {{
    background: transparent; border: 0; border-radius: 0; min-height: 0; padding: 0 4px 0 8px; }}
QFrame#QuickAdd QLineEdit, QFrame#QuickAdd QLineEdit:hover, QFrame#QuickAdd QLineEdit:focus {{
    background: transparent; border: 0; border-radius: 0; min-height: 0; padding: 0 2px; }}
QFrame#QuickAdd QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: {RADIUS_S}px; }}
QFrame#QuickAdd QToolButton:enabled {{ background: {t.selection}; }}
QFrame#QuickAdd QToolButton:enabled:hover {{ border: 1px solid {t.selection_text}; }}
QFrame#QuickAdd QToolButton:enabled:pressed {{ background: {t.accent}; border: 1px solid {t.selection_text}; }}
QFrame#QuickAdd QToolButton:enabled:focus {{ border: 1px solid {t.focus}; }}
QFrame#QuickAdd QToolButton:disabled {{ background: transparent; }}
QFrame#QuickAdd QToolButton[done="true"], QFrame#QuickAdd QToolButton[done="true"]:disabled {{
    background: {t.success_soft}; border: 1px solid transparent; }}
QFrame#QuickAdd QFrame[role="sep"] {{ background: {t.border}; border: 0; }}
QLabel[role="quickmsg"] {{ background: {t.right_b}; color: {t.text2}; border: 1px solid {t.border};
    border-radius: {RADIUS_S}px; padding: 1px 8px; }}
QLabel[role="quickmsg"][error="true"] {{ color: {t.danger}; }}
QComboBox {{ combobox-popup: 0; }}
QComboBox QAbstractItemView {{ background: {t.right_b}; color: {t.text}; border: 1px solid {t.border};
    border-radius: {RADIUS_M}px; padding: 4px; outline: 0; selection-background-color: {t.soft};
    selection-color: {t.text}; }}
QComboBox QAbstractItemView::item {{ min-height: 26px; padding: 0 8px; border-radius: {RADIUS_S}px; }}
QComboBox QAbstractItemView::item:selected {{ background: {t.soft}; color: {t.text}; }}
QComboBoxPrivateContainer {{ background: transparent; border: 0; }}
QTreeWidget, QTreeView, QListWidget, QTableWidget {{ background: transparent; color: {t.text}; border: 0;
    outline: 0; alternate-background-color: transparent; show-decoration-selected: 1; }}
QTreeWidget::item {{ min-height: {MIN_TARGET - 2}px; padding-right: 2px; }}
QListWidget::item {{ min-height: {MIN_TARGET - 2}px; padding: 0 6px; border-radius: {RADIUS_S}px; }}
QTreeWidget::item:hover, QTreeWidget::branch:hover, QListWidget::item:hover {{ background: {t.hover}; }}
QTreeWidget::item:selected, QTreeWidget::branch:selected, QListWidget::item:selected {{ background: {t.soft};
    color: {t.text}; }}
/* arbres de panneau (ActiveBarTree) : survol/sélection/chevron peints par le widget, forme arrondie unique */
QTreeWidget[bar="true"]::item, QTreeWidget[bar="true"]::item:hover, QTreeWidget[bar="true"]::item:selected,
QTreeWidget[bar="true"]::branch, QTreeWidget[bar="true"]::branch:hover, QTreeWidget[bar="true"]::branch:selected {{
    background: transparent; image: none; }}
QTreeWidget[bar="true"]::item {{ padding: 0 20px 0 8px; color: {t.text2}; }}      /* 8 : icône à l'intérieur de la pilule ; 20 : compteur peint en pilule (ROW_PAD) */
QTreeWidget[bar="true"]::item:hover {{ color: {t.text}; }}
QTreeWidget[bar="true"]::item:selected {{ color: {t.accent}; font-weight: 500; }}
QTableWidget {{ gridline-color: transparent; border: 0; }}
QTableWidget::item:selected {{ background: {t.soft}; color: {t.text}; }}
QHeaderView::section {{ background: transparent; color: {t.text2}; border: 0; border-bottom: 1px solid {t.border};
    padding: 3px 6px; font-size: {FS_SMALL}pt; }}
QCheckBox, QRadioButton {{ color: {t.text}; spacing: 8px; }}
QCheckBox::indicator, QListView::indicator {{ width: 15px; height: 15px; border: 1px solid {t.control_border}; border-radius: 4px;
    background: {t.input_bg}; }}
QCheckBox::indicator:focus, QListView::indicator:focus {{ border: 2px solid {t.focus}; }}
QCheckBox::indicator:checked, QListView::indicator:checked {{ background: {t.selection}; border-color: {t.selection}; image: url({check}); }}
QRadioButton::indicator {{ width: 13px; height: 13px; border: 1px solid {t.control_border}; border-radius: 7px;
    background: {t.input_bg}; }}
QRadioButton::indicator:checked {{ border: 4px solid {t.selection}; width: 7px; height: 7px;
    background: {t.selection_text}; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 0;
    border: 0; }}
QTabWidget::pane {{ border: 0; border-top: 1px solid {t.border}; }}
QTabWidget QTabBar::tab {{ background: transparent; color: {t.text2}; border: 0; padding: 6px 12px;
    border-bottom: 2px solid transparent; }}
QTabWidget QTabBar::tab:hover {{ color: {t.text}; }}
QTabBar#AtelierTabs::tab {{ background: transparent; color: {t.text2}; border: 0; border-bottom: 2px solid transparent;
    padding: 5px 10px; margin-right: 2px; }}
QTabBar#AtelierTabs::tab:hover {{ background: {t.hover}; }}
QTabBar#AtelierTabs::tab:selected {{ background: {t.soft}; color: {t.text}; border-bottom: 2px solid {t.accent}; font-weight: 600; }}
QTabWidget QTabBar::tab:selected {{ color: {t.text}; border-bottom: 2px solid {t.selection}; }}
QGroupBox {{ border: 1px solid {t.border}; border-radius: {RADIUS_M}px; margin-top: 14px; padding: 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 8px; color: {t.text2}; }}
QMenuBar {{ background: {t.bar_a}; color: {t.text}; }}
QMenuBar::item:selected {{ background: {t.hover}; }}
QMenuBar#AtelierMenus {{ background: transparent; spacing: 6px; }}
QMenuBar#AtelierMenus::item {{ background: transparent; padding: 4px 6px; }}
QMenuBar#AtelierMenus::item:selected, QMenuBar#AtelierMenus::item:pressed {{ background: transparent; color: {t.accent}; }}
QMenu {{ background: {t.right_b}; color: {t.text}; border: 1px solid {t.border}; border-radius: {RADIUS_M}px; padding: 5px; }}
QMenu::item {{ padding: 5px 24px 5px 12px; border-radius: {RADIUS_S}px; }}
QMenu::item:selected {{ background: {t.selection}; color: {t.selection_text}; }}
QMenu::item:disabled {{ color: {t.disabled}; background: transparent; }}
QMenu::separator {{ height: 1px; background: {t.border}; margin: 4px 8px; }}
QMenu QLabel[role="menuSection"] {{ color: {t.text2}; font-size: {FS_SMALL}pt; font-weight: 600; background: transparent;
    border-top: 1px solid {t.border}; margin: 4px 8px 0 8px; padding: 6px 4px 2px 4px; }}
QMenu QLabel[role="menuSection"][first="true"] {{ border-top: 0; margin-top: 0; padding-top: 2px; }}
QStatusBar {{ background: {t.bar_a}; color: {t.text2}; border-top: 1px solid {t.border}; min-height: 28px;
    font-size: {FS_SMALL}pt; }}
QStatusBar QLabel {{ color: {t.text2}; font-size: {FS_SMALL}pt; }}
QStatusBar::item {{ border: 0; }}
QProgressBar {{ border: 0; border-radius: 3px; background: {t.field}; text-align: center; color: transparent;
    min-height: 6px; max-height: 6px; }}
QProgressBar::chunk {{ background: {t.selection}; border-radius: 3px; }}
QSplitter::handle {{ background: {t.border}; }}
QSplitter::handle:horizontal {{ width: 1px; }}
QSplitter::handle:vertical {{ height: 1px; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle {{ background: {t.border_strong}; border-radius: 3px; min-height: 28px; min-width: 28px;
    margin: 2px; }}
QScrollBar::handle:hover {{ background: {t.control_border}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollArea {{ border: 0; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QSlider::groove:horizontal {{ height: 4px; background: {t.control_border}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {t.text2}; border-radius: 2px; }}
QSlider:horizontal {{ min-height: 20px; }}
QSlider::handle:horizontal {{ background: {t.handle}; border: 2px solid {t.text2}; width: 12px;
    height: 12px; margin: -6px 0; border-radius: 8px; }}
QSlider::handle:horizontal:hover {{ border-color: {t.text2}; }}
QSlider::handle:horizontal:focus {{ border-color: {t.focus}; }}
QSlider:disabled::handle:horizontal {{ background: {t.field}; border-color: {t.border}; }}
QToolButton[role="zoomstep"] {{ border: 0; padding: 0; background: transparent; color: {t.text2};
    font-size: 14pt; font-weight: 300; }}
QToolButton[role="zoomstep"]:hover {{ color: {t.text}; background: transparent; }}
QToolButton[role="zoomstep"]:disabled {{ color: {t.disabled}; }}
QLabel#PreviewImage, QWidget#PreviewImage {{ background: {t.paper}; color: {t.paper_text}; border-radius: {RADIUS_M}px; }}
QFrame[role="popup"] {{ background: {t.right_b}; border: 1px solid {t.border_strong}; border-radius: {RADIUS_L}px; }}
QFrame[role="histmenu"] {{ background: {t.right_b}; border: 0; border-bottom-left-radius: {RADIUS_M}px; border-bottom-right-radius: {RADIUS_M}px; }}
QToolButton[role="histpick"] {{ background: transparent; border: 0; text-align: left; padding: 0 8px; color: {t.text2}; font-size: {FS_SMALL}pt; }}
QToolButton[role="histpick"][hot="true"] {{ color: {t.text}; }}
QToolButton[role="histx"] {{ background: transparent; border: 0; padding: 0 6px; color: {t.disabled}; font-size: {FS_SMALL}pt; }}
QToolButton[role="histx"][hot="true"] {{ color: {t.text2}; }}
QToolButton[role="histx"]:hover {{ color: {t.text}; }}
QFrame[role="popsep"] {{ background: {t.border}; border: 0; min-height: 1px; max-height: 1px; }}
QFrame[role="librow"] {{ background: transparent; border: 0; border-radius: {RADIUS_M}px; }}
QFrame[role="librow"][current="true"] {{ background: {t.hover}; }}
QToolButton[role="popaction"] {{ text-align: left; padding: 6px 10px; border-radius: {RADIUS_M}px; }}
QToolButton[role="popaction"]:hover, QToolButton[role="popaction"]:focus {{ background: {t.hover}; }}
QFrame#ConvertBanner {{ background: {t.soft}; border: 0; border-bottom: 1px solid {t.border}; }}
QFrame#ConvertBanner[variant="search"] {{ background: {mix(t.soft, t.accent, 0.16).name()}; }}
QLabel[role="coverpill"] {{ border-radius: 9px; padding: 2px 8px; }}
QLabel[role="coverpill"][level="good"] {{ color: {t.success}; background: {t.success_soft}; }}
QLabel[role="coverpill"][level="mid"] {{ color: {t.warning}; background: {t.warning_soft}; }}
QLabel[role="coverpill"][level="bad"] {{ color: {t.danger}; background: {t.danger_soft}; }}
QListView#GridView {{ background: {t.left_b}; border: 0; }}
QListView#GridView[explore="true"] {{ background: {t.explore_bg}; }}
QFrame[role="searchsep"] {{ background: {t.border}; border: 0; }}
QToolButton[role="searchmode"] {{ background: transparent; border: 0; border-radius: {RADIUS_S}px; padding: 2px 4px; color: {t.text}; }}
QToolButton[role="searchmode"]:hover {{ background: {t.hover}; }}
QToolButton[role="searchmode"]::menu-indicator {{ image: none; width: 0; }}
QLabel#ExploreImg {{ background: {t.paper}; border-radius: {RADIUS_M}px; }}
QFrame#ExploreOverlay {{ background: {t.right_b}; border: 1px solid {t.border}; border-radius: {RADIUS_M}px; }}
QFrame#ExploreOverlay QToolButton {{ background: transparent; border: 0; border-radius: {RADIUS_S}px; padding: 3px; }}
QFrame#ExploreOverlay QToolButton:hover {{ background: {t.hover}; }}
QListView#FavoritesView {{ background: transparent; border: 0; outline: 0; }}
/* --- classement / tags (agent A) --- */
QFrame#TagPopupPanel {{ background: {t.right_b}; border: 1px solid {t.control_border}; border-radius: {RADIUS_M}px; }}
QListWidget#TagPopupList {{ background: {t.right_b}; color: {t.text}; border: 0; outline: 0; }}
QListWidget#TagPopupList::item {{ min-height: 24px; padding: 0 8px; border-radius: {RADIUS_S}px; color: {t.text}; }}
QListWidget#TagPopupList::item:hover {{ background: {t.hover}; }}
QListWidget#TagPopupList::item:selected {{ background: {t.selection}; color: {t.selection_text}; }}
QWidget#ClassifyPanel {{ background: transparent; }}
QFrame#ClassifyBar {{ background: {t.right_b}; border: 0; border-top: 1px solid {t.border}; }}
QPushButton#ClassifyAction {{ min-height: 30px; font-weight: 600; }}
QFrame[role="pchip"] {{ background: transparent; border: 1px dashed {t.accent}; border-radius: 13px; min-height: 26px; }}
QFrame[role="pchip"]:hover {{ background: {t.hover}; }}
QFrame[role="pchip"][state="ok"] {{ background: {t.soft}; border: 1px solid {accent30}; }}
QFrame[role="pchip"][state="ok"]:hover {{ background: {t.soft}; }}
QLabel[role="pchiptext"] {{ background: transparent; }}
QLabel[role="pchiptext"][state="ok"] {{ color: {t.accent}; font-weight: 600; }}
QToolButton[role="overlay"] {{ background: {alpha(t.right_b, 0.85).name(QColor.NameFormat.HexArgb)}; border-radius: {RADIUS_S}px; }}
QToolButton[role="overlay"]:hover {{ background: {t.hover}; }}
QLabel[role="steptext"] {{ color: {t.text}; }}
QLabel[role="steptext"][state="todo"] {{ color: {t.disabled}; }}
QLabel[role="steptext"][state="current"] {{ font-weight: 700; }}
QLabel[role="classifydone"] {{ color: {t.text2}; font-size: 14pt; }}
/* --- Réglages --- */
QListWidget#SettingsSections {{ background: transparent; border: 0; outline: 0; }}
QListWidget#SettingsSections::item {{ min-height: {MIN_TARGET + 6}px; padding: 0 8px; border-radius: {RADIUS_M}px; }}
QListWidget#SettingsSections::item:selected {{ background: {t.soft}; color: {t.accent}; }}
QListWidget#SettingsSections::item:disabled {{ min-height: 20px; padding: 10px 8px 2px 8px; color: {t.text2};
    background: transparent; }}
QFrame[role="settingsgroup"] {{ background: {set_card}; border: 1px solid {t.border}; border-radius: {RADIUS_M}px; }}
QFrame[role="settingsgroup"][tone="danger"] {{ background: {set_danger}; border-color: {danger35}; }}
QFrame[role="settingsgroup"] > QLabel[role="section"] {{ border: 0; border-left: 3px solid {t.accent}; padding-left: 8px; }}
QFrame[role="settingsgroup"][tone="danger"] > QLabel[role="section"] {{ color: {t.danger}; border-left-color: {t.danger}; }}
QFrame[role="setting"][hit="true"] {{ background: {t.soft}; border: 1px solid {t.accent}; border-radius: {RADIUS_M}px; }}
QLabel[role="shortcutkey"] {{ background: {t.field}; border: 1px solid {t.border}; border-radius: {RADIUS_S}px;
    padding: 1px 8px; font-weight: 600; }}
/* --- Popins (dialogues intégrés à la fenêtre, voir ui/popin.py) --- */
QDialog[popin="true"] {{ background: {t.right_b}; border: 1px solid {t.border_strong}; border-radius: {RADIUS_L}px; }}
QMessageBox[popin="true"] QLabel#qt_msgbox_label {{ font-size: {FS_BODY + 2}pt; font-weight: 600; color: {t.text}; }}
QMessageBox[popin="true"] QLabel#qt_msgbox_informativelabel {{ font-size: {FS_BODY}pt; color: {t.text2}; }}
QMessageBox[popin="true"] QPushButton {{ min-height: 32px; }}
QToolButton[role="popinclose"] {{ border: 0; border-radius: 12px; padding: 0; color: {t.text2};
    font-size: {FS_TITLE}pt; }}
QToolButton[role="popinclose"]:hover {{ background: {t.hover}; color: {t.text}; }}
QToolButton[role="popinclose"]:focus {{ border: 1px solid {t.focus}; }}
"""
    if _text_size != "normale":
        qss = _scale_pt(qss, TEXT_FACTORS[_text_size])
    return qss


def apply_theme(app: QApplication, t: Tokens, follow_system: bool = False) -> None:
    """Palette, schéma de couleurs Qt (barres de titre, contrôles natifs) puis QSS global.

    `follow_system` : le schéma n'est pas forcé, pour que macOS continue d'annoncer ses changements.
    """
    app.setStyle(AppStyle())           # Fusion + listes déroulantes qui s'ouvrent vers le bas
    hints = app.styleHints()
    # Qt 6.8+ seulement ; avant (PySide6 6.7, macOS 11) palette et QSS suffisent, barres de titre au système.
    if hasattr(hints, "setColorScheme"):
        if follow_system:
            hints.unsetColorScheme()
        else:
            hints.setColorScheme(Qt.ColorScheme.Dark if t.dark else Qt.ColorScheme.Light)
    app.setPalette(build_palette(t))
    app.setProperty("focusColor", t.focus)          # lu par les delegates sans accès aux jetons (popup de mots-clés)
    app.setStyleSheet(build_qss(t))
