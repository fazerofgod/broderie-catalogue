"""Dialogue « Traductions et alias » d'un tag ou d'une famille : libellés FR / EN et autres noms reconnus."""
from __future__ import annotations

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QVBoxLayout

from core.i18n import tr
from core.repos import TagError
from core.textutil import term_key
from ui import popin
from ui import dialogs


class TermsDialog(QDialog):
    """`repo` : TagRepo ou TagFamilyRepo ; `obj` : le Tag / la TagFamily édité."""

    def __init__(self, parent, repo, obj) -> None:
        super().__init__(parent)
        self._repo, self._obj = repo, obj
        self.setWindowTitle(tr("Traductions et alias"))
        self.setMinimumWidth(420)
        self.fr = QLineEdit(obj.label_fr or "")
        self.en = QLineEdit(obj.label_en or "")
        self.aliases = QLineEdit(", ".join(repo.aliases(obj.id)))
        self.fr.setToolTip(tr("Nom affiché quand l'interface est en français"))
        self.en.setToolTip(tr("Nom affiché quand l'interface est en anglais"))
        self.aliases.setToolTip(tr("Autres noms reconnus par la recherche et la saisie, séparés par des virgules"))
        form = QFormLayout()
        form.addRow(tr("Français"), self.fr)
        form.addRow(tr("Anglais"), self.en)
        form.addRow(tr("Alias"), self.aliases)
        box = QDialogButtonBox()
        box.addButton(tr("Enregistrer"), QDialogButtonBox.ButtonRole.AcceptRole)
        box.addButton(tr("Annuler"), QDialogButtonBox.ButtonRole.RejectRole)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(tr("« {name} » : noms reconnus dans chaque langue", name=obj.name)))
        lay.addLayout(form)
        lay.addWidget(box)
        popin.embed(self)

    def save(self) -> bool:
        """Enregistre ; en cas de conflit, l'erreur est affichée et la boîte reste ouverte."""
        aliases = [a.strip() for a in self.aliases.text().split(",") if a.strip()]
        new = {term_key(self.fr.text()), term_key(self.en.text())}
        # un libellé remplacé reste un alias (il n'était pas dans le champ Alias à l'ouverture)
        aliases += [old for old in (self._obj.label_fr, self._obj.label_en) if old and term_key(old) not in new]
        try:
            self._repo.set_labels(self._obj.id, self.fr.text(), self.en.text())
            self._repo.set_aliases(self._obj.id, aliases)
        except TagError as exc:                        # TagExists et FamilyError en dérivent
            dialogs.notify(self, tr("Traductions et alias"), str(exc))
            return False
        self.accept()
        return True
