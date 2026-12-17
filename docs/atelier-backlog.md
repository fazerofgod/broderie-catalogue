# Atelier : liste des choses à faire

Suivi de la mission « menus, moteur et édition vectorielle » (ouverte le 2026-12-16). Les sources de référence sont `docs/atelier-zigzag-parite.md`, les captures des menus Zigzag et https://zigzag.diy/guides/tools/.

**Règle choisie par l'utilisateur** : une commande qui n'est pas encore implémentée reste **masquée** dans les menus. Elle figure ici jusqu'à ce qu'elle soit livrée, puis elle apparaît dans le menu.

État : `[ ]` à faire · `[~]` en cours · `[x]` fait · `[?]` à confirmer

## Lots
- [x] **L1 Bibliothèque et recherche** :
  - bandeau « Ma bibliothèque » fixé en haut de toutes les grilles ;
  - menus déroulants (tri, regroupement) : icône seule quand ils sont fermés (`IconCombo`) ;
  - tri : un nouveau clic inverse l'ordre ;
  - champ de recherche : texte aligné à gauche, séparateur entre le menu et le texte.
  - Reste : le bouton de portée de la barre de filtres en icône seule n'a pas été revérifié (à vérifier).
- [x] **L2 Atelier, interface** :
  - icône Rotation ;
  - export : extension par défaut prise dans les Réglages ;
  - panneau droit : onglets Calques / Séquence au-dessus d'un inspecteur Point / Transformation / Fils / Pages / Document / Affichage (refonte du 2026-12-17, voir L6) ;
  - Calques et Points : icônes plus grandes avec libellé ;
  - nombre de points dans la barre de gauche et la barre d'état ;
  - Points : « Valeurs par défaut » et alerte de densité ;
  - Document : ligne « Machine » en lecture seule, « Aperçu sur ».
  - « Broder sur le remplissage » : fait en L6 (sourcé).
- [x] **L3 Barre de menus contextuelle** : registre de commandes unique (`ui/atelier/commands.py`) partagé entre menus, barre d'actions et raccourcis. Menus Objet et Texte, entrées Atelier dans Fichier, Édition et Présentation. Barre des tâches contextuelle, barre d'état, bandeau d'instructions, infobulles à 2 s, curseurs et sélecteur de fil : voir `docs/atelier-interface.md`.
  - Reste : plusieurs entrées du menu Objet restent masquées (liste plus bas).
- [x] **L4 Moteur** :
  - recalcul en arrière-plan (`_run_bg`, `recompute`) ;
  - page entière en un seul appel ZigZag à l'export (`convert_page`) ;
  - mise à l'échelle d'un groupe (`scale_group`) ;
  - pivot choisi au clic, copie pivotée (Option) ;
  - pipette.
  - Reste : `convert_page` ne couvre que l'export, et les objets sans rotation ni miroir (une page mixte retombe sur un appel par objet).
