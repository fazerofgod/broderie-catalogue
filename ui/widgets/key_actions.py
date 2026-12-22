"""Actions sur la clé partagées par l'onglet « Clé USB » du panneau droit et Réglages › Clé.

`KeyOps` (un par contexte) porte l'état commun : opération en cours (« occupé »), nombre de motifs, dernier message ;
deux `KeyActionsWidget` d'un même contexte ne peuvent donc jamais lancer deux opérations en même temps.
Tout appel à la clé passe par ctx.runner (fil de travail) ; l'état suit les signaux du DongleService (aucun timer)."""
from __future__ import annotations

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QComboBox, QGridLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from core import key_files as kf
from core.contract import FEATURE_SCREEN
from core.i18n import tr, trn
from core.key_client import DongleError, DongleOutdated
from ui import dialogs, style
from ui.widgets.key_files_view import REBOOT_DELAY_MS
from ui.widgets.send_dialog import _repolish

def outdated_msg() -> str:
    return tr("Mettez à jour le firmware de la clé pour utiliser cette fonction.")


SLEEP_CHOICES = ((30, "30 s"), (60, "1 min"), (120, "2 min"), (300, "5 min"), (600, "10 min"))


def sleep_help() -> str:
    return tr("En veille, la clé réduit son processeur, son Wi-Fi et son écran pour moins chauffer ; elle se réveille "
              "à la première requête. Choisir un délai l'enregistre et met la clé en veille tout de suite.")


def delay_text(s: int) -> str:
    return next((t for v, t in SLEEP_CHOICES if v == s), f"{s} s")


def ops(ctx) -> "KeyOps":
    """L'objet d'état partagé du contexte (créé à la demande)."""
    if getattr(ctx, "_key_ops", None) is None:
        ctx._key_ops = KeyOps(ctx)
    return ctx._key_ops


