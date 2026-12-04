"""Applique un jeu de jetons : QPalette, colorScheme Qt et feuille de style globale ciblée.

C'est le SEUL module qui produit du QSS (jamais de setStyleSheet sur un widget isolé).
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

import os
import tempfile

from ui.theme import icons
from ui.theme.tokens import Tokens

FS_TITLE, FS_SECTION, FS_BODY, FS_SMALL = 16, 13, 13, 11       # points
MIN_TARGET = 26                                                # cible de clic minimale (px)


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
        QPalette.ColorRole.ToolTipText: t.text, QPalette.ColorRole.Link: t.accent,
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
    return f"""
* {{ font-size: {FS_BODY}pt; }}
QToolTip {{ background: {t.right_b}; color: {t.text}; border: 1px solid {t.border}; padding: 4px 6px; }}
QMainWindow, QDialog, QWizard, QWizardPage {{ background: {t.left_b}; }}
QToolBar#MainToolbar {{ background: {t.bar_a}; border: 0; border-bottom: 1px solid {t.border};
    spacing: 4px; padding: 4px 8px; }}
QToolButton {{ color: {t.text}; background: transparent; border: 1px solid transparent; border-radius: 6px;
    padding: 3px; }}
QToolButton:hover {{ background: {t.hover}; }}
QToolButton:pressed, QToolButton:checked {{ background: {t.soft}; color: {t.accent}; }}
QToolButton:disabled {{ color: {t.disabled}; }}
QToolButton:focus {{ border: 1px solid {t.focus}; }}
QToolButton::menu-indicator {{ image: none; }}
QToolButton[role="section"] {{ border: 0; font-size: {FS_SMALL}pt; font-weight: 600; color: {t.text2};
    text-align: left; padding: 3px 4px; }}
QToolButton[role="section"]:hover {{ color: {t.text}; background: transparent; }}
QToolButton[role="section"]:checked {{ background: transparent; color: {t.text2}; }}
QFrame#Separator {{ background: {t.border}; border: 0; min-height: 1px; max-height: 1px; }}
QWidget#LeftPanel {{ background: {t.left_a}; border-right: 1px solid {t.border}; }}
QWidget#RightPanel {{ background: {t.right_a}; border-left: 1px solid {t.border}; }}
QWidget#CenterPanel {{ background: {t.left_b}; }}
QWidget#FilterBar {{ background: {t.left_b}; }}
QWidget#MachineCard {{ background: transparent; border-radius: 8px; }}
QWidget#MachineCard:hover {{ background: {t.hover}; }}
QWidget#MachineCard[drop="ok"] {{ background: {t.soft}; border: 2px solid {t.accent}; }}
QWidget#MachineCard[drop="error"] {{ background: {t.field}; border: 2px solid {t.danger}; }}
QFrame[role="card"] {{ background: {t.field}; border: 0; border-radius: 8px; }}
QFrame[role="card"][selected="true"] {{ background: {t.soft}; border: 1px solid {t.accent}; }}
QFrame[role="toast"] {{ background: {t.right_b}; border: 1px solid {t.border}; border-radius: 10px; }}
QLabel {{ color: {t.text}; background: transparent; }}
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
QLabel[role="badge"] {{ background: {t.soft}; color: {t.accent}; border-radius: 8px; padding: 2px 8px;
    font-size: {FS_SMALL}pt; font-weight: 600; }}
QLabel[role="format"] {{ background: {t.badge}; color: {t.text2}; border-radius: 5px; padding: 1px 6px;
    font-size: {FS_SMALL}pt; font-weight: 600; }}
QLabel[role="formatExp"] {{ background: {t.soft}; color: {t.accent}; border-radius: 5px; padding: 1px 6px;
    font-size: {FS_SMALL}pt; font-weight: 600; }}
QLabel[role="simbadge"] {{ background: {t.warning}; color: {t.left_b}; border-radius: 6px; padding: 4px 14px;
    font-size: 15pt; font-weight: 700; }}
QLabel[role="realbadge"] {{ background: {t.success}; color: {t.left_b}; border-radius: 6px; padding: 3px 10px;
    font-weight: 600; }}
QPushButton, QToolButton[role="control"] {{ background: {t.field}; color: {t.text}; border: 1px solid {t.border};
    border-radius: 7px; padding: 3px 12px; min-height: {MIN_TARGET - 6}px; }}
QPushButton:hover, QToolButton[role="control"]:hover {{ background: {t.hover}; }}
QPushButton:pressed, QPushButton:checked, QToolButton[role="control"]:checked {{ background: {t.selection};
    color: {t.selection_text}; border-color: {t.selection}; }}
