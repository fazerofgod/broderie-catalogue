# Référence : guide des outils ZigZag (zigzag.diy)

Pages lues le 2026-12-16 :
- https://zigzag.diy/guides/tools/ (ZigZag 0.1.18)
- https://zigzag.diy/guides/getting-started/ (0.1.12)
- https://zigzag.diy/guides/issues/ (0.1.21)

Le guide ne décrit pas le détail des sous-menus Tracé, Pathfinder, Distorsion, Trajet du fil, Diviser en colonnes, Appliqué et Échantillons. Pour ces sous-menus, la référence est le code source au commit `c25a726` (voir `docs/atelier-zigzag-parite.md`).

## Outils (touche : comportement, puis modificateurs)

Noms français, raccourcis et instructions de l'Atelier : voir `docs/atelier-interface.md` (§ 2, table des outils). Plan du moteur vectoriel : `docs/atelier-moteur-vectoriel.md`.

### Sélection et navigation
- **Select (V)** : déplace, redimensionne et fait pivoter des objets entiers. Pour pivoter, on tire une poignée de coin ou on se place juste à l'extérieur d'un coin.
  - Shift-clic : ajoute ou retire un objet de la sélection.
  - Double-clic : entre dans un groupe, édite le texte du lettrage, ou édite les points d'un autre objet.
- **Direct Selection (A)** : édite les points un par un, et montre les points d'aiguille.
  - Shift : ajoute à la sélection de points.
  - Tirer un segment le déplace.
  - Case « Underlay » : permet d'éditer aussi la sous-couche.
- **Lasso (Q)**, dans le menu de Direct Selection : Shift ajoute, Option retire. N'attraper qu'une partie d'un objet sélectionne seulement les points pris.
- **Hand (H)** : déplace la vue. Espace maintenu fait la même chose avec n'importe quel outil.

### Tracé (menu Pen)
- **Pen (P)** :
  - un clic pose un coin, un clic-glissé pose une courbe ;
  - un clic sur le premier point ferme le tracé ; Retour ou Échap le laisse ouvert ;
  - un clic sur le contour d'un tracé sélectionné ajoute un point.
- **Curvature (⇧`)** : Option-clic pose un coin. Un double-clic sur un point le fait passer de lisse à coin, et inversement.
- **Satin Column (⇧P)** : pose les bords du satin deux par deux (« barreaux »). Sur Mac :
  - clic = point courbe ;
  - Option-clic ou Ctrl-clic = coin ;
  - clic droit ou Retour = fin de la colonne.
- **Add Anchor (+)**, **Delete Anchor (−)** : ajoutent ou retirent un point.
- **Anchor Point (⇧C)** : clic sur un point lisse pour en faire un coin ; tirer un coin fait sortir ses poignées ; tirer un segment le courbe.

### Pinceau (menu Brush)
- **Brush (B)** : trait à main levée, lissé, brodé en satin ou en point droit. Largeur et type de point se règlent dans la barre au-dessus du canevas. Finir là où on a commencé ferme la forme.
- **Blob Brush (⇧B)** : peint une forme pleine ; [ et ] changent la taille. Peindre sur un remplissage du même fil fusionne les deux.
- **Smooth** : lisse un tracé.
- **Path Eraser** : efface la partie d'un tracé sur laquelle on frotte.
- **Join** : relie deux extrémités ouvertes.

### Formes
- **Shapes (M)** : Rectangle (M), Ellipse (L), Polygon, Star, Line (\\).
  - Option : trace depuis le centre ; Shift : carré ou cercle.
  - ↑ et ↓ : ajoutent ou retirent des côtés ou des branches pendant le tracé.
  - Clic sans glisser : saisie d'une taille exacte.

### Construction (menu Shape Builder)
- **Shape Builder (⇧M)** : tirer à travers des formes qui se chevauchent les réunit. Un clic isole une partie ; Option-glisser retire une partie.
- **Eraser (⇧E)** : efface la zone frottée ; [ et ] changent la taille ; Option dessine un cadre.
- **Scissors** : coupe une ligne en deux (le second morceau est brodé juste après), ou ouvre une forme fermée.
- **Knife (K)** : coupe une forme pleine en deux. Option au départ : coupe droite.

### Transformation
- **Rotate (⇧R)** :
  - glisser fait pivoter autour du centre ; Shift par pas de 45° ;
  - un clic préalable déplace le pivot ;
  - Option au relâchement garde l'original et ajoute une copie pivotée ; ⌘D répète la copie ;
  - double-clic sur l'outil : angle exact.
- **Fill Angle (G)** : glisser à travers un remplissage règle le sens des rangs.
  - La ligne a un point à chaque bout et un au milieu ; tirer le point du milieu courbe les rangs.
  - Un clic sur la ligne ajoute un point ; Shift par pas de 15° ; Échap termine.

### Mesure et attributs
- **Eyedropper (E)** : copie sur la sélection le fil et les réglages de point d'un autre objet. Shift : couleur seule ; Option : copie dans l'autre sens.
- **Measure (I)** : affiche distance, angle et L/H. Shift par pas de 45° ; les extrémités s'aimantent.

### Texte
- **Type (T)** : clic puis frappe ; Retour change de ligne, Échap termine. Garder des lettres d'au moins 5 mm.
- **Type on a Path** : texte le long d'un tracé.
  - Des crochets délimitent la portion du tracé occupée par le texte.
  - Le crochet du milieu fait glisser le texte ; tirer à travers le tracé le fait passer de l'autre côté.

## Types de point (touche)
Fill (F), Satin (S), Run (R ; option Triple), Contour Fill (C), Blanket, Appliqué, Meander Fill, Ripple Fill, Cross-Stitch, Tartan, Motif Fill (Object › Use as Motif), Manual Stitches, Don't Stitch (X).

| Type | Ce qu'il fait |
|---|---|
| Appliqué | point de placement, arrêt pour poser le tissu, fixation, arrêt pour couper, puis bordure en satin |
| Satin | jusqu'à environ 10 mm de large ; passe en rangs au-delà d'environ 8 mm ; au-dessus de 7 mm, Auto split est conseillé |
| Manual Stitches | chaque point du tracé est un point d'aiguille |

Le guide « Getting Started » parle de 11 types, alors que la page des outils en liste 13.

## Menus documentés
| Menu | Commandes |
|---|---|
| File | Save ⌘S, Open… (PES, DST, EXP, JEF, VP3, SVG), Place…, Export (PES, DST, EXP, JEF, VP3), Send to Skitch…, Print Worksheet… |
| Edit | Undo ⌘Z ; ⌘D répète la copie |
| Object | Stitch Type, Edit Stitches, Discard Stitch Edits, Use as Motif, Center in Hoop, Simplify Design… (option Connect), Path › Clean Up… |
| View | Density Map (jaune = épais, rouge = trop de fil), Editable Stitch Direction, Editable Connections (désactivées, le pointeur passe au travers) |
| Window | panneaux Document, Stitch, Layers, Lettering |
| Help | Contact Support…, Report an Issue…, Getting Started, Tools Glossary |

Hors menus :
- **Lecture** : Espace, ou le bouton lecture de la barre d'état.
- **Problèmes** : bouton Fix, annulable par ⌘Z ; Hide All.
- **Agent** : ⌘K.