class KeyOps(QObject):
    changed = Signal()              # état d'affichage modifié (occupé, nombre de motifs, message, état de la clé)
    content_changed = Signal()      # contenu de la clé modifié ou clé redémarrée : la page doit se relire

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self._ctx = ctx
        self.busy = False
        self.count: int | None = None           # motifs sur la clé (dernière lecture)
        self.text, self.tone = "", "neutral"
        self._was_online = False
        ctx.dongle.state_changed.connect(self._on_state)
        ctx.sender.running_changed.connect(self._on_running)
        if ctx.dongle.url is not None:
            self.refresh_count()

    # --- état ---------------------------------------------------------------------------------------------
    def _on_running(self, *_a) -> None:
        self.changed.emit()

    def _on_state(self, _st=None) -> None:
        online = self._ctx.dongle.state.kind == "online"
        if online and not self._was_online:         # la clé (re)devient joignable : le nombre de motifs est relu
            self.refresh_count()
        self._was_online = online
        self.changed.emit()

    def ready(self) -> bool:
        """Clé configurée et joignable, ni appel en cours, ni envoi / dépôt : les actions sont permises."""
        ctx = self._ctx
        return (ctx.dongle.url is not None and ctx.dongle.state.kind == "online" and not self.busy
                and not ctx.sending and not ctx.key_busy)

    def _say(self, text: str, tone: str = "neutral") -> None:
        self.text, self.tone = text, tone
        self.changed.emit()

    # --- appels à la clé (fil de travail) ---------------------------------------------------------------------
    def call(self, job, label: str, done, after=None) -> bool:
        """Lance `job(client)` hors du thread UI ; `done(résultat)` -> texte de succès ; `after()` : relecture."""
        if not self.ready():
            return False
        ctx = self._ctx
        self.busy = True
        self._say(label)

        def work(_tc):
            client = ctx.dongle.make_client()
            try:
                return job(client)
            except DongleOutdated as exc:
                raise DongleError(outdated_msg()) from exc
            finally:
                client.close()

        def ok(res):
            self._say(done(res), "ok")
            if after is not None:
                after()

        def finished():
            self.busy = False
            self.changed.emit()

        if ctx.runner.submit(work, key="key-tab", on_result=ok, on_error=lambda m: self._say(f"⚠ {m}", "error"),
                             on_finished=finished) is None:
            finished()
        return True

    def refresh_count(self) -> None:
        """Relit le nombre de motifs (silencieux en cas d'échec : l'état de la clé est déjà affiché)."""
        ctx = self._ctx
        if ctx.dongle.url is None:
            return

        def work(_tc):
            client = ctx.dongle.make_client()
            try:
                return len(kf.group_files(kf.listing(client)))
            finally:
                client.close()

        def got(n):
            self.count = n
            self.changed.emit()

        ctx.runner.submit(work, key="key-tab-count", on_result=got)

    def refresh_view(self) -> None:
        """Après une modification : sondage immédiat, relecture du nombre de motifs et de la page Relais."""
        self._ctx.dongle.check_now()
        self.refresh_count()
        self.content_changed.emit()

    def _after_reboot(self) -> None:
        self._ctx.dongle.check_now()
        QTimer.singleShot(REBOOT_DELAY_MS, self.refresh_view)

    # --- actions ---------------------------------------------------------------------------------------------
    def wake(self) -> bool:
        return self.call(lambda cl: cl.wake(), tr("Réveil de la clé…"), lambda _st: tr("✓ Clé réveillée."),
                         self._ctx.dongle.check_now)

    def sleep_now(self) -> bool:
        return self.call(lambda cl: cl.sleep(), tr("Mise en veille…"), lambda _r: tr("✓ Clé en veille."),
                         self._ctx.dongle.check_now)

    def toggle_screen(self) -> bool:
        st = self._ctx.dongle.state.status
        on = st is not None and st.screen_on is False       # écran éteint -> on l'allume, sinon on l'éteint
        return self.call(lambda cl: cl.screen(on=on), tr("Écran…"),
                         lambda _r: tr("✓ Écran allumé.") if on else tr("✓ Écran éteint."), self._ctx.dongle.check_now)

    def identify(self) -> bool:
        return self.call(lambda cl: cl.screen(identify=True), tr("Identification…"),
                         lambda _r: tr("✓ La clé clignote : repérez-la."))

    def set_delay(self, seconds: int) -> bool:
        return self.call(lambda cl: cl.sleep(seconds), tr("Réglage de la veille…"),
                         lambda _r: tr("✓ Veille automatique après {delay} ; clé en veille.", delay=delay_text(seconds)),
                         self._ctx.dongle.check_now)

    def reboot(self, parent=None) -> bool:
        if not self.ready():
            return False
        if not dialogs.confirm(parent, tr("Redémarrer la clé"), tr("Redémarrer la clé ?"),
                               tr("La clé redémarre en ~10 s ; la machine verra la carte disparaître puis revenir."),
                               tr("Redémarrer"), tr("Annuler")):
            return False
        return self.call(lambda cl: cl.reboot(), tr("Redémarrage de la clé…"), lambda _r: tr("✓ Redémarrage en cours."),
                         self._after_reboot)

    def wipe(self, parent=None) -> bool:
        if not self.ready():
            return False
        n = tr("tous les motifs") if self.count is None else trn(self.count, "{n} motif", "{n} motifs")
        if not dialogs.confirm(parent, tr("Vider la clé"), tr("Supprimer définitivement {what} de la clé ?", what=n),
                               tr("Tous les fichiers .EXP, .INF et .BMP de la carte SD de la clé seront effacés. "
                                  "Cette action est irréversible ; votre catalogue n'est pas touché."),
                               tr("Tout supprimer"), tr("Annuler")):
            return False
        return self.call(lambda cl: cl.wipe(), tr("Vidage de la clé…"),
                         lambda k: trn(k, "✓ {n} fichier supprimé.", "✓ {n} fichiers supprimés."),
                         self.refresh_view)

    def reset_wifi(self, parent=None) -> bool:
        if not self.ready():
            return False
        if not dialogs.confirm(parent, tr("Réinitialiser le Wi-Fi"), tr("Réinitialiser le Wi-Fi de la clé ?"),
                               tr("La clé oubliera le réseau Wi-Fi enregistré et redémarrera en mode point d'accès "
                                  "(réseau « Bernina-XXXX »). Ses fichiers sont conservés ; il faudra la reconfigurer "
                                  "pour la retrouver depuis ce Mac."), tr("Réinitialiser"), tr("Annuler")):
            return False
        return self.call(lambda cl: cl.reset(), tr("Réinitialisation du Wi-Fi…"),
                         lambda _r: tr("✓ Wi-Fi oublié ; la clé redémarre en point d'accès."), self._after_reboot)


