# Handover : Broderie Catalogue

Lire ce fichier en premier à chaque reprise ; y ajouter une entrée datée en tête de l'historique à chaque jalon et en fin de session.

## Projet
- Application macOS (Python + PySide) qui catalogue des motifs de broderie et les envoie à une BERNINA B 570 QE par une clé Wi-Fi (réelle, LILYGO T-Dongle S3, ou simulée). Interface FR/EN.
- Dossiers clés : `core/` (logique, `core/atelier/` moteur de l'éditeur, `core/locales/` traductions), `ui/` (interface, `ui/atelier/` éditeur), `packaging/` (build, publication, `app.conf` = VERSION), `emulation_key/` et `firmware/` (clé), `tests/`, `docs/`, `scripts/`.
- Lanceurs à la racine : `_Run_` (lancer), `_Build_` (.dmg Apple Silicon + Intel), `_AppleSign_` / `config_DeveloperID_` (signature et notarisation), `_PushGit_` (commit + push + release optionnelle). L'image disque contient `unblock.command` et `Installer Broderie Catalogue.command`.
- Règles : `CLAUDE.md` (CHANGELOG obligatoire, format canonique). Détails : `README.md`, `docs/INSTALLATION.md`.

## État actuel
- Dernière release publiée : 0.8.0 (2026-12-15), images non notarisées.
- Release 0.9.0 (2026-12-17) préparée à la demande de l'utilisateur : tout le travail commité et poussé, build Apple Silicon + Intel, release GitHub.
- Lanceurs renommés (`_Run_`, `_Build_`, `_AppleSign_`, `_PushGit_`) et `unblock.command` dans le dmg (2026-12-17).

## Prochaine action
- Popins adaptatives : design approuvé (`docs/superpowers/specs/2026-12-17-popins-adaptatives-design.md`), puis plan (writing-plans).
- Validation visuelle de l'Explorer (`./run.sh`) : bookmark dans le champ (jaune / retrait), spinner dans le champ, combos Sites et Prix, bouton d'ajout de site à droite du zoom, Mélangés / Par source près du titre, hauteur des vignettes, écart entre groupes, titres nettoyés, « Tester » sur un site Cloudflare (source : `.claude-handoff.md`, session 2026-12-17).

## Historique (plus récent en haut)
- 2026-12-17 (soir) : Explorer : recherche en flux sur toutes les sources, bannière de recherche et grille d'emplacements vides, cache et historique (`core/explore_saved.py`), listes de sources (`core/explore_lists.py`), chaîne anti-robot curl_cffi → navigateur Qt → validation, vignettes rapides (8 en parallèle, cache disque), onglet Details, menu historique, ligne de titre (segmenté + 2 menus), croix des recherches sauvegardées. Suite : 3157 tests OK. Release 0.9.0 demandée par l'utilisateur.
- 2026-12-17 : lanceurs renommés (`_Run_`, `_Build_`, `_AppleSign_`, `_PushGit_`), `unblock.command` dans l'image disque (quarantaine, droits, signature locale, Gatekeeper en option), création de ce handover. Explorer : barre réorganisée, bookmark de recherche, anti-robot ; Atelier : audit ZigZag, perf, sélecteur d'affichage, menus (non commités, d'après `.claude-handoff.md`).
- 2026-12-15 : `0bf73ac` Atelier lots 2 à 4, moteur ZigZag, recherche Explorer, relecture avant envoi, lecture point par point, clé 1.6/1.7.
- 2026-12-15 : release 0.8.0 (`2af5b68`) ; `754ac4f` Atelier (Beta) lot 1 et mise à jour en un clic ; `10c608c` WIP UI Lovable (popins, tri des motifs, bulles de notes, nuancier).
- 2026-12-13 à 2026-12-14 : release 0.7.0 ; traductions calculées à l'usage, changement de langue sans redémarrage, noms de tags traduits, tags multilingues FR/EN (alias, fusion), publication automatisée (version, contrôle d'architecture, sources), fenêtre de mise à jour, logo SVG et écran de démarrage.
- 2026-12-11 : dossier de redesign UI pour Lovable, palette aérée (jour et feutré), fond de vignettes neutre.
- 2026-12-07 : release 0.6.0 (première publiée) ; clé T-Dongle-S3, suivi de broderie, double thème, interface FR/EN, publication automatisée.
- 2026-12-05 : nuancier, bobines, cerceaux, orientation, sauvegardes, mises à jour ; documentation d'installation.
- 2026-12-04 : premier commit (`222c829`).
- 2026-12-02 à 2026-12-03 (déduit) : fondations avant le premier commit (voir jalons du CHANGELOG).
