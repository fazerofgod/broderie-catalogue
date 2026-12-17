# Atelier : structure de l'interface

Ce document décrit ce que fait le code aujourd'hui. Les sources sont citées entre parenthèses. Ce qui n'a pas pu être vérifié est marqué « à vérifier » ou rangé dans la dernière section.

Référence de comportement : ZigZag (`docs/zigzag-guide-outils.md`, `docs/atelier-zigzag-parite.md`). Suivi : `docs/atelier-backlog.md`. Moteur vectoriel (L5) : `docs/atelier-moteur-vectoriel.md`.

Règle de l'application : un outil ou une commande qui ne fonctionne pas encore reste **masqué**. Il est marqué « L5 » dans les tableaux ci-dessous.

## 1. Barre gauche (`ui/atelier/toolbar.py`)

De haut en bas :
- **Zone des outils** : un bouton par groupe disponible.
- **Séparateur**, puis **Ajuster à la fenêtre** (⌘0). C'est une action, pas un outil.
- **Zone basse** : nombre de points, puis pastille du fil.

### Groupes
- Un groupe = un bouton de 40 px. Sa face est le dernier outil choisi dans le groupe.
- Un groupe de plusieurs outils affiche un **petit triangle** en bas à droite.
- Ouvrir le menu du groupe : **appui maintenu 300 ms** (`HOLD_MS`) ou **clic droit**. Le menu liste « Outil <nom> (raccourci) ».
- Choisir dans le menu active l'outil et en fait la face du bouton.
- Un appui qui a ouvert le menu ne déclenche pas de clic.
- Seuls les outils `available` sont affichés. Un groupe sans outil disponible n'apparaît pas.

