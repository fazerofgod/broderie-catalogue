# Filtre Tous / Gratuit / Payant de l'Explorer : plan d'implémentation (étape 1)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** le filtre de prix trie chaque résultat selon SON prix (le type du site sert seulement quand le prix est
inconnu), les vignettes restent sur leurs cartes quand on filtre, et le choix est mémorisé.

**Architecture:** une seule règle pure `pricing(price, site_type)` dans le nouveau paquet `core/explore_sources/`
(il accueillera les adaptateurs à l'étape 2). `ui/explore_search.py` l'utilise pour filtrer. Les vignettes Explorer
(rangées par id de ligne) sont recalées par clé de résultat à chaque `_show()`.

**Tech Stack:** Python 3.12, PySide6, pytest + pytest-qt (`.venv/bin/python -m pytest`).

**Spec:** `docs/superpowers/specs/2026-12-19-explorer-acquisition-design.md` (section « Plan par étapes », point 1,
et « Choix tranchés après relecture »).

## Global Constraints
- Règle de prix (spec) : `"0"` → `free` ; prix non vide → `paid` ; prix vide → type du site (`paid` → `paid`,
  sinon, inconnu compris → `free`).
- La règle est calculée, jamais stockée dans `Result` : le cache des recherches reste lisible tel quel.
- Réglage mémorisé : clé `explore_price_filter`, valeurs `all | free | paid` ; toute autre valeur → `all`.
- Une carte enrichie qui sort du filtre disparaît de la grille (mise à jour sur place) ; la fiche ouverte à droite reste.
- Textes UI en français via `tr()` ; aucune chaîne nouvelle n'est prévue.
- Le dépôt contient du travail NON commité sans rapport (Atelier : `ui/atelier/page.py`, `ui/main_window.py`,
  `tests/test_ui_atelier_entry_points.py`, `CHANGELOG.md`, `handover_BroderieCatalogue.md`). Commiter **par chemin**
  (`git commit -m … -- <fichiers>`), jamais `git add -A`. `CHANGELOG.md` et le handover ne se commitent pas ici :
  l'entrée est écrite et laissée non commitée (voir Task 5).
- `ui/main_window.py` contient du travail non commité : ce plan ne le modifie pas.

## Review Focus
1. Une vignette téléchargée APRÈS un changement de filtre doit arriver sur la bonne carte (l'id de ligne a changé
   entre-temps) → Task 3, `test_late_thumbnail_lands_on_its_card`.
2. Filtrer pendant une recherche en flux (emplacements vides) ou en vue « Par source » : les en-têtes, remplissages
   et emplacements vides n'héritent d'aucune image → Task 3, `test_synthetic_rows_get_no_thumbnail`.
3. Un « 0 » lu sur un site payant doit passer sous Gratuit, et un article à 4,99 € d'un site gratuit sous Payant
   → Task 2, `test_price_filter_uses_each_result_price`.
4. Valeur de réglage corrompue (`"freemium"`, `None`, `3`) : retour à `all`, sans exception → Task 2,
   `test_price_filter_restored_and_sanitized`.
5. Fiche lue pendant que le filtre est actif : la carte passe d'une catégorie à l'autre → Task 4.

---

### Task 1: Règle de prix unique

**Files:**
- Create: `core/explore_sources/__init__.py` (docstring seule : « Adaptateurs de sites Explorer ; étape 1 : règle de
  prix. »)
- Create: `core/explore_sources/pricing.py`
- Test: `tests/test_explore_pricing.py`

**Interfaces:**
- Produces: `pricing(price: str, site_type: str) -> str` (renvoie `"free"` ou `"paid"`), et les constantes
  `FREE = "free"`, `PAID = "paid"`.

- [ ] **Step 1: Write the failing test**

```python
from core.explore_sources.pricing import pricing

def test_pricing_rule():
    assert pricing("0", "paid") == "free"
    assert pricing("4,99 €", "free") == "paid"
    assert pricing("", "paid") == "paid"
    assert pricing("", "free") == "free"
    assert pricing("", "") == "free"          # site inconnu (retiré depuis)
```

- [ ] **Step 2:** `.venv/bin/python -m pytest tests/test_explore_pricing.py -q` → FAIL (`ModuleNotFoundError`).
- [ ] **Step 3:** implémenter `pricing` dans `core/explore_sources/pricing.py` (sans Qt, sans import d'`explore`).
- [ ] **Step 4:** même commande → PASS.
- [ ] **Step 5:** `git add core/explore_sources tests/test_explore_pricing.py && git commit -m "Explorer : règle de prix unique (explore_sources.pricing)" -- core/explore_sources tests/test_explore_pricing.py`

### Task 2: Le filtre utilise le prix de chaque résultat et se mémorise

**Files:**
- Modify: `ui/explore_search.py` (`__init__`, `set_price_filter`, `_priced`)
- Test: `tests/test_explore_view.py`

**Interfaces:**
- Consumes: `pricing(price, site_type)` (Task 1).
- Produces: `ExploreSearch._site_types() -> dict[str, str]` (id → type, une lecture de `effective_sites` par appel) ;
  `KEY_PRICE = "explore_price_filter"` au niveau du module.

- [ ] **Step 1: Write the failing tests** (dans `tests/test_explore_view.py`, avec ses helpers `setup`, `ids`,
  `pick_price`)

```python
FREE_SITE = {"id": "custom:f", "name": "Mixte", "url": "https://mix.example/?q={q}", "enabled": True,
             "type": "free", "method_id": ""}

def test_price_filter_uses_each_result_price(qtbot, ctx):
    priced = dataclasses.replace(RES, source="custom:f", key="custom:f:1", price="4,99 €")
    zero = dataclasses.replace(PAID, key="custom:p:2", price="0")
    w = setup(qtbot, ctx, results=(RES, PAID, priced, zero), sites=SITES + [FREE_SITE])
    keys = lambda: sorted(w.explore.results[i].key for i in ids(w))
    pick_price(w, "paid")
    assert keys() == sorted(["custom:p:1", "custom:f:1"])
    pick_price(w, "free")
    assert keys() == sorted([RES.key, "custom:p:2"])

def test_price_filter_restored_and_sanitized(qtbot, ctx):
    w = setup(qtbot, ctx)
    pick_price(w, "paid")
    assert ctx.settings.get("explore_price_filter") == "paid"
    assert ExploreSearch(ctx, w.state, w.explore._loader).price_filter == "paid"
    for bad in ("freemium", None, 3):
        ctx.settings.set("explore_price_filter", bad)
        assert ExploreSearch(ctx, w.state, w.explore._loader).price_filter == "all"

def test_site_types_read_once_per_show(qtbot, ctx, monkeypatch):
    w = setup(qtbot, ctx)
    pick_price(w, "free")
    calls = []
    real = explore_lists.effective_sites
    monkeypatch.setattr(explore_lists, "effective_sites", lambda s: calls.append(1) or real(s))
    w.explore._show()
    assert len(calls) == 1
```
  (Imports à ajouter : `from ui.explore_search import ExploreSearch`, `from core import explore_lists`. Ajouter à
  `setup` un paramètre `sites=SITES`, écrit dans `explore.KEY_SITES` à la place de `SITES`.)

- [ ] **Step 2:** `.venv/bin/python -m pytest tests/test_explore_view.py -q -k "price or site_types"` → les 3 nouveaux
  tests échouent, `test_price_and_site_filters_do_not_research` passe toujours.
- [ ] **Step 3:** implémenter :
  - `__init__` : `price_filter` lu dans `ctx.settings.get(KEY_PRICE, "all")`, gardé seulement s'il vaut `all|free|paid` ;
  - `set_price_filter` : valide comme aujourd'hui, puis `settings.set(KEY_PRICE, …)` avant `_show()` ;
  - `_priced` : `types = self._site_types()` une fois, puis `pricing(r.price, types.get(r.source, "free")) == self.price_filter` ;
  - `site_type(source)` (appelé par la fenêtre et `_enrich`) délègue à `_site_types().get(source, "free")`.
- [ ] **Step 4:** `.venv/bin/python -m pytest tests/test_explore_view.py tests/test_search_history.py -q` → PASS.
- [ ] **Step 5:** `git commit -m "Explorer : filtre de prix par résultat, mémorisé" -- ui/explore_search.py tests/test_explore_view.py`

### Task 3: Les vignettes suivent leur carte

**Files:**
- Modify: `ui/explore_search.py` (`_show`, `_start_thumbs.one`, `_thumb`)
- Test: `tests/test_explore_view.py`

**Interfaces:**
- Produces: `ExploreSearch._mid_of: dict[str, int]` (clé de résultat → id de ligne courant, reconstruit par `_show`).
  Les événements de vignette deviennent `(result_key: str, data: bytes)` au lieu de `(motif_id, data)`.

- [ ] **Step 1: Write the failing tests**

```python
def _pm(n):
    from PySide6.QtGui import QPixmap
    return QPixmap(n, n)

def test_filter_keeps_thumbnails_on_their_cards(qtbot, ctx):
    w = setup(qtbot, ctx)
    ld, mid = w.explore._loader, w.explore._mid_of
    ld.set_external(mid[RES.key], _pm(10)); ld.set_external(mid[PAID.key], _pm(20))
    pick_price(w, "paid")
    assert ld.external(mid[PAID.key]).width() == 20
    pick_price(w, "all")
    assert ld.external(mid[RES.key]).width() == 10 and ld.external(mid[PAID.key]).width() == 20
    w.explore.set_site_filter({"custom:p"})
    assert ld.external(mid[PAID.key]).width() == 20

def test_late_thumbnail_lands_on_its_card(qtbot, ctx):
    w = setup(qtbot, ctx)
    png = _png_bytes(16)      # helper du fichier de test : QImage 16×16 → PNG via QBuffer + QImage.save(buf, "PNG")
    pick_price(w, "paid")
    w.explore._thumb((PAID.key, png))
    assert w.explore._loader.external(w.explore._mid_of[PAID.key]).width() == 16
    w.explore._thumb((RES.key, png))          # carte filtrée : rien n'est posé
    assert RES.key not in w.explore._mid_of

def test_synthetic_rows_get_no_thumbnail(qtbot, ctx):
    w = setup(qtbot, ctx)
    ld = w.explore._loader
    for m in list(w.grid.motifs.rows):
        ld.set_external(m.id, _pm(10))
    w.explore._skel = 6
    pick_price(w, "paid")                     # 1 carte + 5 emplacements vides
    rows = w.grid.motifs.rows
    assert all(ld.external(m.id) is None for m in rows if m.sha256.startswith("~"))
```

- [ ] **Step 2:** `.venv/bin/python -m pytest tests/test_explore_view.py -q -k thumbnail` → FAIL (`_mid_of` absent).
- [ ] **Step 3:** implémenter :
  - `_show` : avant de vider `self.results`, relever `old = {r.key: pm}` pour chaque ligne dont `_loader.external(mid)`
    existe. Après la construction des lignes, construire `_mid_of`. Pour chaque ligne : résultat avec image dans `old`
    → `set_external(mid, pm)` si ce n'est pas déjà ce pixmap ; toute autre ligne → `drop_external(mid)`.
  - `one()` émet `tc.event((r.key, data))` ; `_thumb((key, data))` pose l'image sur `_mid_of.get(key)` et ne fait rien
    si la carte n'est plus affichée. `set_thumb` (fiche Details) ne change pas.
  - Le rechargement de vignettes de `_finish` (vue groupée) reste en place : il sera inutile, mais l'enlever sort de
    l'étape.
- [ ] **Step 4:** `.venv/bin/python -m pytest tests/test_explore_view.py tests/test_explore_ui.py -q` → PASS.
- [ ] **Step 5:** `git commit -m "Explorer : vignettes recalées par résultat après filtrage" -- ui/explore_search.py tests/test_explore_view.py`

### Task 4: Une fiche enrichie refait le filtrage

**Files:**
- Modify: `ui/explore_search.py` (`_enriched`)
- Test: `tests/test_explore_view.py`

**Interfaces:**
- Consumes: `_mid_of` (Task 3), `_visible()`.

- [ ] **Step 1: Write the failing test**

```python
def test_enriched_price_moves_card_out_of_filter(qtbot, ctx):
    w = setup(qtbot, ctx)
    pick_price(w, "free")
    assert RES.key in w.explore._mid_of
    w.explore._enriched([dataclasses.replace(RES, price="3,00 €")])
    assert RES.key not in w.explore._mid_of and ids(w) == []
    pick_price(w, "paid")
    assert sorted(w.explore._mid_of) == sorted([RES.key, PAID.key])
```

- [ ] **Step 2:** `.venv/bin/python -m pytest tests/test_explore_view.py::test_enriched_price_moves_card_out_of_filter -q` → FAIL.
- [ ] **Step 3:** dans `_enriched`, après les remplacements : `_show(patch=True)` si l'ensemble des clés de
  `_visible()` diffère de `set(_mid_of)`, ou si les lignes de carte changent (condition actuelle). Sinon, rien.
- [ ] **Step 4:** `.venv/bin/python -m pytest tests/test_explore_view.py tests/test_explore_ui.py tests/test_search_history.py -q` → PASS.
- [ ] **Step 5:** `git commit -m "Explorer : une fiche enrichie refait le filtre de prix" -- ui/explore_search.py tests/test_explore_view.py`

### Task 5: Badge et bookmarks utilisent la même règle, journal, suite complète

**Files:**
- Modify: `ui/widgets/explore_props.py:380`, `ui/widgets/favorites_panel.py` (`_subtitle`)
- Test: `tests/test_favorites_panel_mode.py` (le test existant `test_sous_titre_prix_zero_et_site_payant` doit rester vert)
- Modify (non commité) : `CHANGELOG.md`, `handover_BroderieCatalogue.md`

**Interfaces:**
- Consumes: `pricing` (Task 1) ; `explore.site_type(source)` (renvoie `""` si inconnu, accepté par `pricing`).

- [ ] **Step 1: Write the failing test**

```python
def test_sous_titre_prix_zero_sur_site_payant(qtbot, ctx):     # à côté de test_sous_titre_prix_zero_et_site_payant
    cid = explore.custom_id("Boutique", "https://shop.test/?q={q}")
    explore.save_sites(ctx.settings, [{"id": cid, "name": "Boutique", "url": "https://shop.test/?q={q}", "type": "paid"}])
    zero = explore.Result(cid, f"{cid}:0", "Offert", "https://shop.test/o", "", price="0")
    p = panel(qtbot, ctx, [zero])
    p.set_explore(True)
    assert p.model.index(0).data(SubRole) == "Boutique · Gratuit"
```
  (`test_site_type_and_free_badge` existant couvre déjà le badge : il doit rester vert.)

- [ ] **Step 2:** lancer ce test → FAIL (`"Boutique"` seul).
- [ ] **Step 3:** `_subtitle` : `p = pricing(r.price, explore.site_type(r.source))` ; libellé = `tr("Gratuit")` si
  `p == "free"`, sinon `r.price` (rien si vide). Badge de `explore_props` : `free = pricing(m.price, self._site_type) == "free"`
  (même comportement qu'aujourd'hui, une seule définition).
- [ ] **Step 4:** `.venv/bin/python -m pytest tests/test_favorites_panel_mode.py tests/test_ui_explore_props.py tests/test_explore_ui.py -q` → PASS.
- [ ] **Step 5:** `git commit -m "Explorer : badge et bookmarks sur la règle de prix unique" -- ui/widgets/explore_props.py ui/widgets/favorites_panel.py tests/test_favorites_panel_mode.py`
- [ ] **Step 6:** entrée EN TÊTE de `## [Non publié]` dans `CHANGELOG.md`, format canonique :
  `### 2026-12-19 · Correction · Filtre Tous / Gratuit / Payant de l'Explorer`, Composant App, Problème (filtre par
  type de site : « Payant » vide, articles payants sous « Gratuit », images échangées entre cartes après filtrage),
  Solution (règle `explore_sources.pricing`, vignettes recalées par résultat, refiltrage à l'enrichissement, choix
  mémorisé), Source (commits des Tasks 1 à 5, spec). Entrée datée en tête de « Historique » du handover. **Ne pas
  commiter ces deux fichiers** (ils portent le travail Atelier non commité).
- [ ] **Step 7:** `.venv/bin/python -m pytest -q -m "not slow"`, puis la suite complète `.venv/bin/python -m pytest -q`
  → tout vert, hors le test instable connu `test_key_rename.py::test_view_rename_conflict_confirms_overwrite` (à relancer seul).
  `tests/test_changelog.py` doit passer.
