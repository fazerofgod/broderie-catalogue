# Architecture cible

Mis à jour le 2026-12-03

## Cadre

Le contrat de 2Stitch Organizer 2.4.0 interdit la rétro-ingénierie, la décompilation et le
désassemblage. Ce document s'appuie sur ce que l'application montre (bundle, `Info.plist`,
extensions, dossier de données de l'utilisateur) et sur notre propre code. Aucun code, texte,
icône ou format interne de 2Stitch n'est repris.

## Constats chez 2Stitch

| Constat | Source | Décision pour nous |
|---|---|---|
| Qt 6 natif, universel arm64 + x86_64 | `otool`, `file` | PySide6 convient, même famille |
| 13 formats déclarés (PES, PEC, DST, XXX, EXP, SEW, JEF, HUS, VP3, VIP, PCS, SHV, EMD) | `UTImportedTypeDeclarations` | Fait : `core/formats/registry.py` (ordre alphabétique, EXP non prioritaire) |
| Aperçus PNG sur disque, environ 400 px de grand côté, noms en 32 hexadécimaux | dossier `previews/` | Fait : cache disque `core/preview/store.py` (clé SHA-256) |
| 8 555 entrées dans `previews/`, 468 Mo | idem | Fait : plafond 256 Mo (`DEFAULT_MAX_BYTES`), pagination de 300 (`ui/state.py`) |
| Un seul fichier texte `.tsl` de 3,6 Mo (contenu non lu, rôle de bibliothèque supposé) | dossier de données | Fait : SQLite (`core/db.py`), écritures ciblées et recherche indexée |
| Extensions Quick Look séparées (aperçu et vignette) | `PlugIns/*.appex` | Piste ouverte : cible Swift à part |
| Copie vers clé USB déclarée | `NSRemovableVolumesUsageDescription` | Partiel : copie via `core/exporter.py` ; cible d'envoi abstraite non créée (voir Pistes ouvertes) |

## État de notre code

Déjà en place : indexation incrémentale par SHA-256 et détection de doublons (`core/indexer.py`),
migrations (`core/db.py`, `data/migrations/001.sql` à `005.sql`), tâches annulables (`ui/workers.py`),
vue dossiers et rendu (`ui/widgets/folder_view.py`, `ui/hoop_cover.py`), clé Wi-Fi et simulateur
(`core/key_client.py`, `ui/simulator_controller.py`), passe d'analyse (`core/analyzer.py`), dépôts
(`core/repos/`), filtres (`ui/widgets/filter_bar.py`).

Manques d'origine, état au 2026-12-03 :

1. **Fait** : l'analyse remplit les métadonnées (taille, couleurs, points) via `core/analyzer.py`.
2. **Partiel** : `thumbs_dir()` est alimenté par `ThumbStore` (`core/preview/store.py`, appelé par
   `ui/thumbs.py`). Mais `CoverLoader` (`ui/hoop_cover.py`, `CACHE_SIZE = 600`) reste utilisé par
   `ui/widgets/folder_view.py`.
3. **Fait** : favoris définissables (`MainWindow.toggle_favorite`, `CatalogueState.set_favorite`),
   tags (`ui/widgets/tags_panel.py`, `core/repos/tags.py`), couleurs (`color_block`, `core/repos/motifs.py`),
   compagnons et historique d'envoi affichés (`ui/widgets/properties.py`, `core/repos/history.py`).
4. **Partiel** : la lecture `.exp` est extraite vers `core/formats/reader.py` et `core/preview/reader.py`.
   `ui/hoop_cover.py` importe encore `pyembroidery` directement et porte le rendu Qt.
5. **Fait** : recherche et filtres (`ui/widgets/filter_bar.py`, `Filtres` dans `core/models.py`,
   requêtes dans `core/repos/motifs.py`, recherche LIKE sur texte replié `fold()`).

## Modules

| Prévu | Statut | Réalisation actuelle |
|---|---|---|
| `core/formats/registry.py` | Fait | 13 formats ; `is_pattern_name()` côté `core/indexer.py` |
| `core/formats/reader.py` | Fait | pyembroidery vers `Design` (blocs, points, taille), sans Qt |
| `core/analyzer.py` | Fait | passe annulable et reprenable, écritures par lots, `parse_error` ; `ANALYZER_VERSION = 1` |
| `core/preview/renderer.py` | Fait | `Design` vers image Pillow, sans Qt ; `RENDER_VERSION = 1` |
| `core/preview/store.py` | Fait | `thumbs/<aa>/<sha>-v<version>-<signature palette>-<taille>.png` (signature de palette ajoutée) |
| `core/search.py` | Remplacé | filtres SQL dans `core/repos/motifs.py` (sans FTS5, voir Pistes ouvertes) |
| `core/repos/` | Fait | `motifs.py`, `tags.py`, `history.py` |
| `core/targets/base.py` | Non créé | envois : `core/transfer.py`, `core/key_client.py` ; copie USB : `core/exporter.py` |
| `ui/models/pattern_model.py` | Remplacé | `MotifModel` dans `ui/widgets/grid.py` (`canFetchMore` / `fetchMore`) |
| `ui/widgets/grid_view.py` | Remplacé | `ui/widgets/grid.py` (QListView virtualisé, delegate dessiné) |
| `ui/widgets/inspector.py` | Remplacé | `ui/widgets/properties.py` (`PropertiesPanel`) dans le panneau droit `ui/widgets/right_panel.py` (`PanelTab`) |
| `ui/widgets/filter_bar.py` | Fait | type, recherche, actualisation |

Repères d'interface déjà en place : barre supérieure (`ui/main_window.py`, `_build_toolbar` :
panneaux, titre, pastille Simulation, thème Jour/Nuit/Auto, Paramètres) ; état du lien
`LinkState` avec `RealLink` / `FakeLink` (`ui/link.py`) ; regroupement des variantes
(`core/grouping.py`).

