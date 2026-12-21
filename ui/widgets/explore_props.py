"""Fiche d'un résultat d'exploration (onglet Propriétés) : champs immédiats, page produit lue en arrière-plan."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QLinearGradient, QPainter, QPixmap, QTransform
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from core import currency, explore, explore_detail
from core.explore_sources.pricing import FREE, pricing
from core.i18n import tr
from ui import anim, style
from ui.theme import icons
from ui.widgets.flow import FlowLayout

IMG_H = 180                     # hauteur fixe de l'image (placeholder compris) : pas de saut de mise en page


REL_W, REL_H = 72, 54                   # vignettes « Designs similaires »
SKEL_LINE = 12                          # hauteur d'une ligne d'emplacement vide


class Skeleton(QWidget):
    """Lignes grises d'emplacement (champ pas encore connu) ; reflet qui passe tant que les animations sont permises."""

    def __init__(self, widths=(1.0, 0.85, 0.6), parent=None) -> None:
        super().__init__(parent)
        self._w = tuple(widths)
        self._x = 0.0
        self.setFixedHeight(len(self._w) * (SKEL_LINE + 6) + 2)
        self._timer = QTimer(self, interval=60)
        self._timer.timeout.connect(self._tick)

    def _tick(self) -> None:
        self._x = (self._x + 0.06) % 1.0
        self.update()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if anim.enabled():
            self._timer.start()

    def hideEvent(self, e) -> None:
        super().hideEvent(e)
        self._timer.stop()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        base = self.palette().color(self.foregroundRole()).toRgb()   # copie : la palette ne change pas
        base.setAlphaF(0.10)
        for i, frac in enumerate(self._w):
            r = QRectF(0, 2 + i * (SKEL_LINE + 6), max(8.0, self.width() * frac), SKEL_LINE)
            p.setBrush(base)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(r, SKEL_LINE / 2, SKEL_LINE / 2)
            if self._timer.isActive():
                g = QLinearGradient(self.width() * (self._x * 2 - 1), 0, self.width() * (self._x * 2), 0)
                hi, clear = base.toRgb(), base.toRgb()
                hi.setAlphaF(0.18)
                clear.setAlphaF(0.0)
                g.setColorAt(0, clear)
                g.setColorAt(0.5, hi)
                g.setColorAt(1, clear)
                p.setBrush(g)
                p.drawRoundedRect(r, SKEL_LINE / 2, SKEL_LINE / 2)


def _num(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".").replace(".", ",") if v != int(v) else str(int(v))


def dims_display(dims: str) -> str:
    """« 100x150 » (mm) -> « 10 × 15 cm · 100 × 150 mm » ; texte inconnu rendu tel quel."""
    try:
        w, h = (float(p.replace(",", ".")) for p in dims.lower().replace("×", "x").split("x"))
    except ValueError:
        return dims
    return f"{_num(w / 10)} × {_num(h / 10)} cm · {_num(w)} × {_num(h)} mm"