class KeyActionsWidget(QWidget):
    """Une section d'actions : « usage » (contenu, veille, écran, identifier) ou « maintenance » (redémarrer, vider,
    Wi-Fi à distance + dernier message). `extras` : widgets propres à l'hôte, posés avant le message."""
    open_requested = Signal()           # « Ouvrir le contenu » (page Relais Wi-Fi USB)

    def __init__(self, ctx, section: str = "usage", extras=(), parent: QWidget | None = None,
                 with_delay: bool = True, columns: int = 0) -> None:
        """`with_delay=False` : sans le combo de veille (Réglages › Clé a déjà « Veille après » en détail).
        `columns` : boutons en grille (largeur naturelle) au lieu d'une colonne pleine largeur (panneau étroit)."""
        super().__init__(parent)
        self._ctx, self.ops = ctx, ops(ctx)
        self.section = section

        def button(text: str, slot) -> QPushButton:
            b = QPushButton(text)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False: slot())
            return b

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        o = self.ops
        if section == "usage":
            self.open_btn = button(tr("Ouvrir le contenu"), self.open_requested.emit)
            self.wake_btn = button(tr("Réveiller"), o.wake)
            self.sleep_btn = button(tr("Mettre en veille"), o.sleep_now)
            self.delay_box = self.help_label = None
            if with_delay:
                self.delay_box = QComboBox()
                for v, t in SLEEP_CHOICES:
                    self.delay_box.addItem(t, v)
                self.delay_box.setCurrentIndex(-1)
                self.delay_box.setPlaceholderText(tr("Non disponible"))
                style.name(self.delay_box, tr("Veille automatique après"))
                self.delay_box.activated.connect(self._delay_chosen)
                self.help_label = style.secondary_label(sleep_help())
            self.screen_btn = button(tr("Éteindre l'écran"), o.toggle_screen)
            self.identify_btn = button(tr("Identifier la clé"), o.identify)
            delay = (QLabel(tr("Veille automatique après")), self.delay_box, self.help_label) if with_delay else ()
            self._buttons = tuple(w for w in (self.open_btn, self.wake_btn, self.sleep_btn, self.delay_box,
                                              self.screen_btn, self.identify_btn) if w is not None)
            items = (self.open_btn, self.wake_btn, self.sleep_btn, *delay, self.screen_btn, self.identify_btn)
        else:
            self.reboot_btn = button(tr("Redémarrer la clé"), lambda: o.reboot(self))
            self.wipe_btn = button(tr("Vider la clé…"), lambda: o.wipe(self))
            self.reset_btn = button(tr("Réinitialiser le Wi-Fi…"), lambda: o.reset_wifi(self))
            self._buttons = items = (self.reboot_btn, self.wipe_btn, self.reset_btn)
        if columns and all(isinstance(w, QPushButton) for w in items):
            grid = QGridLayout()
            grid.setSpacing(6)
            for i, w in enumerate(items):
                grid.addWidget(w, i // columns, i % columns)
            grid.setColumnStretch(columns, 1)
            lay.addLayout(grid)
        else:
            for w in items:
                lay.addWidget(w)
        for w in extras:
            lay.addWidget(w)
        self._buttons += tuple(extras)
        self.status = None
        if section == "maintenance":
            self.status = QLabel()
            self.status.setWordWrap(True)
            self.status.setProperty("role", "tone")
            style.name(self.status, tr("Résultat de la dernière action sur la clé"))
            lay.addWidget(self.status)
        o.changed.connect(self._render)
        self._render()

    def _delay_chosen(self, i: int) -> None:
        self.ops.set_delay(self.delay_box.itemData(i))

    def _render(self) -> None:
        o, d = self.ops, self._ctx.dongle
        st = d.state.status
        ready = o.ready()
        for b in self._buttons:
            b.setEnabled(ready)
        if self.section == "usage":
            if self.delay_box is not None:
                known = st is not None and bool(st.sleep_after_s)
                if known:                                      # reflète le délai réglé sur la clé
                    i = self.delay_box.findData(st.sleep_after_s)
                    if i < 0:
                        self.delay_box.addItem(delay_text(st.sleep_after_s), st.sleep_after_s)
                        i = self.delay_box.count() - 1
                    self.delay_box.setCurrentIndex(i)
                else:                                          # pas de veille signalée : ni liste vide ni valeur inventée
                    self.delay_box.setCurrentIndex(-1)
                self.delay_box.setEnabled(ready and known)
                self.delay_box.setToolTip("" if known else tr("La clé ne signale pas de délai de veille automatique."))
            sleeping = st.sleeping if st is not None else None
            self.wake_btn.setEnabled(ready and sleeping is not False)
            self.sleep_btn.setEnabled(ready and sleeping is not True)
            has_screen = st is not None and FEATURE_SCREEN in st.features
            self.screen_btn.setText(tr("Éteindre l'écran") if st is None or st.screen_on is not False else tr("Allumer l'écran"))
            self.screen_btn.setEnabled(ready and has_screen)
            self.identify_btn.setEnabled(ready and has_screen)
            self.open_btn.setEnabled(d.url is not None)     # lecture seule de la page : toujours permise si configurée
        if self.status is not None:
            self.status.setText(o.text)
            self.status.setVisible(bool(o.text))         # vide : pas de ligne blanche en bas de la carte
            self.status.setProperty("tone", o.tone)
            _repolish(self.status)
