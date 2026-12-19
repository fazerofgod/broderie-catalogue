# Design — Sources gratuites de dessins vectorisés automatiquement dans la collection

> À l'exécution, ce document est d'abord copié tel quel dans
> `docs/superpowers/specs/2026-12-19-sources-dessins-design.md`. Il est commité seul, par son chemin.

## Context
- **Le besoin.** L'utilisateur veut trouver, depuis l'Explorer, des dessins gratuits (icônes, cliparts, gravures de musée). Ils doivent arriver dans la collection **directement sous forme de motif brodable** (.exp + .inf), avec une licence et une origine traçables.
- **Ce qui existe.** L'Explorer (`core/explore.py`) cherche déjà sur des sites de *motifs*. Iconify y est branché, mais ses résultats (`kind="image"`) ne peuvent pas s'ajouter : `can_download()` les refuse.
- **Ce que le handover dit.** Rien encore sur cette fonctionnalité : elle est nouvelle.

### Décisions de l'utilisateur (brainstorming du 2026-12-19)
1. **Destination : vectorisation automatique.** Un dessin ajouté est vectorisé avec les réglages par défaut, puis rangé en .exp + .inf dans la collection.
2. **Ce qui ne se vectorise pas est retiré des résultats.**
3. **Règle du filtre :**
   - les vecteurs (SVG, et EPS si un convertisseur est présent) sont toujours gardés ;
   - une image raster n'est gardée que si sa vignette ressemble à un dessin au trait (fond uni, peu de couleurs) ;
   - pour les musées, on pré-filtre aussi par catégorie (gravures, dessins, ornements, motifs).
4. **Approche A : étendre l'Explorer existant.** Pas de sous-système `BaseSourceConnector` séparé.

## Goals / non-goals / anti-goals
**Objectifs :**
- Sources actives par défaut :
  - Iconify (déjà là), Wikimedia Commons, Openclipart → onglet « Dessins » ;
  - Met → onglet « Références » ;
  - Smithsonian → onglet « Références », visible mais désactivé sans clé.
- Sources à clé, désactivées par défaut : Pixabay, Freepik, The Noun Project, Vecteezy.
- « Importer des dessins… » : des fichiers locaux (SVG Repo, unDraw, Storyset, ManyPixels téléchargés à la main) passent par le même traitement.
- Le traitement complet : téléchargement → contrôle → vectorisation → .exp + .inf → indexation, tags, origine.

