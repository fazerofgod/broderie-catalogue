"""Assistant « Configurer une nouvelle clé » : logiciel (flash), Wi-Fi écrit sur la carte, liaison.

Le mot de passe Wi-Fi n'est jamais enregistré par l'app : il part dans BERNINA.CFG, que la clé lit
puis supprime. Une surveillance unique (KeyWatch) suit la clé en continu : absente, en mode installation
(BOOT) ou démarrée avec le logiciel Broderie ; chaque page en déduit quoi brancher ou débrancher.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QFontDatabase, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QPlainTextEdit, QProgressBar, QPushButton, QRadioButton, QToolButton,
                               QVBoxLayout, QWidget, QWizard, QWizardPage)

from core import contract as c
from core import firmware_update as fu
from core import key_setup as ks
from core import mac_wifi as mw
from core.i18n import tr
from core.discovery import DEFAULT_HOSTNAME, local_private_ip
from core.logging_setup import get_logger
from ui import anim, style
from ui.context import KEY_HOSTNAME, KEY_URL, AppContext
from ui.theme import icons
from ui.theme import tokens as tk

log = get_logger("key_setup")

PAGE_INTRO, PAGE_FLASH, PAGE_WIFI, PAGE_LINK, PAGE_DONE = range(5)
STEP_OF_PAGE = {PAGE_INTRO: -1, PAGE_FLASH: 0, PAGE_WIFI: 1, PAGE_LINK: 2, PAGE_DONE: 3}
FIND_TIMEOUT_S = 90         # démarrage + connexion Wi-Fi (20 s max côté clé) + mDNS, avec marge
WATCH_MS = 1500
SLOW_S = 20                 # au-delà, l'attente silencieuse devient une aide (câble, BOOT, carte SD)
REBOOT_S = 10               # après l'installation : temps laissé à la clé pour redémarrer seule
LOCATION_WAIT_S = 60        # réponse de l'utilisateur à la demande de localisation de macOS
BAND_AUTO = "auto"


def band_choices() -> tuple:
    return ((mw.BAND_24, tr("2,4 GHz")), (mw.BAND_5, "5 GHz"), (BAND_AUTO, tr("Auto")))


def steps_text() -> str:
    return tr("Les étapes :\n"
               "1. Logiciel — clé branchée en maintenant BOOT ; l'app installe le logiciel Broderie et la clé "
               "redémarre seule (sinon : débranchez-la et rebranchez-la normalement). (Une seule fois par clé.)\n"
               "2. Wi-Fi — clé branchée normalement (disque) ; vous choisissez le réseau, l'app l'écrit sur la clé "
               "et l'éjecte ; la clé redémarre sur votre Wi-Fi.\n"
               "3. Liaison — l'app retrouve la clé sur le Wi-Fi et l'enregistre.\n"
               "4. Ensuite — clé sur la machine à broder ; « Envoyer vers ma machine » dans l'app.")


def update_app_text() -> str:
    return tr("La clé tourne normalement : pour la mettre à jour, débranchez-la, maintenez BOOT en la "
                         "rebranchant")


# Parcours guidé de la mise à jour par USB : chaque étape est validée par l'état USB détecté, jamais par un clic.
def update_steps() -> tuple:
    return (tr("Débranchez la clé"), tr("Maintenez le bouton BOOT et rebranchez la clé"),
                    tr("Relâchez BOOT : installation en cours"), tr("Redémarrage de la clé"),
                    tr("Vérification de la version"))


def update_todo() -> dict:
    return {1: tr("Débranchez la clé"), 2: tr("Maintenez le bouton BOOT et rebranchez la clé"),
                   3: tr("Relâchez BOOT : installation en cours"), 4: tr("Redémarrage de la clé…"),
                   5: tr("Vérification de la version…"), 6: tr("C'est fait : cliquez sur Continuer")}


BOOT_WAIT_S, REBOOT_WAIT_S, VERIFY_WAIT_S = 120, 60, 20     # délais avant message d'aide


def mdns_name(host: str) -> str:
    host = host.strip().lower()
    return host if host.endswith(".local") else host + ".local"


def _label(text: str = "") -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(True)
    return lab


def _fail(label: QLabel, text: str) -> None:
    """Erreur visible (et journalisée : le journal est la seule trace si l'utilisateur ferme l'assistant)."""
    log.warning("Configuration de la clé : %s", text)
    label.setText("⚠ " + text)


def _row(*widgets) -> QHBoxLayout:
    row = QHBoxLayout()
    for w in widgets:
        row.addWidget(w)
    row.addStretch(1)
    return row


class _Hint(QLabel):
    """Aide discrète sous un champ, masquée quand elle est vide (pas de trou dans le formulaire)."""

    def __init__(self) -> None:
        super().__init__()
        self.setWordWrap(True)
        self.setProperty("role", "secondary")
        self.setVisible(False)

    def setText(self, text: str) -> None:                               # noqa: N802
        super().setText(text)
        self.setVisible(bool(text))


def _field_row(form: QFormLayout, label: str, first: QWidget | QHBoxLayout, *below: QWidget) -> None:
    """Ligne de formulaire « libellé : champ » + aides dessous ; libellé aligné sur le champ, pas sur le bloc.
    (Une aide qui passe à la ligne, seule dans une ligne de QFormLayout, y réserve bien trop de hauteur.)"""
    box = QVBoxLayout()
    box.setContentsMargins(0, 0, 0, 0)
    box.setSpacing(3)
    if isinstance(first, QHBoxLayout):
        box.addLayout(first)
        ref = first.itemAt(0).widget()              # layout pas encore actif : sa taille idéale vaut 0
    else:
        box.addWidget(first)
        ref = first
    for w in below:
        box.addWidget(w)
    lab = QLabel(label)
    lab.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    lab.setFixedHeight(ref.sizeHint().height())          # hauteur du champ, pas du bloc : centré sur le champ
    form.addRow(lab, box)


def _section(text: str) -> QLabel:
    """Titre de section (gras)."""
    lab = QLabel(text)
    f = lab.font()
    f.setBold(True)
    lab.setFont(f)
    return lab


def _todo(text: str) -> QLabel:
    """Consigne de manipulation, mise en avant."""
    lab = _label(text)
    lab.setProperty("role", "strongSmall")
    return lab


class KeyWatch(QObject):
    """État USB de la clé (ks.BOOT / APP / NONE) et ses volumes, relus toutes les WATCH_MS."""
    changed = Signal()

    def __init__(self, ctx: AppContext, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.state: str | None = None          # None : pas encore lu
        self.volumes: list = []
        self.want_fw = False                   # lire aussi la version annoncée par USB (étape « Vérification »)
        self.firmware: str | None = ""         # "" : pas encore lue ; None : non annoncée
        self.paused = False                    # écriture sur la carte en cours : ne pas lire les disques
        self._busy = False
        self.timer = QTimer(self)
        self.timer.setInterval(WATCH_MS)
        self.timer.timeout.connect(self.poll)

    def start(self) -> None:
        self.timer.start()
        self.poll()

    def stop(self) -> None:
        self.timer.stop()

    def poll(self) -> None:
        if self._busy or self.paused:
            return
        self._busy = True

        def job(_tc):
            st = ks.usb_state()
            return (st, ks.find_key_volumes() if st == ks.APP else [],
                    ks.usb_firmware() if self.want_fw and st == ks.APP else "")

        def got(res) -> None:
            self.state, self.volumes, self.firmware = res
            self.changed.emit()

        self._ctx.runner.submit(job, key="ks-watch", on_result=got,
                                on_finished=lambda: setattr(self, "_busy", False))


class _Page(QWizardPage):
    """Page dont « Continuer » attend la fin de son action."""

    def __init__(self, ctx: AppContext, watch: KeyWatch, title: str, subtitle: str) -> None:
        super().__init__()
        self._ctx = ctx
        self.watch = watch
        self.done = False
        self.setTitle(title)
        self.setSubTitle(subtitle)
        watch.changed.connect(self._watched)

    def isComplete(self) -> bool:                                       # noqa: N802
        return self.done

    def set_done(self, on: bool) -> None:
        self.done = on
        self.completeChanged.emit()

    def _watched(self) -> None:
        if self.wizard() is not None and self.wizard().currentPage() is self:
            self.on_state(self.watch.state)

    def on_state(self, state: str | None) -> None:
        pass


class IntroPage(_Page):
    def __init__(self, ctx: AppContext, watch: KeyWatch) -> None:
        super().__init__(ctx, watch, tr("Configurer une nouvelle clé"),
                         tr("La clé LILYGO T-Dongle-S3 se branche sur la machine comme une clé USB et reçoit les "
                            "motifs envoyés depuis l'app par Wi-Fi."))
        self.done = True
        self.update_mode = False                # ouvert pour mettre à jour : jamais « Wi-Fi seulement » d'office
        self._chosen = False                    # clic de l'utilisateur (même sur l'option cochée) : plus de présélection
        self.fresh = QRadioButton(tr("Installer le logiciel Broderie (nouvelle clé, ou mise à jour)"))
        self.wifi_only = QRadioButton(tr("Le logiciel Broderie est déjà installé : régler seulement le Wi-Fi"))
        self.fresh.setChecked(True)
        self.state_label = _todo(tr("Recherche de la clé…"))
        style.name(self.state_label, tr("État de la clé"))
        lay = QVBoxLayout(self)
        lay.addWidget(_label(
            tr("Il vous faut : la clé avec sa carte microSD (FAT32) insérée dans son connecteur USB ; le nom et le "
               "mot de passe de votre Wi-Fi (2,4 GHz) ; ce Mac connecté à ce même Wi-Fi. Durée : 2 à 5 minutes.")))
        lay.addWidget(style.secondary_label(steps_text()))
        lay.addSpacing(6)
        lay.addWidget(self.state_label)
        lay.addWidget(self.fresh)
        lay.addWidget(self.wifi_only)
        lay.addStretch(1)
        for r in (self.fresh, self.wifi_only):
            r.clicked.connect(lambda _on: setattr(self, "_chosen", True))

    def _preselect(self, radio: QRadioButton) -> None:
        if not self._chosen:
            radio.setChecked(True)

    def initializePage(self) -> None:                                   # noqa: N802
        self.on_state(self.watch.state)

    def on_state(self, state: str | None) -> None:
        if state == ks.APP:
            self.state_label.setText(tr("✓ Clé branchée : le logiciel Broderie est déjà installé. Passez au Wi-Fi, "
                                        "ou réinstallez le logiciel pour le mettre à jour."))
            if not self.update_mode:
                self._preselect(self.wifi_only)
        elif state == ks.BOOT:
            self.state_label.setText(tr("Clé branchée en mode installation (BOOT) : l'étape suivante installe le "
                                        "logiciel."))
            self._preselect(self.fresh)
        elif state == ks.NONE:
            self.state_label.setText(tr("Aucune clé branchée. Branchez-la sur ce Mac : en maintenant BOOT pour une "
                                        "nouvelle clé, normalement si le logiciel est déjà installé."))

    def nextId(self) -> int:                                            # noqa: N802
        return PAGE_FLASH if self.fresh.isChecked() else PAGE_WIFI


class StepList(QWidget):
    """Étapes de l'assistant, en ligne en haut de page : faite (coche), en cours (gras, accent), à venir (estompée)."""
    @property
    def NAMES(self) -> tuple:
        return (tr("Logiciel"), tr("Wi-Fi"), tr("Liaison"), tr("Prête"))


    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.states = ["todo"] * len(self.NAMES)
        self._icons: list[QLabel] = []
        self._texts: list[QLabel] = []
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 8)
        lay.setSpacing(10)
        lay.addStretch(1)
        for i, name in enumerate(self.NAMES):
            if i:
                lay.addWidget(style.secondary_label("›"))
            row = QHBoxLayout()
            row.setSpacing(6)
            ic, tx = QLabel(), QLabel(name)
            ic.setFixedSize(18, 18)
            row.addWidget(ic)
            row.addWidget(tx, 1)
            lay.addLayout(row)
            self._icons.append(ic)
            self._texts.append(tx)
        lay.addStretch(1)
        style.name(self, tr("Étapes de la configuration"))
        self.set_current(-1)

    def set_current(self, index: int) -> None:
        """index : étape en cours (0..3) ; -1 : aucune (accueil). Les précédentes sont faites."""
        t = tk.for_palette(QApplication.palette())
        self.states = ["done" if i < index else "current" if i == index else "todo" for i in range(len(self.NAMES))]
        for st, ic, tx in zip(self.states, self._icons, self._texts):
            name, color = {"done": ("check", t.success), "current": ("sparkle", t.accent),
                           "todo": ("clock", t.disabled)}[st]
            ic.setPixmap(icons.pixmap(name, color, 16))
            tx.setProperty("role", "steptext")
            tx.setProperty("state", st)
            tx.style().unpolish(tx)
            tx.style().polish(tx)
            tx.setAccessibleName(tr("{name} : {state}", name=tx.text(), state={"done": tr("faite"), "current": tr("en cours"),
                                                                       "todo": tr("à venir")}[st]))


