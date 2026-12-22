"""Dialogue « Envoyer vers la machine », en quatre étapes : cadre et couleurs, fichiers, envoi, « Sur la machine ».

La planification, les noms et l'envoi viennent de core.transfer ; le rapport lisible de core.send_report.
Les appels à la clé passent par ctx.runner / ctx.sender (fils de travail) : jamais sur le fil de l'interface.
"""
from __future__ import annotations

import os
import re
from urllib.parse import urlsplit

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout,
                               QHeaderView, QLabel, QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy,
                               QStackedWidget, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from core.i18n import tr
from core import contract as c
from core import embroidery, hoops, key_files, naming, send_report, spools
from core import transfer as t
from core.repos.spool_map import SpoolMapRepo
from core.i18n import language, tr, trn
from ui import popin
from ui import anim, style
from ui import link as lk
from ui.link import MACHINE_NAME
from ui.widgets.fit_list import FitStack, FitTable
from ui.widgets.color_step import KEY_COLORS_STEP, ColorStepPage, customization_summary, eligible
from ui.widgets.send_fx import Badge, CheckAnim, ClickablePanel, Medallion, shake

COL_SRC, COL_NAME, COL_SIZE, COL_ACTION, COL_CONFLICT, COL_WARN = range(6)
R_STATUS, R_TITLE, R_FILE, R_DETAIL = range(4)                 # tableau du rapport
def _steps() -> tuple:
    return (tr("Cadre et couleurs"), tr("Fichiers"), tr("Envoi"), tr("Sur la machine"))  # ordre réel des pages
S_COLORS, S_FILES, S_SEND, S_MACHINE = range(4)


def _hoop_suffix() -> str:
    return f" ({t.hoop_note()})"


KEY_LONG = "long_machine_names"
KEY_HOOPS = "hoop_templates"
KEY_REVIEW = "send/review"          # relire le fichier avant l'envoi (défaut : oui)

ACT_SEND, ACT_SKIP, ACT_SIBLING, ACT_CONVERT, ACT_CHOOSE = "send", "skip", "sibling", "convert", "choose"
ACT_INF = "inf"                                  # « Générer le .INF » (motif du catalogue sans INF)


def _hoop_step(items: list[tuple[str, str | None]]) -> str:
    """Étape « cadre » : un seul cadre pour tous, sinon une ligne courte par cadre (3 max)."""
    hoops = {h for _n, h in items}
    if len(hoops) == 1:
        h = hoops.pop()
        return (tr("Fixez le cadre {hoop} et vérifiez l'orientation du motif.", hoop=h) if h
                else tr("Fixez le cadre indiqué et vérifiez l'orientation du motif."))
    groups: dict[str | None, list[str]] = {}
    for n, h in items:
        groups.setdefault(h, []).append(n.rsplit(".", 1)[0])
    lines = [tr("Cadre {hoop} : {names}", hoop=h or tr("indiqué"), names=", ".join(ns))
             for h, ns in list(groups.items())[:3]]
    return tr("Fixez le bon cadre pour chaque motif ({lines}) et vérifiez l'orientation du motif.",
              lines=tr(" ; ").join(lines) + (tr(" ; …") if len(groups) > 3 else ""))


def machine_steps(items: list[tuple[str, str | None]], inf: bool) -> list[str]:
    """Marche à suivre sur la B 570 QE : `items` = [(nom écrit sur la clé, cadre ou None)] ; 3 noms max, .INF joint ou non."""
    names = [n for n, _h in items]
    shown = ", ".join(names[:3]) + (tr(" et {n} autres", n=len(names) - 3) if len(names) > 3 else "")
    pick = (tr("Sélectionnez {names}", names=shown) if len(names) == 1
            else tr("Sélectionnez le motif voulu : {names}", names=shown))
    colors = (tr("Les couleurs du fichier .INF seront affichées par la machine.") if inf else
              tr(".EXP seul : la machine affichera ses couleurs par défaut, le motif se brode normalement."))
    return [tr("Insérez la clé USB dans le port de la B 570 QE."),
            tr("Touchez Broderie, puis la mémoire USB. {pick}. {colors}", pick=pick, colors=colors),
            _hoop_step(items),
            tr("Lancez la broderie.")]


def human_size(n: int) -> str:
    if n < 1024:
        return tr("{n} o", n=n)
    s = f"{n / 1024:.1f}"
    return tr("{n} Ko", n=s.replace(".", ",") if language() == "fr" else s)


def _repolish(w: QWidget) -> None:
    """Après un changement de propriété (role, tone, state…) : la feuille de style est réévaluée."""
    w.style().unpolish(w)
    w.style().polish(w)
    w.updateGeometry()                   # police ou marges changées : la taille doit suivre (texte non rogné)


def _pad_rows(table: QTableWidget, extra: int = 10) -> None:
    """Hauteur de ligne ajustée au contenu, plus un peu d'air (listes et textes sur deux lignes)."""
    table.resizeRowsToContents()
    for r in range(table.rowCount()):
        table.setRowHeight(r, table.rowHeight(r) + extra)


def _panel() -> QFrame:
    """Carte délimitée (fond de champ, filet, coins arrondis)."""
    f = QFrame()
    f.setProperty("role", "panel")
    return f


def _footer(left: QWidget, *right: QWidget) -> QHBoxLayout:
    """Barre d'actions du bas : action secondaire à gauche, actions principales à droite."""
    row = QHBoxLayout()
    row.setContentsMargins(0, style.SP_XS, 0, 0)
    row.addWidget(left)
    row.addStretch(1)
    for w in right:
        row.addWidget(w)
    return row


class Stepper(QWidget):
    """Fil d'étapes discret : « 1 Fichiers › 2 Cadre et couleurs › 3 Envoi › 4 Sur la machine »."""

    def __init__(self) -> None:
        super().__init__()
        self.labels: list[QLabel] = []
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(style.SP_M)
        for i, text in enumerate(_steps()):
            if i:
                sep = QLabel("›")
                sep.setProperty("role", "step")
                row.addWidget(sep)
            lab = QLabel(f"{i + 1}  {text}")
            lab.setProperty("role", "step")
            self.labels.append(lab)
            row.addWidget(lab)
        row.addStretch(1)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        style.name(self, tr("Étapes de l'envoi"))

    def set_current(self, index: int) -> None:
        changed = any(lab.property("state") == "current" for lab in self.labels) and \
            self.labels[index].property("state") != "current"
        for i, lab in enumerate(self.labels):
            state = "current" if i == index else "done" if i < index else ""
            lab.setText(("✓ " if i < index else f"{i + 1}  ") + _steps()[i])
            lab.setProperty("state", state)
            _repolish(lab)
        self.setAccessibleDescription(tr("Étape {i} sur {n} : {name}", i=index + 1, n=len(_steps()), name=_steps()[index]))
        if changed:
            anim.pulse(self.labels[index])

    def current(self) -> int:
        return next(i for i, lab in enumerate(self.labels) if lab.property("state") == "current")