class ExploreSheet(QWidget):
    detail_ready = Signal(int, object)          # id synthétique, Result complété par la page produit
    image_ready = Signal(int, object)           # id synthétique, QPixmap affiché dans la fiche (vignette de la grille si absente)

    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._mid: int | None = None
        self._r: explore.Result | None = None
        self._site_type = "free"
        self.select_by_url: Callable[[str], bool] | None = None    # URL d'une fiche liée -> sélectionnée si déjà dans les résultats
        self._shown = None                      # Result affiché (complété)
        self._detail: dict | None = None
        self._loading = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.image = QLabel()
        self.image.setProperty("role", "preview")
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image.setFixedHeight(IMG_H)
        self.image.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._pm: QPixmap | None = None
        self._urls: list[str] = []              # images de la fiche (vignette en tête) ; plusieurs : carrousel
        self._idx = 0
        self._pms: dict[str, QPixmap] = {}
        self._failed: set[str] = set()          # images illisibles (affichées comme telles, pas retentées)
        self._inflight: set[str] = set()
        self._rel_pms: dict[str, QPixmap] = {}
        self.title = QLabel()
        self.title.setProperty("role", "pageTitle")
        self.title.setWordWrap(True)
        self.title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.prev_btn, self.next_btn = QToolButton(), QToolButton()
        self.counter = QLabel()
        self.counter.setProperty("role", "secondary")
        for btn, name, d in ((self.prev_btn, tr("Image précédente"), -1), (self.next_btn, tr("Image suivante"), 1)):
            btn.setAutoRaise(True)
            btn.setToolTip(name)
            style.name(btn, name)
            btn.clicked.connect(lambda _c=False, d=d: self._step(d))
        self.nav = QWidget()                    # carrousel : flèches et « 1/3 », visible seulement s'il y a plusieurs images
        nl = QHBoxLayout(self.nav)
        nl.setContentsMargins(0, 0, 0, 0)
        nl.addStretch(1)
        for w in (self.prev_btn, self.counter, self.next_btn):
            nl.addWidget(w)
        nl.addStretch(1)
        self.source = QLabel()
        self.source.setProperty("role", "badge")
        self.formats_host = QWidget()           # formats : pastilles qui passent à la ligne
        FlowLayout(self.formats_host)
        self.price_title = self._section(tr("Prix"))
        self.price_badge = QLabel()
        self.price_badge.setProperty("role", "badge")
        self.tags_title = self._section(tr("Tags"))
        self.tags_host = QWidget()
        FlowLayout(self.tags_host)
        self.details_title = self._section(tr("Détails"))
        self._rows: dict[str, tuple[QWidget, QLabel]] = {}
        rows = QVBoxLayout()
        for key, cap in (("dims", tr("Dimensions")), ("author", tr("Auteur"))):
            host, val = self._row(cap)
            self._rows[key] = (host, val)
            rows.addWidget(host)
        self.skel_desc = Skeleton((1.0, 0.9, 0.55))      # description pas encore connue : emplacement vide
        self.skel_rows = Skeleton((0.7, 0.5))           # idem pour les champs (dimensions, auteur)
        self.colors_title = self._section(tr("Couleurs"))
        self.colors_host = QWidget()
        FlowLayout(self.colors_host)
        self.specs_title = self._section(tr("Détails techniques"))
        self.specs_host = QWidget()
        QVBoxLayout(self.specs_host).setContentsMargins(0, 0, 0, 0)
        self.related_title = self._section(tr("Designs similaires"))
        self.related_host = QWidget()
        FlowLayout(self.related_host)
        self.desc_title = self._section(tr("Description"))
        self.desc = QLabel()
        self.desc.setWordWrap(True)
        self.desc.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.status = QLabel()
        self.status.setProperty("role", "secondary")
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(self.status.fontMetrics().height() * 2)    # une à deux lignes réservées
        self.status.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.refresh_btn = QToolButton()
        self.refresh_btn.setAutoRaise(True)
        self.refresh_btn.setToolTip(tr("Rafraîchir la fiche"))
        style.name(self.refresh_btn, tr("Rafraîchir la fiche"))
        self.refresh_btn.clicked.connect(self.refresh)
        foot = QHBoxLayout()
        foot.addWidget(self.status, 1)
        foot.addWidget(self.refresh_btn, 0, Qt.AlignmentFlag.AlignTop)
        self.open_btn = QPushButton(tr("Ouvrir la page"))
        self.open_btn.setProperty("role", "primary")
        self.open_btn.setMinimumHeight(36)
        style.name(self.open_btn, tr("Ouvrir la page"))
        self.open_btn.clicked.connect(self._open)
        for w in (self.title, self.image, self.nav):
            lay.addWidget(w)
        top = QHBoxLayout()
        top.addWidget(self.source)
        top.addWidget(self.formats_host, 1)
        lay.addLayout(top)
        lay.addWidget(self.desc_title)
        lay.addWidget(self.desc)
        lay.addWidget(self.price_title)
        pl = QHBoxLayout()
        pl.addWidget(self.price_badge)
        pl.addStretch(1)
        lay.addLayout(pl)
        lay.addWidget(self.tags_title)
        lay.addWidget(self.tags_host)
        lay.addWidget(self.details_title)
        lay.addLayout(rows)
        for w in (self.skel_rows, self.skel_desc, self.colors_title, self.colors_host, self.specs_title, self.specs_host,
                  self.related_title, self.related_host):
            lay.addWidget(w)
        lay.addLayout(foot)
        lay.addWidget(self.open_btn)

    @staticmethod
    def _section(text: str) -> QLabel:
        lab = QLabel(text)
        lab.setProperty("role", "caption")
        lab.setProperty("block", "true")
        lab.setContentsMargins(0, 8, 0, 4)
        return lab

    @staticmethod
    def _row(cap: str):
        host = QWidget()
        row = QHBoxLayout(host)
        row.setContentsMargins(0, 0, 0, 0)
        c = QLabel(cap)
        c.setProperty("role", "secondary")
        c.setMinimumWidth(64)
        c.setAlignment(Qt.AlignmentFlag.AlignTop)
        v = QLabel()
        v.setWordWrap(True)
        v.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(c)
        row.addWidget(v, 1)
        return host, v

    def set_tokens(self, t) -> None:
        self.prev_btn.setIcon(self._flip(icons.pixmap("chevron-right", t.text, 18)))
        self.next_btn.setIcon(icons.icon("chevron-right", t, 18))
        self.refresh_btn.setIcon(icons.icon("refresh", t, 18))
        self.open_btn.setIcon(icons.icon("link", t, 18))

    @staticmethod
    def _flip(pm: QPixmap) -> QIcon:
        return QIcon(pm.transformed(QTransform().scale(-1, 1)))      # chevron gauche = chevron droit retourné

    # --- affichage ---------------------------------------------------------------------------------
    def show_result(self, mid: int, r: explore.Result, site_type: str = "free") -> None:
        self._mid, self._r, self._site_type = mid, r, site_type or "free"
        self._detail, self._loading = None, False
        self._idx, self._urls, self._pms, self._failed, self._inflight, self._rel_pms = 0, [], {}, set(), set(), {}
        self._set_image(None)
        self.nav.hide()
        ld = getattr(self._ctx, "thumb_loader", None)       # image déjà chargée pour la grille : affichée sans attendre
        pm = ld.external(mid) if ld is not None else None
        if pm is not None and not pm.isNull() and r.thumb_url:
            self._pms[r.thumb_url] = pm
        data, stale = explore_detail.cached(r.page_url, self._ttl())
        self._detail = data                              # erreur récente en cache incluse : affichée sans retenter
        self._render()                                   # charge l'image courante si la fiche en a
        if data is None or stale:
            self._fetch(False)
        else:                                            # fiche fraiche : une requête de la sélection précédente ne doit plus aboutir
            self._ctx.runner.submit(lambda tc: None, key="explore-detail")

    def refresh(self) -> None:
        if self._r is not None:
            self._fetch(True)

    def _ttl(self) -> float:
        try:
            return float(self._ctx.settings.get("explore_detail_ttl_h", 24))
        except (TypeError, ValueError):
            return 24.0

    def _fetch(self, force: bool) -> None:
        mid, r, st, ttl = self._mid, self._r, self._site_type, self._ttl()
        self._loading = True
        self._render()
        self._ctx.runner.submit(
            lambda tc: explore_detail.fetch_detail(r, site_type=st, host=explore.site_host(r.source), cancel=tc.cancel,
                                                   force=force, ttl_h=ttl),
            key="explore-detail", on_result=lambda d: self._on_detail(mid, d),
            on_error=lambda e: self._on_detail(mid, {"ok": False, "error": str(e), "fetched_at": 0}))

    def _on_detail(self, mid: int, d) -> None:
        if mid != self._mid or not d:                    # sélection changée, ou annulé ({})
            return
        self._loading = False
        self._detail = d
        self._render()
        if d.get("ok"):
            self.detail_ready.emit(mid, self._shown)

    def _step(self, d: int) -> None:
        if len(self._urls) > 1:
            self._idx = (self._idx + d) % len(self._urls)
            self._load_image()

    def _load_image(self) -> None:
        """Image courante du carrousel : depuis la mémoire, sinon chargée en tâche de fond ; état visible si absente / en échec."""
        n = len(self._urls)
        self.nav.setVisible(n > 1)
        self.counter.setText(f"{self._idx + 1}/{n}" if n > 1 else "")
        if not n:
            self._placeholder(tr("Chargement de l'image…") if self._loading else "")
            return
        url = self._urls[self._idx]
        if url in self._pms:
            self._set_image(self._pms[url])
        else:
            self._placeholder(tr("Image indisponible") if url in self._failed else tr("Chargement de l'image…"))
        self._fetch_images()

    def _fetch_images(self) -> None:
        """Image courante d'abord, puis les autres de la galerie, en une tâche de fond (une seule à la fois)."""
        order = self._urls[self._idx:] + self._urls[:self._idx]
        todo = [u for u in order if u not in self._pms and u not in self._failed]
        if not todo or all(u in self._inflight for u in todo):
            return
        self._inflight = set(todo)
        mid, src = self._mid, self._r.source

        def load(tc) -> None:
            for u in todo:
                if tc.cancelled:
                    return
                try:
                    tc.event((u, explore.thumbnail(u, src, cancel=tc.cancel)))
                except Exception:                           # image illisible : état « indisponible », pas de blanc
                    tc.event((u, None))

        self._ctx.runner.submit(load, key="explore-detail-img", on_event=lambda ev: self._image(mid, *ev))

    def _image(self, mid: int, url: str, data) -> None:
        if mid != self._mid:
            return
        self._inflight.discard(url)
        pm = QPixmap()
        if data and pm.loadFromData(data):
            self._pms[url] = pm
            self.image_ready.emit(mid, pm)
        else:
            self._failed.add(url)
        if self._urls and self._urls[self._idx] == url:
            self._load_image() if url in self._failed else self._set_image(pm)

    def _placeholder(self, text: str) -> None:
        self._pm = None
        self.image.setPixmap(QPixmap())
        self.image.setText(text)

    def _set_image(self, pm: QPixmap | None) -> None:
        self._pm = pm
        if pm is None or pm.isNull():
            self.image.setPixmap(QPixmap())
            self.image.setText("")
            return
        size = QSize(max(self.image.width(), 1), IMG_H)
        self.image.setPixmap(pm.scaled(size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if self._pm is not None:
            self._set_image(self._pm)

    def _render(self) -> None:
        r, d = self._r, self._detail
        if r is None:
            return
        m = explore_detail.merge(r, d, site_type=self._site_type) if d else r
        self._shown = m
        self.title.setText(m.title)
        self.source.setText(explore.source_names().get(m.source, m.source))
        self.source.setVisible(bool(m.source))
        urls = list(dict.fromkeys(u for u in (m.thumb_url, *m.images) if u))
        if urls != self._urls:                           # la fiche apporte des images : le carrousel s'agrandit
            cur = self._urls[self._idx] if self._urls else None
            self._urls = urls
            self._idx = urls.index(cur) if cur in urls else 0
            if cur != (urls[self._idx] if urls else None):
                self._load_image()
            else:
                self.nav.setVisible(len(urls) > 1)
                self.counter.setText(f"{self._idx + 1}/{len(urls)}" if len(urls) > 1 else "")
                self._fetch_images()                     # autres images de la galerie : en fond
        elif not urls and self._loading:
            self._placeholder(tr("Chargement de l'image…"))
        self._fill(self.formats_host, [str(f).upper() for f in m.formats], "format")
        self.formats_host.setVisible(bool(m.formats))
        free = pricing(m.price, self._site_type) == FREE
        eur = currency.to_eur(m.price)
        badge = tr("Gratuit") if free else eur if eur == m.price else f"{eur} ({m.price})"
        self.price_badge.setText(badge)
        self.price_badge.setVisible(bool(badge))
        self.price_title.setVisible(bool(badge))
        cat = (d or {}).get("category", "")
        tags = list(dict.fromkeys(t for t in (*m.tags, cat) if t))
        self._fill(self.tags_host, tags, "tagbadge")
        self.tags_host.setVisible(bool(tags))
        self.tags_title.setVisible(bool(tags))
        vals = {"dims": dims_display(m.dims) if m.dims else "", "author": (d or {}).get("author", "")}
        for k, (host, lab) in self._rows.items():
            lab.setText(vals[k])
            host.setVisible(bool(vals[k]))
        self.details_title.setVisible(any(vals.values()))
        self.desc.setText(m.description)
        self.desc.setVisible(bool(m.description))
        self.desc_title.setVisible(bool(m.description))
        wait = self._loading and not (d and d.get("ok"))     # page produit en cours de lecture : emplacements pour les champs inconnus
        self.skel_desc.setVisible(wait and not m.description)
        self.skel_rows.setVisible(wait and not any(vals.values()))
        self._fill_extras(d or {})
        self.refresh_btn.setEnabled(not self._loading)
        self.status.setText(self._status_text())

    def _fill_extras(self, d: dict) -> None:
        """Sections issues de la page produit (masquées si vides) : couleurs, détails techniques, designs similaires."""
        colors = [str(c) for c in d.get("colors") or []]
        self._fill(self.colors_host, colors, "tagbadge")
        for w in (self.colors_title, self.colors_host):
            w.setVisible(bool(colors))
        specs = [x for x in d.get("specs") or [] if isinstance(x, (list, tuple)) and len(x) == 2]
        lay = self.specs_host.layout()
        while lay.count():
            lay.takeAt(0).widget().deleteLater()
        for k, v in specs:
            host, val = self._row(str(k))
            val.setText(str(v))
            lay.addWidget(host)
        for w in (self.specs_title, self.specs_host):
            w.setVisible(bool(specs))
        rel = [x for x in d.get("related") or [] if isinstance(x, dict) and x.get("url")]
        if [b.property("url") for b in self.related_host.findChildren(QToolButton)] != [x["url"] for x in rel]:
            self._fill_related(rel)
        for w in (self.related_title, self.related_host):
            w.setVisible(bool(rel))

    def _fill_related(self, rel: list[dict]) -> None:
        lay = self.related_host.layout()
        while lay.count():
            lay.takeAt(0).widget().deleteLater()
        mid, src = self._mid, self._r.source
        for x in rel:
            b = QToolButton()
            b.setAutoRaise(True)
            b.setIconSize(QSize(REL_W, REL_H))
            b.setFixedSize(REL_W + 8, REL_H + 8)
            b.setToolTip(x.get("title") or x["url"])
            style.name(b, x.get("title") or tr("Design similaire"))
            b.setProperty("url", x["url"])
            pm = self._rel_pms.get(x["image"])
            if pm is not None:
                b.setIcon(QIcon(pm))
            b.clicked.connect(lambda _c=False, u=x["url"]: self._open_related(u))
            lay.addWidget(b)
        todo = [x["image"] for x in rel if x.get("image") and x["image"] not in self._rel_pms]
        if not todo:
            return

        def load(tc) -> None:
            for u in todo:
                if tc.cancelled:
                    return
                try:
                    tc.event((u, explore.thumbnail(u, src, cancel=tc.cancel)))
                except Exception:                           # vignette liée manquante : le bouton reste vide
                    continue

        self._ctx.runner.submit(load, key="explore-related-img", on_event=lambda ev: self._related_image(mid, *ev))

    def _related_image(self, mid: int, url: str, data) -> None:
        pm = QPixmap()
        if mid != self._mid or not data or not pm.loadFromData(data):
            return
        self._rel_pms[url] = pm
        rel = {x.get("image"): x["url"] for x in (self._detail or {}).get("related") or [] if isinstance(x, dict) and x.get("url")}
        for b in self.related_host.findChildren(QToolButton):
            if rel.get(url) == b.property("url"):
                b.setIcon(QIcon(pm))

    def _open_related(self, url: str) -> None:
        if self.select_by_url is not None and self.select_by_url(url):
            return
        if url.startswith("https://"):
            QDesktopServices.openUrl(QUrl(url))

    @staticmethod
    def _fill(host: QWidget, texts: list[str], role: str) -> None:
        lay = host.layout()
        while lay.count():
            lay.takeAt(0).widget().deleteLater()
        for t in texts:
            lab = QLabel(t)
            lab.setProperty("role", role)
            lay.addWidget(lab)

    def _status_text(self) -> str:
        d = self._detail
        if self._loading:
            return tr("Mise à jour…") if d and d.get("ok") else tr("Chargement…")
        if d and d.get("error"):
            return tr("Impossible de lire la page : {err}", err=d["error"])
        if d and d.get("ok"):
            return tr("Mis à jour {age}", age=explore_detail.age_text(d["fetched_at"]))
        return ""

    def _open(self) -> None:
        if self._r is not None and self._r.page_url:
            QDesktopServices.openUrl(QUrl(self._r.page_url))
