# Journal des modifications
<!-- Format : voir CLAUDE.md. Les plus récentes d'abord. Type : Ajout | Mise à jour | Correction | Refactoring -->

Journal des changements de Broderie Catalogue (application, logiciel de la clé, documentation), du plus récent au plus ancien.
Les dates marquées « (déduit) » ou « (approx.) » ne sont pas exactes : elles viennent des dates de création des fichiers, de l'historique git et des notes de décision.
Première version publiée : 0.6.0 (release GitHub du 2026-12-07). Les jalons antérieurs n'ont pas de numéro : le champ VERSION de packaging/app.conf indiquait 1.0 (222c829) puis 1.0.0 (9be352c), avant d'être ramené à 0.6.0. Le tag v0.6.0 pointe sur 4dd7327, mais les images disque publiées ont été construites depuis l'arbre de travail du 2026-12-07 (contenu de cc7feca).

## [Non publié]

### 2026-12-15 · Correction · Grille des motifs : le nombre de colonnes n'oscille plus
- **Composant** : App
- **Changement** : à certaines largeurs, la grille ne bascule plus indéfiniment entre 3 et 4 colonnes.
- **Problème** : l'apparition de la barre de défilement réduisait le viewport, donc le nombre de colonnes ; le contenu raccourcissait, la barre disparaissait, et le cycle recommençait.
- **Solution** : `relayout_cells` réserve toujours la largeur de la barre quand elle n'est pas affichée (0 si visible ou en overlay) ; le nombre de colonnes ne dépend plus de son état.
- **Source** : ui/widgets/grid.py, tests/test_ui_grid_columns.py, tests/test_ui_lasso.py

### 2026-12-15 · Ajout · Fiche atelier : sauts, coupes, temps et repères de changement
- **Composant** : App
- **Changement** : la fiche atelier PDF affiche les sauts, les coupes et le temps estimé (« ≈ … ») ; le tableau de couture ajoute les points et le temps estimé par couleur, et un repère « Coupe / Arrêt » à chaque changement de couleur.
- **Problème** : la fiche ne donnait ni les sauts, ni les coupes, ni la durée, et rien n'indiquait à l'opérateur quand couper et changer de fil.
- **Solution** : mêmes formules que le panneau Propriétés (`estimate_seconds`, `format_duration`) ; le temps par couleur compte les points seuls, les coupes n'étant pas suivies par bloc.
- **Source** : ui/workshop_sheet.py, core/locales/en_ui_root.py, tests/test_workshop_sheet.py

### 2026-12-15 · Ajout · Lecture point par point
- **Composant** : App
- **Changement** : un bouton « Lecture point par point » dans les Propriétés ouvre un lecteur qui rejoue la broderie point par point, sauts (pointillés) et coupes (croix) compris, avec curseur, lancer/pause, vitesse ×1 à ×64 et durée estimée écoulée.
- **Problème** : seul l'aperçu statique existait, et il masque les sauts et les coupes.
- **Solution** : module sans Qt `core/preview/playback.py` (EXP via `iter_exp`, autres formats via pyembroidery ; `trace_from_pattern` reste pour les vignettes) et widget réutilisable `StitchPlayer` peint dans un cache `QImage`, encapsulé dans `StitchPlayerDialog`.
- **Source** : core/preview/playback.py, ui/widgets/stitch_player.py, ui/widgets/properties.py, ui/main_window.py, core/locales/en_playback.py, tests/test_playback.py

### 2026-12-15 · Ajout · Relecture avant envoi vers la clé
- **Composant** : App
- **Changement** : avant chaque envoi vers la clé, une fenêtre « Relire avant l'envoi » montre l'aperçu du fichier tel qu'il sera envoyé, ses points, sauts, coupes, couleurs, le temps de broderie estimé et les contrôles de conception. Réglage Machine › Envoi pour la désactiver.
- **Problème** : l'envoi partait sans que l'utilisateur voie le contenu réel du fichier (rotation, couleurs, erreurs de conception).
- **Solution** : étape de confirmation dans `SendDialog.start_send` (signatures inchangées) ; « Envoyer » bloqué si un motif a une erreur bloquante, possible quand l'aperçu est indisponible.
- **Source** : core/send_review.py, ui/widgets/send_review.py, ui/widgets/send_dialog.py, ui/widgets/settings/machine.py, core/locales/en_review.py, tests/test_send_review.py

### 2026-12-15 · Ajout · Atelier : édition des points et envoi à la machine
- **Composant** : App
- **Changement** : outil « Édition des points » (A) : poignées sur les points cousus de l'objet sélectionné, déplacement par glisser, Maj-clic et lasso pour en sélectionner plusieurs, flèches (0,1 mm, 1 mm avec Maj), Suppr pour retirer des points, double-clic sur un segment pour en insérer un, Échap pour quitter, Cmd+Z pour annuler (20 niveaux par objet). Sauts, coupes et changements de couleur ne sont jamais touchés. Un objet issu d'une numérisation ou d'un lettrage devient un simple fichier de points après confirmation (Cmd+Z rend la source). Bouton « Envoyer » (⌘↩) : Bernina, enregistrement EXP dans la bibliothèque puis dialogue d'envoi ; autre machine, export au format de la machine dans un dossier ou une clé USB, sans écraser. Corrections de la simulation : pause quand la page est masquée, pas de recalcul tant qu'elle est inactive, l'export ne l'interrompt plus, redessin limité à la zone modifiée.
- **Problème** : les points d'une broderie ne pouvaient pas être retouchés, et l'envoi à la machine obligeait à passer par la bibliothèque à la main.
- **Solution** : éditeur branché sur le point d'extension `view.node_editor` ; calculs en repère local par l'inverse de `transformed()` (`core/atelier/edit.py`) ; ⌘↩ routé par l'action « Envoyer » de la fenêtre quand l'Atelier est affiché.
- **Source** : `core/atelier/edit.py`, `ui/atelier/point_editor.py`, `library.py`, `page.py`, `timeline.py`, `ui/main_window.py` (3 lignes), `tests/test_atelier_edit.py`, `tests/test_ui_atelier_lot4b.py`

### 2026-12-15 · Ajout · Clé : mémoire interne de 9 Mo en secours quand il n'y a pas de carte SD
- **Composant** : Clé
- **Version clé** : 1.7.0
- **Changement** : sans carte SD au démarrage, la clé expose sa partition interne (9 Mo) comme disque USB au lieu de l'écran « PAS DE SD », avec le même cycle d'envoi (détacher, `.tmp` + SHA-256, `.bak`, rattacher). `GET /status` annonce `"storage":"sd"|"flash"` (`"none"` sans stockage) ; l'écran affiche `Libre … SD` ou `Libre … Flash` (pages Statut, Info, « Prête ») ; « PAS DE SD » seulement si ni carte ni mémoire interne ne marchent. L'onglet Clé et les réglages indiquent « mémoire interne ». Le simulateur sait annoncer les deux supports. Un envoi qui dépasse la place libre est refusé même en remplacement d'un fichier (le `.tmp` coexiste avec l'ancien fichier).
- **Problème** : sans carte la clé était inutilisable, alors que 9 Mo de FAT sont réservés et inutilisés par le schéma de partitions.
- **Solution** : choix du support au démarrage seulement (carte insérée = rebrancher la clé) ; accès par le wear-levelling du cœur esp32 (`wl_read`/`wl_write`), secteurs de 4 Ko présentés en 512 o par lecture-modification-écriture sans réécrire un secteur inchangé ; volume non montable formaté au démarrage avant l'USB (`f_fdisk` + `f_mkfs` : MBR, FAT16, clusters de 1 Ko). Champ `storage` facultatif, contrat HTTP v1 inchangé. Version `tdongle-1.7.0` (bcdDevice 0x0170). Même version : pastille logo (~16 px, dégradé de la marque) sur le bandeau de la page « USB PRET » et économiseur d'écran (logo centré qui respire, 12,5 images/s au plus) dès la moitié de `dim_after_s` d'inactivité (60 s si l'atténuation est désactivée), interrompu par tout événement et arrêté à l'atténuation ou à la veille de l'écran. Compilé, pas encore flashé : à valider sur matériel (rendu du logo et de la respiration, reconnaissance par la B 570 QE, type de FAT produit, coupure en pleine écriture : un secteur de 4 Ko peut être perdu, le volume est alors reformaté).
- **Source** : firmware/t-dongle-s3/BerninaKey/ (storage.cpp, api.cpp, screen.cpp, brand.h, app.h), firmware/t-dongle-s3/README.md, core/contract.py, emulation_key/config.py, emulation_key/handlers.py, ui/widgets/key_tab.py, ui/widgets/settings/key.py, core/locales/en_key_widgets.py, core/locales/en_settings_key.py, tests/test_simulator.py, tests/test_ui_key_tab.py

### 2026-12-15 · Ajout · Explorer : environnement Collection/Explorer, aperçu au survol, ajout à la collection et favoris distants
- **Composant** : App
- **Changement** : la barre de recherche affiche une liste « Collection / Explorer » dans le champ (« Explorer » vide aussitôt la grille, « Collection » la restaure) ; au survol d'un résultat, une carte montre images, site, taille/format, mots-clés et lien, avec les boutons « + » (ajouter à la collection) et étoile (favori distant), aussi dans le clic droit ; « + » télécharge le motif dans le dossier des téléchargements (Réglages › Recherche), l'indexe et le tague (mots-clés du site, nom du site, mots recherchés) ; les favoris distants (liens, sans téléchargement) s'affichent dans l'onglet Favoris avec la mention « distant » et peuvent être ajoutés à la collection.
- **Problème** : la portée de recherche se choisissait par un clic caché sur la loupe, la grille gardait la bibliothèque en Explorer, et un résultat ne pouvait ni se prévisualiser, ni s'ajouter, ni se garder.
- **Solution** : `core/explore.py` (métadonnées des résultats, `add_to_folder` = `fetch` + copie sans écrasement, `auto_tags`), `ui/explore_actions.py` (téléchargement en tâche de fond, indexation puis tags, favoris distants dans le réglage `explore_favorites`), `ui/explore_hover.py` (filtre d'événements du viewport : `grid.py` intact) ; seuls les sites donnant un fichier direct (Bunnycup, Internet Archive) permettent « + », les autres ouvrent leur page.
- **Source** : core/explore.py, ui/explore_actions.py, ui/explore_hover.py, ui/explore_search.py, ui/widgets/filter_bar.py, ui/widgets/favorites_panel.py, ui/widgets/settings/search.py, ui/main_window.py, ui/theme/apply.py, core/locales/en_catalogue.py, tests/test_explore_ui.py

### 2026-12-15 · Ajout · Atelier : barre d'outils, réglages, molette et simulation de couture
- **Composant** : App
- **Changement** : barre d'outils verticale à gauche du canevas (Sélection V, Édition des points A, Main H, Zoom Z, Mesure I, Lettrage T ; Espace maintenu = main temporaire). Molette de souris : zoom centré sur le curseur (défilement au pavé tactile, Cmd + molette et pincement zooment toujours). Nouvel onglet « Réglages » (molette Zoomer / Faire défiler, unité mm / cm déplacée ici, grille, sauts en pointillés, points d'aiguille), enregistré dans les réglages. Chronologie de simulation sous le canevas : lecture/pause (Espace sur le canevas), vitesses x1 à x50, frise des blocs de couleur, arrêts de couleur précédent/suivant, point courant et durée estimée, repère d'aiguille. Les boutons Sélection, Lettrage et Unité quittent la barre du haut.
- **Problème** : outils dispersés dans la barre du haut, molette qui ne faisait que défiler, aucun moyen de visualiser l'ordre de couture ni d'afficher sauts et points.
- **Solution** : outil actif porté par la vue (`set_tool`, point d'extension `node_editor` pour l'édition des points) ; simulation calculée sans Qt (`core/atelier/simulate.py`) avec tracés découpés en morceaux mis en cache pour rester fluide sur 50 000 points ; objets atténués pendant la lecture.
- **Source** : `ui/atelier/toolbar.py`, `timeline.py`, `scene.py`, `items.py`, `panels.py`, `page.py`, `core/atelier/simulate.py`, `tests/test_atelier_simulate.py`, `tests/test_ui_atelier_lot4.py`

### 2026-12-15 · Mise à jour · Clé : animations aux couleurs de la marque, QR Wi-Fi et écran Info
- **Composant** : Clé
- **Version clé** : 1.6.0
- **Changement** : logo animé au démarrage (~1,2 s, même sans SD) ; barre d'envoi et de mise à jour en dégradé avec reflet (25 images/s, zone de la barre seule redessinée) ; coche tracée sur « Prête pour la machine » ; LED bleue clignotante pendant un transfert ; bandeaux de titre en dégradé de la marque (rouge et vert restent sémantiques). QR de connexion Wi-Fi sur la page CONFIG du mode point d'accès. Nouvel écran Info (IP, `bernina.local`, version, place libre ; QR Wi-Fi en point d'accès, pas de QR d'URL car la clé ne sert aucune page à `GET /`). Bouton : appui de 2 s relâché avant 4 s = Info 15 s ; au-delà de 4 s le compte à rebours d'oubli du Wi-Fi apparaît (oubli à 10 s, inchangé). Textes de l'application et README alignés (le texte de réinitialisation disait « BOOT 5 s »).
- **Problème** : écran statique, pas d'identité visuelle, ni moyen de voir l'IP sans changer de page ni de rejoindre le point d'accès sans saisir le mot de passe ; le geste d'oubli du Wi-Fi démarrait à 2 s.
- **Solution** : animations pilotées par `millis()` dans `loop()` (`screenTick`, jamais bloquantes, coupées écran éteint, atténué ou en veille) ; QR par `esp_qrcode` du cœur esp32 3.3.13 (aucune bibliothèque ajoutée), version ≤ 3, correction d'erreur basse, modules de 2 px. Version `tdongle-1.6.0` (bcdDevice 0x0160). Compilé, pas encore flashé : rendu et lecture du QR à valider sur la clé.
- **Source** : firmware/t-dongle-s3/BerninaKey/ (brand.h, screen.cpp, app.h, BerninaKey.ino), firmware/t-dongle-s3/README.md, docs/FONCTIONNALITES.md, ui/widgets/settings/key.py, core/locales/en_settings_key.py, tests/test_ui_key_page.py

