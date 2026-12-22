"""Portée « Explorer » de la recherche : résultats des sites externes (core.explore) affichés dans la grille."""
from __future__ import annotations

import contextlib
import threading
import time
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from typing import Callable

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QImage, QPixmap

from core import currency, explore, explore_art, explore_detail, explore_lists, explore_saved, hoops
from core.explore_extract import dims_mm
from core.explore_sources.art import KEY_API_KEYS, available, set_keys
from core.explore_sources.pricing import pricing
from core.i18n import tr, trn
from core.models import Motif

KEY_GROUP = "explore_group"             # réglage : regrouper les résultats par site (« Par source »)
KEY_PRICE = "explore_price_filter"      # réglage : dernier filtre de prix choisi
KEY_FORMAT = "explore_format_filter"    # réglage : dernier format choisi (vide : tous)
KEY_HOOP = "explore_hoop_filter"        # réglage : dernier cerceau choisi (vide : tous)
PRICE_FILTERS = ("all", "free", "paid")
EXPLORE_FIELDS = ("price", "site", "formats", "dims", "desc")     # champs cochables des vignettes (menu « Champs »)
MAX_BROWSER_DETAILS = 12               # fiches préchargées au plus via le navigateur intégré (le cache passe avant, sans limite)
PREFETCH = 12                           # premières fiches lues en fond (réseau) ; les autres viennent au survol (250 ms) ou au clic
THUMB_WORKERS = 8                       # images téléchargées en parallèle (sans politesse : ce sont des images de CDN)
DETAIL_WORKERS = 3                      # pages produit lues en parallèle (politesse par hôte respectée par le core)
ENRICH_BATCH_S = 0.3                    # fiches enrichies en tâche de fond (tous les résultats), délai entre deux envois à l'UI
HEADER_PREFIX, PAD_PREFIX, SKEL_PREFIX = "~hdr:", "~pad", "~skel:"     # lignes synthétiques (en-tête, remplissage, emplacement vide)


def is_synthetic(m: Motif) -> bool:
    return m.sha256.startswith("~")


