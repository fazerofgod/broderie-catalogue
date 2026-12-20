"""Ajout / modification d'un site d'Explorer : saisie, type, test réel (méthode d'extraction + liens), enregistrement."""
from __future__ import annotations

from urllib.parse import unquote_plus, urlparse

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QButtonGroup, QDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QRadioButton, QVBoxLayout, QWidget)

from core import explore, explore_detail, explore_extract, explore_links
from core.i18n import tr
from ui import popin, style
from ui.theme import tokens as tk
from ui.widgets.fit_list import FitList, FitScroll, FitTabs
from ui.widgets.image_strip import ImageStrip, placeholder
from ui.widgets.settings.base import button, row

DEFAULT_QUERY = "fleur"
KEY_METHODS = "explore_methods"
STRIP_MAX = 12


class ExploreSiteDialog(QDialog):
    """`ExploreSiteDialog(ctx, site=None, parent=None)` ; `saved(dict)` émis avec le site enregistré, puis `accept()`."""
    saved = Signal(dict)

    def __init__(self, ctx, site: dict | None = None, parent=None) -> None:
        super().__init__(parent)
        self._ctx, self._site = ctx, site
        self._probe: dict | None = None          # diagnostic du dernier test terminé (None : à refaire)
        self._testing = False
        self.setWindowTitle(tr("Modifier le site") if site else tr("Ajouter un site"))
        self.setMinimumWidth(520)
        self.name = QLineEdit(site["name"] if site else "")
        style.name(self.name, tr("Nom du site"))
        self.url = QLineEdit(site["url"] if site else "")
        self.url.setPlaceholderText(tr("https://exemple.com/recherche?q={q}"))
        style.name(self.url, tr("Adresse de recherche du site, {q} remplace les mots cherchés"))
        self.var_btn = button(tr("Insérer la variable"), self._insert_var, tr("Insère {q}, remplacé par les mots recherchés"))
        self.var_btn.setToolTip(tr("Insère {q}, remplacé par les mots recherchés"))
        self.var_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)         # le champ garde sa sélection
        self.free = QRadioButton(tr("Gratuit"))
        self.paid = QRadioButton(tr("Payant"))
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        for b in (self.free, self.paid):
            self.group.addButton(b)
        if site:
            (self.paid if site.get("type") == "paid" else self.free).setChecked(True)
        self.type_hint = style.secondary_label(tr("Gratuit : téléchargement direct possible. Payant : le prix est affiché."))
        self.query = QLineEdit()
        self.query.setPlaceholderText(DEFAULT_QUERY)
        style.name(self.query, tr("Mots recherchés pour le test"))
        self.test_btn = button(tr("Tester"), self._test, tr("Tester la recherche du site"))
        self.status = QLabel()
        self.status.setWordWrap(True)
        style.name(self.status, tr("Résultat du test"))
        self.report = QLabel()
        self.report.setWordWrap(True)
        self.rows = FitList()
        style.name(self.rows, tr("Aperçu des résultats du test"))
        self.rows.hide()
        self.strip = ImageStrip()
        style.name(self.strip, tr("Vignettes analysées"))
        self.strip.hide()
        self.pills = QWidget()
        self.pills.setLayout(QHBoxLayout())
        self.pills.layout().setContentsMargins(0, 0, 0, 0)
        self.pills.hide()
        self.links_line = QLabel()
        self.links_line.hide()
        self.links_toggle = QPushButton(tr("Détails"))
        self.links_toggle.setCheckable(True)
        self.links_toggle.setAutoDefault(False)
        style.name(self.links_toggle, tr("Afficher le détail des liens"))
        self.links_toggle.toggled.connect(lambda on: self.rows.setVisible(on and self.rows.count() > 0))
        self.links_toggle.hide()
        self.first_title = QLabel(tr("Page cible (1er résultat)"))
        self.first_title.setProperty("role", "secondary")
        self.first_image = QLabel()
        self.first_image.setFixedSize(96, 96)
        self.first_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        style.name(self.first_image, tr("Image du premier résultat"))
        self.first_text = QLabel()
        self.first_text.setWordWrap(True)
        self.first_text.setTextFormat(Qt.TextFormat.PlainText)
        self.first_text.setAlignment(Qt.AlignmentFlag.AlignTop)
        style.name(self.first_text, tr("Premier résultat : champs récupérables sur la page du motif"))
        self.first = QWidget()
        fl = QVBoxLayout(self.first)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.addWidget(self.first_title)
        fr = QHBoxLayout()
        fr.addWidget(self.first_image)
        fr.addWidget(self.first_text, 1)
        fl.addLayout(fr)
        self.first.hide()
        self.save_btn = QPushButton(tr("Enregistrer"))
        self.save_btn.setAutoDefault(False)
        style.name(self.save_btn, tr("Enregistrer le site"))
        self.save_btn.clicked.connect(self._save)
        cancel = button(tr("Annuler"), self.reject, tr("Fermer sans enregistrer"))
        form = QFormLayout()
        form.addRow(tr("Nom"), self.name)
        form.addRow(tr("Adresse"), row(self.url, self.var_btn, stretch=False))
        form.addRow(tr("Type"), row(self.free, self.paid))
        form.addRow("", self.type_hint)
        form.addRow(tr("Mots du test"), row(self.query, self.test_btn, stretch=False))
        from ui.widgets.settings.search import ExploreSites       # import tardif : search.py importe ce module
        body = QWidget()                       # zone qui épouse le contenu ; défile seulement si la popin atteint le plafond
        lay = QVBoxLayout(body)
        lay.addLayout(form)
        lay.addWidget(self.status)
        lay.addWidget(self.report)
        lay.addWidget(self.strip)
        lay.addWidget(self.pills)
        lay.addWidget(self.first)
        links = QHBoxLayout()
        links.addWidget(self.links_line, 1)
        links.addWidget(self.links_toggle)
        lay.addLayout(links)
        lay.addWidget(self.rows)
        scroll = FitScroll()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(body)
        add_tab = QWidget()
        outer_add = QVBoxLayout(add_tab)
        outer_add.setContentsMargins(0, style.SP_L, 0, 0)       # air sous les onglets
        outer_add.addWidget(scroll)
        self.footer = QWidget()                 # boutons d'action fixés en bas de la popin, hors zone défilante
        fl_ = row(self.save_btn, cancel)
        fl_.setContentsMargins(0, 0, 0, 0)
        self.footer.setLayout(fl_)
        self.sites = ExploreSites(ctx, custom_only=True, on_edit=self._edit_site)
        self.sites.layout().setContentsMargins(0, style.SP_L, 0, 0)
        self.sites.changed.connect(lambda: self.saved.emit({}))   # la fenêtre rafraîchit ses sites
        self.tabs = FitTabs()
        style.name(self.tabs, tr("Ajout et gestion des sites"))
        self.tabs.addTab(add_tab, tr("Ajouter"))
        self.tabs.addTab(self.sites, tr("Sources"))
        outer = QVBoxLayout(self)
        outer.addWidget(self.tabs, 1)
        outer.addWidget(self.footer)
        self.tabs.currentChanged.connect(lambda i: self.footer.setVisible(i == 0))      # Sources : pas d'enregistrement
        self.name.textChanged.connect(lambda _t: self._sync())
        self.url.textChanged.connect(lambda _t: self._invalidate())
        self.group.buttonClicked.connect(lambda _b: self._invalidate())
        self._sync()
        popin.embed(self, dismiss_outside=True, close_button=True)

    # --- saisie ------------------------------------------------------------------------------------
    def _insert_var(self) -> None:
        if self.url.hasSelectedText():
            if not self.query.text().strip():
                self.query.setText(unquote_plus(self.url.selectedText()))
        elif "{q}" in self.url.text():
            self.url.setFocus()
            return
        self.url.insert("{q}")                  # remplace la sélection, sinon s'insère au curseur
        self.url.setFocus()

    def _edit_site(self, site: dict | None) -> None:
        """Charge un site ajouté dans le formulaire (même enregistrement qu'une modification) et relance le test."""
        self._site = site
        self.setWindowTitle(tr("Modifier le site") if site else tr("Ajouter un site"))
        self.name.setText(site["name"] if site else "")
        self.url.setText(site["url"] if site else "")
        (self.paid if site and site.get("type") == "paid" else self.free).setChecked(True)
        self._invalidate()
        self.tabs.setCurrentIndex(0)
        if self.test_btn.isEnabled():
            self._test()

    def _url_ok(self) -> bool:
        u = self.url.text().strip()
        return u.startswith("https://") and "{q}" in u and explore._public_host(urlparse(u).hostname)

    def _type(self) -> str:
        return "paid" if self.paid.isChecked() else "free" if self.free.isChecked() else ""

    def _invalidate(self) -> None:
        if self._testing:
            self._ctx.runner.submit(lambda tc: None, key="explore-site-test")      # annule le test en cours
            self._testing = False
        self._probe = None
        self._reset_results()
        self.status.clear()
        self._sync()

    def _reset_results(self) -> None:
        self._ctx.runner.submit(lambda tc: None, key="explore-site-thumbs")        # annule les vignettes en cours
        for w in (self.rows, self.first, self.strip, self.pills, self.links_line, self.links_toggle):
            w.hide()
        self.links_toggle.setChecked(False)
        self.strip.set_images([])
        self.report.clear()

    def _sync(self) -> None:
        self.test_btn.setEnabled(self._url_ok() and not self._testing)
        ok = bool(self.name.text().strip()) and self._url_ok() and bool(self._type()) and self._probe is not None
        self.save_btn.setEnabled(ok)
        self.save_btn.setText(tr("Enregistrer (lien navigateur)") if self._probe is not None and not self._probe["results"]
                              else tr("Enregistrer"))

    def _say(self, text: str, danger: bool = False) -> None:
        self.status.setText(text)
        self.status.setProperty("role", "danger" if danger else "secondary")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    # --- test --------------------------------------------------------------------------------------
    def _test(self) -> None:
        url, q = self.url.text().strip(), self.query.text().strip() or DEFAULT_QUERY
        host = (urlparse(url.replace("{q}", "x")).hostname or "").lower()

        def run(tc):
            p = explore_extract.probe(url, q, host=host, cancel=tc.cancel)
            urls = [r.page_url for r in p["results"]][:8]
            p["links"] = explore_links.verify(urls, host=host, cancel=tc.cancel) if urls else {}
            if p["results"]:                    # facultatif : un échec ici ne bloque pas l'enregistrement
                try:
                    p["detail"] = explore_detail.first_result_report(p["results"][0], host=host, cancel=tc.cancel)
                except Exception as exc:        # noqa: BLE001 - jamais d'exception pour l'UI
                    p["detail"] = {"ok": False, "error": str(exc)}
            return p

        self._testing, self._probe = True, None
        self._reset_results()
        self._say(tr("Test en cours…"))
        self._sync()
        self._ctx.runner.submit(run, key="explore-site-test", on_result=self._done,
                                on_error=lambda e: self._done({"error": str(e), "results": [], "rule": None}))

    def _done(self, p: dict) -> None:
        self._testing = False
        p.setdefault("links", {})
        self._probe = p
        res = p["results"]
        if p.get("error"):
            self._say(p["error"], danger=not p.get("blocked"))          # anti-robot : repli navigateur, pas une erreur
        if not res:
            if not p.get("error"):
                self._say(tr("Aucun résultat : le site sera ouvert dans le navigateur."), danger=True)
            self._sync()
            return
        n, cov = len(res), p["coverage"]
        mid = "m:" + p["method_fp"]
        reuse = mid in (self._ctx.settings.get(KEY_METHODS, {}) or {})
        self._say(tr("Test terminé."))
        self.report.setText(tr("✓ {n} résultats · méthode « {kind} » ({state})", n=n, kind=p["rule"]["kind"],
                               state=tr("réutilisée") if reuse else tr("nouvelle"))
                            + (" · " + tr("lu via le navigateur intégré") if p.get("via_browser") else ""))
        self._fill_pills(cov, n)
        self.rows.clear()
        for r in res[:8]:
            st = p["links"].get(r.page_url)
            self.rows.addItem(" — ".join([r.title, r.price or "—", explore_links.label(st) if st else "—"]))
        if p["links"]:
            ok = sum(1 for s_ in p["links"].values() if s_ == explore_links.OK)
            self.links_line.setText(tr("Liens ✓ {ok}/{n} valides", ok=ok, n=len(p["links"])))
            self.links_line.show()
            self.links_toggle.show()
        self._show_first(p.get("detail"))
        self._load_images(res, p.get("detail"))
        self._sync()

    def _fill_pills(self, cov: dict, n: int) -> None:
        lay = self.pills.layout()
        while lay.count():
            if (w := lay.takeAt(0).widget()) is not None:
                w.deleteLater()
        for lab, k in ((tr("Nom"), "title"), (tr("Image"), "image"), (tr("Prix"), "price"), (tr("Formats"), "formats"),
                       (tr("Dimensions"), "dims"), (tr("Descriptif"), "description")):
            v = cov.get(k, 0)
            level = "good" if n and v / n >= 0.8 else "mid" if v > 0 else "bad"     # couleurs : QSS coverpill (apply.py)
            pill = QLabel(f"{lab} {v}/{n}")
            pill.setProperty("role", "coverpill")
            pill.setProperty("level", level)
            lay.addWidget(pill)
        lay.addStretch(1)
        self.pills.show()

    def _load_images(self, res: list, d: dict | None) -> None:
        """Vignettes du bandeau + image de la page cible, chargées en fond ; un échec n'empêche rien."""
        urls = [r.thumb_url for r in res[:STRIP_MAX]]
        target = (d or {}).get("image") or res[0].thumb_url
        src = res[0].source

        def load(tc):
            def get(u):
                try:
                    return explore.thumbnail(u, src, cancel=tc.cancel) if u else None
                except Exception:               # noqa: BLE001 - une image manquante n'est jamais bloquante
                    return None
            return [get(u) for u in urls], get(target)

        def done(out):
            if self._probe is None:             # test invalidé entre-temps
                return
            self.strip.set_images([self._pixmap(b) for b in out[0]])
            self.strip.show()
            pm = self._pixmap(out[1])
            self.first_image.setPixmap((pm or placeholder(tk.for_palette(self.palette()), 96)).scaled(
                96, 96, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

        self._ctx.runner.submit(load, key="explore-site-thumbs", on_result=done, on_error=lambda e: None)

    @staticmethod
    def _pixmap(data) -> QPixmap | None:
        pm = QPixmap()
        return pm if data and pm.loadFromData(data) else None

    def _show_first(self, d: dict | None) -> None:
        """Section « Page cible » : ce que la page du premier motif permet de récupérer."""
        if not d:
            return
        if not d.get("ok"):
            self.first_text.setText(tr("Fiche illisible ({err}).", err=d.get("error") or "—"))
        else:
            no = "—"
            lines = [d.get("title") or no, d.get("price") or (tr("Gratuit") if self.free.isChecked() else no),
                     tr("Formats : {v}", v=", ".join(d.get("formats") or []) or no),
                     tr("Dimensions : {v}", v=d.get("dims") or no),
                     tr("Catégorie / mots-clés : {v}", v=", ".join(d.get("tags") or []) or no)]
            desc = (d.get("description") or "").strip()
            if desc:
                lines.append(desc if len(desc) <= 160 else desc[:157] + "…")       # 2-3 lignes
            self.first_text.setText("\n".join(lines))
        self.first_image.setPixmap(placeholder(tk.for_palette(self.palette()), 96))
        self.first.show()

    # --- enregistrement ----------------------------------------------------------------------------
    def _save(self) -> None:
        if not self.save_btn.isEnabled():
            return
        s, p = self._ctx.settings, self._probe
        name, url = self.name.text().strip(), self.url.text().strip()
        mid = ""
        if p.get("rule"):
            methods, mid = explore_extract.match_or_create(s.get(KEY_METHODS, {}) or {}, p["rule"])
            s.set(KEY_METHODS, methods)
        site = {"id": self._site["id"] if self._site else explore.custom_id(name, url), "name": name, "url": url,
                "enabled": self._site.get("enabled", True) if self._site else True, "type": self._type(), "method_id": mid}
        if p.get("via_browser") or (self._site or {}).get("via_browser"):
            site["via_browser"] = True
        if p.get("render") or (self._site or {}).get("render"):         # résultats produits par JavaScript : lus après rendu
            site["render"] = True
        sites = [x for x in explore.normalize_sites(s.get(explore.KEY_SITES, [])) if x["id"] != site["id"]]
        pos = next((i for i, x in enumerate(explore.normalize_sites(s.get(explore.KEY_SITES, [])))
                    if x["id"] == site["id"]), len(sites))
        sites.insert(pos, site)
        explore.save_sites(s, sites)
        self.saved.emit(site)
        self.accept()
