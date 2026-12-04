"""Connexion à la clé : détection auto, adresse manuelle, simulation ou plus tard."""
from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

from PySide6.QtWidgets import (QButtonGroup, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QProgressBar, QPushButton, QRadioButton, QStackedWidget,
                               QVBoxLayout, QWidget)

from core import contract as c
from core.key_client import DongleError
from ui import style
from core.discovery import DEFAULT_HOSTNAME
from ui.context import KEY_HOSTNAME, KEY_URL
from ui.dongle_service import MODE_NETWORK, MODE_SIMULATION, DongleState
from ui.widgets.simulator_panel import SimulatorPanel
from ui.widgets.status_indicator import StatusIndicator
from ui.context import AppContext


def parse_key_address(text: str) -> tuple[str | None, str | None]:
    """Retourne (url, None) ou (None, message d'erreur). Réseaux locaux uniquement."""
    raw = text.strip()
    if not raw:
        return None, "Saisissez l'adresse IP de la clé (par exemple 192.168.1.20)."
    if "://" not in raw:
        try:
            if ipaddress.ip_address(raw).version == 6:      # IPv6 nue : crochets obligatoires en URL
                raw = f"[{raw}]"
        except ValueError:
            pass
        raw = "http://" + raw
    try:
        parts = urlsplit(raw)
        host, port = parts.hostname, parts.port
    except ValueError:
        return None, "Adresse invalide."
    if parts.scheme != "http" or not host or parts.path not in ("", "/"):
        return None, "Adresse invalide : saisissez seulement l'IP ou le nom de la clé."
    try:
        addr = ipaddress.ip_address(host)
        if not (addr.is_private or addr.is_loopback):
            return None, "Cette adresse n'est pas sur un réseau local."
    except ValueError:
        if c.validate_hostname(host) or not (host.lower().endswith(".local") or "." not in host):
            return None, "Nom invalide : utilisez une adresse IP ou un nom en .local."
    shown = f"[{host}]" if ":" in host else host          # IPv6 entre crochets
    url = f"http://{shown}" + (f":{port}" if port not in (None, 80) else "")
    return url, None


