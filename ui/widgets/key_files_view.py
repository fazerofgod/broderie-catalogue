"""Page « Relais Wi-Fi USB » de la zone centrale : contenu de la clé à distance en vignettes (une tuile par motif :
.EXP + compagnons .INF/.BMP), état du lien, actualiser, renommer, supprimer, dépôt de fichiers du Finder,
motifs envoyés vérifiés.

Les appels réseau passent par ctx.runner (fil de travail) ; la logique (tri, types, suppression tolérante)
est dans core.key_files. Sans clé configurée ou joignable, la page l'explique et propose quoi faire.
"""
from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QFontMetrics, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QFrame, QHBoxLayout, QLabel, QListView, QListWidget,
                               QListWidgetItem, QMenu, QProgressBar, QPushButton, QStackedWidget, QStyle,
                               QToolButton, QVBoxLayout, QWidget)

import sys
import time
from types import SimpleNamespace

from core import key_files as kf, key_setup
from core import contract as c
from core import paths
from core.i18n import tr, trn
from core.key_client import DongleConflict, DongleError, DongleOutdated, DongleTimeout, DongleUnreachable
from core.preview.store import ThumbStore
from core.repos import MotifRepo
from ui import dialogs, link as lk, style
from ui.state import ZOOM_DEFAULT
from ui.theme import icons, tokens as tk
from ui.widgets import motif_drag
from ui.widgets.grid import RADIUS, MotifDelegate
from ui.widgets.send_dialog import _footer, _panel, _repolish, human_size

GroupRole = Qt.ItemDataRole.UserRole          # kf.KeyGroup de la tuile
MotifRole = Qt.ItemDataRole.UserRole + 1      # Motif du catalogue rapproché (ou None)
NewRole = Qt.ItemDataRole.UserRole + 2        # tuile à mettre en avant (vient d'être envoyée)
ProvRole = Qt.ItemDataRole.UserRole + 3       # tuile provisoire d'un envoi : -1 en attente, sinon 0..100 %
PixRole = Qt.ItemDataRole.UserRole + 4        # vignette rendue d'un .EXP hors catalogue (QPixmap) ou None
BUSY_CODES = (c.E_IN_PROGRESS, c.E_USB_BUSY)


def busy_text() -> str:
    return tr("La clé est occupée, réessayez dans un instant.")


KEY_DROP_WARNING_OFF = "key_drop_warning_off"
PAGE_LIST, PAGE_EMPTY, PAGE_ALERT = range(3)


def drop_hint_text() -> str:
    return tr("Glissez ici des fichiers .EXP, .INF ou .BMP")


def drop_busy_text() -> str:
    return tr("Envoi en cours…")


def drop_warning() -> str:
    return tr("Ce mode de transfert est possible, mais il n'assure pas une pleine compatibilité du fichier avec "
              "la machine s'il ne passe pas par « Envoyer vers Bernina ».")


def outdated_tip() -> str:
    return tr("Mettez à jour le logiciel de la clé (Configurer une nouvelle clé) pour {}.")


REBOOT_DELAY_MS = 8000

def title_text() -> str:
    return tr("Relais Wi-Fi USB")


