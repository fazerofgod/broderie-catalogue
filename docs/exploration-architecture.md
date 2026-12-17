# Explorer : architecture d'homogénéisation, méthodes, liens et fiches

L'Explorer interroge des sites de motifs : des sites intégrés, plus des sites ajoutés à la main (Réglages › Exploration ou engrenage du header). Il ramène tous les résultats à un même modèle et les affiche dans la grille.

Tout le cœur est sans Qt, dans `core/`. L'interface ne fait que lancer les traitements en tâche de fond, via `ctx.runner.submit`.

## 1. Modèle commun : `core/explore.Result`

| Champ demandé | Champ `Result` | Remarque |
|---|---|---|
| image | `thumb_url`, `images` | URL https absolues |
| nom | `title` | |
| prix | `price` | texte affiché (« 4,99 € »), « 0 » = gratuit, « » = inconnu |
| source | `source` | id du site ; le nom affiché vient de la liste des sites |
| formats | `formats` | extensions en minuscules (`pes`, `dst`…) |
| dimensions | `dims` | « LxH » en **mm** ; l'UI affiche « 10 × 15 cm · 100 × 150 mm » |
| descriptif | `description` | texte court |
| lien | `page_url`, `download_url` | `download_url` n'est rempli que pour un site gratuit |

`result_to_dict` / `result_from_dict` sérialisent un résultat. Ils servent aux bookmarks.

## 2. Sites et type gratuit / payant

Chaque site est enregistré sous la clé **globale** `explore_sites` (settings.json) :

```json
{"id": "custom:ab12…", "name": "…", "url": "https://…?q={q}", "enabled": true, "type": "free|paid", "method_id": "m:…"}
```

- Les sites intégrés sont toujours `free`. Les anciens sites perso, enregistrés sans type, valent `free`.
- Le type est obligatoire à l'ajout. Il pilote quatre choses :
  - le téléchargement direct (`can_download` / `fetch` acceptent un site perso gratuit dont le fichier est sur le même hôte) ;
  - le filtre Tous / Gratuit / Payant ;
  - le badge prix ;
  - `merge()` de la fiche.
- Les anciennes clés propres à la bibliothèque sont migrées une seule fois : `explore_sites`, `explore_favorites`, `explore_download_dir`, avec le marqueur `_migrated_explore` (`core/settings.py`, `ui/context.py`).

## 3. Chaîne d'extraction (`core/explore.py::_search_custom`)

Au premier résultat (≥ 1, ou ≥ 3 pour une règle devinée `cards` / `embedded`, qui doit aussi avoir de vraies vignettes) :

1. **Méthode associée au site** : `explore_extract.apply(rule, …)`. Une règle d'API (`shopify`, `woo`, `wp`) n'a pas besoin de la page : elle n'est pas lue. Si l'API échoue, la chaîne continue.
2. **API de plateforme** (règles `shopify`, `woo`, `wp`, détectées dans le HTML) : Shopify `/search/suggest.json` (10 produits au plus, image, prix, devise lue dans `Shopify.currency`), WooCommerce `/wp-json/wc/store/v1/products`, WordPress `/wp-json/wp/v2/posts?_embed` (image mise en avant `medium_large`) en dernier recours avant le générique.
3. **JSON-LD** (`jsonld`) puis **JSON embarqué** (`embedded`, `parse_embedded_json`) : `__NEXT_DATA__`, `<script type="application/json">`, `window.__X__ = {…}` ; le plus grand tableau d'objets {titre, url, image} du même hôte (une simple `slug` est ignorée : pas d'URL devinée).
4. **Cartes HTML devinées** (`detect` → `cards`, ≥ 3 résultats). Les conteneurs nus (`div`), de menu / bandeau / panneau latéral et les images d'attente (`loading.gif`, `*-placeholder.webp`) sont écartés ; `name="https://…jpg"` est lu comme image différée.
5. **Rendu JavaScript** si rien n'a été lu en statique (`browser_fetch(url, cancel, render=True)`, voir plus bas), puis les étapes 2 à 4 sur la page rendue. Un site dont l'adresse a son `{q}` dans le **fragment** (`…#/?pgsearch={q}`) ou marqué `render` saute la lecture statique : le serveur ne voit jamais le fragment. Pour une adresse à fragment, aucun titre ne contenant un mot de la requête signifie que la page n'a pas tenu compte de la requête : résultat vide (et pas de lecture générique).
6. **Lecture générique** (`parse_generic`, liens + images du même hôte).
7. **Lien navigateur** : plus de carte dans la grille. `search()` émet un `SourceEvent` avec `link_url` (page de recherche) ; l'interface l'affiche en pastille « ouvrir dans le navigateur ».