class KeyConnectionWidget(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.group = QButtonGroup(self)
        self.radios: dict[str, QRadioButton] = {}
        radio_row = QVBoxLayout()
        for key, text in (("auto", "Rechercher la clé automatiquement"),
                          ("manual", "Saisir son adresse IP"),
                          ("sim", "Utiliser le simulateur (sans vraie clé)"),
                          ("later", "Plus tard")):
            r = QRadioButton(text)
            style.name(r, text)
            self.group.addButton(r)
            self.radios[key] = r
            radio_row.addWidget(r)
        self.stack = QStackedWidget()
        self._order = ["auto", "manual", "sim", "later"]
        self.stack.addWidget(self._build_auto())
        self.stack.addWidget(self._build_manual())
        self.stack.addWidget(self._build_sim())
        self.stack.addWidget(self._build_later())
        self.indicator = StatusIndicator()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(radio_row)
        lay.addWidget(self.stack, 1)
        lay.addWidget(QLabel("État actuel :"))
        lay.addWidget(self.indicator)

        for k, r in self.radios.items():
            r.toggled.connect(lambda on, k=k: on and self.stack.setCurrentIndex(self._order.index(k)))
        ctx.dongle.state_changed.connect(self._on_state)
        ctx.simulator.started.connect(self._sim_started)
        ctx.simulator.stopped.connect(self._sim_stopped)
        ctx.simulator.error.connect(self._sim_error)
        self._on_state(ctx.dongle.state)
        initial = {MODE_SIMULATION: "sim", MODE_NETWORK: "manual"}.get(ctx.dongle.mode, "auto")
        self.radios[initial].setChecked(True)
        if ctx.dongle.mode == MODE_NETWORK and ctx.dongle.url:
            self.ip_edit.setText(ctx.dongle.url.replace("http://", ""))
        self._sync_sim_button()

    # --- panneaux ------------------------------------------------------------
    def _build_auto(self) -> QWidget:
        w = QWidget()
        self.find_btn = QPushButton("Rechercher")
        self.find_cancel = QPushButton("Annuler la recherche")
        self.find_cancel.setVisible(False)
        self.find_bar = QProgressBar()
        self.find_bar.setRange(0, 0)
        self.find_bar.setVisible(False)
        style.name(self.find_bar, "Recherche de la clé en cours")
        self.find_status = QLabel()
        self.find_status.setWordWrap(True)
        style.name(self.find_status, "Résultat de la recherche")
        row = QHBoxLayout()
        row.addWidget(self.find_btn)
        row.addWidget(self.find_cancel)
        row.addStretch(1)
        lay = QVBoxLayout(w)
        lay.addWidget(style.secondary_label(
            "L'application teste « bernina.local » puis analyse votre réseau local."))
        lay.addLayout(row)
        lay.addWidget(self.find_bar)
        lay.addWidget(self.find_status)
        lay.addStretch(1)
        self.find_btn.clicked.connect(self.start_discovery)
        self.find_cancel.clicked.connect(self.cancel_discovery)
        return w

    def _build_manual(self) -> QWidget:
        w = QWidget()
        self.ip_edit = QLineEdit()
        self.ip_edit.setPlaceholderText("192.168.1.20")
        style.name(self.ip_edit, "Adresse IP de la clé")
        self.test_btn = QPushButton("Tester")
        style.name(self.test_btn, "Tester l'adresse de la clé")
        self.test_status = QLabel()
        self.test_status.setWordWrap(True)
        style.name(self.test_status, "Résultat du test")
        row = QHBoxLayout()
        row.addWidget(self.ip_edit, 1)
        row.addWidget(self.test_btn)
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("Adresse IP ou nom de la clé :"))
        lay.addLayout(row)
        lay.addWidget(self.test_status)
        lay.addStretch(1)
        self.test_btn.clicked.connect(self.test_address)
        self.ip_edit.returnPressed.connect(self.test_address)
        return w

    def _build_sim(self) -> QWidget:
        w = QWidget()
        self.sim_btn = QPushButton("Démarrer la simulation")
        self.sim_status = QLabel()
        self.sim_status.setWordWrap(True)
        style.name(self.sim_status, "État de la simulation")
        self.sim_panel = SimulatorPanel(self._ctx)
        lay = QVBoxLayout(w)
        lay.addWidget(style.secondary_label(
            "La clé simulée tourne sur cet ordinateur. Rien n'est envoyé à une vraie clé."))
        btn_row = QHBoxLayout()
        btn_row.addWidget(self.sim_btn)
        btn_row.addStretch(1)
        lay.addLayout(btn_row)
        lay.addWidget(self.sim_status)
        lay.addWidget(self.sim_panel)
        lay.addStretch(1)
        self.sim_btn.clicked.connect(self._toggle_sim)
        return w

    def _build_later(self) -> QWidget:
        w = QWidget()
        self.later_btn = QPushButton("Ne pas configurer la clé maintenant")
        lay = QVBoxLayout(w)
        lay.addWidget(style.secondary_label(
            "Vous pourrez connecter la clé plus tard dans Réglages."))
        later_row = QHBoxLayout()
        later_row.addWidget(self.later_btn)
        later_row.addStretch(1)
        lay.addLayout(later_row)
        lay.addStretch(1)
        self.later_btn.clicked.connect(self._ctx.use_later)
        return w

    # --- découverte -----------------------------------------------------------
    def start_discovery(self) -> None:
        self.find_btn.setEnabled(False)
        self.find_cancel.setVisible(True)
        self.find_bar.setVisible(True)
        self.find_status.setText("Recherche en cours…")
        known = None
        saved = self._ctx.settings.get(KEY_URL)
        if saved:
            known = urlsplit(saved).hostname
        ctx = self._ctx
        hostname = ctx.settings.get(KEY_HOSTNAME) or DEFAULT_HOSTNAME     # nom configuré sur la clé

        def job(tc):
            return ctx.discover(known_ip=known, cancel=tc.cancel, progress=tc.message,
                                hostname=hostname)

        self._disc = ctx.runner.submit(job, key="key-discovery", on_result=self._found,
                                       on_error=self._find_error, on_message=self.find_status.setText,
                                       on_finished=self._find_done)

    def cancel_discovery(self) -> None:
        if getattr(self, "_disc", None):
            self._disc.cancel()
        self.find_status.setText("Recherche annulée.")

    def _found(self, url) -> None:
        if self._disc.cancel_event.is_set():
            self.find_status.setText("Recherche annulée.")
        elif url:
            self.find_status.setText(f"Clé trouvée : {url}")
            self._ctx.use_network(url)
        else:
            self.find_status.setText("Aucune clé trouvée. Vérifiez qu'elle est allumée et sur le "
                                     "même réseau, ou saisissez son adresse.")

    def _find_error(self, text: str) -> None:
        self.find_status.setText(f"La recherche a échoué : {text}")

    def _find_done(self) -> None:
        self.find_btn.setEnabled(True)
        self.find_cancel.setVisible(False)
        self.find_bar.setVisible(False)

    # --- adresse manuelle -----------------------------------------------------
    def test_address(self) -> None:
        url, err = parse_key_address(self.ip_edit.text())
        if err:
            self.test_status.setText(err)
            return
        self.test_btn.setEnabled(False)
        self.test_status.setText(f"Test de {url}…")
        factory = self._ctx.dongle.factory

        def job(_tc):
            client = factory(url)
            try:
                return client.status()
            finally:
                client.close()

        self._ctx.runner.submit(job, key="key-test",
                                on_result=lambda st: self._tested(url, st),
                                on_error=lambda m: self.test_status.setText(f"Échec du test : {m}"),
                                on_finished=lambda: self.test_btn.setEnabled(True))

    def _tested(self, url: str, st: c.KeyStatus) -> None:
        self.test_status.setText(f"Clé joignable à {url}.")
        self._ctx.use_network(url)

    # --- simulation -----------------------------------------------------------
    def _toggle_sim(self) -> None:
        self.sim_btn.setEnabled(False)
        if self._ctx.simulator.running:
            self._ctx.use_later()
        else:
            self.sim_status.setText("Démarrage de la simulation…")
            self._ctx.use_simulation()

    def _sync_sim_button(self) -> None:
        running = self._ctx.simulator.running
        self.sim_btn.setEnabled(True)
        self.sim_btn.setText("Arrêter la simulation" if running else "Démarrer la simulation")
        if running:
            self.sim_status.setText(f"Simulation active sur {self._ctx.simulator.url}. "
                                    "Aucune vraie clé n'est utilisée.")

    def _sim_started(self, _url: str) -> None:
        self._sync_sim_button()

    def _sim_stopped(self) -> None:
        self.sim_status.setText("Simulation arrêtée.")
        self._sync_sim_button()

    def _sim_error(self, text: str) -> None:
        self.sim_status.setText(text)
        self._sync_sim_button()

    # --- état -----------------------------------------------------------------
    def _on_state(self, st: DongleState) -> None:
        text = st.label + (" (simulation)" if st.simulated else "")
        if st.detail:
            text += f" — {st.detail}"
        self.indicator.set_state(st.kind, text)
