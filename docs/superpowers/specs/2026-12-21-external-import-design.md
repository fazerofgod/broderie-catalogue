# Import de motifs externes dans `_external/` — design court (2026-12-21)

## Intention
Tout motif venu d'ailleurs que la collection (Explorer : web, dessins, Catalogue distant ; fichiers glissés depuis un dossier hors collection) est rangé dans la **collection principale**, sous `_external/{slug}-{id court}/`, un dossier par motif, avec ses versions et ses compagnons. Le tri et le filtrage restent dans l'index de l'app : aucun sous-dossier par lettre, date ou tag.

## Décisions de l'utilisateur
- Contenu de `_external/` : Explorer + fichiers importés.
- Nom des fichiers : `{slug}_{AAAA-MM-JJ}.{ext}` (ex. `rose-ancienne_2026-12-21.exp`). La date est **retirée du titre affiché**. Deux versions le même jour : `_2026-12-21-2`, `-3`…
- Compagnons `.INF` / `.BMP` : même nom de base que le motif (exigence BERNINA).
- Atelier : réenregistrer un motif de la collection propose par défaut **le dossier parent du motif** (pas `_external/`).
- Fait après la fusion dessins + NAS, sur une branche dédiée.

## Approches envisagées
1. **Retenue : provenance existante + colonne `is_primary`.** Migration 018 : `source_folder.is_primary`, posée sur la plus ancienne collection (plus petit id). Les versions sont portées par `pattern_origin` (`site`, `original_path`, `parent_sha256`, `source_version`). `external_folder` se déduit du chemin relatif du fichier (`pattern_file.folder_id` + `rel_path`) : déplacer la collection = corriger un seul chemin.
2. Nouvelles tables `external_item` / `external_version` : plus explicite, mais elles dupliquent `pattern_origin` et `pattern_file`. Écartée.
3. Réglage `external_root` dans settings.json : ne survit pas à un changement de base. Écartée.

## Comportement
- **Collection principale** : `is_primary = 1` ; absente ou inaccessible → import refusé avec un message, journalisé (`broderie.external`), aucune écriture.
- **Détection** : un fichier déjà situé dans une collection enregistrée n'est pas importé (déjà au catalogue).
- **Doublon exact** : sha256 déjà connu → rien n'est copié, message « déjà présent : … ».
- **Nouvelle version** : nom normalisé (slug, sans la date) égal à celui d'un dossier de `_external/` → ajout dans ce dossier, avec `source_version` = n+1 et `parent_sha256` = version précédente. Jamais d'écrasement.
- **Nouveau motif** : `_external/{slug}-{4 premiers hex du sha}/` ; collision → 5, 6… caractères.
- **Copie** : vers `.part`, sha vérifié, puis `os.replace`. La source n'est jamais modifiée ni déplacée.
- **Protection des sources** : exception limitée à `<racine principale>/_external/` (sur le modèle de `allow_conversion_write`).
- **Indexation** : scan normal, puis tags et provenance, sur le modèle de `_downloaded` de l'Explorer.
- **Titre** : la date finale `_AAAA-MM-JJ(-n)` est retirée du titre déduit du nom.

## Points d'entrée
- Ajouts depuis l'Explorer (web, dessins, NAS) : écrivent dans `_external/` au lieu de la racine.
- Glisser-déposer de fichiers sur la fenêtre, et menu « Importer des motifs… ».
- Le travail tourne en arrière-plan (TaskRunner), sans dialogue bloquant.

## Non-objectifs
Pas de vignettes ni de `manifest.json` copiés dans `_external/` (cache et base existants). Pas d'interface de relocalisation de collection. Les motifs déjà importés à la racine ne sont pas déplacés.

## Tests
Création de `_external/` ; import avec `.INF`/`.BMP` ; nouvelle version ; doublon ; absence de collection principale ; source intacte ; date retirée du titre ; défaut d'enregistrement Atelier = dossier parent.
