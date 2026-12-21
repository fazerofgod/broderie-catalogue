"""Boîtes de dialogue courantes (remplaçables en test par monkeypatch)."""
from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QColorDialog, QComboBox, QInputDialog, QLineEdit, QMessageBox, QWidget

from core.i18n import tr
from ui import popin
from ui.style import nbsp


def _widen(dlg: QInputDialog, kind) -> None:
    """QInputDialog fige sa taille sur son contenu : on élargit le champ pour une popin lisible."""
    w = dlg.findChild(kind)
    if w is not None:
        w.setMinimumWidth(340)


def ask_text(parent: QWidget | None, title: str, label: str, text: str = "") -> str | None:
    dlg = QInputDialog(parent)
    dlg.setWindowTitle(title)
    dlg.setLabelText(nbsp(label))
    dlg.setTextValue(text)
    _widen(dlg, QLineEdit)
    popin.embed(dlg)
    ok = dlg.exec() == QInputDialog.DialogCode.Accepted
    value = dlg.textValue()
    dlg.deleteLater()                  # sinon la popin (et sa couche) resterait enfant de la fenêtre
    return value if ok else None


def _accepted(box: QMessageBox) -> bool:
    """Bouton cliqué identifié par son rôle, jamais par `is` : un filtre d'événements global (micro_fx) peut
    faire créer par PySide un second objet Python pour le même bouton, et `is` renvoie alors toujours faux."""
    b = box.clickedButton()
    return b is not None and box.buttonRole(b) == QMessageBox.ButtonRole.AcceptRole


def _by_role(box: QMessageBox, role: QMessageBox.ButtonRole):
    """Bouton relu par son rôle APRÈS tous les addButton : la référence rendue par addButton peut être invalidée
    par l'ajout suivant (objet Python créé par micro_fx pendant la construction) → « C++ object already deleted »."""
    return next(b for b in box.buttons() if box.buttonRole(b) == role)