- [x] **L6 Panneau droit ZigZag** (2026-12-17) :
  - Calques (dernier cousu en haut, renommer, œil et cadenas avec Option-clic, ⚠ d'accumulation, badge Couper après / Arrêt après, pied + − ↑ ↓) ;
  - Séquence en arbre de blocs de couleur (glisser, pastille = fil du bloc) ;
  - Point à 13 tuiles (3 grisées « Pas encore disponible »), bandeau d'accumulation ;
  - Transformation (origine à 9 points, Appliquer, menus Cadre et Symétrie) ;
  - Fils (clic = sélectionner, pastille = changer le fil, alerte de palette) ;
  - Document : Point min. (`--min-stitch`) et Broder sur le remplissage (`--over-sewn`) ;
  - » (colonne d'icônes et volet volant), ≡ (replier / déplier / réinitialiser) ;
  - toast de sélection pédagogique (×, Ne plus afficher).
  - Reste, à faire :
    - [ ] **Start/End** (« Broderie en cours ») : repères sur le contour, avec les objets vectoriels (L5) ; aucune clé de réglage trouvée dans le binaire ;
    - [ ] **Échelle non uniforme** : demande un changement du modèle (`StitchObject.scale` est un facteur unique), puis déverrouiller les proportions ;
    - [ ] **Échap pour désélectionner** : raccourci absent, à ajouter dans `commands.table()` puis à citer dans le toast ;
    - [ ] **Calibrer le seuil d'accumulation** (12 mm par cellule de 1 mm², cellule déduite) sur de vrais motifs ;
    - [ ] **Validation visuelle** dans `./run.sh` (ordre des calques, renommage, Option-clic, badge de fin et export relu, glisser dans Séquence, Fils, tuiles grisées, bandeau d'accumulation, origine 9 points et Cadre › Ajuster, Point min., », volet volant, ×) ;
    - [ ] Tuiles **Remplissage à motif**, **Couching** et **Manuel** : à générer (moteur) pour les dégriser.
- [ ] **L5 Moteur vectoriel complet** : étude et choix dans `docs/atelier-moteur-vectoriel.md` (SVG comme modèle d'objet, ZigZag pour broder, `QPainterPath` pour la géométrie). Chaque lot retire le masquage des outils concernés et livre leurs barres flottantes.
  - [x] 5a : `PathSource`, outil Formes (rectangle, ellipse, polygone, étoile, ligne), Pathfinder de base (Réunir, Soustraire, Intersection, Exclure). Barre flottante Formes.
  - [ ] 5b : plume, courbure, colonne satin, ajout/suppression/conversion d'ancres, sélection directe des tracés, lasso. Barre flottante Plume.
  - [ ] 5c : pinceau, crayon, forme de tache, arrondi, gomme de tracé, jonction, concepteur de formes, gomme, ciseaux, cutter, angle de remplissage. Barres flottantes Pinceau, Forme de tache, Arrondi.
  - [ ] 5d : menu Tracé et les 7 effets « Distorsion et transformation ».
  - [ ] 5e : menu Texte (casse, alignement, vectoriser, convertir en texte, texte curviligne).

## Points à confirmer
- [?] **« Enregistrer dans la bibliothèque… »** : l'entrée de Fichier (et le bouton « Bibliothèque » de la barre d'actions) **enregistre** le modèle dans la bibliothèque, elle ne l'ouvre pas. ZigZag parle d'« Ouvrir depuis la bibliothèque » : à décider si on ajoute cette commande en plus.
- [?] **Seuil d'accumulation du fil** : 12 mm par cellule de 1 mm² (`thread_pileup`, `core/atelier/document.py`) ; cellule déduite. Remplace `DENSITY_MAX`. À calibrer sur de vrais motifs.
- [?] **Formes** (bascule de la barre d'état et du menu Présentation) : dessine la **boîte** de chaque objet, pas le contour de sa source (`ui/atelier/items.py`). À affiner avec les contours ZigZag.
- [?] **`convert_page`** : limité à l'export et aux objets sans rotation ni miroir. À lever avec le moteur vectoriel (L5a, rotation appliquée à la géométrie).
- [x] **« Broder sur le remplissage »** : sourcé (`docs/studio.md`, `--over-sewn`), ajouté.
- [?] **« Broderie en cours »** (Start/End) : repères sur le contour, objets vectoriels requis (L5), aucune clé de réglage dans le binaire. Non implémenté.
- [?] **Option-clic sous Windows** (Alt), **condition de l'alerte de palette**, **origine à 9 points** (capture seulement) : non documentés par ZigZag.
- [?] **« 1x » = 1 px pour 0,1 mm** : lu dans le code, non vérifié à l'écran.
- [?] **Brother Salmon Pink** : 27 dans pyembroidery (numéro PEC), pas 079 (catalogue). Le sélecteur de fil affiche donc le numéro PEC.
- [?] **Pages ZigZag `guides/issues` et `docs/*`** : non relues pour l'interface (seule `studio.md` a été lue pour l'étude du moteur).

## Commandes de menu masquées tant qu'elles ne sont pas implémentées
Les noms viennent des captures. Ils seront revus avec la lecture du guide.

### Objet
- [ ] Type de point > Motif (Motif Fill), Points manuels (Manual Stitches), Ne pas broder (Don't Stitch).
- [x] Déjà visibles : Type de point (10 types, sauf Motif, Manuel et Ne pas broder), Outil Rotation, Rotation…, Symétries, Rotations de 90°, Centrer dans le cadre. Libellés et état de chaque entrée : `docs/menu-architecture.md`.
- [ ] Répéter la transformation.
- [ ] Ajuster au cadre.
- [ ] Modifier les points / Annuler les retouches de points.
  - *À confirmer* : notre « Édition des points » transforme l'objet en points définitivement. Zigzag, lui, garde les retouches à part et peut les annuler.
- [ ] Diviser en colonnes · Séparer l'appliqué · Broder ensemble les étapes d'appliqué > · Créer un motif…
- [ ] Tracé > Décalage du tracé…, Ajouter un contour, Supprimer le contour, Vectoriser le contour, Réduire à la largeur du satin, Annuler le tracé transparent, Simplifier…, Arrondir les angles…, Inverser le sens, Nettoyer…
- [ ] Pathfinder > (Réunir, Soustraire, Intersection, Exclure : faits en L5a) Diviser, Détourage, Fusion, Recadrer, Contour, Soustraction arrière, Répéter Pathfinder.
- [ ] Distorsion et transformation > Distorsion manuelle…, Contraction et dilatation…, Hérissement…, Transformation…, Tremblement…, Torsion…, Zigzag…, Supprimer l'effet.
- [ ] Grouper / Dégrouper.
- [ ] Trajet du fil > Faire suivre le tracé au fil, Modifier le trajet du fil comme tracé, Effacer le trajet du fil.
- [ ] Simplifier le dessin… · Corriger les problèmes · Échantillons d'essai…

### Texte
- [x] « Ajouter du texte… » est visible (menu Texte ; ouvre le lettrage).
- [ ] Texte curviligne · Changer la casse > · Aligner > · Vectoriser · Convertir en texte.

### Présentation
- [ ] Règles et Repères (repères, verrouillage, repères commentés).
- [ ] Direction des points modifiable · Connexions modifiables.
- [ ] Unités > Points, Pixels, pouces. Millimètres et centimètres sont dans Document › Affichage (liste « Unité »), pas dans le menu.
- [ ] Carte de densité · Ordre de broderie (numéros sur le canevas).
- [x] Déjà visibles, retirées de la liste : Barre des tâches contextuelle, Vue 3D (équivalent de « Fil réaliste » : à vérifier), Formes, Lignes de points, Instructions de l'outil.
- [x] Visibles : Lire la broderie, Arrêt précédent, Arrêt suivant.

### Fenêtre
- [x] Réinitialiser les panneaux (visible dans Fenêtre) ; la colonne d'icônes est le bouton » du panneau.
- [ ] Dock gauche · Panneaux · panneaux Problèmes, Lettrage, Agent. Dock gauche / droite / flottant : non repris par décision de l'utilisateur.
- [?] « Demander à l'agent… » : il n'y a pas d'agent dans l'application. À confirmer, sinon à retirer.

### Aide
- [?] « Nouveautés de ZigZag », « ZigZag sur GitHub » et « Afficher les rapports de plantage » : l'application ne porte pas la marque ZigZag. Elles seront remplacées par « Nouveautés de Broderie Catalogue » (journal des modifications), le dépôt de l'application et le dossier des journaux. À confirmer.

## Hors code, à faire par l'utilisateur
- **Clé : flasher les firmwares 1.6.0 et 1.7.0 puis les valider sur la clé réelle.**
  - [ ] Faire une sauvegarde usine avant de flasher.
  - [ ] Animations : écran de démarrage avec logo, progression animée, coche « Prête », LED bleue qui clignote, fluidité à 25 images/s sans scintillement.
  - [ ] QR Wi-Fi lisible par un téléphone.
  - [ ] Gestes : appui de 2 s → écran Info ; 4 s → compte à rebours de l'oubli du Wi-Fi ; 10 s → effacement.
  - [ ] Stockage interne de secours (1.7.0) :
    - la B 570 QE lit le disque interne ;
    - type FAT ;
    - une coupure pendant un envoi ne casse rien ;
    - `/status storage` vaut sd, flash ou none.
  - [ ] Économiseur d'écran et pastille du logo : lisibilité, et consommation en mode always_on.
- **Notarisation Apple : une seule fois.**
  - [ ] Double-cliquer `config_DeveloperID_BroderieCatalogue.command`, qui demande les identifiants Apple. Il ne faut pas le relancer à chaque build : les builds suivants (`_Build_BroderieCatalogue.command`) notarisent d'eux-mêmes quand la configuration existe.
- **Refonte des tags FR/EN.**
  - [ ] En attente du feu vert : une analyse sera présentée avant toute modification.
