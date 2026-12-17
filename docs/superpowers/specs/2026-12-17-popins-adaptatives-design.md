# Popins adaptatives : design

Date : 2026-12-17. Statut : validé en brainstorming, à planifier.

## Intention
Les popins de l'app (28 `QDialog` affichés par `ui/popin.py::embed`) doivent épouser leur contenu, sans grandes zones vides et sans listes qui défilent alors qu'il y a la place de tout montrer. Il faut une règle commune, appliquée automatiquement à toutes les popins, actuelles et futures, plutôt que des retouches au cas par cas.

## Constat (audit du 2026-12-17)
- **Taille calculée une seule fois.** `popin._Layer._place` (`ui/popin.py:134-139`) calcule la taille à l'affichage et quand la fenêtre hôte change de taille. Ensuite, un changement de contenu ne redimensionne jamais la popin. Une popin qui a appelé `resize()` garde cette taille (attribut `WA_Resized`). Plafond : fenêtre hôte moins `MARGIN=32`.
- **Tailles fixes avec vide de remplissage** (`resize(W,H)` + `addStretch`) :
  - CorrectionDialog : 720×520 ;
  - EmbroideredDialog : 520×560 ;
  - SendDialog : 980×680 ;
  - InfImportDialog : 600×460, MergeDialog : 520×420 ;
  - LetteringDialog : 820×440, ImportDialog (atelier) : 940×520 ;
  - DuplicatesDialog, ShortcutsHelp, StitchPlayerDialog, SendReviewDialog ;
  - UpdateDialog : minimum 520×460 + stretch.
- **Hauteurs de listes arbitraires** :
  - `settings/search.py` : 190 et 110 ;
  - `explore_site_dialog.py` : 150, plus une zone défilante d'au moins 420 px qui imbrique la liste des sources ;
  - `settings/libraries.py` : 120 ; `settings/general.py` : 130 ;
  - `send_dialog.py` : 140, et un tableau de 4 lignes au minimum.
- **Pages des Réglages** : chaque page est déjà une `QScrollArea` (`settings/base.py:86`), et ses listes défilent à l'intérieur.
- **Mesure existante** : `content_height()` (FolderTree, tag_tree, tags_panel, collections_panel, search_history), lue seulement par `Sidebar._fit`.
- **Modèles qui marchent déjà** :
  - ReorderDialog : `setFixedHeight(rows*sizeHintForRow+8)` ;
  - library_switcher : `adjustSize` puis plafond ;
  - SizeDialog : `adjustSize` ;
  - SaveDialog, KeyUpdateDialog, TermsDialog, ColorSheetDialog, SpoolEditDialog, ReplaceDialog, RestoreDialog : `sizeHint`.

## Objectifs
1. **Hauteur** : la popin grandit avec son contenu jusqu'à la hauteur de la fenêtre hôte (moins la marge). Au-delà, **seule la plus grande liste** défile, dans une **zone entourée d'une bordure grise légère** qui marque le défilement. *(décision utilisateur)*
2. **Largeur** : trois largeurs standard (petite 440, moyenne 600, grande 860). Chaque popin en déclare une. *(décision utilisateur)*
3. **Ajustement en direct** : quand le contenu change après l'ouverture (liste remplie, résultats de test, section dépliée), la popin se redimensionne en douceur (environ 200 ms, `ui/anim`) en restant centrée. Le redimensionnement est immédiat si les animations sont réduites. *(proposition validée)*
4. **Boutons et titre fixes** : la rangée de boutons du bas (QDialogButtonBox ou rangée finale) et le titre restent toujours visibles. Ils ne défilent jamais. *(proposition validée)*
5. **Pas de vide** : le contenu est aligné en haut et la popin s'arrête où il s'arrête. Une liste vide affiche une ligne « Aucun élément » au lieu d'un grand cadre. *(proposition validée)*

