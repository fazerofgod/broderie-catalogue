# Temps de broderie par motif — design court

## Contexte
L'app a été faite pour la maman de l'utilisateur (qui brode) et doit pouvoir servir à d'autres. Elle veut savoir d'un coup d'œil combien de temps prend un motif : un motif simple ≈ 20 min, un motif chargé ≈ 45 min. Aujourd'hui l'estimation (`core/design_check.py`, `estimate_seconds`) n'utilise que trois chiffres et trois constantes fixes (600 points/min, 7 s par coupe, 30 s par changement de couleur). Elle n'est affichée qu'à quatre endroits : le panneau de détails, la relecture avant envoi, la fiche atelier et l'Atelier. Personne n'a comparé ce chiffre à la réalité.

Chantiers suivants (hors de ce design, ordre convenu) : 2) partage d'un motif par e-mail, 3) étude d'un passage sur iPhone/iPad, avec une variante serveur installable sur un NAS (le Mac n'est pas toujours allumé).

## Objectifs
- Une durée par motif qui tient compte de sa complexité : les points longs et les sauts ralentissent la machine.
- Les trois valeurs de base réglables dans **Réglages › Machine**, nouvelle section « Temps de broderie » : vitesse (points/min, défaut 600), changement de fil (défaut 30 s), coupe (défaut 7 s).
- La durée affichée sur les **cartes** de la grille (« 100 × 150 mm · ≈ 45 min »), dans le **panneau** comme aujourd'hui, avec un **tri** « Durée » et un **filtre** par durée.

**Non-objectifs** : suivi en direct (la machine ne renvoie rien), apprentissage à partir des durées réelles (possible plus tard), affichage dans l'Explorer.
**Anti-objectif** : changer les durées affichées sans que l'utilisateur sache pourquoi. Les valeurs par défaut restent celles d'aujourd'hui.

## Approches envisagées
- A. Rendre seulement les trois constantes réglables. Rejetée : la complexité du motif n'entre pas en compte.
- **B. Réglages + complexité (retenue par l'utilisateur)** : le catalogue garde, pour chaque motif, un nombre de **points équivalents** (chaque point pondéré selon sa longueur, les sauts ajoutés). La durée vaut `points_équivalents × 60 / vitesse + coupes × T_coupe + changements × T_fil`. Changer un réglage recalcule toutes les durées sans relire de fichier.
- C. Noter la durée réelle et s'ajuster. Non demandée, écartée pour l'instant.

## Design
- **Calcul** (`core/design_check.py`)
  - `weighted_stitches(design)` parcourt les points (blocs/runs de `core/formats/design.py`) et pondère chaque point selon sa longueur. Seuils prudents, en constantes commentées : ≤ 4 mm → 1 ; 4–7 mm → 1,3 ; > 7 mm → 1,6. Chaque saut compte comme quelques points.
  - `estimate_seconds` prend des points équivalents et les trois réglages, avec les valeurs actuelles par défaut, et garde sa signature compatible avec ses appelants.
- **Catalogue**
  - Migration `data/migrations/020.sql` : colonne `pattern.weighted_stitches` (REAL, NULL).
  - `core/analyzer.py` l'écrit avec les autres compteurs. `ANALYZER_VERSION` passe à 2, ce qui relance l'analyse en fond (mécanisme existant).
  - Tant que la valeur vaut NULL, le calcul utilise `stitch_count`.
- **Réglages** : clés globales `embroidery_speed_spm`, `embroidery_color_change_s`, `embroidery_trim_s` (`core/settings.py`, `GLOBAL_KEYS`), saisies dans `ui/widgets/settings/machine.py`, nouveau groupe. Bornes validées (vitesse 100–1500, temps 0–600 s).
- **Affichage**
  - Cartes : `ui/widgets/cards.py`, ajout de « · ≈ 45 min » à la ligne des dimensions.
  - Panneau : `ui/widgets/properties.py`, ligne existante.
  - Relecture avant envoi, fiche atelier, Atelier : mêmes réglages (`core/send_review.py`, `ui/workshop_sheet.py`, `ui/atelier/timeline.py`, `ui/atelier/statusbar.py`, `core/atelier/simulate.py`).
- **Tri** : entrée « duree » dans `TRIS` (`core/repos/motifs.py`). Formule SQL `COALESCE(weighted_stitches, stitch_count)` avec les réglages en paramètres numériques validés, plus le libellé dans le menu de tri.
- **Filtre** : sélecteur « Durée » dans `ui/widgets/filter_bar.py` (Toutes / ≤ 15 min / ≤ 30 min / ≤ 1 h / > 1 h), état dans `ui/state.py`. La pastille de filtre actif et « Tout effacer » sont gérés comme les filtres existants.
- **Traductions** FR/EN (`core/locales/`), entrée **CHANGELOG** (Ajout · App).

## Laissé au constructeur
Valeur exacte du poids d'un saut ; emplacement précis du sélecteur dans la barre ; rafraîchissement des cartes quand un réglage change (signal existant de réglages ou relecture).

## Vérification
- Tests unitaires :
  - `weighted_stitches` sur des motifs synthétiques (points courts seuls, satin long, sauts) ;
  - `estimate_seconds` avec des réglages personnalisés ;
  - repli sur `stitch_count` quand la valeur vaut NULL ;
  - tri et filtre « duree » dans `MotifRepo` ;
  - la migration 020 s'applique sur une base 019.
- `tests/test_changelog.py`, puis la suite complète `.venv/bin/python -m pytest -q` (~12 min).
- Réel : `./run.sh --demo`, vérifier la durée sur les cartes, trier par durée, filtrer « ≤ 30 min », changer la vitesse dans Réglages › Machine et voir les durées bouger.