class KeyTileDelegate(MotifDelegate):
    """Tuile d'un motif de la clé : même papier, rayon et vignette que « Tous les motifs » ; libellé = radical,
    sous-titre = badges des compagnons (INF, BMP) et taille cumulée. Sans motif rapproché : pictogramme du thème."""

    def __init__(self, loader, parent=None) -> None:
        super().__init__(loader, SimpleNamespace(tile_size=ZOOM_DEFAULT), parent)
        self.on_tokens = None                    # rappel : le thème change (icône de la roue crantée de la page)

    def set_tokens(self, t) -> None:
        super().set_tokens(t)
        if self.on_tokens is not None:
            self.on_tokens(t)

    def paint(self, p: QPainter, option, index) -> None:
        g: kf.KeyGroup | None = index.data(GroupRole)
        if g is None:
            return
        m = index.data(MotifRole)
        t = self.tokens
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        focus = bool(option.state & QStyle.StateFlag.State_HasFocus)
        self._dark = m is not None and self._loader is not None and self._loader.is_light(m.id)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if selected:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(tk.qcolor(t.soft))
            p.drawRoundedRect(QRectF(option.rect.adjusted(3, 3, -3, -3)), RADIUS, RADIUS)
        paper = self.paper_rect(option.rect)
        self._paint_paper(p, paper, selected, focus)
        if index.data(NewRole):                      # envoyé à l'instant : contour accent
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(tk.qcolor(t.accent), 3))
            p.drawRoundedRect(QRectF(paper).adjusted(-2, -2, 2, 2), RADIUS, RADIUS)
        inset = max(6, self.tile() // 18)
        img = paper.adjusted(inset, inset, -inset, -inset)
        if m is not None and self._loader is not None:
            size = self.request_bucket(p.device().devicePixelRatioF())
            if not self._loader.peek(m.id, size)[0] and not self._loader.is_wanted(m.id, size):
                QTimer.singleShot(0, lambda m=m, s=size: self._loader.request(m, s))
            self._paint_thumb(p, m, img)
        elif (pm := index.data(PixRole)) is not None:      # aperçu téléchargé de la clé
            k = min(img.width() / pm.width(), img.height() / pm.height())
            w, h = pm.width() * k, pm.height() * k
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawPixmap(QRectF(img.center().x() - w / 2, img.center().y() - h / 2, w, h), pm, QRectF(pm.rect()))
        else:
            sz = min(48, img.width() // 2)
            p.drawPixmap(img.center().x() - sz // 2, img.center().y() - sz // 2,
                         self._icon("flower", self._ink(), sz))
        if (pct := index.data(ProvRole)) is not None:
            self._paint_prov(p, paper, pct)
        f = QFont(p.font())
        f.setPointSizeF(12.0)
        f.setBold(bool(index.data(NewRole)))
        p.setFont(f)
        tx = QRect(paper.left() + 1, paper.bottom() + 6, paper.width() - 2, QFontMetrics(f).height())
        p.setPen(tk.qcolor(t.text))
        p.drawText(tx, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   QFontMetrics(f).elidedText(g.stem, Qt.TextElideMode.ElideMiddle, tx.width()))
        f.setBold(False)
        f.setPointSizeF(11.0)
        p.setFont(f)
        fm = QFontMetrics(f)
        line = QRect(tx.left(), tx.bottom() + 3, tx.width(), 16)
        x = line.left()
        for e in (".INF", ".BMP"):                   # badges discrets des compagnons
            if g.has(e):
                w = fm.horizontalAdvance(e[1:]) + 8
                box = QRect(x, line.top(), w, line.height())
                p.setPen(QPen(tk.qcolor(t.border), 1))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(QRectF(box).adjusted(.5, .5, -.5, -.5), 4, 4)
                p.setPen(tk.qcolor(t.text2))
                p.drawText(box, Qt.AlignmentFlag.AlignCenter, e[1:])
                x += w + 4
        p.setPen(tk.qcolor(t.text2))
        p.drawText(QRect(x, line.top(), line.right() - x, line.height()),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, human_size(g.size))
        p.restore()


    def _paint_prov(self, p: QPainter, paper: QRect, pct: int) -> None:
        """Envoi en cours : voile sur le papier, état en texte et fine barre de progression."""
        t = self.tokens
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tk.alpha(self._bg(), 0.75))
        p.drawRoundedRect(QRectF(paper).adjusted(1, 1, -1, -1), RADIUS - 2, RADIUS - 2)
        f = QFont(p.font())
        f.setPointSizeF(12.0)
        p.setFont(f)
        p.setPen(tk.qcolor(t.text))
        p.drawText(paper, Qt.AlignmentFlag.AlignCenter, tr("En attente") if pct < 0 else tr("Envoi… {pct} %", pct=pct))
        if pct >= 0:
            m = max(8, paper.width() // 12)
            bar = QRectF(paper.left() + m, paper.bottom() - m - 4, paper.width() - 2 * m, 4)
            p.setBrush(tk.qcolor(t.border))
            p.drawRoundedRect(bar, 2, 2)
            p.setBrush(tk.qcolor(t.accent))
            p.drawRoundedRect(QRectF(bar.left(), bar.top(), bar.width() * min(pct, 100) / 100, 4), 2, 2)
        p.restore()


class KeyFilesView(QWidget):
    configure_requested = Signal()          # « Configurer le lien… » (adresse de la clé)
    setup_requested = Signal()              # « Configurer une nouvelle clé… » (assistant)
    secure_send_requested = Signal(list)    # ids de motifs du catalogue : « L'envoyer avec sécurité »
    settings_tab_requested = Signal()       # roue crantée : Réglages › Clé
    pattern_selected = Signal(int)          # id du motif du catalogue dont la tuile (seule) vient d'être sélectionnée

    def __init__(self, ctx, parent: QWidget | None = None, highlight: list[str] | None = None,
                 loader=None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._loader = loader               # ThumbLoader du catalogue (vignettes des motifs rapprochés) ; None : pictogramme
        self.highlight = list(highlight or [])
        self.simulated = ctx.dongle.simulated
        self._sending = False               # dépôt libre en cours
        self._pending: list[str] = []       # fichiers déposés en attente de la décision de l'alerte
        self._prov: dict[str, QListWidgetItem] = {}     # tuiles « envoi… » (radical sans casse -> item)
        self._prov_rank: dict[int, str] = {}            # rang de progression de l'envoi -> radical
        self._prov_last: dict[str, int] = {}            # dernier rang de chaque radical
        self._pix: dict[tuple[str, str], QPixmap] = {}  # vignettes distantes déjà rendues (radical, SHA-256 de l'EXP)
        self._thumb_jobs: list = []                     # (radical, EXP, INF) restant à télécharger pour la liste affichée
        self._thumb_gen = 0                             # change à chaque relecture / arrêt : événements périmés ignorés
        self._thumb_worker = None
        self._cat_sending = False                       # envoi depuis le catalogue en cours (tuiles provisoires)
        self._no_download = False                       # firmware sans GET /file : pictogrammes, plus d'essai (session)
        self.setAcceptDrops(True)

        # --- titre de page (comme « Bobines ») puis carte Machine ---------------------------------------
        self.title = QLabel(title_text())
        self.title.setProperty("role", "title")
        self.subtitle = style.secondary_label(tr("Fichiers présents sur la carte de la clé, lus à distance par le Wi-Fi. "
                                                 "La machine les ouvre depuis sa mémoire USB."))
        self.badge = QLabel(tr("SIMULATION"))
        self.badge.setProperty("role", "simbadge")
        self.badge.setProperty("compact", True)
        self.badge.setVisible(self.simulated)
        self.machine_label = QLabel(lk.MACHINE_NAME)
        self.machine_label.setProperty("role", "strong")
        self.link_label = style.secondary_label()
        style.name(self.link_label, tr("État de la clé"))
        head = _panel()
        hl = QHBoxLayout(head)
        hl.setContentsMargins(14, 10, 14, 10)
        hl.setSpacing(12)
        ht = QVBoxLayout()
        ht.setSpacing(2)
        ht.addWidget(self.machine_label)
        ht.addWidget(self.link_label)
        hl.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)
        hl.addLayout(ht, 1)
        self.settings_btn = QToolButton()
        self.settings_btn.setAutoRaise(True)
        self.settings_btn.setText(tr("Réglages"))            # repli tant que l'icône du thème n'est pas posée
        self.settings_btn.setToolTip(tr("Réglages de la clé"))
        style.name(self.settings_btn, tr("Réglages de la clé"))
        self.settings_btn.clicked.connect(self.settings_tab_requested)
        hl.addWidget(self.settings_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        # --- bandeau « mise à jour du logiciel de la clé disponible » ---------------------------------------
        self.update_banner = QFrame()
        self.update_banner.setProperty("role", "banner")
        self.update_banner.setProperty("tone", "warn")
        self.update_label = QLabel()
        self.update_btn = QPushButton(tr("Mettre à jour"))
        self.update_btn.setAutoDefault(False)
        self.update_btn.clicked.connect(ctx.key_update.request)
        bl = QHBoxLayout(self.update_banner)
        bl.setContentsMargins(14, 8, 14, 8)
        bl.addWidget(self.update_label, 1)
        bl.addWidget(self.update_btn)
        ctx.key_update.changed.connect(self._show_update)
        self._show_update()

        # --- liste ------------------------------------------------------------------------------------
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setProperty("role", "tone")
        style.name(self.status, tr("État de la liste"))
        self.grid = QListWidget()                 # tuiles en IconMode, comme « Tous les motifs »
        self.delegate = KeyTileDelegate(loader, self.grid)
        self.delegate.on_tokens = self._set_icons
        if self.delegate.tokens is not None:
            self._set_icons(self.delegate.tokens)
        self.grid.setItemDelegate(self.delegate)
        self.grid.setViewMode(QListView.ViewMode.IconMode)
        self.grid.setResizeMode(QListView.ResizeMode.Adjust)
        self.grid.setMovement(QListView.Movement.Static)
        self.grid.setUniformItemSizes(True)
        self.grid.setWrapping(True)
        self.grid.setSpacing(0)
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.grid.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.grid.setFrameShape(QListView.Shape.NoFrame)
        self.grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        style.name(self.grid, tr("Motifs présents sur la clé"))
        if loader is not None:
            loader.loaded.connect(self._thumb_loaded)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setVisible(False)
        style.name(self.bar, tr("Envoi en cours"))
        self.drop_hint = style.secondary_label(drop_hint_text())
        self.drop_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        list_page = QFrame()
        list_page.setProperty("role", "dropzone")
        self.list_page = list_page
        ll = QVBoxLayout(list_page)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(8)
        ll.addWidget(self.status)
        ll.addWidget(self.bar)
        ll.addWidget(self.grid, 1)
        ll.addWidget(self.drop_hint)

        # --- alerte « Transfert libre » (3e page : jamais de nouvelle popin) ----------------------------------
        self.alert_title = QLabel(tr("Transfert libre"))
        self.alert_title.setProperty("role", "section")
        self.alert_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.alert_text = style.secondary_label(drop_warning())
        self.alert_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.never_box = QCheckBox(tr("Ne plus me le demander"))
        style.name(self.never_box, tr("Ne plus afficher cet avertissement"))
        self.secure_btn = QPushButton(tr("L'envoyer avec sécurité"))
        self.cancel_btn = QPushButton(tr("Annuler"))
        self.go_btn = QPushButton(tr("Continuer quand même"))
        for b in (self.secure_btn, self.cancel_btn, self.go_btn):
            b.setAutoDefault(False)
        self.cancel_btn.setDefault(True)
        self.secure_btn.clicked.connect(self._secure)
        self.cancel_btn.clicked.connect(self._cancel_drop)
        self.go_btn.clicked.connect(self._continue_drop)
        alert_row = QHBoxLayout()
        alert_row.addStretch(1)
        for b in (self.secure_btn, self.cancel_btn, self.go_btn):
            alert_row.addWidget(b)
        alert_row.addStretch(1)
        alert_page = QWidget()
        al = QVBoxLayout(alert_page)
        al.addStretch(1)
        al.addWidget(self.alert_title)
        al.addWidget(self.alert_text)
        al.addWidget(self.never_box, 0, Qt.AlignmentFlag.AlignCenter)
        al.addSpacing(8)
        al.addLayout(alert_row)
        al.addStretch(2)

        # --- état « pas de clé / injoignable » : explicite, avec quoi faire -------------------------------
        self.empty_title = QLabel()
        self.empty_title.setProperty("role", "section")
        self.empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_text = style.secondary_label()
        self.empty_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.retry_btn = QPushButton(tr("Réessayer"))
        self.config_btn = QPushButton(tr("Configurer le lien…"))
        self.setup_btn = QPushButton(tr("Configurer une nouvelle clé…"))
        for b in (self.retry_btn, self.config_btn, self.setup_btn):
            b.setAutoDefault(False)
        self.retry_btn.clicked.connect(self.refresh)
        self.config_btn.clicked.connect(self.configure_requested)
        self.setup_btn.clicked.connect(self.setup_requested)
        actions = QHBoxLayout()
        actions.addStretch(1)
        for b in (self.retry_btn, self.config_btn, self.setup_btn):
            actions.addWidget(b)
        actions.addStretch(1)
        empty_page = QWidget()
        el = QVBoxLayout(empty_page)
        el.addStretch(1)
        el.addWidget(self.empty_title)
        el.addWidget(self.empty_text)
        el.addSpacing(8)
        el.addLayout(actions)
        el.addStretch(2)
        self.views = QStackedWidget()
        self.views.addWidget(list_page)
        self.views.addWidget(empty_page)
        self.views.addWidget(alert_page)

        # --- actions --------------------------------------------------------------------------------------
        self.refresh_btn = QPushButton(tr("Actualiser"))
        self.delete_btn = QPushButton(tr("Supprimer…"))
        self.delete_btn.setEnabled(False)
        self.rename_btn = QPushButton(tr("Renommer…"))
        self.rename_btn.setEnabled(False)
        self.reboot_btn = QPushButton(tr("Redémarrer la clé…"))
        self.reboot_btn.setEnabled(False)
        self.reboot_btn.setAutoDefault(False)
        self._reboot_timer = QTimer(self)
        self._reboot_timer.setSingleShot(True)
        self._reboot_timer.timeout.connect(self.refresh)
        self.stop_btn = QPushButton(tr("Annuler"))              # visible seulement pendant un dépôt
        self.stop_btn.setVisible(False)
        self.stop_btn.setAutoDefault(False)
        self.stop_btn.clicked.connect(self._stop_upload)
        self._worker = None
        self.refresh_btn.clicked.connect(self.refresh)
        self.delete_btn.clicked.connect(self.delete_selected)
        self.rename_btn.clicked.connect(self.rename_selected)
        self.reboot_btn.clicked.connect(self.reboot_key)
        self.grid.itemDoubleClicked.connect(lambda *_: self.rename_selected())
        self.grid.itemSelectionChanged.connect(self._sync_buttons)
        self.grid.itemSelectionChanged.connect(self._emit_pattern)
        self.grid.customContextMenuRequested.connect(self._context)
        ctx.sender.running_changed.connect(self._sync_buttons)   # envoi en cours : actions verrouillées
        ctx.sender.started.connect(self._catalog_started)       # envoi depuis le catalogue : tuiles « envoi… »
        ctx.sender.progress.connect(self._catalog_progress)
        ctx.sender.finished.connect(self._catalog_ended)
        ctx.sender.failed.connect(self._catalog_ended)
        left = QWidget()
        lb = QHBoxLayout(left)
        lb.setContentsMargins(0, 0, 0, 0)
        lb.addWidget(self.refresh_btn)
        lb.addWidget(self.rename_btn)
        lb.addWidget(self.delete_btn)
        lb.addWidget(self.stop_btn)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 10)              # mêmes marges que la page « Bobines »
        lay.setSpacing(10)
        lay.addWidget(self.title)
        lay.addWidget(self.subtitle)
        lay.addWidget(head)
        lay.addWidget(self.update_banner)
        lay.addWidget(self.views, 1)
        lay.addLayout(_footer(left, self.reboot_btn))
        ctx.link.changed.connect(self._show_link)
        self._show_link(ctx.link.state)
        self.refresh()

    def _set_icons(self, t) -> None:
        self.settings_btn.setIcon(icons.icon("settings", t, 18))

    def _emit_pattern(self) -> None:
        sel = self.grid.selectedItems()
        m = sel[0].data(MotifRole) if len(sel) == 1 else None
        if m is not None:
            self.pattern_selected.emit(m.id)

    def _show_update(self) -> None:
        ku = self._ctx.key_update
        self.update_banner.setVisible(ku.offer)
        self.update_btn.setText(ku.button_label)
        self.update_label.setText(ku.text if ku.pending else tr("Version du logiciel de la clé inconnue : mise à jour possible par USB"))

    # --- état de la clé ---------------------------------------------------------------------------------
    def _show_link(self, st: lk.LinkState) -> None:
        self.simulated = self._ctx.dongle.simulated
        self.badge.setVisible(self.simulated)
        prev, self._link_kind = getattr(self, "_link_kind", None), st.kind
        if prev is not None and prev != st.kind and self.isVisible() and self.views.currentIndex() == PAGE_EMPTY:
            QTimer.singleShot(0, self.refresh)            # la clé (re)devient joignable : la page se met à jour seule
        url = self._ctx.dongle.url
        parts = [st.label]
        if url and not self.simulated:
            parts.append(url.split("//", 1)[-1].rstrip("/"))
        status = self._ctx.dongle.state.status
        if status is not None and status.ip and status.ip not in parts[-1]:
            parts.append(status.ip)
        if st.free is not None:
            parts.append(lk.space_text(st.free))
        self.link_label.setText(" · ".join(parts))

    def _empty(self, title: str, text: str, retry: bool) -> None:
        self.empty_title.setText(title)
        self.empty_text.setText(text)
        self.retry_btn.setVisible(retry)
        self.views.setCurrentIndex(PAGE_EMPTY)
        self._prov.clear()
        self.grid.clear()
        self._sync_buttons()

    def _sync_buttons(self, *_a) -> None:
        listing = self.views.currentIndex() == PAGE_LIST
        # aucune action sur la clé pendant un dépôt, un envoi de motifs ou une autre opération de la clé
        free = listing and not self._sending and not self._ctx.sending and not self._ctx.key_busy
        n = len(self.grid.selectedItems())
        self.refresh_btn.setEnabled(free and self._ctx.dongle.url is not None)
        self.delete_btn.setEnabled(free and n > 0)
        for btn, feat, what in ((self.rename_btn, c.FEATURE_RENAME, tr("renommer les fichiers")),
                                (self.reboot_btn, c.FEATURE_REBOOT, tr("redémarrer la clé à distance"))):
            ok = self._supports(feat)
            btn.setToolTip("" if ok else outdated_tip().format(what))
            btn.setEnabled(free and ok and (btn is self.reboot_btn or n == 1))

    def _supports(self, feature: str) -> bool:
        """Le firmware annonce la capacité (simulation : toujours ; état inconnu : on laisse essayer)."""
        status = self._ctx.dongle.state.status
        return self.simulated or status is None or feature in status.features

    def _set_status(self, text: str, tone: str = "neutral") -> None:
        self.status.setText(text)
        self.status.setProperty("tone", tone)
        _repolish(self.status)

    # --- réseau (fil de travail) ---------------------------------------------------------------------------
    def _run(self, job, done, label: str, uploading: bool = False) -> None:
        self._set_status(label)
        if not uploading:
            self.bar.setRange(0, 0)                  # indéterminée : lecture / suppression
            self.bar.setVisible(True)
        self.refresh_btn.setEnabled(False)
        self.delete_btn.setEnabled(False)
        self.rename_btn.setEnabled(False)
        self.reboot_btn.setEnabled(False)
        self._stop_thumbs()                          # la clé sert à autre chose : plus de téléchargement d'aperçus
        ctx = self._ctx

        def work(tc):
            client = ctx.dongle.make_client()
            try:
                return job(client, tc) if uploading else job(client)
            except Exception as exc:     # noqa: BLE001 - seule une clé injoignable justifie « Clé injoignable »
                self._unreachable = isinstance(exc, (DongleUnreachable, DongleTimeout))
                raise
            finally:
                client.close()

        def finished():
            if uploading:                            # avant tout accès au widget (peut être détruit)
                ctx.key_busy = False
                ctx.dongle.resume()
            self._run_finished()

        if uploading:
            ctx.key_busy = True
            ctx.dongle.suspend()
        self._worker = ctx.runner.submit(work, key="key-files", on_result=done, on_error=self._failed,
                                         on_progress=self._on_progress, on_event=self._on_event,
                                         on_finished=finished)
        if self._worker is None:                     # exécuteur fermé
            finished()

    def _run_finished(self) -> None:
        self._sending = False
        self._worker = None
        self.bar.setVisible(False)
        self.stop_btn.setVisible(False)
        self.drop_hint.setText(drop_hint_text())
        self._prov_clear()
        self._sync_buttons()
        self._start_thumbs()

    def _on_progress(self, done: int, total: int, text: str) -> None:
        if self._sending:
            self.bar.setRange(0, max(total, 1))
            self.bar.setValue(done)
            self._set_status(text)

    def _on_event(self, ev) -> None:
        self._prov_update(*ev)                       # (rang, octets envoyés, taille) du fichier en cours

    def _stop_upload(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
            self.stop_btn.setEnabled(False)
            self._set_status(tr("Annulation en cours…"), "warn")

    def _failed(self, message: str) -> None:
        files, self._partial = getattr(self, "_partial", None), None
        if files is not None:
            self._show(files)
            self._set_status(f"⚠ {message}", "error")
            return
        if self.views.currentIndex() == PAGE_LIST and self.grid.count():
            self._set_status(f"⚠ {message}", "error")      # liste déjà affichée : on la garde
            return
        if not getattr(self, "_unreachable", True):          # erreur HTTP / fichier : le message de l'exception
            self._empty(tr("Opération impossible"), message, retry=True)
            return
        advice = tr("Vérifiez qu'elle est allumée (écran de la clé), sur le même Wi-Fi que ce Mac, puis réessayez.")
        has_advice = advice.split()[0] in message
        self._empty(tr("Clé injoignable"), message if has_advice else f"{message}\n{advice}", retry=True)

    def refresh(self) -> None:
        if self._ctx.dongle.url is None:
            self._empty(tr("Aucune clé configurée"),
                        tr("Reliez une clé Bernina pour voir son contenu depuis ce Mac."), retry=False)
            return
        self.views.setCurrentIndex(PAGE_LIST)
        self._run(kf.listing, self._show, tr("Lecture du contenu de la clé…"))

    def _show(self, files) -> None:
        self.views.setCurrentIndex(PAGE_LIST)
        fresh = {n.casefold() for n in self.highlight}
        groups = kf.group_files(files)
        matched = self._match_catalogue(groups) if self._loader is not None else {}
        self._prov.clear()
        self.grid.clear()
        self._stop_thumbs()
        jobs = []
        for g in groups:
            new = any(n.casefold() in fresh for n in g.names)
            it = QListWidgetItem(g.main.name)
            it.setData(GroupRole, g)
            it.setData(MotifRole, matched.get(g.stem.casefold()))
            it.setData(NewRole, new)
            pix_key = (g.stem.casefold(), g.main.sha256)
            it.setData(PixRole, self._pix.get(pix_key))
            if g.has(".EXP") and matched.get(g.stem.casefold()) is None and pix_key not in self._pix:
                jobs.append((pix_key, g.main, next((f for f in g.files if kf.ext(f.name) == ".INF"), None)))
            sha = tr("Empreinte SHA-256 : {sha}", sha=g.main.sha256) + "\n" if g.main.sha256 else ""
            it.setToolTip((tr("Vient d'être envoyé") + "\n" if new else "") + sha + "\n".join(
                f"{f.name} · {human_size(f.size)}" for f in g.files))
            it.setSizeHint(self.delegate.sizeHint(None, None))
            self.grid.addItem(it)
        if self.highlight:
            present, missing = kf.presence(files, self.highlight)
            if missing:
                self._set_status("⚠ " + tr("Absent de la clé : {names}", names=", ".join(missing)), "warn")
            else:
                self._set_status("✓ " + tr("{present} sur la clé (en avant) · {total} au total.",
                                           present=trn(len(present), "{n} motif envoyé présent", "{n} motifs envoyés présents"),
                                           total=trn(len(groups), "{n} motif", "{n} motifs")), "ok")
        elif files:
            self._set_status(tr("{designs} sur la clé ({files}).", designs=trn(len(groups), "{n} motif", "{n} motifs"),
                                files=trn(len(files), "{n} fichier", "{n} fichiers")))
        else:
            self._set_status(tr("La carte de la clé est vide."))
        self._sync_buttons()
        self._thumb_jobs = jobs
        self._start_thumbs()

    # --- vignettes des fichiers hors catalogue (téléchargées une fois, puis cache disque) ------------------------
    def _thumbs_blocked(self) -> bool:
        return (self._sending or self._ctx.sending or self._ctx.key_busy or self._no_download
                or self._ctx.dongle.url is None)

    def _stop_thumbs(self) -> None:
        self._thumb_gen += 1
        if self._thumb_worker is not None:
            self._thumb_worker.cancel()
            self._thumb_worker = None

    def _start_thumbs(self) -> None:
        if not self._thumb_jobs or self._thumbs_blocked():      # bloqué : les tâches attendent la fin de l'opération
            return
        jobs, self._thumb_jobs = self._thumb_jobs, []
        if not self._supports(c.FEATURE_DOWNLOAD):      # firmware ancien : le pictogramme reste
            self._no_download = True
            return
        ctx, gen = self._ctx, self._thumb_gen

        def work(tc):
            store = ThumbStore(paths.cache_dir() / "key-thumbs")
            client = ctx.dongle.make_client()
            try:
                for key, exp, inf in jobs:
                    if tc.cancelled:
                        break
                    try:
                        png = kf.remote_thumb(client, store, exp, inf)
                    except DongleOutdated:
                        tc.event(("outdated", gen))
                        break
                    except DongleError as exc:
                        if isinstance(exc, (DongleUnreachable, DongleTimeout)):
                            break                       # clé muette : inutile d'insister
                        continue                        # fichier occupé / absent : pictogramme
                    if png is not None:
                        tc.event(("thumb", gen, key, QImage(str(png))))   # QImage : sûr hors thread UI
            finally:
                client.close()

        self._thumb_worker = ctx.runner.submit(work, key="key-thumbs", on_event=self._thumb_event)

    def _thumb_event(self, ev) -> None:
        if ev[1] != self._thumb_gen:
            return
        if ev[0] == "outdated":
            self._no_download = True
            return
        _kind, _gen, key, img = ev
        if img.isNull():
            return
        pm = self._pix[key] = QPixmap.fromImage(img)
        for r in range(self.grid.count()):
            it = self.grid.item(r)
            g = it.data(GroupRole)
            if it.data(ProvRole) is None and (g.stem.casefold(), g.main.sha256) == key:
                it.setData(PixRole, pm)

    # --- tuiles provisoires « envoi… » (dépôt Finder et envoi depuis le catalogue) ----------------------------------
    def _prov_begin(self, entries: list[tuple[int, str, int]]) -> None:
        """`entries` : (rang de progression, nom, taille). Un radical déjà affiché n'a pas de tuile provisoire."""
        self._prov_clear()
        have = {g.stem.casefold() for r in range(self.grid.count())
                if (g := self.grid.item(r).data(GroupRole)) is not None}
        for n, name, size in entries:
            stem = name.rsplit(".", 1)[0].casefold()
            self._prov_rank[n] = stem
            self._prov_last[stem] = max(n, self._prov_last.get(stem, 0))
            if stem in have or stem in self._prov:
                continue
            it = QListWidgetItem(name)
            it.setData(GroupRole, kf.KeyGroup((c.RemoteFile(name, size, ""),)))
            it.setData(ProvRole, -1)
            it.setToolTip(tr("{name} · envoi en cours", name=name))
            it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsSelectable)      # aucune action sur un fichier pas encore là
            it.setSizeHint(self.delegate.sizeHint(None, None))
            self.grid.addItem(it)
            self._prov[stem] = it

    def _prov_update(self, n: int, sent: int, size: int) -> None:
        stem = self._prov_rank.get(n)
        for s, it in self._prov.items():
            if s != stem and self._prov_last[s] < n:         # rang dépassé : fichier envoyé, relecture à venir
                it.setData(ProvRole, 100)
        it = self._prov.get(stem)
        if it is not None:
            it.setData(ProvRole, max(it.data(ProvRole), sent * 100 // size if size else 0))

    def _prov_clear(self) -> None:
        for it in self._prov.values():
            if (r := self.grid.row(it)) >= 0:
                self.grid.takeItem(r)
        self._prov.clear()
        self._prov_rank.clear()
        self._prov_last.clear()

    def _catalog_started(self, _simulated: bool) -> None:
        if not self._sending and self._ctx.dongle.url is not None:
            self._cat_sending = True
            self._stop_thumbs()
            self._prov_begin(self._ctx.sender.pending())

    def _catalog_progress(self, n: int, _total: int, _name: str, sent: int, size: int, _done: int, _all: int) -> None:
        if self._cat_sending:
            self._prov_update(n, sent, size)

    def _catalog_ended(self, *_a) -> None:
        if self._cat_sending:
            self._cat_sending = False
            self._prov_clear()
            if self.views.currentIndex() == PAGE_LIST:
                self.refresh()                               # vraies tuiles à la place des provisoires

    def _match_catalogue(self, groups) -> dict:
        """Motif du catalogue de chaque tuile (radical sans casse -> Motif) : par SHA-256, puis par nom."""
        repo, out = MotifRepo(self._ctx.db), {}
        try:
            for g in groups:
                uid = repo.unit_for_remote(g.main.sha256, g.main.name)
                if uid is not None and (m := repo.get(uid)) is not None:
                    out[g.stem.casefold()] = m
        except Exception:                      # noqa: BLE001 - base fermée / changée : pictogrammes seuls
            return {}
        return out

    def _thumb_loaded(self, _id: int) -> None:
        self.grid.viewport().update()

    def selected_groups(self) -> list[kf.KeyGroup]:
        return [it.data(GroupRole) for it in self.grid.selectedItems()]

    def selected_name(self) -> str | None:
        """Nom du fichier principal de la première tuile sélectionnée."""
        sel = self.selected_groups()
        return sel[0].main.name if sel else None

    def delete_selected(self) -> bool:
        groups = self.selected_groups()
        if not groups or self._ctx.sending or self._ctx.key_busy:
            return False
        names = [n for g in groups for n in g.names]
        label = f"« {groups[0].main.name} »" if len(groups) == 1 else trn(len(groups), "{n} motif", "{n} motifs")
        if not dialogs.confirm(self, tr("Supprimer de la clé"), tr("Supprimer {label} de la clé ?", label=label),
                               tr("Seront effacés de la carte SD de la clé (pas de votre catalogue) :") + "\n" + "\n".join(names),
                               tr("Supprimer"), tr("Annuler")):
            return False
        self._run(lambda cl: kf.delete(cl, names), self._show, tr("Suppression de {files}…", files=trn(len(names), "{n} fichier", "{n} fichiers")))
        return True

    # --- menu contextuel -------------------------------------------------------------------------------------
    def build_menu(self) -> QMenu:
        menu = QMenu(self)
        for text, icon, btn in ((tr("Renommer…"), "edit", self.rename_btn), (tr("Supprimer…"), "trash", self.delete_btn)):
            act = menu.addAction(icons.icon(icon, self.delegate.tokens), text)
            act.setEnabled(btn.isEnabled())
            act.triggered.connect(btn.click)
        return menu

    def _context(self, pos) -> None:
        it = self.grid.itemAt(pos)
        if it is None:
            return
        if not it.isSelected():
            self.grid.clearSelection()
            it.setSelected(True)
        self.build_menu().exec(self.grid.viewport().mapToGlobal(pos))

    def rename_selected(self, overwrite_name: str | None = None) -> bool:
        """Renomme la ligne sélectionnée (saisie du nouveau nom ; `overwrite_name` : remplacement confirmé)."""
        old = self.selected_name()
        if not old or not self.rename_btn.isEnabled():
            return False
        if overwrite_name is None:
            stem = old.rsplit(".", 1)[0]
            typed = dialogs.ask_text(self, tr("Renommer sur la clé"), tr("Nouveau nom pour « {old} » :", old=old), stem)
            if typed is None or not typed.strip():
                return False
            new = kf.renamed_name(old, typed)
            if new == old:
                return False
            if (msg := c.validate_file_name(new)):
                self._set_status(f"⚠ {msg}", "error")
                return False
        else:
            new = overwrite_name

        def job(client):
            try:
                return kf.rename(client, old, new, overwrite=overwrite_name is not None)
            except DongleConflict as exc:
                if exc.code == c.E_EXISTS:
                    return None
                if exc.code in BUSY_CODES:
                    raise DongleError(busy_text()) from exc
                raise
        self._run(job, lambda res: self._renamed(res, old, new), tr("Renommage de {old}…", old=old))
        return True

    def _renamed(self, res, old: str, new: str) -> None:
        if res is None:                               # nom déjà pris sur la clé
            if dialogs.confirm(self, tr("Fichier déjà sur la clé"), tr("« {new} » existe déjà sur la clé.", new=new),
                               tr("Le remplacer par le fichier renommé ?"), tr("Remplacer")):
                QTimer.singleShot(0, lambda: self.rename_selected(new))
            else:
                self._set_status(tr("Renommage annulé : ce nom est déjà pris."), "warn")
            return
        files, final, done, warnings = res
        self.highlight = [final]
        self._show(files)
        self._ctx.dongle.check_now()
        extra = f" (+ {' + '.join(e[1:] for e in done)})" if done else ""
        self._set_status(tr("✓ {old} renommé en {final}", old=old, final=final) + extra + "".join(f"\n⚠ {w}" for w in warnings),
                         "warn" if warnings else "ok")

    def reboot_key(self) -> bool:
        if not self.reboot_btn.isEnabled():
            return False
        if not dialogs.confirm(self, tr("Redémarrer la clé"), tr("Redémarrer la clé ?"),
                               tr("La clé redémarre en ~10 s ; la machine verra la carte disparaître puis revenir."),
                               tr("Redémarrer"), tr("Annuler")):
            return False
        self._run(lambda cl: cl.reboot(), self._rebooting, tr("Redémarrage de la clé…"))
        return True

    def _rebooting(self, _res) -> None:
        self._set_status(tr("Redémarrage de la clé…"))
        self._reboot_timer.start(REBOOT_DELAY_MS)       # puis relecture ; le polling constate le retour
        self._ctx.dongle.check_now()

    # --- dépôt libre de fichiers du Finder -------------------------------------------------------------------
    def _drop_paths(self, e) -> list[str]:
        return [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]

    def _set_drop(self, on: bool) -> None:
        self.list_page.setProperty("drop", "ok" if on else None)
        _repolish(self.list_page)

    def dragEnterEvent(self, e) -> None:
        if (self._ctx.dongle.url is not None and not self._sending and not self._ctx.sending
                and not self._ctx.key_busy and (self._drop_paths(e) or motif_drag.decode(e.mimeData()))):
            self._set_drop(True)
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragLeaveEvent(self, e) -> None:
        self._set_drop(False)
        super().dragLeaveEvent(e)

    def dropEvent(self, e) -> None:
        self._set_drop(False)
        paths = self._drop_paths(e)
        ids = [] if paths else motif_drag.decode(e.mimeData())
        if ids and self._ctx.dongle.url is not None and not self._sending and not self._ctx.sending \
                and not self._ctx.key_busy:
            e.acceptProposedAction()
            # motifs du catalogue : même flux que « Envoyer avec sécurité », lancé hors de la boucle de glissement
            QTimer.singleShot(0, lambda: self.secure_send_requested.emit(ids))
        elif paths:
            e.acceptProposedAction()
            self.handle_paths(paths)

    def handle_paths(self, paths: list[str]) -> None:
        """Fichiers déposés : alerte « Transfert libre » (sauf si désactivée), sinon envoi direct."""
        if not paths or self._sending or self._ctx.sending or self._ctx.dongle.url is None:
            return
        if self._ctx.settings.get(KEY_DROP_WARNING_OFF):
            self._upload(list(paths))
            return
        self._pending = list(paths)
        ids = MotifRepo(self._ctx.db).ids_for_paths(self._pending)
        self._secure_ids = ids
        self.secure_btn.setEnabled(bool(ids))
        self.secure_btn.setToolTip("" if ids else tr("Ces fichiers ne sont pas dans votre catalogue"))
        self.never_box.setChecked(False)
        self.views.setCurrentIndex(PAGE_ALERT)
        self._sync_buttons()

    def _cancel_drop(self) -> None:
        self._pending = []
        self.views.setCurrentIndex(PAGE_LIST)
        self._sync_buttons()

    def _secure(self) -> None:
        self._pending = []
        self.views.setCurrentIndex(PAGE_LIST)
        self._sync_buttons()
        self.secure_send_requested.emit(list(self._secure_ids))

    def _continue_drop(self) -> None:
        if self.never_box.isChecked():
            self._ctx.settings.set(KEY_DROP_WARNING_OFF, True)
        paths, self._pending = self._pending, []
        self._upload(paths)

    def _upload(self, paths: list[str], overwrite: bool = False) -> None:
        status = self._ctx.dongle.state.status
        max_size = status.max_upload if status is not None else None
        self._sending = True
        self.views.setCurrentIndex(PAGE_LIST)
        self.bar.setRange(0, 1)
        self.bar.setValue(0)
        self.bar.setVisible(True)
        self.stop_btn.setEnabled(True)
        self.stop_btn.setVisible(True)
        self.drop_hint.setText(drop_busy_text())
        self._prov_begin([(i, p.name, size) for i, (p, size) in enumerate(kf.plan_upload(paths, max_size)[0], 1)])

        def job(client, tc):
            if sys.platform == "darwin":
                key_setup.eject_if_mounted()          # la carte montée sur le Mac bloquerait l'écriture ; jamais bloquant
            todo, _ = kf.plan_upload(paths, max_size)
            sizes = [size for _p, size in todo]
            total = sum(sizes)

            def progress(i, n, name, sent_bytes, size):
                pct = " — " + tr("{pct} %", pct=sent_bytes * 100 // size) if size else ""
                text = tr("Envoi {i}/{n} : {name}", i=i, n=n, name=name) + pct if n > 1 else tr("Envoi de {name}…", name=name)
                tc.progress(sum(sizes[:i - 1]) + sent_bytes, total, text)
                tc.event((i, sent_bytes, size))
            try:
                sent, refused = self._upload_once(client, paths, overwrite, max_size, progress, tc.cancel)
            except DongleError as exc:
                if isinstance(exc, DongleConflict) and exc.code == c.E_EXISTS:
                    return None
                try:
                    self._partial = kf.listing(client)       # envoi partiel : la liste est relue
                except Exception:                            # noqa: BLE001
                    self._partial = None
                if isinstance(exc, DongleConflict) and exc.code in BUSY_CODES:
                    raise DongleError(busy_text()) from exc
                raise
            return sent, refused, kf.listing(client), tc.cancelled

        self._run(job, lambda res: self._uploaded(res, paths), tr("Envoi de {files}…", files=trn(len(paths), "{n} fichier", "{n} fichiers")),
                  uploading=True)

    @staticmethod
    def _upload_once(client, paths, overwrite, max_size, progress=None, cancel=None):
        """Envoi ; clé occupée (opération en cours / USB) : un seul réessai après `retry_after` (1 s par défaut)."""
        try:
            return kf.upload_files(client, paths, overwrite, max_size, progress=progress, cancel=cancel)
        except DongleConflict as exc:
            if exc.code not in BUSY_CODES:
                raise
            time.sleep(exc.retry_after if exc.retry_after is not None else 1.0)
            return kf.upload_files(client, paths, overwrite, max_size, progress=progress, cancel=cancel)

    def _uploaded(self, res, paths: list[str]) -> None:
        if res is None:                               # nom déjà pris sur la clé
            if dialogs.confirm(self, tr("Fichier déjà sur la clé"), tr("Un ou plusieurs fichiers existent déjà sur la clé."),
                               tr("Les remplacer par les fichiers déposés ?"), tr("Remplacer")):
                QTimer.singleShot(0, lambda: self._upload(paths, overwrite=True))   # après `finished` de cet envoi
            else:
                self._set_status(tr("Envoi annulé : fichiers déjà présents sur la clé."), "warn")
            return
        sent, refused, files, cancelled = res
        self.highlight = sent
        self._show(files)
        if cancelled:
            self._set_status(tr("Envoi annulé — {files} avant l'arrêt",
                                files=trn(len(sent), "{n} fichier envoyé", "{n} fichiers envoyés")), "warn")
            return
        lines = ["✓ " + trn(len(sent), "{n} fichier envoyé", "{n} fichiers envoyés")] if sent else []
        lines += [f"✗ {name} : {why}" for name, why in refused]
        self._set_status("\n".join(lines) or tr("Rien à envoyer."), "warn" if refused else "ok")
