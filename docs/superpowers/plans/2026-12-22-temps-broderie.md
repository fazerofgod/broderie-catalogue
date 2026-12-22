# Temps de broderie par motif — plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Chaque motif affiche une durée de broderie estimée selon sa complexité, réglable dans Réglages › Machine, visible sur les cartes et dans le panneau, avec un tri et un filtre par durée.

**Architecture:**
- **Calcul** : un nombre de « points équivalents » (points pondérés par leur longueur, plus les sauts) est calculé à l'analyse et stocké dans `pattern.weighted_stitches`.
- **Réglages** : les trois valeurs (vitesse, changement de fil, coupe) forment un `Timing` tenu en mémoire par `core/design_check.py`. Il est posé au démarrage et à chaque modification, sur le modèle de `i18n.set_language`.
- **Conséquence** : `estimate_seconds` et le SQL de tri et de filtre le lisent sans qu'on ait à faire passer les réglages par chaque écran.

**Tech Stack:** Python 3.12, PySide6, SQLite (migrations `data/migrations/NNN.sql`), pytest + pytest-qt.

**Spec:** `docs/superpowers/specs/2026-12-22-temps-broderie-design.md`

## Global Constraints

- Valeurs par défaut inchangées : 600 points/min, 30 s par changement de fil, 7 s par coupe.
- Bornes : vitesse de 100 à 1500 points/min ; temps de 0 à 600 s. Une valeur hors bornes ou illisible est ramenée dans les bornes, ou à la valeur par défaut.
- Poids des points selon leur longueur : ≤ 4 mm → 1 ; de 4 à 7 mm → 1,3 ; > 7 mm → 1,6. Un saut compte pour 3 points (choix du plan, à noter dans le CHANGELOG).
- Tant que `weighted_stitches` vaut NULL (motif pas encore réanalysé), on utilise `stitch_count`.
- Format affiché : `format_duration` existant (« 45 min », « 1 h 05 min »), précédé de « ≈ ».
- Interface en FR et EN : toute nouvelle chaîne `tr()` reçoit sa traduction dans le fichier `core/locales/en_*.py` de sa zone.
- Commits par chemin uniquement (`git commit -- <chemins>`), jamais de `git switch`. Ne pas réécrire `ui/main_window.py`, n'y faire que des éditions localisées.
- CHANGELOG : une entrée canonique en tête de `## [Non publié]` (Ajout · App).

## Review Focus

1. **Bord du filtre** : une carte affichant « ≈ 15 min » doit apparaître dans « ≤ 15 min ». Le filtre compare des **minutes arrondies**, comme l'affichage (Task 3).
2. **Motif illisible ou pas encore analysé** (`stitch_count` NULL) : pas de durée affichée, absent des résultats du filtre, rangé en dernier au tri (Tasks 3 et 5).
3. **Réglage corrompu dans le JSON** (chaîne, négatif, 0) : jamais de division par zéro, l'app démarre avec des valeurs bornées (Task 1).
4. **Changement de réglage** : les cartes, le panneau, le tri et le filtre se mettent à jour sans relancer l'app (Task 4).
5. **Carte étroite** : quand la place manque, la durée disparaît d'abord, et les dimensions restent (Task 5).

---

### Task 1 : Le calcul (`Timing`, points équivalents, estimation)

**Files:**
- Modify: `core/design_check.py`
- Test: `tests/test_embroidery_time.py` (nouveau)

**Interfaces:**
- Produces :
  - `@dataclass(frozen=True) class Timing: spm: float = 600; color_change_s: float = 30; trim_s: float = 7`
  - `timing_from(settings) -> Timing` : lit les clés `embroidery_speed_spm`, `embroidery_color_change_s` et `embroidery_trim_s` (via `settings.get`), applique les bornes et revient aux valeurs par défaut si une valeur est illisible.
  - `set_timing(t: Timing) -> None` et `current_timing() -> Timing` : réglage tenu au niveau du module, `Timing()` par défaut.
  - `weighted_stitches(design) -> float`
  - `estimate_seconds(stitches: float, trims: int, color_changes: int, timing: Timing | None = None) -> int` : `None` veut dire `current_timing()`. Les appelants actuels ne changent pas.
  - `duration_sql(alias: str = "p") -> tuple[str, list]` : expression SQL de la durée en secondes, avec ses 3 paramètres tirés de `current_timing()`, du type `(COALESCE({a}.weighted_stitches, {a}.stitch_count) * 60.0 / ? + COALESCE({a}.trim_count, 0) * ? + COALESCE({a}.color_changes, 0) * ?)`.
