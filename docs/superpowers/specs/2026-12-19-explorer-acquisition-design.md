# Explorer → collection : filtre de prix, téléchargement, édition, panier (design)

## Context
Le filtre `Tous / Gratuit / Payant` de l'Explorer est cassé. L'utilisateur veut ensuite un flux complet :
recherche → téléchargement (gratuits d'abord) → Atelier → collection, puis une aide pour les modèles payants.
Lecture seule jusqu'à validation. BMAD n'est pas installé en local : ses principes sont appliqués sans l'outil.

## 0. Diagnostic du filtre (code lu)
Cause principale : **le filtre trie par type de SITE déclaré, et non par le prix du résultat.**
`ui/explore_search.py:102-105` `_priced()` → `self.site_type(r.source) == self.price_filter`.
- Les 5 sources intégrées sont toujours `free` (`core/explore.py:176-178`, `normalize_sites:268`). Résultat :
  **« Payant » est vide** tant qu'aucun site perso n'est déclaré payant, et **« Gratuit » affiche des articles à
  « 4,99 € »** dès qu'un site déclaré gratuit (WooCommerce/Shopify mixte) en renvoie.
- **Trois définitions de « gratuit » qui divergent :**
  - `ExploreSearch.site_type` : site inconnu = `free` (`ui/explore_search.py:74`) ;
  - `explore.site_type` : site inconnu = `""` (`core/explore.py:176`), utilisée par `favorites_panel._subtitle:133` ;
  - badge de la fiche : `price == "0"` ou (prix vide et site gratuit) (`ui/widgets/explore_props.py:380`).
- Le prix arrive tard (enrichissement : `_enriched` → `replace_result`). `_enriched` ne refait `_show()` que si la
  hauteur des cartes change. Avec un filtre par prix, une carte enrichie ne sortirait (ou n'entrerait) pas dans le filtre.
- Coût : `site_type()` reparcourt `effective_sites(settings)` pour CHAQUE résultat à chaque `_show()`, et `_show()`
  tourne à chaque site qui répond.
- Écarté : pas de filtre côté API, pas de confusion chaîne/booléen (`"free"`/`"paid"` sont cohérents), pas d'effet du
  cache (le filtre est recalculé à chaque `_show()`). Le filtre n'est pas mémorisé entre deux sessions (connu).
- `norm_price` (`core/explore_extract.py:114`) donne déjà `"0"` = gratuit, `""` = inconnu, sinon prix affiché.

## Ce qui existe déjà (à réutiliser)
- Téléchargement : `explore.can_download` → `add_to_folder` → `fetch` (cache par clé, extraction zip bornée, hôte de
  confiance, écriture atomique) → `ExploreActions._downloaded` → `_index_then_tag` (`ui/explore_actions.py`).
- Étape de résolution déjà présente pour un site : `_archive_url` (`core/explore.py:843`). Lien de fichier pris dans
  la fiche : `explore_detail.merge` (`download_url = files[0]`, sites gratuits seulement, `core/explore_detail.py:227`).
- Classement des liens : `core/explore_links.py` (OK, REDIRECT, LOGIN, SOFT404, BLOCKED…).
- Tâches de fond : `ctx.runner.submit(fn, key=, on_result=, on_error=, on_event=)` (`ui/workers.py`), déjà hors du fil UI.
- Ouvrir dans l'Atelier : `state.set_scope(SCOPE_ATELIER)` + `atelier.open_path(path)` (`ui/main_window.py:1278`).
- Enregistrer depuis l'Atelier : `ui/atelier/library.py` `write_file` (n'écrase jamais : `unique_name`),
  `save_to_library`, projet `.docfile` (`core/atelier/docfile.py`).
- Doublons : `pattern.sha256 UNIQUE` (`data/migrations/001.sql`), `MotifRepo.ids_for_paths`, `unit_for_remote`.
- Bookmarks distants : `ExploreActions.favorites()` (réglage `explore_favorites`), `ui/widgets/favorites_panel.py`.
- Manque : aucune provenance stockée (pas d'URL d'origine, de site, de prix ni de licence en base).

## Décisions de l'utilisateur (2026-12-19)
- Prix inconnu → **selon le site** (un prix lu l'emporte toujours ; aucune carte ne disparaît des deux filtres).
- Architecture → **modulaire** (un adaptateur par site).
- Clic « + » sur un gratuit → **collection, en fond** ; le toast propose « Ouvrir dans l'Atelier » ; un réglage permet
  de changer ce choix.
- Enregistrement d'un modèle modifié → **nouvelle copie liée** ; l'original n'est jamais touché.

Approches écartées : « sobre » (tout dans `explore.py`, qui fait déjà 1060 lignes) ; « hybride » (deux modules
extraits, sans adaptateur par site).

## Architecture retenue : adaptateurs par site, migration progressive
Risque principal : 12 fichiers de tests simulent la couche réseau d'`explore` (`monkeypatch.setattr(explore, …)`).
Une refonte d'un seul bloc les casserait. On migre donc site par site :
- **La couche réseau reste dans `core/explore.py`** (`_new_session`, `_get`, `_get_html`, `_get_json`, `_throttle`,
  `_trusted`, `fetch`, `_extract_zip`). Les adaptateurs l'appellent par `explore._get(...)` (lookup d'attribut
  du module), donc les monkeypatches existants restent valables.
- **Paquet `core/explore_sources/`** :
  - `__init__.py` : un `Adapter` (id, `search(query, sess, cancel, limit)`, `pricing(result)`, `resolve(result, sess,
    cancel) -> Resolution`) et un registre `adapter_for(source_id)` (intégrés par id, perso/listes → générique).
  - `pricing.py` : la règle de prix par défaut, **seule définition** : `"0"` → free ; prix non vide → paid ; vide → le
    type du site (inconnu → free). Elle est calculée et non stockée, donc le cache des recherches reste compatible.
    Un adaptateur peut la remplacer.
  - `bunnycup.py`, `alice.py`, `kara.py`, `iconify.py`, `archive.py` (reçoit `_archive_url` comme `resolve`),
    `generic.py` (sites perso et listes : règles déclaratives existantes de `explore_extract`).
  - `Resolution` = URL de fichier, OU raison d'échec (`login`, `blocked`, `no_file`, avec repli : ouvrir la page).
    La chaîne par défaut : `download_url` direct → `files` de la fiche (`explore_detail`) → `explore_links.classify`.
- Dans un premier temps, les adaptateurs **enveloppent** `parse_*` et les branches de `_search_source` / `_search_custom`
  sans les réécrire. `search()` passe ensuite par le registre. Les `parse_*` restent importables depuis `explore`
  (ré-export) tant que des tests les visent.
- `can_download` / `fetch` consultent `adapter.resolve` au lieu de `source in SOURCES or _custom_free`.
- Provenance : migration `data/migrations/016.sql`, table `pattern_origin(sha256 PK, parent_sha256, site, page_url,
  price, license, fetched_at)`. Elle est écrite au téléchargement et à l'enregistrement d'une copie modifiée
  (`parent_sha256` = original). Pas de lien par « famille » : les familles du projet sont des familles de TAILLES,
  calculées à partir des noms de fichiers (`core/repos/families.py`).
- Laissé de côté : `freemium` (les « gratuit avec compte » restent `free`, avec la raison `login` à la résolution), les
  adaptateurs payants spécifiques, et le changement de devise.

## Points d'ancrage
| Étape | Fichiers |
|---|---|
| Filtre | `ui/explore_search.py` (`_priced`, `site_type`, `_enriched`), `ui/widgets/explore_props.py:380`, `ui/widgets/favorites_panel.py:133`, `core/explore.py:176` |
| Téléchargement | `core/explore.py` (`can_download`, `fetch`, `_archive_url`), `core/explore_detail.py` (`merge`), `ui/explore_actions.py` |
| Action au clic | `ui/explore_actions.py` (`add_to_collection`, `build_menu`), `ui/main_window.py:1278` (Atelier), réglages Explorer |
| Provenance / doublons | `data/migrations/016.sql` (nouveau), `core/repos/motifs.py`, `ui/explore_actions._downloaded` |
| Édition / versions | `ui/atelier/library.py` (`write_file`, `save_to_library`), `core/atelier/docfile.py`, `core/repos/families.py` |
| Panier | `ui/widgets/favorites_panel.py`, `ExploreActions.favorites` |

## Plan par étapes (chacune livrable seule, CHANGELOG + tests)
1. **Correctif du filtre** (livrable tout de suite, sans attendre le registre). `core/explore_sources/pricing.py`.
   Le filtre (`_priced`), le badge (`explore_props:380`) et le sous-titre des bookmarks (`favorites_panel:133`)
   l'utilisent. `_enriched` refait `_show(patch=True)` quand un résultat change de catégorie. Les types des sites
   sont lus une fois par `_show()`. Le choix du filtre est mémorisé (réglage `explore_price_filter`).
   Tests : site gratuit avec un article à 4,99 € → Payant ; « 0 » sur un site payant → Gratuit ; prix vide → type du
   site ; un enrichissement fait sortir la carte du filtre.
2. **Registre d'adaptateurs** : sites intégrés enveloppés, `archive.resolve`, `generic`. La suite complète doit rester
   verte à chaque site migré.
3. **Téléchargement des gratuits (MVP).** `adapter.resolve`, avec une raison claire en cas d'échec. Contrôle de doublon
   par sha256 après `fetch` et avant la copie (« déjà dans la collection »). Écriture de `pattern_origin`. Réglage
   `explore_click_action` (collection par défaut, ou Atelier). Le toast « Ouvrir dans l'Atelier » utilise
   `atelier.open_path`. Tout passe par `ctx.runner`, sans `exec()` modal.
4. **Édition et versions.** Une copie modifiée est un nouveau fichier (`write_file`, qui n'écrase déjà jamais) nommé
   « … (modifié) ». Elle hérite de la provenance de l'original, avec `parent_sha256`. La vignette et l'index sont
   refaits par l'indexation existante.
5. **Aide pour les payants.** Bookmarks groupés par site, puis « Ouvrir dans le navigateur » avec une liste à cocher.
   Panier en un lien quand le site le permet : Shopify accepte `/cart/<variante>:<qté>,…` (plusieurs articles),
   WooCommerce `?add-to-cart=<id>` (un article par lien). **Pas de paiement dans l'app** : le WebView Qt n'a pas les
   cookies, mots de passe ni Apple Pay de Safari, et un paiement dans une fenêtre tierce ressemble à de
   l'hameçonnage. Le paiement se fait dans le navigateur par défaut.

## Vérification
- `pytest tests/test_explore_view.py tests/test_search_history.py tests/test_ui_explore_props.py tests/test_explore_detail.py`
  + nouveaux tests `tests/test_explore_pricing.py`, `tests/test_explore_sources.py` ; puis la suite complète
  (les 12 fichiers qui simulent la couche réseau d'`explore` doivent rester verts sans modification).
- À la main (`_Run_BroderieCatalogue.command`) : recherche « rose », basculer Tous / Gratuit / Payant pendant puis après
  le flux ; télécharger un Bunnycup puis un Archive ; relancer le même → « déjà dans la collection ».


## Choix tranchés après relecture (à vérifier par l'utilisateur)
- `pattern_origin` : une ligne par sha256 (clé primaire). La première provenance connue est gardée (`INSERT OR IGNORE`).
  Si le fichier téléchargé est déjà en collection : pas de copie, toast « déjà dans la collection ».
- Copie modifiée d'un motif sans provenance (import manuel) : ligne avec `parent_sha256` seul, les autres champs à NULL.
  Copie de copie : `parent_sha256` = parent immédiat (chaîne, sans remonter à la racine).
- Étape 1 : une carte enrichie qui sort du filtre disparaît de la grille (mise à jour sur place, défilement gardé). La
  fiche ouverte dans le panneau de droite reste affichée.
- `can_download` reste synchrone et sans réseau (données déjà connues du résultat et du site). `adapter.resolve` (réseau)
  ne tourne qu'au clic, dans `ctx.runner`.
- `explore_click_action` : réglé dans Paramètres › Explorer (`ui/widgets/settings/search.py`). Il s'applique au « + »,
  à « Ajouter à la collection » du menu et aux bookmarks.
- « Gratuit avec compte » (`login`) : la page s'ouvre ; un fichier importé ensuite à la main n'a pas de provenance
  (hors périmètre).
- Étape 5 (panier) : les identifiants de variante Shopify / produit Woo ne sont pas dans `Result`. L'étape sera
  cadrée à nouveau quand on y arrivera.
