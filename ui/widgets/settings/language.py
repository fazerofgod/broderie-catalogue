"""Réglage « Langue de l'interface » (global `ui_language`) ; appliqué à chaud (fenêtre reconstruite), relance proposée si une activité l'interdit."""
from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QComboBox, QLabel, QVBoxLayout, QWidget

from core import i18n
from core.i18n import tr
from ui import restart, style
from ui.context import AppContext

KEY_LANGUAGE = "ui_language"
NATIVE_NAMES = {"fr": "Français", "en": "English"}      # noms de langue : jamais traduits


class LanguageWidget(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 8)
        lay.setSpacing(6)
        title = QLabel(tr("Langue de l'interface"))
        title.setProperty("role", "caption")
        self.combo = QComboBox()
        self.combo.addItem(tr("Automatique (système)"), "auto")
        for code, label in NATIVE_NAMES.items():
            self.combo.addItem(label, code)
        style.name(self.combo, tr("Choix de la langue de l'interface"))
        self.note = QLabel()
        self.note.setProperty("role", "caption")
        for w in (title, self.combo, self.note):
            lay.addWidget(w)
        self.combo.setCurrentIndex(max(0, self.combo.findData(self._pref())))
        self._sync_note()
        self.combo.currentIndexChanged.connect(self._changed)

    def _pref(self) -> str:
        pref = self._ctx.settings.get(KEY_LANGUAGE, "auto")
        return pref if pref in ("auto", *NATIVE_NAMES) else "auto"

    def _sync_note(self) -> None:
        pending = i18n.resolve(self._pref()) != i18n.language()
        self.note.setVisible(pending)
        self.note.setText(tr("Langue actuelle : {lang}", lang=NATIVE_NAMES[i18n.language()]) if pending else "")

    def _changed(self, *_a) -> None:
        pref = self.combo.currentData()
        if pref == self._pref():
            return
        self._ctx.settings.set(KEY_LANGUAGE, pref)
        code = i18n.resolve(pref)
        if code == i18n.language():
            self._sync_note()
            return
        win = self._main_window()
        if win is None:
            self._fallback_restart()
            return
        # le dialogue de réglages (donc ce widget) meurt avec l'ancienne fenêtre : pas dans notre propre slot
        QTimer.singleShot(0, lambda: self._switch(win, code))

    def _main_window(self):
        from ui.main_window import MainWindow
        w = self.window()
        while w is not None and not isinstance(w, MainWindow):
            w = w.parentWidget()
        return w

    def _switch(self, win, code: str) -> None:
        if restart.switch_language(win, code) is None:
            self._fallback_restart()                # envoi / indexation / conversion en cours : relance proposée

    def _fallback_restart(self) -> None:
        self._sync_note()
        restart.ask_restart(self)
