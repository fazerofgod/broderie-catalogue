"""Mise à jour du logiciel de la clé : détection à chaque état « en ligne » (aucun réseau : la version est dans
/status), annonce unique par version, rappel permanent (carte Machine, page « Relais Wi-Fi USB »)."""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from core import firmware_update as fu, key_setup
from ui import dialogs, notify
from ui.dongle_service import DongleState
from core.i18n import tr

KEY_LAST_FW = "key_last_firmware"            # dernière version vue sur la clé configurée (effacée à l'oubli)
KEY_ANNOUNCED = "key_update_announced"       # dernière version attendue déjà annoncée (toast + notification)


class KeyUpdateService(QObject):
    changed = Signal()                       # une mise à jour apparaît ou disparaît
    announced = Signal(str)                  # texte du toast (première annonce de cette version)
    requested = Signal()                     # « Mettre à jour » cliqué (la fenêtre principale réagit)
    prompt = Signal()                        # 1re fois de la session que la clé en ligne est en retard : popin

    def __init__(self, ctx, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.expected = key_setup.expected_firmware()    # lu une fois : app.h ne change pas en cours d'exécution
        self.status = None
        self.pending = False                     # version connue (vue ou mémorisée) < attendue
        self.online = False
        self.prompted = False                    # popin déjà proposée pendant cette session
        ctx.dongle.state_changed.connect(self._on_state)
        self._on_state(ctx.dongle.state)

    @property
    def remembered(self) -> str:
        v = self._ctx.settings.get(KEY_LAST_FW)
        return v if isinstance(v, str) else ""

    @property
    def known(self) -> str:
        """Version connue : celle de la session si la clé a répondu, sinon la dernière vue."""
        return (self.status.firmware if self.status else "") or self.remembered

    @property
    def unknown(self) -> bool:
        """Clé configurée dont aucune version n'a jamais été vue."""
        return self._ctx.dongle.url is not None and fu.parse_version(self.known) is None and self.status is None

    @property
    def offer(self) -> bool:
        """Faut-il proposer « Mettre à jour » (même clé injoignable) ?"""
        return self.pending or (self.unknown and not self.online)

    @property
    def needs_usb(self) -> bool:
        """Pas d'OTA possible : clé injoignable, ou logiciel sans la fonction."""
        return not self.can_ota

    @property
    def button_label(self) -> str:
        return tr("Mettre à jour la clé (USB)…") if self.needs_usb else tr("Mettre à jour la clé…")

    @property
    def state_line(self) -> str:
        """Texte d'état honnête pour les Réglages, y compris clé injoignable."""
        if self.status is not None:
            return self.version_line or tr("Version du logiciel inconnue.")
        if self.unknown:
            return tr("Version inconnue (clé jamais jointe)")
        if self._ctx.dongle.url is None:
            return tr("Version du logiciel inconnue (aucune clé configurée).")
        tail = (tr("mise à jour disponible ({version}) — clé injoignable : mise à jour par USB", version=self.available)
                if self.pending else tr("à jour (clé injoignable)"))
        return tr("Dernière version vue : {version} · {tail}", version=self.installed, tail=tail)

    @property
    def installed(self) -> str:
        return fu.short_version(self.known)

    @property
    def available(self) -> str:
        return fu.short_version(self.expected)

    @property
    def can_ota(self) -> bool:
        return self.online and fu.can_ota(self.status)

    @property
    def text(self) -> str:
        return tr("Logiciel de la clé {old} → {new} disponible", old=self.installed, new=self.available)

    @property
    def version_line(self) -> str:
        """« Logiciel 1.5.0 · à jour » / « Logiciel 1.1.1 · mise à jour disponible (1.5.0) » ; vide sans constat."""
        if self.status is None:
            return ""
        return tr("Logiciel {version} · ", version=self.installed) + (
            tr("mise à jour disponible ({version})", version=self.available) if self.pending else tr("à jour"))

    def request(self) -> None:
        self.requested.emit()

    def _on_state(self, st: DongleState) -> None:
        before = (self.installed, self.pending, self.online, self.unknown)
        if st.kind == "unconfigured" or self._ctx.dongle.url is None:      # clé oubliée : plus de constat
            self.status, self.pending, self.online = None, False, False
            if self.remembered:
                self._ctx.settings.set(KEY_LAST_FW, None)
            if before != (self.installed, False, False, self.unknown):
                self.changed.emit()
            return
        if st.kind not in ("online", "busy") or st.status is None:
            self.online = False                         # hors ligne : on garde le dernier constat (ou la version mémorisée)
            self.pending = self._behind()
            if before != (self.installed, self.pending, self.online, self.unknown):
                self.changed.emit()
            return
        self.status, self.online = st.status, True
        if fu.parse_version(st.status.firmware) is not None and self.remembered != st.status.firmware:
            self._ctx.settings.set(KEY_LAST_FW, st.status.firmware)     # clé réelle seulement (pas « sim-1.0 »)
        pending = fu.update_available(st.status, self.expected)
        self.pending = pending
        if pending and self._ctx.settings.get(KEY_ANNOUNCED) != self.expected:
            self._ctx.settings.set(KEY_ANNOUNCED, self.expected)
            msg = tr("Mise à jour du logiciel de la clé disponible ({old} → {new})", old=self.installed, new=self.available)
            self.announced.emit(msg)
            notify.notify(tr("Mise à jour de la clé"), msg, notify.KEY_UPDATE, self._ctx.settings)
        if pending and not self.prompted:
            self.prompted = True
            self.prompt.emit()
        if before != (self.installed, self.pending, self.online, self.unknown):     # bascule ou nouvelle version
            self.changed.emit()

    def _behind(self) -> bool:
        have, want = fu.parse_version(self.known), fu.parse_version(self.expected)
        return have is not None and want is not None and have < want


def ask_update(parent, ku: KeyUpdateService) -> bool:
    """Popin du lancement : vrai si « Mettre à jour » (les tests la remplacent : exec() modal)."""
    return dialogs.question(
        parent, tr("Mise à jour de la clé"),
        tr("Une nouvelle version du logiciel de la clé est disponible ({old} → {new}). La mise à jour passe par le "
           "Wi-Fi et prend environ une minute ; les motifs sur la clé sont conservés.", old=ku.installed,
           new=ku.available),
        tr("Mettre à jour"), tr("Plus tard"))