class KeyGlyph(QWidget):
    """Petite illustration de la clé : corps, fiche USB et pastille d'état (halo qui pulse si attente)."""
    MODES = ("none", "boot", "app", "busy")

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.mode = "none"
        self._phase = 0.0
        self.setFixedSize(96, 44)
        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setDuration(1400)
        self._anim.setLoopCount(-1)
        self._anim.valueChanged.connect(self._tick)

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self._sync_anim()
        self.update()

    def _pulsing(self) -> bool:
        return self.mode in ("boot", "busy") and anim.enabled() and self.isVisible()

    def _sync_anim(self) -> None:
        if self._pulsing():
            if self._anim.state() != QVariantAnimation.State.Running:
                self._anim.start()
        else:
            self._anim.stop()
            self._phase = 0.0

    def _tick(self, v) -> None:
        self._phase = float(v)
        self.update()

    def showEvent(self, e) -> None:                                     # noqa: N802
        super().showEvent(e)
        self._sync_anim()

    def hideEvent(self, e) -> None:                                     # noqa: N802
        super().hideEvent(e)
        self._anim.stop()

    def paintEvent(self, _e) -> None:                                   # noqa: N802
        t = tk.for_palette(QApplication.palette())
        dot = {"none": t.disabled, "boot": t.warning, "app": t.success, "busy": t.accent}[self.mode]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(tk.qcolor(t.control_border), 1.5))
        p.setBrush(tk.qcolor(t.field))
        p.drawRect(QRectF(2, 14, 12, 16))                               # fiche USB
        p.setBrush(tk.qcolor(t.control_border))
        p.drawRect(QRectF(6, 18, 2.5, 3))
        p.drawRect(QRectF(6, 24, 2.5, 3))
        p.setBrush(tk.qcolor(t.field))
        p.drawRoundedRect(QRectF(14, 8, 66, 28), 5, 5)                  # corps
        c = QPointF(66, 22)
        if self._phase:
            halo = tk.qcolor(dot)
            halo.setAlphaF(0.45 * (1 - self._phase))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(halo)
            r = 5 + 8 * self._phase
            p.drawEllipse(c, r, r)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tk.qcolor(dot))
        p.drawEllipse(c, 5, 5)