### 2026-12-15 · Correction · Réglages › Recherche : cases à cocher, édition des sites, insertion de {q}
- **Composant** : App
- **Changement** : la section s'appelle « Sites d'exploration de Ressources » ; les cases des sites sont enfin lisibles ; un site personnalisé se modifie (bouton Modifier ou double-clic, nom et adresse, état coché conservé) ; un bouton « Insérer la variable » pose {q} au curseur du champ adresse ; un site intégré reste seulement activable (Modifier grisé avec explication)
- **Problème** : les cases étaient dessinées en carrés noirs identiques cochées ou non, donc l'activation semblait ne rien faire ; aucun moyen de corriger un site ajouté ; {q} se tapait à la main
- **Solution** : la feuille de style applique aux indicateurs de liste le même habillage que les cases à cocher ; le formulaire d'ajout sert aussi à la modification (Enregistrer / Annuler)
- **Source** : ui/widgets/settings/search.py, ui/theme/apply.py, core/locales/en_settings_key.py, tests/test_settings_search.py

### 2026-12-15 · Ajout · Atelier : moteur ZigZag pour la numérisation et le lettrage
- **Composant** : App
- **Changement** : la numérisation d'image (Importer/Convertir) et le lettrage génèrent leurs points avec ZigZag quand le binaire est présent ; les polices fournies avec ZigZag s'ajoutent à la liste du lettrage. Sans binaire ou en cas d'erreur, le moteur interne numpy prend le relais (message dans le journal)
- **Problème** : le remplissage tatami interne était le seul moteur
- **Solution** : les formes (régions vectorisées ou contours des lettres) sont écrites en SVG pair-impair (mm), converties par `zigzag convert --set "s l pc ul a"` (densité, longueur, compensation, sous-couche, angle), relues en EXP ; couleurs lues dans le compte rendu du CLI. Les fenêtres et les types de retour sont inchangés
- **Source** : `core/atelier/zigzag.py`, `core/atelier/digitize/assemble.py` (`_assemble`), `ui/atelier/lettering_dialog.py`, `tests/test_atelier_zigzag.py`