- Constantes : `SPEED_SPM`, `TRIM_S` et `COLOR_CHANGE_S` restent comme valeurs par défaut. Ajouter `LONG_MM = (4.0, 7.0)`, `LONG_WEIGHTS = (1.0, 1.3, 1.6)` et `JUMP_WEIGHT = 3`.

- [ ] **Step 1 : Écrire les tests** (reprendre `mk` et `line` de `tests/test_design_check.py`, en les important ou en les recopiant)
  - `test_short_stitches_weight_one` : 1 run de 11 points espacés de 1 mm. `weighted_stitches(d) == d.stitch_count + 3 * d.jump_count`.
  - `test_long_stitches_weigh_more` : 1 run de 3 points espacés de 5 mm, puis 1 run de 3 points espacés de 10 mm. Chaque premier point d'un run compte 1 (pas de longueur). Attendu : `(1 + 2*1.3) + (1 + 2*1.6) + 3 * d.jump_count`, à `pytest.approx` près.
  - `test_estimate_defaults_unchanged` : `estimate_seconds(12000, 0, 0) == 1200` et `estimate_seconds(600, 2, 1) == 60 + 14 + 30`.
  - `test_estimate_custom_timing` : `estimate_seconds(1000, 1, 1, Timing(1000, 60, 10)) == 60 + 10 + 60`.
  - `test_set_timing_is_default` : `set_timing(Timing(300))`, puis `estimate_seconds(300, 0, 0) == 60`. Remettre `Timing()` dans un `finally` (ou une fixture autouse locale).
  - `test_timing_from_clamps` : `{"embroidery_speed_spm": 0, "embroidery_color_change_s": -5, "embroidery_trim_s": "x"}` donne `Timing(100, 0, 7)` ; `{"embroidery_speed_spm": 9999}` donne `spm == 1500` ; `{}` donne `Timing()`. Utiliser une petite classe à méthode `get`.
- [ ] **Step 2** : `.venv/bin/python -m pytest tests/test_embroidery_time.py -q` → ÉCHEC (ImportError).
- [ ] **Step 3** : implémenter les interfaces ci-dessus dans `core/design_check.py`.
  - Longueur d'un point = distance au point précédent du même run (`Block.runs`), en dixièmes de mm, donc divisée par 10.
  - `duration_sql` n'insère que des paramètres `?`, jamais de valeur formatée dans le texte SQL.
- [ ] **Step 4** : relancer ce fichier, puis `tests/test_design_check.py` → tout passe.
- [ ] **Step 5** : commit `core/design_check.py tests/test_embroidery_time.py`.

### Task 2 : Le catalogue garde les points équivalents

**Files:**
- Create: `data/migrations/020.sql`
- Modify: `core/analyzer.py`, `core/models.py` (`Motif`), `core/repos/motifs.py` (`_COLS`, `_build`), `core/indexer.py` (ligne 330, remise à NULL)
- Test: `tests/test_embroidery_time.py`

**Interfaces:**
- Consumes : `weighted_stitches(design)` (Task 1).
- Produces : colonne `pattern.weighted_stitches REAL` (NULL par défaut) ; champ `Motif.weighted_stitches: float | None = None` ; `ANALYZER_VERSION = 2`.

- [ ] **Step 1 : Écrire les tests**
  - `test_migration_020(db)` : `user_version == len(list_migrations())` et la colonne `weighted_stitches` figure dans `PRAGMA table_info(pattern)`. Modèle : `tests/test_atelier_nas_save.py::test_migration_017`.
  - `test_analyzer_stores_weighted` : indexer un petit motif réel avec le même montage que les tests de l'analyseur existants (chercher `Analyzer(` dans `tests/`). Vérifier `weighted_stitches IS NOT NULL` et `weighted_stitches >= stitch_count`, puis `MotifRepo.get(id).weighted_stitches` égal à la valeur en base.
  - `test_analyzer_version_triggers_reanalysis` : un motif avec `analyzed_version=1` fait partie des candidats (même mécanisme que `_CANDIDATES`).