class FlashPage(_Page):
    def __init__(self, ctx: AppContext, watch: KeyWatch) -> None:
        super().__init__(ctx, watch, tr("1. Installer le logiciel"),
                         tr("Une seule fois par clé (ou pour la mettre à jour)."))
        self._port: str | None = None       # port identifié, prêt pour l'installation
        self._seen: str | None = None       # dernier port traité (réussi ou non) : pas de nouvel essai en boucle
        self.update_mode = False            # mise à jour : une clé « APP » n'est pas un état terminé
        self._busy = False                  # identification ou installation en cours
        self._flashing = False              # installation seule
        self.installed = False              # écrit ; reste à la voir redémarrer avec le logiciel
        self._boot_s = 0.0                  # depuis l'installation : temps passé encore en mode installation
        self._unplugged = False             # depuis l'installation : la clé a disparu au moins une fois
        self._back_boot = False             # depuis l'installation : revenue en mode installation (signalé une fois)
        self._waited = 0.0
        self._last_pct = -10
        self.ustep = 0                      # mise à jour guidée : étape 1..5, 6 = terminée, 0 = pas commencée
        self._ut = 0.0                      # secondes passées dans l'étape courante
        self._warned = 0                    # étape à refaire (⚠), 0 si aucune
        self.glyph = KeyGlyph()
        self.todo = _todo("")
        style.name(self.todo, tr("À faire maintenant"))
        self.status = _label()
        style.name(self.status, tr("État de l'installation"))
        self.ready = False                  # clé identifiée : le bouton principal installe le logiciel
        self.usteps = _label()
        style.name(self.usteps, tr("Étapes de la mise à jour"))
        self.usteps.setVisible(False)
        self.retry_btn = QPushButton(tr("Réessayer"))
        self.abort_btn = QPushButton(tr("Annuler"))
        for b in (self.retry_btn, self.abort_btn):
            b.setAutoDefault(False)
            b.setVisible(False)
        self.bar = QProgressBar()
        self.bar.setVisible(False)
        style.name(self.bar, tr("Installation du logiciel"))
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse
                                             | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.details.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.details.setMinimumHeight(120)
        style.name(self.details, tr("Détails de l'installation"))
        self.copy_btn = QPushButton(tr("Copier"))
        self.copy_btn.setAutoDefault(False)
        self.copy_btn.setToolTip(tr("Copie le détail dans le presse-papiers (pour le joindre à un message)"))
        style.name(self.copy_btn, tr("Copier les détails de l'installation"))
        lay = QVBoxLayout(self)
        lay.addWidget(_section(tr("État de la clé")))
        state_row = QHBoxLayout()
        state_row.addWidget(self.glyph)
        state_row.addWidget(self.status, 1)
        lay.addLayout(state_row)
        lay.addWidget(_section(tr("À faire maintenant")))
        lay.addWidget(self.todo)
        lay.addWidget(self.usteps)
        lay.addLayout(_row(self.retry_btn, self.abort_btn))
        lay.addWidget(self.bar)
        head = QHBoxLayout()
        head.addWidget(_section(tr("Détails")))
        head.addStretch(1)
        head.addWidget(self.copy_btn)
        lay.addLayout(head)
        lay.addWidget(self.details, 1)
        self.retry_btn.clicked.connect(self._retry)
        self.abort_btn.clicked.connect(lambda: self.wizard() and self.wizard().reject())
        self.copy_btn.clicked.connect(self._copy)
        self._show_todo(None)

    def _set_ready(self, on: bool) -> None:
        """Clé identifiée : le bouton principal devient « Installer le logiciel »."""
        self.ready = on
        self.setButtonText(QWizard.WizardButton.NextButton, tr("Installer le logiciel") if on else tr("Continuer"))
        self.completeChanged.emit()

    def isComplete(self) -> bool:                                       # noqa: N802
        return self.done or self.ready

    def validatePage(self) -> bool:                                     # noqa: N802
        if self.ready:                  # « Installer le logiciel » : installe et reste sur la page
            self.install()
            return False
        return True

    def _show_todo(self, state: str | None) -> None:
        """Seule consigne affichée (une phrase par situation) + pastille de la clé."""
        if self.update_mode and self.ustep:
            self._render()
            return
        if self._flashing:
            text, mode = tr("Ne débranchez pas la clé"), "busy"
        elif self.installed:
            mode = {ks.APP: "app", ks.BOOT: "boot"}.get(state, "none")
            text = {ks.APP: tr("C'est fait : cliquez sur Continuer"),
                    ks.BOOT: tr("Le logiciel est installé. Débranchez la clé puis rebranchez-la SANS appuyer sur "
                                "BOOT — vous pouvez aussi cliquer sur Continuer")}.get(
                state, tr("Rebranchez la clé sans appuyer sur BOOT"))
        elif state == ks.APP:
            mode = "app"
            text = tr("Le logiciel Broderie est déjà sur la clé : cliquez sur Continuer "
                      "(ou rebranchez avec BOOT pour réinstaller)")
        elif state == ks.BOOT and self._port:
            mode, text = "boot", tr("Cliquez sur « Installer le logiciel »")
        else:
            mode = "boot" if state == ks.BOOT else "none"
            text = tr("Branchez la clé en maintenant le bouton BOOT")
        self.todo.setText(text)
        self.glyph.set_mode(mode)

    def _log(self, line: str) -> None:
        self.details.appendPlainText(line)

    def _copy(self) -> None:
        QApplication.clipboard().setText(self.details.toPlainText())
        self.copy_btn.setText(tr("Copié"))
        QTimer.singleShot(1500, self.copy_btn, lambda: self.copy_btn.setText(tr("Copier")))

    def initializePage(self) -> None:                                   # noqa: N802
        self._waited = 0.0
        if self.update_mode and not self._busy:
            if self.ustep in (0, 6):
                self.begin_update()
            return
        self._seen = None
        if self.watch.state == ks.BOOT:                 # clé rebranchée en mode installation : réinstallation possible
            self.installed = False
            self.set_done(False)
        if not self.installed:
            self.status.setText(tr("En attente de la clé en mode installation…"))
        self.on_state(self.watch.state)

    def _lose_port(self) -> None:
        self._port = self._seen = None
        self._set_ready(False)

    # --- mise à jour guidée -----------------------------------------------------------------------------
    def begin_update(self) -> None:
        """(Re)démarre le parcours guidé ; sans effet pendant une identification ou une installation."""
        if self._busy:
            return
        self.update_mode, self.installed = True, False
        self._port = self._seen = None
        self._warned = 0
        self.set_done(False)
        self.status.setProperty("role", "tone")
        for w in (self.usteps, self.abort_btn):
            w.setVisible(True)
        self._set_ready(False)
        for w in (self.retry_btn, self.bar):
            w.setVisible(False)
        self.watch.want_fw = False
        self._goto(1)
        self._guided(self.watch.state)

    def _say(self, text: str, tone: str = "neutral") -> None:
        self.status.setText(text)
        self.status.setProperty("tone", tone)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    def _goto(self, step: int) -> None:
        self.ustep, self._ut = step, 0.0
        if step < 5:
            self._warned = 0
        self._say("")
        self._render()

    def _render(self) -> None:
        marks = []
        for i, label in enumerate(update_steps(), 1):
            mark = "⚠" if i == self._warned else "✓" if i < self.ustep or self.ustep == 6 else "⏳"
            marks.append(f"<b>{mark} {i}. {label}</b>" if i == self.ustep else f"{mark} {i}. {label}")
        self.usteps.setText("<br>".join(marks))
        self.todo.setText(update_todo().get(self.ustep, ""))
        self.glyph.set_mode({1: "none", 2: "boot", 3: "busy" if self._flashing else "boot", 4: "busy"}.get(
            self.ustep, "app"))

    def _retry(self) -> None:
        self.retry_btn.setVisible(False)
        self.bar.setVisible(False)
        self._port = self._seen = None
        self._warned = 0
        self.watch.want_fw = False
        self._goto(1)
        self._guided(self.watch.state)

    def _guided(self, state: str | None) -> None:
        """Une étape ne se valide que sur l'état USB détecté (relu toutes les WATCH_MS)."""
        if self._busy or state is None:
            return
        self._ut += WATCH_MS / 1000
        step = self.ustep
        if step == 1:
            if state == ks.NONE:
                self._goto(2)
            elif state == ks.BOOT:                          # déjà en mode installation : étapes 1 et 2 acquises
                self._goto(3)
            else:
                self._say(update_app_text(), "warn")
        elif step == 2:
            if state == ks.BOOT:
                self._goto(3)
            elif state == ks.APP:
                self._goto(1)
                self._say(tr("La clé a démarré normalement : le bouton BOOT n'était pas maintenu. Débranchez-la et "
                             "recommencez en gardant BOOT enfoncé pendant le branchement."), "warn")
            elif self._ut >= BOOT_WAIT_S:
                self._say(tr("Toujours aucune clé en mode installation ({secs} s). Vérifiez : BOOT est "
                             "maintenu pendant le branchement ; le câble transmet les données ; la clé est branchée "
                             "directement sur le Mac plutôt que sur un hub.", secs=int(self._ut)), "warn")
        if self.ustep == 3:
            self._guided_flash(state)
        elif step == 4:
            if state == ks.APP:
                self.watch.want_fw = True
                self._goto(5)
            elif state == ks.BOOT and self._ut >= REBOOT_S or self._ut >= REBOOT_WAIT_S:
                self._say(tr("La clé n'a pas redémarré avec le logiciel : débranchez-la puis rebranchez-la SANS "
                             "appuyer sur BOOT."), "warn")
        elif step == 5:
            self._verify(state)

    def _guided_flash(self, state: str | None) -> None:
        ports = ks.serial_ports() if state == ks.BOOT else []
        if state != ks.BOOT:                                # port disparu avant l'installation : retour à ①
            if not self.retry_btn.isVisibleTo(self):        # (après une erreur, le message reste lisible)
                self._goto(1)
        elif len(ports) > 1:
            self._say(tr("Plusieurs ports série : {ports}. Débranchez les autres cartes "
                         "électroniques, puis gardez seulement la clé.", ports=", ".join(ports)), "error")
        elif ports and ports[0] != self._seen:
            self._identify(ports[0])                        # identifie la puce, puis installe tout seul

    def _verify(self, state: str | None) -> None:
        want = ks.expected_firmware()
        usb = self.watch.firmware
        if state != ks.APP or usb == "":                    # clé repartie, ou version pas encore lue
            return
        ds = self._ctx.dongle.state
        wifi = ds.status.firmware if ds.kind in ("online", "busy") and ds.status else None
        if want and want in (usb, wifi):
            self.ustep, self._warned = 6, 0
            self.watch.want_fw = False
            self._render()
            self._say(tr("✓ Logiciel de la clé à jour ({v})", v=fu.short_version(want)), "ok")
            self.set_done(True)
        elif usb:                                           # version annoncée, mais pas celle attendue
            self._warned = 5
            self._render()
            self._say(tr("La clé annonce {found} au lieu de {want} : l'installation n'a pas pris. Réessayez.",
                         found=fu.short_version(usb), want=fu.short_version(want)), "warn")
            self.retry_btn.setVisible(True)
        elif self._ut >= VERIFY_WAIT_S:                     # ni version USB, ni Wi-Fi : on ne peut pas trancher
            self._warned = 5
            self._render()
            self._say(tr("⚠ Version non vérifiable : la clé n'annonce pas sa version par USB et n'est pas jointe en "
                         "Wi-Fi. L'installation s'est terminée sans erreur ; l'étape suivante la vérifiera."), "warn")
            self.set_done(True)

    def on_state(self, state: str | None) -> None:
        if self.update_mode and self.ustep:
            self._guided(state)
            return
        if self._busy:
            return
        self._show_todo(state)
        if self.installed:
            self._after_install(state)
            return
        if state == ks.APP:
            self._lose_port()
            self.status.setText(tr("La clé est branchée normalement : le logiciel Broderie est déjà dessus."))
            if not self.done:
                self.set_done(True)
            return
        ports = ks.serial_ports() if state == ks.BOOT else []
        if len(ports) > 1:
            self._lose_port()
            _fail(self.status, tr("Plusieurs ports série : {ports}. Débranchez les autres cartes "
                                  "électroniques, puis gardez seulement la clé.", ports=", ".join(ports)))
        elif not ports:
            if self._seen:
                self.status.setText(tr("Clé débranchée. En attente de la clé en mode installation…"))
            self._lose_port()
            self._waited += WATCH_MS / 1000
            if self._waited >= SLOW_S:
                self.status.setText(tr(
                    "Toujours aucune clé en mode installation ({secs} s). Vérifiez : le bouton BOOT "
                    "est maintenu pendant le branchement ; le câble transmet les données (pas un câble de charge "
                    "seule) ; la clé est branchée directement sur le Mac plutôt que sur un hub.",
                    secs=int(self._waited)))
        elif ports[0] != self._seen:
            self._waited = 0.0
            self._identify(ports[0])

    def _identify(self, port: str) -> None:
        self._busy = True
        self._seen = port
        self.status.setText(tr("Clé repérée sur {port}, identification…", port=port))

        def ok(info: dict) -> None:
            self._port = info["port"]
            self._log(tr("Clé identifiée : {chip}, mémoire {flash}, MAC {mac}, port {port}", chip=info['chip'],
                         flash=info['flash'], mac=info['mac'], port=info['port']))
            if info["flash"] not in ("16MB", "?"):
                _fail(self.status, tr("Mémoire de {flash} au lieu de 16 Mo : ce n'est sans doute pas une "
                                      "T-Dongle-S3. L'installation reste possible, mais le logiciel peut ne pas "
                                      "démarrer.", flash=info['flash']))
            else:
                self.status.setText(tr("✓ Clé prête : {chip}, mémoire {flash}, MAC {mac}.", chip=info['chip'],
                                                flash=info['flash'], mac=info['mac']))
            self._set_ready(True)
            self._show_todo(self.watch.state)
            if self.update_mode and self.ustep == 3:
                self.install()                  # parcours guidé : pas de clic, la puce vient d'être identifiée

        def failed(text: str) -> None:
            self._log(tr("✗ Identification de {port} : {reason}", port=port, reason=text))
            _fail(self.status, text + " " + tr("(Nouvel essai automatique au prochain branchement.)"))
            self.retry_btn.setVisible(self.update_mode)

        self._ctx.runner.submit(lambda _tc: ks.identify(port), key="ks-identify", on_result=ok,
                                on_error=failed, on_finished=lambda: setattr(self, "_busy", self._flashing))

    def install(self) -> None:
        port = self._port
        if not port:
            return
        self._busy = self._flashing = True
        self.installed = False                  # réinstallation explicitement demandée ; done reste acquis
        self._set_ready(False)
        self.bar.setRange(0, 0)
        self.bar.setVisible(True)
        self._log(tr("— Installation sur {port} —", port=port))
        self._last_pct = -10
        self._show_todo(self.watch.state)

        def job(tc):
            if ks.firmware_stale():
                tc.message(tr("Préparation du logiciel (1 à 5 minutes la première fois)…"))
                tc.event(tr("$ arduino-cli compile (préparation du logiciel)"))
                ks.build_firmware(tc.event, tc.cancel)
            tc.message(tr("Installation… ne débranchez pas la clé."))
            tc.event(tr("$ esptool write-flash sur {port}", port=port))
            ks.flash(port, lambda pct: tc.progress(pct, 100), on_line=tc.event, cancel=tc.cancel)

        self._ctx.runner.submit(job, key="ks-flash", on_message=self.status.setText,
                                on_progress=self._progress, on_event=self._detail,
                                on_result=self._installed, on_error=self._failed)

    def _detail(self, line) -> None:
        """Sortie des outils ; la progression d'esptool (réécrite sur place) n'est gardée que tous les 10 %."""
        m = ks.PERCENT.search(str(line))
        if m and "Writing" in str(line):
            pct = int(float(m.group(1)))
            if pct < 100 and pct - self._last_pct < 10:
                return
            self._last_pct = pct
        self._log(str(line))

    def _progress(self, done: int, total: int, *_a) -> None:
        self.bar.setRange(0, total)
        self.bar.setValue(done)

    def _installed(self, _r) -> None:
        log.info("Logiciel de la clé installé sur %s", self._port)
        self._busy = self._flashing = False
        self.installed = True
        self._set_ready(False)                  # port encore en BOOT : le bouton redevient « Continuer »
        self.bar.setVisible(False)
        self._boot_s, self._unplugged, self._back_boot = 0.0, False, False
        self._log(tr("→ Logiciel écrit et vérifié. Redémarrage de la clé…"))
        self.status.setText(tr("✓ Logiciel installé. Redémarrage de la clé…"))
        if self.update_mode and self.ustep:
            self._goto(4)                       # mise à jour guidée : « Continuer » attend la vérification de version
        else:
            self.set_done(True)                 # écrit et vérifié : « Continuer » ne dépend plus du redémarrage
        self.on_state(self.watch.state)

    def _after_install(self, state: str | None) -> None:
        if state == ks.APP:
            self.status.setText(tr("✓ Logiciel installé et démarré (écran de la clé allumé)."))
        elif state == ks.BOOT and self._unplugged:
            # Revenue en mode installation après un redémarrage : BOOT appuyé, ou logiciel qui plante au démarrage.
            if not self._back_boot:
                self._back_boot = True
                ports = ks.serial_ports()
                self._port = self._seen = ports[0] if len(ports) == 1 else None
                self._set_ready(bool(self._port))
                _fail(self.status, tr("La clé est revenue en mode installation. Si vous n'avez pas appuyé sur BOOT en "
                                      "la rebranchant, le logiciel ne démarre pas : cliquez sur « Installer le "
                                      "logiciel » pour le réinstaller. Si cela se reproduit, envoyez le journal de "
                                      "l'app (Réglages > Diagnostic)."))
        elif state == ks.BOOT:
            self._boot_s += WATCH_MS / 1000
            if self._boot_s >= REBOOT_S:
                self.status.setText(tr("✓ Logiciel installé, mais la clé est restée en mode installation."))
        elif state == ks.NONE:
            self._unplugged = True
            self._back_boot = False
            self.status.setText(tr("✓ Logiciel installé. En attente de la clé…"))

    def _failed(self, text: str) -> None:
        self._busy = self._flashing = False
        self.bar.setVisible(False)
        self._log(f"✗ {text}")
        self.retry_btn.setVisible(self.update_mode)
        _fail(self.status, text + " " + tr("Si la clé réapparaît normalement (écran allumé), l'installation a sans "
                                           "doute réussi : « Continuer » s'activera alors."))
        still = self._port in ks.serial_ports()
        guided = self.update_mode and self.ustep    # parcours guidé : c'est « Réessayer » qui relance
        self._set_ready(still and not guided)       # même port toujours là : « Installer le logiciel » réessaie
        if not still:
            self._lose_port()
        self._show_todo(self.watch.state)


