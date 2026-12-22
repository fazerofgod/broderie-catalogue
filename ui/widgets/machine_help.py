"""Aide « La machine refuse le fichier » : les causes connues, de la plus fréquente à la plus rare."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QDialog, QLabel, QVBoxLayout, QWidget

from core.i18n import tr
from ui import popin


def causes() -> list[tuple[str, str]]:
    """(symptôme, que faire) ; reprend ce que l'app contrôle à l'envoi (core/naming.py, core/contract.py)."""
    return [
        (tr("Le motif n'apparaît pas dans la liste"),
         tr("La machine garde parfois l'ancienne liste. Débranchez la clé, attendez 5 secondes, rebranchez-la. "
            "Vérifiez aussi que le fichier est un .EXP : les autres formats (PES, DST, JEF…) sont invisibles "
            "pour la machine. Clic droit sur le motif › « Convertir puis envoyer »."),),
        (tr("« Motif trop grand pour le cadre »"),
         tr("Le motif dépasse le cadre monté. Montez un cadre plus grand, ou réduisez le motif dans l'Atelier. "
            "Le panneau de détails du motif indique ses dimensions en mm."),),
        (tr("Le nom est coupé ou le fichier ne s'ouvre pas"),
         tr("La machine lit des noms courts : 8 caractères au plus, lettres sans accent, chiffres, - et _. "
            "L'app renomme automatiquement à l'envoi ; un fichier copié à la main doit suivre la même règle."),),
        (tr("Aucun fichier n'est lu sur la clé"),
         tr("La clé ou sa carte doit être formatée en FAT32 (pas exFAT ni NTFS). Sur Mac : Utilitaire de "
            "disque › Effacer › « MS-DOS (FAT) », schéma « Enregistrement de démarrage principal »."),),
        (tr("Les couleurs sont fausses"),
         tr("Le fichier .INF (palette des fils) doit être à côté du .EXP, avec le même nom. L'app l'envoie avec "
            "le motif ; une alerte « Palette .INF » sur la carte signale un .INF absent ou incomplet."),),
        (tr("« Fichier illisible » ou la machine se fige"),
         tr("Le fichier a pu être abîmé pendant la copie. Renvoyez-le depuis l'app : elle relit le fichier après "
            "l'écriture. Si l'erreur revient, ouvrez le motif dans l'Atelier et enregistrez-le à nouveau."),),
    ]


def html() -> str:
    items = "".join(f"<p><b>{s}</b><br>{fix}</p>" for s, fix in causes())
    return f"<p>{tr('Essayez dans l’ordre : la première cause est la plus fréquente.')}</p>{items}"


class MachineHelp(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("La machine refuse le fichier"))
        self.setMinimumWidth(520)
        QShortcut(QKeySequence.StandardKey.Close, self, self.close)
        self.text = QLabel(html())
        self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.TextFormat.RichText)
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        QVBoxLayout(self).addWidget(self.text)
        popin.embed(self)