def confirm(parent: QWidget | None, title: str, text: str, detail: str = "",
            ok_text: str = "OK", cancel_text: str | None = None) -> bool:
    """Confirmation ; le bouton par défaut est TOUJOURS « Annuler »."""
    cancel_text = cancel_text or tr("Annuler")
    box = QMessageBox(QMessageBox.Icon.Warning, title, nbsp(text), QMessageBox.StandardButton.NoButton, parent)
    if detail:
        box.setInformativeText(nbsp(detail))
    box.addButton(ok_text, QMessageBox.ButtonRole.AcceptRole)
    box.addButton(cancel_text, QMessageBox.ButtonRole.RejectRole)
    cancel = _by_role(box, QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(cancel)
    box.setEscapeButton(cancel)
    popin.embed(box)
    box.exec()
    accepted = _accepted(box)
    box.deleteLater()
    return accepted


def notify(parent: QWidget | None, title: str, text: str, detail: str = "") -> None:
    box = QMessageBox(QMessageBox.Icon.Information, title, nbsp(text), QMessageBox.StandardButton.Ok, parent)
    if detail:
        box.setInformativeText(nbsp(detail))
    popin.embed(box)
    box.exec()
    box.deleteLater()


def question(parent: QWidget | None, title: str, text: str, yes: str, no: str | None = None) -> bool:
    no = no or tr("Annuler")
    box = QMessageBox(QMessageBox.Icon.Question, title, nbsp(text), QMessageBox.StandardButton.NoButton, parent)
    box.addButton(yes, QMessageBox.ButtonRole.AcceptRole)
    box.addButton(no, QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(_by_role(box, QMessageBox.ButtonRole.AcceptRole))
    box.setEscapeButton(_by_role(box, QMessageBox.ButtonRole.RejectRole))
    popin.embed(box)
    box.exec()
    accepted = _accepted(box)
    box.deleteLater()
    return accepted


def ask_save(parent: QWidget | None, title: str, text: str, save: str, discard: str) -> str | None:
    """Trois issues : "save", "discard" ou None (Annuler, Échap, voile). Le bouton par défaut est « save »."""
    box = QMessageBox(QMessageBox.Icon.Question, title, nbsp(text), QMessageBox.StandardButton.NoButton, parent)
    box.addButton(save, QMessageBox.ButtonRole.AcceptRole)
    box.addButton(discard, QMessageBox.ButtonRole.DestructiveRole)
    box.addButton(tr("Annuler"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(_by_role(box, QMessageBox.ButtonRole.AcceptRole))
    box.setEscapeButton(_by_role(box, QMessageBox.ButtonRole.RejectRole))
    popin.embed(box)
    box.exec()
    b = box.clickedButton()
    role = box.buttonRole(b) if b is not None else None
    box.deleteLater()
    return {QMessageBox.ButtonRole.AcceptRole: "save", QMessageBox.ButtonRole.DestructiveRole: "discard"}.get(role)


def ask_remove(parent: QWidget | None, title: str, text: str, detail: str, keep: str, trash: str) -> str | None:
    """Trois issues : "keep" (retirer du catalogue, fichiers conservés), "trash" (corbeille, rôle destructif) ou None
    (Annuler, Échap, voile). Le bouton par défaut est TOUJOURS « Annuler »."""
    box = QMessageBox(QMessageBox.Icon.Warning, title, nbsp(text), QMessageBox.StandardButton.NoButton, parent)
    box.setInformativeText(nbsp(detail))
    box.addButton(keep, QMessageBox.ButtonRole.AcceptRole)
    box.addButton(trash, QMessageBox.ButtonRole.DestructiveRole)
    box.addButton(tr("Annuler"), QMessageBox.ButtonRole.RejectRole)
    cancel = _by_role(box, QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(cancel)
    box.setEscapeButton(cancel)
    popin.embed(box)
    box.exec()
    b = box.clickedButton()
    role = box.buttonRole(b) if b is not None else None
    box.deleteLater()
    return {QMessageBox.ButtonRole.AcceptRole: "keep", QMessageBox.ButtonRole.DestructiveRole: "trash"}.get(role)


def pick_color(parent: QWidget | None, current: str | None = None) -> str | None:
    from ui.theme.tokens import TAG_NEUTRAL, qcolor
    c = QColorDialog.getColor(qcolor(current or TAG_NEUTRAL), parent, tr("Couleur du tag"))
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


def pick_files(parent: QWidget | None, title: str, filt: str, start: str = "") -> list[str]:
    from PySide6.QtWidgets import QFileDialog
    files, _ = QFileDialog.getOpenFileNames(parent, title, start, filt)
    return list(files)


def pick_item(parent: QWidget | None, title: str, label: str, items: list[str]) -> int | None:
    """Choix dans une liste ; retourne l'indice, ou None si annulé."""
    dlg = QInputDialog(parent)
    dlg.setWindowTitle(title)
    dlg.setLabelText(label)
    dlg.setComboBoxItems(items)
    dlg.setComboBoxEditable(False)
    _widen(dlg, QComboBox)
    popin.embed(dlg)
    ok = dlg.exec() == QInputDialog.DialogCode.Accepted
    value = dlg.textValue()
    dlg.deleteLater()
    return items.index(value) if ok and value in items else None


def pick_save_file(parent: QWidget | None, title: str, default: str, filt: str, suffix: str = "pdf") -> str | None:
    from PySide6.QtWidgets import QFileDialog
    dlg = QFileDialog(parent, title, default, filt)
    dlg.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
    dlg.setDefaultSuffix(suffix)
    if dlg.exec() != QFileDialog.DialogCode.Accepted or not dlg.selectedFiles():
        return None
    return dlg.selectedFiles()[0]


def replace_modal(current: QWidget, open_next) -> bool:
    """Jamais deux popins superposées : ferme `current`, puis ouvre la suivante (après la fermeture).
    Rien ne se passe si `current` est en plein envoi (`_sending`)."""
    if getattr(current, "_sending", False):
        return False
    QTimer.singleShot(0, open_next)
    current.close()
    return True