class WifiPage(_Page):
    """Réseau, fréquence, mot de passe, nom : « Reprendre celui du Mac » remplit tout et enchaîne si possible."""

    def __init__(self, ctx: AppContext, watch: KeyWatch) -> None:
        super().__init__(ctx, watch, tr("2. Wi-Fi de la maison"),
                         tr("La clé doit connaître votre Wi-Fi pour recevoir les motifs."))
        self._volume = None
        self._writing = False
        self._reading = False               # lecture du trousseau en cours
        self._waited = 0.0                  # secondes sans clé
        self._saved: list[str] | None = None    # réseaux enregistrés sur ce Mac (lus à la 1re ouverture)
        self._mac = mw.MacNetwork()         # réseau actuel du Mac ; nom masqué sans autorisation de localisation
        self._loc_then = None               # à rappeler quand macOS a répondu à la demande de localisation
        self._loc_waited = 0
        self._loc_timer = QTimer(self)
        self._loc_timer.setInterval(1000)
        self._loc_timer.timeout.connect(self._poll_location)

        self.disk = _todo("")
        style.name(self.disk, tr("Présence de la clé sur ce Mac"))

        self.ssid = QComboBox()             # réseaux enregistrés sur ce Mac, ou saisie libre
        self.ssid.setEditable(True)
        self.ssid.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.ssid.lineEdit().setPlaceholderText(tr("Choisir ou saisir le nom du réseau"))
        style.name(self.ssid, tr("Nom du réseau Wi-Fi (SSID)"))
        self.from_mac_btn = QPushButton(tr("Reprendre celui du Mac"))
        self.from_mac_btn.setAutoDefault(False)
        self.from_mac_btn.setToolTip(tr("Reprend le réseau de ce Mac et son mot de passe enregistré dans le trousseau "
                                        "(macOS demande votre autorisation), puis enregistre le tout sur la clé."))
        style.name(self.from_mac_btn, tr("Reprendre le réseau Wi-Fi et le mot de passe de ce Mac"))
        self.ssid_hint = _Hint()

        self.band_group = QButtonGroup(self)
        self.band_btns: dict[str, QToolButton] = {}
        band_row = QHBoxLayout()
        band_row.setContentsMargins(0, 0, 0, 0)
        band_row.setSpacing(0)
        for (band, text), seg in zip(band_choices(), ("left", "mid", "right")):
            b = QToolButton()
            b.setText(text)
            b.setCheckable(True)
            b.setProperty("role", "framed")
            b.setProperty("seg", seg)
            b.setMinimumSize(76, 26)
            style.name(b, tr("Fréquence {band}", band=text))
            self.band_group.addButton(b)
            self.band_btns[band] = b
            band_row.addWidget(b)
        band_row.addStretch(1)
        self.band_btns[mw.BAND_24].setChecked(True)
        self.band_btns[mw.BAND_24].setToolTip(tr("Recommandé : la clé ne capte que le 2,4 GHz"))
        self.band_btns[BAND_AUTO].setToolTip(tr("Box double bande : un seul nom pour le 2,4 et le 5 GHz"))
        self.band_hint = _Hint()

        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setPlaceholderText(tr("Obligatoire"))
        style.name(self.password, tr("Mot de passe du réseau Wi-Fi (obligatoire)"))
        self.show_pw = QCheckBox(tr("Afficher le mot de passe"))
        self.pw_hint = _Hint()
        self.hostname = QLineEdit(ctx.settings.get(KEY_HOSTNAME) or DEFAULT_HOSTNAME)
        style.name(self.hostname, tr("Nom de la clé sur le réseau"))
        self.status = _label()
        style.name(self.status, tr("État de la configuration Wi-Fi"))
        # Clé déjà reliée puis mise à jour : le flash garde la NVS, donc son Wi-Fi ; inutile de le ressaisir.
        self.keep = QCheckBox(tr("Garder le Wi-Fi déjà enregistré dans la clé"))
        self.keep.setChecked(True)
        self.keep.setVisible(False)
        style.name(self.keep, tr("Garder le Wi-Fi déjà enregistré dans la clé"))

        ssid_row = QHBoxLayout()
        ssid_row.setContentsMargins(0, 0, 0, 0)
        ssid_row.addWidget(self.ssid, 1)
        ssid_row.addWidget(self.from_mac_btn)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        form.setVerticalSpacing(10)
        _field_row(form, tr("Réseau (SSID) :"), ssid_row, self.ssid_hint)
        _field_row(form, tr("Fréquence :"), band_row, self.band_hint)
        _field_row(form, tr("Mot de passe :"), self.password, self.show_pw, self.pw_hint)
        _field_row(form, tr("Nom de la clé :"), self.hostname)
        lay = QVBoxLayout(self)
        lay.addWidget(self.disk)
        lay.addSpacing(4)
        lay.addWidget(self.keep)
        lay.addLayout(form)
        lay.addWidget(self.status)
        lay.addStretch(1)
        lay.addWidget(style.secondary_label(
            tr("2,4 GHz recommandé : la clé ne capte pas le 5 GHz. « Continuer » écrit le réseau sur la clé et "
               "l'éjecte ; elle redémarre seule.")))

        self.show_pw.toggled.connect(lambda on: self.password.setEchoMode(
            QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password))
        self.ssid.editTextChanged.connect(self._edited)
        for e in (self.password, self.hostname):
            e.textChanged.connect(self._edited)
        self.password.textEdited.connect(lambda _t: self.pw_hint.setText(""))
        self.band_group.buttonToggled.connect(lambda _b, on: on and self._band_changed())
        self.from_mac_btn.clicked.connect(self.from_mac)
        self.keep.toggled.connect(lambda _on: self._sync())

    # --- réseau du Mac ---------------------------------------------------------------------------
    def initializePage(self) -> None:                                   # noqa: N802
        if self._saved is None:
            self._saved = mw.saved_networks()
            self._read_mac()
            if self._mac.ssid is None:
                self._ask_location(self._read_mac)      # 1re fois : macOS demande, puis on relit
        self._waited = 0.0
        wiz = self.wizard()
        self.keep.setVisible(bool(self._ctx.settings.get(KEY_URL)) and wiz is not None and wiz.flash.installed)
        self.disk.setText(tr("Recherche de la clé…"))
        self._sync()
        self.on_state(self.watch.state)

    def band(self) -> str:
        return next(b for b, btn in self.band_btns.items() if btn.isChecked())

    def _read_mac(self) -> None:
        """Relit le réseau actuel du Mac ; le présélectionne si l'utilisateur n'a rien choisi."""
        self._mac = mw.current_network()
        self._fill_ssids()
        if self._mac.ssid and not self.ssid.currentText():
            self.ssid.setCurrentIndex(0)                # le réseau du Mac est en tête de liste
        if self._mac.band == mw.BAND_24:
            self.band_btns[mw.BAND_24].setChecked(True)
        self._sync()

    def _fill_ssids(self) -> None:
        """Liste : réseau du Mac en tête, puis réseaux enregistrés (sans ceux nommés 5/6 GHz en mode 2,4 GHz)."""
        text = self.ssid.currentText()
        names = [n for n in self._saved or []
                 if self.band() != mw.BAND_24 or not mw.FAST_BAND_NAME.search(n)]
        if self._mac.ssid:
            names = [self._mac.ssid] + [n for n in names if n != self._mac.ssid]
        self.ssid.blockSignals(True)                    # remplissage : ce n'est pas une saisie
        self.ssid.clear()
        self.ssid.addItems(names)
        idx = self.ssid.findText(text) if text else -1
        self.ssid.setCurrentIndex(idx)
        if idx < 0:
            self.ssid.setEditText(text)
        self.ssid.blockSignals(False)

    def _ask_location(self, then) -> bool:
        """Demande l'autorisation de localisation (seule clé du nom du réseau actuel) ; `then` à la réponse."""
        if not mw.request_location():
            return False
        self._loc_then, self._loc_waited = then, 0
        self._loc_timer.start()
        self._sync()
        return True

    def _poll_location(self) -> None:
        self._loc_waited += 1
        st = mw.location_status()
        if st == mw.LOC_UNKNOWN and self._loc_waited < LOCATION_WAIT_S:
            return
        self._loc_timer.stop()
        then, self._loc_then = self._loc_then, None
        log.info("Localisation (nom du réseau Wi-Fi) : statut %s", st)
        if then is not None:
            then()

    def from_mac(self) -> None:
        """Réseau du Mac + mot de passe du trousseau ; enregistre sur la clé et enchaîne si tout est valide."""
        if self._reading or self._writing or self.done or self._loc_then is not None:
            return
        self._read_mac()
        if self._mac.ssid:
            self.ssid.setCurrentIndex(self.ssid.findText(self._mac.ssid))
        elif not self.ssid.currentText() and self._ask_location(self._from_mac_after_location):
            return
        ssid = self.ssid.currentText()
        if not ssid:
            self.ssid_hint.setText(tr("Nom du réseau masqué par macOS (localisation non autorisée) — choisissez-le "
                                      "dans la liste."))
            self.ssid.setFocus()
            return
        self._reading = True
        self.from_mac_btn.setText(tr("Lecture du trousseau…"))
        self.pw_hint.setText(tr("macOS peut demander le mot de passe de votre session pour lire le trousseau."))
        self._sync()

        def got(pw) -> None:
            if self.ssid.currentText() != ssid:         # réseau changé entre-temps : réponse périmée
                return
            if not pw:
                log.info("Mot de passe Wi-Fi de « %s » non lu dans le trousseau", ssid)
                self.pw_hint.setText(tr("Mot de passe non récupérable automatiquement — saisissez-le manuellement."))
                self.password.setFocus()
                return
            self.password.setText(pw)
            self.pw_hint.setText(tr("✓ Mot de passe repris du trousseau."))
            wiz = self.wizard()
            if self.isComplete() and wiz is not None and wiz.currentPage() is self:
                wiz.next()                              # = « Continuer » : écrit, éjecte, puis étape suivante
            elif self._volume is None:
                self.pw_hint.setText(tr("✓ Mot de passe repris du trousseau. Branchez la clé, puis « Continuer »."))

        def done() -> None:
            self._reading = False
            self.from_mac_btn.setText(tr("Reprendre celui du Mac"))
            self._sync()

        self._ctx.runner.submit(lambda _tc: mw.keychain_password(ssid), key="ks-keychain", on_result=got,
                                on_error=self.pw_hint.setText, on_finished=done)

    def _from_mac_after_location(self) -> None:
        self._read_mac()
        if self._mac.ssid:
            self.from_mac()
        else:
            self.ssid_hint.setText(tr("Nom du réseau masqué par macOS (localisation non autorisée) — choisissez-le "
                                      "dans la liste."))
            self.ssid.setFocus()

    def _band_changed(self) -> None:
        self._fill_ssids()
        self._sync()

    # --- clé et validation -----------------------------------------------------------------------
    def on_state(self, state: str | None) -> None:
        if self._writing or self.done or state is None:
            return
        vols = self.watch.volumes
        self._volume = vols[0] if state == ks.APP and len(vols) == 1 else None
        if state == ks.APP and len(vols) > 1:
            _fail(self.disk, tr("Plusieurs clés Broderie sont branchées : n'en gardez qu'une."))
        elif self._volume is not None:
            self._waited = 0.0
            self.disk.setText(tr("✓ Clé branchée (disque « {name} »).", name=self._volume.name))
        elif state == ks.APP:
            self.disk.setText(tr("⚠ Le logiciel Broderie tourne, mais la carte SD n'est pas visible. Vérifiez qu'elle "
                                 "est bien insérée et formatée en FAT32 (MBR, 32 Go max) ; l'écran de la clé affiche "
                                 "alors « PAS DE SD ». Après l'avoir remise, débranchez et rebranchez la clé."))
        elif state == ks.BOOT:
            self.disk.setText(tr("⚠ La clé est en mode installation (BOOT). Si vous venez d'installer le logiciel : "
                                 "débranchez-la, puis rebranchez-la SANS appuyer sur BOOT. Sinon, cliquez sur "
                                 "« Retour » pour installer le logiciel."))
        else:
            self._waited += WATCH_MS / 1000
            if self._waited < SLOW_S:
                self.disk.setText(tr("Branchez la clé sur ce Mac, SANS appuyer sur BOOT, carte SD insérée."))
            else:
                self.disk.setText(tr(
                    "⚠ Toujours aucune clé ({secs} s). Écran noir : le logiciel n'est pas installé "
                    "(« Retour ») ou le câble ne transmet pas les données. Branchez-la directement sur le Mac.",
                    secs=int(self._waited)))
        self._sync()

    def _error(self) -> str | None:
        # Mot de passe obligatoire ici (le contrat, miroir du firmware, accepte un réseau ouvert).
        return (c.validate_wifi(self.ssid.currentText(), self.password.text(), self.hostname.text().strip())
                or (None if self.password.text() else tr("Saisissez le mot de passe du Wi-Fi.")))

    def _keeping(self) -> bool:
        return self.keep.isVisible() and self.keep.isChecked()

    def isComplete(self) -> bool:                                       # noqa: N802
        """« Continuer » : actif dès que les champs sont valides et la clé branchée ; c'est lui qui écrit."""
        return self.done or self._keeping() or (self._error() is None and self._volume is not None and not self._writing)

    def validatePage(self) -> bool:                                     # noqa: N802
        if self.done or self._keeping():        # Wi-Fi gardé : rien à écrire, la liaison retrouve la clé
            return True
        self.write()                            # passe à l'étape suivante tout seul une fois écrit
        return False

    def _edited(self, *_a) -> None:
        if self.done and not self._writing:     # valeurs changées après l'écriture : à réécrire
            self.done = False
        self._sync()

    def _band_text(self, ssid: str) -> str:
        """Conseil de fréquence, jamais bloquant : la clé (ESP32-S3) ne capte que le 2,4 GHz."""
        band = self.band()
        if band == mw.BAND_5:
            return tr("⚠ La clé ne capte que le 2,4 GHz : elle ne se connectera pas à un réseau uniquement 5 GHz. "
                      "Préférez le réseau 2,4 GHz de votre box.")
        if band == BAND_AUTO:
            return tr("La clé utilisera la partie 2,4 GHz de ce réseau (box double bande, même nom).")
        if ssid and mw.FAST_BAND_NAME.search(ssid):
            return tr("⚠ Ce nom évoque un réseau 5 ou 6 GHz, que la clé ne capte pas. Préférez le réseau 2,4 GHz "
                      "de votre box (souvent le même nom sans suffixe).")
        if self._mac.band in (mw.BAND_5, mw.BAND_6) and (self._mac.ssid is None or ssid == self._mac.ssid):
            return tr("⚠ Votre Mac est connecté en {band} GHz : la clé ne capte que le 2,4 GHz. Si votre "
                      "box diffuse ce nom aussi en 2,4 GHz, c'est bon ; sinon choisissez le réseau 2,4 GHz.",
                      band=self._mac.band)
        return ""

    def _sync(self) -> None:
        err = self._error()
        self.completeChanged.emit()
        busy = self._reading or self._writing or self._loc_then is not None
        self.from_mac_btn.setEnabled(not busy and not self.done and not self._keeping())
        for w in (self.ssid, self.password, self.show_pw, self.hostname, *self.band_btns.values()):
            w.setEnabled(not self._keeping())
        ssid = self.ssid.currentText()
        ask_loc = tr("Autorisez la localisation dans la fenêtre de macOS : c'est ainsi que macOS "
                     "laisse lire le nom de votre réseau.")
        current = tr("Réseau actuel de ce Mac.")
        fix = tr("À corriger : {err}", err="")
        if self._loc_then is not None:
            self.ssid_hint.setText(ask_loc)
        elif ssid and ssid == self._mac.ssid:
            self.ssid_hint.setText(current)
        elif ssid or self.ssid_hint.text() in (ask_loc, current):
            self.ssid_hint.setText("")
        self.band_hint.setText(self._band_text(ssid))
        if ssid and err:
            self.status.setText(tr("À corriger : {err}", err=err))
        elif self.status.text().startswith(fix.strip()):
            self.status.setText("")             # les autres messages (échec d'écriture) restent

    def write(self) -> None:
        vol = self._volume
        if self._error() or vol is None or self._writing:
            return
        ssid, pw, host = self.ssid.currentText(), self.password.text(), self.hostname.text().strip()
        self._writing = True
        self.watch.paused = True
        self._sync()
        self.status.setText(tr("Enregistrement sur la clé…"))

        def job(_tc):
            ks.write_wifi_config(vol, ssid, pw, host)
            try:
                ks.eject(vol)
            except ks.SetupError:
                return False                    # écrit mais pas éjecté : la clé le lira au rebranchement
            return True

        def ok(ejected) -> None:
            log.info("Wi-Fi « %s » écrit sur la clé (éjectée : %s)", ssid, ejected)
            self._ctx.settings.set(KEY_HOSTNAME, host)
            self.password.clear()               # jamais conservé (avant done : pas de « à réécrire »)
            self.show_pw.setChecked(False)
            self._writing = False
            self.watch.paused = False
            self.set_done(True)
            if ejected:
                self.disk.setText(tr("✓ Clé éjectée : elle redémarre. Laissez-la branchée."))
                self.status.setText(tr("✓ Réseau « {ssid} » enregistré sur la clé.", ssid=ssid))
            else:
                _fail(self.disk, tr("Réseau écrit, mais le Mac n'a pas pu éjecter la clé (un programme l'utilise). "
                                    "Débranchez-la puis rebranchez-la (sans BOOT) : elle lira le réseau à son "
                                    "démarrage. Cliquez ensuite sur « Continuer »."))
            if ejected and self.wizard() is not None and self.wizard().currentPage() is self:
                self.wizard().next()            # sinon on reste : le message d'éjection doit être lu

        def failed(text: str) -> None:
            self._writing = False
            self.watch.paused = False
            self._sync()
            _fail(self.status, text)            # après _sync : l'erreur prime sur les conseils de saisie

        self._ctx.runner.submit(job, key="ks-wifi", on_result=ok, on_error=failed)