**Apprentissage (sans écrire les réglages depuis un fil)** : quand une règle devinée donne ≥ 3 résultats, ou que le rendu a été nécessaire, `_search_custom` la dépose via `explore._learn` (dictionnaire protégé par un verrou). Le fil de l'interface la prend dans `explore.flag_browser_sites(sites)` (appelé en fin de recherche, avec `via_browser`) : le site reçoit `method_id` (seulement s'il n'en avait pas, ou si sa méthode est devenue muette) et `render: true`, la méthode est mise en attente, et `explore.save_sites(settings, sites)` l'enregistre dans `explore_methods` avec les sites. Les fils ne touchent jamais aux réglages.

**Vignettes** : `explore_extract.medium` ramène les images Shopify à 400 px (`&width=400` ou `_400x`) ; en `srcset` à descripteurs `w`, on prend la plus petite image d'au moins 400 px (`THUMB_W`). La galerie (`images`) garde l'URL pleine taille quand l'API la donne.

**Rendu (`ui/web_fetch.py`, `fetch_html(url, timeout, cancel, render=True)`)** : après `loadFinished`, un sondage toutes les 500 ms fait défiler la page (chargement différé) et compte `a[href] img` ; la page est prête quand ce nombre est non nul et stable depuis 3 s (`STABLE_S`), ou 15 s après le chargement (`RENDER_MAX_S`) ; le HTML rendu est `document.documentElement.outerHTML`. Même file d'attente (une page à la fois), même politesse par hôte, même fenêtre de vérification si un défi apparaît. Le rendu n'ajoute pas l'hôte à `_BROWSER_HOSTS`.

Les sites intégrés gardent leur adaptateur dédié (`parse_bunnycup`, `parse_kara`…).