## Non-objectifs
- Pas de refonte visuelle des contenus (champs, libellés, couleurs), seulement le dimensionnement et le défilement.
- Les fenêtres non-popin (StartupDialog, DepsDialog), la PreviewDialog (80 % de l'écran, voulu) et la fenêtre principale ne changent pas.
- Pas de nouvelle classe mère : les popins restent des `QDialog` + `embed`.

## Anti-objectifs (échec même si « ça marche »)
- Une popin qui tremble ou saute pendant un chargement (oscillation de taille).
- Des boutons Annuler / Enregistrer qui sortent de l'écran.
- Deux zones défilantes imbriquées.
- Une popin plus petite que son contenu minimal (champs coupés).

## Approches
1. **Règle centrale dans `popin.embed`, puis un passage par popin (retenue).** Paramètre de largeur, réaction automatique aux changements de mise en page, composant commun de zone défilante, boutons fixés. Toutes les popins en profitent, sans changer leur structure.
2. Nouvelle classe mère `Popin` : même résultat, mais l'héritage des 28 popins et de leurs tests change. Plus de risque, aucun gain visible.
3. Corrections au cas par cas : rapide pour 3 popins, mais le problème revient à chaque nouvelle popin. Rejetée.

## Conception retenue
### Mécanisme commun (`ui/popin.py`)
- `embed(dialog, size="medium")` avec `size ∈ {"small": 440, "medium": 600, "large": 860}`. La largeur est fixe, plafonnée par la fenêtre hôte. Défaut : la largeur standard la plus proche de l'actuelle, choisie popin par popin pendant la migration.
- **Hauteur** = `min(heightForWidth/sizeHint du contenu à cette largeur, hauteur hôte − MARGIN)`. On garde `MARGIN = 32`, comme `_place` aujourd'hui. *(choix de l'orchestrateur)* Les `resize()` existants sont ignorés ou retirés pendant la migration.
- **Réaction aux changements** : un filtre d'événements sur le dialog (et ses enfants) capte `QEvent.LayoutRequest`. Un recalcul est regroupé, une fois par tour de boucle, au plus toutes les 50 ms, puis la popin s'anime vers la nouvelle hauteur. Elle ne rétrécit pas pendant l'animation en cours vers une hauteur plus grande. Un seuil de quelques pixels évite les oscillations.
- **Boutons fixés** : `embed` repère la dernière rangée de boutons (QDialogButtonBox, ou un attribut `dialog.footer` si le dialog en désigne un) et la place hors de la zone de contenu qui peut rétrécir. Même chose pour le titre s'il existe.

### Zone défilante (`ui/widgets/scroll_zone.py`, nouveau)
- `ScrollZone(widget)` : cadre avec bordure grise légère (jeton de thème, aucune couleur codée en dur) et rayon d'angle de la maison.
- Taille préférée = hauteur du contenu entier : `content_height()` si le widget l'offre, sinon le calcul pour `QListWidget`/`QTreeWidget`/`QTableWidget` (lignes × hauteur de ligne + cadre), sinon `sizeHint`.
- Elle ne défile que lorsque la popin a atteint son plafond. Elle absorbe alors tout le manque de place (facteur d'étirement), si bien que les autres éléments restent à leur taille.
- **Une seule zone défile** : celle dont la hauteur préférée (contenu entier) est la plus grande au moment du calcul. Les autres `ScrollZone` gardent leur hauteur entière, ce qui suit la règle utilisateur « seule la plus grande liste défile ». Si la plus grande atteint sa hauteur minimale (3 lignes) et qu'il manque encore de la place, la suivante défile aussi. *(choix de l'orchestrateur ; ce cas extrême n'arrive que sur une très petite fenêtre)*
- **Popin sans liste qui déborde** (long formulaire, texte) : toute la zone de contenu, entre le titre et les boutons fixés, devient la zone défilante avec la même bordure. Il n'y a jamais d'imbrication, car ce repli ne s'applique que s'il n'y a aucune `ScrollZone`. *(choix de l'orchestrateur)*
- **Fenêtre trop petite pour le contenu minimal** : les boutons et le titre restent visibles en priorité. Le contenu défile (zone principale, sinon repli ci-dessus) en dessous de son minimum plutôt que d'être coupé. *(choix de l'orchestrateur)*
- État vide : une ligne « Aucun élément » (texte secondaire).

### Réglages
- La fenêtre des Réglages n'est pas une popin standard (taille 900×640). Ses pages gardent un défilement de page, mais leurs listes perdent leurs hauteurs fixes et s'affichent en entier, de sorte qu'il n'y a jamais de défilement imbriqué.

### Ordre de migration
1. Mécanisme commun + `ScrollZone` + tests.
2. Popins les plus touchées : ExploreSiteDialog (supprimer la zone défilante de 420 px imbriquée et les plafonds 150/190), Réglages (190/110/120/130), CorrectionDialog, EmbroideredDialog, SendDialog, UpdateDialog.
3. Popins restantes avec `resize()` : Inf/Merge, Lettering, Import atelier, Duplicates, ShortcutsHelp, StitchPlayer, SendReview.
4. Popins déjà correctes : déclarer seulement leur largeur.

## Contraintes
- Fichiers volumineux (`ui/main_window.py`) : éditions chirurgicales seulement.
- Couleurs : jetons de thème uniquement (un test interdit les couleurs hors de `ui/theme/`).
- Accessibilité : `style.name` sur la zone défilante, focus clavier inchangé.
- Animations : passer par `ui/anim` et respecter `anim.enabled()`.
- CHANGELOG obligatoire (Mise à jour, App).

## Tests
- Les tests de dimensionnement affichent une fenêtre hôte (fixture qui montre une `QMainWindow` en mode hors écran), car `embed` ne fait rien sans hôte visible. Ce comportement sans hôte reste inchangé. *(choix de l'orchestrateur)*

## Laissé au constructeur
- Le choix de la largeur standard de chaque popin pendant la migration.
- Le détail du repérage automatique du pied (heuristique vs attribut explicite).
- Le délai de regroupement exact et le seuil anti-oscillation.
- Le contenu des tests (au minimum : la popin grandit puis plafonne, la liste ne défile qu'au plafond, les boutons sont toujours visibles, la largeur standard est appliquée, aucun défilement imbriqué dans ExploreSiteDialog).