class LinkPage(_Page):
    def __init__(self, ctx: AppContext, watch: KeyWatch) -> None:
        super().__init__(ctx, watch, tr("3. Relier la clé à l'app"), tr("L'app cherche la clé sur votre Wi-Fi."))
        self.url: str | None = None
        self._worker = None
        self.status = _label()
        style.name(self.status, tr("État de la recherche"))
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        style.name(self.bar, tr("Recherche de la clé"))
        self.retry_btn = QPushButton(tr("Chercher à nouveau"))
        lay = QVBoxLayout(self)
        lay.addWidget(_todo(tr("Laissez la clé branchée (sur ce Mac, ou déjà sur la machine à broder) : elle "
                               "redémarre et rejoint votre Wi-Fi ; son écran affiche alors le nom du réseau. S'il "
                               "ne change pas d'ici 10 secondes, débranchez-la et rebranchez-la sans BOOT.")))
        lay.addWidget(self.bar)
        lay.addWidget(self.status)
        lay.addLayout(_row(self.retry_btn))
        lay.addStretch(1)
        self.retry_btn.clicked.connect(self.find)

    def initializePage(self) -> None:                                   # noqa: N802
        if not self.done:
            self.find()

    def cleanupPage(self) -> None:                                      # noqa: N802
        self.stop()

    def stop(self) -> None:
        if self._worker is not None:
            self._worker.cancel()

    def find(self) -> None:
        self.retry_btn.setVisible(False)
        self.bar.setVisible(True)
        host = mdns_name(self._ctx.settings.get(KEY_HOSTNAME) or DEFAULT_HOSTNAME)
        discover, factory = self._ctx.discover, self._ctx.dongle.factory

        def job(tc):
            if local_private_ip() is None:
                raise ks.SetupError(tr("Ce Mac n'est connecté à aucun réseau local (Wi-Fi ou Ethernet) : "
                                       "connectez-le au même Wi-Fi que la clé, puis cliquez sur « Chercher à "
                                       "nouveau »."))
            start = time.monotonic()
            while not tc.cancelled and time.monotonic() - start < FIND_TIMEOUT_S:
                elapsed = int(time.monotonic() - start)
                url = discover(hostname=host, cancel=tc.cancel,
                               progress=lambda m: tc.message(tr("{msg} ({elapsed} s / {total} s)", msg=m, elapsed=elapsed,
                                                                    total=FIND_TIMEOUT_S)))
                if url:
                    client = factory(url)
                    try:
                        return url, client.status()
                    except Exception as exc:  # noqa: BLE001 - reliée quand même ; le statut sera relu
                        log.warning("Clé trouvée mais /status en échec : %s", exc)
                        return url, None
                    finally:
                        client.close()
                tc.cancel.wait(3.0)
            return None

        def done(res) -> None:
            if not res:
                _fail(self.status, tr("Clé introuvable sur le réseau après {secs} s.", secs=FIND_TIMEOUT_S)
                      + " " + ks.not_found_hint())
                return
            url, st = res
            self.url = url
            self._ctx.use_network(url)
            self.set_done(True)
            log.info("Clé reliée : %s", url)
            warnings = []
            if st is not None and not st.sd.present:
                warnings.append(tr("la clé ne voit pas sa carte SD (absente, ou pas en FAT32/MBR) : les envois "
                                   "échoueront tant qu'elle n'est pas réglée"))
            want = ks.expected_firmware()
            uptodate = st is not None and want and st.firmware == want
            if st is not None and want and st.firmware != want:
                warnings.append(tr("la clé a le logiciel « {found} » au lieu de « {want} » : "
                                   "relancez l'assistant et installez le logiciel pour la mettre à jour",
                                   found=st.firmware or tr("inconnu"), want=want))
            text = tr("✓ Clé reliée ({url}).", url=url)
            if uptodate:
                text += "\n" + tr("✓ Logiciel de la clé à jour ({v}).", v=fu.short_version(want))
            if warnings:
                log.warning("Clé reliée avec réserves : %s", " ; ".join(warnings))
                text += "\n" + tr("⚠ Attention : {warnings}.", warnings=" ; ".join(warnings))
            self.status.setText(text)

        def finished() -> None:
            self.bar.setVisible(False)
            self.retry_btn.setVisible(not self.done)

        self.status.setText(tr("Recherche de {host}…", host=host))
        self._worker = self._ctx.runner.submit(job, key="ks-find", on_message=self.status.setText,
                                               on_result=done, on_error=lambda t: _fail(self.status, t),
                                               on_finished=finished)


