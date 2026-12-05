"""Boîtes de dialogue courantes (remplaçables en test par monkeypatch)."""
from __future__ import annotations

from PySide6.QtWidgets import QColorDialog, QInputDialog, QLineEdit, QMessageBox, QWidget

from ui.style import nbsp


def ask_text(parent: QWidget | None, title: str, label: str, text: str = "") -> str | None:
    value, ok = QInputDialog.getText(parent, title, nbsp(label), QLineEdit.EchoMode.Normal, text)
    return value if ok else None


def confirm(parent: QWidget | None, title: str, text: str, detail: str = "",
            ok_text: str = "OK", cancel_text: str = "Annuler") -> bool:
    """Confirmation ; le bouton par défaut est TOUJOURS « Annuler »."""
    box = QMessageBox(QMessageBox.Icon.Warning, title, nbsp(text), QMessageBox.StandardButton.NoButton, parent)
    if detail:
        box.setInformativeText(nbsp(detail))
    ok = box.addButton(ok_text, QMessageBox.ButtonRole.AcceptRole)
    cancel = box.addButton(cancel_text, QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(cancel)
    box.setEscapeButton(cancel)
    box.exec()
    return box.clickedButton() is ok


def notify(parent: QWidget | None, title: str, text: str, detail: str = "") -> None:
    box = QMessageBox(QMessageBox.Icon.Information, title, nbsp(text), QMessageBox.StandardButton.Ok, parent)
    if detail:
        box.setInformativeText(nbsp(detail))
    box.exec()


def question(parent: QWidget | None, title: str, text: str, yes: str, no: str = "Annuler") -> bool:
    box = QMessageBox(QMessageBox.Icon.Question, title, nbsp(text), QMessageBox.StandardButton.NoButton, parent)
    y = box.addButton(yes, QMessageBox.ButtonRole.AcceptRole)
    n = box.addButton(no, QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(y)
    box.setEscapeButton(n)
    box.exec()
    return box.clickedButton() is y


def pick_color(parent: QWidget | None, current: str | None = None) -> str | None:
    from ui.theme.tokens import TAG_NEUTRAL, qcolor
    c = QColorDialog.getColor(qcolor(current or TAG_NEUTRAL), parent, "Couleur du tag")
    return c.name().upper() if c.isValid() else None


def pick_dir(parent: QWidget | None, title: str, start: str = "") -> str | None:
    """Choix d'un dossier ; `start` : dossier ouvert par défaut (vide : dernier emplacement du système)."""
    from PySide6.QtWidgets import QFileDialog
    d = QFileDialog.getExistingDirectory(parent, title, start)
    return d or None


def pick_image(parent: QWidget | None, title: str, start: str = "") -> str | None:
    from PySide6.QtWidgets import QFileDialog
    f, _ = QFileDialog.getOpenFileName(parent, title, start, "Images (*.png *.jpg *.jpeg)")
    return f or None


def pick_item(parent: QWidget | None, title: str, label: str, items: list[str]) -> int | None:
    """Choix dans une liste ; retourne l'indice, ou None si annulé."""
    from PySide6.QtWidgets import QInputDialog
    value, ok = QInputDialog.getItem(parent, title, label, items, 0, False)
    return items.index(value) if ok and value in items else None


def pick_save_file(parent: QWidget | None, title: str, default: str, filt: str, suffix: str = "pdf") -> str | None:
    from PySide6.QtWidgets import QFileDialog
    dlg = QFileDialog(parent, title, default, filt)
    dlg.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
    dlg.setDefaultSuffix(suffix)
    if dlg.exec() != QFileDialog.DialogCode.Accepted or not dlg.selectedFiles():
        return None
    return dlg.selectedFiles()[0]
