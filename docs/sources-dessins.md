# Sources de dessins de l'Explorer

Dessins libres (icônes, cliparts, collections de musées) vectorisés automatiquement à l'ajout : trio EXP + INF + BMP dans
le dossier des téléchargements, provenance dans `pattern_origin`. Design : `docs/superpowers/specs/2026-12-19-sources-dessins-design.md`.

## Où se trouve quoi
- Adresses et onglets : `core/explore_sources/art.py` (`ART_SOURCES`), **seul endroit à modifier** si un service change d'adresse.
- Lecteurs, licences, recherche (une nouvelle tentative, coupe-circuit 3 échecs → 10 min), filtre « dessin au trait » : `core/explore_art.py`.
- Contrôle, SVG sûr, rastérisation, vectorisation, trio : `core/art_import.py`.
- Onglets Motifs / Dessins / Références : `ui/explore_search.py` (`tab`, `tab_sites`), `ui/main_window.py` (`tab_seg`).
- Clés d'API : Réglages › Exploration › Clés d'API (réglage local `explore_api_keys`, jamais dans le dépôt).
- Import manuel : Fichier › Importer des dessins… (`ExploreActions.import_files`).

## Sources intégrées (vérifiées le 2026-12-19 / 2026-12-20)
| Source | Onglet | Clé | Adresse | Licence | Remarques |
|---|---|---|---|---|---|
| Iconify | Dessins | non | `api.iconify.design/search`, `/{prefix}/{name}.svg` | par jeu d'icônes (MIT, Apache, CC BY…) | auteur du jeu gardé |
| Wikimedia Commons | Dessins | non | `commons.wikimedia.org/w/api.php` (generator=search, `filemime:image/svg+xml`, imageinfo + extmetadata) | `LicenseShortName` (souvent CC BY-SA, CC0) | « too busy » renvoyé en **HTTP 200** : nouvelle tentative ; User-Agent identifiable |
| Openclipart | Dessins | non | `openclipart.org/search/feed.json?mode=search&query=` ; SVG : `/download/{id}` (redirige sur le même hôte) | CC0 | **API JSON historique `/search/json/` morte** (302 vers l'accueil) |
| The Met | Références | non | `collectionapi.metmuseum.org/public/collection/v1.1/search?departmentId=9` puis `/v1/objects/{id}` (24 max) | domaine public (`isPublicDomain`) | **`/v1/search` retiré le 2026-10-01** ; en v1.1, `isPublicDomain` et `classification` sont ignorés, seul `departmentId` est respecté |
| Smithsonian | Références | **oui** (api.data.gov, gratuite) | `api.si.edu/openaccess/api/v1.0/search?q=… AND online_visual_material:true` | CC0 (`usage.access`) | Cooper Hewitt : dessins, dentelles, papiers peints |
| Pixabay | Dessins | **oui** | `pixabay.com/api/?image_type=vector` | Pixabay Content License (attribution demandée) | doc lue, réponses réelles **non vérifiées** sans clé ; 100 req/60 s ; aperçus raster ≤ 1280 px (`vectorURL` réservé à l'accès complet) |

Licences : tout est gardé et affiché (carte, fiche), sauf « tous droits réservés » (décision de l'utilisateur, 2026-12-19).

## Filtre « non vectorisable »
Les SVG sont toujours gardés. Une image raster n'est gardée que si sa vignette ressemble à un dessin au trait (fond uni ≥ 35 %,
8 couleurs ≥ 90 % des pixels). Mesuré le 2026-12-20 sur « rose » : 1 gravure du Met sur 9 passe (les autres sont des photos
d'estampes sur papier teinté). Seuils : constantes `LINE_ART_*` de `core/explore_art.py`.

## Non intégrées
| Source | Raison |
|---|---|
| Freepik | documentation (`docs.freepik.com`) injoignable le 2026-12-19 : adresses, quotas et licences non vérifiables |
| Vecteezy | page `/api-docs` rendue en JavaScript, illisible ; offre gratuite limitée (500 téléchargements/mois), attribution exigée hors offre payante |
| The Noun Project | API v2 documentée (`/v2/icon`, `/v2/icon/{id}/download`), mais schéma d'authentification non décrit sur la page lue ; accès gratuit limité au domaine public |

À reprendre quand leur documentation est vérifiable (règle : jamais d'adresse figée sans réponse réelle ou documentation lue).

## Sources sans API : import manuel seulement
SVG Repo, unDraw, Storyset, ManyPixels : pas de connecteur (pas de scraping). Télécharger les fichiers sur le site, puis
Fichier › Importer des dessins… La licence est enregistrée « à vérifier » : chaque site a ses propres conditions (licence par
icône sur SVG Repo ; licences maison pour unDraw, Storyset et ManyPixels, attribution parfois exigée). Les lire sur le site avant
toute utilisation hors cadre personnel.