class DonePage(QWizardPage):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self._ctx = ctx
        self.setTitle(tr("Votre clé est prête"))
        self.summary = _label()
        lay = QVBoxLayout(self)
        lay.addWidget(self.summary)
        lay.addWidget(_label(tr(
            "Pour broder :\n"
            "1. Débranchez la clé du Mac (inutile de l'éjecter) et branchez-la sur le port USB de la machine.\n"
            "2. Dans l'app, clic droit sur un motif > « Envoyer vers ma machine » (ou glissez-le sur la "
            "machine, en bas à gauche).\n"
            "3. Le motif arrive sur la clé : ouvrez-le depuis la machine.\n\n"
            "Écran de la clé : vert = prête, orange = réception en cours, bleu = Wi-Fi à configurer.")))
        lay.addStretch(1)

    def initializePage(self) -> None:                                   # noqa: N802
        st = self._ctx.dongle.state.status
        url = self._ctx.dongle.url or ""
        extra = ""
        if st is not None and st.sd.present:          # statut pas encore reçu juste après la liaison : sans gravité
            extra = " " + tr("Place libre sur la carte : {free} Go.", free=f"{st.sd.free / 1e9:.1f}")
        self.summary.setText(tr("La clé est reliée à l'app ({url}).", url=url) + extra)