QPushButton:disabled {{ color: {t.disabled}; }}
QPushButton:default, QPushButton[role="primary"] {{ background: {t.selection}; color: {t.selection_text};
    border-color: {t.selection}; }}
QPushButton:default:hover, QPushButton[role="primary"]:hover {{ border-color: {t.focus}; }}
QPushButton:default:disabled, QPushButton[role="primary"]:disabled {{ background: {t.field}; color: {t.disabled};
    border-color: {t.border}; }}
QPushButton:focus {{ border: 1px solid {t.focus}; }}
QPushButton[split="main"] {{ border-top-right-radius: 0; border-bottom-right-radius: 0; }}
QPushButton[split="arrow"] {{ border-top-left-radius: 0; border-bottom-left-radius: 0; border-left: 1px solid {t.border};
    padding: 3px 0; }}
QPushButton[role="link"] {{ border: 0; background: transparent; color: {t.accent}; padding: 2px 4px; }}
QPushButton[role="link"]:hover {{ text-decoration: underline; }}
QToolButton[role="framed"] {{ background: {t.field}; border: 1px solid {t.border}; border-radius: 7px; padding: 0; }}
QToolButton[role="framed"]:hover {{ background: {t.hover}; border-color: {t.control_border}; }}
QToolButton[role="framed"]:focus {{ border: 1px solid {t.focus}; }}
QToolButton[role="chipx"] {{ border: 0; padding: 0 4px; font-weight: 700; }}
QToolButton[role="chipx"]:hover {{ color: {t.danger}; background: transparent; }}
QFrame[role="chip"] {{ background: {t.field}; border: 1px solid {t.border}; border-radius: 11px; }}
QFrame[role="chip"][auto="true"] {{ background: transparent; border: 1px dashed {t.accent}; }}
QToolButton[role="chipok"] {{ border: 0; padding: 0 4px; font-weight: 700; }}
QToolButton[role="chipok"]:hover {{ color: {t.success}; background: transparent; }}
QFrame[role="chip"][auto="true"][hot="false"] QToolButton {{ color: transparent; }}
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{ background: {t.field};
    color: {t.text}; border: 1px solid transparent; border-radius: 7px; padding: 3px 8px;
    min-height: {MIN_TARGET - 6}px; selection-background-color: {t.selection};
    selection-color: {t.selection_text}; }}
QLineEdit:hover, QComboBox:hover {{ background: {t.hover}; }}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border: 1px solid {t.focus}; background: {t.field}; }}
QLineEdit:disabled, QComboBox:disabled {{ color: {t.disabled}; }}
QComboBox::drop-down {{ border: 0; width: 20px; }}
QComboBox::down-arrow {{ image: url({arrow}); width: 11px; height: 11px; }}
QComboBox QAbstractItemView {{ background: {t.right_b}; color: {t.text}; border: 1px solid {t.border};
    padding: 4px; outline: 0; selection-background-color: {t.soft}; selection-color: {t.text}; }}
QTreeWidget, QTreeView, QListWidget, QTableWidget {{ background: transparent; color: {t.text}; border: 0;
    outline: 0; alternate-background-color: transparent; show-decoration-selected: 1; }}
QTreeWidget::item {{ min-height: {MIN_TARGET - 2}px; padding-right: 2px; }}
QListWidget::item {{ min-height: {MIN_TARGET - 2}px; padding: 0 6px; border-radius: 6px; }}
QTreeWidget::item:hover, QTreeWidget::branch:hover, QListWidget::item:hover {{ background: {t.hover}; }}
QTreeWidget::item:selected, QTreeWidget::branch:selected, QListWidget::item:selected {{ background: {t.soft};
    color: {t.text}; }}
QTreeWidget:focus, QListWidget:focus {{ border: 0; }}
QTreeWidget::item:focus, QListWidget::item:focus {{ border: 1px solid {t.focus}; }}
QTableWidget {{ gridline-color: transparent; border: 0; }}
QTableWidget::item:selected {{ background: {t.soft}; color: {t.text}; }}
QHeaderView::section {{ background: transparent; color: {t.text2}; border: 0; border-bottom: 1px solid {t.border};
    padding: 3px 6px; font-size: {FS_SMALL}pt; }}
QCheckBox, QRadioButton {{ color: {t.text}; spacing: 8px; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border: 1px solid {t.control_border}; border-radius: 4px;
    background: {t.field}; }}