### Anti-robot
- **Chaîne de lecture en 3 niveaux** : (1) **curl_cffi** (`_new_session()` : `Session(impersonate="safari", trust_env=False)`, empreinte TLS/HTTP2 de Safari) ; repli sur `requests` si l'import échoue. (2) Sur `Blocked`, le **navigateur intégré** (ci-dessous). (3) Le défi interactif, résolu **par l'utilisateur** dans une fenêtre visible.
- Avec curl_cffi, on n'envoie pas `BROWSER_HEADERS` (un User-Agent différent de l'empreinte TLS serait pire) : seuls `Accept-Language` et les extras (`Referer`) passent (`explore._headers`). Avec le repli `requests`, `BROWSER_HEADERS` complets. Une session par fil (curl_cffi n'est pas partagé). Les réponses curl_cffi ne sont pas des gestionnaires de contexte : `contextlib.closing`. Les erreurs réseau des deux bibliothèques sont regroupées dans `NET_ERRORS` / `NET_TIMEOUT` / `NET_CONN`.
- `TIMEOUT` = 5 s (connexion + lecture) pour une page ; `DOWNLOAD_TIMEOUT` = 30 s pour les gros fichiers (curl_cffi borne la durée totale). Le repli navigateur n'est PAS borné par 5 s. Les contrôles SSRF, la taille maximale et le délai entre requêtes sont inchangés.
- Un défi (HTTP 403/429/503, en-tête `cf-mitigated`, `cf-ray` sur une erreur, ou captcha / `challenge-platform` dans la page) lève `explore.Blocked`, sous-classe d'`ExploreError`. Même critères que `explore_links.classify`.
- **Repli navigateur intégré** : sur `Blocked`, une PAGE HTML est relue une fois par un vrai Chromium (QtWebEngine, `ui/web_fetch.py`), branché via le hook `explore.browser_fetch(url, cancel=None, render=False) -> html` (posé par `main.py` ; sans hook, comportement inchangé). Passage par `explore._get_html` : recherche d'un site perso, pages des sources intégrées, `probe`, fiche (`fetch_detail`). Le profil est nommé et persistant (`<cache>/webengine/`), avec le User-Agent du moteur : un défi résolu est retenu entre deux lancements.
- Le défi interactif (Turnstile, captcha) est résolu **par l'utilisateur** : si la page reste un défi après ~8 s, une fenêtre « Vérification du site : {hôte} » s'affiche et se ferme seule dès que la page est lisible ; l'annuler ou dépasser le délai relève `Blocked` (lien navigateur). Aucune résolution automatique, aucun service tiers, aucune usurpation d'empreinte.
- Garde-fous du navigateur : https + `_public_host` avant le chargement, navigations et sous-requêtes vers un hôte non public bloquées (intercepteur), une page à la fois, annulation respectée. `QtWebEngine` exige `AA_ShareOpenGLContexts` avant la `QApplication` (`main.py`).
- Un hôte qui a exigé le navigateur est mémorisé en mémoire (`explore._BROWSER_HOSTS`) et dans le site (`"via_browser": true`, ajouté seulement s'il est vrai ; export / import tolérants) : les requêtes suivantes passent directement par le navigateur. Politesse : 1 s minimum par hôte entre deux requêtes vers un site perso ou lu via le navigateur (`CUSTOM_DELAY`), 5 s pour Kreations by Kara (`CRAWL_DELAY`) ; `_throttle` réserve un créneau puis dort hors verrou (fils parallèles) ; le préchargement des fiches via le navigateur est plafonné à 12 résultats (`MAX_BROWSER_DETAILS`), le reste se charge au clic.
- Hors périmètre : les vignettes et zip passent par la même session (curl_cffi ou `requests`) (un CDN protégé n'affiche pas ses images) ; l'API Woo JSON n'a pas de repli navigateur.
- Packaging : PyInstaller embarque `QtWebEngineProcess` via le hook PySide6 (aucune exclusion dans `packaging/build_app.sh`) ; à vérifier sur un vrai build (taille du `.app` en hausse, signature du helper).
- En recherche normale, un site personnalisé bloqué donne un événement `link_url`, pas une erreur.

### Recherche en flux (`explore.search`)
- Un futur par site actif (intégré `_search_source` ou perso `_search_custom`), `ThreadPoolExecutor` de 6 fils au plus, une session par futur.
- `on_source(SourceEvent)` est appelé **depuis un fil de travail** à chaque arrivée. `SourceEvent(site_id, results, error, link_url, via_browser, pending)` : `pending=True` signale le passage au navigateur (émis par `_get_html` avant `browser_fetch`, via un rappel local au fil) ; l'événement final suivant porte `results` (dédoublonnés, au plus `limit` PAR SITE), ou `error`, ou `link_url` (site sans résultat lisible, bloqué ou navigateur annulé).
- Retour : `(results, errors)` — résultats ajoutés dans l'ordre d'arrivée, sans entrelacement ; avec `with_links=True` : `(results, errors, links)` (événements finaux ayant un `link_url`).
- Annulation : l'événement `cancel` est testé avant chaque site et toutes les 0,1 s pendant l'attente ; on n'attend pas les futurs en cours (`shutdown(wait=False, cancel_futures=True)`), les résultats déjà arrivés sont rendus.

### Titres et formats
- `explore.clean_title` garde le premier segment utile d'un titre (séparateurs ` | `, ` – `, ` — `, ` :: `, et ` - ` si un mot parasite est présent). Elle retire les mots parasites FR/EN (Free, Gratuit, Embroidery, Machine, Digital, Download, extensions isolées PES/DST…), les codes produit (`#123`, `ABC-1234`, `Item 55`), les dimensions (`4x4`, `5x7"`, `100 x 150 mm`), `3 sizes`, les prix, les emojis, les parenthèses parasites, et passe les titres tout en capitales en casse de titre. Elle coupe à 60 caractères sur une limite de mot. Si le titre devient vide, l'original (espaces normalisés) est gardé. Elle s'applique à la création des résultats (adaptateurs intégrés, `parse_generic`, `explore_extract._result`) et à `explore_detail.merge`, pas au titre du lien navigateur.
- **Image de repli** : `explore_extract._card_image` cherche dans la carte `data-src` / `data-lazy-src` / `data-original` / `srcset` (la plus grande), `<source srcset>`, `<noscript><img>` puis `background-image` en ligne ; le JSON-LD accepte `image` en chaîne, liste ou objet (`url` / `contentUrl`, y compris porté par le `ListItem`). À l'ouverture de la fiche, `explore_detail._parse` ajoute `og:image`, `twitter:image` puis la première image « product » de la page, et `merge` renseigne `thumb_url` si le résultat n'en avait pas. Les URL restent https absolues.
- **Test d'ajout, premier résultat** : `explore_detail.first_result_report` lit la fiche du premier résultat (dans la même tâche que `probe`) et la fenêtre l'affiche (titre, image oui/non, prix, formats, dimensions, descriptif, catégorie / mots-clés). Un échec n'empêche pas l'enregistrement. La fenêtre a deux onglets : « Ajouter » et « Sites ajoutés » (`ExploreSites(custom_only=True)`, réutilisé de Réglages ; Modifier charge le site dans le formulaire et relance le test).
- Pour les adaptateurs intégrés, `info` (ZIP, SVG…) est copié dans `formats` quand c'est un format connu.

### Langage de règles (déclaratif, jamais de code)
```json
{"kind": "jsonld"}
{"kind": "woo"}                                   // API Store WooCommerce /wp-json/wc/store/v1/products
{"kind": "shopify"}                               // /search/suggest.json
{"kind": "wp"}                                    // /wp-json/wp/v2/posts?search=…&_embed
{"kind": "embedded"}                              // JSON embarqué (Next.js, window.__X__, application/json)
{"kind": "cards", "container": "li.product", "link": "a", "img": "img",
 "title": "h2.woocommerce-loop-product__title", "price": "span.price"}
```

- Un sélecteur est un seul composé `tag(.classe)*`, validé par `^[a-z0-9]+(\.[\w-]+)*$`. La recherche se fait parmi les descendants.
- Seule `explore.valid_rule` fait foi. Elle est utilisée à l'import et à l'extraction.
- Le parseur HTML est `html.parser` de la stdlib (`explore_extract.parse_tree`). Il n'y a aucune dépendance externe.

### Détection (`explore_extract.detect`)
Les règles candidates sont essayées dans cet ordre (`first_match` garde la première qui donne des résultats ; une API en échec est sautée) :
1. `shopify`, si la page porte `cdn.shopify.com/s/files` ou `/cdn/shop/` ;
2. `woo`, si la page porte les marqueurs `wp-json` et `woocommerce` ;
3. `jsonld`, si au moins un produit est lu ;
4. `embedded`, si le JSON embarqué donne au moins 3 éléments ;
5. `cards` :
   - on groupe les éléments frères de même signature (`tag` + 2 premières classes) ;
   - on garde les groupes d'au moins 3 éléments qui contiennent chacun un lien sur le même hôte et une image ;
   - score = effectif × couverture des champs ;
   - les sélecteurs (lien, image, titre, prix) sont dérivés du groupe gagnant ;
6. `wp`, si la page porte `wp-json`.

Limite connue : la grammaire de règles n'exprime pas « tel conteneur DANS tel parent » ; une application Angular dont les cartes sont des `div.ng-scope` (annthegran.com, embroiderydesigns.com) ne peut pas être isolée.

Les valeurs sont normalisées par `norm_price`, `norm_dims` (mm, cm, pouces, virgule, x ou ×) et `norm_formats`.

### Fingerprint et réutilisation
- `fingerprint(rule) = sha1(json.dumps(rule, sort_keys=True))[:12]`.
- `method_id = "m:" + fingerprint`, stocké dans la clé globale `explore_methods` : `{method_id: {fingerprint, rule, created_at}}`.
- `match_or_create(methods, rule)` réutilise une méthode existante quand la structure est identique : deux boutiques WooCommerce partagent ainsi la même méthode. Sinon, il en crée une.
- Le site garde son `method_id`. La popin d'ajout indique « Méthode existante réutilisée » ou « nouvelle ».

### Test pendant l'ajout (`ui/explore_site_dialog.py`)
`probe(url, requête, host=…)` suit la même logique (adresse à fragment : directement le rendu ; page statique sans règle : un rendu en repli ; `render=True` dans le résultat, que la popin enregistre dans le site). Elle utilise une session unique : GET de la page d'accueil de l'hôte (cookies ; son échec est ignoré), puis de la recherche avec `Referer`. Elle télécharge la page de recherche, détecte la structure, extrait les résultats et calcule la couverture de chaque champ. Ensuite, `explore_links.verify()` contrôle les 8 premiers liens.

Le bouton « Enregistrer » reste inactif tant qu'il manque l'un de ces éléments :
- un nom ;
- une URL https qui contient `{q}` ;
- un type ;
- un test terminé.

Avec 0 résultat, le site est enregistré sans méthode et ses résultats s'ouvrent dans le navigateur. Sur `Blocked`, `probe` renvoie `blocked=True` : la popin affiche « Site protégé par un anti-robot… » (sans style d'erreur) et le test compte comme terminé, donc le chemin est le même.

## 4. Vérification des liens (`core/explore_links.py`)

| Statut | Condition |
|---|---|
| `refused` | schéma autre que https (javascript:, data:, mailto:, http:…), autre hôte, ou redirection vers un autre hôte |
| `ok` | 2xx sans signe d'erreur |
| `redirect` | 2xx après redirection vers un autre chemin |
| `login` | chemin final de type login / connexion / compte |
| `soft404` | 200, mais le titre ou le corps dit 404, introuvable ou not found ; ou retour à `/` |
| `blocked` | 403/429, `cf-mitigated`, captcha → « Non vérifiable », **pas** mort |
| `dead` | autre 4xx/5xx, connexion impossible |
| `timeout` | délai dépassé |

Déroulé d'une vérification :
- requête HEAD ;
- si le serveur répond 405 ou 501, GET en flux lu sur 64 Ko au plus ;
- `_throttle` de politesse par hôte ;
- 4 requêtes en parallèle (ThreadPoolExecutor dans la tâche du runner), annulables entre deux liens.

La vérification ne tourne que dans le test d'ajout, jamais pendant une recherche normale.

## 5. Fiche Propriété et cache TTL (`core/explore_detail.py`, `ui/widgets/explore_props.py`)

### Cache et récupération
- **Emplacement du cache** : `cache_dir()/explore/details/<sha1(url normalisée)>.json`.
- **Normalisation de l'URL** : schéma et hôte en minuscules, sans fragment, sans `utm_*` / `fbclid` / `gclid`, sans `/` final.
- **Durée de vie** : réglage `explore_detail_ttl_h`, 24 h par défaut (Réglages › Exploration › Fiches). Une entrée en erreur expire au bout de 5 min, pour qu'une erreur passagère ne bloque pas une nouvelle tentative. Si une erreur survient alors qu'une ancienne fiche valide existe, cette fiche est conservée.
- **Extraction** : JSON-LD Product (marque, catégorie, propriétés additionnelles), puis OpenGraph, puis le texte visible. `files` liste les liens directs sur le même hôte vers des fichiers de motif ou des zip.

### Dans le panneau Propriété
- À la sélection :
  - on affiche tout de suite les champs du résultat, puis le cache s'il est valide (aucune requête) ;
  - si le cache est périmé ou absent, la récupération part en tâche de fond (clé runner `explore-detail`) et l'ancienne fiche reste affichée avec « Mise à jour… » (*stale-while-revalidate*) ;
  - un changement de sélection annule la tâche, et les résultats tardifs sont ignorés.
- Le bouton **Rafraîchir** force la récupération (`force=True`).
- L'âge de la fiche s'affiche ainsi : « Mis à jour il y a 2 h ».
- Le bouton « Ouvrir la page » ouvre la page dans le navigateur par défaut.

`detail_ready` remonte le résultat fusionné (`merge`) à la grille, qui active « + » pour un site gratuit doté d'un fichier direct.

## 6. Export / import des sites

**Réglages › Exploration › Exporter…** produit un fichier JSON lisible (`indent=2`), version 2 :
```json
{"format": "broderie-explore-sites", "version": 2, "exported_at": "2026-12-17T…Z",
 "sites": [{"id", "name", "url", "type", "enabled", "method_id", "via_browser", "render"}],
 "methods": {"m:…": {"fingerprint", "rule", "created_at"}},
 "settings": {"explore_card_fields": ["price", "dims"], "explore_group": true, "explore_download_dir": "/Users/…/Motifs"},
 "saved_searches": ["fleur", "chat"],
 "lists": [{"name": "Ma liste", "url": "https://raw.githubusercontent.com/…/sites.json", "enabled": true}]}
```
- `saved_searches` : les textes des recherches sauvegardées (bookmark), jamais leurs résultats gardés.
- `lists` : les abonnements (§8). Les sites d'une liste ne sont pas exportés avec les sites perso.

L'import (`explore_lists.apply_import`) accepte les versions 1 et 2 :
- il vérifie le format et la version ;
- il ne prend que les sites perso, fusionnés par URL ;
- l'URL doit être en https sur un hôte public et contenir `{q}`, et le type doit être valide ;
- les règles sont revalidées : une règle invalide donne un site sans méthode ;
- les réglages sont validés champ par champ (champs de vignette connus, booléen pour le regroupement) ; le dossier de téléchargement n'est repris que s'il existe sur cette machine, sinon il est ignoré sans bruit ;
- les recherches sauvegardées sont fusionnées sans doublon (casse et accents ignorés), dans l'historique et dans les sauvegardées ;
- les abonnements sont fusionnés par URL (https + hôte public) ;
- les clés inconnues sont ignorées.

## 7. Bookmarks d'exploration
- Clé globale `explore_favorites`, distincte de la colonne `favorite` des motifs de la collection.
- Les bookmarks se posent avec l'icône bookmark : sur la vignette, dans le survol ou par le menu contextuel.
- L'onglet Favoris du panneau droit suit le mode :
  - en Explorer, il affiche les bookmarks en lignes horizontales (photo, puis « site · prix · dimensions ») ;
  - en Collection, il affiche les favoris locaux.

## 8. Listes de sources (`core/explore_lists.py`)

Une liste est un fichier JSON au format d'export (§6, v1 ou v2) publié en https sur un hôte public. Seuls `sites` et `methods` sont lus ; `settings`, `saved_searches` et `lists` d'une liste sont ignorés.

- **Abonnements** : clé globale `explore_lists`, `[{id, name, url, enabled, fetched_at, etag, error}]`. Réglages › Exploration › Listes de sources : Ajouter… (adresse puis nom facultatif), Mettre à jour, Retirer, case d'activation.
- **Cache** : `<cache>/explore/lists/<sha1(id)>.json` (sites validés + méthodes). Les sites d'une liste ne sont **jamais** écrits dans `explore_sites`.
- **Liste effective** : `explore_lists.effective_sites(settings)` est le seul point de lecture (recherche, comptes de la barre de sites, Réglages). Ordre : intégrés, sites perso, puis sites des listes actives dans l'ordre des abonnements. Dédoublonnage par adresse de recherche normalisée (schéma et hôte en minuscules, sans fragment ni `/` final du chemin) : la première occurrence gagne. `effective_methods` fait de même pour les méthodes.
- **Identité** : un site de liste a l'id `list:<id de la liste>:<sha1 de l'adresse normalisée>` (stable d'une mise à jour à l'autre) et porte `origin` = nom de la liste (« · liste X » dans les menus et Réglages). Il est en lecture seule (ni Modifier ni Retirer). Son état coché est dans `explore_list_overrides` (`{id: bool}`), conservé entre deux mises à jour ; un site retiré de la liste disparaît à la mise à jour suivante.
- **Mise à jour** : `refresh_all` relit les listes actives dues (24 h) au démarrage (3 s après, en tâche de fond via `ctx.refresh_explore_lists`), puis toutes les 24 h (QTimer du contexte) ; le bouton « Mettre à jour » force toutes les listes. La requête envoie `If-None-Match` ; un 304 ne change que la date. Une erreur est stockée sur la liste (affichée en couleur d'alerte), l'ancien cache est conservé, rien ne plante.
- **Garde-fous** : https + `_public_host` sur l'URL et sur chaque redirection (`explore._open`), 2 Mo au plus, délai de 15 s, contenu validé par le même code que l'import (`explore.valid_entries`). Rien n'est exécuté.

### Publier une liste sur GitHub
1. Exportez vos sites (Réglages › Exploration › Exporter…) ou écrivez à la main un fichier `{"format": "broderie-explore-sites", "version": 2, "sites": [...], "methods": {...}}`.
2. Déposez le fichier dans un dépôt public (par exemple `sites.json`).
3. Ouvrez-le sur GitHub, cliquez sur **Raw** et copiez l'adresse `https://raw.githubusercontent.com/<compte>/<dépôt>/main/sites.json`.
4. Les abonnés la collent dans Listes de sources › Ajouter…. Une modification poussée sur GitHub arrive chez eux au plus tard sous 24 h.

## 9. Garde-fous
- https uniquement. Les redirections sont suivies à la main (`explore._open`, 5 sauts au plus). Chaque `Location` est validée **avant** d'être suivie (`_trusted`).
- Hôtes non publics refusés partout (`_public_host`) : localhost, `.local`, `.internal`, IP privées, de bouclage, link-local ou réservées. Shortcut : pas de résolution DNS, donc un nom public qui pointe vers une IP privée passe encore.
- La fiche et l'extraction n'acceptent que l'hôte enregistré du site (`explore.site_host`), jamais celui de l'URL de la page.
- Toute écriture de la liste des sites passe par `explore.save_sites`, qui normalise et met à jour le registre en mémoire. Le registre est aussi chargé au démarrage.
- Import : 1 Mo et 200 sites au plus ; l'id de méthode est recalculé depuis la règle.
- Taille des téléchargements plafonnée, annulation possible, délai de 15 s.
- L'extraction des zip refuse la traversée de chemins et les liens symboliques, et limite le nombre de fichiers et la taille décompressée.
- Rien d'importé n'est exécuté : les règles sont des dictionnaires validés.
- Aucun accès réseau dans le thread d'interface.