class KeySetupWizard(QWizard):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        QShortcut(QKeySequence.StandardKey.Close, self, self.close)
        self._ctx = ctx
        self.setWindowTitle(tr("Configurer une nouvelle clé"))
        self.setWizardStyle(QWizard.WizardStyle.ModernStyle)
        self.setOption(QWizard.WizardOption.NoBackButtonOnStartPage, True)
        self.setOption(QWizard.WizardOption.NoCancelButtonOnLastPage, True)
        self.setButtonText(QWizard.WizardButton.BackButton, tr("Retour"))
        self.setButtonText(QWizard.WizardButton.NextButton, tr("Continuer"))
        self.setButtonText(QWizard.WizardButton.CancelButton, tr("Fermer"))
        self.setButtonText(QWizard.WizardButton.FinishButton, tr("Terminer"))
        self.watch = KeyWatch(ctx, self)
        self.intro = IntroPage(ctx, self.watch)
        self.flash = FlashPage(ctx, self.watch)
        self.wifi = WifiPage(ctx, self.watch)
        self.link = LinkPage(ctx, self.watch)
        self.setPage(PAGE_INTRO, self.intro)
        self.setPage(PAGE_FLASH, self.flash)
        self.setPage(PAGE_WIFI, self.wifi)
        self.setPage(PAGE_LINK, self.link)
        self.setPage(PAGE_DONE, DonePage(ctx))
        self.steps = StepList()
        self.currentIdChanged.connect(self._show_steps)
        self.resize(700, 640)
        self.finished.connect(self._stop)
        self.watch.start()

    def _show_steps(self, page_id: int) -> None:
        """Une seule barre d'étapes, déplacée en tête de la page courante (Qt la retire de l'ancienne)."""
        page = self.page(page_id)
        if page is not None:
            page.layout().insertWidget(0, self.steps)
        self.steps.set_current(STEP_OF_PAGE.get(page_id, -1))

    def enter_update_mode(self) -> None:
        """Mode « mise à jour » : va (ou revient) à l'étape d'installation, sans présélection « Wi-Fi seulement »."""
        if self.flash._flashing:
            return
        self.intro.update_mode = self.flash.update_mode = True
        self.intro.fresh.setChecked(True)
        if self.currentId() != PAGE_FLASH:
            if self.currentId() != PAGE_INTRO:
                self.restart()
            self.next()
        if self.flash.ustep in (0, 6):
            self.flash.begin_update()

    def _stop(self, *_a) -> None:
        self.watch.stop()                       # le flash lui-même n'est jamais coupé : clé inutilisable sinon
        self.link.stop()

    def reject(self) -> None:
        if self.flash._flashing:                # fermer en plein flash laisserait une clé inutilisable
            self.flash.status.setText(tr("Installation en cours : ne débranchez pas la clé"))
            return
        super().reject()

    def event(self, e) -> bool:
        # Même contournement que l'assistant de démarrage : QWizard boucle sur StyleChange sous feuille de style.
        if e.type() == QEvent.Type.StyleChange:
            return QDialog.event(self, e)
        return super().event(e)


_open: KeySetupWizard | None = None


def open_key_setup(ctx: AppContext, install: bool = False) -> KeySetupWizard:
    """Ouvre (ou ramène devant) l'assistant ; `install` : directement à l'étape d'installation du logiciel. Parent : la fenêtre modale active, sinon la fenêtre principale ;
    jamais les Réglages, dont la fermeture détruirait l'assistant en plein flash."""
    global _open
    if _open is not None:
        try:
            if _open.isVisible():
                _open.raise_()
                _open.activateWindow()
                if install:
                    _open.enter_update_mode()
                return _open
        except RuntimeError:                                            # détruit entre-temps
            pass
    from PySide6.QtWidgets import QApplication, QMainWindow
    parent = QApplication.activeModalWidget()
    if parent is None or parent.metaObject().className() == "SettingsDialog":
        parent = next((w for w in QApplication.topLevelWidgets() if isinstance(w, QMainWindow)), None)
    _open = KeySetupWizard(ctx, parent)
    _open.show()
    if install:
        _open.enter_update_mode()
    return _open