**Hors champ :**
- les packs locaux à manifest + SHA-256 (la notion n'existe pas dans le dépôt) ;
- tout scraping de SVG Repo, unDraw et des autres ;
- la nettoyage ou la simplification SVG avancée (la vectorisation repart de toute façon d'une image).

**À éviter absolument :**
- un appel réseau ou une conversion dans le fil de l'interface ;
- un fichier partiel dans la collection ;
- un dessin dont la licence est perdue ;
- des résultats de motifs existants dégradés ou ralentis ;
- une nouvelle dépendance native (cible macOS 11 x86_64).

## Constat technique (vérifié le 2026-12-19)

### Réponses réelles des services
Interrogés avec le mot « rose » et un User-Agent `BroderieCatalogue/0.9`.

**Iconify**
- `api.iconify.design/search?query=&limit=` et `/{prefix}/{name}.svg` : OK.
- La licence se lit dans `collections[prefix].license`.

**Wikimedia Commons** : une seule requête suffit.
- `w/api.php?action=query&generator=search&gsrsearch=<q> filemime:image/svg+xml&gsrnamespace=6&gsrlimit=N&prop=imageinfo&iiprop=url|mime|size|extmetadata&iiextmetadatafilter=LicenseShortName|Artist&iiurlwidth=256&format=json&formatversion=2`
- Ce qu'on en tire : `url`, `thumburl`, `width`/`height`, `descriptionurl`, `extmetadata.LicenseShortName`, `extmetadata.Artist` (du HTML à nettoyer).
- **Piège :** l'erreur `{"error":{"code":"cirrussearch-too-busy-error"}}` arrive avec un **HTTP 200**. Il faut la lire dans le JSON et réessayer une fois.

**Openclipart**
- **L'API JSON est morte** : `/search/json/` répond 302 vers `/`.
- La page HTML `openclipart.org/search/?query=` fournit des liens `/detail/{id}/{slug}` et `/download/{id}` (le SVG).
- Lecture par regex, comme Bunnycup et Alice. Si ça casse : erreur de source, la recherche continue sur les autres. Licence CC0.

**Met**
- **`/v1/search` est retiré depuis le 2026-10-01** → `/public/collection/v1.1/search?q=&hasImages=true&limit=&offset=`.
- Les filtres `isPublicDomain` et `classification` y sont **ignorés** (total identique, objets non publics renvoyés).
- Il faut donc lire chaque fiche `/v1/objects/{id}`, avec au plus **24 fiches par recherche**, et ne garder que si :
  - `isPublicDomain` est vrai ;
  - `primaryImageSmall` n'est pas vide ;
  - `classification` ou `objectName` correspond à : Prints, Drawings, Ornament, Textiles-Embroidered, Patterns, Books (gravures).

**Smithsonian**
- `api.si.edu/openaccess/api/v1.0/search?q=&api_key=&rows=` répond 200.
- `DEMO_KEY` fonctionne mais est très limitée : on ne l'utilise pas par défaut.
- Sans clé : source grisée, avec le message « Clé api.data.gov requise ».

**Sources à clé (non vérifiables sans clé)** : codées d'après la documentation officielle relue à l'exécution, testées avec des réponses simulées, et marquées « non vérifié en réel » dans le registre. Points à confirmer pendant l'implémentation :
- **Pixabay :** `pixabay.com/api/?key=&q=&image_type=vector|illustration` ; aperçus raster (`vectorURL` réservé à un accès approuvé).
- **Freepik :** `api.freepik.com/v1/resources`, en-tête `x-freepik-api-key`.
- **Noun Project :** API v2, OAuth1 avec clé + secret.
- **Vecteezy :** API partenaire.

### Code réutilisé
- **Recherche et téléchargement (`core/explore.py`) :**
  - `Result` sert de « SourceAsset » ;
  - `search()` est déjà parallèle, avec `SourceEvent`, annulation et `limit` par site ;
  - `_get_json`, `_get` (plafond d'octets, SSRF, rythme par hôte, curl_cffi) ;
  - `fetch()` (cache disque atomique, sans fichier partiel), `_write_atomic`, `thumbnail()` (cache LRU) ;
  - `auto_tags()`, `normalize_sites()` / `KEY_SITES`.
- **Côté interface (`ui/explore_actions.py`) :** `ExploreActions.add_to_collection` → `ctx.runner.submit` (fil de travail), puis `_index_then_tag` (indexation, puis tags par `MotifRepo.ids_for_paths`).
- **Vectorisation :** `core/atelier/digitize/assemble.digitize(img, DigitizeParams())`, `ui/atelier/import_dialog.rasterize_svg` (QtSvg, utilisable hors du fil de l'interface avec QImage), `load_image`.
- **Écriture :**
  - `core/atelier/io.export` (EXP par `core.bernina_export.build_exp`, écriture atomique) ;
  - `core.bernina_export.build_inf(threads)` pour le .inf ;
  - `core.exporter.unique_name` pour ne jamais écraser.
- **Vignettes :** `ui/explore_search.py` `_start_thumbs.one()` est le point d'accroche du filtre « dessin au trait » (l'image y est déjà téléchargée hors du fil de l'interface).
- **Fiche motif :** `ui/widgets/properties.py`. **Migrations :** `data/migrations/NNN.sql` (prochaine : `016.sql`).

## Design

### 1. Registre central des sources — nouveau module `core/explore_art.py`
- **`ART_SOURCES`** : dictionnaire `id → {name, tab: "art"|"ref", urls: {...}, needs_key: bool, verified: "2026-12-19"|None, parse}`. C'est le seul endroit où se trouvent les adresses (règle 0).
- **Ajout aux sources existantes :**
  - `commons`, `openclipart`, `met`, `smithsonian`, `pixabay`, `freepik`, `nounproject`, `vecteezy` sont ajoutés à `SOURCES` et `_BUILTIN_NAMES` (via le registre) ;
  - `_search_source` délègue à `explore_art.search(src, …)` pour ces identifiants ;
  - `iconify` reste où il est, mais passe dans l'onglet « Dessins ».
- **Licences** : `license_type(text) -> "cc0"|"public_domain"|"attribution"|"restricted"|"unknown"`.
  - Le libellé lisible va dans `Result.license`, et l'auteur dans `Result.info` ou `description`.
  - **Décision de l'utilisateur : tout garder, licence affichée.** Seul « tous droits réservés » (`restricted`) est exclu.
  - NC et ND restent, avec leur libellé exact (« CC BY-NC-ND 4.0 ») sur la carte (à la place du prix, sans objet pour un dessin) et dans la fiche.
  - `unknown` reste, avec le libellé « Licence à vérifier ».
- **Clés API** : réglage local `explore_api_keys` (base de réglages dans Application Support, hors dépôt), saisi dans Réglages › Recherche, champ masqué.
  - Une source à clé sans clé est désactivée et grisée dans le menu Sites.
  - **Mon choix :** le réglage local plutôt que le trousseau, car l'utilisateur a accepté « config locale », et cela n'ajoute aucune dépendance.
- **Robustesse :**
  - timeout court (5 s, existant) et **une** nouvelle tentative sur 429/503/« too busy », en respectant `Retry-After` si celui-ci fait ≤ 5 s ;
  - **coupe-circuit léger** : après 3 échecs de suite, la source est ignorée 10 minutes (compteur en mémoire), et l'événement de source affiche « momentanément indisponible ».

### 2. Onglets
- Dans la ligne de titre de l'Explorer, un sélecteur « Motifs | Dessins | Références », dans le même style que `price_seg` (`ui/main_window.py`).
- Par défaut : « Motifs », pour que les recherches de motifs ne soient ni ralenties ni changées.
- Seules les sources de l'onglet actif sont interrogées. Les musées, coûteux (N+1 requêtes), ne le sont donc que dans « Références ».
- Le filtre Tous/Gratuit/Payant n'est visible que sur « Motifs ».
- Le choix est mémorisé (réglage `explore_tab`).

### 3. Filtre « vectorisable » dans les résultats
- **Avant l'affichage, côté core, à la lecture :**
  - format connu SVG → gardé ;
  - EPS → gardé seulement si `gs` est détecté (voir §5) ;
  - musées → pré-filtre par catégorie.
- **Après la vignette :** `explore_art.is_line_art(png_bytes) -> bool` pour les rasters (Pillow + numpy, déjà présents).
  - On réduit l'image à 128 px, on regarde la couleur dominante du bord (fond), puis on quantifie.
  - L'image est gardée si le fond couvre au moins 35 % et si 8 couleurs ou moins couvrent au moins 90 % des pixels.
  - Seuils en constantes, à régler sur les données réelles.
- Dans `_start_thumbs.one()`, pour un résultat `kind="image"` non SVG, si le test échoue, un événement retire la carte de la grille (retrait progressif, comme l'utilisateur l'a accepté).
- Le compteur de résultats affiché en tient compte.

### 4. Ajout à la collection — nouveau module `core/art_import.py` (sans Qt, sauf la rastérisation SVG injectée)
`import_art(result_or_path, folder, *, cancel, progress) -> ImportedArt(exp_path, inf_path, original, sha256, width, height, license…)`

1. **Téléchargement :** `explore.fetch(result)` (cache par clé déjà atomique), plafond `MAX_SVG_BYTES` / 15 Mo en raster. La clé de déduplication est le **SHA-256 du contenu** : si une origine porte déjà ce hash, on signale « déjà dans la collection » et on ne refait rien.
2. **Contrôle :**
   - octets magiques (PNG, JPEG, WebP, GIF, `%!PS-Adobe` pour EPS ; SVG = XML dont la racine est `svg`) ;
   - pour un SVG, analyse par `xml.etree` après **refus de tout `<!DOCTYPE`/`<!ENTITY`**, donc sans XXE ni bombe d'entités. On retire `<script>`, `<foreignObject>`, les attributs `on*`, et les `href` externes non `data:`.
   - Les `<text>` signalés passent dans l'avertissement d'import. `viewBox` est normalisé (créé à partir de `width`/`height` s'il manque).
   - Un fichier invalide donne une `ExploreError` avec un message clair. Rien n'est écrit dans la collection.
3. **Rastérisation :** SVG → `rasterize_svg` (1000 px). EPS → `gs -dSAFER -dBATCH -dNOPAUSE -sDEVICE=pngalpha -r300` dans un dossier temporaire. Raster → Pillow.
4. **Vectorisation :** `digitize(img, DigitizeParams(width_mm=min(100, cerceau par défaut)))`. Échec ou zéro point → erreur « Ce dessin ne donne aucun point », rien n'est écrit.
5. **Écriture :**
   - `.exp` par `build_exp`, `.inf` par `build_inf` (couleurs de la palette produite), tous deux en atomique ;
   - le nom est `unique_name` à partir du titre nettoyé, dans `download_dir(ctx)` (comme les motifs de l'Explorer).
   - L'**original** est gardé dans `paths…/explore/art/<sha256>.<ext>`, hors des dossiers sources pour ne pas encombrer la collection.
6. **Côté interface :**
   - `ExploreActions.add_to_collection` passe par `import_art` quand `result.kind == "image"`, et `can_download()` accepte désormais les images des sources du registre.
   - On réutilise `_index_then_tag` (tags = `auto_tags` + « vectorisé auto »), puis on écrit l'origine.
   - Progression par élément via `progress`, et annulation par `tc.cancel`.

### 5. EPS et outils externes
- `core/art_import.find_tool("gs"|"inkscape")` cherche dans `shutil.which`, puis `/opt/homebrew/bin` et `/usr/local/bin`. Une app lancée depuis le Finder a un PATH minimal.
- Sans `gs` : les résultats EPS sont filtrés (décision 2), et l'import manuel d'un EPS affiche « Installez Ghostscript (brew install ghostscript) pour importer des EPS ».
- **Mon choix :** Ghostscript seul. Inkscape n'apporte rien de plus ici.

### 6. Origine en base — `data/migrations/016.sql`
```
CREATE TABLE pattern_origin (
  pattern_id INTEGER PRIMARY KEY REFERENCES pattern(id) ON DELETE CASCADE,
  source TEXT NOT NULL, item_key TEXT, page_url TEXT, download_url TEXT,
  license TEXT, license_type TEXT, author TEXT, content_sha256 TEXT NOT NULL,
  width INTEGER, height INTEGER, original_path TEXT,
  status TEXT NOT NULL,            -- 'vectorized'
  imported_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')));
CREATE INDEX idx_pattern_origin_sha ON pattern_origin(content_sha256);
```
- Petit dépôt `core/repos/origins.py` (`record`, `by_sha`, `for_pattern`), écrit dans une transaction après l'indexation.
- La fiche motif (`ui/widgets/properties.py`) affiche une ligne : « Source : Wikimedia Commons · CC BY-SA 3.0 · Auteur », avec un lien vers la page.
- Le menu clic droit propose « Revectoriser dans l'Atelier » si l'original existe (il ouvre `ImportDialog` sur l'original).

### 7. Import manuel
- Une entrée « Importer des dessins… » (menu Fichier et bouton de l'onglet Dessins) ouvre un sélecteur de fichiers (SVG, PNG, JPG, WebP, EPS).
- Chaque fichier passe par `import_art`, avec source `manual` et licence `unknown` (« Licence à vérifier »).
- La politique de licence de SVG Repo, unDraw, Storyset et ManyPixels est résumée dans `docs/sources-dessins.md`.

### 8. Interface FR/EN
- Chaque nouveau texte passe par `tr()`, avec sa traduction EN dans `core/locales/en_*.py`.
- Pas de `tr()` au niveau du module, pas de couleur codée en dur, sobre et sans ombres.

## Flux
```
Recherche (onglet Dessins/Références)
  └─ explore.search → explore_art.<source> (fil de travail, parallèle, retry 1×, coupe-circuit)
       └─ Result(kind="image", license, formats) ─ filtre format/catégorie/licence ─┐
Grille ← vignette (cache LRU) ─ is_line_art ? sinon carte retirée ◄─────────────────┘
« Ajouter à la collection » / « Importer des dessins… »
  └─ runner (fil de travail) → art_import.import_art
       fetch (cache, SHA-256, déjà importé ?) → contrôle (octets magiques, SVG sûr)
       → rastérisation (QtSvg | gs | Pillow) → digitize → .exp + .inf atomiques
       → indexation → tags → pattern_origin → grille rafraîchie
```

## Choix de l'orchestrateur (après la relecture « builder check »)
- **Plafond :**
  - plus de 50 000 points, ou une taille vectorisée qui dépasse le cerceau par défaut une fois mise à `width_mm` → refus avec un message, rien n'est écrit (même logique que la décision 2) ;
  - réglages de vectorisation par défaut, avec `min_area_mm2` inchangé.
- **SVG sans couleur ou transparents :**
  - Iconify est demandé avec `?color=%23000000` ;
  - à la rastérisation, `currentColor` devient du noir et l'image est posée sur fond blanc (`ignore_background` retire ensuite le blanc).
- **Filtre des vignettes :** tous les résultats raster sont mis dans la file d'analyse (visibles d'abord), puis retirés au fil de l'analyse. Le compteur bouge, ce que l'utilisateur a accepté.
- **`can_download` :** il accepte les images des sources du registre ; les images passent par `import_art`, les motifs gardent leur chemin actuel. Un lot mêlant les deux est permis (chaque élément suit son chemin).
- **Suppression d'un motif :** l'origine part en cascade, donc le même contenu peut être importé de nouveau. L'original reste dans le cache de l'Explorer (même durée de vie que les autres fichiers du cache).

## Ce qui reste au développeur
Seuils exacts de `is_line_art` · forme du libellé d'origine dans la fiche · liste exacte des catégories des musées · emplacement du bouton « Importer des dessins… » dans l'onglet.

## Lots d'exécution (pipeline scout → coder → reviewer QA, un lot = tests + CHANGELOG)
1. **Spec** copiée dans `docs/superpowers/specs/`, commitée seule.
2. **Traitement :**
   - `core/art_import.py` (contrôle, SVG sûr, rastérisation, digitize, .exp + .inf, dédoublonnage SHA) ;
   - migration 016 et `core/repos/origins.py` ;
   - Iconify ajoutable ; branchement dans `ExploreActions` ; ligne d'origine dans la fiche.
3. **Commons + Openclipart :** registre `core/explore_art.py`, licences, retry et coupe-circuit, onglets Motifs/Dessins/Références.
4. **Met + Smithsonian :** pré-filtre par catégorie, `is_line_art` branché sur les vignettes, clé Smithsonian dans Réglages › Recherche.
5. **Sources à clé** (Pixabay, Freepik, Noun Project, Vecteezy), désactivées sans clé ; EPS via `gs`.
6. **« Importer des dessins… »**, `docs/sources-dessins.md`, « Revectoriser dans l'Atelier ».
7. **Fin :** suite complète, entrée en tête de l'historique du handover.

## Vérification
- **Tests unitaires** (fixtures JSON/HTML enregistrées dans `tests/fixtures/` à partir des réponses réelles ci-dessus, HTTP simulé comme dans `tests/test_explore.py`) :
  - succès par source ;
  - 429/503 → une nouvelle tentative puis erreur de source ;
  - « too busy » de Commons en HTTP 200 ;
  - timeout ;
  - coupe-circuit après 3 échecs ;
  - Met : fiche non publique ou sans image exclue ;
  - licence `restricted` exclue, `attribution` gardée avec l'auteur, CC BY-NC-ND gardée avec son libellé exact ;
  - plafond de points dépassé → refus sans écriture ;
  - SVG en `currentColor` → des points ;
  - clé manquante → source désactivée, sans requête ;
  - SVG malformé, SVG avec DOCTYPE/ENTITY, `<script>`, `onload`, `href` externe ;
  - octets magiques incohérents ;
  - EPS sans `gs` ;
  - `is_line_art` sur 2 images de référence (trait vs photo) ;
  - `import_art` de bout en bout (SVG → .exp + .inf lisibles par `read_design`, origine écrite, second import = « déjà dans la collection ») ;
  - annulation.
- **Commandes :** `.venv/bin/python -m pytest tests/test_explore*.py tests/test_art_import.py -q`, puis la suite complète, plus `tests/test_changelog.py` et `test_i18n_coverage`.
- **Réel (une fois, à la main) :** `./run.sh` → Explorer › Dessins › « rose ».
  - Il faut voir des cartes Commons, Iconify et Openclipart, et des cartes Met retirées au fil de l'analyse dans Références.
  - Ajouter un SVG doit faire apparaître le motif dans la collection, avec la ligne de licence.
- **Non-régression macOS 11 x86_64 :** aucune dépendance native ajoutée. La suite tourne sous `arch -x86_64` dans l'environnement Intel (`/tmp/bc_intel_venv`, recréation : voir le handover du 2026-12-19).

## Préalable (décision de l'utilisateur : commiter puis brancher)
0. Lancer la suite complète, puis commiter sur `main` le dépôt sur l'Atelier ouvert. Fichiers : `ui/atelier/page.py`, `ui/main_window.py`, `tests/test_ui_atelier_entry_points.py`, `CHANGELOG.md`, `handover_BroderieCatalogue.md`. Message : « Atelier : dépôt de motifs sur la page ouverte ». La validation à la souris reste à faire par l'utilisateur.
1. Créer la branche `feat/sources-dessins`. Tous les lots y sont faits. Pas de push sans demande.
