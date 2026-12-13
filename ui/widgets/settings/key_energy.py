"""Réglages › Clé › « Énergie et écran » : préréglages et réglages détaillés (GET/POST /config de la clé).

Réseau hors fil UI (`ctx.runner`) ; lecture à l'ouverture, écriture à la modification (délai de 400 ms)."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QFormLayout, QHBoxLayout, QPushButton, QSpinBox,
                               QToolButton, QVBoxLayout, QWidget)

from core import contract as c
from core.i18n import language, tr
from core.key_client import DongleError, DongleOutdated
from ui import style

DEBOUNCE_MS = 400


def preset_labels() -> tuple:
    return (("reactive", tr("Réactif")), ("balanced", tr("Équilibré")), ("cool", tr("Fraîcheur max")))


def help_texts() -> dict:
    return {
        "reactive": tr("Réactif : écran lumineux, veille tardive, Wi-Fi à pleine puissance ; la clé chauffe davantage."),
        "balanced": tr("Équilibré : écran tamisé après 20 s, veille après 1 min ; bon compromis."),
        "cool": tr("Fraîcheur max : écran tamisé, Wi-Fi en économie, la clé chauffe moins ; première réponse plus lente."),
        "custom": tr("Personnalisé : réglages détaillés différents des préréglages."),
    }


def outdated_msg() -> str:
    return tr("Mettez à jour le logiciel de la clé pour régler l'énergie et l'écran.")


def _spins() -> tuple:
    return (("sleep_after_s", tr("Veille après"), " s", 15, 3600),
              ("brightness", tr("Luminosité de l'écran"), " %", 5, 100),
              ("dim_after_s", tr("Tamiser après (0 : jamais)"), " s", 0, 600),
              ("dim_brightness", tr("Luminosité tamisée"), " %", 0, 50))


def _wifi_ps() -> tuple:
    return (("none", tr("Pleine puissance")), ("min", tr("Économie")), ("max", tr("Économie max")))


def _combos() -> tuple:
    return (("screen_mode", tr("Écran"), (("auto", tr("Automatique")), ("always_on", tr("Toujours allumé")),
                                             ("off", tr("Éteint")))),
               ("cpu_active_mhz", tr("Processeur actif"), ((160, "160 MHz"), (240, "240 MHz"))),
               ("cpu_sleep_mhz", tr("Processeur en veille"), ((80, "80 MHz"), (160, "160 MHz"))),
               ("wifi_ps_active", tr("Wi-Fi actif"), _wifi_ps()),
               ("wifi_ps_sleep", tr("Wi-Fi en veille"), _wifi_ps()),
               ("tx_power_dbm", tr("Puissance d'émission"),
                tuple((p, f"{p:g} dBm".replace(".", "," if language() == "fr" else ".")) for p in c.TX_POWERS)),
               ("led_mode", tr("Voyant"), (("off", tr("Éteint")), ("status", tr("État de la clé")))))


class KeyEnergy(QWidget):
    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._config: c.KeyConfig | None = None
        self._pending: dict = {}
        self._inflight = False
        self._loaded = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(DEBOUNCE_MS)
        self._timer.timeout.connect(self.flush)

        self.state_label = style.secondary_label()
        style.name(self.state_label, tr("État des réglages d'énergie"))
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.preset_btns: dict[str, QPushButton] = {}
        bar = QHBoxLayout()
        for key, text in (*preset_labels(), ("custom", tr("Personnalisé"))):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setAutoDefault(False)
            style.name(b, tr("Préréglage {label}", label=text))
            self.group.addButton(b)
            self.preset_btns[key] = b
            bar.addWidget(b)
            if key != "custom":
                b.clicked.connect(lambda _=False, k=key: self.choose_preset(k))
        self.preset_btns["custom"].setEnabled(False)       # simple indication : un réglage détaillé l'active
        self.preset_btns["custom"].hide()
        bar.addStretch(1)
        self.help_label = style.secondary_label()
        self.toggle = QToolButton()
        self.toggle.setProperty("role", "section")
        self.toggle.setText(tr("Réglages détaillés"))
        self.toggle.setCheckable(True)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setArrowType(Qt.ArrowType.RightArrow)
        style.name(self.toggle, tr("Réglages détaillés"))
        self.detail = QWidget()
        form = QFormLayout(self.detail)
        form.setContentsMargins(0, 0, 0, 0)
        self.fields: dict[str, QSpinBox | QComboBox] = {}
        for key, label, suffix, lo, hi in _spins():
            w = QSpinBox()
            w.setRange(lo, hi)
            w.setSuffix(suffix)
            w.valueChanged.connect(lambda v, k=key: self._edited(k, v))
            self.fields[key] = w
            form.addRow(label, w)
        for key, label, choices in _combos():
            w = QComboBox()
            for data, text in choices:
                w.addItem(text, data)
            w.activated.connect(lambda i, k=key, w=w: self._edited(k, w.itemData(i)))
            self.fields[key] = w
            form.addRow(label, w)
        for key, w in self.fields.items():
            style.name(w, next(x[1] for x in (*_spins(), *_combos()) if x[0] == key))
        self.detail.setVisible(False)
        self.toggle.toggled.connect(self._toggle_detail)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.state_label)
        lay.addLayout(bar)
        lay.addWidget(self.help_label)
        lay.addWidget(self.toggle)
        lay.addWidget(self.detail)
        ctx.dongle.state_changed.connect(self._on_state)
        self._apply(None)
        self.reload()

    # --- état ---------------------------------------------------------------------------------------------
    def _available(self) -> str | None:
        """None si la clé sait régler l'énergie, sinon le texte explicatif."""
        d = self._ctx.dongle
        if d.url is None:
            return tr("Aucune clé reliée.")
        st = d.state.status
        if st is None:
            return tr("Clé injoignable : les réglages seront lus à sa reconnexion.")
        return None if c.FEATURE_CONFIG in st.features else outdated_msg()

    def _on_state(self, _st=None) -> None:
        if self._available() is None and not self._loaded:
            self.reload()
        elif self._available() is not None:
            self._loaded = False
            self._apply(self._config)

    def _toggle_detail(self, on: bool) -> None:
        self.detail.setVisible(on)
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)

    def _apply(self, cfg: c.KeyConfig | None, error: str | None = None) -> None:
        """Reflète `cfg` (ou l'indisponibilité) dans les contrôles, sans déclencher d'écriture."""
        why = error or self._available()
        usable = why is None and cfg is not None
        self.state_label.setText(why or "")
        self.state_label.setVisible(bool(why))
        for w in (*self.fields.values(), *(b for k, b in self.preset_btns.items() if k != "custom")):
            w.setEnabled(usable)
        if cfg is None:
            self.help_label.setText("")
            return
        self._config = cfg
        for key, w in self.fields.items():
            w.blockSignals(True)
            v = getattr(cfg, key)
            w.setValue(v) if isinstance(w, QSpinBox) else w.setCurrentIndex(max(0, w.findData(v)))
            w.blockSignals(False)
        custom = self.preset_btns["custom"]
        custom.setVisible(cfg.preset == "custom")
        self.preset_btns[cfg.preset].setChecked(True)
        self.help_label.setText(help_texts().get(cfg.preset, ""))

    # --- lecture / écriture (fil de travail) ---------------------------------------------------------------
    def _run(self, job, on_result) -> None:
        ctx = self._ctx

        def work(_tc):
            client = ctx.dongle.make_client()
            try:
                return job(client)
            finally:
                client.close()

        def failed(msg):
            self._apply(self._config, f"⚠ {msg}")

        def finished():
            self._inflight = False
            if self._pending:
                self._timer.start()

        self._inflight = True
        if ctx.runner.submit(work, key="key-energy", on_result=on_result, on_error=failed,
                             on_finished=finished) is None:
            self._inflight = False

    def reload(self) -> None:
        if self._available() is not None or self._inflight:
            self._apply(self._config)
            return

        def got(cfg):
            self._loaded = True
            if not self._pending:
                self._apply(cfg)

        self._run(lambda cl: cl.get_config(), got)

    def choose_preset(self, name: str) -> None:
        self._pending = {"preset": name}
        self.flush()

    def _edited(self, key: str, value) -> None:
        self._pending.pop("preset", None)
        self._pending[key] = value
        self._timer.start()

    def flush(self) -> None:
        """Envoie les modifications en attente (une seule requête à la fois ; le reste suit)."""
        self._timer.stop()
        if not self._pending or self._available() is not None:
            return
        if self._inflight:
            self._timer.start()
            return
        sent, self._pending = self._pending, {}

        def done(cfg):
            self._loaded = True
            if not self._pending:
                self._apply(cfg)

        def write(cl):
            try:
                return cl.set_config(**sent)
            except DongleOutdated as exc:
                raise DongleError(outdated_msg()) from exc

        self._run(write, done)
