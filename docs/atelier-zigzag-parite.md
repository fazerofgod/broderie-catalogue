# Atelier : parité fonctionnelle avec Zigzag

Référence auditée : [simpsoka/zigzag](https://github.com/simpsoka/zigzag), branche `main`, commit `c25a7263e5e75c823a7af29bac576dca8d2a437a` (2026-12-15), licence Apache-2.0. L'audit a été fait en lecture seule des sources Rust via `gh api`. Le binaire embarqué est la version 0.1.22 (`vendor/zigzag/`, LICENSE et NOTICE fournis). Aucun code Rust n'a été copié : les deux algorithmes d'ordonnancement ont été réécrits en Python d'après le code lu.

Les captures fournies viennent d'une version de Zigzag antérieure au commit audité :
- au commit audité, la barre d'outils contient en plus Rotate et Shape Builder ;
- les Threads n'ont plus de bascule « By Color » ;
- « Connect gaps » a quitté le panneau Document et se règle dans Object › Simplify Design ;
- le panneau Stitch compte 12 tuiles : Motif et Manual s'ajoutent aux 10 de la capture.

Légende : **C** = confirmé dans le code · **D** = documenté seulement · **Hyp.** = hypothèse visuelle · **NF** = non trouvé.

## 1. Inventaire Zigzag et état dans l'Atelier

| Catégorie | Outil/action | Comportement | Paramètres/variantes | Raccourci | Source Zigzag | État dans notre app | Destination UI | Travail |
|---|---|---|---|---|---|---|---|---|
| Sélection | Select | choisir, déplacer, mettre à l'échelle, faire pivoter | – | V | `editor/tools/strip.rs::STRIP`, `studio/commands.rs::TOOLS` (C) | existant (`select`) | barre gauche | – |
| Sélection | Direct Selection / Lasso | éditer les points / sélection libre | – | A / Q | idem (C) | `nodes` (édition des points) ; sélection rectangulaire | barre gauche | lasso libre non porté |
| Navigation | Hand | panoramique, Espace + glisser | – | H | idem (C) | existant | barre gauche | – |
| Navigation | Zoom to Fit (icône « cadre ») | ajuste la vue ; **ce n'est pas un recadrage** (Hyp. réfutée) | – | ⌘0 | `chrome.rs::tool_strip`, `Icon::ZoomFit` (C) | **ajouté** : bouton « Ajuster à la vue » | barre gauche | fait |
| Transformation | **Rotate** | pivote autour du centre de la boîte ou d'un point cliqué | ⇧ = pas de 45°, Alt = copie, double-clic = boîte de dialogue | ⇧R | `editor/tools/rotate.rs`, `layout.rs::begin_drag` (C) | **ajouté** : outil Rotation, pivot = centre de l'union | barre gauche + barre d'actions + Transformation | fait (pas de pivot cliqué ni de copie Alt) |
| Attributs | Fill Angle (icône « angle ») | sens des rangs d'un remplissage. **Ce n'est pas une rotation** (Hyp. réfutée) | ⇧ = 15° | G | `select.rs:708`, `chrome.rs::strip_label` (C) | paramètre « Angle » du type Remplissage | section Points | outil canevas non porté |
| Mesure | Measure / Eyedropper | mesurer / copier un aspect | ⇧ 45° (mesure) ; ⇧ = couleur seule (pipette) | I / E | `eyedropper.rs:44` (C) | Mesure existante | barre gauche | pipette non portée |
| Création | Pen, Curvature, Satin Column, ancres | tracés et colonnes satin | 6 outils | P… | `strip.rs::*_GROUP` (C) | absent | – | **non porté** : moteur vectoriel requis |
| Création | Brush, Pencil, Blob, Smooth, Path Eraser, Join | traits satin ou point droit, formes pleines | 6 outils | B… | idem (C) | absent | – | **non porté** |
| Création | Rect, Ellipse, Polygon, Star, Line | formes | Alt = depuis le centre, ⇧ = proportions conservées | M, L, \ | `tools/shapes.rs::KINDS` (C) | absent | – | **non porté** |
| Création | Type / Type on a Path | texte | – | T | (C) | Lettrage (fenêtre) | barre gauche | texte sur chemin non porté |
| Attributs | pastille « diagonale rouge » | **fil de la sélection** (état « aucun »), ce n'est pas un outil (Hyp. réfutée) | aucun / une couleur / mélangé | – | `threads::paint_none`, `SelThread::None` (C) | couvert par la section Fils | Fils | – |
| Broderie | Fill, Satin, Run, Contour, Blanket, Appliqué, Meander, Ripple, Cross, Tartan | type de point d'un objet | voir § 2 | F, S, R, C, X (menu) | `editor/objects.rs::ALL_KINDS`, `params.rs::parse_part` (C) | **ajouté** : 10 tuiles et leurs paramètres | Points | fait (passage par le binaire) |
| Broderie | Motif, Manual, Photo | motif répété, points manuels, photo | – | – | (C) | Manual ≈ édition des points | – | non portés |
| Commandes | Undo / Redo | instantanés du document, 200 pas, un pas par geste | – | ⌘Z / ⇧⌘Z | `editor/history.rs` (C) | **ajouté** : instantanés, 200 pas | toute la page | fait |
| Commandes | Duplicate | copie décalée de 3 mm | – | (sans raccourci) | `DUPLICATE_OFFSET` (C) | **ajouté** | barre d'actions | fait (⌘D quand la vue a le focus) |
| Commandes | Flip H / V | symétrie autour du centre de la boîte | – | – | `layout_panel` (C) | Miroir **corrigé** : symétrie autour du centre de la sélection | barre d'actions + Transformation | fait |
| Commandes | Rotate Left / Right 90°, Rotate… | – | – | – | `commands.rs::menus` (C) | **ajouté** | menu Rotation + Transformation | fait |
| Commandes | Center in Hoop / Fit to Hoop | – | – | – | (C) | Centrer existant | barre d'actions | ajustement au cadre non porté |
| Ordre | Sew First / Earlier / Later / Last (= empilement) | une seule liste | – | ⇧⌘[ ⌘[ ⌘] ⇧⌘] | (C) | **ajouté** : ↑ / ↓ et raccourcis | Objets | fait |
| Ordre | Group Colors | ordre glouton qui minimise les changements **en respectant les chevauchements** | marge 0,5 mm | – | `design.rs::fewest_changes` (C) | **porté** (`transform.fewest_changes`, sur les boîtes englobantes) | Fils | fait |
| Opérations | Pathfinder, Offset, Simplify, Round Corners, Clean Up, Effects (7) | géométrie vectorielle | – | ⌘4… | `document/pathfinder.rs`, `cleanup.rs`, `distort.rs` (C) | absent | – | **non porté** : moteur vectoriel requis |
| Opérations | Align / Distribute | – | – | – | seulement en outil agent (`agent.rs:6247`) | absent | – | exclu (absent de l'interface de Zigzag) |
| Document | voir § 3 | | | | | | Document | |

## 2. Types de point (section Points)

Les jetons sont ceux de `src/params.rs::parse_part`. Ils sont écrits dans l'`id` de chaque forme du SVG envoyé au binaire. Chaque type a été testé sur un rectangle de 30 × 20 mm, et produit des points.

| Type (tuile) | Jetons exposés | Remarques |
|---|---|---|
| Remplissage (`fill`) | `a` angle, `s` espacement, `l` longueur, `pc` compensation | – |
| Satin (`satin`) | `s` densité, `pc`, `ul` sous-couche (none / center / contour / zigzag) | sur une forme large, le binaire se replie sur le remplissage ; vraies colonnes seulement sur des formes étroites |
| Point droit (`run`) | `l`, `r` passages (1 / 3) | – |
| Contour (`contour`) | `spiral` (anneaux / spirale), `s`, `l` | – |
| Feston (`blanket`) | `s`, `w` dent | – |
| Appliqué (`applique`) | `w` couverture, `s` | ajoute des changements de couleur (placement, fixation) |
| Méandre (`meander`) | `s` | `l` n'a aucun effet dans le binaire : non exposé |
| Ondulation (`ripple`) | `spiral`, `s`, `l` | – |
| Point de croix (`cross`) | `cell` | – |
| Tartan (`tartan`) | `a`, `s` | sans bandes définies, le binaire choisit ses propres fils |

Il faut une source vectorielle (import d'image ou de SVG, lettrage). Pour un fichier de points, les tuiles sont désactivées avec une explication. Sans le binaire, seul Remplissage reste actif, car le moteur interne ignore le type.

## 3. Réglages du document

| Réglage | Sens exact (code) | Effet | Implémentation |
|---|---|---|---|
| Tissu | 8 préréglages de `params.rs::FABRICS` | génération des points | `--fabric` |
| Cadre | `editor/machines.rs::HOOPS` | affichage et vérification | combo existant, déplacé |
| Supprimer les chevauchements | ne pas remplir sous ce qui est recouvert (marge 0,5 mm) | génération | dans un même objet seulement (`--keep-overlaps` quand décoché). Entre objets, il faudrait calculer la page entière : non porté |
| **Ordre casquette** (Cap order, `hat_order`) | ordre topologique glouton : moins de changements de couleur, puis du centre vers l'extérieur, puis de bas en haut (`design.rs::sew_order`, l.4086) ; rangs de bas en haut | ordre de couture et génération | `transform.cap_order` (ordre des objets) + `--hat` (rangs). Fige l'ordre des objets |
| Relier les sauts ≤ X mm | `connect=` dans `data-zigzag` : relie la fin d'un tracé au début du suivant au lieu de couper | routage | dans un objet seulement. La distance se mesure entre la fin d'un tracé et le début du suivant, pas entre les formes |
| Fond d'aperçu (`cloth`) | couleur du tissu dans l'aperçu | affichage seul | fond du cadre ; enregistré dans le `.atelier` |

## 4. Rotation

- **Pivot** : centre de la boîte englobante de l'union des objets sélectionnés et non verrouillés, comme dans Zigzag (`layout.rs::begin_drag`). Les objets verrouillés ne bougent pas.
- **Convention** : un angle positif tourne dans le sens horaire à l'écran (Y vers le bas). Les angles sont ramenés dans ]-180, 180].
- **Canevas** (outil R / ⇧R) :
  - degrés entiers, ⇧ = pas de 45° ;
  - l'aperçu est une transformation des items, le document n'est pas modifié pendant le geste ;
  - Échap annule ;
  - un clic sans glisser (moins de 3 px) place le pivot à cet endroit (badge « Pivot », remis à zéro au changement de sélection ou d'outil) : les glissés suivants tournent autour ;
  - Option maintenu au relâchement : l'original reste, une copie pivotée est ajoutée (chemin de Dupliquer) ;
  - au relâchement, une seule entrée d'historique.
- **Numérique** :
  - « Faire pivoter de » s'applique à un groupe, avec −90° / +90° ;
  - l'angle absolu n'est proposé que pour un objet seul.
- **Objets déjà transformés** : l'angle s'ajoute, et le décalage tourne autour du pivot. Le calcul est exact aussi en miroir, car `transformed()` applique miroir → rotation → translation. Au passage, un bug a été corrigé : la translation était auparavant tournée avec l'objet.
- **Points** : pas de recalcul. Une rotation rigide des points est exacte. L'export aplatit avec `transformed()`, et l'aperçu correspond donc au résultat.

## 5. Panneau d'actions

`ActionBar` (`ui/atelier/actions.py`) se trouve dans l'en-tête de la fenêtre.

- **Ajouts** : menu Rotation (outil, 90° à gauche ou à droite, « Angle précis… » qui ouvre la section Transformation), Dupliquer, Enregistrer et Enregistrer sous (`.atelier`).
- **Changements** :
  - le champ d'angle seul est retiré : l'angle se règle dans Transformation ;
  - les actions de sélection sont désactivées quand rien n'est sélectionné.

## 6. Non porté ou différé

- **Outils de tracé** (plume, pinceau, formes, Shape Builder), Pathfinder, effets, texte sur chemin, vectorisation du texte : nos objets ne sont pas des tracés éditables. Il faudrait porter un moteur vectoriel.
- **Divers** : lasso libre, copier/coller de réglages, outil d'angle de remplissage au canevas, Transform Again. Portés : pipette (E), pivot cliqué et copie Alt de l'outil Rotate.
- **Mise à l'échelle groupée** : portée (L/H autour du centre de l'union, tout ou rien) ; reste l'ajustement au cadre.
- **Moteur de page** : suppression des chevauchements entre objets, liaison des sauts entre objets.
- **Types** Manual et Photo (Motif : porté le 2026-12-23, voir § 8).

## 7. Manques classés (audit du 2026-12-17)

État après la session du 2026-12-17 : performances, pied sur une ligne et L5a livrés ; les lots Calques / Séquence / inspecteur ont été livrés par une autre session le même jour.

| Priorité | Manque | État | Suite |
|---|---|---|---|
| Bloquant | Lenteurs (sélection, édition, annulation, grille, vignettes) | **fait** (bench : sélection 414 → 8 ms, annuler 1 957 → 230 ms) | – |
| Bloquant | Objet tracé éditable (`PathSource`) | **fait** (L5a) | – |
| Important | Pied ZigZag (lecteur, stats, Problèmes, zoom en %, priorités de largeur) | **fait** | niveaux de gravité multiples non portés |
| Important | Formes et Pathfinder de base | **fait** (Réunir, Soustraire, Intersection, Exclure) | Diviser, Détourage, Fusion, Recadrer, Contour, Soustraction arrière, Répéter : masqués |
| Important | Séquence, Fils, Point, Transformation, Document, », ≡, toast | **fait** (autre session) | proportions libres non portées |
| Secondaire | Plume, courbure, colonne satin, ancres, lasso | absent | L5b |
| Secondaire | Pinceau, gommes, Shape Builder, angle de remplissage | absent | L5c |
| Secondaire | Menu Tracé, 7 effets, menu Texte, texte curviligne | absent | L5d, L5e |
| Secondaire | Types Manuel / Photo, Transform Again, Grouper, unités in / pt / px | absent (Motif : **fait**, § 8) | backlog |
| Secondaire | Moteur de page (chevauchements et sauts entre objets) | partiel | backlog |

## 8. Portages du 2026-12-23 (moteur 0.1.27)

| Fonction ZigZag | Dans l'Atelier | Différence |
|---|---|---|
| View › Density Map | Présentation › « Carte de densité » (jaune / rouge) | seuil jaune = 12 mm de fil par mm² (déjà utilisé par l'alerte d'accumulation) ; rouge à 1,5 × (déduit) ; lissage [1 2 1] |
| Test swatch d'une partie | Fichier › Exporter › « Exporter une zone test… » | seulement la sélection ; le modèle n'est pas marqué enregistré |
| Pattern Fill (type `motif`) | tuile et menu « Remplissage à motif » : 48 motifs de départ + disposition | motifs repris de `src/document/patterns.rs` (Apache-2.0) ; pas de motif dessiné par l'utilisateur ni de taille de tuile |
| Gabarit imprimable | Fichier › Exporter › « Gabarit à imprimer (PDF)… » | taille réelle, croix au centre du motif, cadre, barre de 5 cm, pages multiples |
| Live Paint (pot de peinture) | outil « Pot de peinture » (groupe Pipette) | zones bornées par les objets tracés seulement (pas les lettrages ni les images vectorisées) |

Écarté : les 29 tailles de cadres Mighty Hoop (cadres magnétiques de machines professionnelles, inutilisables sur la B 570 QE).

**Écosystème ZigZag écarté** : puce agent / MCP et correction par l'agent, puce machine Skitch (l'envoi reste dans le dock Relais de l'application), bouton de mise à jour ZigZag, comptes et cloud, ancrage gauche / flottant des panneaux. **Adapté** : Problèmes (contrôles de l'application), durée (`estimate_seconds`), menu Aide (liens de l'application, backlog).