class ExploreSearch(QObject):
    message = Signal(str)                   # erreur ou information à afficher (toast)
    result_replaced = Signal(int)           # fiche enrichie : la grille repeint la vignette (sans recharger)
    changed = Signal()                      # recherche lancée / terminée : compteur, bouton et spinner à rafraîchir
    progress = Signal()                     # un site a répondu / une vignette est arrivée : bannière de recherche à rafraîchir

    def __init__(self, ctx, state, loader, parent=None) -> None:
        super().__init__(parent)
        self._ctx, self._state, self._loader = ctx, state, loader
        self.results: dict[int, explore.Result] = {}     # id de ligne (< 0) -> résultat affiché
        self.query = ""
        self.busy = False
        self.sites_explored = 0             # sites interrogés par la dernière recherche
        self.columns: Callable[[], int] = lambda: 1     # colonnes de la grille (calage des en-têtes de groupe)
        self._laid: tuple = ()
        self._found_list: list[explore.Result] = []
        saved = ctx.settings.get(KEY_PRICE, "all")
        self.price_filter = saved if saved in PRICE_FILTERS else "all"     # côté client, sans nouvelle requête
        set_keys(ctx.settings.get(KEY_API_KEYS, {}))    # clés d'API des sources de dessins (réglage local)
        self._dropped: set[str] = set()                 # dessins raster qui ne ressemblent pas à un dessin au trait
        self._drop_pending = False
        fmt, hoop = ctx.settings.get(KEY_FORMAT, ""), ctx.settings.get(KEY_HOOP, "")
        self.format_filter = fmt.lower() if isinstance(fmt, str) and fmt else None      # côté client, comme le prix
        self.hoop_filter = hoop if isinstance(hoop, str) and hoop else None
        self.site_filter: set[str] | None = None        # ids de sites gardés ; None : tous
        self.fields: Callable[[], set] = lambda: set()  # champs cochés (le menu « Champs » de la fenêtre)
        self.is_saved: Callable[[str], bool] = lambda q: False      # recherche sauvegardée (bookmark) : résultats gardés sur disque
        self._merge = False                 # recherche en cours = actualisation d'une sauvegardée : on ajoute, on ne remplace pas
        self.card_lines = (True, False)     # (ligne de corps, ligne de descriptif) communes à toutes les cartes affichées
        self.visible_rows: Callable[[], int] = lambda: 3    # lignes de cartes visibles (emplacements vides du début de recherche)
        self.silent = False                 # actualisation automatique d'une entrée d'historique : ni bannière ni message
        self.sites_done = 0                 # sites ayant rendu leur réponse finale pour la recherche en cours
        self.pending_sites: dict[str, bool] = {}        # id -> True : site lu par le navigateur, réponse attendue
        self.unreadable: list[str] = []                 # sites sans résultat lisible (ev.link_url) : mentionnés dans la bannière, rien d'autre
        self.last_site: tuple[str, int] | None = None   # (id, nouveaux résultats) du dernier site terminé
        self.recent_pixmaps: deque = deque(maxlen=3)    # dernières vignettes reçues (bannière)
        self._skel = 0                      # emplacements vides à afficher au début d'une recherche
        self._new = 0                       # résultats nouveaux de l'actualisation en cours
        self._tq: list[tuple] = []          # file de vignettes : (0 visible | 1 reste, rang, id, résultat), triée
        self._tq_lock = threading.Lock()
        self._tq_running = False
        self._vis_left = 0                  # vignettes visibles pas encore arrivées : les fiches (réseau) attendent
        self._eq: list[tuple[explore.Result, bool]] = []    # file d'enrichissement : (résultat, lecture réseau permise)
        self._eq_seen: set[str] = set()
        self._eq_lock = threading.Lock()
        self._eq_wake = threading.Event()
        self._eq_running = False
        self._types: dict[str, str] = {}    # id de site -> « free » | « paid » (lu par le fil d'enrichissement)
        self._mid_of: dict[str, int] = {}   # clé de résultat -> id de ligne affiché (les ids changent à chaque `_show`)
        self._pm_keep: dict[str, QPixmap] = {}  # clé -> vignette, gardée aussi pour les cartes masquées par un filtre

    def _site_types(self) -> dict[str, str]:
        """id de site -> « free » | « paid » (une lecture des réglages)."""
        return {s["id"]: s["type"] for s in explore_lists.effective_sites(self._ctx.settings)}

    def site_type(self, source: str) -> str:
        return self._site_types().get(source, "free")

    def active_sites(self) -> list[dict]:
        """Tous les sites ; ceux dont la clé exigée manque sont désactivés (pas retirés : `normalize_sites` les réactiverait)."""
        return [{**s, "enabled": s["enabled"] and available(s["id"])}
                for s in explore_lists.effective_sites(self._ctx.settings)]

    def set_price_filter(self, mode: str) -> None:
        self.price_filter = mode if mode in PRICE_FILTERS else "all"
        self._ctx.settings.set(KEY_PRICE, self.price_filter)
        self._show()

    def set_format_filter(self, fmt: str | None) -> None:
        self.format_filter = (fmt or "").lower() or None
        self._ctx.settings.set(KEY_FORMAT, self.format_filter or "")
        self._show()

    def set_hoop_filter(self, name: str | None) -> None:
        self.hoop_filter = name or None
        self._ctx.settings.set(KEY_HOOP, self.hoop_filter or "")
        self._show()

    def set_site_filter(self, ids) -> None:
        self.site_filter = None if ids is None else set(ids)
        self._show()

    def replace_result(self, motif_id: int, r: explore.Result) -> None:
        """Résultat enrichi (fiche détaillée) : remplace la ligne et son entrée de `_found_list`, puis repeint."""
        old = self.results.get(motif_id)
        if old is None or old.key != r.key:             # ligne remplacée entre-temps par un autre résultat
            return
        self._found_list = [r if x.key == old.key else x for x in self._found_list]
        self.results[motif_id] = r
        if r.thumb_url and r.thumb_url != old.thumb_url:    # vignette apparue ou changée avec la fiche : recharger (cache par id invalidé)
            self._loader.drop_external(motif_id)
            self._pm_keep.pop(r.key, None)
            self._load_thumbs([(motif_id, r)])
        elif self._loader.external(motif_id) is None and r.images != old.images:   # toujours sans image : on retente avec la galerie
            self._load_thumbs([(motif_id, r)])
        self.result_replaced.emit(motif_id)

    def _hoop_ok(self, r: explore.Result, hoop) -> bool:
        d = dims_mm(r)              # dimensions inconnues : masqué tant qu'un cerceau est choisi
        return bool(d) and any(d[0] <= w + 1e-9 and d[1] <= h + 1e-9 for w, h in
                               ((hoop.width_mm, hoop.height_mm), (hoop.height_mm, hoop.width_mm)))

    def _priced(self) -> list[explore.Result]:
        """Résultats après les filtres côté client : prix, format, cerceau."""
        out = [r for r in self._found_list if r.key not in self._dropped] if self._dropped else self._found_list
        if self.price_filter != "all":
            types = self._site_types()
            out = [r for r in out if pricing(r.price, types.get(r.source, "free")) == self.price_filter]
        if self.format_filter:
            out = [r for r in out if self.format_filter in (f.lower() for f in r.formats)]
        hoop = next((h for h in hoops.owned(self._ctx.settings) if h.name == self.hoop_filter), None)
        return [r for r in out if self._hoop_ok(r, hoop)] if hoop else out      # cerceau retiré des réglages : ignoré

    def site_counts(self) -> Counter:
        """Résultats par site, après le filtre de prix (comptes de la liste des sites)."""
        return Counter(r.source for r in self._priced())

    def _visible(self) -> list[explore.Result]:
        out = self._priced()
        if self.site_filter is not None:
            out = [r for r in out if r.source in self.site_filter]
        return out

    def _compute_card_lines(self, shown: list[explore.Result]) -> tuple[bool, bool]:
        """Hauteur de carte commune : une ligne de corps / de descriptif seulement si un résultat affiché en a une."""
        f = self.fields()
        body = "site" in f or any(("price" in f and r.price) or ("formats" in f and r.formats) or ("dims" in f and r.dims)
                                  for r in shown)
        return body, "desc" in f and any(r.description for r in shown)

    def refresh_layout(self) -> None:
        """Champs cochés changés : hauteur de carte recalculée, sans relancer de recherche."""
        if self._state.explore and self._found_list:
            self._show()

    @property
    def grouped(self) -> bool:
        return bool(self._ctx.settings.get(KEY_GROUP, False))

    def set_grouped(self, on: bool) -> None:
        self._ctx.settings.set(KEY_GROUP, bool(on))
        self._show()

    def chip_of(self, motif_id: int) -> str:
        """Nom du site à poser sur la vignette (vue mélangée seulement : en vue groupée, l'en-tête le dit)."""
        r = self.results.get(motif_id)
        return "" if r is None or self.grouped else explore.source_names().get(r.source, r.source)

    def enter(self) -> None:
        """Portée « Explorer » choisie : grille vidée tout de suite, en attendant une recherche (Entrée)."""
        self.results, self.query, self._found_list, self.sites_explored = {}, "", [], 0
        self._skel = 0
        self._state.set_explore(True)
        self.changed.emit()

    def result_of(self, motif_id: int):
        return self.results.get(motif_id)

    def open_saved(self, text: str) -> None:
        """Entrée d'historique ou recherche sauvegardée : cache disque affiché tout de suite, puis actualisation discrète
        (n'ajoute que le neuf, sans message) ; sans cache, recherche normale."""
        got = explore_saved.load(text)
        if not got or not got[0]:
            self.run(text)
            return
        self._cancel_background()
        self.query, self.busy, self._merge, self.unreadable = text, False, False, []
        self._skel = 0
        self._state.set_explore(True)
        self.sites_explored = sum(1 for s in self.active_sites() if s["enabled"])
        self._found_list = list(got[0])
        explore_saved.touch(text)
        self._display()
        self.changed.emit()
        self.run(text, merge=True, silent=True)

    def refresh(self, text: str) -> None:
        """Actualiser : une recherche sauvegardée garde sa grille et reçoit seulement les nouveaux résultats."""
        if self._found_list and self.query == text and self.is_saved(text):
            self.run(text, merge=True)
        else:
            self.run(text)

    def _cancel_background(self) -> None:
        for key in ("explore-search", "explore-enrich", "explore-thumbs"):
            self._ctx.runner.submit(lambda tc: None, key=key)
        self._eq_running, self._tq_running = False, False   # les anciens fils s'arrêtent seuls (annulés)
        with self._eq_lock:
            self._eq, self._eq_seen = [], set()
        with self._tq_lock:
            self._tq, self._vis_left = [], 0

    def run(self, text: str, merge: bool = False, silent: bool = False) -> None:
        self._cancel_background()
        self.query, self._merge, self.silent = text, merge, silent
        self._state.set_explore(True)
        sites = self.active_sites()
        self.sites_explored = sum(1 for s in sites if s["enabled"])
        methods = explore_lists.effective_methods(self._ctx.settings)
        self.sites_done, self.pending_sites, self.unreadable, self.last_site, self._new = 0, {}, [], None, 0
        self.recent_pixmaps.clear()
        self.busy = True
        if not merge:                                       # nouvelle grille : une page d'emplacements vides, remplis à l'arrivée
            self._found_list, self.results = [], {}
            self._skel = max(1, self.columns()) * max(1, self.visible_rows())
            self._show()
        self.changed.emit()

        def task(tc):
            return explore.search(text, sites=sites, methods=methods, cancel=tc.cancel, with_links=True, on_source=tc.event)

        self._ctx.runner.submit(task, key="explore-search", on_event=self._source, on_result=self._found, on_error=self._failed)
        if currency.stale():                                # prix étrangers en euros : taux du jour, en fond
            self._ctx.runner.submit(lambda tc: currency.refresh(tc.cancel), key="fx-rates",
                                    on_result=lambda _: self._state.explore and self._found_list and self._show(patch=True))

    def cancel_search(self) -> None:
        """« Annuler » (bannière) : les sites en attente sont abandonnés, les résultats déjà arrivés restent."""
        if not self.busy:
            return
        self._ctx.runner.submit(lambda tc: None, key="explore-search")
        self._finish()
        self.changed.emit()

    def leave(self) -> None:
        self._cancel_background()
        self.results, self._found_list, self.busy, self._merge, self._skel = {}, [], False, False, 0
        self.pending_sites = {}
        self._state.set_explore(False)
        self.changed.emit()

    def _failed(self, msg: str) -> None:
        self.busy, self._merge, self._skel, self.pending_sites = False, False, 0, {}
        self._show(patch=True)
        self.changed.emit()
        self.message.emit(msg)

    def _grouped_now(self) -> bool:
        return self.grouped and not self.busy               # « Par source » : à la fin de la recherche seulement

    def _show(self, patch: bool = False) -> None:
        """Affiche `_found_list` : mélangé, ou groupé par site (en-tête + remplissage jusqu'à la fin de la ligne).
        `patch` : les lignes sont mises à jour sur place (insertions), sans recharger le modèle ni perdre le défilement."""
        cols = max(1, self.columns())
        rows: list[Motif] = []
        ld = self._loader
        found = {r.key for r in self._found_list}
        self._pm_keep = {k: pm for k, pm in self._pm_keep.items() if k in found}
        self._pm_keep.update((r.key, pm) for mid, r in self.results.items() if (pm := ld.external(mid)) is not None)
        self.results = {}
        grouped = self._grouped_now()

        def add(m: Motif, r=None) -> None:
            rows.append(m)
            if r is not None:
                self.results[m.id] = r

        nid = 0
        shown = self._visible()
        groups: dict[str, list[explore.Result]] = {}
        if grouped:
            for r in shown:
                groups.setdefault(r.source, []).append(r)
        for src, items in (groups.items() if grouped else [("", shown)]):
            if grouped:
                nid += 1
                add(Motif(id=-nid, sha256=HEADER_PREFIX + src, title=explore.source_names().get(src, src), format=""))
                while len(rows) % cols:
                    nid += 1
                    add(Motif(id=-nid, sha256=PAD_PREFIX, title="", format=""))
            for r in items:
                nid += 1
                add(Motif(id=-nid, sha256=r.key, title=r.title, format=""), r)
            while grouped and len(rows) % cols:
                nid += 1
                add(Motif(id=-nid, sha256=PAD_PREFIX, title="", format=""))
        for i in range(max(0, self._skel - len(shown))):    # emplacements vides restants : le prochain résultat prend le premier
            nid += 1
            add(Motif(id=-nid, sha256=f"{SKEL_PREFIX}{i}", title="", format=""))
        self._laid = (cols, grouped, len(self._found_list))
        self.card_lines = self._compute_card_lines(shown) if shown else (True, False)
        self._mid_of = {r.key: mid for mid, r in self.results.items()}
        for m in rows:                                      # vignettes rangées par id de ligne : recalées sur leur résultat
            r = self.results.get(m.id)
            pm = self._pm_keep.get(r.key) if r is not None else None
            if pm is None:
                ld.drop_external(m.id)
            elif ld.external(m.id) is not pm:
                ld.set_external(m.id, pm)
        (self._state.patch_rows if patch else self._state.show_rows)(rows)

    def relayout(self) -> None:
        """Colonnes changées (redimensionnement, zoom) : les en-têtes de groupe sont recalés."""
        if self._grouped_now() and self._found_list and self._laid != (max(1, self.columns()), True, len(self._found_list)):
            self._show(patch=True)

    # --- arrivée des résultats (en flux) -------------------------------------------------------------------
    def _known(self) -> set[str]:
        return {r.key for r in self._found_list}

    def _add(self, new: list[explore.Result]) -> None:
        """Résultats ajoutés à la suite (ordre d'arrivée), grille mise à jour sur place, vignettes et fiches lancées."""
        self._found_list += new
        self._new += len(new)
        self._show(patch=True)
        keys = {r.key for r in new}
        self._load_thumbs([(mid, r) for mid, r in self.results.items() if r.key in keys and (r.thumb_url or r.images)])
        self._enrich()

    def _source(self, ev) -> None:
        """Événement d'un site (thread UI). `pending` : navigateur en cours ; sinon réponse finale du site."""
        if not self.busy or not self._state.explore:
            return
        if ev.pending:
            self.pending_sites[ev.site_id] = True
            self.progress.emit()
            return
        self.pending_sites.pop(ev.site_id, None)
        self.sites_done += 1
        if ev.link_url and ev.site_id not in self.unreadable:
            self.unreadable.append(ev.site_id)
        known = self._known()
        new = [r for r in ev.results if r.key not in known]
        self.last_site = (ev.site_id, len(new))
        if new:
            self._add(new)
        self.changed.emit()
        self.progress.emit()

    def _finish(self) -> list[explore.Result]:
        """Fin (ou annulation) : emplacements vides retirés, « Par source » disponible, recherche gardée dans l'historique."""
        self.busy, self._merge, self._skel, self.pending_sites = False, False, 0, {}
        if not self._state.explore:
            return []
        self._show(patch=True)
        if self.grouped:                                    # les lignes changent de numéro : vignettes reposées
            self._load_thumbs([(mid, r) for mid, r in self.results.items() if r.thumb_url or r.images])
        if self._found_list:                                # toute recherche validée entre dans l'historique (cache inclus)
            explore_saved.record(self.query, self._found_list, saved=True if self.is_saved(self.query) else None)
        self._enrich()
        self.progress.emit()
        return self._found_list

    def _found(self, res) -> None:
        results, errors = res[0], res[1]
        links = res[2] if len(res) > 2 else []
        merge, silent, self._merge = self._merge, self.silent, False
        flagged = explore.flag_browser_sites(self._ctx.settings.get(explore.KEY_SITES, []))
        if flagged:                                         # hôtes lus via le navigateur intégré : mémorisés par site
            explore.save_sites(self._ctx.settings, flagged)
        if not self._state.explore:                         # l'utilisateur est déjà revenu à la bibliothèque
            self.busy = False
            self.changed.emit()
            return
        known = self._known()
        extra = [r for r in results if r.key not in known]  # rendus par la fin de recherche sans être passés par un événement
        if extra:
            self._add(extra)
        self.unreadable += [ev.site_id for ev in links if ev.site_id not in self.unreadable]
        self.sites_done = self.sites_explored
        self._finish()
        if silent:
            msg = ""
        elif merge:                                         # actualisation d'une recherche sauvegardée : on n'ajoute que le neuf
            msg = errors[0] if errors and not self._new else \
                trn(self._new, "{n} nouveau résultat", "{n} nouveaux résultats") if self._new else tr("Aucun nouveau résultat")
        else:
            msg = errors[0] if errors else tr("Aucun résultat sur les sites externes.") if not self._found_list else ""
        self.changed.emit()
        if msg:
            self.message.emit(msg)

    def _display(self) -> None:
        """Affiche `_found_list` (cache), puis charge vignettes et fiches en tâche de fond."""
        self._show()
        self._load_thumbs([(mid, r) for mid, r in self.results.items() if r.thumb_url or r.images])
        self._enrich()

    # --- vignettes -----------------------------------------------------------------------------------------
    def _load_thumbs(self, todo: list) -> None:
        """Vignettes en file : celles des cartes visibles d'abord, puis le reste ; THUMB_WORKERS en parallèle."""
        if not todo:
            return
        vis = max(1, self.columns()) * max(1, self.visible_rows())
        with self._tq_lock:
            for mid, r in todo:
                first = -mid <= vis
                self._tq.append((0 if first else 1, -mid, mid, r))
                self._vis_left += first
            self._tq.sort(key=lambda x: x[:3])
        self._start_thumbs()

    def _start_thumbs(self) -> None:
        if self._tq_running:
            return
        self._tq_running = True

        def one(tc, item) -> None:
            try:
                r = item[3]
                for u in dict.fromkeys(x for x in (r.thumb_url, *r.images) if x):   # vignette, puis les autres images connues
                    if tc.cancelled:
                        return
                    try:
                        data = explore.thumbnail(u, r.source, cancel=tc.cancel)
                    except Exception:                       # image manquante : la suivante
                        continue
                    if QImage.fromData(data).isNull():      # format illisible par Qt : la suivante
                        continue
                    if r.kind == "image" and "SVG" not in r.formats and not explore_art.is_line_art(data):
                        tc.event((r.key, None))             # photo, pas un dessin au trait : non vectorisable, retiré
                        return
                    tc.event((r.key, data))
                    return
            finally:
                with self._tq_lock:
                    self._vis_left = max(0, self._vis_left - (item[0] == 0))

        def work(tc) -> None:
            futs: set = set()
            with ThreadPoolExecutor(THUMB_WORKERS) as ex:
                while not tc.cancelled:
                    while len(futs) < THUMB_WORKERS:
                        with self._tq_lock:
                            item = self._tq.pop(0) if self._tq else None
                        if item is None:
                            break
                        futs.add(ex.submit(one, tc, item))
                    if not futs:
                        return
                    _done, futs = wait(futs, return_when=FIRST_COMPLETED)

        self._ctx.runner.submit(work, key="explore-thumbs", on_event=self._thumb, on_finished=self._thumbs_done)

    def _thumbs_done(self) -> None:
        if self._ctx.runner.is_running("explore-thumbs"):   # fil remplacé : le nouveau garde le drapeau
            return
        self._tq_running = False
        if self._tq and self._state.explore:                # vignettes arrivées pendant la sortie du fil : on repart
            self._start_thumbs()

    def _drop(self, key: str) -> None:
        """Retire un résultat non vectorisable ; la grille est refaite une fois par rafale (250 ms)."""
        self._dropped.add(key)
        if not self._drop_pending:
            self._drop_pending = True
            QTimer.singleShot(250, self, self._apply_drops)

    def _apply_drops(self) -> None:
        self._drop_pending = False
        if self._state.explore:
            self._show()
            self.changed.emit()

    def set_thumb(self, motif_id: int, pm: QPixmap) -> None:
        """Image obtenue ailleurs (fiche Details) pour une carte encore sans vignette : posée telle quelle."""
        r = self.results.get(motif_id)
        if r is not None and not pm.isNull() and self._loader.external(motif_id) is None:
            self._loader.set_external(motif_id, pm)

    def _thumb(self, item) -> None:
        """(clé de résultat, octets) : posée sur la carte qui montre ce résultat maintenant ; rien si elle est filtrée."""
        if item[1] is None:
            self._drop(item[0])
            return
        mid, pm = self._mid_of.get(item[0]), QPixmap()
        if mid is not None and self._state.explore and pm.loadFromData(item[1]):
            self._loader.set_external(mid, pm)
            self.recent_pixmaps.append(pm)
            self.progress.emit()

    # --- fiches : file à priorité ----------------------------------------------------------------------------
    def _enrich(self) -> None:
        """Fiches complétées en tâche de fond. Le cache est lu pour tous les résultats (instantané) ; le réseau seulement pour
        les PREFETCH premiers et pour la carte survolée (`prioritize`), qui passe en tête de file."""
        ttl = float(self._ctx.settings.get("explore_detail_ttl_h", 24))
        with self._eq_lock:
            for r in self._found_list:
                if r.kind != "link" and r.key not in self._eq_seen:
                    self._types.setdefault(r.source, self.site_type(r.source))
                    self._eq.append((r, len(self._eq_seen) < PREFETCH))
                    self._eq_seen.add(r.key)
        self._eq_wake.set()
        if self._eq_running or not self._eq:
            return
        self._eq_running = True
        types = self._types

        def work(tc) -> None:
            batch, last, browsed = [], time.monotonic(), 0
            futs: set = set()
            deferred: list = []                             # lectures réseau en attente des vignettes visibles
            browser_lock = threading.Lock()                 # une seule lecture à la fois par le navigateur intégré

            def flush() -> None:
                nonlocal batch, last
                if batch and not tc.cancelled:
                    tc.event(batch)
                batch, last = [], time.monotonic()

            def fetch(r, typ):
                lock = browser_lock if explore.needs_browser(r.page_url) else contextlib.nullcontext()
                with lock:
                    d = explore_detail.fetch_detail(r, site_type=typ, host=explore.site_host(r.source), cancel=tc.cancel, ttl_h=ttl)
                return r, explore_detail.merge(r, d, site_type=typ) if d else r

            def collect(timeout: float) -> None:
                nonlocal futs
                if not futs:
                    return
                done, futs = wait(futs, timeout=timeout, return_when=FIRST_COMPLETED)
                for f in done:
                    try:
                        r, m = f.result()
                    except Exception:                       # fiche illisible : la carte reste telle quelle
                        continue
                    if m != r:
                        batch.append(m)

            with ThreadPoolExecutor(DETAIL_WORKERS) as ex:
                while not tc.cancelled:
                    collect(0)
                    if batch and time.monotonic() - last >= ENRICH_BATCH_S:
                        flush()
                    if len(futs) >= DETAIL_WORKERS:         # pas de place : on ne retire rien de la file (un survol passe devant)
                        collect(0.1)
                        continue
                    with self._eq_lock:
                        if deferred and not self._vis_left:
                            k = next((i for i, (_x, n) in enumerate(self._eq) if n != "hover"), len(self._eq))
                            self._eq[k:k], deferred = deferred, []      # derrière les cartes survolées, devant le reste
                        item = self._eq.pop(0) if self._eq else None
                    if item is None:
                        if futs:
                            collect(0.1)
                        else:
                            flush()
                            if not self.busy and not deferred:
                                return
                            self._eq_wake.wait(0.05 if deferred else 0.2)
                            self._eq_wake.clear()
                    else:
                        r, net = item
                        typ = types.get(r.source, "free")
                        d, stale = explore_detail.cached(r.page_url, ttl)
                        if (d is None or stale) and net:
                            if net != "hover" and self._vis_left:   # images d'abord : la lecture réseau attend
                                deferred.append(item)
                                continue
                            if explore.needs_browser(r.page_url):   # lecture via Chromium : plafonnée, le reste vient au clic
                                if browsed >= MAX_BROWSER_DETAILS and net != "hover":
                                    net = False
                                browsed += 1
                            if net:
                                futs.add(ex.submit(fetch, r, typ))
                                item = None
                        if item is not None:
                            m = explore_detail.merge(r, d, site_type=typ) if d else r
                            if m != r:
                                batch.append(m)
                    if batch and time.monotonic() - last >= ENRICH_BATCH_S:
                        flush()
                while futs:                                 # annulé : les lectures en cours s'arrêtent (cancel) ; on les attend
                    collect(0.1)
            flush()

        self._ctx.runner.submit(work, key="explore-enrich", on_event=self._enriched, on_finished=self._enrich_done)

    def _enrich_done(self) -> None:
        if self._ctx.runner.is_running("explore-enrich"):   # fil remplacé : le nouveau garde le drapeau
            return
        self._eq_running = False
        if self._eq and self._state.explore:                # survol arrivé pendant la sortie du fil : on repart
            self._enrich()

    def prioritize(self, motif_id: int) -> None:
        """Carte survolée : sa fiche passe en tête de file (lecture réseau permise)."""
        r = self.results.get(motif_id)
        if r is None or r.kind == "link":
            return
        with self._eq_lock:
            self._eq = [(x, n) for x, n in self._eq if x.key != r.key]
            self._eq.insert(0, (r, "hover"))
            self._eq_seen.add(r.key)
        self._eq_wake.set()
        self._enrich()

    def _enriched(self, batch) -> None:
        if not self._state.explore:
            return
        by_key = {r.key: mid for mid, r in self.results.items()}
        for r in batch:
            if r.key in by_key:
                self.replace_result(by_key[r.key], r)
        shown = self._visible()
        if {r.key for r in shown} != set(self._mid_of) or self._compute_card_lines(shown) != self.card_lines:
            self._show(patch=True)      # prix lu : la carte change de filtre ; ou hauteur de carte recalculée