Règles : `core/` n'importe jamais `ui/` ni Qt (contrôle par recherche d'imports : conforme) ;
l'interface passe par les dépôts ; tout travail long passe par `TaskRunner` (`ui/workers.py`).

## Flux

```
dossiers -> Indexer (stat, sha256) -> pattern
                                        |
                             Analyzer (pyembroidery)
                               |                 |
                     métadonnées, couleurs   aperçu PNG
                               |                 |
                             SQLite          thumbs/
                               +--- PatternModel ---+
                                        |
                    grille / inspecteur -> SendTarget -> machine
```

L'analyse est une seconde passe : l'indexation reste rapide et une erreur de lecture va dans
`parse_error` sans bloquer. Comme la clé du cache est le SHA-256, déplacer ou renommer un fichier
ne régénère rien et les doublons partagent le même aperçu.

Note : dans la réalité, le modèle s'appelle `MotifModel` (`ui/widgets/grid.py`) et l'envoi passe
par `core/transfer.py` (pas encore de `SendTarget`).

## Migration 002 (réalisée, avec écarts)

`data/migrations/002.sql` est en place. Contenu réel :

- colonnes `pattern.format`, `pattern.analyzed_version`, `pattern.notes`, `pattern.color_count` ;
- colonnes `tag.color`, `tag.name_key` et index `idx_tag_key` ;
- reconstruction de `color_block` (table `color_block_v2` renommée) ;
- index `idx_pattern_format`, `idx_pattern_analyzed`, `idx_pattern_favorite`.

Écarts avec la proposition initiale : l'index `idx_pattern_todo` est devenu `idx_pattern_analyzed` ;
`idx_pattern_size` et la table `pattern_fts` ne sont pas créés (voir Pistes ouvertes).

`analyzed_version` inférieur à la version courante signifie « à réanalyser ». **Fait** : `_carry_over`
(`core/indexer.py`) remet `analyzed_version` à 0 quand le contenu d'un motif change, et
`_refresh_companions` fait de même pour les compagnons modifiés.

## Ordre de réalisation

1. `formats/reader` + `analyzer` + migration 002 : **Fait** (migration avec écarts, voir ci-dessus).
2. `preview/renderer` + `preview/store` : **Fait** ; branchement sur `CoverLoader` **partiel**.
3. `pattern_model` + `grid_view` : **Fait** sous les noms `ui/widgets/grid.py` (`MotifModel`).
4. `inspector` : **Fait** sous `ui/widgets/properties.py`, `tags_panel.py`, `favorites_panel.py`.
5. `search` + `filter_bar` : **Fait** (recherche dans `core/repos/motifs.py`).
6. `targets` : **Non fait** (copie USB via `core/exporter.py`, sans abstraction).
7. Autres formats, puis Quick Look : **Non fait** (VIP listé mais non prévisualisable ; Quick Look ouvert).

## Pistes ouvertes

- **FTS5** : table `pattern_fts` non créée. La recherche texte reste en LIKE sur `fold()`. À évaluer
  selon le volume ; impose de gérer explicitement mises à jour et suppressions.
- Index `idx_pattern_size (width_mm, height_mm)` non créé.
- Abstraction `SendTarget` (status, list, send, delete) pour clé Wi-Fi, simulateur et volume USB.
- Sortir la lecture `.exp` de `ui/hoop_cover.py` (import direct de `pyembroidery`) et aligner
  `CoverLoader` sur `ThumbStore` pour ne plus redessiner au lancement.
- Quick Look : extensions Swift séparées (aperçu et vignette).
- Formats : `VIP` reste listé mais non prévisualisable.
