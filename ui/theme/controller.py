"""Contrôleur de thème : mode auto|jour|nuit persistant.

Auto suit l'apparence de macOS (changement à chaud compris). Si le système ne la communique pas
(autre plateforme, tests), repli sur l'heure : jour de 7 h à 19 h.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication

from ui import anim
from ui.theme import apply as apply_mod
from ui.theme.clock import SystemClock, is_day, millis_until_switch
from ui.theme.tokens import MODE_JOUR, MODE_NUIT, TOKENS, Tokens

KEY_THEME = "theme_mode"
AUTO, JOUR, NUIT = "auto", "jour", "nuit"
MODES = (AUTO, JOUR, NUIT)
MAX_WAIT_MS = 60_000        # recontrôle au moins chaque minute (réveil de veille, changement d'heure)


class ThemeController(QObject):
    changed = Signal(str)               # thème effectif : « jour » ou « nuit »

    def __init__(self, settings, clock=None, app: QApplication | None = None,
                 parent: QObject | None = None, apply: bool = True, system=None) -> None:
        super().__init__(parent)
        self._settings = settings
        self._clock = clock or SystemClock()
        self._app = app or QApplication.instance()
        self._apply = apply
        self._system = system or self._system_scheme
        saved = settings.get(KEY_THEME, AUTO)
        self._mode = saved if saved in MODES else AUTO
        self._effective = self._compute()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.refresh)
        if self._app is not None:
            self._app.applicationStateChanged.connect(self._app_state)
            self._app.styleHints().colorSchemeChanged.connect(self._scheme_changed)
        apply_mod.load_scale(settings)          # densité et taille du texte (Réglages › Interface)
        self.apply_now()
        self._arm()

    # --- état -------------------------------------------------------------------
    @property
    def mode(self) -> str:
        return self._mode

    @property
    def effective(self) -> str:
        return self._effective

    @property
    def tokens(self) -> Tokens:
        return TOKENS[self._effective]

    def _compute(self) -> str:
        if self._mode == JOUR:
            return MODE_JOUR
        if self._mode == NUIT:
            return MODE_NUIT
        seen = self._system()
        if seen is not None:
            return seen
        return MODE_JOUR if is_day(self._clock.now()) else MODE_NUIT

    def _system_scheme(self) -> str | None:
        """Apparence du système ; None si inconnue."""
        if self._app is None:
            return None
        hints = self._app.styleHints()
        if hasattr(hints, "unsetColorScheme"):   # Qt 6.8+ ; avant, rien n'est jamais forcé
            hints.unsetColorScheme()          # un thème forcé masquerait l'apparence du système
        scheme = hints.colorScheme()
        if scheme == Qt.ColorScheme.Dark:
            return MODE_NUIT
        return MODE_JOUR if scheme == Qt.ColorScheme.Light else None

    def _scheme_changed(self, *_a) -> None:
        if self._mode == AUTO:                # différé : jamais de re-thème pendant l'émission du signal
            QTimer.singleShot(0, self, self.refresh)

    def set_mode(self, mode: str) -> None:
        if mode not in MODES or mode == self._mode:
            return
        self._mode = mode
        self._settings.set(KEY_THEME, mode)
        self.refresh(force=True)

    def status_text(self) -> str:
        eff = "Jour" if self._effective == MODE_JOUR else "Nuit"
        return f"Mode {eff} (Auto)" if self._mode == AUTO else f"Mode {eff} (Manuel)"

    def refresh(self, force: bool = False) -> None:
        """Recalcule le thème effectif (minuterie, réveil, activation) et réarme la minuterie."""
        new = self._compute()
        if new != self._effective or force:
            self._effective = new
            self.apply_now()
            self.changed.emit(new)
        self._arm()

    def apply_now(self) -> None:
        if self._apply and self._app is not None:
            apply_mod.apply_theme(self._app, self.tokens, follow_system=self._mode == AUTO)

    def _arm(self) -> None:
        if self._mode != AUTO:
            self._timer.stop()
            return
        self._timer.start(min(millis_until_switch(self._clock.now()), MAX_WAIT_MS))

    def _app_state(self, state) -> None:
        if state == Qt.ApplicationState.ApplicationActive:
            anim.refresh_async()          # l'utilisateur a pu changer « Réduire les animations » dans Réglages Système
            self.refresh()