QCheckBox::indicator:checked {{ background: {t.selection}; border-color: {t.selection}; image: url({check}); }}
QRadioButton::indicator {{ width: 13px; height: 13px; border: 1px solid {t.control_border}; border-radius: 7px;
    background: {t.field}; }}
QRadioButton::indicator:checked {{ border: 4px solid {t.selection}; width: 7px; height: 7px;
    background: {t.selection_text}; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 0;
    border: 0; }}
QTabWidget::pane {{ border: 0; border-top: 1px solid {t.border}; }}
QTabWidget QTabBar::tab {{ background: transparent; color: {t.text2}; border: 0; padding: 6px 12px;
    border-bottom: 2px solid transparent; }}
QTabWidget QTabBar::tab:hover {{ color: {t.text}; }}
QTabWidget QTabBar::tab:selected {{ color: {t.text}; border-bottom: 2px solid {t.selection}; }}
QGroupBox {{ border: 1px solid {t.border}; border-radius: 8px; margin-top: 14px; padding: 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 8px; color: {t.text2}; }}
QMenuBar {{ background: {t.bar_a}; color: {t.text}; }}
QMenuBar::item:selected {{ background: {t.hover}; }}
QMenu {{ background: {t.right_b}; color: {t.text}; border: 1px solid {t.border}; padding: 5px; }}
QMenu::item {{ padding: 5px 24px 5px 12px; border-radius: 5px; }}
QMenu::item:selected {{ background: {t.selection}; color: {t.selection_text}; }}
QMenu::item:disabled {{ color: {t.disabled}; background: transparent; }}
QMenu::separator {{ height: 1px; background: {t.border}; margin: 4px 8px; }}
QStatusBar {{ background: {t.bar_a}; color: {t.text2}; border-top: 1px solid {t.border}; }}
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
QScrollBar::handle {{ background: {t.control_border}; border-radius: 3px; min-height: 28px; min-width: 28px;
    margin: 2px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollArea {{ border: 0; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QSlider::groove:horizontal {{ height: 4px; background: {t.control_border}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {t.text2}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: #FFFFFF; border: 2px solid {t.text2}; width: 10px;
    height: 10px; margin: -7px 0; border-radius: 7px; }}
QSlider::handle:horizontal:hover {{ border-color: {t.text2}; }}
QSlider::handle:horizontal:focus {{ border-color: {t.focus}; }}
QSlider:disabled::handle:horizontal {{ background: {t.field}; border-color: {t.border}; }}
QToolButton[role="zoomstep"] {{ border: 0; padding: 0; background: transparent; color: {t.text2};
    font-size: 14pt; font-weight: 300; }}
QToolButton[role="zoomstep"]:hover {{ color: {t.text}; background: transparent; }}
QToolButton[role="zoomstep"]:disabled {{ color: {t.disabled}; }}
QLabel#PreviewImage, QWidget#PreviewImage {{ background: {t.paper}; color: {t.paper_text}; border-radius: 10px; }}
QFrame[role="popup"] {{ background: {t.right_b}; border: 1px solid {t.border}; border-radius: 12px; }}
QFrame[role="popsep"] {{ background: {t.border}; border: 0; min-height: 1px; max-height: 1px; }}
QFrame[role="librow"] {{ background: transparent; border: 0; border-radius: 8px; }}
QFrame[role="librow"][current="true"] {{ background: {t.hover}; }}
QToolButton[role="popaction"] {{ text-align: left; padding: 6px 10px; border-radius: 8px; }}
QToolButton[role="popaction"]:hover {{ background: {t.hover}; }}
QFrame#ConvertBanner {{ background: {t.soft}; border: 0; border-bottom: 1px solid {t.border}; }}
QListView#GridView {{ background: {t.left_b}; border: 0; }}
QListView#FavoritesView {{ background: transparent; border: 0; outline: 0; }}
"""


def apply_theme(app: QApplication, t: Tokens, follow_system: bool = False) -> None:
    """Palette, schéma de couleurs Qt (barres de titre, contrôles natifs) puis QSS global.

    `follow_system` : le schéma n'est pas forcé, pour que macOS continue d'annoncer ses changements.
    """
    app.setStyle("Fusion")
    hints = app.styleHints()
    # Qt 6.8+ seulement ; avant (PySide6 6.7, macOS 11) palette et QSS suffisent, barres de titre au système.
    if hasattr(hints, "setColorScheme"):
        if follow_system:
            hints.unsetColorScheme()
        else:
            hints.setColorScheme(Qt.ColorScheme.Dark if t.dark else Qt.ColorScheme.Light)
    app.setPalette(build_palette(t))
    app.setStyleSheet(build_qss(t))