class SendDialog(QDialog):
    """Couleurs et orientation (page 0, facultative), vérification et envoi (page 1), rapport (page 2)."""

    manage_spools_requested = Signal()      # « Gérer mes bobines… » (la fenêtre principale affiche le gestionnaire)
    files_requested = Signal(list)          # « Voir le contenu de la clé » : noms à mettre en évidence
    configure_requested = Signal()          # pas de clé : « Configurer le lien… »

    def __init__(self, ctx, sources: list[t.SendSource], missing: list[str] | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        QShortcut(QKeySequence.StandardKey.Close, self, self.close)       # ⌘W : fenêtre secondaire seulement
        self._ctx = ctx
        self.setWindowTitle(tr("Envoyer vers la machine"))
        self.setMinimumWidth(980)               # la hauteur suit la page affichée (popin) ; les tableaux défilent au plafond
        self.simulated = ctx.dongle.simulated
        self.long_names = bool(ctx.settings.get(KEY_LONG, False))
        # « Mes cerceaux » (core.hoops) ; KEY_HOOPS (gabarits hérités) reste lu par hoops.catalogue.
        self.profile = hoops.profile(ctx.settings)
        self.missing = list(missing or [])
        self.plan: list[t.PlanItem] = t.build_plan(sources, [], self.long_names, self.profile)
        self._prefill_customization()
        self._edited: set[int] = set()
        self._skip: set[int] = set()
        self._remote: list[c.RemoteFile] = []
        self._status: c.KeyStatus | None = None
        self._pf_problems: list[str] = [tr("Vérification de la clé…")]
        self._loaded = False
        self._sending = False
        self._filling = False
        self.report: t.TransferReport | None = None

        # --- étapes ------------------------------------------------------------------------------
        self.stepper = Stepper()

        # --- carte Machine : destination, état, espace libre, accès au contenu de la clé ----------
        # Rôle posé avant tout calcul de taille (sinon le texte du badge est rogné) ; _sync_badge l'ajuste ensuite.
        self.badge = QLabel(tr("SIMULATION") if self.simulated else tr("CLÉ NON PRÊTE"))
        self.badge.setProperty("role", "simbadge" if self.simulated else "mutedbadge")
        self.badge.setProperty("compact", True)
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        style.name(self.badge, tr("Mode simulation : aucun fichier n'est envoyé à une vraie machine")
                   if self.simulated else tr("Envoi vers la clé réelle"))
        self.dest_label = QLabel(MACHINE_NAME)
        self.dest_label.setProperty("role", "strong")
        self.state_label = QLabel(tr("Vérification de la clé…"))       # état de la clé : adresse, espace, problème
        self.state_label.setProperty("role", "secondary")
        self.state_label.setWordWrap(True)
        style.name(self.state_label, tr("État de la clé"))
        self.files_btn = QPushButton(tr("Voir le contenu de la clé…"))
        self.files_btn.setAutoDefault(False)
        self.files_btn.clicked.connect(self._files_or_configure)
        self.machine_panel = ClickablePanel()           # cliquable : contenu de la clé, ou réglages Clé
        style.name(self.machine_panel, tr("Machine : voir le contenu de la clé ou la configurer"))
        self.machine_panel.clicked.connect(self._files_or_configure)
        mp = QHBoxLayout(self.machine_panel)
        mp.setContentsMargins(style.SP_XL, style.SP_L, style.SP_L, style.SP_L)
        mp.setSpacing(style.SP_L)
        mtext = QVBoxLayout()
        mtext.setSpacing(style.SP_XXS)
        mtext.addWidget(self.dest_label)
        mtext.addWidget(self.state_label)
        mp.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)
        mp.addLayout(mtext, 1)
        mp.addWidget(self.files_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        # --- tableau des motifs ------------------------------------------------------------------
        self.table = FitTable(0, 6)
        self.table.setHorizontalHeaderLabels([tr("Motif"), tr("Nom sur la machine"), tr("Taille"), tr("Action"),
                                              tr("Si le nom existe"), tr("Avertissements")])
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        h = self.table.horizontalHeader()
        h.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        h.setMinimumSectionSize(70)
        h.setSectionResizeMode(COL_SRC, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(COL_WARN, QHeaderView.ResizeMode.Stretch)
        for col in (COL_NAME, COL_SIZE):
            h.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        for col in (COL_ACTION, COL_CONFLICT):           # largeur posée d'après les listes (_fit_columns)
            h.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
        self.table.setWordWrap(True)
        # hauteurs calculées au remplissage, colonnes encore étroites (lignes de 170 px) : recalcul à chaque largeur
        h.sectionResized.connect(lambda *_a: None if self._filling else _pad_rows(self.table))
        style.name(self.table, tr("Motifs à envoyer"))
        self.table.itemChanged.connect(self._item_changed)

        self.long_box = QCheckBox(tr("Noms longs (32 caractères au lieu de 8.3)"))
        self.long_box.setChecked(self.long_names)
        self.long_box.setToolTip(tr("8.3 : 8 caractères puis l'extension (« PETITE_F.EXP »), lisibles partout.\n"
                                     "Noms longs : jusqu'à 32 caractères, plus parlants sur l'écran de la machine."))
        self.long_box.toggled.connect(self._long_toggled)
        self.long_hint = style.secondary_label(tr("Noms courts « 8.3 » (ex. PETITE_F.EXP) : lisibles partout. "
                                                   "Le nom reste modifiable dans le tableau."))
        list_title = QLabel(tr("Motifs à envoyer"))
        list_title.setProperty("role", "section")
        list_head = QHBoxLayout()
        list_head.addWidget(list_title)
        list_head.addStretch(1)
        list_head.addWidget(self.long_box)
        self.missing_label = QLabel("")
        self.missing_label.setProperty("role", "warning")
        self.missing_label.setWordWrap(True)

        # --- bloc de validation : avertissements, confirmations, raison du bouton Envoyer ----------
        self.hoop_note = style.secondary_label("ℹ " + t.hoop_note())
        self.warn_box = QCheckBox(tr("J'ai lu les avertissements et je veux envoyer quand même"))
        self.warn_box.toggled.connect(self._refresh)
        self.confirm_box = QCheckBox(tr("Je confirme que la machine ne brode pas en ce moment"))
        self.confirm_box.toggled.connect(self._refresh)
        style.name(self.confirm_box, tr("Confirmer que la machine ne brode pas"))
        self.block_label = QLabel()                      # pourquoi « Envoyer » est actif ou non
        self.block_label.setWordWrap(True)
        self.block_label.setProperty("role", "tone")
        style.name(self.block_label, tr("État du bouton Envoyer"))
        self.check_panel = _panel()
        cl = QVBoxLayout(self.check_panel)
        cl.setContentsMargins(*style.CARD_MARGINS)
        cl.setSpacing(style.SP_S)
        check_title = QLabel(tr("Avant l'envoi"))
        check_title.setProperty("role", "caption")
        cl.addWidget(check_title)
        cl.addWidget(self.hoop_note)
        self._stock_alerts: list[str] = []               # core.embroidery.low_stock_alerts (calculées en worker)
        self.stock_label = QLabel()
        self.stock_label.setWordWrap(True)
        self.stock_label.setProperty("role", "tone")
        self.stock_label.setProperty("tone", "warn")
        self.stock_label.setTextFormat(Qt.TextFormat.PlainText)
        style.name(self.stock_label, tr("Alertes de stock de fil"))
        self.stock_label.setVisible(False)
        cl.addWidget(self.stock_label)
        cl.addWidget(self.warn_box)
        cl.addWidget(self.confirm_box)
        cl.addWidget(self.block_label)
        if self.simulated:
            self.confirm_box.setVisible(False)

        # --- progression ---------------------------------------------------------------------------
        self.file_label = QLabel("")
        self.file_bar = QProgressBar()
        self.total_bar = QProgressBar()
        style.name(self.file_bar, tr("Progression du fichier en cours"))
        style.name(self.total_bar, tr("Progression totale de l'envoi"))
        self.progress_box = QWidget()
        pl = QVBoxLayout(self.progress_box)
        pl.setContentsMargins(0, 0, 0, 0)
        self.send_medallion = Medallion("usb", "accent", 40)
        prow = QHBoxLayout()
        prow.setSpacing(style.SP_M)
        prow.addWidget(self.send_medallion)
        prow.addWidget(self.file_label, 1)
        pl.addLayout(prow)
        pl.addWidget(self.file_bar)
        pl.addWidget(self.total_bar)
        self.progress_box.setVisible(False)
        # Confirmation d'annulation en ligne (pas de popin) : « Annuler l'envoi en cours ? »
        self.cancel_box = QFrame()
        self.cancel_box.setProperty("role", "banner")
        self.cancel_box.setProperty("tone", "warn")
        self.cancel_label = QLabel(tr("Annuler l'envoi en cours ? Le fichier en cours sera vérifié sur la clé "
                                       "avant tout statut."))
        self.cancel_label.setWordWrap(True)
        self.cancel_yes_btn = QPushButton(tr("Annuler l'envoi"))
        self.cancel_no_btn = QPushButton(tr("Continuer"))
        self.cancel_yes_btn.setAutoDefault(False)
        self.cancel_no_btn.setAutoDefault(False)
        self.cancel_yes_btn.clicked.connect(self._confirm_cancel)
        self.cancel_no_btn.clicked.connect(lambda: self.cancel_box.setVisible(False))
        cb_l = QHBoxLayout(self.cancel_box)
        cb_l.setContentsMargins(style.SP_XL, style.SP_M, style.SP_XL, style.SP_M)
        cb_l.addWidget(self.cancel_label, 1)
        cb_l.addWidget(self.cancel_yes_btn)
        cb_l.addWidget(self.cancel_no_btn)
        style.name(self.cancel_box, tr("Confirmer l'annulation de l'envoi"))
        self.cancel_box.setVisible(False)

        # --- barre d'actions (fixe, en bas) ----------------------------------------------------------
        self.send_btn = QPushButton(tr("Envoyer"))
        self.send_btn.setDefault(True)
        self.cancel_btn = QPushButton(tr("Annuler"))
        self.colors_btn = QPushButton(tr("← Couleurs et orientation"))
        self.colors_btn.setToolTip(tr("Revenir au choix des bobines et de l'orientation des motifs"))
        style.name(self.colors_btn, tr("Définir les couleurs des motifs"))
        self.colors_btn.clicked.connect(self.show_colors)
        self.send_btn.clicked.connect(self.start_send)
        self.cancel_btn.clicked.connect(self.reject)

        self.send_page = QWidget()
        lay = QVBoxLayout(self.send_page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(style.SP_M)
        lay.addWidget(self.machine_panel)
        lay.addSpacing(4)
        lay.addLayout(list_head)
        lay.addWidget(self.long_hint)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.missing_label)
        lay.addWidget(self.check_panel)
        lay.addWidget(self.progress_box)
        lay.addWidget(self.cancel_box)
        lay.addLayout(_footer(self.colors_btn, self.cancel_btn, self.send_btn))

        # --- rapport ---------------------------------------------------------------------------------
        self.banner = QFrame()
        self.banner.setProperty("role", "banner")
        self.medallion = Medallion("check", "ok", 48)
        self.check_anim = CheckAnim(28)
        self.banner_title = QLabel()
        self.banner_title.setProperty("role", "section")
        self.banner_text = style.secondary_label()
        bl = QHBoxLayout(self.banner)
        bl.setContentsMargins(*style.CARD_MARGINS)
        bl.setSpacing(style.SP_L)
        btext = QVBoxLayout()
        btext.setSpacing(style.SP_XXS)
        btext.addWidget(self.banner_title)
        btext.addWidget(self.banner_text)
        self.verify_label = QLabel()                     # relecture de la clé après l'envoi
        self.verify_label.setProperty("role", "tone")
        self.verify_label.setProperty("tone", "neutral")
        self.verify_label.setWordWrap(True)
        self.verify_label.setVisible(False)
        btext.addWidget(self.verify_label)
        bl.addWidget(self.medallion, 0, Qt.AlignmentFlag.AlignVCenter)
        bl.addLayout(btext, 1)
        bl.addWidget(self.check_anim, 0, Qt.AlignmentFlag.AlignVCenter)
        style.name(self.banner, tr("Synthèse de l'envoi"))
        self.results = FitTable(0, 4)
        self.results.setHorizontalHeaderLabels([tr("Statut"), tr("Motif"), tr("Fichier sur la clé"), tr("Détail")])
        self.results.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.results.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.results.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.results.verticalHeader().setVisible(False)
        self.results.setShowGrid(False)
        self.results.setWordWrap(True)
        rh = self.results.horizontalHeader()
        rh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for col in (R_STATUS, R_TITLE, R_FILE):
            rh.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        rh.setSectionResizeMode(R_DETAIL, QHeaderView.ResizeMode.Stretch)
        style.name(self.results, tr("Résultat de l'envoi, fichier par fichier"))
        self.details_btn = QToolButton()
        self.details_btn.setText(tr("Détails techniques"))
        self.details_btn.setCheckable(True)
        self.details_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.details_btn.setArrowType(Qt.ArrowType.RightArrow)
        style.name(self.details_btn, tr("Afficher les détails techniques de l'envoi"))
        self.report_view = QPlainTextEdit()              # détail technique : codes et messages bruts
        self.report_view.setReadOnly(True)
        self.report_view.setMaximumHeight(140)
        self.report_view.setVisible(False)
        style.name(self.report_view, tr("Détails techniques de l'envoi"))
        self.details_btn.toggled.connect(self._toggle_details)
        self.copy_btn = QToolButton()
        self.copy_btn.setText(tr("Copier"))
        self.copy_btn.setVisible(False)
        self.copy_btn.setToolTip(tr("Copier le détail technique (pour une demande d'aide)"))
        style.name(self.copy_btn, tr("Copier les détails techniques"))
        self.copy_btn.clicked.connect(self._copy_details)
        self.machine_box = _panel()                      # « Sur la machine » : succès ou succès partiel
        mb = QVBoxLayout(self.machine_box)
        mb.setContentsMargins(*style.CARD_MARGINS)
        mb.setSpacing(style.SP_XS)
        mb_head = QHBoxLayout()
        mb_head.addWidget(Medallion("machine", "accent", 28))
        mb_title = QLabel(tr("Sur la machine"))
        mb_title.setProperty("role", "section")
        mb_head.addWidget(mb_title)
        mb_head.addStretch(1)
        mb.addLayout(mb_head)
        self.machine_lines = QVBoxLayout()               # rempli par `_show_report` (noms réels sur la clé)
        mb.addLayout(self.machine_lines)
        style.name(self.machine_box, tr("Sur la machine : quatre étapes pour lancer la broderie"))
        self.report_files_btn = QPushButton(tr("Voir le contenu de la clé…"))
        self.report_files_btn.setAutoDefault(False)
        self.report_files_btn.clicked.connect(self._files_or_configure)
        self.retry_btn = QPushButton(tr("Réessayer"))
        self.retry_btn.setAutoDefault(False)
        self.retry_btn.setToolTip(tr("Renvoyer seulement les motifs en échec, incertains ou annulés"))
        self.retry_btn.clicked.connect(self.retry)
        self.close_btn = QPushButton(tr("Fermer"))
        self.close_btn.clicked.connect(self.accept)
        self.report_page = QWidget()
        rl = QVBoxLayout(self.report_page)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(style.SP_M)
        rl.addWidget(self.banner)
        rl.addWidget(self.results, 1)
        rl.addWidget(self.machine_box)
        details_row = QHBoxLayout()
        details_row.addWidget(self.details_btn)
        details_row.addStretch(1)
        details_row.addWidget(self.copy_btn)
        rl.addLayout(details_row)
        rl.addWidget(self.report_view)
        rl.addLayout(_footer(self.report_files_btn, self.retry_btn, self.close_btn))

        self.colors_page = ColorStepPage(ctx)
        self.colors_page.step_done.connect(self._colors_done)
        self.colors_page.cancel_requested.connect(self.reject)
        self.colors_page.manage_requested.connect(self.manage_spools_requested)
        self.colors_page.changed.connect(self._refresh)
        self.colors_page.changed.connect(self._load_stock_alerts)      # attribution (déjà mémorisée) modifiée
        self.pages = FitStack()
        self.pages.addWidget(self.colors_page)          # 0 : couleurs et orientation
        self.pages.addWidget(self.send_page)            # 1 : vérification (puis progression)
        self.pages.addWidget(self.report_page)          # 2 : rapport
        self.pages.currentChanged.connect(self._sync_stepper)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(style.SP_XXL, style.SP_XL, style.SP_XXL, style.SP_XL)
        outer.setSpacing(style.SP_L)
        outer.addWidget(self.stepper)
        outer.addWidget(self.pages, 1)

        sender = ctx.sender
        sender.progress.connect(self._on_progress)
        sender.finished.connect(self._on_finished)
        sender.failed.connect(self._on_failed)
        ctx.dongle.state_changed.connect(self._on_dongle)
        self.missing_label.setText(tr("Sans fichier disponible (ignorés) : {names}", names=", ".join(self.missing))
                                   if self.missing else "")
        self.missing_label.setVisible(bool(self.missing))
        self.pages.setCurrentWidget(self.send_page)
        self._sync_stepper()
        self._fill()
        self._load_remote()
        self._load_stock_alerts()
        if ctx.settings.get(KEY_COLORS_STEP, True) and self.eligible_items():
            self.show_colors()
        popin.embed(self)

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._fit_buttons()                         # tailles connues une fois la feuille de style appliquée

    def _sync_stepper(self, *_a) -> None:
        page = self.pages.currentWidget()
        self.stepper.set_current(S_COLORS if page is self.colors_page else S_MACHINE if page is self.report_page
                                 else S_SEND if self._sending else S_FILES)

    # --- carte Machine ------------------------------------------------------------------------------------
    def _files_or_configure(self) -> None:
        """Contenu de la clé (motifs envoyés mis en évidence) ; sans clé configurée : réglage du lien."""
        if self._sending:
            return
        if self._ctx.dongle.url is None:
            self.configure_requested.emit()
            return
        sent = [r.machine_name for r in (self.report.results if self.report else []) if r.status == t.ST_OK]
        self.files_requested.emit(sent)

    def _sync_machine(self) -> None:
        url = self._ctx.dongle.url
        configured = url is not None
        for b in (self.files_btn, self.report_files_btn):
            b.setText(tr("Voir le contenu de la clé…") if configured else tr("Configurer le lien…"))
            b.setEnabled(not self._sending)
        self._fit_buttons()
        if not self._loaded or self._pf_problems:
            self.state_label.setText(" ".join(self._pf_problems))
            return
        st = self._status
        host = tr("simulateur local") if self.simulated else (urlsplit(url or "").hostname or "")
        parts = [tr("Clé {host}", host=host)]
        if st is not None:
            if st.ip and st.ip != host:
                parts.append(st.ip)
            parts.append(tr("{n} Mo libres", n=round(st.sd.free / 1048576)) if st.sd.present else tr("carte SD absente"))
            bars = lk.signal_bars(st.rssi)
            if bars is not None:
                parts.append(lk.signal_text(bars).lower() if bars > 1 else tr("signal faible : rapprochez la clé de la box"))
            if st.firmware and not self.simulated:
                parts.append(tr("logiciel {version}", version=st.firmware))
        self.state_label.setText(tr("Prête — {parts}", parts=" · ".join(parts)))

    # --- couleurs : étape facultative avant la confirmation -------------------------------------------------
    def _prefill_customization(self) -> None:
        """Rotation et bobines mémorisées pour chaque motif (aperçu ou envoi précédent) ; sans mémoire, rien
        n'est touché et l'envoi reste identique à l'original."""
        db = getattr(self._ctx, "db", None)
        if db is None:
            return
        repo, store = SpoolMapRepo(db), spools.get_store()
        for it in self.plan:
            pid = it.source.pattern_id
            if pid is None or it.blocking:
                continue
            try:
                ori, asg = repo.get_orientation(pid), repo.get_assignments(pid, store, keep_missing=True)
            except Exception:                       # noqa: BLE001 - la mémoire est facultative
                continue
            if ori is not None and ori.quarter_turns % 4:
                it.quarter_turns = ori.quarter_turns % 4
            if asg:
                it.spool_assignments = asg
            self._apply_custom(it)

    def _load_stock_alerts(self, *_a) -> None:
        """Alerte « bobine presque vide » pour l'ensemble du plan, calculée hors fil UI ; jamais bloquante."""
        pids = [it.source.pattern_id for it in self.plan if it.source.pattern_id is not None and not it.blocking]
        db = getattr(self._ctx, "db", None)
        if not pids or db is None:
            return

        def job(_c):
            return embroidery.low_stock_alerts(db, spools.get_store(), pids)

        def done(alerts) -> None:
            self._stock_alerts = list(alerts)
            self._refresh()

        self._ctx.runner.submit(job, key="send-stock", on_result=done, on_error=lambda _m: None)

    def _stock_text(self) -> list[str]:
        """Alertes sans doublon avec les notices « Fil juste/insuffisant » déjà produites par le plan."""
        notices = " ".join(n for it in self.plan for n in it.notices)
        out = []
        for a in self._stock_alerts:
            name = re.sub(r"\s\([^()]*\)$", "", re.split(r"\s?: ", a, maxsplit=1)[-1])      # fr « : » ou en «: »
            if name not in notices:
                out.append(a)
        return out

    def _apply_custom(self, it: t.PlanItem) -> None:
        if it.kind in ("exp", "sibling", "convert") and not it.needs_choice:
            t.apply_customization(it, spools.get_store(), self.profile)

    def eligible_items(self) -> list[t.PlanItem]:
        return [it for it in self.plan if eligible(it)]

    def show_colors(self) -> bool:
        """Affiche l'étape « Définition des couleurs » pour les motifs dont le fichier est connu."""
        if self._sending or self.report is not None:
            return False
        items = self.eligible_items()
        if not items:
            return False
        self.colors_page.set_items(items)
        self.pages.setCurrentWidget(self.colors_page)
        self.colors_page.next_btn.setDefault(True)
        return True

    def _colors_done(self) -> None:
        """Fin de l'étape (dernier « Suivant » ou « Passer cette étape ») : applique les choix au plan."""
        for m in self.colors_page.models():
            m.push()
        for it in self.eligible_items():
            self._apply_custom(it)
        self.pages.setCurrentWidget(self.send_page)
        self.send_btn.setDefault(True)
        self._fill()

    def skip_colors(self) -> None:
        self.colors_page.skip_btn.click()

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if e.type() == QEvent.Type.ActivationChange and self.isActiveWindow() \
                and self.pages.currentWidget() is self.colors_page:
            self.colors_page.refresh_spools()          # retour du gestionnaire de bobines

    # --- chargement de la clé -----------------------------------------------------------------
    def _load_remote(self) -> None:
        ctx = self._ctx
        if ctx.dongle.url is None:
            self._pf_problems = [tr("Aucune clé configurée : connectez-la ou démarrez la simulation dans Réglages.")]
            self._loaded = True
            self._refresh()
            return
        self._pf_problems = [tr("Vérification de la clé…")]
        self._loaded = False
        self._refresh()

        def job(_c):
            client = ctx.dongle.make_client()
            try:
                return t.preflight(client, [])
            finally:
                client.close()

        ctx.runner.submit(job, key="send-preflight", on_result=self._preflight_done,
                          on_error=lambda m: self._preflight_done(_Fail(m)))

    def _preflight_done(self, pf) -> None:
        self._loaded = True
        self._status = getattr(pf, "status", None)
        self._remote = list(getattr(pf, "remote", []))
        self._pf_problems = list(pf.problems)
        if not self._pf_problems:
            self._rename_defaults()
        self._fill()

    def _rename_defaults(self) -> None:
        names = [f.name for f in self._remote]
        for i, it in enumerate(self.plan):
            if id(it) not in self._edited:
                others = [p.machine_name for j, p in enumerate(self.plan) if j != i]
                it.machine_name = naming.machine_name(it.source.title, names, others, self.long_names)

    def _on_dongle(self, _state) -> None:
        if not self._sending and not self.report:
            self._load_remote()

    def _long_toggled(self, on: bool) -> None:
        self.long_names = on
        self._ctx.settings.set(KEY_LONG, bool(on))
        self._edited.clear()
        self._rename_defaults()
        self._fill()

    # --- tableau --------------------------------------------------------------------------------
    def _fill(self) -> None:
        self._filling = True
        self.table.blockSignals(True)
        for r in range(self.table.rowCount()):            # widgets précédents : retirés pour de bon
            for col in (COL_ACTION, COL_CONFLICT):
                old = self.table.cellWidget(r, col)
                if old is not None:
                    self.table.removeCellWidget(r, col)
                    old.hide()
                    old.setParent(None)
                    old.deleteLater()
        self.table.setRowCount(len(self.plan))
        remote_names = {f.name.casefold() for f in self._remote}
        t.revalidate_names(self.plan, [], self.long_names)
        for r, it in enumerate(self.plan):
            recap = customization_summary(it)
            src = QTableWidgetItem(f"{it.source.title}\n{os.path.basename(it.source.path)}"
                                   + (f" · {recap}" if recap else ""))
            src.setToolTip(it.source.path)
            src.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(r, COL_SRC, src)
            name = QTableWidgetItem(it.machine_name)
            name.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsEditable | Qt.ItemFlag.ItemIsSelectable)
            name.setToolTip(tr("Nom du fichier sur la machine (modifiable). ") + (it.name_error or ""))
            self.table.setItem(r, COL_NAME, name)
            size = QTableWidgetItem(human_size(it.size))
            if it.companions:      # discret : « + INF, BMP » sous la taille ; noms distants en infobulle
                size.setText(f"{human_size(it.size)}\n+ {it.companions_label}")
                size.setToolTip(tr("Envoyés aussi, sous le même nom, après le motif (au mieux, la clé peut les "
                                   "refuser) : ") + ", ".join(f"{cp.remote_name} ({human_size(cp.size)})"
                                                          for cp in it.companions))
            size.setFont(style.tabular(self.table.font()))
            size.setFlags(Qt.ItemFlag.ItemIsEnabled)
            size.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r, COL_SIZE, size)
            self._set_combo(r, COL_ACTION, self._action_combo(it), self._inf_extras(it))
            conf = QComboBox()
            for label, val in ((tr("Renommer"), t.RENAME), (tr("Remplacer"), t.REPLACE), (tr("Ignorer"), t.SKIP)):
                conf.addItem(label, val)
            conf.setEnabled(self._conflicts(it, remote_names))
            conf.setToolTip(tr("Un fichier de ce nom est déjà sur la clé") if conf.isEnabled() else
                            tr("Aucun fichier de ce nom sur la clé"))
            conf.currentIndexChanged.connect(self._refresh)
            style.name(conf, tr("Si le nom existe déjà : {title}", title=it.source.title))
            self._set_combo(r, COL_CONFLICT, conf)
            warn = QTableWidgetItem(self._warn_text(it))
            warn.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(r, COL_WARN, warn)
        self.table.blockSignals(False)
        self._filling = False
        self.table.setColumnHidden(COL_CONFLICT, not any(self._conflicts(it, remote_names) for it in self.plan))
        self.table.setColumnHidden(COL_WARN, all(self._warn_text(it) == "—" for it in self.plan))
        self._fit_columns()
        _pad_rows(self.table)
        self.table.setCurrentCell(-1, -1)                # pas de cellule « active » surlignée à l'ouverture
        self._refresh()

    @staticmethod
    def _conflicts(it: t.PlanItem, remote_names: set[str]) -> bool:
        return it.machine_name.casefold() in remote_names

    def _fit_columns(self) -> None:
        """Colonnes à listes : assez larges pour la liste entière (sinon le texte du bouton est rogné)."""
        h = self.table.horizontalHeader()
        for col in (COL_ACTION, COL_CONFLICT):
            widths = [h.sectionSizeHint(col)]
            for r in range(self.table.rowCount()):
                w = self.table.cellWidget(r, col)
                if w is not None:
                    widths.append(w.sizeHint().width())
            h.resizeSection(col, max(widths) + 8)

    def _set_combo(self, row: int, col: int, cb: QComboBox, extras: QWidget | None = None) -> None:
        """Le combo est centré dans une cellule (il ne s'étire pas sur toute la hauteur de la ligne) ;
        `extras` : ligne d'accessoires sous le combo (badge .INF, case .EXP seul)."""
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(style.SP_XS, style.SP_XXS, style.SP_XS, style.SP_XXS)
        lay.setSpacing(style.SP_XXS)
        lay.addWidget(cb, 0, Qt.AlignmentFlag.AlignVCenter)
        if extras is not None:
            lay.addWidget(extras)
        self.table.setCellWidget(row, col, box)

    def _inf_extras(self, it: t.PlanItem) -> QWidget | None:
        """Badge « .INF trouvé / généré / .EXP seul » et case « .EXP seul » (motifs envoyables en EXP)."""
        if it.kind not in ("exp", "sibling", "convert") or it.blocking:
            return None
        origin = it.inf_origin
        text, tone = {"found": (tr(".INF trouvé"), "ok"), "generated": (tr(".INF généré"), "ok")}.get(
            origin if not it.exp_only else None, (tr(".EXP seul"), "neutral"))
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(style.SP_M)
        lay.addWidget(Badge(text, tone))
        if origin is not None or it.exp_only:
            box = QCheckBox(tr(".EXP seul"))
            box.setToolTip(tr("N'envoyer que le motif .EXP, sans .INF (couleurs) ni .BMP (aperçu)."))
            box.setChecked(it.exp_only)
            style.name(box, tr(".EXP seul : {title}", title=it.source.title))
            box.toggled.connect(lambda on, item=it: self._exp_only_toggled(item, on))
            lay.addWidget(box)
        lay.addStretch(1)
        return row

    def _exp_only_toggled(self, it: t.PlanItem, on: bool) -> None:
        it.exp_only = on
        if on:
            it.want_inf = False
        t.reset_customization(it)
        self._apply_custom(it)
        self._fill()

    def combo(self, row: int, col: int) -> QComboBox | None:
        w = self.table.cellWidget(row, col)
        return w.findChild(QComboBox) if w is not None else None

    def _warn_text(self, it: t.PlanItem) -> str:
        """Avertissements de la ligne ; la note « gabarits indicatifs » n'y est pas répétée (une seule fois,
        dans le bloc « Avant l'envoi »)."""
        parts = [p.replace(_hoop_suffix(), "") for p in
                 list(it.blocking) + ([it.name_error] if it.name_error else []) + list(it.warnings)]
        text = " ".join(("⛔ " if i < len(it.blocking) else "⚠ ") + p for i, p in enumerate(parts)) if parts else ""
        notes = " ".join("ℹ " + n for n in it.notices)
        return " ".join(x for x in (text, notes) if x) or "—"

    def _action_combo(self, it: t.PlanItem) -> QComboBox:
        cb = QComboBox()
        style.name(cb, tr("Action pour {title}", title=it.source.title))
        cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        if it.needs_choice:
            cb.addItem(tr("Choisir…"), ACT_CHOOSE)
            if it.sibling_path:
                cb.addItem(tr("Utiliser la variante .EXP"), ACT_SIBLING)
            if t.CONVERSION_ENABLED:
                cb.addItem(tr("Convertir au format de la machine (couleurs perdues)"), ACT_CONVERT)
            cb.addItem(tr("Ne pas envoyer"), ACT_SKIP)
        elif it.kind == "sibling":
            cb.addItem(tr("Variante .EXP du catalogue"), ACT_SIBLING)
            cb.addItem(tr("Ne pas envoyer"), ACT_SKIP)
        elif it.kind == "convert":
            cb.addItem(tr("Converti en EXP"), ACT_CONVERT)
            cb.addItem(tr("Ne pas envoyer"), ACT_SKIP)
        else:
            cb.addItem(tr("Envoyer"), ACT_SEND)
            if it.inf_origin is None and not it.exp_only and it.source.pattern_id is not None:
                cb.addItem(tr("Générer le .INF"), ACT_INF)      # motif du catalogue sans INF sur le disque
            cb.addItem(tr("Ne pas envoyer"), ACT_SKIP)
        if (it.blocking and not it.needs_choice) or id(it) in self._skip:
            cb.setCurrentIndex(cb.findData(ACT_SKIP))
        if it.blocking and not it.needs_choice:
            cb.setEnabled(False)
        cb.currentIndexChanged.connect(lambda _i, item=it, box=cb: self._action_changed(item, box))
        return cb

    def _action_changed(self, it: t.PlanItem, cb: QComboBox) -> None:
        act = cb.currentData()
        (self._skip.add if act == ACT_SKIP else self._skip.discard)(id(it))
        if act == ACT_SIBLING and it.kind != "sibling":
            t.reset_customization(it)
            it.use_sibling()
            self._apply_custom(it)
        elif act == ACT_INF:
            it.want_inf = True
            t.reset_customization(it)
            self._apply_custom(it)
        elif act == ACT_CONVERT and it.kind != "convert":
            t.reset_customization(it)
            it.use_conversion()
            self._apply_custom(it)
        self._fill()

    def _action_of(self, row: int) -> str:
        w = self.combo(row, COL_ACTION)
        return w.currentData() if w else ACT_SKIP

    def _item_changed(self, item: QTableWidgetItem) -> None:
        if self._filling or item.column() != COL_NAME:
            return
        it = self.plan[item.row()]
        it.machine_name = naming.normalize_user_name(item.text(), self.long_names)
        self._edited.add(id(it))
        self._fill()

    # --- état des boutons -----------------------------------------------------------------------
    def selected_plan(self) -> list[t.PlanItem]:
        return [it for r, it in enumerate(self.plan) if self._action_of(r) != ACT_SKIP]

    def policies(self) -> dict:
        pol = {}
        for r, it in enumerate(self.plan):
            w = self.combo(r, COL_CONFLICT)
            pol[id(it)] = w.currentData() if w is not None else t.RENAME
        return pol

    def block_reason(self) -> str | None:
        if self._sending:
            return tr("Envoi en cours.")
        if self.report is not None:
            return tr("Envoi terminé.")
        if getattr(self._ctx, "key_busy", False):
            return tr("Un dépôt de fichiers est en cours sur la page « Relais Wi-Fi USB » : attendez sa fin.")
        if not self._loaded or self._pf_problems:
            return " ".join(self._pf_problems) or tr("Vérification…")
        sel = self.selected_plan()
        undecided = [i for i in sel if i.needs_choice]
        if undecided:
            if t.CONVERSION_ENABLED:
                return tr("Choisissez une action pour « {title} » (variante .EXP, conversion ou ne pas envoyer).",
                          title=undecided[0].source.title)
            return tr("Choisissez une action pour « {title} » (variante .EXP si elle existe, ou ne pas envoyer).",
                      title=undecided[0].source.title)
        if not sel:
            return tr("Aucun motif à envoyer : choisissez une action pour au moins un motif.")
        bad = [i for i in sel if not i.sendable]
        if bad:
            return tr("Certains motifs ne peuvent pas être envoyés : {reason}",
                      reason=bad[0].name_error or (bad[0].blocking or [tr("corrigez-les")])[0])
        if any(i.needs_confirmation for i in sel) and not self.warn_box.isChecked():
            return tr("Confirmez les avertissements pour continuer.")
        if not self.simulated and not self.confirm_box.isChecked():
            return tr("Cochez « la machine ne brode pas » pour envoyer vers la clé réelle.")
        return None

    def _sync_badge(self) -> None:
        """Badge selon l'état réel de la clé (et non selon le seul mode)."""
        if self.simulated:
            txt, role = tr("SIMULATION"), "simbadge"
        elif self._loaded and not self._pf_problems and self._status is not None:
            txt, role = tr("CLÉ PRÊTE"), "realbadge"
        else:
            txt, role = (tr("AUCUNE CLÉ") if not self._ctx.dongle.url else tr("CLÉ NON PRÊTE")), "mutedbadge"
        if self.badge.property("role") != role:
            self.badge.setProperty("role", role)
            _repolish(self.badge)
        self.badge.setText(txt)

    def _refresh(self, *_a) -> None:
        if self._sending:
            return
        self._sync_badge()
        self._sync_machine()
        reason = self.block_reason()
        self.send_btn.setEnabled(reason is None)
        self.send_btn.setToolTip(reason or "")
        n = len(self.selected_plan())
        lead = reason[0].lower() + reason[1:] if reason and reason[1:2].islower() else reason
        if reason:
            ready = tr("Envoi bloqué : {reason}", reason=lead)
        elif self.simulated:
            ready = trn(n, "✓ Prêt : {n} motif à envoyer (simulation).", "✓ Prêt : {n} motifs à envoyer (simulation).")
        else:
            ready = trn(n, "✓ Prêt : {n} motif à envoyer.", "✓ Prêt : {n} motifs à envoyer.")
        self.block_label.setText(ready)
        self.block_label.setProperty("tone", "warn" if reason else "ok")
        _repolish(self.block_label)
        self.block_label.setVisible(self.report is None)
        any_warn = any(i.needs_confirmation for i in self.plan)
        self.warn_box.setVisible(any_warn)
        self.hoop_note.setVisible(any(_hoop_suffix() in w for i in self.plan for w in (*i.warnings, *i.blocking)))
        stock = self._stock_text()
        self.stock_label.setText("\n".join("⚠ " + a for a in stock))
        self.stock_label.setVisible(bool(stock) and self.report is None)
        self.colors_btn.setVisible(self.report is None and bool(self.eligible_items()))

    # --- envoi -------------------------------------------------------------------------------------
    def start_send(self) -> bool:
        if self.block_reason() is not None:
            self._refresh()                     # raison à jour (ex. dépôt libre commencé depuis l'affichage)
            return False
        sel = self.selected_plan()
        if self._ctx.settings.get(KEY_REVIEW, True):
            from ui.widgets.send_review import SendReviewDialog     # import tardif : send_review importe ce module
            for it in sel:
                self._apply_custom(it)          # idempotent : l'aperçu porte sur les octets réellement envoyés
            if not SendReviewDialog.confirm(sel, self.profile.hoops, self):
                return False
        for it in sel:
            it.confirmed = True                 # confirmé par la case (ou sans avertissement)
        if not self._ctx.sender.start(sel, self.policies(), self.long_names, self.profile):
            return False
        self._sending = True
        self._sync_stepper()
        self.block_label.setVisible(False)
        self.check_panel.setEnabled(False)
        self.long_box.setEnabled(False)
        self.colors_btn.setEnabled(False)
        self.send_btn.setEnabled(False)
        self.files_btn.setEnabled(False)
        self.cancel_btn.setText(tr("Annuler l'envoi"))
        self.cancel_box.setVisible(False)
        self.table.setEnabled(False)
        self.progress_box.setVisible(True)
        self.total_bar.setRange(0, 0)                   # indéterminée jusqu'au premier progrès
        self.file_bar.setRange(0, 1)
        self.file_bar.setValue(0)
        self.file_label.setText(tr("Préparation de l'envoi…"))
        self.send_medallion.start_pulse()
        self._fit_buttons()
        self.state_label.setText(tr("Envoi en cours — ne débranchez pas la clé."))
        return True

    def _on_progress(self, n: int, total: int, name: str, sent: int, size: int, done: int, all_: int) -> None:
        self.file_label.setText(tr("Fichier {n} / {total} : {name}", n=n, total=total, name=name))
        self.file_bar.setRange(0, max(size, 1))
        self.file_bar.setValue(sent)
        self.total_bar.setRange(0, max(all_, 1))
        self.total_bar.setValue(done)

    def _on_finished(self, rep: t.TransferReport) -> None:
        if not self._sending:
            return
        self._sending = False
        self.report = rep
        self._end_send_ui()
        self._show_report(rep)
        self._ctx.dongle.check_now()

    def _fill_machine_steps(self, rep: t.TransferReport) -> None:
        done = [(i, r) for i, r in zip(self.plan, rep.results) if r.status == t.ST_OK]
        if not done:
            return
        # .INF joint : seulement si tous les motifs envoyés l'ont reçu
        steps = machine_steps([(r.machine_name, i.hoop) for i, r in done],
                              all("INF" in r.companions_sent for _i, r in done))
        while self.machine_lines.count():
            w = self.machine_lines.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        for n, txt in enumerate(steps, 1):
            lab = QLabel(f"{n}.  {txt}")
            lab.setWordWrap(True)
            self.machine_lines.addWidget(lab)

    def _show_report(self, rep: t.TransferReport) -> None:
        title, tone = send_report.headline(rep)
        self.banner.setProperty("tone", tone)
        _repolish(self.banner)
        ok_run = tone != send_report.ERROR
        self.medallion.set_look({send_report.OK: "check", send_report.WARN: "warning"}.get(tone, "alert"),
                                {send_report.OK: "ok", send_report.WARN: "warn"}.get(tone, "error"))
        self.check_anim.setVisible(tone == send_report.OK)
        self._fill_machine_steps(rep)
        self.machine_box.setVisible(rep.ok > 0 and ok_run)
        self.banner_title.setText(title)
        self.banner_text.setText(send_report.subline(rep))
        rows = send_report.rows(rep)
        self.results.setRowCount(len(rows))
        for r, row in enumerate(rows):
            status = QLabel(f"{row.symbol}  {row.status}")
            status.setProperty("role", "tone")
            status.setProperty("tone", row.tone)
            status.setContentsMargins(style.SP_M, style.SP_XS, style.SP_M, style.SP_XS)
            self.results.setCellWidget(r, R_STATUS, status)
            res = rep.results[r]
            extra = " · ".join(x for x in (human_size(res.size) if res.size else "",
                                           ("+ " + ", ".join(res.companions_sent)) if res.companions_sent else "") if x)
            for col, text in ((R_TITLE, row.title), (R_FILE, row.file + (f"\n{extra}" if extra else ""))):
                self.results.setItem(r, col, QTableWidgetItem(text))
            detail = " ".join(x for x in (row.explanation, *("⚠ " + w for w in row.warnings)) if x) or "—"
            item = QTableWidgetItem(detail)
            item.setToolTip(detail)
            self.results.setItem(r, R_DETAIL, item)
        self.results.resizeColumnsToContents()
        self.results.horizontalHeader().setSectionResizeMode(R_DETAIL, QHeaderView.ResizeMode.Stretch)
        _pad_rows(self.results, 8)
        shown = sum(self.results.rowHeight(i) for i in range(min(len(rows), 4)))   # jusqu'à 4 lignes sans défiler
        self.results.setMinimumHeight(self.results.horizontalHeader().height() + shown + 4)
        self.results.setVisible(bool(rows))
        self.report_view.setPlainText(send_report.technical(rep))
        self.copy_btn.setText(tr("Copier"))
        self._verify_on_key(rep)
        self.retry_btn.setVisible(bool(send_report.retryable(rep)))
        self.pages.setCurrentWidget(self.report_page)
        self.close_btn.setDefault(True)
        self._sync_machine()
        self._fit_buttons()
        if tone == send_report.OK:
            self.check_anim.start()
        elif tone == send_report.ERROR:
            shake(self.medallion)

    def _end_send_ui(self) -> None:
        self.send_medallion.stop_pulse()
        self.cancel_box.setVisible(False)
        self.progress_box.setVisible(False)

    def _fit_buttons(self) -> None:
        """Boutons jamais tronqués : largeur minimale = largeur nécessaire au libellé courant."""
        for b in (self.send_btn, self.cancel_btn, self.colors_btn, self.close_btn, self.retry_btn, self.files_btn,
                  self.report_files_btn, self.cancel_yes_btn, self.cancel_no_btn):
            b.setMinimumWidth(0)
            b.setMinimumWidth(b.sizeHint().width())

    def _toggle_details(self, on: bool) -> None:
        self.details_btn.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        self.report_view.setVisible(on)
        self.copy_btn.setVisible(on)

    def _copy_details(self) -> None:
        QApplication.clipboard().setText(self.report_view.toPlainText())
        self.copy_btn.setText(tr("Copié ✓"))

    # --- vérification après l'envoi : la clé liste-t-elle bien ce qui a été envoyé ? ----------------------
    def _verify_on_key(self, rep: t.TransferReport) -> None:
        names = [n for r in rep.results if r.status == t.ST_OK
                 for n in (r.machine_name, *(t.companion_name(r.machine_name, k) for k in r.companions_sent))]
        check = bool(names) and self._ctx.dongle.url is not None
        self.verify_label.setVisible(check)
        if not check:
            return
        self._set_verify(tr("Vérification sur la clé…"), "neutral")
        ctx = self._ctx

        def job(_c):
            client = ctx.dongle.make_client()
            try:
                return key_files.presence(client.files(), names)
            finally:
                client.close()

        ctx.runner.submit(job, key="send-verify", on_result=lambda res, r=rep: self._verified(r, res),
                          on_error=lambda _m, r=rep: self._verified(r, None))

    def _verified(self, rep: t.TransferReport, res: tuple[list[str], list[str]] | None) -> None:
        if rep is not self.report:                       # un nouvel envoi a commencé entre-temps
            return
        if res is None:
            self._set_verify(tr("Vérification impossible : la clé ne répond plus. Contrôlez avec « Voir le contenu "
                                "de la clé »."), "warn")
            return
        present, missing = res
        if missing:
            self._set_verify(tr("⚠ Absent de la clé malgré l'envoi : {names}. Réessayez.", names=", ".join(missing)), "error")
        else:
            self._set_verify(tr("✓ Vérifié sur la clé : {files}.",
                                files=trn(len(present), "{n} fichier présent", "{n} fichiers présents")), "ok")

    def _set_verify(self, text: str, tone: str) -> None:
        self.verify_label.setText(text)
        self.verify_label.setProperty("tone", tone)
        _repolish(self.verify_label)

    def retry(self) -> bool:
        """Retour à la vérification avec seulement les motifs en échec, incertains ou annulés."""
        rep = self.report
        if rep is None or self._sending:
            return False
        again = {id(r.source) for r in send_report.retryable(rep)}
        if not again:
            return False
        for it in self.plan:
            (self._skip.discard if id(it.source) in again else self._skip.add)(id(it))
        self.report = None
        self._reset_send_page()
        self.pages.setCurrentWidget(self.send_page)
        self.send_btn.setDefault(True)
        self._load_remote()                               # noms et conflits relus : la clé a pu changer
        return True

    def _reset_send_page(self) -> None:
        self._end_send_ui()
        self.cancel_btn.setText(tr("Annuler"))
        self.table.setEnabled(True)
        self.check_panel.setEnabled(True)
        self.long_box.setEnabled(True)
        self.colors_btn.setEnabled(True)
        self.progress_box.setVisible(False)

    def _on_failed(self, text: str) -> None:
        if not self._sending:
            return
        self._sending = False
        self._reset_send_page()
        self._sync_stepper()
        self._refresh()
        self.block_label.setText(tr("Envoi interrompu : {error}", error=text))
        self.block_label.setProperty("tone", "error")
        _repolish(self.block_label)

    # --- fermeture -----------------------------------------------------------------------------------
    def reject(self) -> None:
        if self._sending:
            self.cancel_box.setVisible(True)
            self.cancel_no_btn.setFocus()               # « Continuer » par défaut : l'annulation reste voulue
            self._fit_buttons()
            return
        self._disconnect()
        super().reject()

    def _confirm_cancel(self) -> None:
        self.cancel_box.setVisible(False)
        self._ctx.sender.cancel()

    def closeEvent(self, e) -> None:
        if self._sending:
            e.ignore()
            self.reject()
            return
        self._disconnect()
        super().closeEvent(e)

    def done(self, r: int) -> None:
        if not self._sending:
            self._disconnect()
        super().done(r)

    def _disconnect(self) -> None:
        if getattr(self, "_disconnected", False):
            return
        self._disconnected = True
        s = self._ctx.sender
        for sig, slot in ((s.progress, self._on_progress), (s.finished, self._on_finished),
                          (s.failed, self._on_failed), (self._ctx.dongle.state_changed, self._on_dongle)):
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass


class _Fail:
    def __init__(self, msg: str) -> None:
        self.problems = [msg]
        self.status = None
        self.remote: list = []