Groupes visibles aujourd'hui :
- Sélection (1 outil) ;
- Sélection directe (1 outil : Lasso est masqué, donc pas de triangle) ;
- Main (1 outil) ;
- Rotation (1 outil) ;
- Pipette et Mesure (2 outils, triangle) ;
- Texte (1 outil, c'est une action : elle ouvre la fenêtre de lettrage) ;
- Zoom (1 outil).

### Nombre de points
Texte sous la zone des outils : points du motif, ou de la sélection (« Points du motif / de la sélection » en infobulle).

### Pastille de fil
- Disque de 30 px. Couleur du fil de la sélection.
- Aucun fil : disque vide barré d'une diagonale. Fils mélangés : deux demi-teintes.
- Infobulle dynamique :
  - rien de sélectionné : « Sélectionnez des calques pour définir la couleur de leur fil » ;
  - un fil : « Fil : <nom> · cliquez pour changer » ;
  - plusieurs : « Fils mélangés · cliquez pour changer ».
- Un clic ouvre le sélecteur de fil (§ 8).

## 2. Table des outils

Une seule table : `tool_specs()` (`ui/atelier/toolbar.py`). Elle déclare 32 entrées. 8 sont disponibles. Les autres dépendent du moteur vectoriel (« L5 »).

Colonnes :
- **Badge** : badge du curseur (§ 4). « flèche » et « main » sont des curseurs Qt natifs. « — » : icône de l'outil seule. « + − = ^ » : signe tracé en bas à droite. « croix » : traits en croix. « cercle » : cercle centré.
- **Dispo** : oui, ou « L5 » (masqué).
- Les instructions sont celles du bandeau (§ 5), reprises du code.

| Outil | Groupe | Raccourci | Badge | Instruction FR | Dispo |
|---|---|---|---|---|---|
| Sélection | select | V | flèche | Cliquez ou faites glisser pour sélectionner · Maj ajoute ou retire · glissez pour déplacer | oui |
| Sélection directe | direct | A | — | Cliquez un point pour le modifier · Maj ajoute à la sélection de points | oui |
| Lasso | direct | Q | croix | Entourez des points ou des objets pour les sélectionner · Maj ajoute · Option retire | L5 |
| Main | hand | H | main | Faites glisser pour déplacer la vue · Espace avec n'importe quel outil | oui |
| Plume | pen | P | croix | Cliquez des points pour tracer une ligne · double-clic pour terminer | L5 |
| Courbure | pen | Shift+` | ^ | Cliquez des points : la courbe passe par eux · Option-clic pour un angle | L5 |
| Colonne satin | pen | Shift+P | = | Cliquez sur un bord de la colonne, puis sur l'autre : chaque paire est un point en travers | L5 |
| Ajout d'ancre | pen | + | + | Cliquez sur le contour d'un tracé pour ajouter un point · Option supprime des points à la place | L5 |
| Suppression d'ancre | pen | - | − | Cliquez sur un point pour le supprimer · Option ajoute des points à la place | L5 |
| Point d'ancrage | pen | Shift+C | ^ | Cliquez sur une forme pour modifier ses points | L5 |
| Pinceau | brush | B | cercle | Peignez une ligne : elle est lissée et brodée en satin (ou en point droit) · terminez là où vous avez commencé pour la fermer · Option pour une ligne droite (Maj : par pas de 45°) | L5 |
| Crayon | brush | (aucun) | croix | Dessinez une forme à main levée : elle est lissée et remplie, et fermée si vous ne la fermez pas · Option pour une ligne droite | L5 |
| Forme de tache | brush | Shift+B | cercle | Peignez une forme remplie : elle se joint aux remplissages du même fil qu'elle touche · [ et ] règlent la taille du pinceau | L5 |
| Arrondi | brush | (aucun) | cercle | Faites glisser le long d'un tracé sélectionné pour le lisser : moins de points, des courbes plus douces · recommencez pour lisser davantage | L5 |
| Gomme de tracé | brush | (aucun) | cercle | Faites glisser sur un tracé sélectionné pour en effacer cette partie | L5 |
| Joindre | brush | (aucun) | = | Frottez entre deux extrémités ouvertes pour les joindre (tracés sélectionnés, ou n'importe lesquels) · les deux extrémités d'un même tracé ouvert le ferment | L5 |
| Rectangle | shapes | M | croix | Faites glisser pour tracer · Option : depuis le centre · Maj : carré, cercle, vertical ou à 45° · flèches pendant le glissement : côtés ou branches · cliquez pour saisir une taille | L5a (disponible) |
| Ellipse | shapes | L | croix | idem Rectangle | L5a (disponible) |
| Polygone | shapes | (aucun) | croix | idem Rectangle | L5a (disponible) |
| Étoile | shapes | (aucun) | croix | idem Rectangle | L5a (disponible) |
| Ligne | shapes | \ | croix | idem Rectangle | L5a (disponible) |
| Concepteur de formes | shape-edit | Shift+M | + | Sélectionnez d'abord des formes qui se chevauchent (V), puis faites glisser sur leurs parties ici | L5 |
| Gomme | shape-edit | Shift+E | cercle | Faites glisser sur ce qu'il faut effacer · Option pour un rectangle (Maj : un carré) · [ et ] changent la taille | L5 |
| Ciseaux | shape-edit | (aucun) | croix | Cliquez sur une ligne pour la couper en deux, ou sur le contour d'une forme pour l'ouvrir à cet endroit | L5 |
| Cutter | shape-edit | K | croix | Tracez une coupe en travers d'une forme remplie · Option pour une coupe droite (Maj : par pas de 45°) | L5 |
| Rotation | rotate | Shift+R | — | Faites glisser pour pivoter · cliquez pour placer le pivot · Option au relâchement : copie pivotée | oui |
| Angle de remplissage | fill-angle | G | croix | Sélectionnez un objet Remplissage, puis faites glisser pour définir le sens de ses points | L5 |
| Pipette | pick | E | croix | Cliquez sur un objet pour donner à la sélection son fil et ses réglages de point · Option-clic pour lui donner ceux de la sélection · Maj-clic pour le fil seul | oui |
| Mesure | pick | I | croix | Faites glisser pour mesurer · Maj : par pas de 45° | oui |
| Texte (lettrage) | text | T | — | Cliquez pour ajouter un lettrage | oui |
| Texte curviligne | text | (aucun) | — | Cliquez sur un tracé pour y écrire du texte | L5 |
| Zoom | zoom | Z | + | Cliquez pour agrandir · Option pour réduire | oui |

Remarques :
- Rectangle, Ellipse, Polygone, Étoile et Ligne partagent le même texte d'instruction.
- Les entrées masquées sont dans la table pour que la table de données soit prête. Elles n'ont ni outil ni barre flottante dans l'application (§ 12).
- Les instructions EN sont dans `core/locales/en_atelier.py` (à vérifier : correspondance complète des 32 textes).

## 3. Infobulles (`ui/widgets/tooltip.py`)

- Les widgets de l'Atelier portent la propriété `tooltip_delay_ms = 2000` (`TIP_DELAY_MS` dans `toolbar.py`). Le filtre global de `tooltip.py` la lit. Elle remplace le délai du système pour ce widget.
- Widgets concernés : boutons de groupe, pastille de fil, « Ajuster à la fenêtre », commutateur d'affichage de la barre d'état (Formes, Fil, Lignes de points), boutons de la barre des tâches contextuelle.
- Le délai effectif est 2000 ms moins le délai de réveil du style Qt (`SH_ToolTip_WakeUpDelay`). Il est donc proche de 2 s sans l'atteindre exactement (à vérifier à l'écran).
- Texte d'un bouton d'outil : « Nom (raccourci) », ou « Nom » sans raccourci.
- L'infobulle est annulée quand :
  - le pointeur quitte le widget (`Leave`, `Hide`, `FocusOut`) ;
  - on clique (`MouseButtonPress`, double-clic) ;
  - on tourne la molette, on appuie sur une touche, la fenêtre perd le focus ou se ferme ;
  - le menu d'un groupe d'outils s'ouvre (`QMenu.aboutToShow` relié à `tooltip.hide_text`).

## 4. Curseurs et modificateurs (`ui/atelier/cursors.py`, `scene.py`)

- `cursor_for(outil, modificateurs, jetons)` fabrique un curseur de 32 px : icône de l'outil (couleur du thème) et badge d'accentuation.
- Les curseurs sont gardés en cache par (outil, badge, thème).
- Curseurs natifs : Sélection = flèche ; Main = main ouverte (Qt la ferme pendant le glisser).
- Sélection directe : l'icône est la flèche creuse de Sélection.
- Modificateurs :
  - **Espace** maintenu : curseur et comportement de la main, avec n'importe quel outil ;
  - **Option (Alt)** sur Zoom : le badge devient « − » (c'est le seul outil qui change de badge) ;
  - Option et Maj sur les autres outils changent le comportement du geste (voir les instructions), pas le curseur.
- Les touches sont suivies par `keyPressEvent` / `keyReleaseEvent` de la vue (`_track_alt`).
- Un appui sur Option ou Espace perdu à la perte du focus est remis à zéro (`scene.py` ~499).

## 5. Bandeau d'instructions (`ui/atelier/hint.py`)

- Barre flottante au bas du canevas, centrée, 760 px au plus. Elle ne déplace jamais la mise en page ; le texte laisse passer la souris.
- Deux lignes : l'**instruction de l'outil actif**, puis l'**explication de la sélection** (`selection_line`), pédagogique :
  - rien : « La sélection désigne ce que modifient le type de point, la transformation, l'ordre de broderie et les actions rapides · cliquez un objet ou faites glisser pour en entourer plusieurs » ;
  - plusieurs : « N objets : les réglages s'appliquent à tous · Maj-clic retire · ⌘A tout sélectionner » ;
  - un : « 1 objet : <type> · fil <nom> · Point et Transformation s'appliquent à lui · Maj-clic ajoute » (« fichier de points » si l'objet n'a pas de type).
- **Toast de sélection** : la 2ᵉ ligne porte deux boutons. **×** la masque jusqu'au prochain changement de sélection. **Ne plus afficher** règle `atelier_hint_selection` à faux (la ligne ne revient plus) ; elle revient quand on réactive Présentation › Instructions de l'outil. Seuls ces deux boutons captent la souris. Échap ne désélectionne pas (aucun raccourci de ce type n'existe) : il n'est donc pas cité.
- Pipette sans sélection : « Sélectionnez d'abord l'objet à modifier, puis cliquez sur la source ».
- Les segments qui parlent d'Option ou de Maj passent en gras quand la touche est maintenue.
- Fondu d'environ 150 ms. Disparaît seule après 4 s (`HINT_MS`).
- Le même texte ne réapparaît pas tant qu'il n'a pas changé.
- Masqué pendant un geste, et quand l'outil n'a pas d'instruction.
- Activable dans **Présentation › Instructions de l'outil** (réglage `atelier_hints`, activé par défaut).

## 6. Barre d'état (`ui/atelier/statusbar.py`)

Une seule ligne, comme la barre d'état de ZigZag, de gauche à droite :
- **lecture** (`timeline.py`, intégrée) : couleur précédente, lecture/pause, couleur suivante, frise compacte (220 px au plus, fine au repos, pleine hauteur au survol ou en lecture), compteur « position / total » en chasse fixe (largeur calculée sur la plus grande valeur), vitesse, arrêt ;
- un commutateur exclusif **Formes | Fil | Lignes de points** (styles « viewswitch » / « viewbtn » du nuancier), toujours visible et jamais tronqué (le message et les statistiques cèdent d'abord). Source unique : `page.prefs["view_mode"]` (réglage `atelier_view_mode`, défaut « lines »), appliqué par `page.set_view_mode` à la vue, aux commandes du menu Présentation (groupe exclusif) et au commutateur. Il ne change que l'affichage, jamais le modèle. Tab le focalise, flèches gauche/droite changent de segment ; ⌘Y fait défiler Formes → Fil → Lignes ;
- message d'historique (« Action annulée. », libellé de l'action…) : prend la largeur restante, coupé par « … », texte complet en infobulle ; il n'est plus effacé automatiquement ;
- statistiques « L × H mm · N couleurs · N coupes · ~durée » (L × H en cm si l'unité est cm) ; l'infobulle donne tout, nombre de points compris ;
- « Calcul… » pendant un recalcul en arrière-plan (§ 11), réduit à « ⟳ » quand la place manque ;
- **zoom** en pourcentage, 100 % = taille réelle à l'écran (px par mm déduits de `QScreen.physicalSize`, 96 ppp à défaut). Valeurs : Ajuster, 25, 50, 100, 200, 400, 800 % ; saisie libre (« 150 », « 150 % »), bornée à `SCALE_MIN`–`SCALE_MAX` ;
- **unité** mm / cm, même réglage que Document › Affichage ;
- **Problèmes** (`problems.py`), tout à droite : icône d'avertissement et nombre, coche si rien à signaler. Le menu liste « Fil accumulé sur X mm² » et « Hors du cadre » ; un clic sélectionne l'objet, l'infobulle explique la cause et le remède. « Résoudre » : espacement ×1,25 (objets vectoriels dont le type a un espacement) ou centrage dans le cadre (réduction si l'objet est plus grand), une entrée d'historique.

Largeur insuffisante : la barre ne passe jamais à la ligne. Les statistiques raccourcissent par la fin, puis « Calcul… » devient « ⟳ », puis disparaissent le zoom, l'unité et la vitesse ; le message prend ce qui reste. Lecture, bascules et Problèmes restent toujours visibles.

## 7. Barre des tâches contextuelle (`ui/atelier/taskbar.py`)

Barre flottante sous la sélection.

Contenu, de gauche à droite :
- poignée `⋮⋮` (glisser pour la déplacer) ;
- **type de point** `▼` : menu des 10 types. Désactivé pour un fichier de points ;
- **pastille de fil** (ouvre le sélecteur de fil) ;
- **Sélection directe** ;
- **Rotation** ;
- **Dupliquer** ;
- **•••** (« Plus d'options »).

Menu ••• :
- Masquer la barre des tâches ;
- Épingler la position de la barre (case à cocher) ;
- Réinitialiser la position de la barre.

Comportement :
- Elle apparaît quand il y a une sélection, qu'elle n'est pas masquée et qu'aucun geste n'est en cours.
- Position par défaut : centrée sous la boîte de la sélection, à 8 px. Elle reste dans le canevas.
- Déplacée à la main : la position est mémorisée et la barre ne suit plus la sélection.
- État conservé dans le réglage `atelier_taskbar` : `hidden`, `pinned`, `pos`.
- L'entrée **Présentation › Barre des tâches contextuelle** (cochable) est synchronisée avec « Masquer ».

## 8. Sélecteur de fil (`ui/atelier/thread_picker.py`)

Fenêtre volante (popover) ouverte par la pastille de la barre gauche, celle de la barre des tâches, la section Fils et la fenêtre de lettrage (via `panels.choose_color`).

Contenu :
- **En-tête** : pastille, nom, code hexadécimal, bouton ×.
- **Nuancier** : liste déroulante. Brother en premier, puis les nuanciers installés ou embarqués.
- **Brother** : construit depuis `pyembroidery.EmbThreadPec.get_thread_set()`. La « référence » est le numéro PEC de pyembroidery, **pas** le numéro du catalogue Brother (voir § 12).
- **Recherche** par nom ou référence.
- Bascule **grille / liste** (☰).
- Menu **•••** : trier par nom ou par référence.
- Section repliable **Dans d'autres fils** : le fil le plus proche de la couleur courante dans chaque autre marque, avec ΔE en infobulle.
- Section repliable **Couleur personnalisée** : `QColorDialog` embarqué (pavé, teinte, champ hexadécimal).
- Le nom du dernier fil choisi est gardé par couleur (`CHOSEN`) pour la pastille et la section Fils.

## 9. Panneau droit (`ui/atelier/panels.py`, `sequence.py`, `rows.py`, `sections.py`)

`AtelierPanels` (`panels.py`) : une barre d'onglets **Calques | Séquence** en haut (avec le bouton **»**), puis, dans un `QSplitter` vertical réglable, la liste de l'onglet au-dessus et l'**inspecteur** dessous. L'inspecteur (`SectionsTab`) empile des sections repliables, dans cet ordre : **Point · Transformation · Fils · Pages · Document · Affichage**. Pages est replié par défaut, les autres sont ouverts. L'état ouvert/fermé de chaque section est mémorisé (`atelier_sections`). Sur l'onglet Séquence, l'inspecteur est masqué : l'arbre occupe toute la hauteur (`show_index`).

### Calques (`ObjectsTab`)
- **Ordre** : le dernier cousu est en haut, le premier en bas. Légende : « Ordre de couture : le dernier cousu est en haut, il recouvre les autres ». Glisser-déposer interne pour réordonner ; désactivé avec l'ordre casquette (la liste montre alors l'ordre calculé).
- **Renommer** : double-clic sur le nom, Entrée valide, Échap annule (édition native Qt). Une entrée d'historique « Renommer ».
- **Œil et cadenas** par ligne (`RowDelegate`, `rows.py`). **Option/Alt-clic** : œil = isoler cet objet (ou tout montrer si déjà isolé) ; cadenas = appliquer à tous les autres.
- **⚠ orange** quand `thread_pileup(obj) > 0` ; infobulle « Le fil s'accumule sur X mm² » (`core/atelier/document.py`). Le calcul est mis en cache par objet (points et transformation).
- **Badge de fin** sur la ligne active (la première de la sélection) : ciseaux si `trim_after`, carré d'arrêt si `stop_after`, « -| » si aucun. Un clic ouvre un menu à cases **Couper après** / **Arrêt après** (annulable, « Fin de l'objet »). Défauts : `trim_after` vrai, `stop_after` faux.
- **Pied** : boutons **+ − ↑ ↓** et compteur « N calque(s) ». − actif s'il y a une sélection. ↑ = cousu plus tard (⌘]), ↓ = cousu plus tôt (⌘[) ; ↑ est inactif si la sélection est déjà la dernière cousue, ↓ si elle est la première ; les deux sont inactifs avec l'ordre casquette. ⇧⌘] et ⇧⌘[ : coudre en dernier / en premier.
- Toutes les lignes sont visibles si elles tiennent, défilement au-delà de 12 (`MAX_ROWS`).

### Séquence (`SequenceTab`, `sequence.py`)
- Arbre : un parent numéroté par **bloc de couleur** (œil, pastille, « N nom du fil », points), les objets cousus en enfants (œil, vignette, nom, ⚠, points). Les blocs peuvent se replier.
- **Glisser** un bloc (tous ses objets) ou un objet vers une autre ligne : nouvel ordre de couture, une seule entrée d'historique « Ordre de couture ». Les dépôts sont ignorés avec l'ordre casquette.
- **Clic sur la pastille** d'un bloc : change le fil du bloc (sélecteur de fil, § 8). L'œil d'un bloc masque ou montre tous ses objets. Un clic sur un bloc sélectionne ses objets.
- **Pied** : « N bloc(s) de couleur · N coupe(s) » (coupes = `metrics()["trims"]`), plus + − ↑ ↓. Ici ↑ = cousu plus tôt, l'inverse de Calques (l'état vient des boutons de Calques).

### Point (`PointsSection`, `sections.py`)
- **13 tuiles** (`TILE_KINDS`, `core/atelier/digitize/params.py`) : Remplissage, Satin, Point droit, Contour, Ondulation, Point de feston, Appliqué, Méandre, Point de croix, Tartan, puis Remplissage à motif, Couching et Manuel.
- Ces trois derniers (`DISPLAY_ONLY`, `UNAVAILABLE`) sont **grisés**, infobulle « Pas encore disponible ». Ils sont affichés seulement : jamais appliqués, jamais dans `KINDS` (moteur, fichiers, menus : 10 types).
- Les autres tuiles restent désactivées sans sélection, pour un fichier de points, ou sans le moteur ZigZag (sauf Remplissage). Le formulaire des réglages dépend du type.
- **Bandeau** « ⓘ Le fil s'accumule sur X mm² » : somme de `thread_pileup` sur la sélection, visible si > 0. Seuil : 12 mm de fil par cellule de 1 mm² (seuil « jaune » de la Density Map de ZigZag ; taille de cellule **déduite, à calibrer**). `DENSITY_MAX` n'existe plus.
- **Valeurs par défaut** : efface les réglages modifiés du type.

### Transformation (`PropertiesTab`, `panels.py`)
- **Origine à 9 points** (grille 3 × 3, mémorisée dans `atelier_origin`, 4 = centre) : X, Y, largeur et hauteur se lisent et s'appliquent par rapport à ce point.
- **Proportions** : la case reste cochée et inactive. `StitchObject.scale` est un facteur unique : une échelle non uniforme demande un changement de modèle (backlog). Largeur, hauteur et échelle changent ensemble. Un fichier de points est limité à ±20 % (avertissement affiché).
- **Faire pivoter de** + bouton **Appliquer** (comme Entrée) ; boutons rapides −90° et +90°.
- Menu **Cadre** : *Centrer dans le cadre* ; *Ajuster au cadre* (mise à l'échelle proportionnelle pour tenir dans le cadre avec une marge de 2 mm, `FRAME_MARGIN`, puis centrage ; refusé au-delà de ±20 % pour un fichier de points).
- Menu **Symétrie** : H et V.

### Fils (`ThreadsSection`)
- Une ligne par fil : pastille, nom, « N objet(s) », points, et le fil le plus proche de la marque par défaut.
- **Clic sur la ligne** : sélectionne les objets de ce fil (« Sélectionner N objet(s) brodé(s) avec ce fil »). **Clic sur la pastille** : change le fil partout.
- Note « Ce fichier n'embarque pas de palette : les couleurs affichées sont des couleurs de substitution » quand `doc.substitute_colors` : source `.exp` ou `.dst` ouverte sans palette du catalogue (`core/atelier/io.py`). Le fichier INF d'une EXP n'est pas lu.
- Bouton **Regrouper les couleurs** (désactivé avec l'ordre casquette).

### Document (`DocumentSection`)
- **Machine** (lecture seule + « Réglages… »), **Tissu**, **Cadre**.
- **Point min.** : 0,1 à 1 mm, transmis à ZigZag par `--min-stitch`.
- **Broder sur le remplissage** : `--over-sewn` (« Sew over fill » de ZigZag, réglage Travel : déplacements brodés « over the fill already there »). L'effet exact sur le nombre de coupes n'est pas documenté.
- Supprimer les chevauchements, Ordre casquette, Relier les sauts jusqu'à, **Aperçu sur** (couleur du tissu dans l'aperçu, affichage seulement).
- Un objet dont la coupe ou l'arrêt n'est pas par défaut fait retomber `convert_page` sur la conversion par objet : la suppression des chevauchements **entre objets** est alors perdue (§ 11).
- **Affichage** (section distincte) : molette (zoomer ou faire défiler), unité (mm, cm), grille, sauts, points d'aiguille.

### » : colonne d'icônes (`AtelierPanels.set_strip`)
- Le bouton **»** (à droite des onglets) replie le panneau en colonne de **40 px** (`STRIP_W`), une icône par entrée : Calques, Séquence, Point, Transformation, Fils, Document. Réglage `atelier_panel_strip`. **«** déplie. `_sync_right_width` (`ui/main_window.py`) ramène le panneau droit à 40 px et le rend à sa largeur normale.
- Un clic sur une icône ouvre un **volet volant** (`_Popup`) à gauche de la colonne ; le widget de la section y est déplacé le temps du volet (une section repliée est ouverte le temps du volet). Il se ferme au clic extérieur ou sur Échap.

### ≡ : menu des panneaux
Bouton sur l'en-tête de la section Point : **Tout replier**, **Tout déplier**, **Réinitialiser les panneaux** (déplie tout, vide `atelier_sections`, quitte la colonne d'icônes, remet le séparateur à égalité). La même action « Réinitialiser les panneaux » est dans le menu Fenêtre de l'Atelier (`ui/atelier/menus.py`). Le menu de ZigZag (Dock gauche / droite / flottant) n'est pas repris (§ 12).

## 10. Barre de menus (`ui/main_window.py`, `ui/atelier/commands.py`)

Les commandes sont déclarées une fois dans `commands.table()` (id, libellé, raccourci, menu, action, condition d'activation). La même `QAction` sert les menus et la barre d'actions. Les raccourcis ne valent que lorsque le focus est dans la page. Organisation et libellés ZigZag, état de chaque commande et conflits de raccourcis : `docs/menu-architecture.md`.

Dans l'Atelier, les menus du catalogue (Motif, entrées d'import, etc.) s'effacent (`_sync_atelier_menus`, liste `_atelier_only`). Les menus **Objet** et **Texte** n'existent que dans l'Atelier.

| Menu | Entrées visibles dans l'Atelier |
|---|---|
| Fichier | Nouveau (⌘N) · Ouvrir… · Enregistrer dans la bibliothèque… · Enregistrer · Enregistrer sous… · Importer… · Exporter… · puis Réglages et Quitter |
| Édition | Annuler l'action · Rétablir l'action · Copier · Coller · Dupliquer (Centrer, symétries et rotation sont seulement dans Objet) |
| Objet | Type de point (10 types ; F, S, R, C pour Remplissage, Satin, Point droit, Contour) · Outil Rotation · Rotation… · Symétrie horizontale · Symétrie verticale · Rotation de 90° à gauche · Rotation de 90° à droite · Centrer dans le cadre |
| Texte | Ajouter du texte… (ouvre le lettrage) |
| Présentation | Formes · Fil · Lignes de points (exclusifs ; ⌘Y change d'affichage, hors menu) · Barre des tâches contextuelle · Points d'aiguille · Instructions de l'outil · Lire la broderie · Arrêt précédent (,) · Arrêt suivant (.) (+ entrées communes de l'application : zoom, panneaux, thèmes) |
| Fenêtre | Réduire · Réinitialiser les panneaux (les autres entrées de ZigZag restent masquées) |
| Aide | Assistant, écran de démarrage, aide-mémoire des raccourcis, Vérifier les mises à jour… |

Points à retenir :
- « Enregistrer dans la bibliothèque… » **enregistre** le modèle dans la bibliothèque. Il n'ouvre pas la bibliothèque (voir backlog).
- La commande « Envoyer » existe dans la table mais n'est pas dans le menu Fichier. Elle est dans la barre d'actions (bouton « Envoyer », Ctrl+Retour).
- Fenêtre et Aide sont ceux de l'application. Ils n'ont pas d'entrée propre à l'Atelier.
- Les entrées de Présentation propres au catalogue (liste, dossiers, zoom des vignettes) ne sont pas cachées par `_atelier_only` (à vérifier : elles restent visibles dans l'Atelier).

## 11. Recalcul en arrière-plan (`ui/atelier/page.py`, `core/atelier/zigzag.py`)

- `_run_bg(fn, on_result, on_error)` exécute le calcul dans `ctx.runner` avec la clé `atelier-restitch`. Un résultat périmé est ignoré. Pendant le calcul, la barre d'état affiche « Calcul… ». Sans `ctx` : calcul synchrone.
- `recompute(label, objs, work, before, after)` :
  - travaille sur des **copies** des objets, jamais sur le document ;
  - au résultat : applique `before()`, adopte les copies réussies dont l'objet existe encore, puis `after()`, en **une seule entrée d'historique** ;
  - une erreur laisse le document intact et émet un message ;
  - les fils modifiés pendant le calcul sont conservés, ainsi qu'un déplacement fait pendant le calcul.
- Utilisé pour : changement d'un réglage du modèle, mise à l'échelle, application des réglages de point (`sections.py`).
- `convert_page(objects, opts)` (`core/atelier/zigzag.py`) : brode une page en **un seul appel ZigZag** (SVG à plusieurs formes dans l'ordre de couture). ZigZag gère alors les chevauchements et la liaison des sauts entre objets.
  - Utilisé par `flatten()` dans `core/atelier/document.py`, donc à l'export.
  - Renvoie `None` (et l'appelant retombe sur un appel par objet) si un objet visible est un fichier de points, ou a une rotation ou un miroir, ou une coupe / un arrêt non par défaut (`trim_after` faux ou `stop_after` vrai), ou si le binaire manque. Dans ce cas, la suppression des chevauchements entre objets est perdue.
  - `convert` et `convert_page` transmettent `--min-stitch` (Point min.) et `--over-sewn` (Broder sur le remplissage), lus dans les réglages du modèle.

## 12. Non visible ou non confirmé

À ne pas prendre pour acquis.

**Formes et Pathfinder (L5a, disponible)**
- Les cinq outils de forme (M, L, `\`, Polygone, Étoile) tracent un objet `PathSource` : glisser ; Option depuis le centre ; Maj carré, cercle ou trait à 45° ; ↑ / ↓ pendant le tracé : côtés ou branches (3 à 24) ; Échap annule ; un clic sans glisser ouvre la saisie d'une taille exacte (le coin haut-gauche est au point cliqué, la fenêtre s'ouvre au centre de l'application). Fermées : remplissage sans contour ; ligne : point droit. Fil : celui de l'objet sélectionné, sinon le dernier fil utilisé, sinon gris.
- Barre flottante **Formes** (en haut du canevas, visible avec un outil de forme, masquée pendant un glissé) : choix de la forme, côtés (polygone, étoile), creux de l'étoile (10 à 95 %), et largeur × hauteur en mm quand un seul objet tracé sans rotation est sélectionné (source étirée puis recalculée, une entrée d'historique). Côtés et creux sont mémorisés.
- **Objet › Pathfinder** : Réunir, Soustraire, Intersection, Exclure, sur au moins deux objets tracés, sans rotation ni miroir, non verrouillés. Les opérandes suivent l'ordre de couture ; **Soustraire retire tous les objets suivants du premier cousu**. Le résultat est un seul objet (fil et réglages du premier) à la place du premier ; résultat vide : message « Résultat vide », rien ne change. Les autres opérations restent grisées.

**Livré avec les outils L5 (rien à l'écran)**
- Barres flottantes de **Plume**, **Pinceau**, **Forme de tache** et **Arrondi** : seule la table des outils est prête. Les barres sont livrées avec leurs outils (L5).

**Non implémenté**
- « Broderie en cours » Début / Fin : dans ZigZag, ce sont des repères Start/End (vert et rouge) sur le contour (`docs/studio.md`). Ils demandent des objets vectoriels (L5) et aucune clé de réglage n'a été trouvée dans le binaire. Non ajouté.
- Tuiles Remplissage à motif, Couching et Manuel : affichées grisées, jamais appliquées.
- Proportions non verrouillées : `StitchObject.scale` est un facteur unique, une échelle non uniforme demande un changement du modèle.
- Échap pour désélectionner : aucun raccourci de ce type dans `commands.table()`.

**Sourcé depuis la première version de ce document**
- « Broder sur le remplissage » : `docs/studio.md` (Travel, « Sew over fill ») et binaire `zigzag convert --over-sewn`. Ajouté dans Document.

**Décisions**
- Icône **Agent** : non ajoutée. Il n'y a pas d'agent dans l'application.

**À confirmer**
- Zoom 100 % = taille réelle : repose sur `QScreen.physicalSize`, non vérifié sur un écran réel (écrans externes qui annoncent une taille fausse).
- **Brother Salmon Pink** : dans pyembroidery, la référence vaut **27** (numéro PEC). Ce n'est pas 079 (numéro du catalogue Brother). Le sélecteur affiche donc 27. Une table de correspondance serait nécessaire pour afficher les numéros du catalogue.
- Pages ZigZag `guides/issues` et `docs/*` : non relues dans cette mission. Le guide des outils (0.1.18) et `docs/studio.md` ont été lus.
- **Seuil d'accumulation du fil** : 12 mm par cellule de 1 mm² (`thread_pileup`). Le seuil jaune vient de la Density Map de ZigZag, mais la taille de cellule est déduite (le « 12.12 mm² » de la capture est une surface). À calibrer.
- **Option-clic sous Windows** : non documenté par ZigZag. Alt est utilisé (AltModifier de Qt).
- **Alerte de palette** : la condition exacte n'est pas documentée par ZigZag. Elle est ici : source `.exp` ou `.dst` ouverte sans palette du catalogue (INF non lu).
- **Menu ≡** : celui de ZigZag (Dock gauche / droite / flottant) n'est **pas** reproduit, par décision de l'utilisateur.
- **Origine à 9 points** : `docs/studio.md` parle du « reference point » d'Illustrator sans décrire la grille. La grille 3 × 3 est reprise d'une capture seulement.
- **Formes** (affichage) : remplit la **source** de l'objet (contours vectoriels, lettrage, tracé) à la couleur du fil, avec un fin contour ; un fichier de points sans source retombe sur ses traits. Contours calculés à la demande et mis en cache par item (`display_shapes` dans `core/atelier/zigzag.py`).
- Textes EN des instructions : correspondance à vérifier.
