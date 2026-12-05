"""Dialogue « Envoyer vers Bernina » : liste, noms modifiables, destination, progression, rapport."""
from __future__ import annotations

import os
from urllib.parse import urlsplit

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QHBoxLayout, QHeaderView,
                               QLabel, QPlainTextEdit, QProgressBar, QPushButton, QStackedWidget, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from core import contract as c
from core import hoops, naming, spools
from core import transfer as t
from core.repos.spool_map import SpoolMapRepo
from ui import dialogs, style
from ui.link import MACHINE_NAME
from ui.widgets.color_step import KEY_COLORS_STEP, ColorStepPage, customization_summary, eligible

COL_SRC, COL_NAME, COL_SIZE, COL_ACTION, COL_CONFLICT, COL_WARN = range(6)
KEY_LONG = "long_machine_names"
KEY_HOOPS = "hoop_templates"

ACT_SEND, ACT_SKIP, ACT_SIBLING, ACT_CONVERT, ACT_CHOOSE = "send", "skip", "sibling", "convert", "choose"


def human_size(n: int) -> str:
    return f"{n} o" if n < 1024 else f"{n / 1024:.1f} Ko".replace(".", ",")


class SendDialog(QDialog):
    """Deux étapes : « Définition des couleurs » (page 0, facultative) puis confirmation et envoi (page 1)."""

    manage_spools_requested = Signal()      # « Gérer mes bobines… » (la fenêtre principale affiche le gestionnaire)

    def __init__(self, ctx, sources: list[t.SendSource], missing: list[str] | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        QShortcut(QKeySequence.StandardKey.Close, self, self.close)       # ⌘W : fenêtre secondaire seulement
        self._ctx = ctx
        self.setWindowTitle("Envoyer vers Bernina")
        self.resize(900, 600)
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
        self._pf_problems: list[str] = ["Vérification de la clé…"]
        self._loaded = False
        self._sending = False
        self._filling = False
        self.report: t.TransferReport | None = None

        # --- destination -------------------------------------------------------------------
        self.badge = QLabel()
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        style.name(self.badge, "Mode simulation : aucun fichier n'est envoyé à une vraie machine"
                   if self.simulated else "Envoi vers la clé réelle")
        url = ctx.dongle.url or ""
        host = "simulateur local" if self.simulated else (urlsplit(url).hostname or "non configurée")
        self.dest_label = QLabel(f"Destination : clé {MACHINE_NAME} ({host})")
        self.state_label = QLabel("Vérification de la clé…")
        self.state_label.setWordWrap(True)
        self.block_label = QLabel()                      # raison du blocage, juste au-dessus du bouton Envoyer
        self.block_label.setWordWrap(True)
        self.block_label.setProperty("role", "warning")
        self.block_label.setVisible(False)
        head = QHBoxLayout()
        head.addWidget(self.badge)
        head.addWidget(self.dest_label, 1)

        # --- tableau -------------------------------------------------------------------------
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Motif", "Nom sur la machine", "Taille", "Action",
                                              "Si le nom existe", "Avertissements"])
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.verticalHeader().setVisible(False)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(COL_SRC, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(COL_WARN, QHeaderView.ResizeMode.Stretch)
        for col in (COL_NAME, COL_SIZE, COL_ACTION, COL_CONFLICT):
            h.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setWordWrap(True)
        style.name(self.table, "Motifs à envoyer")
        self.table.itemChanged.connect(self._item_changed)

        self.long_box = QCheckBox("Noms longs (32 caractères au lieu de 8.3)")
        self.long_box.setChecked(self.long_names)
        self.long_box.toggled.connect(self._long_toggled)
        self.warn_box = QCheckBox("J'ai lu les avertissements et je veux envoyer quand même")
        self.warn_box.toggled.connect(self._refresh)
        self.confirm_box = QCheckBox("Je confirme que la machine ne brode pas en ce moment")
        self.confirm_box.toggled.connect(self._refresh)
        style.name(self.confirm_box, "Confirmer que la machine ne brode pas")
        self.hoop_note = style.secondary_label(t.HOOP_NOTE)
        self.missing_label = QLabel("")
        self.missing_label.setWordWrap(True)

        # --- progression et rapport --------------------------------------------------------------
        self.file_label = QLabel("")
        self.file_bar = QProgressBar()
        self.total_bar = QProgressBar()
        style.name(self.file_bar, "Progression du fichier en cours")
        style.name(self.total_bar, "Progression totale de l'envoi")
        self.report_view = QPlainTextEdit()
        self.report_view.setReadOnly(True)
        style.name(self.report_view, "Rapport d'envoi")
        self.progress_box = QWidget()
        pl = QVBoxLayout(self.progress_box)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.addWidget(self.file_label)
        pl.addWidget(self.file_bar)
        pl.addWidget(self.total_bar)
        self.progress_box.setVisible(False)
        self.report_view.setVisible(False)

        self.send_btn = QPushButton("Envoyer")
        self.send_btn.setDefault(True)
        self.cancel_btn = QPushButton("Annuler")
        self.colors_btn = QPushButton("Définir les couleurs…")
        self.colors_btn.setToolTip("Choisir les bobines et l'orientation des motifs avant l'envoi")
        style.name(self.colors_btn, "Définir les couleurs des motifs")
        self.colors_btn.clicked.connect(self.show_colors)
        self.send_btn.clicked.connect(self.start_send)
        self.cancel_btn.clicked.connect(self.reject)
        btns = QHBoxLayout()
        btns.addWidget(self.colors_btn)
        btns.addStretch(1)
        btns.addWidget(self.cancel_btn)
        btns.addWidget(self.send_btn)

        self.send_page = QWidget()
        lay = QVBoxLayout(self.send_page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(head)
        lay.addWidget(self.state_label)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.hoop_note)
        lay.addWidget(self.long_box)
        lay.addWidget(self.missing_label)
        lay.addWidget(self.warn_box)
        if not self.simulated:
            lay.addWidget(self.confirm_box)
        else:
            self.confirm_box.setVisible(False)
        lay.addWidget(self.progress_box)
        lay.addWidget(self.report_view, 1)
        lay.addWidget(self.block_label)
        lay.addLayout(btns)

        self.colors_page = ColorStepPage(ctx)
        self.colors_page.step_done.connect(self._colors_done)
        self.colors_page.cancel_requested.connect(self.reject)
        self.colors_page.manage_requested.connect(self.manage_spools_requested)
        self.colors_page.changed.connect(self._refresh)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.colors_page)          # 0 : définition des couleurs
        self.pages.addWidget(self.send_page)            # 1 : confirmation et envoi
        outer = QVBoxLayout(self)
        outer.addWidget(self.pages)

        sender = ctx.sender
        sender.progress.connect(self._on_progress)
        sender.finished.connect(self._on_finished)
        sender.failed.connect(self._on_failed)
        ctx.dongle.state_changed.connect(self._on_dongle)
        self.missing_label.setText(("Sans fichier disponible (ignorés) : " + ", ".join(self.missing))
                                   if self.missing else "")
        self.missing_label.setVisible(bool(self.missing))
        self.pages.setCurrentWidget(self.send_page)
        self._fill()
        self._load_remote()
        if ctx.settings.get(KEY_COLORS_STEP, True) and self.eligible_items():
            self.show_colors()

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
            self._pf_problems = ["Aucune clé configurée : connectez-la ou démarrez la simulation dans Réglages."]
            self._loaded = True
            self._refresh()
            return
        self._pf_problems = ["Vérification de la clé…"]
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
            src = QTableWidgetItem(f"{it.source.title}  ({os.path.basename(it.source.path)})"
                                   + (f"\n{recap}" if recap else ""))
            src.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(r, COL_SRC, src)
            name = QTableWidgetItem(it.machine_name)
            name.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsEditable | Qt.ItemFlag.ItemIsSelectable)
            name.setToolTip("Nom du fichier sur la machine (modifiable). " + (it.name_error or ""))
            self.table.setItem(r, COL_NAME, name)
            size = QTableWidgetItem(human_size(it.size))
            if it.companions:      # discret : « + INF, BMP » sous la taille ; noms distants en infobulle
                size.setText(f"{human_size(it.size)}\n+ {it.companions_label}")
                size.setToolTip("Envoyés aussi, sous le même nom, après le motif (au mieux, la clé peut les "
                                "refuser) : " + ", ".join(f"{cp.remote_name} ({human_size(cp.size)})"
                                                          for cp in it.companions))
            size.setFont(style.tabular(self.table.font()))
            size.setFlags(Qt.ItemFlag.ItemIsEnabled)
            size.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r, COL_SIZE, size)
            self._set_combo(r, COL_ACTION, self._action_combo(it))
            conf = QComboBox()
            for label, val in (("Renommer", t.RENAME), ("Remplacer", t.REPLACE), ("Ignorer", t.SKIP)):
                conf.addItem(label, val)
            conf.setEnabled(it.machine_name.casefold() in remote_names)
            conf.currentIndexChanged.connect(self._refresh)
            style.name(conf, f"Si le nom existe déjà : {it.source.title}")
            self._set_combo(r, COL_CONFLICT, conf)
            warn = QTableWidgetItem(self._warn_text(it))
            warn.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(r, COL_WARN, warn)
        self.table.blockSignals(False)
        self._filling = False
        self.table.resizeRowsToContents()
        self._refresh()

    def _set_combo(self, row: int, col: int, cb: QComboBox) -> None:
        """Le combo est centré dans une cellule (il ne s'étire pas sur toute la hauteur de la ligne)."""
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.addWidget(cb, 0, Qt.AlignmentFlag.AlignVCenter)
        self.table.setCellWidget(row, col, box)

    def combo(self, row: int, col: int) -> QComboBox | None:
        w = self.table.cellWidget(row, col)
        return w.findChild(QComboBox) if w is not None else None

    def _warn_text(self, it: t.PlanItem) -> str:
        parts = list(it.blocking) + ([it.name_error] if it.name_error else []) + list(it.warnings)
        text = " ".join(("⛔ " if i < len(it.blocking) else "⚠ ") + p for i, p in enumerate(parts)) if parts else ""
        notes = " ".join("ℹ " + n for n in it.notices)
        return " ".join(x for x in (text, notes) if x) or "—"

    def _action_combo(self, it: t.PlanItem) -> QComboBox:
        cb = QComboBox()
        style.name(cb, f"Action pour {it.source.title}")
        cb.setMinimumWidth(130)
        if it.needs_choice:
            cb.addItem("Choisir…", ACT_CHOOSE)
            if it.sibling_path:
                cb.addItem("Utiliser la variante .EXP", ACT_SIBLING)
            if t.CONVERSION_ENABLED:
                cb.addItem("Convertir en EXP (couleurs perdues)", ACT_CONVERT)
            cb.addItem("Ne pas envoyer", ACT_SKIP)
        elif it.kind == "sibling":
            cb.addItem("Variante .EXP du catalogue", ACT_SIBLING)
            cb.addItem("Ne pas envoyer", ACT_SKIP)
        elif it.kind == "convert":
            cb.addItem("Converti en EXP", ACT_CONVERT)
            cb.addItem("Ne pas envoyer", ACT_SKIP)
        else:
            cb.addItem("Envoyer", ACT_SEND)
            cb.addItem("Ne pas envoyer", ACT_SKIP)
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
            return "Envoi en cours."
        if self.report is not None:
            return "Envoi terminé."
        if not self._loaded or self._pf_problems:
            return " ".join(self._pf_problems) or "Vérification…"
        sel = self.selected_plan()
        undecided = [i for i in sel if i.needs_choice]
        if undecided:
            return f"Choisissez une action pour « {undecided[0].source.title} » ({"variante .EXP, conversion ou " if t.CONVERSION_ENABLED else "variante .EXP si elle existe, ou "}ne pas envoyer)."
        if not sel:
            return "Aucun motif à envoyer : choisissez une action pour au moins un motif."
        bad = [i for i in sel if not i.sendable]
        if bad:
            return "Certains motifs ne peuvent pas être envoyés : " + (bad[0].name_error or
                                                                       (bad[0].blocking or ["corrigez-les"])[0])
        if any(i.needs_confirmation for i in sel) and not self.warn_box.isChecked():
            return "Confirmez les avertissements pour continuer."
        if not self.simulated and not self.confirm_box.isChecked():
            return "Cochez « la machine ne brode pas » pour envoyer vers la clé réelle."
        return None

    def _sync_badge(self) -> None:
        """Badge selon l'état réel de la clé (et non selon le seul mode)."""
        if self.simulated:
            txt, role = "SIMULATION", "simbadge"
        elif self._loaded and not self._pf_problems and self._status is not None:
            txt, role = "CLÉ PRÊTE", "realbadge"
        else:
            txt, role = ("AUCUNE CLÉ" if not self._ctx.dongle.url else "CLÉ NON PRÊTE"), "mutedbadge"
        self.badge.setText(txt)
        self.badge.setProperty("role", role)
        self.badge.style().unpolish(self.badge)          # le sélecteur [role=…] est réévalué
        self.badge.style().polish(self.badge)

    def _refresh(self, *_a) -> None:
        if self._sending:
            return
        self._sync_badge()
        reason = self.block_reason()
        self.send_btn.setEnabled(reason is None)
        self.send_btn.setToolTip(reason or "")
        self.block_label.setText(reason or "")
        self.block_label.setVisible(reason is not None and self.report is None)
        if not self._loaded or self._pf_problems:
            self.state_label.setText(" ".join(self._pf_problems))
        elif self._status is not None:
            st = self._status
            free = f"{round(st.sd.free / 1048576)} Mo libres sur la carte" if st.sd.present else "carte absente"
            self.state_label.setText(f"Clé prête — {free}. " + (reason or "Prêt à envoyer."))
        any_warn = any(i.needs_confirmation for i in self.plan)
        self.warn_box.setVisible(any_warn)
        self.colors_btn.setVisible(self.report is None and bool(self.eligible_items()))

    # --- envoi -------------------------------------------------------------------------------------
    def start_send(self) -> bool:
        if self.block_reason() is not None:
            return False
        sel = self.selected_plan()
        for it in sel:
            it.confirmed = True                 # confirmé par la case (ou sans avertissement)
        if not self._ctx.sender.start(sel, self.policies(), self.long_names, self.profile):
            return False
        self._sending = True
        self.block_label.setVisible(False)
        self.colors_btn.setEnabled(False)
        self.send_btn.setEnabled(False)
        self.cancel_btn.setText("Annuler l'envoi")
        self.table.setEnabled(False)
        self.progress_box.setVisible(True)
        self.total_bar.setRange(0, 1)
        self.file_label.setText("Préparation…")
        self.state_label.setText("Envoi en cours — ne coupez pas la clé.")
        return True

    def _on_progress(self, n: int, total: int, name: str, sent: int, size: int, done: int, all_: int) -> None:
        self.file_label.setText(f"Fichier {n} / {total} : {name}")
        self.file_bar.setRange(0, max(size, 1))
        self.file_bar.setValue(sent)
        self.total_bar.setRange(0, max(all_, 1))
        self.total_bar.setValue(done)

    def _on_finished(self, rep: t.TransferReport) -> None:
        if not self._sending:
            return
        self._sending = False
        self.report = rep
        self.progress_box.setVisible(False)
        self.report_view.setPlainText(rep.text())
        self.report_view.setVisible(True)
        self.state_label.setText(rep.summary())
        self.send_btn.setVisible(False)
        self.colors_btn.setVisible(False)
        self.cancel_btn.setText("Fermer")
        self.table.setEnabled(True)
        self.table.setVisible(False)
        self.long_box.setVisible(False)
        self.warn_box.setVisible(False)
        self.confirm_box.setVisible(False)
        self.hoop_note.setVisible(False)
        self._ctx.dongle.check_now()

    def _on_failed(self, text: str) -> None:
        if not self._sending:
            return
        self._sending = False
        self.progress_box.setVisible(False)
        self.state_label.setText(f"Envoi interrompu : {text}")
        self.cancel_btn.setText("Fermer")
        self.table.setEnabled(True)
        self._refresh()

    # --- fermeture -----------------------------------------------------------------------------------
    def reject(self) -> None:
        if self._sending:
            if dialogs.confirm(self, "Envoi en cours", "Annuler l'envoi en cours ?",
                               "Le fichier en cours d'envoi sera vérifié sur la clé avant tout statut.",
                               "Annuler l'envoi", "Continuer l'envoi"):
                self._ctx.sender.cancel()
            return
        self._disconnect()
        super().reject()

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
