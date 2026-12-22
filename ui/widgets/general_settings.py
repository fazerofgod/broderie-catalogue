"""Réglages généraux : apparence, barre latérale, image de la machine, simulation, démarrage."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QRadioButton, QScrollArea, QVBoxLayout, QWidget)

from core import autotags, deps, nuancier, vision
from core.i18n import tr, trn
from core.formats.registry import FORMATS, KEY_MACHINE_FORMAT, machine_format
from core.repos import TagRepo
from ui import dialogs, style
from ui.autotag_service import sensitivities
from ui.context import AppContext
from ui.startup import KEY_HIDE_IF_OK
from ui.theme.controller import AUTO, JOUR, NUIT
from ui.widgets.fit_list import FitList
from ui.widgets.machine_card import KEY_IMAGE
from ui.widgets.settings.language import LanguageWidget
from ui.widgets.sidebar import BLOCKS
from ui.widgets.switch import Switch

def theme_labels() -> tuple:
    return ((JOUR, tr("Atelier de jour")), (NUIT, tr("Atelier feutré")), (AUTO, tr("Système")))


def theme_hints() -> dict:
    return {JOUR: tr("Fond clair et net, lisible en pleine lumière."),
                   NUIT: tr("Tons sombres adoucis, reposants le soir."),
                   AUTO: tr("Suit l'apparence de macOS.")}


def image_filter() -> str:
    return tr("Images (*.png *.jpg *.jpeg *.webp)")


def _caption(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setProperty("role", "caption")
    return lab


class GeneralSettings(QWidget):
    machine_image_changed = Signal()
    timing_changed = Signal()               # Réglages › Machine › Temps de broderie

    def __init__(self, ctx: AppContext, theme=None, sidebar=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx, self._theme, self._sidebar = ctx, theme, sidebar
        self.theme_radios: dict[str, QRadioButton] = {}
        self.block_switches: dict[str, Switch] = {}
        self.sens_radios: dict[str, QRadioButton] = {}
        self.sections: dict[str, QWidget] = {}        # titre -> bloc ; la fenêtre Réglages les répartit par section

        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(8)
        self._build_theme(lay)
        self._build_language(lay)
        self._build_sidebar(lay)
        self._build_autotags(lay)
        self._build_machine(lay)
        self._build_spools(lay)
        self._build_simulation(lay)
        self._build_startup(lay)
        lay.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(body)
        style.name(scroll, tr("Réglages généraux"))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

    # --- sections --------------------------------------------------------------
    def _section(self, lay: QVBoxLayout, title: str) -> QWidget:
        box = QWidget()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(0, 8, 0, 8)
        bl.setSpacing(6)
        bl.addWidget(_caption(tr(title)))        # `title` reste la clé (française) de `self.sections`
        lay.addWidget(box)
        self.sections[title] = box
        return box

    def _build_theme(self, lay: QVBoxLayout) -> None:
        self.theme_section = self._section(lay, "Apparence")
        group = QButtonGroup(self)
        for mode, text in theme_labels():
            r = QRadioButton(text)
            style.name(r, tr("Apparence : {label}", label=text))
            group.addButton(r)
            self.theme_section.layout().addWidget(r)
            self.theme_radios[mode] = r
            r.clicked.connect(lambda _c=False, m=mode: self._theme and self._theme.set_mode(m))
        self.theme_group = group
        self.theme_hint = style.secondary_label(theme_hints()[JOUR])
        self.theme_section.layout().addWidget(self.theme_hint)
        if self._theme is None:
            self.theme_section.hide()
            return
        self._sync_theme()
        self._theme.changed.connect(self._sync_theme)

    def _build_language(self, lay: QVBoxLayout) -> None:
        self.language = LanguageWidget(self._ctx)
        lay.addWidget(self.language)
        self.sections["Langue"] = self.language

    def _sync_theme(self, *_a) -> None:
        self.theme_hint.setText(theme_hints()[self._theme.mode])
        r = self.theme_radios.get(self._theme.mode)
        if r is not None and not r.isChecked():
            r.setChecked(True)

    def _build_sidebar(self, lay: QVBoxLayout) -> None:
        self.sidebar_section = self._section(lay, "Barre latérale")
        for sid, title in BLOCKS:
            sw = Switch(tr(title))
            style.name(sw, tr("Afficher le bloc {title}", title=tr(title)))
            self.block_switches[sid] = sw
            self.sidebar_section.layout().addWidget(sw)
            sw.toggled.connect(lambda on, s=sid: self._sidebar and self._sidebar.set_shown(s, on))
        row = QHBoxLayout()
        self.show_all_btn = QPushButton(tr("Tout réafficher"))
        self.show_all_btn.setAutoDefault(False)
        style.name(self.show_all_btn, tr("Réafficher tous les blocs de la barre latérale"))
        self.show_all_btn.clicked.connect(self._show_all)
        row.addWidget(self.show_all_btn)
        row.addStretch(1)
        self.sidebar_section.layout().addLayout(row)
        if self._sidebar is None:
            self.sidebar_section.hide()
            return
        self._sync_blocks()
        self._sidebar.blocks_changed.connect(self._sync_blocks)

    def _shown(self, sid: str) -> bool:
        try:
            return self._sidebar.is_shown(sid)
        except KeyError:                 # bloc pas (encore) ajouté à la barre latérale
            return True

    def _sync_blocks(self) -> None:
        for sid, sw in self.block_switches.items():
            on = self._shown(sid)
            if sw.isChecked() != on:
                sw.blockSignals(True)
                sw.setChecked(on)
                sw.blockSignals(False)
                sw.update()

    def _show_all(self) -> None:
        for sid, _t in BLOCKS:
            self._sidebar.set_shown(sid, True)
        self._sync_blocks()

    # --- tags automatiques -----------------------------------------------------
    def _build_autotags(self, lay: QVBoxLayout) -> None:
        auto = self._ctx.autotag
        sec = self._section(lay, "Tags automatiques")
        sl = sec.layout()
        self.autotag_switch = Switch(tr("Analyser les motifs pour proposer des tags"))
        style.name(self.autotag_switch, tr("Analyser les motifs pour proposer des tags"))
        self.autotag_switch.setChecked(auto.enabled)
        self.autotag_switch.toggled.connect(self._on_autotag)
        sl.addWidget(self.autotag_switch)
        sl.addWidget(style.secondary_label(
            tr("L'analyse se fait sur cet ordinateur : rien n'est envoyé sur Internet. Les tags proposés ont un "
               "contour en pointillés : cliquez dessus pour les valider.")))
        sl.addWidget(QLabel(tr("Sensibilité")))
        group = QButtonGroup(self)
        for key, text in sensitivities():
            r = QRadioButton(text)
            style.name(r, tr("Sensibilité : {label}", label=text))
            group.addButton(r)
            sl.addWidget(r)
            self.sens_radios[key] = r
            r.clicked.connect(lambda _c=False, k=key: self._on_sensitivity(k))
        self.sens_group = group
        self.sens_radios[auto.sensitivity].setChecked(True)
        sl.addWidget(style.secondary_label(
            tr("Prudente : moins de tags, plus fiables. Large : davantage de tags, plus d'erreurs. S'applique aux "
               "prochaines analyses ; « Rescanner » l'applique aux motifs déjà analysés.")))
        row = QHBoxLayout()
        self.autotag_run_btn = QPushButton(tr("Rescanner"))
        self.autotag_run_btn.setAutoDefault(False)
        style.name(self.autotag_run_btn, tr("Rescanner les tags automatiques"))
        self.autotag_run_btn.clicked.connect(self.rerun_autotags)
        self.autotag_clear_btn = QPushButton(tr("Effacer les tags auto non confirmés"))
        self.autotag_clear_btn.setAutoDefault(False)
        style.name(self.autotag_clear_btn, tr("Effacer les tags automatiques non confirmés"))
        self.autotag_clear_btn.clicked.connect(self.clear_autotags)
        row.addWidget(self.autotag_run_btn)
        row.addWidget(self.autotag_clear_btn)
        row.addStretch(1)
        sl.addLayout(row)
        self.autotag_count = QLabel()
        self.autotag_count.setProperty("role", "secondary")
        style.name(self.autotag_count, tr("Nombre de tags à valider"))
        sl.addWidget(self.autotag_count)
        self._build_activity(sl)
        # méthodes liées et non lambdas : Qt les déconnecte quand ce panneau est détruit
        for sig in (auto.started, auto.finished, auto.failed, auto.changed):
            sig.connect(self.refresh_autotags)
        auto.progress.connect(self._autotag_progress)
        auto.card_done.connect(self._activity_done)
        auto.card_started.connect(self._activity_start)
        auto.started.connect(self._activity_reset)
        self.refresh_autotags()
        self._activity_reset()

    # --- activité de l'analyse (en direct) ---------------------------------------
    def _build_activity(self, sl: QVBoxLayout) -> None:
        cap = QLabel(tr("Activité de l'analyse"))
        cap.setProperty("role", "strong")
        sl.addWidget(cap)
        row = QHBoxLayout()
        self.activity_image = QLabel(tr("Pas d'aperçu"))
        self.activity_image.setFixedSize(QSize(96, 96))
        self.activity_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        style.name(self.activity_image, tr("Aperçu du motif analysé"))
        col = QVBoxLayout()
        self.activity_title = QLabel()
        self.activity_title.setProperty("role", "strong")
        style.name(self.activity_title, tr("Motif analysé"))
        self.activity_result = QLabel()
        self.activity_result.setWordWrap(True)
        style.name(self.activity_result, tr("Résultat de l'analyse du motif"))
        col.addWidget(self.activity_title)
        col.addWidget(self.activity_result)
        col.addStretch(1)
        row.addWidget(self.activity_image)
        row.addLayout(col, 1)
        sl.addLayout(row)
        self.activity_history = FitList()                # hauteur = lignes présentes (historique borné)
        self.activity_history.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.activity_history.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.activity_history.setMaximumHeight(240)      # plafond (~8 lignes) : 30 lignes défilent au-delà
        style.name(self.activity_history, tr("Historique des derniers motifs analysés"))
        sl.addWidget(self.activity_history)

    @staticmethod
    def _place(pairs) -> str:
        return ", ".join(f"{f} › {n}" if f else n for n, f in pairs)

    def _activity_text(self, ev: dict) -> tuple[str, str, bool]:
        """(résultat détaillé, ligne d'historique, erreur?) d'un événement « done »."""
        name, placed = ev["title"], self._place(ev["placed"])
        if ev["error"]:
            return (tr("Une erreur est survenue. Réessayez, ou relancez l'application si elle persiste. ({error})", error=ev["error"]),
                    tr("⚠ {name} : erreur {error}", name=name, error=ev["error"]), True)
        lines = []
        if ev["found"]:
            k, fr, fam, sc = ev["found"][0]
            lines.append(tr("Reconnu : {tag} ({family}) · confiance {pct} %", tag=fr, family=fam,
                            pct=round(autotags.vision_confidence(sc) * 100)))
        elif ev["best"] and ev["best"][3]:
            lines.append(tr("Motif jugé abstrait (dentelle, cadre…) : pas de tag visuel"))
        elif ev["best"]:
            fr, fam, sc, _n = ev["best"]
            why = (tr("score trop faible") if sc < vision.thresholds(self._ctx.autotag.sensitivity)[0]
                   else tr("trop proche d'une autre famille"))
            lines.append(tr("Rien de retenu · meilleure piste : {tag} ({family}), {why}", tag=fr, family=fam, why=why))
        elif ev["note"]:
            lines.append(tr("Pas d'analyse visuelle ({note})", note=ev["note"]))
        lines.append(tr("Placé dans : {placed}", placed=placed) if placed else tr("Aucun tag posé"))
        hist = (tr("✓ {name} → {placed}", name=name, placed=placed) if placed
                else tr("– {name} : rien de reconnu", name=name))
        return "\n".join(lines), hist, False

    def _show_event(self, ev: dict | None, *, running: bool) -> None:
        err = False
        if ev is None:
            self._set_activity_image(None)
            self.activity_title.setText("")
            self.activity_result.setText(tr("Analyse en cours…") if running else tr("Aucune analyse en cours"))
        elif ev["type"] == "start":
            self._set_activity_image(None)
            self.activity_title.setText(ev["title"])
            self.activity_result.setText(tr("Analyse en cours…"))
        else:
            self.activity_title.setText(ev["title"])
            text, _h, err = self._activity_text(ev)
            self.activity_result.setText(text)
            self._set_activity_image(ev.get("image"))
        self.activity_result.setProperty("role", "error" if err else "")
        self.activity_result.style().unpolish(self.activity_result)
        self.activity_result.style().polish(self.activity_result)

    def _set_activity_image(self, img) -> None:
        if img is None:
            self.activity_image.setPixmap(QPixmap())
            self.activity_image.setText(tr("Pas d'aperçu"))
            return
        rgba = img.convert("RGBA")
        qi = QImage(rgba.tobytes(), rgba.width, rgba.height, QImage.Format.Format_RGBA8888).copy()
        self.activity_image.setPixmap(QPixmap.fromImage(qi).scaled(
            96, 96, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    def _activity_start(self, *_a) -> None:
        self._show_event(self._ctx.autotag.current, running=True)

    def _activity_done(self, ev: dict) -> None:
        self._show_event(ev, running=True)
        self._add_history(ev)

    def _add_history(self, ev: dict) -> None:
        self.activity_history.insertItem(0, self._activity_text(ev)[1])
        while self.activity_history.count() > 30:
            self.activity_history.takeItem(self.activity_history.count() - 1)

    def _activity_reset(self) -> None:
        """Ouverture / nouvelle analyse : reprend `current` et `recent` du service."""
        auto = self._ctx.autotag
        self.activity_history.clear()
        for ev in reversed(auto.recent):
            self._add_history(ev)
        cur = auto.current
        last = auto.recent[0] if auto.recent else None
        self._show_event(cur if cur is not None else last, running=auto.running)

    def showEvent(self, event) -> None:
        self.refresh_autotags()                          # les tags ont pu être confirmés ou retirés depuis
        super().showEvent(event)

    def _on_autotag(self, on: bool) -> None:
        self._ctx.autotag.set_enabled(on)
        if on:
            self._ctx.autotag.start(auto=True)          # reprend là où l'analyse s'était arrêtée
        self.refresh_autotags()

    def _on_sensitivity(self, key: str) -> None:
        self._ctx.autotag.set_sensitivity(key)

    def rerun_autotags(self) -> bool:
        """« Rescanner » : re-classe aussi les motifs déjà analysés (sensibilité courante)."""
        ok = self._ctx.autotag.start(reclassify=True)
        if not ok:
            self.autotag_count.setText(tr("Impossible pour le moment : une analyse de motifs, une conversion ou une "
                                          "analyse des tags est déjà en cours."))
        return ok

    def clear_autotags(self) -> bool:
        n = TagRepo(self._ctx.db).pending_count()
        if n == 0:
            return False
        if not dialogs.confirm(self, tr("Effacer les tags automatiques"),
                               tr("Effacer {tags} ?", tags=trn(n, "{n} tag automatique non confirmé",
                                                               "{n} tags automatiques non confirmés")),
                               tr("Les tags que vous avez confirmés ou posés vous-même sont conservés ; les tags "
                                  "automatiques que vous aviez retirés ne reviendront pas."), tr("Effacer")):
            return False
        TagRepo(self._ctx.db).clear_auto()
        self._ctx.autotag.changed.emit()
        self.refresh_autotags()
        return True

    def _autotag_progress(self, done: int, total: int) -> None:
        self.autotag_count.setText(tr("Analyse en cours : {done} / {total}", done=done, total=total))

    def refresh_autotags(self, *_a) -> None:
        auto = self._ctx.autotag
        n = TagRepo(self._ctx.db).pending_count()
        busy = auto.running
        self.autotag_run_btn.setEnabled(auto.enabled and not busy)
        self.autotag_clear_btn.setEnabled(n > 0 and not busy)
        if busy:
            done, total = auto.last
            self.autotag_count.setText(tr("Analyse en cours : {done} / {total}", done=done, total=total))
        else:
            self.autotag_count.setText(trn(n, "{n} tag à valider", "{n} tags à valider"))
        if self.autotag_switch.isChecked() != auto.enabled:
            self.autotag_switch.blockSignals(True)
            self.autotag_switch.setChecked(auto.enabled)
            self.autotag_switch.blockSignals(False)
            self.autotag_switch.update()
        r = self.sens_radios.get(auto.sensitivity)
        if r is not None and not r.isChecked():
            r.setChecked(True)

    def _build_machine(self, lay: QVBoxLayout) -> None:
        sec = self._section(lay, "Machine")
        sec.layout().addWidget(QLabel(tr("Format de fichier par défaut")))
        self.format_box = QComboBox()
        style.name(self.format_box, tr("Format de fichier par défaut de la machine"))
        for f in FORMATS.values():
            self.format_box.addItem(f"{f.ext.upper()} — {f.label}", f.ext)
        self.format_box.setCurrentIndex(self.format_box.findData(machine_format(self._ctx.settings)))
        self.format_box.currentIndexChanged.connect(
            lambda _i: self._ctx.settings.set(KEY_MACHINE_FORMAT, self.format_box.currentData()))
        fr = QHBoxLayout()
        fr.addWidget(self.format_box)
        fr.addStretch(1)
        sec.layout().addLayout(fr)
        sec.layout().addWidget(style.secondary_label(
            tr("Proposé par défaut au partage et pour « Voir la source ». L'envoi à la machine reste en EXP.")))
        sec.layout().addWidget(QLabel(tr("Image de la machine")))
        row = QHBoxLayout()
        self.image_btn = QPushButton(tr("Choisir une image…"))
        self.image_btn.setAutoDefault(False)
        style.name(self.image_btn, tr("Choisir une image de la machine"))
        self.image_btn.clicked.connect(self._choose_image)
        self.image_reset_btn = QPushButton(tr("Revenir à l'illustration"))
        self.image_reset_btn.setAutoDefault(False)
        style.name(self.image_reset_btn, tr("Revenir à l'illustration de la machine"))
        self.image_reset_btn.clicked.connect(self._reset_image)
        row.addWidget(self.image_btn)
        row.addWidget(self.image_reset_btn)
        row.addStretch(1)
        sec.layout().addLayout(row)
        self._sync_image()

    def _sync_image(self) -> None:
        self.image_reset_btn.setEnabled(bool(self._ctx.settings.get(KEY_IMAGE)))

    def _choose_image(self) -> None:
        path, _f = QFileDialog.getOpenFileName(self, tr("Choisir une image de la machine"), "", image_filter())
        if path:
            self._ctx.settings.set(KEY_IMAGE, path)
            self._sync_image()
            self.machine_image_changed.emit()

    def _reset_image(self) -> None:
        self._ctx.settings.set(KEY_IMAGE, None)
        self._sync_image()
        self.machine_image_changed.emit()

    def _build_spools(self, lay: QVBoxLayout) -> None:
        sec = self._section(lay, "Bobines")
        sec.layout().addWidget(QLabel(tr("Marque par défaut (ajout rapide)")))
        self.default_brand_box = QComboBox()
        style.name(self.default_brand_box, tr("Marque par défaut de l'ajout rapide de bobines"))
        for name, _p in nuancier.available_brands():
            self.default_brand_box.addItem(name, name)
        self.default_brand_box.setCurrentIndex(
            self.default_brand_box.findData(nuancier.default_brand(self._ctx.settings.get(nuancier.KEY_DEFAULT_BRAND))))
        self.default_brand_box.currentIndexChanged.connect(
            lambda _i: self._ctx.settings.set(nuancier.KEY_DEFAULT_BRAND, self.default_brand_box.currentData()))
        row = QHBoxLayout()
        row.addWidget(self.default_brand_box)
        row.addStretch(1)
        sec.layout().addLayout(row)

    def _build_simulation(self, lay: QVBoxLayout) -> None:
        sec = self._section(lay, "Simulation")
        self.fake_switch = Switch(tr("Mode simulation (machine et clé fictives)"))
        style.name(self.fake_switch, tr("Mode simulation"))
        self.fake_switch.setChecked(bool(self._ctx.link.fake))
        self.fake_switch.toggled.connect(self._on_fake)
        sec.layout().addWidget(self.fake_switch)
        sec.layout().addWidget(style.secondary_label(
            tr("Le catalogue reste le vôtre ; rien n'est envoyé à une vraie machine. "
               "La connexion réelle enregistrée est conservée.")))
        self._ctx.link.fake_changed.connect(self._sync_fake)

    def _on_fake(self, on: bool) -> None:
        if not self._ctx.link.set_fake(on):          # envoi en cours : refus, on remet l'état
            self._sync_fake()

    def _sync_fake(self, *_a) -> None:
        on = bool(self._ctx.link.fake)
        if self.fake_switch.isChecked() != on:
            self.fake_switch.blockSignals(True)
            self.fake_switch.setChecked(on)
            self.fake_switch.blockSignals(False)
            self.fake_switch.update()

    def _build_startup(self, lay: QVBoxLayout) -> None:
        sec = self._section(lay, "Démarrage")
        self.startup_switch = Switch(tr("Ne pas afficher à chaque lancement si tout est OK"))
        style.name(self.startup_switch, tr("Ne pas afficher à chaque lancement si tout est OK"))
        self.startup_switch.setChecked(bool(self._ctx.settings.get(KEY_HIDE_IF_OK, True)))
        self.startup_switch.toggled.connect(lambda on: self._ctx.settings.set(KEY_HIDE_IF_OK, bool(on)))
        sec.layout().addWidget(self.startup_switch)
        self.deps_auto_switch = Switch(tr("Installer automatiquement les composants manquants"))
        style.name(self.deps_auto_switch, tr("Installer automatiquement les composants manquants"))
        self.deps_auto_switch.setChecked(bool(self._ctx.settings.get(deps.KEY_AUTO_INSTALL, True)))
        self.deps_auto_switch.toggled.connect(
            lambda on: self._ctx.settings.set(deps.KEY_AUTO_INSTALL, bool(on)))
        if deps.is_frozen():                      # application figée : tout est embarqué, rien à installer
            self.deps_auto_switch.setEnabled(False)
            self.deps_auto_switch.setToolTip(tr("Les composants sont intégrés à l'application."))
        sec.layout().addWidget(self.deps_auto_switch)