- [ ] **Step 2** : lancer ces tests → ÉCHEC.
- [ ] **Step 3** : implémenter.
  - `020.sql` : `ALTER TABLE pattern ADD COLUMN weighted_stitches REAL;`, précédé d'un commentaire d'une ligne.
  - `_store` écrit `round(dc.weighted_stitches(d), 1)` avec les autres compteurs, et NULL dans la branche d'erreur.
  - `core/indexer.py:330` remet aussi `weighted_stitches=NULL`.
- [ ] **Step 4** : relancer ces tests, puis `tests/test_engine.py` et les tests de l'analyseur et des migrations (`-k "analy or migra or engine"`) → tout passe.
- [ ] **Step 5** : commit des fichiers listés.

### Task 3 : Tri et filtre par durée dans le dépôt

**Files:**
- Modify: `core/repos/motifs.py` (`TRIS`, `_where`), `core/models.py` (`Filtres`)
- Test: `tests/test_embroidery_time.py`

**Interfaces:**
- Consumes : `duration_sql` (Task 1), colonne `weighted_stitches` (Task 2).
- Produces :
  - `Filtres.duree_max_min: int | None = None` : durée arrondie ≤ N minutes.
  - `Filtres.duree_min_min: int | None = None` : durée arrondie > N minutes.
  - Tri `"duree"`.

- [ ] **Step 1 : Écrire les tests.** Monter un catalogue comme dans `tests/test_engine.py` (même fixture), puis poser les compteurs par `UPDATE pattern SET stitch_count=?, weighted_stitches=?, trim_count=0, color_changes=0`.
  - `test_sort_by_duration` : A (6 000 pts, 6 000 équivalents → 10 min), B (6 000 pts, 18 000 équivalents → 30 min), C (`stitch_count` NULL, rendu lisible pour apparaître). `query(tri="duree")` → [A, B, C] ; `query(tri="duree", desc=True)` → B avant A, C toujours dernier.
  - `test_null_weighted_falls_back` : B avec `weighted_stitches` NULL est trié selon `stitch_count` (10 min).
  - `test_filter_duration_rounded_edge` : un motif à 9 050 équivalents (905 s ≈ « 15 min ») est inclus par `Filtres(duree_max_min=15)` ; un motif à 9 400 (≈ 16 min) est exclu.
  - `test_filter_over` : `Filtres(duree_min_min=60)` ne garde que les motifs > 60 min. Un motif sans `stitch_count` est exclu de tout filtre de durée.
  - `test_filter_follows_timing` : avec `set_timing(Timing(1200))`, le motif à 30 min passe sous `duree_max_min=15`. Remettre `Timing()` ensuite.
- [ ] **Step 2** : lancer → ÉCHEC.
- [ ] **Step 3** : implémenter.
  - `TRIS["duree"]` : `"p.stitch_count IS NULL, {dur} {d}, fold(p.title), p.id"`.
  - `query` et `_split_ids` remplacent `{dur}` par l'expression de `duration_sql("p")` et ajoutent ses paramètres **avant** `LIMIT`. Les autres tris ne contiennent pas `{dur}`, donc le `.format` reste neutre pour eux.
  - `_where` ajoute `ROUND(<dur>/60.0) <= ?` (et `> ?`) sur l'unité `p`, avec `p.stitch_count IS NOT NULL`.
- [ ] **Step 4** : relancer ces tests, puis `tests/test_engine.py` → tout passe.
- [ ] **Step 5** : commit.

### Task 4 : Réglages › Machine › « Temps de broderie » et propagation

**Files:**
- Modify: `core/settings.py` (`GLOBAL_KEYS`), `ui/widgets/settings/machine.py`, `ui/widgets/general_settings.py` (signal), `ui/settings.py` (relais, comme `machine_image_changed` ligne 79), `main.py` (≈ ligne 219), `ui/main_window.py` (≈ ligne 496, édition localisée)
- Test: `tests/test_embroidery_time.py` (qtbot)

**Interfaces:**
- Consumes : `Timing`, `timing_from`, `set_timing` (Task 1).
- Produces :
  - `class TimingOptions(QWidget)` dans `machine.py` : 3 `QSpinBox`, ses attributs `speed_spin`, `change_spin` et `trim_spin`, `Signal changed`, et `reset()`. Libellés : « Vitesse de broderie (points/min) », « Changement de fil (s) », « Coupe (s) ». Aide en `style.secondary_label` : « Sert à estimer la durée de chaque motif. »
  - `GeneralSettings.timing_changed = Signal()`.