### 2026-12-15 · Ajout · Moteur de broderie zigzag embarqué dans l'app
- **Composant** : App
- **Changement** : l'app embarque le moteur en ligne de commande zigzag (licence Apache-2.0, simpsoka/zigzag, binaire universel Apple Silicon + Intel) avec ses polices ; la licence, la notice (NOTICE) et les mentions tierces sont livrées à côté du binaire. Le module `core/zigzag_bin.py` retrouve le binaire et les polices (app packagée ou sources). Poids de l'app : environ +24 Mo
- **Problème** : le calcul des points de remplissage et de contour reposait uniquement sur le repli numpy
- **Solution** : `packaging/fetch_zigzag.sh` télécharge la version figée (SHA-256 contrôlé) dans `vendor/zigzag/` (ignoré par git), appelé par `run.sh` (via `scripts/bootstrap.py`, jamais bloquant : hors ligne, l'app garde le repli numpy) et par `build_app.sh` (le build échoue si le binaire manque) ; le binaire est embarqué via `PY_DATA` dans `bin/` et signé avec le runtime renforcé comme les autres exécutables
- **Source** : `packaging/fetch_zigzag.sh`, `packaging/build_app.sh`, `packaging/app.conf`, `scripts/bootstrap.py`, `core/zigzag_bin.py`, `tests/test_zigzag_bin.py` ; zigzag 0.1.22

### 2026-12-15 · Ajout · Atelier : lettrage, aperçu 3D, mise à l'échelle et regroupement des couleurs (lot 3)
- **Composant** : App
- **Changement** : nouveau bouton « Lettrage » : texte multiligne, police du système, hauteur des capitales, alignement, arc (rayon, 0 = droit), angle, densité et couleur du fil, avec aperçu des points en direct ; « Créer » ajoute l'objet, « Convert » ou un double-clic le rouvre et « Appliquer » garde position, angle et miroir. Bouton « 3D » : rendu du fil en relief (ombre portée, reflet selon la direction des points) à la place des traits plats. Panneau Propriétés : largeur, hauteur et échelle en %, les points étant recalculés à la densité exacte pour un objet numérisé ou un lettrage ; pour un fichier de points, les coordonnées sont mises à l'échelle, les points de plus de 12,1 mm coupés et ceux de moins de 0,3 mm supprimés, dans la limite de ±20 % avec un avertissement visible. Panneau Couleurs : « Regrouper les couleurs » fusionne les blocs voisins de même fil et affiche les changements de couleur avant et après. La barre d'état ajoute changements de couleur et coupes.
- **Problème** : pas de texte brodé, aucun moyen de juger le rendu du fil, mise à l'échelle sans recalcul des points (densité faussée) et changements de couleur inutiles entre blocs de même fil.
- **Solution** : `stitch_polygons` (remplissage tatami pair-impair, trous respectés) réutilise le code de l'assemblage ; les contours viennent de `QPainterPath.addText` (`simplified` fusionne les recouvrements) et sont conservés dans `LetteringSource` ; l'arc place chaque lettre sur un cercle ; le rendu 3D est un `QPicture` mis en cache par objet (invalidé au moindre changement) ; l'échelle est cumulative et un fichier de points est toujours recalculé depuis ses points d'origine (`StitchObject.base`) ; le regroupement ne touche jamais à l'ordre de couture.
- **Source** : core/atelier/scale.py, core/atelier/colors.py, core/atelier/document.py, core/atelier/digitize/, ui/atelier/lettering_dialog.py, items.py, scene.py, page.py, panels.py, actions.py, core/locales/en_atelier.py, tests/test_atelier_lot3.py, tests/test_ui_atelier_lot3.py

### 2026-12-15 · Ajout · Recherche Explorer : sites externes configurables, portée dans le champ, historique
- **Composant** : App
- **Changement** : la recherche peut interroger d'autres sites de motifs gratuits (Bunnycup, Internet Archive, Alice Broderie, Kreations by Kara, Iconify) : résultats entrelacés dans la grille, vignettes chargées en arrière-plan, avec pastilles de tag dans le champ et bloc « Recherches » du panneau gauche (clic = relancer, × = retirer). Un menu dans le champ (icône de loupe) choisit la portée « Bibliothèque » (par défaut) ou « Explorer » ; le choix est mémorisé et le texte indicatif le reflète. Le bloc « Recherches » n'apparaît qu'une fois une recherche externe faite. Nouvelle page Réglages › Recherche : activer ou désactiver chaque site, ajouter ou retirer un site personnalisé (nom + adresse https avec {q}, ouverte dans le navigateur) ; rétablissement des valeurs par défaut. Correction : en changeant de tag, la pastille du champ de recherche disparaissait.
- **Problème** : pas de recherche hors bibliothèque ; sites figés ; en passant d'un tag à un autre, les pastilles restaient à taille nulle (champ décalé, grille filtrée sans indication du tag).
- **Solution** : `core/explore.py` (sans Qt) lit la liste des sites du réglage `explore_sites` (intégrés toujours présents) ; `ui/explore_search.py` lance la recherche en tâche de fond et remplit la grille (mode Explore de l'état) ; toute navigation dans la bibliothèque ramène à la portée « Bibliothèque ». Pastilles : les nouvelles pastilles sont montrées avant `adjustSize()` (le layout ne les affichait que plus tard) et les anciennes masquées aussitôt.
- **Source** : core/explore.py, ui/explore_search.py, ui/widgets/filter_bar.py, ui/widgets/tag_chips.py, ui/widgets/search_history.py, ui/widgets/settings/search.py, ui/settings.py, ui/main_window.py, core/locales/en_catalogue.py, core/locales/en_settings_key.py, tests/test_explore.py, test_search_history.py, test_tag_chips.py, test_settings_search.py

### 2026-12-15 · Ajout · Atelier : import d'image ou de vectoriel et numérisation (lot 2)
- **Composant** : App
- **Changement** : nouveau bouton « Importer » (PNG, JPG, BMP, GIF, TIFF, WebP, SVG) : une fenêtre règle la numérisation (couleurs, surface minimale, lissage, largeur et hauteur, angle, densité, longueur de point, sous-couche, compensation, contour, fond) avec aperçu des points en direct et métriques (points, couleurs, taille) ; « Créer » ajoute l'objet à la page. Le bouton « Convert » (« Affiner la vectorisation ») rouvre la fenêtre avec les réglages et l'image d'origine pour un objet numérisé, et « Appliquer » remplace ses points en gardant position, angle et miroir. « Bibliothèque » enregistre la page au format machine dans le dossier d'enregistrement de l'Atelier (Réglages › Bibliothèques, par défaut le premier dossier source), sans jamais écraser, puis indexe et pose les tags saisis.
- **Problème** : l'Atelier ne savait que retoucher des broderies existantes ; aucune numérisation d'image et aucun retour dans le catalogue.
- **Solution** : moteur sans Qt `core/atelier/digitize/` (quantification des couleurs, tracé et ajustement de courbes de Bézier, tatami avec sous-couche, compensation et contour, assemblage en motif) ; le calcul tourne dans un worker du TaskRunner, relancé 300 ms après chaque réglage, résultats périmés ignorés ; SVG rastérisé par QtSvg (~1000 px, fond transparent) ; la `VectorSource` est conservée dans `StitchObject.source`.
- **Source** : core/atelier/digitize/, ui/atelier/import_dialog.py, ui/atelier/library.py, ui/atelier/page.py, ui/atelier/actions.py, ui/widgets/settings/libraries.py, ui/main_window.py, core/locales/en_atelier.py, tests/test_atelier_digitize.py, tests/test_ui_atelier_import.py

### 2026-12-15 · Ajout · Supprimer des motifs (retrait du catalogue ou corbeille)
- **Composant** : App
- **Changement** : nouvelle action « Supprimer… » (menu clic droit de la grille, ⌘⌫ dans la grille, raccourci personnalisable) sur toute la sélection. La popin indique le nombre de motifs et de fichiers (variantes comprises) et propose « Retirer du catalogue » (fichiers conservés, ignorés aux indexations suivantes), « Mettre à la corbeille » (tous les fichiers des motifs vont à la corbeille macOS puis les motifs quittent le catalogue) ou « Annuler » (par défaut).
- **Problème** : aucun moyen de retirer un motif ; un motif retiré à la main serait revenu à la prochaine indexation.
- **Solution** : table `excluded_path` (migration 015) lue par l'indexeur ; `MotifRepo.unit_files` / `remove_units` (suppression en cascade FK, comme la fusion de doublons). Un fichier qui ne part pas à la corbeille laisse son motif au catalogue et le signale dans une popin.
- **Source** : data/migrations/015.sql, core/indexer.py, core/repos/motifs.py, core/shortcuts.py, ui/delete_motifs.py, ui/dialogs.py, ui/main_window.py, core/locales/en_common.py, tests/test_delete_motifs.py

### 2026-12-15 · Ajout · Sélection au lasso dans la grille et la vue Dossiers
- **Composant** : App
- **Changement** : glisser depuis un espace vide trace un rectangle de sélection visible qui sélectionne toutes les tuiles touchées ; Maj/⌘ ajoutent à la sélection existante. Le glisser qui part d'une carte reste le glisser-déposer vers la machine.
- **Problème** : dans la grille, les cellules se touchent et la marge de 16 px entre deux cartes comptait comme la tuile : un appui dedans lançait un glisser, jamais le lasso.
- **Solution** : `MotifGrid.indexAt` ignore la marge hors carte ; `setSelectionRectVisible(True)` explicite sur la grille et la vue Dossiers (déjà natif).
- **Source** : ui/widgets/grid.py, ui/widgets/folder_view.py, tests/test_ui_lasso.py

### 2026-12-15 · Mise à jour · Logo en dégradé et icône sur fond blanc
- **Composant** : App
- **Changement** : le logo (ciseaux et aiguille) porte un dégradé continu orange → rose → violet → bleu, identique dans l'icône du Dock, l'écran de démarrage, le sélecteur de bibliothèque, la fenêtre de mise à jour et les Paramètres, en thème clair comme sombre ; l'icône de l'app passe sur une tuile blanche.
- **Problème** : logo tricolore aux couleurs du thème (texte, texte secondaire, accent) sur une tuile gris clair, peu identifiable.
- **Solution** : dégradé inscrit dans `logo-mark.svg` (inspiré des dégradés Figma et Lovable), `illustrations.logo` ne recolore plus le logo ; icône régénérée par `packaging/make_icon_png.py`.
- **Source** : assets/branding/logo-mark.svg, assets/branding/README.md, ui/theme/illustrations.py, packaging/make_icon_png.py, assets/icon.png, tests/test_ui_theme.py

### 2026-12-15 · Ajout · Recherche : pastilles de tag dans le champ et bloc « Recherches »
- **Composant** : App
- **Changement** : quand la grille affiche les motifs d'un tag, la famille et le tag apparaissent en pastilles au début du champ de recherche ; le × de la dernière pastille remonte d'un niveau (tag → famille → tous les motifs). Nouveau bloc « Recherches » dans la barre latérale : les 20 dernières recherches (Entrée ou texte stable 1,5 s), la plus récente en haut ; clic = relancer, × au survol = supprimer. Le bloc se masque et se réordonne comme les autres.
- **Problème** : le tag actif n'était visible que dans le panneau Tags, et aucune recherche n'était mémorisée.
- **Solution** : `TagChips` posé dans le `QLineEdit` (marge de texte ajustée), `SearchHistory` sur le modèle des lignes Collections, réglage `search_history` par bibliothèque.
- **Source** : ui/widgets/tag_chips.py, ui/widgets/search_history.py, ui/widgets/filter_bar.py, ui/widgets/sidebar.py, ui/main_window.py, ui/theme/apply.py, tests/test_tag_chips.py, tests/test_search_history.py

### 2026-12-15 · Mise à jour · Panneau gauche : bloc « Dossiers » supprimé
- **Composant** : App
- **Changement** : le bloc « Dossiers » (arbre des dossiers sources) disparaît du panneau gauche, avec son bouton d'ajout. Le filtre par dossier et la sélection multiple Cmd-clic depuis ce panneau n'existent donc plus. Les anciens réglages `sidebar_order` / `sidebar_blocks` qui mentionnent « folders » sont ignorés sans erreur.
- **Problème** : le bloc faisait double emploi avec la vue Dossiers (⌘1) et la gestion des dossiers dans Paramètres › Bibliothèques.
- **Solution** : « folders » retiré de `BLOCKS` ; l'arbre `DossiersTree` reste instancié hors panneau, jamais affiché, pour le total « Tous les motifs » et la source courante. L'ajout de dossier reste accessible par ⌘O et Paramètres › Bibliothèques.
- **Source** : ui/widgets/sidebar.py, ui/main_window.py, core/locales/en_main.py, tests/test_ui_window.py, test_ui_libraries.py, test_ui_machine_dock.py, test_ui_reorder.py, test_ui_shell.py, test_ui_qa_fixes.py

### 2026-12-15 · Mise à jour · Fiche atelier : destination proposée après génération, PDF dans le panneau de droite
- **Composant** : App
- **Changement** : « Fiche atelier PDF… » génère d'abord la fiche, puis une popin propose où l'enregistrer : par défaut le dossier du fichier EXP du motif, nommée « <motif> - fiche atelier.pdf » (modifiable, « Choisir… », remplacement confirmé). La fiche enregistrée apparaît ensuite dans « Afficher document PDF » du panneau de droite ; avec plusieurs PDF (notice + fiche), le bouton devient partagé : clic = premier PDF, ▾ = choisir lequel ouvrir.
- **Problème** : le sélecteur de fichier s'ouvrait avant la génération, dans un dossier sans rapport avec le motif, et la fiche n'était plus retrouvable depuis l'app.
- **Solution** : `ask_destination` / `default_destination` dans ui/workshop_sheet.py, dernière fiche mémorisée par motif (réglage `workshop_sheets`), bouton ▾ sur le modèle du bouton d'envoi par taille.
- **Source** : ui/workshop_sheet.py, ui/widgets/properties.py, ui/main_window.py, tests/test_workshop_sheet.py, tests/test_ui_inf.py

### 2026-12-15 · Ajout · Fiche motif : sauts, coupes et temps estimé
- **Composant** : App
- **Changement** : la fiche affiche trois lignes de plus, Sauts, Coupes et Temps estimé (ex. « ≈ 1 h 05 min »). « — » s'affiche tant qu'un motif n'a pas été ré-analysé.
- **Problème** : sauts et coupes étaient calculés mais invisibles ; aucune estimation de durée n'existait.
- **Solution** : `estimate_seconds` (600 points/min, 7 s par coupe, 30 s par changement de couleur) ; constantes génériques, à calibrer sur la Bernina réelle.
- **Source** : core/design_check.py, ui/widgets/properties.py, core/locales/en_main.py, tests/test_design_check.py, tests/test_ui_properties_extras.py

### 2026-12-15 · Correction · Mise à jour en un clic : Paramètres et échec après fermeture
- **Composant** : App
- **Changement** : Paramètres › Mises à jour propose le même bouton unique « Mettre à jour » que la fiche (téléchargement, installation, relance), y compris depuis les sources ; la note « lancée depuis les sources » n'apparaît plus que si l'installation automatique est impossible. Si l'installation échoue après la fermeture de l'app, la raison s'affiche au lancement suivant (la version précédente est conservée).
- **Problème** : la page Paramètres gardait « Télécharger » puis « Installer et relancer », réservés au .app ; l'échec écrit par le script détaché n'était jamais relu.
- **Solution** : `UpdateService.update_now` / `can_auto` réutilisés dans la page ; `pop_install_failure` lu au démarrage des services d'arrière-plan.
- **Source** : ui/widgets/settings/general.py, ui/main_window.py, tests/test_update_source.py

## 0.8.0 — 2026-12-15

### 2026-12-15 (approx.) · Mise à jour · Fiche de mise à jour : « Mettre à jour » en un clic, y compris depuis les sources
- **Composant** : App
- **Changement** : la fiche de mise à jour propose un seul bouton « Mettre à jour » : téléchargement avec progression, vérification SHA-256, installation puis relance. Le mode sources est géré : checkout git (avance rapide sur le tag, refusée si des modifications locales existent ou si la branche a divergé) ou archive des sources extraite (remplacement avec retour arrière, archive supprimée après installation). Un échec survenu après la fermeture est signalé au lancement suivant.
- **Problème** : l'installation automatique n'existait que pour l'application figée (.dmg), en deux clics (« Télécharger » puis « Installer et relancer ») ; les utilisateurs des sources devaient mettre à jour à la main.
- **Solution** : `UpdateService.mode` / `can_auto` / `update_now`, `updater.install_source` et `download_source`, script détaché `core/update_helper.py` ; textes anglais ajoutés, tests alignés sur le nouveau parcours (mode épinglé, fenêtre plus large pour le curseur de taille des carrés).
- **Source** : core/updater.py, core/update_helper.py, ui/update_service.py, ui/widgets/update_dialog.py, core/locales/en_core_a.py, core/locales/en_misc.py, tests/test_update_dialog.py, tests/test_ui_main.py, tests/test_ui_spool_sheet.py

### 2026-12-15 · Ajout · Atelier : éditeur de broderie (lot 1)
- **Composant** : App
- **Changement** : nouvelle entrée « Atelier » sous « Bobines » : ouvrir un fichier de broderie (menu clic droit « Ouvrir dans l'Atelier » ou bouton Ouvrir), le déplacer, le tourner, le refléter, le centrer, copier/coller, organiser des objets en pages, changer les fils et exporter en EXP, PES, DST, JEF, VP3, PNG ou JPG. Un onglet par modèle, règles mm/cm, zoom Cmd + molette et pincement, objets hors cadre marqués en rouge. Quitter l'app ou fermer un onglet propose d'enregistrer les modèles modifiés (un fichier par page non vide) ; l'export confirme tout remplacement et écrit via un fichier temporaire.
- **Problème** : aucun moyen de retoucher ou d'assembler des motifs sans logiciel externe.
- **Solution** : package `ui/atelier/` (page, vue, règles, onglets, panneaux, barre d'actions) branché sur le modèle `core/atelier/` ; panneaux de droite propres à la page, export qui ne recouvre jamais le fichier source.
- **Source** : ui/atelier/, core/atelier/, core/locales/en_atelier.py, ui/main_window.py, tests/test_ui_atelier.py

### 2026-12-15 · Correction · Plantage (SIGSEGV) du nuancier pendant la fermeture
- **Composant** : App
- **Changement** : l'application ne plante plus quand l'animation de survol de la tirette, un changement du stock de bobines ou un redimensionnement survient alors que la fenêtre se ferme.
- **Problème** : `QWidget.mapTo` était appelé vers une fenêtre qui n'était plus l'ancêtre (ou plus vivante) de la colonne centrale : Qt remontait jusqu'à un parent nul (EXC_BAD_ACCESS à 0x20).
- **Solution** : `NuancierDrawer._mappable()` vérifie widgets vivants (shiboken6) et ascendance avant tout calcul de coordonnées (placement du volet, de la tirette, vol de pastille).
- **Source** : ui/widgets/nuancier/drawer.py, tests/test_ui_nuancier.py

### 2026-12-15 · Ajout · Bulle sur les vignettes annotées
- **Composant** : App
- **Changement** : une vignette porte une bulle (coin bas gauche) quand une note est laissée sur le motif ; l'info-bulle montre la note (120 caractères) et le texte d'accessibilité ajoute « avec une note ». La bulle apparaît ou disparaît dès l'enregistrement de la note.
- **Problème** : rien n'indiquait dans la grille qu'un motif avait une note.
- **Solution** : icône `note`, `MotifDelegate._paint_note`, `MotifModel.patch_notes` relié au signal `Properties.notes_saved` (sans recharger la grille).
- **Source** : ui/theme/icons.py, ui/widgets/grid.py, ui/widgets/properties.py, ui/main_window.py, core/locales/en_catalogue.py, tests/test_ui_catalogue.py

### 2026-12-15 · Ajout · Tri des motifs
- **Composant** : App
- **Changement** : menu « Trier par » à côté du titre de la grille : date d'ajout (récents ou anciens d'abord), nom A → Z / Z → A, genre (tags), format, nombre de points, largeur, hauteur, surface, nombre de couleurs ; choix mémorisé. Récents et « motifs similaires » gardent leur ordre propre (menu masqué). Le panneau Propriétés affiche « Ajouté le ».
- **Problème** : la grille était toujours triée par nom.
- **Solution** : tris `genre` et `surface` ajoutés à `TRIS` (la date d'ajout `created_at` existait déjà) ; `CatalogueState.set_sort` (réglage `grid_sort`) ; l'export suit le même ordre.
- **Source** : core/repos/motifs.py, ui/state.py, ui/actions.py, ui/main_window.py, ui/widgets/properties.py, core/locales/en_main.py, tests/test_engine.py, tests/test_ui_catalogue.py

### 2026-12-15 · Mise à jour · Bloc Machine sans épingle ; tirette du nuancier à coins bas carrés
- **Composant** : App
- **Changement** : le bouton épingle du bloc Machine est retiré (le bloc reste dans la barre latérale ; l'ancien réglage « épinglé » est ignoré) ; fermée, la tirette du nuancier n'a plus que les coins du haut arrondis.
- **Problème** : épingle jugée inutile ; Qt ignorait la forme abrégée `border-radius: 16px 16px 0 0` et arrondissait les quatre coins.
- **Solution** : bouton et méthodes d'épinglage supprimés ; rayons déclarés coin par coin dans le QSS.
- **Source** : ui/main_window.py, ui/widgets/sidebar.py, ui/theme/apply.py, core/locales/en_main.py, tests/test_ui_machine_dock.py, tests/test_sidebar_autoopen.py

### 2026-12-15 · Mise à jour · Popins intégrées à la fenêtre à la place des fenêtres de dialogue
- **Composant** : App
- **Changement** : les dialogues ouverts depuis la fenêtre principale (réglages, envoi, aperçu, mise à jour, bobines, nuancier, confirmations, saisies…) s'affichent dans la fenêtre, sur un voile assombri, en carte centrée (rayon 14, bordure fine, ombre douce) ; fermeture par « × », clic sur le voile ou Échap ; les raccourcis de la fenêtre sont bloqués tant qu'une popin est ouverte.
- **Problème** : chaque dialogue était une fenêtre système séparée qui se perdait parmi les autres fenêtres.
- **Solution** : module `ui/popin.py` (`install` par la fenêtre principale, `embed` en fin d'`__init__` de chaque dialogue) ; sans fenêtre principale visible, le dialogue reste une fenêtre (assistants de démarrage, tests) ; nouveau jeton `scrim`. Les sélecteurs de fichiers et de couleur restent natifs.
- **Source** : ui/popin.py, ui/dialogs.py, ui/theme/apply.py, ui/theme/tokens.py, dialogues de ui/ et ui/widgets/, tests/test_popin.py

### 2026-12-15 · Correction · Nuancier : tirette pleine largeur, clics bloqués sous le voile
- **Composant** : App
- **Changement** : fermée, la tirette du nuancier (page Bobines) a la même largeur que le volet ouvert, jusqu'au bord droit de la fenêtre ; volet ouvert, un clic sur le grisé ferme le tiroir sans déclencher le bouton situé dessous, et les boutons recouverts ne réagissent plus au survol.
- **Problème** : la tirette ne couvrait que la colonne centrale ; fermer le tiroir en cliquant sur le grisé activait le bouton recouvert.
- **Solution** : tirette rattachée à la racine de la fenêtre comme le volet ; voiles opaques à la souris et clic extérieur consommé.
- **Source** : ui/widgets/nuancier/drawer.py, tests/test_ui_nuancier.py

### 2026-12-15 · Correction · Variante dépliée puis repliée aussitôt au clic
- **Composant** : App
- **Changement** : un clic sur une variante dans le panneau Propriétés la sélectionne et la déplie durablement ; un second clic sur son en-tête la replie.
- **Problème** : la sélection dépliait la ligne, puis le même clic basculait le chevron et la repliait.
- **Solution** : le clic ne bascule le chevron que si la sélection n'a pas déjà changé l'état.
- **Source** : ui/widgets/variants_list.py, tests/test_ui_variants_select.py

### 2026-12-15 · Mise à jour · Mise à jour : bannière refermable, notes sans empreintes
- **Composant** : App
- **Changement** : une nouvelle version s'annonce dans une bannière sous la barre de recherche (« Version X disponible », « Voir les nouveautés », « × » qui la masque pour la session, réaffichée pour une version plus récente) au lieu du lien de la barre d'état ; la fenêtre de mise à jour et les Réglages n'affichent plus le bloc « Empreintes SHA-256 », seulement les nouveautés.
- **Problème** : l'annonce passait inaperçue dans le pied de fenêtre ; les notes affichaient les empreintes de la release.
- **Solution** : `_UpdateBanner` (habillage de la bannière « À convertir ») ; `updater.display_notes` filtre l'affichage, la vérification SHA-256 du téléchargement lit toujours les notes brutes.
- **Source** : ui/main_window.py, core/updater.py, core/locales/en_main.py, tests/test_ui_window.py, tests/test_update_dialog.py

### 2026-12-15 · Mise à jour · Barre latérale et grille : marges, logo, collections vides
- **Composant** : App
- **Changement** : la marge entre le panneau gauche et la première colonne de vignettes est égale à l'écart entre vignettes (tous zooms, toutes largeurs) ; la pastille bleue sur le logo est retirée ; la marge sous « Corrections » est la même que sous le bloc Dossiers ; bloc Collections vide : « Aucune collection pour l'instant, créer ? », où « créer » (lien souligné) fait comme le « + ».
- **Problème** : marges irrégulières (16/8 px, filets de 28 px) ; pastille sans utilité ; état vide sans action.
- **Solution** : `setViewportMargins` de la grille ; filets de 11 px et pied de bloc de 5 px ; texte riche avec lien dans `CollectionsPanel.empty`.
- **Source** : ui/widgets/grid.py, ui/widgets/library_switcher.py, ui/widgets/folders_tree.py, ui/widgets/sidebar.py, ui/widgets/collections_panel.py, core/locales/en_catalogue.py, tests/test_ui_window.py, tests/test_ui_collections.py

### 2026-12-14 · Ajout · Bloc Collections : recherche, ajout, renommage ; blocs ouverts par leurs actions
- **Composant** : App
- **Changement** : l'en-tête du bloc Collections porte une loupe (filtre sans accents ni casse, Échap pour fermer, « Aucune collection ne correspond. »), un « + » (nouvelle collection), un crayon (renommer la collection active) et le menu « … ». Dans tous les blocs de la barre latérale, une action de l'en-tête ou du menu « … » ouvre d'abord le bloc s'il est replié (sauf épingler, masquer, réorganiser).
- **Problème** : créer ou retrouver une collection passait par le menu contextuel ; la loupe des Tags restait sans effet visible sur un bloc replié.
- **Solution** : boutons calqués sur ceux des Tags (`CollectionsPanel.search_btn/add_btn/edit_btn`) ; ouverture générique dans `SidebarSection` ; boutons d'en-tête ramenés à 22 px pour que quatre boutons et le titre tiennent.
- **Source** : ui/widgets/collections_panel.py, ui/widgets/sidebar.py, ui/main_window.py, core/locales/en_catalogue.py, tests/test_ui_collections.py, tests/test_sidebar_autoopen.py

### 2026-12-14 · Mise à jour · Fenêtre principale au design Lovable
- **Composant** : App
- **Changement** :
  - barre latérale : lignes en pilules (fond doux et texte accent pour l'entrée active, compteurs en pastilles), en-têtes en petites capitales espacées, sélecteur de bibliothèque avec logo, pastille de couleur et « nom · nombre », carte machine avec tuile clé et barres de signal ;
  - barre de recherche : 52 px, zoom regroupé, pastilles des filtres actifs + « Tout effacer » (ligne masquée sans filtre), compteur « N motifs » retiré (il reste dans la barre d'état) ;
  - grille : en-tête « bibliothèque / titre de la vue / N sélectionné(s) », cartes arrondies, cœur rond animé, ombre plus discrète qui n'est plus coupée par un rectangle ;
  - barre d'état : informations centrées ;
  - largeurs par défaut 232 / 304 px (panneaux toujours redimensionnables).
- **Problème** : la fenêtre principale ne suivait pas la maquette ; l'ombre des vignettes survolées était tronquée.
- **Solution** : rendu seul (constantes, délégués, QSS), aucune logique ni flux modifié ; ombre contenue dans la marge de la cellule.
- **Source** : ui/widgets/{active_bar,sidebar,library_switcher,machine_card,folders_tree,tag_tree,tags_panel,filter_bar,grid,hover_fx,key_files_view}.py, ui/main_window.py, ui/theme/apply.py, core/locales/en_main.py

### 2026-12-14 · Mise à jour · Vérification des nouvelles versions à chaque lancement
- **Composant** : App
- **Changement** : au lancement, l'app vérifie en tâche de fond (après l'affichage de la fenêtre) si une nouvelle version existe, à chaque ouverture au lieu d'une fois par 24 h ; l'option devient « Ne pas vérifier les nouvelles versions » (Réglages › Général › Mises à jour).
- **Problème** : une nouvelle version pouvait passer inaperçue jusqu'à 24 h ; l'option était formulée à l'envers de la demande.
- **Solution** : `check_if_due(0)` au démarrage ; interrupteur inversé sur le même réglage `update_auto_check` (aucune migration).
- **Source** : ui/update_service.py, ui/main_window.py, ui/widgets/settings/general.py, core/locales/en_settings_key.py, tests/test_ui_main.py

### 2026-12-14 · Mise à jour · Icône du Dock et nom « Broderie Catalogue »
- **Composant** : App
- **Changement** : l'icône de l'app (Dock, Finder, .app) pose le nouveau logo sur une tuile gris clair ; lancée depuis les sources, l'app s'appelle « Broderie Catalogue » dans le Dock au lieu de « Python ».
- **Problème** : logo sans fond dans le Dock et nom « Python » au survol en développement.
- **Solution** : `assets/icon.png` régénéré (`packaging/make_icon_png.py`, tuile `hover_strong`) et utilisé comme icône de fenêtre hors .app ; `CFBundleName` du processus renommé via PyObjC avant la création de l'application. L'icône du .app (Finder) suit au prochain build.
- **Source** : main.py, packaging/make_icon_png.py, assets/icon.png

### 2026-12-14 · Mise à jour · Nouveau logo, écran de démarrage et illustrations des états vides
- **Composant** : App
- **Changement** : logo tricolore (lames texte / gris, aiguille accent) pour l'icône, l'écran de démarrage, « À propos » et la fenêtre de mise à jour ; écran de démarrage redessiné (logo 88 px, « Chargement de la bibliothèque… », barre de progression, fondu de 200 ms) ; états vides illustrés par des dessins au trait (bibliothèque, nuancier).
- **Problème** : identité et états vides différents de la maquette Lovable.
- **Solution** : SVG repris du prototype dans `assets/branding` et `assets/illustrations` ; `illustrations.logo()` recolore le logo selon le thème ; la pile de pictogrammes reste en secours si une illustration manque. Spec de référence : `docs/lovable/SPEC_UI.md`.
- **Source** : assets/branding/logo-mark.svg, assets/illustrations/, ui/theme/illustrations.py, ui/splash.py, ui/widgets/empty_state.py, packaging/make_icon_png.py

### 2026-12-14 · Mise à jour · Thème : jetons et styles alignés sur le design Lovable
- **Composant** : App
- **Changement** : jetons jour/nuit (papier, bords, barres, menus, champs) repris du design Lovable ; boutons 32 px (survol, appui, désactivé), champs 32 px, rayons 14 (cartes, panneaux, fenêtres flottantes) / 10 (bannières, menus, contrôle segmenté), badges et pastilles de filtre en pilules, barre d'état 28 px, rôle « pageTitle » ; ombres des vignettes « card » → « pop » au survol.
- **Problème** : le rendu s'écartait de la maquette Lovable (rayons, hauteurs, ombres, teintes).
- **Solution** : ajustement des seuls jetons et du QSS global, sans toucher aux widgets ni aux flux.
- **Source** : ui/theme/tokens.py, ui/theme/apply.py, ui/widgets/hover_fx.py, docs/lovable/SPEC_UI.md

### 2026-12-14 14:02 · Ajout · Simuler une version pour tester la mise à jour
- **Composant** : App
- **Changement** : bouton « Simuler une version… » dans Réglages › Général › Mises à jour ; la version saisie (ex. 0.6.9) remplace la vraie pour la recherche de mise à jour, marquée « (simulée) ». Vide = vraie version ; effacée automatiquement après une installation réussie.
- **Problème** : tester la mise à jour imposait de reconstruire l'app avec une version plus ancienne.
- **Solution** : réglage global `update_test_version` lu par `UpdateService.current_version`.
- **Source** : ui/update_service.py, ui/widgets/settings/general.py, core/settings.py

### 2026-12-14 11:47 · Ajout · Glisser des motifs sur « Relais Wi-Fi USB » pour les envoyer sur la clé
- **Composant** : App
- **Changement** :
  - déposer des motifs (grille, vue dossier, favoris) sur l'entrée « Relais Wi-Fi USB » de la barre latérale, ou sur la page Relais, ouvre l'envoi vers la clé
  - pendant un glissement de motifs, les entrées qui ne peuvent pas recevoir le dépôt sont grisées (Dossiers, Tags, autres entrées de la Bibliothèque) ; restent actifs le bloc Machine (déplié s'il était replié, puis rétabli), « Relais Wi-Fi USB » et Collections
- **Problème** : seul le bloc Machine acceptait les motifs ; envoyer sur la clé obligeait à passer par la sélection et le dialogue d'envoi
- **Solution** : `motif_drag` signale le début et la fin du glissement ; `LibraryList` accepte le dépôt sur l'entrée Relais et se grise en mode glissement ; l'envoi passe par le même flux que « Envoyer avec sécurité », hors de la boucle de glissement
- **Source** : `ui/widgets/motif_drag.py`, `ui/widgets/folders_tree.py`, `ui/widgets/key_files_view.py`, `ui/main_window.py`, `tests/test_ui_machine_dock.py`

### 2026-12-14 10:10 · Mise à jour · Build macOS : script de quarantaine dans l'image, fiche .nfo, ménage de dist/
- **Composant** : App
- **Changement** :
  - dans chaque image disque, « Preparer_BroderieCatalogue.command » s'appelle désormais « signature_Apple_BroderieCatalogue.command » (retire la quarantaine com.apple.quarantine et re-signe l'app)
  - l'outil de configuration Developer ID de la racine devient `config_DeveloperID_BroderieCatalogue.command`
  - `dist/BroderieCatalogue.nfo` est créé au premier build (jamais écrasé, éditable) et copié dans chaque image
  - `build_BroderieCatalogue.command` supprime avant le build les `.DS_Store` et les images d'une autre version dans `dist/`
  - `make_lovable_zip.sh` passe de `packaging/` à `scripts/` (outil Lovable, pas du packaging)
- **Problème** : deux rôles possibles pour « signature_Apple », pas de fiche d'information dans l'image, anciennes images et empreintes 0.6.0 qui traînaient dans `dist/`
- **Solution** : un nom par rôle, fiche .nfo créée une seule fois, purge automatique au build ; les deux images restent `dist/Broderie Catalogue vX.Y.Z (Apple Silicon|Intel).dmg` (noms utilisés par la mise à jour automatique)
- **Source** : `build_BroderieCatalogue.command`, `packaging/build_app.sh`, `config_DeveloperID_BroderieCatalogue.command`, `scripts/make_lovable_zip.sh`, `tests/test_notarize.py`

### 2026-12-14 09:45 · Ajout · Tags et familles multilingues (FR/EN) avec alias et fusion
- **Composant** : App
- **Changement** :
  - chaque tag et chaque famille a un libellé français et un libellé anglais ; l'interface affiche celui de la langue active (repli sur l'autre langue, puis sur le nom saisi)
  - alias : « rabbit », « lapin », « bunny » désignent le même tag ; renommer garde l'ancien nom comme alias
  - une seule normalisation (minuscules, sans accents, espaces réduits) pour la recherche, l'autocomplétion et la création ; une saisie déjà connue (FR, EN, alias, vocabulaire) propose le tag existant (« — alias : bunny ») au lieu d'en créer un doublon
  - menu « Traductions et alias… » sur un tag ou une famille ; « Fusionner dans… » aussi pour les familles ; une fusion garde le nom fusionné comme alias
  - migration au démarrage (base sauvegardée avant) : libellés FR/EN remplis depuis le vocabulaire, doublons FR/EN fusionnés automatiquement (ex. « Rabbit » dans « Lapin »)
- **Problème** : un seul nom par tag, en français ; l'anglais n'était que traduit à l'affichage, d'où des doublons « Rabbit » / « Lapin » et des anciens noms perdus au renommage
- **Solution** : identifiant numérique existant conservé, colonnes `label_fr` / `label_en`, index de termes unique (`tag_term`, `tag_family_term`) qui interdit les doublons ; `canonical_name` / `same_as_shown` supprimés
- **Source** : `data/migrations/014.sql`, `core/repos/terms.py`, `core/tag_names.py`, `core/repos/tags.py`, `core/repos/tag_families.py`, `ui/widgets/terms_dialog.py`, `ui/widgets/tags_panel.py`, `ui/widgets/tag_editor.py`

## 0.7.0 — 2026-12-13

> **Vous utilisez la version 0.6.0 ?** Elle signale cette mise à jour mais ne peut pas l'installer elle-même : installez la 0.7.0 une seule fois à la main. Ouvrez Réglages › À propos › « Versions publiées (GitHub) » (ou https://github.com/fazerofgod/broderie-catalogue/releases), téléchargez `BroderieCatalogue-v0.7.0-arm64.dmg` (Mac Apple Silicon) ou `BroderieCatalogue-v0.7.0-x86_64.dmg` (Mac Intel), puis lancez « Installer Broderie Catalogue.command » depuis l'image disque. Vos motifs et réglages sont conservés. Les mises à jour suivantes s'installeront automatiquement depuis l'application.

### 2026-12-13 · Ajout · Publication : choix de la version, contrôle des architectures, sources et réparation de l'app
- **Composant** : App
- **Changement** :
  - `publish_BroderieCatalogue.command` propose la version suivante (ou `--patch`, `--minor`, `--major`, `--version X.Y.Z`), met à jour `packaging/app.conf` et transforme « ## [Non publié] » en « ## X.Y.Z — date » avant de publier
  - `--dry-run` n'écrit plus rien et affiche la version, les notes, les noms des fichiers et les commandes d'envoi
  - chaque image disque est contrôlée (version et architecture réelle de l'app)
  - l'archive des sources est publiée avec les deux images disque
  - chaque image disque contient « Preparer_BroderieCatalogue.command », qui répare une app déjà copiée que macOS dit endommagée
- **Problème** : la version et le CHANGELOG se préparaient à la main, une image d'une mauvaise architecture pouvait passer, les sources n'étaient pas publiées
- **Solution** :
  - `packaging/bump_version.sh` : format vérifié, version plus basse refusée, section « [Non publié] » vide refusée, écritures atomiques avec retour à l'état initial en cas d'échec
  - contrôle `lipo` de l'exécutable de chaque image ; `--intel-dmg` / `--arm64-dmg` pour une image construite sur un autre Mac
  - archive `git archive` vérifiée (aucun fichier local ni secret)
  - noms de fichiers publiés limités à lettres, chiffres, `.`, `_` et `-`
  - le préparateur retire la quarantaine, puis signe l'app en ad hoc sauf si elle porte une signature Developer ID
- **Source** : publish_BroderieCatalogue.command, packaging/publish_release.sh, packaging/bump_version.sh, packaging/preparer.command, packaging/build_app.sh, tests/test_regressions_lot2.py

### 2026-12-13 · Ajout · Fenêtre de mise à jour avec la liste des nouveautés
- **Composant** : App
- **Changement** :
  - quand une nouvelle version est trouvée, une fenêtre affiche la version installée, la nouvelle et sa date, puis la liste des changements rangée en Nouveautés, Améliorations et Corrections
  - boutons : Télécharger la mise à jour (puis Installer et relancer), Ouvrir la page de la version (quand le téléchargement automatique est impossible), Me le rappeler plus tard, Ignorer cette version
  - nouvelle commande « Vérifier les mises à jour… » dans le menu de l'application et dans Aide
- **Problème** : une nouvelle version n'était signalée que par un bandeau menant aux Réglages ; si le téléchargement automatique échouait, l'utilisateur n'avait pas d'autre issue
- **Solution** :
  - notes de version lues avec l'analyseur du CHANGELOG ; vérification hors de l'interface, 5 s au plus au démarrage
  - la fenêtre reprend un téléchargement en cours ou terminé à sa réouverture
  - seule une page https de github.com peut être ouverte ; le bouton « Ouvrir la page de la version » existe aussi dans Réglages › Mises à jour
- **Source** : ui/widgets/update_dialog.py, core/updater.py, core/changelog.py, ui/update_service.py, ui/main_window.py, ui/widgets/settings/general.py, tests/test_update_dialog.py, tests/test_version.py

### 2026-12-13 · Ajout · Noms des tags et des familles en anglais
- **Composant** : App
- **Changement** : en interface anglaise, les tags automatiques (« Lapin » → « Rabbit », « Sapin de Noël » → « Christmas tree »…), les 13 familles intégrées, « Style », « Personnalisés » et les tags de classement s'affichent en anglais dans le panneau des tags, les fiches, le classement, les suggestions et le message de fin d'analyse ; la recherche les trouve dans les deux langues ; un tag renommé par l'utilisateur garde son nom
- **Problème** : ces noms sont enregistrés en français ; passer l'interface en anglais ne les changeait pas
- **Solution** : la base reste en français, seul l'affichage traduit (`core/tag_names.py`, 204 libellés anglais ajoutés à `labels.json`). En anglais, saisir « rabbit » réutilise le tag « Lapin » au lieu d'en créer un doublon. La boîte « Fusionner dans… » précise le nom stocké quand deux tags s'affichent pareil (« Girl (Fille) »)
- **Source** : core/tag_names.py, core/autotags.py, assets/models/siglip/labels.json, ui/widgets/tags_panel.py, tag_chip.py, tag_editor.py, properties.py, classify_panel.py, ui/main_window.py, tests/test_tag_names.py

### 2026-12-13 · Mise à jour · Icône de l'application tirée du nouveau logo
- **Composant** : App
- **Changement** : le .app affiche le logo (cerceau, points brodés, aiguille) sur un carré arrondi vert d'eau au lieu des initiales sur dégradé
- **Problème** : l'icône du Dock et du Finder ne correspondait pas au logo de l'application
- **Solution** : `assets/icon.png` (1024 px, grille macOS) produit par `packaging/make_icon_png.py` depuis `assets/branding/logo-mark.svg`, à relancer si le logo change ; `ICON` activé dans `packaging/app.conf`
- **Source** : packaging/make_icon_png.py, assets/icon.png, packaging/app.conf

### 2026-12-13 · Correction · Changement de langue juste après l'ouverture
- **Composant** : App
- **Changement** : la surveillance des dossiers, la vérification de mise à jour et la sauvegarde planifiée démarrent aussi quand la langue est changée dans les secondes qui suivent l'ouverture
- **Problème** : leur démarrage différé (1,5 s) visait l'ancienne fenêtre, détruite par le changement de langue ; la nouvelle ne les lançait jamais
- **Solution** : le démarrage en attente est reporté sur la nouvelle fenêtre ; le minuteur de l'ancienne meurt avec elle
- **Source** : main.py, ui/restart.py, tests/test_i18n.py

### 2026-12-13 · Ajout · Changement de langue sans redémarrage
- **Composant** : App
- **Changement** : choisir Français ou English dans Réglages › Général applique la langue tout de suite ; la fenêtre principale est reconstruite dans la nouvelle langue (taille, position, thème et bibliothèque conservés ; sélection, filtres, défilement et dialogues ouverts sont perdus)
- **Problème** : le changement de langue exigeait de relancer l'application
- **Solution** : nouvelle fenêtre sur le même contexte, puis suppression de l'ancienne. Les connexions des services vers la fenêtre passent par des méthodes liées, que Qt coupe à sa destruction ; la conversion retire ses contrôles d'occupation ; le dialogue Réglages est supprimé à sa fermeture. Pendant un envoi, une indexation, une conversion, une copie USB, une mise à jour ou une sauvegarde, la relance est proposée comme avant
- **Source** : ui/restart.py (`switch_language`, `apply_locale`), ui/widgets/settings/language.py, ui/main_window.py, ui/convert_service.py, ui/context.py, tests/test_i18n.py

### 2026-12-13 · Refactoring · Plus aucun texte traduit figé au chargement
- **Composant** : App
- **Changement** : les libellés autrefois calculés une seule fois au démarrage (constantes de module, attributs de classe, valeurs par défaut) le sont désormais à chaque usage ; constantes renommées en fonctions (`NO_EXP` → `no_exp_text()`, `DENSITIES` → `densities()`, raccourcis clavier…)
- **Problème** : 193 appels de traduction, répartis dans 46 fichiers, restaient dans la langue du lancement ; ils bloquaient le changement de langue sans redémarrage
- **Solution** : une fonction sans argument par constante, `None` puis traduction dans le corps pour les arguments par défaut ; le test `test_e_no_module_level_tr` couvre maintenant tout `core/` et `ui/`
- **Source** : core/shortcuts.py, core/send_report.py, ui/widgets/cards.py, ui/dialogs.py, tests/test_i18n_coverage.py (et 55 autres fichiers)

### 2026-12-13 · Ajout · Logo et écran de démarrage
- **Composant** : App
- **Changement** : un logo (cerceau, points brodés, aiguille) sert d'icône de fenêtre et figure dans Réglages › À propos ; un écran de démarrage (logo, nom, « Chargement… ») s'affiche pendant l'ouverture, puis s'efface en fondu
- **Problème** : l'application n'avait ni logo ni écran de démarrage ; seule l'icône du .app était générée (initiales)
- **Solution** : SVG fait maison en `currentColor`, recoloré avec la couleur d'accent du thème (jour ou feutré) via `illustrations.pixmap()` ; démarrage jamais retardé, fondu de 150 ms coupé si « Réduire les animations » est actif ; l'icône du .app est inchangée
- **Source** : assets/branding/logo-mark.svg, ui/splash.py, main.py, ui/widgets/settings/advanced.py, tests/test_ui_theme.py

### 2026-12-11 · Mise à jour · Fond des vignettes neutre et identique dans les deux thèmes
- **Composant** : App
- **Changement** : les vignettes reposent sur un même gris neutre (#EDEFF2) en jour et en feutré, au lieu de #F4F4F6 (jour) et d'un gris chaud #E6E6E2 (feutré)
- **Problème** : avec le nouveau fond de fenêtre #F8F9FA, les vignettes du thème jour se confondaient avec la grille
- **Solution** : jeton `paper` unique, assez clair pour garder les fils lisibles, avec des contours et le cœur à plus de 3:1 (tests de thème) ; l'export PDF reste sur fond blanc
- **Source** : ui/theme/tokens.py ; captures hors écran de la fenêtre de démonstration

### 2026-12-11 · Ajout · Emplacements du logo et des illustrations
- **Composant** : App
- **Changement** : nouveaux dossiers `assets/branding/` et `assets/illustrations/`, embarqués dans l'application, et fonction `ui/theme/illustrations.pixmap()` qui affiche un SVG net sur écran Retina, recoloré selon le thème (`currentColor`)
- **Problème** : le logo, le splash et les illustrations attendus de la refonte n'avaient ni emplacement ni chargeur
- **Solution** : même rendu que les icônes (`ui/theme/icons.py`) ; un fichier absent donne une image vide au lieu d'une erreur
- **Source** : ui/theme/illustrations.py, packaging/app.conf (PY_DATA), tests/test_ui_theme.py

### 2026-12-11 · Mise à jour · Palette plus aérée pour les deux thèmes
- **Composant** : App
- **Changement** : fond de fenêtre gris très clair (#F8F9FA) au lieu de blanc pur en jour, d'où des cartes blanches qui se détachent ; panneaux #F2F3F5 et filets #E5E7EB. En feutré : fond #16181D, cartes #1E2028, panneaux #1A1C23, filets #2C2E35
- **Problème** : en jour, fond et cartes étaient tous deux blancs, donc sans relief
- **Solution** : correspondance du cahier de refonte appliquée aux jetons `left_b`, `surface_raised`, `left_a`/`right_a` et `border` ; contrastes vérifiés par les tests de thème
- **Source** : ui/theme/tokens.py, docs/lovable/BRIEF.md

### 2026-12-11 · Correction · Section 0.6.0 du journal des modifications
- **Composant** : Doc
- **Changement** : les entrées publiées le 2026-12-07 sont regroupées sous « 0.6.0 — 2026-12-07 » ; « [Non publié] » ne garde que le travail postérieur ; l'introduction ne dit plus qu'aucune version n'est publiée
- **Problème** : la release v0.6.0 était publiée sur GitHub alors que le journal la présentait encore comme non publiée
- **Solution** : découpage d'après le contenu des commits (cc7feca publié ; bbb9ccc postérieur, car il renomme les .dmg que la release porte encore sous l'ancien nom) ; le test de compatibilité avec `publish_release.sh` accepte désormais les titres de release
- **Source** : CHANGELOG.md, tests/test_changelog.py, release GitHub v0.6.0

### 2026-12-09 · Ajout · Dossier de redesign UI pour Lovable
- **Composant** : Doc
- **Changement** : nouveau dossier `docs/lovable/` (cahier des charges, prompt prêt à coller, données fictives, paires FR→EN, manifeste) et script `packaging/make_lovable_zip.sh` qui produit une archive propre du code pour Lovable
- **Problème** : le redesign complet de l'interface (logo, splash, design system, double thème, FR/EN) est confié à Lovable, qui ne peut pas exécuter l'app PySide6
- **Solution** : Lovable reçoit le code en référence et produit un prototype React avec données fictives, retranscrit ensuite dans les tokens et le QSS Qt ; l'archive exclut environnements, artefacts, sauvegardes personnelles, configuration locale et le modèle ONNX
- **Source** : `docs/lovable/`, `packaging/make_lovable_zip.sh`

### 2026-12-07 · Mise à jour · Présentation : clé LILYGO T-Dongle S3 recommandée
- **Composant** : Doc
- **Changement** : la description GitHub et le README indiquent que le projet est optimisé pour la clé LILYGO T-Dongle S3, avec la fiche du fabricant, le lien d'achat en France (Amazon) et une photo de la clé en tête du README ; le champ « Website » du dépôt pointe vers la fiche LILYGO. Nouvelle section « Comment ça marche » : schéma Mac → clé → machine et parcours complet (matériel, installation, assistant en 4 étapes, branchement sur la machine, envoi) ; liste des fonctionnalités remise sous son titre ; photo et liens repris dans la section « Clé réelle ».
- **Problème** : la clé à acheter n'était pas indiquée aux visiteurs.
- **Solution** : encart « Clé recommandée » dans README.md (l'encart About de GitHub n'accepte pas d'image) ; description et site du dépôt via `gh repo edit`.
- **Source** : README.md, réglages du dépôt GitHub

### 2026-12-07 · Mise à jour · Publication automatisée des versions Apple Silicon et Intel
- **Composant** : App
- **Changement** : `publish_BroderieCatalogue.command` (double-clic) enchaîne vérifications (gh, visibilité du dépôt, release existante, CHANGELOG, git), tests, build Apple Silicon puis Intel, SHA256SUMS.txt, tag annoté, push, release en brouillon, upload puis publication. Options : `--beta`, `--notes-file`, `--yes`, `--dry-run`, `--skip-tests`, `--skip-build`, `--no-git`. Un brouillon laissé par un échec est repris en relançant la même commande. Les assets sont nommés `BroderieCatalogue-vX.Y.Z-arm64.dmg` et `-x86_64.dmg`. Corrige aussi la mise à jour intégrée, qui ne trouvait jamais l'image.
- **Problème** : GitHub remplace les espaces des noms d'assets (« Broderie.Catalogue.v0.6.0.Apple.Silicon.dmg »), alors que l'app cherchait « Broderie Catalogue v0.6.0 (Apple Silicon).dmg ». Le script annonçait aussi « (public) » pour un dépôt privé.
- **Solution** : noms sans espace (`updater.release_asset_name`), anciens noms et formes « pointées » toujours acceptés par la recherche d'asset ; liens physiques temporaires dans dist/ pour renommer sans toucher aux .dmg locaux ; visibilité réelle lue via `gh repo view` avec avertissement si le dépôt est privé.
- **Source** : packaging/publish_release.sh, publish_BroderieCatalogue.command, core/updater.py, tests/test_regressions_lot2.py ; README.md (section Téléchargement), docs/INSTALLATION.md (§ 4)

### 2026-12-07 · Correction · Plantage des questions « Oui / Non » (changement de langue)
- **Composant** : App
- **Changement** : choisir une langue dans les Réglages affiche bien la fenêtre « Redémarrer maintenant / Plus tard » au lieu de lever une erreur. Corrige aussi toutes les autres questions à deux boutons et le choix « Exporter en .zip / Partager quand même ».
- **Problème** : `RuntimeError: Internal C++ object (QPushButton) already deleted` dans `dialogs.question` : les micro-interactions globales (`micro_fx`) faisaient invalider la référence du premier bouton dès l'ajout du second.
- **Solution** : cause racine dans `micro_fx` : son filtre d'événements global appelait `parentWidget()` sur chaque bouton, ce qui faisait invalider par PySide les boutons d'une QMessageBox (l'erreur revenait au survol, pendant `exec()`). Il lit désormais une marque `noFx` posée sur le bouton (« + » de l'ajout rapide) ; les boutons par défaut et d'échappement sont en plus relus par leur rôle (`dialogs._by_role`).
- **Source** : ui/widgets/micro_fx.py, ui/widgets/quick_add.py, ui/dialogs.py, ui/share.py, tests/test_ui_qa_fixes.py

## 0.6.0 — 2026-12-07

Travail du 2026-12-05 après-midi au 2026-12-07, publié dans la release v0.6.0 (déduit : entrées de cc7feca ; celles de bbb9ccc sont postérieures).

### 2026-12-07 · Ajout · Interface en anglais (choix de la langue dans les Réglages)
- **Composant** : App
- **Changement** : Réglages › Général › Langue : Automatique (système), Français ou English. Le choix est enregistré (réglage global `ui_language`) ; une fenêtre explique que la langue s'applique au redémarrage et propose « Redémarrer maintenant » (relance automatique de l'app) ou « Plus tard ». Toute l'interface est traduite (menus, barre latérale, filtres, Propriétés, Activité, flux de broderie, bobines, liste de courses, export PDF, catalogue, clé et Réglages) ainsi que les messages d'état et d'erreur. Le CHANGELOG et la documentation restent en français. Nombres, dates et pluriels suivent la langue. Les données (noms de tags, bibliothèques, bobines, couleurs enregistrées) ne sont pas traduites.
- **Problème** : interface uniquement en français, textes codés en dur dans chaque écran.
- **Solution** : `core/i18n.py` (`tr` / `trn`, clé = texte français source), catalogues anglais par domaine dans `core/locales/en_*.py` (~2 950 entrées), langue fixée au démarrage avant le chargement de l'interface, relance propre après fermeture de la base (`ui/restart.py`). Tests de couverture : chaque texte traduit a son entrée anglaise, aucun texte visible oublié, gabarits cohérents.
- **Source** : core/i18n.py, core/locales/, ui/restart.py, ui/widgets/settings/language.py, main.py, core/settings.py, ui/ et core/ (enveloppement des textes), tests/test_i18n*.py, tests/i18n_migrated/

### 2026-12-07 · Mise à jour · Thèmes « Atelier de jour » et « Atelier feutré »
- **Composant** : App
- **Changement** : Réglages › Général › Apparence propose « Atelier de jour » (par défaut, blanc et épuré), « Atelier feutré » (sombre doux, tons ardoise) et « Système » (suit uniquement l'apparence de macOS ; la bascule selon l'heure est supprimée). Nouvelles palettes, 12 jetons sémantiques ajoutés (surfaces surélevées, bordures fortes, champs de saisie, badges, ombres, fonds d'alerte, illustration de la machine). Composants harmonisés : rayons 6/8/12, hauteur de contrôle unique, boutons secondaires, contrôles segmentés unifiés, champs de recherche avec loupe, anneau de focus 2 px, badges et compteurs, états vides. Les textes secondaires ne sont plus affichés en transparence (contraste 2,2:1 → 6,2:1 en jour, 2,7:1 → 6,6:1 en feutré).
- **Problème** : palettes à retravailler, couleurs en dur restantes, styles de composants hétérogènes, textes secondaires peu lisibles.
- **Solution** : jetons dans `ui/theme/tokens.py` seulement (contrastes vérifiés par test), feuille de style `ui/theme/apply.py`, contrôleur sans horloge (`ui/theme/clock.py` supprimé), helper `tokens.for_palette`. Valeur enregistrée `theme_mode` inchangée ; absente ou inconnue → Atelier de jour.
- **Source** : ui/theme/, ui/style.py, ui/widgets/general_settings.py, ui/widgets/ (ombres, switch, état vide, recherche), tests/test_ui_theme.py

### 2026-12-07 · Mise à jour · Assistant clé : mot de passe Wi-Fi obligatoire
- **Composant** : App
- **Changement** : à l'étape Wi-Fi de « Configurer une nouvelle clé », « Continuer » reste grisé tant que le mot de passe est vide ; le champ affiche « Obligatoire » et le message « À corriger : Saisissez le mot de passe du Wi-Fi. » apparaît. Le cas « Garder le Wi-Fi déjà enregistré » n'est pas concerné.
- **Problème** : un mot de passe vide était accepté (réseau ouvert) et la clé restait sans Wi-Fi utilisable.
- **Solution** : contrôle ajouté dans la page de l'assistant seulement ; `core/contract.validate_wifi` (miroir du firmware) inchangé.
- **Source** : ui/onboarding/key_setup_wizard.py, tests/test_key_setup.py

### 2026-12-07 · Mise à jour · Assistant clé : bouton « Installer le logiciel » et étapes horizontales
- **Composant** : App
- **Changement** : dans « Configurer une nouvelle clé », dès que la clé est prête (identifiée en mode BOOT), le bouton principal « Continuer » devient « Installer le logiciel » et lance l'installation au clic, sans confirmation ; il redevient « Continuer » une fois le logiciel écrit. Le bouton dans la page et la confirmation en ligne sont supprimés. Les étapes (Logiciel › Wi-Fi › Liaison › Prête) s'affichent en ligne en haut de chaque page au lieu de la colonne de gauche.
- **Problème** : deux clics (bouton dans la page puis confirmation) pendant que « Continuer » restait grisé ; étapes verticales sur le côté.
- **Solution** : texte du bouton propre à la page (`QWizardPage.setButtonText`), `validatePage` qui installe et reste sur la page ; barre d'étapes horizontale déplacée en tête de la page courante. La mise à jour guidée garde son enchaînement automatique et « Réessayer ».
- **Source** : ui/onboarding/key_setup_wizard.py, tests/test_key_setup.py

### 2026-12-07 11:15 · Correction · Mise à jour de la clé possible même quand elle est injoignable
- **Composant** : App
- **Changement** : « Mettre à jour la clé… » (menu Machine, Réglages > Clé, bandeau de la clé) reste proposé quand la clé est injoignable ou que sa version n'a jamais été vue ; le libellé devient « Mettre à jour la clé (USB)… » quand l'OTA est impossible (hors ligne, ou logiciel < 1.3.0). La dernière version vue est mémorisée (réglage `key_last_firmware`, effacé quand la clé est oubliée). L'assistant ouvert pour une mise à jour ne présélectionne plus « Wi-Fi seulement », ne valide plus une clé « branchée normalement » et se rouvre sur l'étape d'installation s'il était déjà ouvert. Messages Wi-Fi : mention explicite du 2,4 GHz (clé introuvable, Mac en 5/6 GHz).
- **Problème** : le bouton dépendait d'un constat en mémoire (vide après redémarrage de l'app, absent clé hors ligne) ; l'assistant concluait « déjà installé » et on pouvait continuer sans jamais mettre à jour.
- **Solution** : état `pending` / `unknown` / `offer` / `needs_usb` dans KeyUpdateService, notification avec la marche à suivre (BOOT), mode « mise à jour » de l'assistant.
- **Source** : ui/key_update.py, ui/main_window.py, ui/onboarding/key_setup_wizard.py, ui/widgets/machine_card.py, ui/widgets/settings/key.py, ui/widgets/key_files_view.py, core/key_setup.py, core/settings.py, tests/test_key_update.py, tests/test_key_setup.py

### 2026-12-07 11:15 · Ajout · Mise à jour de la clé guidée pas à pas
- **Composant** : App
- **Changement** : en mode « mise à jour », l'étape d'installation affiche cinq étapes (débrancher, BOOT + rebrancher, installation, redémarrage, vérification de la version) validées uniquement par l'état USB détecté (⏳ / ✓ / ⚠), avec « Réessayer » et « Annuler ». L'installation démarre seule une fois la puce identifiée ; « Continuer » n'est actif qu'une fois la version attendue vérifiée (USB, sinon /status).
- **Problème** : l'utilisateur devait deviner chaque manipulation (BOOT, rebranchement) sans retour sur ce que l'app voyait.
- **Solution** : machine à états pilotée par `usb_state` (même cadence) ; la version est lue par USB via `key_setup.usb_firmware()` (bcdDevice).
- **Source** : ui/onboarding/key_setup_wizard.py (FlashPage), core/key_setup.py, tests/test_key_setup.py

### 2026-12-07 11:15 · Mise à jour · Version annoncée dans le descripteur USB
- **Composant** : Clé
- **Version clé** : 1.5.0
- **Changement** : le logiciel annonce sa version dans bcdDevice (0x0150 = 1.5.0) ; les versions précédentes annoncent 0x0100, lu par l'app comme « version inconnue (<= 1.4) ».
- **Problème** : — (la version n'était lisible que par le Wi-Fi)
- **Solution** : l'app lit bcdDevice via ioreg pour vérifier l'installation sans Wi-Fi.
- **Source** : firmware/t-dongle-s3/BerninaKey/storage.cpp, app.h

### 2026-12-07 11:05 · Correction · Bouton « Configurer une nouvelle clé » coupé
- **Composant** : App
- **Changement** : le bouton du bloc Machine (barre gauche) s'appelle désormais « Nouvelle clé… » ; son nom accessible reste « Configurer une nouvelle clé : logiciel, Wi-Fi et liaison ».
- **Problème** : le libellé long dépassait la largeur utile du panneau gauche (180-220 px) et apparaissait coupé des deux côtés (« onfigurer une nouvelle cl »).
- **Solution** : libellé court qui tient à la largeur minimale ; l'assistant garde son titre complet ailleurs.
- **Source** : ui/main_window.py (key_setup_btn), tests/test_ui_shell.py

### 2026-12-07 07:30 (approx.) · Mise à jour · Mise à jour d'une clé déjà reliée sans ressaisir le Wi-Fi
- **Composant** : App
- **Changement** : Après l'installation du logiciel, l'étape Wi-Fi de l'assistant propose « Garder le Wi-Fi déjà enregistré dans la clé » (cochée) quand la clé est déjà connue de l'app : « Continuer » mène directement à la Liaison sans réécrire BERNINA.CFG. La Liaison affiche « ✓ Logiciel de la clé à jour (X.Y.Z) » quand la version correspond. Clé neuve : Wi-Fi toujours obligatoire.
- **Problème** : Le flash conserve la NVS donc le Wi-Fi, mais l'assistant faisait ressaisir le mot de passe.
- **Solution** : Case décochable (le bouton Retour de la Liaison permet de saisir les identifiants si la clé n'est pas retrouvée).
- **Source** : ui/onboarding/key_setup_wizard.py, tests/test_key_setup.py

### 2026-12-07 06:35 · Correction · Corrections après la QA finale
- **Composant** : App
- **Changement** : Le simulateur de clé accepte comme le firmware un entier écrit en flottant (50.0) et refuse 50.5 en 422, accepte `{"identify": false}` et une puissance d'émission à 0,001 près. L'onglet Activité tient dans un panneau droit de 290 px : les boutons de la file passent sur deux rangées et la barre d'onglets ajuste la taille du texte puis élide proprement (info-bulle avec le nom complet). Il n'y a plus qu'un seul réglage de veille automatique par écran : Paramètres › Clé garde « Veille après » en détail, l'onglet Clé USB garde son menu, désactivé avec « Non disponible » quand la clé ne signale pas de délai. Résidus « Clé Brodeuse » retirés des commentaires.
- **Problème** : Écarts de comportement entre simulateur et firmware, débordements à la largeur par défaut du panneau droit, deux contrôles pour le même réglage de veille.
- **Solution** : Validation partagée alignée sur `intIn` du firmware, FlowLayout pour les actions de la file, largeurs d'onglets proportionnelles au texte, option `with_delay` des actions de la clé.
- **Source** : core/contract.py, emulation_key/handlers.py, ui/widgets/activity_panel.py, ui/widgets/right_panel.py, ui/widgets/key_actions.py, ui/widgets/settings/key.py, tests/test_key_config.py, tests/test_ui_activity.py

### 2026-12-07 06:22 · Mise à jour · « Clé Brodeuse » devient « Relais Wi-Fi USB »
- **Composant** : App
- **Changement** : La clé s'appelle « Relais Wi-Fi USB » dans la barre gauche, la page centrale et les menus. Sa ligne de la barre gauche affiche l'état « Connecté » ou « Non connecté ».
- **Problème** : Le nom « Clé Brodeuse » était peu clair, et l'état de la connexion n'était visible qu'en ouvrant la page.
- **Solution** : Libellés renommés et état affiché directement sur la ligne de la barre gauche.
- **Source** : ui/widgets/folders_tree.py, ui/widgets/key_files_view.py, ui/main_window.py

### 2026-12-07 06:22 · Mise à jour · Onglets du panneau droit autour de la clé
- **Composant** : App
- **Changement** : Les onglets du panneau droit sont Propriétés, Favoris, Clé USB, Activité. L'onglet « Clé USB » n'apparaît que si la clé est détectée. Sur la page Relais, Favoris et Activité sont masqués et « Clé USB » est ouvert par défaut. Un clic sur une vignette ouvre Propriétés, et la roue crantée du bloc machine ouvre l'onglet Clé USB.
- **Problème** : Les onglets restaient les mêmes quelle que soit la page ou l'état de la clé, et les accès à la gestion de la clé étaient dispersés.
- **Solution** : Synchronisation des onglets selon la page affichée et la présence de la clé (_sync_right_tabs).
- **Source** : ui/main_window.py (_sync_right_tabs), tests/test_ui_relay_tabs.py

### 2026-12-07 06:22 · Ajout · Toutes les options de la clé dans Paramètres › Clé
- **Composant** : App
- **Changement** : Paramètres › Clé regroupe l'état (logiciel à jour ou mise à jour disponible, vérifier la connexion, mettre à jour), l'énergie et l'écran, les actions (ouvrir le contenu, réveiller, veille, délai, écran, identifier), la maintenance (redémarrer, vider, réinitialiser le Wi-Fi), le lien et le Wi-Fi. Les actions sont partagées avec l'onglet Clé USB : une seule opération à la fois.
- **Problème** : Les réglages de la clé étaient éparpillés et certains n'étaient accessibles que depuis une seule page.
- **Solution** : Actions communes regroupées dans key_actions.py et réutilisées par la page des Paramètres.
- **Source** : ui/widgets/key_actions.py, ui/widgets/settings/key.py

### 2026-12-07 06:22 · Correction · Messages de mise à jour de la clé toujours à jour
- **Composant** : App
- **Changement** : Le bandeau, la carte Machine, l'onglet et les Paramètres se mettent à jour quand la version installée change ou quand la clé est oubliée. La carte affiche « Logiciel x.y.z · à jour ». Après une mise à jour réussie, le titre du dialogue devient « Logiciel de la clé à jour ».
- **Problème** : Les messages restaient périmés après une mise à jour ou lorsque la clé n'était plus configurée.
- **Solution** : Rafraîchissement déclenché par le changement de version installée ou par l'oubli de la clé.
- **Source** : ui/key_update.py, ui/widgets/key_update_dialog.py

### 2026-12-07 06:22 · Ajout · Intégration du flux broderie et du catalogue dans les menus
- **Composant** : App
- **Changement** : Le menu Motif et le clic droit proposent Ajouter à la file « À broder », Marquer comme brodé…, Motifs comme celui-ci, Ajouter à une collection, Liste de courses de fils…, Fiche atelier PDF… et Rechercher les doublons…. Le panneau gauche affiche un bloc « Collections ». « Tout envoyer » de la file ouvre l'envoi dans l'ordre de la file.
- **Problème** : Les fonctions de broderie et de catalogue existaient mais restaient difficiles à trouver depuis les menus.
- **Solution** : Entrées de menu et bloc Collections ajoutés dans la fenêtre principale et la barre latérale.
- **Source** : ui/main_window.py, ui/widgets/sidebar.py, tests/test_ui_integration_workflow.py

### 2026-12-07 06:07 · Refactoring · Menu « Ma bibliothèque » simplifié
- **Composant** : App
- **Changement** : Le menu du bloc « Ma bibliothèque » ne propose plus que « Créer une bibliothèque… » et « Paramètres… » : « Changer de bibliothèque… », « Vider le cache et recharger » et « Fusionner des bibliothèques… » sont retirés. Le choix d'une bibliothèque par clic sur sa ligne reste.
- **Problème** : Entrées jugées inutiles par l'utilisateur ; le vidage du cache existait déjà dans Paramètres › Bibliothèques (doublon).
- **Solution** : Entrées, dialogue de fusion et code mort supprimés (module core/library_merge.py et application des données de fusion en attente après indexation). Le cache se vide toujours depuis Paramètres › Bibliothèques.
- **Source** : ui/widgets/library_switcher.py, ui/context.py, core/library_merge.py, tests/test_ui_libraries.py, tests/test_libraries.py, docs/FONCTIONNALITES.md

### 2026-12-06 (soir, approx.) · Ajout · Clic sur un tag unique dans « À valider »
- **Composant** : App
- **Changement** : En mode « À valider », si un motif n'a qu'un seul tag proposé, un clic sur ce tag le valide ; le motif quitte « À valider », se range sous la famille du tag et le motif suivant s'affiche. Raccourci ⌥⇧↩ pour « Passer ».
- **Problème** : Il fallait valider le tag puis naviguer au motif suivant à la main.
- **Solution** : Validation directe au clic sur le tag unique, passage automatique au motif suivant, raccourci « Passer ».
- **Source** : ui/widgets/classify_panel.py, ui/widgets/properties.py, core/shortcuts.py, tests/test_ui_autotags.py

### 2026-12-06 (approx.) · Ajout · Marche à suivre B 570 QE et alerte de fil estimée
- **Composant** : App
- **Changement** : L'étape « Sur la machine » nomme les fichiers réellement écrits (ex. ROSE01.EXP), indique si un .INF est joint ou « .EXP seul », et le cadre à fixer, regroupé par cadre quand plusieurs motifs (« Cadre Moyen : ROSE01, ROSE02 ; Cadre Maxi : JARDIN »). Avertissement non bloquant de fil insuffisant ou juste, calculé aussi sans bobine assignée (bobines mémorisées, sinon bobine de l'inventaire la plus proche si l'écart de couleur ΔE ≤ 8, message « peut-être insuffisant »). Longueurs de fil à l'échelle de la correction enregistrée.
- **Problème** : La marche à suivre ne précisait ni les fichiers ni le cadre, et le fil manquant n'était pas signalé sans bobine assignée.
- **Solution** : Étape alimentée par les fichiers et cadres du transfert, estimation de fil par bobine mémorisée ou la plus proche de l'inventaire.
- **Source** : ui/widgets/send_dialog.py (machine_steps), core/thread_usage.py (stock_notices, estimate_spools, all_notices), core/transfer.py (PlanItem.hoop), ui/widgets/color_step.py

### 2026-12-06 (approx.) · Ajout · Vignettes des fichiers de la clé et tuiles « Envoi… »
- **Composant** : Clé
- **Version clé** : 1.4.0
- **Changement** : Route GET /file?name= (téléchargement) et client KeyClient.download. Les .EXP de la clé absents du catalogue ont une vraie vignette, téléchargée en arrière-plan avec les couleurs du .INF et mise en cache disque par empreinte. Pendant un dépôt ou un envoi, tuiles provisoires « En attente » / « Envoi… 42 % ».
- **Problème** : Les fichiers de la clé absents du catalogue n'avaient pas de vignette, et aucun état n'était visible pendant un dépôt ou un envoi.
- **Solution** : Téléchargement des fichiers depuis la clé, vignette récupérée en arrière-plan, tuiles d'état provisoires.
- **Source** : firmware/t-dongle-s3/BerninaKey/api.cpp, emulation_key/handlers.py, core/key_client.py, core/key_files.py, ui/widgets/key_files_view.py, ui/send_service.py

### 2026-12-06 (approx.) · Mise à jour · Version dans le nom des images disque
- **Composant** : App
- **Changement** : Les images s'appellent « Broderie Catalogue vX.Y.Z (Apple Silicon).dmg » ou « (Intel).dmg » (VERSION de packaging/app.conf, ramenée à 0.6.0). L'ancienne image sans version est supprimée au build ; la recherche de mise à jour accepte les deux noms.
- **Problème** : Impossible de distinguer deux builds.
- **Solution** : Nom de l'image porté par la version, nettoyage de l'ancienne image au build, mise à jour tolérante aux deux noms.
- **Source** : packaging/build_app.sh, build_BroderieCatalogue.command, packaging/publish_release.sh, core/updater.py (dmg_name)

### 2026-12-06 (approx.) · Ajout · Changelog dans les Paramètres
- **Composant** : Doc
- **Changement** : Nouveau fichier CHANGELOG.md embarqué dans l'application, page Paramètres › Changelog (filtre texte, filtre par type et par composant, entrées repliables), bouton « Notes de version » de la page À propos qui l'ouvre, et règle du projet (CLAUDE.md) imposant de tenir ce journal à jour.
- **Problème** : Aucune trace lisible de l'évolution de l'application et de la clé ; les notes de version GitHub n'existent pas tant que rien n'est publié.
- **Solution** : Format unique « une entrée = date, type, titre, Changement / Problème / Solution / Source », lu par core/changelog.py et vérifié par tests/test_changelog.py ; compatible avec l'extraction des notes de packaging/publish_release.sh.
- **Source** : CHANGELOG.md, CLAUDE.md, core/changelog.py, ui/widgets/settings/changelog.py

### 2026-12-06 (après-midi) · Ajout · Clé : énergie et écran
- **Composant** : Clé
- **Version clé** : 1.5.0
- **Changement** : Le logiciel de la clé gère /config (préréglages Réactif, Équilibré, Fraîcheur max ; luminosité PWM, atténuation, mode écran, CPU, économie Wi-Fi, puissance d'émission, LED), /screen (allumer, éteindre, identifier) et /screen/info (couleurs du dernier motif : fil, référence, longueur). Nouveaux écrans « Ne pas retirer » et « Prête pour la machine ». Bouton : appui court = pages, appui de 10 s = oubli du Wi-Fi avec compte à rebours. Côté application : Réglages › Clé › Énergie et écran, action « Identifier la clé », envoi des couleurs à la clé après un transfert.
- **Problème** : La clé chauffait, l'écran restait toujours allumé, aucun retour visuel devant la machine, et l'oubli du Wi-Fi se déclenchait par erreur dès 5 s d'appui.
- **Solution** : Réglages d'énergie pilotables depuis l'application, écran contextuel, appui d'oubli porté à 10 s ; jamais de light sleep ni de deep sleep (la clé reste alimentée et visible en USB). Logiciel compilé mais pas encore flashé sur la clé.
- **Source** : firmware/t-dongle-s3/BerninaKey/config.cpp, firmware/t-dongle-s3/BerninaKey/screen.cpp, core/key_screen.py, ui/widgets/settings/key_energy.py, docs/exploration/2026-12-06-tdongle-s3-ecran-veille.md

### 2026-12-06 (après-midi) · Mise à jour · Fil déduit au marquage « brodé » et journal de broderie
- **Composant** : App
- **Changement** : La consommation de fil est déduite quand on marque un motif « brodé » (et non plus à l'envoi). Un journal de broderie (date, tissu, cerceau, photo) apparaît dans l'onglet Activité ; annuler un marquage re-crédite les bobines.
- **Problème** : Un envoi n'est pas une broderie réalisée : le stock de fil était débité pour des motifs jamais brodés.
- **Solution** : Le débit passe par le marquage « brodé », enregistré dans le journal (migration 013), réversible.
- **Source** : core/thread_usage.py, core/repos/embroidery_log.py, ui/widgets/embroidered_dialog.py, data/migrations/013.sql

### 2026-12-06 (après-midi) · Ajout · File « À broder » et alerte bobine presque vide
- **Composant** : App
- **Changement** : File « À broder » avec ordre conseillé qui regroupe les motifs utilisant les mêmes fils. Avant l'envoi, alerte « bobine presque vide » calculée sur le cumul du lot.
- **Problème** : Changer de fil entre chaque motif fait perdre du temps, et une bobine pouvait se vider en cours de lot sans prévenir.
- **Solution** : Tri par fils communs et cumul des longueurs du lot comparé au reste de chaque bobine.
- **Source** : core/repos/work_queue.py, core/work_order.py, core/thread_usage.py, data/migrations/013.sql

### 2026-12-06 (après-midi) · Ajout · Liste de courses de fils et fiche atelier
- **Composant** : App
- **Changement** : Liste de courses de fils exportable (CSV, PDF, copie dans le presse-papiers) et fiche atelier PDF (aperçu, dimensions, cerceau, ordre des couleurs et des fils).
- **Problème** : Pas de moyen de savoir quels fils manquent ni d'emporter les informations d'un motif à la machine.
- **Solution** : Calcul des besoins à partir des bobines et des motifs choisis, deux dialogues d'export.
- **Source** : core/shopping.py, ui/widgets/shopping_dialog.py, ui/workshop_sheet.py

### 2026-12-06 (après-midi) · Ajout · Motifs similaires, doublons, collections et projets
- **Composant** : App
- **Changement** : Recherche de motifs similaires sur toute la bibliothèque ; détection de doublons avec fusion (fichiers jamais touchés, fusion par sha256, annulable) ; collections et projets.
- **Problème** : Une bibliothèque s'encombre de copies et de variantes ; aucun regroupement libre des motifs.
- **Solution** : Empreintes visuelles déjà calculées réutilisées pour la similarité ; fusion logique en base (les sources restent intactes, règle « sources intouchables ») ; migration 013.
- **Source** : core/similar.py, core/duplicates.py, core/repos/merges.py, core/repos/collections.py, ui/widgets/duplicates_dialog.py, ui/widgets/collections_panel.py, data/migrations/013.sql

### 2026-12-06 (approx.) · Mise à jour · Mode « À valider », Nuancier, onglet « Clé USB »
- **Composant** : Clé
- **Version clé** : 1.4.0
- **Changement** : Mode « À valider » avec bouton Passer, évolutions du Nuancier, et onglet « Clé USB » du panneau droit (veille, formatage, réinitialisation). Le logiciel de la clé 1.4.0 ajoute /sleep, /wake, /format, /reset et le téléchargement de fichiers.
- **Problème** : Valider les motifs un par un était long ; le Nuancier et la gestion de la clé USB manquaient dans l'app.
- **Solution** : Mode À valider avec bouton Passer, évolutions du Nuancier (tiroir au-dessus du panneau droit), onglet « Clé USB » avec veille, effacement et réinitialisation (firmware 1.4.0 : /sleep, /wake, /format, /reset).
- **Source** : ui/widgets/nuancier/, ui/widgets/key_files_view.py, firmware/t-dongle-s3/BerninaKey/api.cpp

### 2026-12-06 · Ajout · Mise à jour automatique du logiciel de la clé par Wi-Fi
- **Composant** : Clé
- **Version clé** : 1.3.0
- **Changement** : L'application met à jour la clé par Wi-Fi (OTA). Annonce une seule fois par version, rappel dans la carte Machine et sur la page Clé Brodeuse, dialogue en étapes. Le logiciel de la clé est embarqué dans le .app. La première mise à jour depuis la 1.1.1 se fait par USB.
- **Problème** : Chaque nouvelle version de la clé obligeait à la rebrancher et à la reflasher à la main.
- **Solution** : Retour arrière automatique si la nouvelle version ne démarre pas en 90 s ; succès confirmé après 12 s de stabilité.
- **Source** : core/firmware_update.py, ui/key_update.py, ui/widgets/key_update_dialog.py, packaging/app.conf

### 2026-12-06 · Ajout · Clé : renommer, redémarrer, veille anti-chauffe
- **Composant** : Clé
- **Version clé** : 1.3.0
- **Changement** : Renommer et redémarrer la clé à distance ; relance automatique de la lecture ; redécouverte si l'adresse IP change ; interrogation adaptative (5 s ou 30 s, avec attente croissante hors ligne). Veille anti-chauffe : processeur à 80 MHz, modem sleep, /status ne réveille plus la clé.
- **Problème** : La clé chauffait et perdait la connexion quand le routeur lui donnait une autre adresse.
- **Solution** : Fréquence réduite, interrogation moins fréquente et redécouverte automatique.
- **Source** : core/key_client.py, core/discovery.py, ui/dongle_service.py

### 2026-12-06 · Ajout · Page « Clé Brodeuse » et vérification après envoi
- **Composant** : App
- **Changement** : La clé a une page dans la zone centrale (la fenêtre flottante est supprimée) avec indicateur d'envoi (progression, annulation, exclusion mutuelle avec l'envoi). Vérification automatique sur la clé après un envoi, bouton Copier pour le détail technique, signal Wi-Fi dans la carte Machine.
- **Problème** : La fenêtre flottante gênait la navigation et un envoi pouvait réussir sans preuve que le fichier était bien arrivé.
- **Solution** : Page intégrée, relecture de la clé après transfert, détails copiables pour le support.
- **Source** : ui/widgets/key_tab.py, ui/widgets/key_files_view.py, core/key_files.py, ui/widgets/machine_card.py

### 2026-12-06 · Mise à jour · Filtre « Vignette vide »
- **Composant** : App
- **Changement** : Les fichiers sans aucun point sont inclus dans « Vignette vide » et les compteurs sont alignés sur la grille.
- **Problème** : Des motifs vides échappaient au filtre et les compteurs ne correspondaient pas à ce que montrait la grille.
- **Solution** : Critère élargi et compteurs calculés sur la même requête que la grille.
- **Source** : ui/catalogue_query.py

### 2026-12-06 · Correction · Audit : niveau, longueurs, similaires
- **Composant** : App
- **Changement** : La couleur du niveau de bobine suit le pourcentage affiché ; l'échec de lecture des longueurs n'est plus mis en cache ; la recherche de similaires peut être relancée.
- **Problème** : Couleur de niveau incohérente avec le pourcentage, échec de lecture mémorisé à tort, similaires bloquées après une erreur.
- **Solution** : Seuils de couleur alignés sur le pourcentage, résultat d'échec non mis en cache, relance autorisée.
- **Source** : core/thread_usage.py, core/similar.py

### 2026-12-06 · Ajout · Rapport d'exploration écran et veille
- **Composant** : Doc
- **Changement** : Rapport sur les possibilités d'écran et de veille de la clé T-Dongle-S3.
- **Problème** : La clé chauffait et son écran restait allumé ; il fallait savoir ce que le matériel permet.
- **Solution** : Rapport comparant extinction de l'écran, modem sleep, light/deep sleep et leviers de chauffe ; base des choix du firmware 1.5.0 (pas de light sleep, écran contextuel, réglages persistants).
- **Source** : docs/exploration/2026-12-06-tdongle-s3-ecran-veille.md

### 2026-12-05 (soir) · Correction · Erreur HTTP 400 à l'envoi vers la vraie clé
- **Composant** : App
- **Changement** : Les envois vers la vraie clé ne sont plus refusés ; le simulateur est aussi strict que la clé.
- **Problème** : La bibliothèque requests envoyait à la fois Transfer-Encoding: chunked et Content-Length (corps sans tell()), ce que la clé refuse avec une erreur 400.
- **Solution** : Corps de requête avec tell(), donc longueur connue et pas de découpage ; le simulateur rejette désormais le même cas.
- **Source** : core/key_client.py, emulation_key/fake_key.py

### 2026-12-05 (soir) · Mise à jour · Flux d'envoi refondu en étapes
- **Composant** : App
- **Changement** : L'envoi se déroule en étapes dans la carte Machine ; un bloc « Avant l'envoi » explique pourquoi Envoyer est actif ou non ; le rapport donne des explications en clair ; Réessayer ne relance que les échecs.
- **Problème** : On ne comprenait pas pourquoi l'envoi était bloqué, ni quoi faire après une erreur.
- **Solution** : Pré-vérifications affichées et rapport lisible.
- **Source** : ui/send_service.py, core/send_report.py, ui/widgets/machine_card.py

### 2026-12-05 (soir) · Correction · Installation de la clé bloquée et redémarrages en boucle
- **Composant** : Clé
- **Version clé** : 1.1.1
- **Changement** : L'installation ne reste plus bloquée sur « Hard resetting via RTS pin » et le logiciel de la clé ne redémarre plus en boucle.
- **Problème** : Le redémarrage par broche RTS ne fonctionne pas sur cette clé ; le logiciel 1.1.0 redémarrait en boucle car des structures FatFs de 4 Ko étaient placées sur la pile.
- **Solution** : Redémarrage par watchdog-reset ; structures FatFs passées en statiques.
- **Source** : core/key_setup.py, firmware/t-dongle-s3/BerninaKey/storage.cpp

### 2026-12-05 · Ajout · Assistant « Configurer une nouvelle clé »
- **Composant** : Clé
- **Version clé** : 1.1.0
- **Changement** : Assistant qui installe le logiciel sur la clé depuis l'application, avec étape Wi-Fi : nom du réseau du Mac lu par CoreWLAN (autorisation de localisation), bande 2,4 ou 5 GHz, mot de passe repris du Trousseau (« Reprendre celui du Mac »). Le fichier BERNINA.CFG porte ces réglages.
- **Problème** : Il fallait flasher et configurer la clé en ligne de commande.
- **Solution** : Installation et réglage Wi-Fi guidés dans l'application.
- **Source** : ui/onboarding/key_setup_wizard.py, core/key_setup.py, core/mac_wifi.py

### 2026-12-05 · Ajout · Logiciel maison de la clé LILYGO T-Dongle-S3
- **Composant** : Clé
- **Version clé** : 1.0.0
- **Changement** : Logiciel maison de la clé (contrat HTTP v1, USB Mass Storage, écran), premier flash, sauvegarde du logiciel d'usine, explorateur du contenu de la clé.
- **Problème** : Le logiciel d'usine ne correspondait pas au contrat attendu par l'application.
- **Solution** : Logiciel écrit pour le contrat de l'application, sauvegarde d'usine conservée avant flash.
- **Source** : firmware/t-dongle-s3/, core/contract.py, core/key_files.py

## Jalon du 2026-12-05 — commits 9be352c et 4dd7327

Commit 9be352c (12:45) « Nuancier, bobines, cerceaux, corrections, orientation, sauvegardes, mises à jour » : 233 fichiers, VERSION de packaging/app.conf à 1.0.0. Commit 4dd7327 : « Documentation : installation et fonctionnalités ».

### 2026-12-05 12:45 · Ajout · Nuancier et collection de bobines
- **Composant** : App
- **Changement** : Nuanciers de marque embarqués (lecture seule) et collection de bobines commune à toutes les bibliothèques, avec gestion et fiche de bobine.
- **Problème** : Aucun suivi des fils possédés ni correspondance avec les couleurs d'un motif.
- **Solution** : Bobines en fichier JSON atomique (hors base), nuanciers générés par script.
- **Source** : core/spools.py, core/nuancier.py, ui/widgets/nuancier/, scripts/build_nuancier.py, commit 9be352c

### 2026-12-05 12:45 · Ajout · Mes cerceaux
- **Composant** : App
- **Changement** : Catalogue des cerceaux, cerceaux possédés et cerceaux personnalisés.
- **Problème** : Impossible de savoir si un motif tient dans un cerceau que l'on possède.
- **Solution** : Catalogue des cerceaux du profil BERNINA B 570 QE, cerceaux personnalisés, ajustement automatique et taux de remplissage.
- **Source** : core/hoops.py, commit 9be352c

### 2026-12-05 12:45 · Ajout · Corrections de motifs hors cadre
- **Composant** : App
- **Changement** : Propositions de correction (échelle, rotation, retrait de points parasites) appliquées au fichier envoyé.
- **Problème** : Des motifs dépassent du cadre de la machine.
- **Solution** : Correction enregistrée en base et appliquée seulement à la copie envoyée, jamais à la source (migration 012).
- **Source** : core/corrections.py, ui/widgets/correction_dialog.py, data/migrations/012.sql, commit 9be352c

### 2026-12-05 12:45 · Ajout · Orientation automatique
- **Composant** : App
- **Changement** : Détection du « haut » d'un motif parmi les quatre quarts de tour, et bobines attribuées aux blocs de couleur à l'envoi.
- **Problème** : Des motifs arrivent tournés ; les fils des blocs de couleur n'étaient pas mémorisés.
- **Solution** : Rendu du motif dans ses quatre rotations et choix du meilleur ; orientation et bobines enregistrées par bibliothèque (migration 011).
- **Source** : core/orientation.py, ui/orientation_service.py, data/migrations/011.sql, commit 9be352c

### 2026-12-05 12:45 · Ajout · Sauvegarde et restauration
- **Composant** : App
- **Changement** : Archive de sauvegarde des données utilisateur (.broderiebackup) avec restauration.
- **Problème** : En cas de panne ou de réinstallation, les tags, bobines, notes et réglages étaient perdus : aucun moyen de les restaurer.
- **Solution** : Archive ZIP unique créée et relue par le service de sauvegarde.
- **Source** : core/backup.py, ui/backup_service.py, commit 9be352c

### 2026-12-05 12:45 · Ajout · Mises à jour de l'application via GitHub Releases
- **Composant** : App
- **Changement** : Vérification, téléchargement (reprise, contrôle SHA-256) et installation des mises à jour depuis le dépôt public, sans jeton.
- **Problème** : Pas de moyen de distribuer les nouvelles versions.
- **Solution** : Utilisation de l'API des GitHub Releases, au plus une vérification par 24 h.
- **Source** : core/updater.py, ui/update_service.py, packaging/publish_release.sh, commit 9be352c

### 2026-12-05 · Ajout · Documentation d'installation et des fonctionnalités
- **Composant** : Doc
- **Changement** : Guide d'installation et liste des fonctionnalités.
- **Problème** : Aucune documentation pour un nouvel utilisateur.
- **Solution** : Deux documents dans docs/.
- **Source** : docs/INSTALLATION.md, docs/FONCTIONNALITES.md, commit 4dd7327

### 2026-12-04 (soir, déduit) · Ajout · Surveillance des dossiers, diagnostics et raccourcis
- **Composant** : App
- **Changement** : Surveillance des dossiers sources, journaux et rapport de diagnostic, registre de raccourcis clavier personnalisables.
- **Problème** : Le catalogue ne suivait pas les changements du disque et aucun support n'était possible.
- **Solution** : Comparaison d'instantanés des dossiers ; rapport sans motif ni mot de passe ; raccourcis centralisés.
- **Source** : core/folder_watch.py, core/diagnostics.py, core/shortcuts.py, commit 9be352c

### 2026-12-04 (soir, déduit) · Mise à jour · Audits design et interface
- **Composant** : Doc
- **Changement** : Audits d'ergonomie et de design, avec propositions de solutions.
- **Problème** : Incohérences visuelles et d'accessibilité.
- **Solution** : Documents d'audit servant de feuille de route.
- **Source** : docs/audit-ui-ux-2026-12-04.md, docs/audit-design-2026-12-04-v2.md, docs/solutions-audit-design-2026-12-04.md, commit 9be352c

## Jalon du 2026-12-04 — premier commit 222c829

Premier commit 222c829 (14:02) : 226 fichiers, VERSION de packaging/app.conf à 1.0. Entrées déduites des fichiers créés ce jour-là. Ne figurent ici que les fichiers réellement présents dans 222c829 ; surveillance des dossiers, diagnostics, raccourcis et audits ont été ajoutés dans 9be352c (voir jalon du 2026-12-05).

### 2026-12-04 (déduit) · Ajout · Étiquettes automatiques par vision
- **Composant** : App
- **Changement** : Étiquettes proposées à partir du nom de fichier et d'une reconnaissance visuelle locale (SigLIP quantifié), avec familles d'étiquettes.
- **Problème** : Classer à la main des milliers de motifs.
- **Solution** : Modèle ONNX local sans réseau, empreinte stockée pour re-classer sans nouvelle inférence (migrations 008 et 009).
- **Source** : core/vision.py, core/autotags.py, data/migrations/008.sql, data/migrations/009.sql

### 2026-12-04 (déduit) · Ajout · Détection d'un jumeau .exp
- **Composant** : App
- **Changement** : Un fichier .exp et son jumeau de même nom sont reconnus comme un seul design (migration 010).
- **Problème** : Le catalogue traitait comme deux motifs distincts un .exp et son jumeau.
- **Solution** : Colonne dédiée en base pour relier les deux fichiers.
- **Source** : data/migrations/010.sql

### 2026-12-04 (déduit) · Mise à jour · Décisions : dépôt privé et macOS 11 minimum
- **Composant** : Doc
- **Changement** : Dépôt git privé et compatibilité à partir de macOS 11.
- **Problème** : Choisir qui voit le code et à partir de quel macOS l'app doit tourner (MacBook Pro 2013 sous Big Sur).
- **Solution** : Dépôt GitHub privé ; macOS 11 minimum, tenu par les versions de PySide6 6.7.3, onnxruntime 1.19.2 et Python 3.12.
- **Source** : notes de décision du projet

## Jalon du 2026-12-03 (déduit)

### 2026-12-03 (déduit) · Ajout · Conversion vers EXP et export machine
- **Composant** : App
- **Changement** : Conversion d'un motif vers le dialecte EXP accepté par la machine et production du trio EXP, INF, BMP ; règle « sources intouchables ».
- **Problème** : La machine n'accepte que certains formats ; il ne faut jamais abîmer les originaux.
- **Solution** : Convertisseur dédié et garde centrale qui interdit toute écriture dans un dossier source.
- **Source** : core/convert.py, core/bernina_export.py, core/source_guard.py

### 2026-12-03 (déduit) · Ajout · Regroupement des formats, tailles et familles, fichiers INF
- **Composant** : App
- **Changement** : Plusieurs formats d'un même design regroupés en une seule tuile, tailles regroupées en familles, lecture tolérante des .INF (migrations 004 à 007).
- **Problème** : Un même dessin apparaissait plusieurs fois (formats, tailles).
- **Solution** : Moteur de regroupement pur et colonnes dédiées en base.
- **Source** : core/grouping.py, core/sizes.py, core/inf.py, data/migrations/004.sql, data/migrations/007.sql

### 2026-12-03 (déduit) · Ajout · Bibliothèques multiples, favoris, file d'envoi
- **Composant** : App
- **Changement** : Catalogues séparés (bibliothèques), favoris et file d'envoi vers la clé ; document d'architecture cible.
- **Problème** : Un seul catalogue et aucun moyen de préparer un lot à envoyer.
- **Solution** : Registre de bibliothèques, panneau de favoris, file d'envoi.
- **Source** : core/libraries.py, ui/send_queue.py, docs/architecture-cible.md

## Jalon du 2026-12-02 — fondations (déduit)

### 2026-12-02 (déduit) · Ajout · Fondations : base, indexation, grille, simulateur de clé
- **Composant** : App
- **Changement** : Base SQLite avec migrations (001 et 002), indexation des dossiers, grille de motifs, simulateur de clé (emulation_key) et assistant de premier lancement.
- **Problème** : Aucun outil pour cataloguer des milliers de fichiers de broderie dispersés.
- **Solution** : Base SQLite avec migrations, indexation des dossiers, grille de vignettes et simulateur de clé pour tester sans matériel.
- **Source** : core/db.py, core/indexer.py, emulation_key/fake_key.py, ui/onboarding/wizard.py