- [ ] **Step 1 : Écrire les tests**
  - `test_timing_options_writes_and_applies(qtbot, ctx)` : régler `speed_spin` à 800 → `ctx.settings.get("embroidery_speed_spm") == 800`, `current_timing().spm == 800` et `changed` émis.
  - `test_timing_options_reset` : `reset()` revient à 600 / 30 / 7 et pose les valeurs par défaut.
  - `test_timing_keys_are_global` : les trois clés figurent dans `GLOBAL_KEYS`.
  - Fixture `ctx` : reprendre celle des tests de `ui/widgets/settings` existants (chercher `SendOptions(` ou `build(ctx` dans `tests/`).
- [ ] **Step 2** : lancer → ÉCHEC.
- [ ] **Step 3** : implémenter.
  - Bornes des spinbox = bornes globales.
  - Chaque modification écrit le réglage, appelle `set_timing(timing_from(ctx.settings))` puis émet `changed`.
  - Dans `build` : nouveau groupe `page.group(tr("Temps de broderie"))`, placé après « Envoi », avec les mots-clés de recherche « durée temps vitesse points minute coupe changement fil ». `reset()` de la page appelle `page.timing.reset()`. `page.timing.changed` est relié à `gs.timing_changed`.
  - `main.py` : juste après `set_language`, `design_check.set_timing(timing_from(GlobalSettings(paths.global_settings_path())))`.
  - `main_window.py` : à côté de `machine_image_changed.connect`, `dlg.general.timing_changed.connect(...)`, qui appelle `self.state.reload(keep=True)` et rafraîchit le panneau de propriétés (sa méthode d'affichage du motif courant).
- [ ] **Step 4** : relancer ces tests, puis `-k settings` → tout passe.
- [ ] **Step 5** : commit.

### Task 5 : Affichage (cartes, panneau, relecture, fiche atelier)

**Files:**
- Modify: `ui/widgets/cards.py`, `ui/widgets/grid.py` (≈ lignes 129 et 398), `ui/widgets/properties.py` (≈ ligne 758), `core/send_review.py` (ligne 32), `ui/workshop_sheet.py` (lignes 103 et 108)
- Test: `tests/test_cards.py`, `tests/test_embroidery_time.py`

**Interfaces:**
- Consumes : `estimate_seconds`, `weighted_stitches`, `current_timing` (Task 1) ; `Motif.weighted_stitches` (Task 2).
- Produces : `duration_text(m: Motif) -> str` dans `cards.py`, qui renvoie « ≈ 45 min », ou « » si `stitch_count`, `trim_count` ou `color_changes` vaut None.

- [ ] **Step 1 : Écrire les tests**
  - `test_duration_text` : un `Motif` à 27 000 points (`weighted_stitches` None, 0 coupe, 0 changement) donne `"≈ 45 min"` ; avec `weighted_stitches=12000` → `"≈ 20 min"` ; `stitch_count=None` → `""`.
  - `test_review_uses_weighted` : `build_review` sur un EXP à longs points (fixture EXP existante ou motif construit puis `convert_to_exp`) donne `seconds == estimate_seconds(weighted_stitches(design), …)`.
  - `test_sheet_uses_weighted_and_timing` : sous `set_timing(Timing(300))`, `prepare_sheet(...)` donne un `total` égal au double de celui obtenu à 600. Le temps par couleur utilise `current_timing().spm` au lieu de `SPEED_SPM`.
- [ ] **Step 2** : lancer → ÉCHEC.
- [ ] **Step 3** : implémenter.
  - Grille : la ligne de droite affiche `dims · durée` si elle tient, sinon `dims` seules (même calcul `horizontalAdvance`). La durée est aussi ajoutée au texte accessible et à l'infobulle.
  - Panneau : `estimate_seconds(m.weighted_stitches or m.stitch_count, …)`.
  - Atelier (`timeline.py`, `statusbar.py`, `simulate.py`) : aucun code à modifier. Ces écrans suivent les réglages par `current_timing()`, sans pondération : l'Atelier n'a pas les points équivalents d'un motif en cours d'édition. Noter cette limite dans le CHANGELOG.
- [ ] **Step 4** : relancer ces tests, puis `tests/test_cards.py`, `tests/test_ui_hover_cards.py` et `-k "review or sheet or properties"` → tout passe.
- [ ] **Step 5** : commit.

### Task 6 : Tri et filtre dans l'interface

**Files:**
- Modify: `ui/main_window.py` (`_sort_entries`, ligne ≈ 2442, édition localisée), `ui/state.py` (état, `build_filtres`, `has_filters`, `clear_filters`), `ui/widgets/filter_bar.py` (sélecteur et pastille)
- Test: `tests/test_embroidery_time.py` (qtbot)

**Interfaces:**
- Consumes : `Filtres.duree_max_min` et `Filtres.duree_min_min`, tri `"duree"` (Task 3).
- Produces :
  - `CatalogueState.duree: str = ""`, parmi `"" | "le15" | "le30" | "le60" | "gt60"` ;
  - `CatalogueState.set_duree(code: str) -> None` ;
  - `DUREES = {"le15": (None, 15), "le30": (None, 30), "le60": (None, 60), "gt60": (60, None)}` dans `ui/state.py`, sous la forme `(min, max)`.

- [ ] **Step 1 : Écrire les tests**
  - `test_state_duree_to_filtres` : `set_duree("le30")` → `build_filtres().duree_max_min == 30`, `has_filters` vrai ; `"gt60"` → `duree_min_min == 60` ; `clear_filters()` → `duree == ""`.
  - `test_filter_bar_duree_box_and_pill(qtbot)` : choisir « ≤ 30 min » dans `filter_bar.duree_box` met `state.duree` à `"le30"` et affiche une pastille « ≤ 30 min ». Cliquer sur son × remet « Toutes les durées ».
  - `test_sort_entry_present` : `("Durée (plus courts d'abord)", "duree")` figure dans `MainWindow._sort_entries()`.
- [ ] **Step 2** : lancer → ÉCHEC.
- [ ] **Step 3** : implémenter.
  - `duree_box` est un `FittedComboBox` placé juste après `type_box`. Libellés : « Toutes les durées », « ≤ 15 min », « ≤ 30 min », « ≤ 1 h », « > 1 h ». Nom accessible : « Filtrer par durée de broderie ».
  - Le choix n'est pas mémorisé entre deux lancements, comme le filtre de type. Le sélecteur est masqué en mode Explorer, comme `type_box`.
- [ ] **Step 4** : relancer ces tests, puis `-k "filter_bar or state or sort"` → tout passe.
- [ ] **Step 5** : commit.

### Task 7 : Traductions, CHANGELOG, vérification complète

**Files:**
- Modify: `core/locales/en_settings_key.py` ou `en_catalogue.py` (selon la zone de chaque chaîne), `CHANGELOG.md`, `handover_BroderieCatalogue.md`

- [ ] **Step 1** : ajouter les traductions EN de toutes les nouvelles chaînes. Lancer les tests de couverture des traductions (`-k "locale or i18n"`) → tout passe.
- [ ] **Step 2** : ajouter l'entrée CHANGELOG `### 2026-12-22 · Ajout · Temps de broderie par motif`.
  - **Composant** : App.
  - **Changement** : durée sur les cartes, tri et filtre, réglages.
  - **Problème** : estimation fixe, cachée dans le panneau.
  - **Solution** : points équivalents (seuils 4/7 mm, saut = 3 points, réanalyse en fond via `ANALYZER_VERSION` 2) ; l'Atelier suit les réglages sans pondération.
  - **Source** : spec et plan.
  - Lancer `tests/test_changelog.py` → tout passe.
- [ ] **Step 3** : suite complète `.venv/bin/python -m pytest -q` (~12 min) → 0 échec. `tests/test_key_rename.py::test_view_rename_conflict_confirms_overwrite` est connu instable : le relancer seul s'il échoue.
- [ ] **Step 4** : vérification réelle avec `./run.sh --demo`.
  - Les cartes affichent « · ≈ N min ».
  - Le tri « Durée » met les plus courts d'abord.
  - Le filtre « ≤ 30 min » réduit la grille et affiche une pastille.
  - Réglages › Machine › vitesse 1200 : les durées sont divisées par environ 2 sans relancer l'app.
  - Le panneau suit le même calcul.
- [ ] **Step 5** : entrée datée en tête de l'historique du handover, puis commit par chemins.
