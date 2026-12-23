# Journal des modifications
<!-- Format : voir CLAUDE.md. Les plus récentes d'abord. Type : Ajout | Mise à jour | Correction | Refactoring -->

Journal des changements de Broderie Catalogue (application, logiciel de la clé, documentation), du plus récent au plus ancien.
Les dates marquées « (déduit) » ou « (approx.) » ne sont pas exactes : elles viennent des dates de création des fichiers, de l'historique git et des notes de décision.
Première version publiée : 0.6.0 (release GitHub du 2026-12-07). Les jalons antérieurs n'ont pas de numéro : le champ VERSION de packaging/app.conf indiquait 1.0 (222c829) puis 1.0.0 (9be352c), avant d'être ramené à 0.6.0. Le tag v0.6.0 pointe sur 4dd7327, mais les images disque publiées ont été construites depuis l'arbre de travail du 2026-12-07 (contenu de cc7feca).

## [Non publié]

## 0.11.0 — 2026-12-23

### 2026-12-23 10:57 · Mise à jour · Atelier : panneau latéral en blocs, sans vides
- **Composant** : App
- **Changement** : le panneau de droite de l'Atelier est organisé en blocs, comme dans Photoshop ou Illustrator. Chaque section (Point, Transformation, Fils, Pages, Document, Affichage) est un bloc encadré, avec un en-tête en bandeau légèrement teinté, un corps aéré et 6 px entre les blocs. Calques s'ajuste à son contenu : « Aucun objet » et la barre d'actions (+, −, ↑, ↓, compteur) restent compacts, et le bloc grandit avec la liste (défilement au-delà de 12 calques). La liste des pages prend la hauteur de ses lignes (défilement au-delà de 6) ; les boutons Ajouter et Supprimer sont plus petits et collés à la liste. Dans Affichage, les libellés et les listes déroulantes sont alignés, avec un espacement régulier des cases à cocher.
- **Problème** : le panneau était coupé en deux moitiés fixes, ce qui laissait un grand vide sous « Aucun objet » ; la liste des pages gardait sa hauteur par défaut (vide sous « Page 1 ») ; les sections se distinguaient mal les unes des autres ; avec peu de place, le texte « Ordre de couture » passait sous les onglets.
- **Solution** : la hauteur maximale du haut du panneau suit son contenu (recalculée quand la liste ou la largeur change), le reste revient à l'inspecteur ; Séquence garde toute la hauteur. Le style « bloc » est propre à l'Atelier (`SidebarSection.as_card`) : la barre latérale de la bibliothèque est inchangée. Couleurs tirées des jetons du thème (jour et nuit).
- **Source** : `ui/atelier/panels.py`, `ui/atelier/sections.py`, `ui/widgets/sidebar.py`, `ui/theme/apply.py`

### 2026-12-23 10:09 · Correction · Mise à jour de la clé par le Wi-Fi : « Impossible de joindre la clé »
- **Composant** : App
- **Changement** : la mise à jour du logiciel de la clé ne s'arrête plus au bout de 3 s avec « Impossible de joindre la clé. Vérifiez qu'elle est allumée et sur le même réseau. La clé garde son logiciel actuel. », alors que la clé répondait.
- **Problème** : la bibliothèque HTTP applique le délai de connexion (3 s) aussi à l'envoi des données. Avant de lire l'image, la clé efface la place nécessaire en mémoire flash (plusieurs secondes) : l'envoi restait bloqué plus de 3 s et la connexion était abandonnée. Reproduit avec un faux serveur qui marque la même pause.
- **Solution** : délai de connexion et d'envoi porté à 30 s pour la seule mise à jour (la lecture de la réponse garde 90 s). Aucun changement dans la clé.
- **Source** : `core/key_client.py` (`ota_timeout`), `tests/test_key_update.py` (`test_ota_survives_long_flash_erase_before_reading`)

### 2026-12-23 10:09 · Ajout · Popin « mise à jour de la clé » au lancement
- **Composant** : App
- **Changement** : quand la clé, en ligne, a un logiciel plus ancien que celui fourni avec l'app, une fenêtre le propose (« Mettre à jour » / « Plus tard »), en plus du toast et de la notification. « Mettre à jour » ouvre le même dialogue que le bouton « Mettre à jour la clé… » des Paramètres. Une seule fois par lancement ; si un envoi ou une autre fenêtre est en cours, elle attend le constat suivant de la clé.
- **Problème** : le toast et la notification ne paraissaient qu'une fois par version et passaient facilement inaperçus.
- **Solution** : signal `prompt` du service de mise à jour, émis au 1er constat « en retard » de la session ; la fenêtre principale pose la question puis appelle `open_key_update`.
- **Source** : `ui/key_update.py` (`prompt`, `ask_update`), `ui/main_window.py` (`_prompt_key_update`), `core/locales/en_ui_root.py`, `tests/conftest.py`, `tests/test_key_update.py`

### 2026-12-23 09:29 · Ajout · Partage : e-mail avec la messagerie au choix, AirDrop et Messages
- **Composant** : App
- **Changement** : le clic droit sur un ou plusieurs motifs propose directement « Envoyer par e-mail » et « AirDrop… » ; le sous-menu « Autres partages » commence par « Messages… », puis « Partager… » (toutes les options macOS), copie et zip. L'e-mail est prérempli (objet « Motif de broderie : … », court message) avec les fichiers machine en pièces jointes. Nouveau réglage Paramètres › Général › Partage › « Messagerie » : App Mail (par défaut), messagerie par défaut du Mac, Gmail ou Outlook.com dans le navigateur (le message s'ouvre et les fichiers sont montrés dans le Finder, à glisser dedans).
- **Problème** : envoyer un motif demandait d'exporter puis de joindre les fichiers à la main ; seul le sélecteur générique « Partager… » existait.
- **Solution** : services macOS directs (`NSSharingService` : e-mail, AirDrop, Messages) ; si App Mail n'est pas la messagerie par défaut, ouverture via `open -b com.apple.mail` ; liens de rédaction Gmail / Outlook.com pour le webmail (une page web ne peut pas recevoir de pièce jointe). AirDrop et Messages sont grisés hors macOS natif.
- **Source** : `core/mail_share.py`, `core/settings.py`, `ui/share.py`, `ui/main_window.py`, `ui/widgets/settings/general.py`, `ui/theme/icons.py`, `core/locales/en_ui_root.py`, `tests/test_mail_share.py`

### 2026-12-23 08:56 · Ajout · Atelier : pot de peinture
- **Composant** : App
- **Changement** : nouvel outil « Pot de peinture » (groupe de la Pipette). Un clic dans une zone fermée par des formes (le recouvrement de deux formes, la partie d'une forme hors d'une autre, le trou d'un anneau) crée une nouvelle forme remplie qui épouse exactement cette zone, posée au-dessus. Fil de l'objet sélectionné, sinon le dernier fil, comme une forme tracée. Un clic dans le vide affiche « Cliquez dans une zone fermée par des formes ». Annulable.
- **Problème** : pour colorer une partie commune à deux formes, il fallait passer par Pathfinder, qui remplace les formes d'origine.
- **Solution** : zone = intersection des formes qui contiennent le point, moins celles qui ne le contiennent pas ; sinon la partie bornée du vide (QPainterPath, comme Pathfinder) ; on garde le contour qui entoure le clic et ses trous directs. Seuls les objets tracés bornent la zone (pas les lettrages ni les images vectorisées).
- **Source** : `core/atelier/pathfinder.py` (`fill_region`, `placed_path`), `ui/atelier/page.py` (`paint_bucket`), `ui/atelier/scene.py`, `ui/atelier/toolbar.py`, `ui/theme/icons.py`, `core/locales/en_atelier.py`, `tests/test_atelier_paint_bucket.py`

### 2026-12-23 08:52 · Ajout · Atelier : gabarit à imprimer (PDF)
- **Composant** : App
- **Changement** : Fichier › Exporter › « Gabarit à imprimer (PDF)… » écrit le motif à taille réelle, en couleurs claires, avec une croix de centrage, le contour du cadre monté et une barre de contrôle de 5 cm. Il sert à placer le motif sur le tissu avant de l'encadrer. Un motif plus grand qu'une page A4 est réparti sur plusieurs pages, numérotées par rangée et colonne ; la croix et le cadre se prolongent d'une page à l'autre.
- **Problème** : pas de moyen de voir où tomberait le motif sur le vêtement avant de broder.
- **Solution** : PDF A4 (`ui/printing.write_pdf`, écriture atomique) dessiné en 0,1 mm à la résolution du PDF ; croix au centre du motif, puisque la machine centre le motif dans le cadre.
- **Source** : `ui/atelier/template_pdf.py`, `ui/atelier/page.py` (`export_template`), `ui/atelier/menus.py`, `core/locales/en_atelier.py`, `tests/test_atelier_template_pdf.py`

### 2026-12-23 08:48 · Ajout · Atelier : remplissage à motif
- **Composant** : App
- **Changement** : la tuile « Remplissage à motif » (section Point) et l'entrée Objet › Type de point › « Remplissage à motif » ne sont plus grisées. La forme est remplie de copies d'un petit dessin, au point droit. Deux réglages : « Motif répété », à choisir parmi 48 motifs (vagues, cœurs, étoiles, marguerites, feuilles, grecque, flocons…), et « Disposition » (grille, briques, hexagones, en lignes ou en colonnes). Nouveau pictogramme dans la section Point et le panneau Calques.
- **Problème** : le type était affiché mais grisé (« Pas encore disponible »).
- **Solution** : type `motif` de ZigZag 0.1.27 avec le jeton `motif=` (points en mm) ; bibliothèque reprise des motifs de départ de ZigZag (`src/document/patterns.rs`, Apache-2.0) ; le motif par défaut est toujours écrit, sinon ZigZag coudrait un remplissage plein ; valeurs vérifiées à la lecture des projets.
- **Source** : `core/atelier/digitize/swatches.py`, `core/atelier/digitize/params.py`, `core/atelier/zigzag.py`, `ui/atelier/sections.py`, `ui/atelier/commands.py`, `ui/atelier/menus.py`, `ui/theme/icons.py`, `core/locales/en_atelier.py`, `tests/test_atelier_motif_fill.py`, `tests/test_ui_atelier_lot10.py`

### 2026-12-23 08:40 · Ajout · Atelier : exporter une zone test
- **Composant** : App
- **Changement** : Fichier › Exporter › « Exporter une zone test… » (actif s'il y a une sélection) écrit seulement les objets sélectionnés, dans l'ordre de couture, pour broder un essai d'une partie du motif sur une chute de tissu. Nom proposé : « <titre> - essai.exp », avec le .INF et le .BMP voisins comme un export normal.
- **Problème** : l'entrée n'existait pas ; pour essayer une partie, il fallait supprimer le reste puis ne pas enregistrer.
- **Solution** : même chemin que l'export (choix du fichier, écriture atomique, compagnons EXP) avec une page partielle ; le modèle n'est pas marqué enregistré.
- **Source** : `ui/atelier/page.py` (`export_selection`, paramètre `part`), `ui/atelier/menus.py`, `core/locales/en_atelier.py`, `tests/test_atelier_export_test.py`

### 2026-12-23 08:38 · Ajout · Atelier : carte de densité
- **Composant** : App
- **Changement** : Présentation › « Carte de densité » (case à cocher, mémorisée) colore le motif en jaune où le fil s'épaissit et en rouge où il y en a trop, sur toute la page (objets superposés compris). Une légende s'affiche en haut à gauche de la vue. La carte suit les déplacements, rotations et masquages.
- **Problème** : l'entrée était grisée ; seul un avertissement « Le fil s'accumule sur N mm² » existait, objet par objet, sans montrer où.
- **Solution** : même calcul que l'avertissement (fil cousu par cellule de 1 mm, seuil 12 mm = jaune de ZigZag), étendu à la page (`thread_density`) ; rouge à 1,5 × ce seuil (déduit, à calibrer) ; lissage [1 2 1] pour que des rangs à 0,4 mm ne zèbrent pas la carte ; recalcul seulement quand un objet visible change.
- **Source** : `core/atelier/document.py`, `ui/atelier/density.py`, `ui/atelier/scene.py`, `ui/atelier/page.py`, `ui/atelier/menus.py`, `ui/atelier/commands.py`, `tests/test_atelier_density.py`

### 2026-12-22 21:46 · Mise à jour · Clé : vrai débranchement pour une liste à jour sur la machine
- **Composant** : Clé
- **Version clé** : 1.7.1
- **Changement** : pendant un envoi, la clé ne se contente plus de se signaler absente : elle coupe aussi VBUS côté contrôleur USB, comme un câble retiré. La coupure dure au moins 500 ms, même si l'écriture échoue tout de suite. Avant de couper, la clé attend que la machine ait cessé de lire depuis 300 ms (1,5 s d'attente au plus).
- **Problème** : `tud_disconnect()` ne relâche que la ligne D+ ; certaines machines prennent cette coupure pour un parasite et gardent l'ancienne liste de fichiers ; couper en pleine lecture peut aussi laisser une liste incomplète.
- **Solution** : forcer les signaux VBUSVALID, BVALID et SESSEND du contrôleur par la matrice GPIO (`esp_rom_gpio_connect_in_signal`), d'après robbellie/embroidery-stick et JerryHyun/SilbapRemoteStick (MIT) ; constantes `REPLUG_MIN_MS`, `QUIET_MS`, `QUIET_WAIT_MS`. Compilé (flash 37 %), pas flashé : à valider sur la B 570 QE.
- **Source** : `firmware/t-dongle-s3/BerninaKey/storage.cpp`, `firmware/t-dongle-s3/BerninaKey/app.h` (`tdongle-1.7.1`, bcdDevice 0x0171), `firmware/t-dongle-s3/README.md`

### 2026-12-22 21:44 · Ajout · Aide « La machine refuse le fichier »
- **Composant** : App
- **Changement** : nouvelle entrée Aide › « La machine refuse le fichier… ». Elle ouvre une fiche de dépannage en six causes, de la plus fréquente à la plus rare : liste pas à jour ou format autre que .EXP, motif plus grand que le cadre, nom trop long (8 caractères, sans accent), clé non formatée en FAT32, .INF absent (couleurs fausses), fichier abîmé pendant la copie.
- **Problème** : quand la machine ne voit pas ou refuse un motif, rien dans l'app n'aidait à trouver pourquoi.
- **Solution** : une fiche courte qui reprend les règles déjà appliquées à l'envoi (`core/naming.py` : noms 8.3 ; `core/contract.py`) ; un test vérifie que la longueur de nom citée suit `SHORT_LEN`.
- **Source** : `ui/widgets/machine_help.py`, `ui/main_window.py`, `core/locales/en_main.py`, `tests/test_machine_help.py`

### 2026-12-22 21:41 · Mise à jour · Grille : un seul menu « Trier et afficher »
- **Composant** : App
- **Changement** :
  - Les deux boutons de l'en-tête de la grille (tri en liste déroulante, et infos des cartes) sont remplacés par un seul bouton qui montre le sens et le critère actifs (« ↑ Nom », « ↓ Date d'ajout »).
  - Le menu a trois sections : « Trier par » (une ligne par critère : date d'ajout, nom, genre, format, nombre de points, largeur, hauteur, surface, nombre de couleurs, durée), « Ordre » (libellés selon le critère : « Plus anciens / Plus récents d'abord », « A → Z / Z → A », « Croissant / Décroissant ») et « Afficher sur les cartes » (formats, dimensions, durée).
  - Cocher une information des cartes met la grille à jour sans fermer le menu, à la souris comme au clavier (Espace, Entrée).
  - Dans Récents et « Motifs comme celui-ci », l'ordre est imposé : le tri est grisé dans le menu, les cases restent actives (avant, le bouton de tri disparaissait).
- **Problème** : le tri listait chaque critère deux fois (croissant et décroissant), tronquait ses libellés et défilait ; les infos des cartes étaient dans un second bouton.
- **Solution** : menu inspiré du `DropdownMenu` de shadcn/ui et des View Options de Linear ; tri et cases gardent leurs réglages enregistrés (`grid_sort`, `catalogue_card_fields`). Au choix d'un critère, le sens par défaut reste celui d'avant (date, points, tailles, couleurs : du plus grand ; nom, genre, format, durée : croissant). Titres de section partagés avec le menu du clic droit.
- **Source** : demande de l'utilisateur ; `ui/widgets/view_menu.py` (nouveau), `ui/main_window.py` (`view_btn` ; `sort_box`, `card_fields_btn` et leurs méthodes supprimés), `ui/theme/apply.py`, `core/locales/` (10 libellés orphelins retirés), `tests/test_grid_header_search.py`, `tests/test_ui_catalogue.py`, `tests/test_embroidery_time.py`.

### 2026-12-22 21:35 · Mise à jour · Atelier : moteur ZigZag 0.1.27
- **Composant** : App
- **Changement** : le moteur de broderie de l'Atelier passe de ZigZag 0.1.22 à 0.1.27. Parmi les gains : rangs de remplissage plus réguliers le long d'une ligne de direction, spirales de contour dans les parties étroites et les angles, formes à nombreuses îles calculées beaucoup plus vite, point de croix avec environ 40 % de points en moins, découpe des longs points de couverture des appliqués, plus de points d'arrêt ajoutés à chaque nouvel export.
- **Problème** : l'Atelier embarquait une version de cinq mises à jour en retard.
- **Solution** : version et empreinte SHA-256 (`02a35e3a…`, identique dans la release GitHub et dans son `SHA256SUMS.txt`) mises à jour ; toutes les options passées au moteur (`--set`, `--fabric`, `--hat`, `--keep-overlaps`, `--min-stitch`, `--over-sewn`) existent toujours. Suite complète avec le nouveau moteur : 3586 réussis.
- **Source** : `packaging/fetch_zigzag.sh`, `core/zigzag_bin.py` ; notes des versions 0.1.23 à 0.1.27 de https://github.com/simpsoka/zigzag/releases. Le `.dmg` téléchargé pèse maintenant ~90 Mo (contre ~10 Mo).

### 2026-12-22 21:05 · Mise à jour · Menu du clic droit sur un motif : groupes par usage, une icône par entrée
- **Composant** : App
- **Changement** :
  - Les actions sont rangées en groupes, chacun sous un petit titre gris : « Broder » (Corriger…, Envoyer vers la machine, Envoyer en, file À broder, Marquer comme brodé), « Ranger » (favoris, collection, motifs comme celui-ci), « Préparer » (liste de courses de fils, fiche atelier PDF), « Partager » (clé USB, « Autres partages ▸ »). Aperçu, Atelier et source restent en tête.
  - « Retirer du catalogue » et « Mettre à la corbeille… » sont à part, en bas ; la corbeille a une icône rouge. « Tout sélectionner » reste la dernière ligne.
  - Chaque entrée a son icône (aussi dans le menu Motif de la barre des menus, pour les actions communes). Le sous-menu « Partager » devient « Autres partages » (AirDrop, Messages…, copier les fichiers, .zip, format).
- **Problème** : les actions étaient alignées sans logique (favoris loin des collections, « Partager » après la corbeille, suppressions au milieu), et seules 2 entrées sur 15 avaient une icône.
- **Solution** : proposition validée par l'utilisateur ; titres de groupe dessinés par un libellé (le style des séparateurs de l'app masquait les titres de section de Qt).
- **Source** : `ui/main_window.py` (`build_grid_menu`, `_menu_section`, `_menu_icon`), `ui/share.py` (`title`), `ui/theme/apply.py` (`menuSection`), `core/locales/en_catalogue.py`, `tests/test_ui_integration_workflow.py`, `tests/test_share.py`.

### 2026-12-22 16:52 · Ajout · Panneau Tags : entrée « Modèles importés »
- **Composant** : App
- **Changement** : nouvelle entrée « Modèles importés (n) » dans le bloc TAGS, juste au-dessus de « Sans tag ». Un clic n'affiche que les motifs venus de l'Explorer, du NAS ou d'un import ; le titre de la grille devient « Modèles importés ».
- **Problème** : pour retrouver les motifs importés, il fallait chercher le tag « Modèle importé » parmi les autres, et il disparaissait si on l'avait retiré d'un motif.
- **Solution** : filtre sur la provenance enregistrée (`pattern_origin`, site autre que « manual »), même condition que le tag automatique (`IMPORTED_SQL`) ; une seule variante importée suffit pour la carte.
- **Source** : demande de l'utilisateur ; `core/repos/origins.py`, `core/repos/motifs.py` (`Filtres.importes`), `ui/state.py` (`TAG_IMPORTED`), `ui/widgets/tags_panel.py`, `ui/main_window.py`, `tests/test_imported_entry.py`.

### 2026-12-22 16:50 (approx.) · Ajout · Écran de démarrage : version affichée
- **Composant** : App
- **Changement** : l'écran de démarrage affiche « Version X.Y.Z » sous la barre de chargement.
- **Problème** : —
- **Solution** : version lue comme dans les Réglages (`core.version.current_version` : Info.plist de l'app, sinon `packaging/app.conf`).
- **Source** : demande de l'utilisateur ; `ui/splash.py`, `tests/test_ui_theme.py`.

### 2026-12-22 16:40 · Ajout · Vignettes du catalogue : durée sur la ligne du titre, bouton « Informations affichées »
- **Composant** : App
- **Changement** :
  - La durée estimée s'affiche à droite du titre de chaque carte (« duo      ≈ 11 min »), quelle que soit la taille des vignettes ; le titre s'abrège pour lui laisser la place, et la durée s'efface si le titre deviendrait illisible.
  - Nouveau bouton à gauche du menu de tri, « Informations affichées sur les vignettes » : coches Formats, Dimensions, Durée (tout coché par défaut, choix commun à toutes les bibliothèques). Sans les badges de formats, les dimensions ont toute la ligne. Il est masqué dans l'Explorer, qui a déjà son menu « Champs ».
- **Problème** : à la taille de vignette par défaut, les badges de formats occupaient toute la ligne : ni la durée ni les dimensions n'apparaissaient sur la carte.
- **Solution** : durée déplacée sur la ligne du titre ; menu calqué sur celui de l'Explorer (réglage `catalogue_card_fields`).
- **Source** : décision de l'utilisateur (option « ligne du titre ») ; `ui/widgets/grid.py` (`CARD_FIELDS`, dessin du titre), `ui/main_window.py` (`card_fields_btn`, `_card_fields`), `core/settings.py` (clé globale), `tests/test_embroidery_time.py`.

### 2026-12-22 12:32 · Ajout · Temps de broderie par motif : selon la complexité, réglable, sur les cartes, trié et filtré
- **Composant** : App
- **Changement** :
  - Chaque carte de la grille affiche la durée estimée (voir l'entrée de 16:40 pour son emplacement). Le panneau de détails, la relecture avant envoi et la fiche atelier donnent le même chiffre.
  - La durée tient compte de la complexité : chaque point compte selon sa longueur (≤ 4 mm : 1 ; jusqu'à 7 mm : 1,3 ; au-delà : 1,6), et chaque saut compte comme 3 points. Ce nombre de « points équivalents » est calculé à l'analyse et gardé dans le catalogue ; les motifs déjà présents sont réanalysés une fois, en fond.
  - Réglages › Machine › « Temps de broderie » : vitesse (points/min, 600 par défaut), changement de fil (30 s) et coupe (7 s). Un changement met aussitôt à jour les cartes, le tri, le filtre et le panneau.
  - Barre de la grille : bouton horloge « Filtrer par durée de broderie » (≤ 15 min, ≤ 30 min, ≤ 1 h, > 1 h), avec sa pastille ; il est masqué quand la barre est trop étroite, la pastille restant visible. Le menu de tri propose « Durée (plus courts d'abord) ».
  - L'Atelier suit les nouveaux réglages, sans la pondération par longueur de point (motif en cours d'édition).
- **Problème** : l'estimation n'utilisait que le nombre de points, de coupes et de changements, avec des valeurs fixes, et n'apparaissait que dans le panneau de détails : impossible de voir d'un coup d'œil ce qu'un motif demande, ni de chercher un motif qui tient dans le temps disponible.
- **Solution** : points équivalents stockés au catalogue (colonne `weighted_stitches`) ; réglages tenus en mémoire par le module de calcul, posés au démarrage et à chaque changement ; le filtre compare des minutes arrondies comme l'affichage. Les seuils de ralentissement sont prudents, sans mesure réelle sur la machine.
- **Source** : `docs/superpowers/specs/2026-12-22-temps-broderie-design.md`, `docs/superpowers/plans/2026-12-22-temps-broderie.md` ; `core/design_check.py`, migration `data/migrations/020.sql`, `core/analyzer.py` (version d'analyse 2), `core/repos/motifs.py`, `ui/widgets/settings/machine.py`, `ui/widgets/cards.py`, `ui/widgets/grid.py`, `ui/widgets/filter_bar.py`, `ui/state.py`.

### 2026-12-22 · Mise à jour · Paramètres : « Simuler une version » en interrupteur et liste
- **Composant** : App
- **Changement** : Général › Mises à jour : le bouton « Simuler une version… » (saisie libre) devient un interrupteur. Activé, il affiche une liste des versions publiées (titres de release du CHANGELOG, sauf la version réelle) ; désactivé, rien n'est affiché et la vraie version est rétablie. Le choix est conservé à la réouverture.
- **Problème** : il fallait taper un numéro de version à la main, avec un risque de saisie illisible.
- **Solution** : `Switch` + `QComboBox` alimentée par `core.changelog.load()`, branchés sur `UpdateService.set_test_version` (même clé de réglage `update_test_version`).
- **Source** : ui/widgets/settings/general.py, core/locales/en_settings_key.py, tests/test_update_dialog.py

### 2026-12-22 · Mise à jour · Paramètres : messages d'état sans ligne vide, pastille de version
- **Composant** : App
- **Changement** : Les messages d'état de la clé (recherche, test d'adresse, simulation) et de l'analyse des motifs ne prennent de place que lorsqu'ils ont un texte. La version installée (Général › Mises à jour) s'affiche en pastille : verte si la dernière vérification n'a rien trouvé, orange si une mise à jour est proposée, neutre avant toute vérification.
- **Problème** : Chaque libellé vide laissait une ligne blanche sous son bouton (page Clé, Bibliothèques).
- **Solution** : `style.StatusLabel`, un QLabel masqué tant que son texte est vide (jamais affiché sans parent). Le ton de la version vient de `UpdateService.info`, qui ignore une version marquée comme ignorée.
- **Source** : ui/style.py, ui/widgets/key_widget.py, ui/widgets/indexing_widget.py, ui/widgets/settings/general.py, tests/test_settings_layout.py

### 2026-12-22 · Mise à jour · Paramètres : hiérarchie visuelle et touches de couleur
- **Composant** : App
- **Changement** : Les cartes de réglages ont un fond à peine contrasté, et leur titre porte une barre d'accent. Les zones de danger (Clé › Maintenance, Dépôt libre et réinitialisation) sont teintées en rouge discret. La section active de la barre latérale est en couleur d'accent ; les en-têtes de groupe sont en gris secondaire. L'état de la clé s'affiche en pastille colorée (vert : connectée ou occupée, orange : hors ligne). Les messages vides (maintenance, envoi Wi-Fi, réinitialisation) ne laissent plus de ligne blanche.
- **Problème** : La hiérarchie était plate : mêmes titres, même fond partout, actions destructrices noyées dans le reste.
- **Solution** : Styles QSS fondés sur les jetons existants (`mix(right_b, text, 0.03)`, `danger_soft`, `accent`, `soft`), sans ombre, en jour comme en nuit. Contraste du texte ≥ 5:1 vérifié (WCAG).
- **Source** : ui/theme/apply.py, ui/widgets/settings/key.py, ui/widgets/key_actions.py, ui/widgets/wifi_widget.py, tests/test_settings_layout.py

### 2026-12-22 · Refactoring · Paramètres : réglages regroupés en cartes, section Raccourcis, plus de vides
- **Composant** : App
- **Changement** : La barre latérale des Paramètres est regroupée en quatre familles : Application, Catalogue, Matériel, Informations. Les raccourcis clavier ont leur propre section « Raccourcis », avec des colonnes alignées et un intertitre par catégorie (« Affichage » n'apparaît plus deux fois). Chaque groupe de réglages est une carte qui s'adapte à son contenu ; les groupes vides sont masqués. Page Clé : Lien et Wi-Fi passent en haut, les boutons d'action sont en grille et non plus étirés. Les boutons du cache sont sur une ligne. « Emplacement des données » n'est plus dans un cadre gris. L'historique d'analyse suit son contenu (plafond d'environ 8 lignes).
- **Problème** : 11 sections à plat. Interface faisait environ 2300 px, dont 40 raccourcis mal alignés. Le sélecteur de lien de la clé gardait la hauteur du panneau simulateur. Des hauteurs fixes et des marges incohérentes laissaient de grands vides.
- **Solution** : `SettingsPage.group()` crée une carte (`role="settingsgroup"`, `tone="danger"` pour les zones destructrices). `scroll_to` est calculé par rapport au corps de la page. La pile de la clé suit le panneau courant (politique `Ignored`). `ShortcutsEditor` passe en `QGridLayout`. `show_tab("interface#shortcuts")` mène à la nouvelle section. Le « Rétablir » d'Interface ne touche plus aux raccourcis : celui de la section Raccourcis s'en charge.
- **Source** : ui/settings.py, ui/widgets/settings/base.py, interface.py, key.py, ui/widgets/key_widget.py, key_actions.py, storage_widget.py, folders_widget.py, general_settings.py, ui/theme/icons.py, core/locales/en_settings_key.py, tests/test_ui_window.py

### 2026-12-22 12:07 · Correction · Paramètres : ouverture fluide, plus d'ombre avant la fenêtre
- **Composant** : App
- **Changement** : À l'ouverture d'une popin, le voile et l'ombre apparaissent en fondu en même temps que la carte. La page Changelog ne construit son journal qu'au premier affichage : la construction de la fenêtre Paramètres passe d'environ 100 ms à environ 25 ms (mesure hors écran).
- **Problème** : Le voile et l'ombre étaient peints à pleine opacité dès la première image, alors que la carte partait de l'opacité 0. On voyait l'ombre d'une fenêtre encore invisible. Le Changelog créait environ 800 libellés à chaque ouverture des Paramètres.
- **Solution** : Facteur d'opacité `_k` du calque popin, animé dans le même tick que le fondu de la carte (même durée, même courbe). Lignes du Changelog construites à la demande (`rows` paresseux).
- **Source** : ui/popin.py, ui/widgets/settings/changelog.py, tests/test_popin.py

## 0.10.0 — 2026-12-21

### 2026-12-22 · Ajout · Annuler et Rétablir dans le catalogue
- **Composant** : App
- **Changement** : Édition › Annuler / Rétablir (⌘Z, ⇧⌘Z) couvre le favori, la pose et le retrait de tags (en lot) et le retrait de motifs du catalogue. « Retirer du catalogue » (⌘⌫) n'a plus d'alerte : un message propose « Annuler » ; « Mettre à la corbeille… » devient une commande séparée, confirmée et non annulable. Le retrait annulé rend tout au motif (tags, notes, couleurs, collections, file, historique d'envois et de broderies, origine, exclusion levée). La pile (50 actions) est vidée au changement de bibliothèque et après une analyse ; l'Atelier garde sa propre pile.
- **Problème** : un favori ou un tag posé par erreur, ou un retrait du catalogue, ne se défaisait qu'à la main ; le retrait passait par une alerte à trois issues.
- **Solution** : commandes QUndoCommand mémorisant l'état exact des lignes touchées ; instantané des tables liées à `pattern` découvertes par `PRAGMA foreign_key_list` ; restauration en une transaction (motif déjà réindexé ou chemin repris : sauté ; id pris : id neuf) ; message de confirmation avec bouton d'action, minuteur suspendu au survol.
- **Source** : core/repos/undo_snapshot.py, core/repos/motifs.py, core/repos/tags.py, ui/undo_commands.py, ui/context.py, ui/main_window.py, ui/delete_motifs.py, ui/widgets/toast.py, ui/widgets/properties.py, ui/widgets/classify_panel.py ; audit design Apple HIG du 2026-12-22

### 2026-12-22 · Mise à jour · Envoi sans confirmation de conversion, progression de l'analyse
- **Composant** : App
- **Changement** : l'envoi d'un motif sans fichier EXP lance directement la conversion, annoncée par un toast ; la barre d'analyse reste indéterminée tant que le total de fichiers est inconnu, puis affiche un vrai pourcentage.
- **Problème** : une alerte de confirmation s'ouvrait à chaque envoi pour une action courante et sans risque (HIG : éviter les alertes pour les actions courantes).
- **Solution** : suppression de la confirmation (les refus et erreurs de conversion restent signalés) ; `setRange(0, total)` seulement si total > 0.
- **Source** : ui/main_window.py, core/locales/en_main.py, tests/test_ui_convert.py ; audit design Apple HIG du 2026-12-22

### 2026-12-22 · Mise à jour · Textes : vocabulaire unique, messages d'erreur utiles, ponctuation française
- **Composant** : App
- **Changement** : « Envoyer vers la machine » partout (menus, boutons, dialogue d'envoi) ; « signets » au lieu de « bookmarks » ; « Analyse de vos motifs » au lieu d'« Indexation » ; « Convertir au format de la machine » au lieu de « Convertir en EXP » ; « Code d'accès (facultatif) » au lieu de « Jeton d'accès ». Les erreurs (image illisible, PDF refusé, calcul abandonné, test de la clé, installation, réglage non appliqué) disent quoi faire, le détail technique passant entre parenthèses. Espace insécable avant « : ; ? ! » en français.
- **Problème** : Un même geste portait plusieurs noms selon l'écran, du jargon technique (jeton, new_token.sh, moteur ZigZag, indexation) et des erreurs brutes sans issue.
- **Solution** : Glossaire unique appliqué aux libellés et aux traductions anglaises ; `tr` insère l'espace insécable (U+00A0) sur le gabarit français avant le format, sans toucher aux valeurs injectées ni à l'anglais.
- **Source** : ui/, core/i18n.py, core/locales/*.py, tests ; audit design Apple HIG du 2026-12-22

### 2026-12-22 · Correction · Atelier accessible au clavier
- **Composant** : App
- **Changement** : les boutons de l'Atelier (outils, pastille de fil, ajuster, barre de tâches, timeline, formes, modes d'affichage) et les filtres de prix de la bibliothèque se parcourent avec Tab et affichent un anneau de focus.
- **Problème** : ils étaient en NoFocus, donc inatteignables au clavier (Full Keyboard Access).
- **Solution** : politique de focus TabFocus (un clic souris ne vole pas le focus du canevas) ; règle `:focus` pour les boutons de mode ; anneau peint pour la pastille de fil.
- **Source** : ui/atelier/toolbar.py, taskbar.py, timeline.py, statusbar.py, shapebar.py, ui/main_window.py, ui/theme/apply.py ; audit design Apple HIG du 2026-12-22

### 2026-12-22 · Mise à jour · Design : thème système par défaut, contours lisibles, badge « Ajouté » à l'accent, icônes unifiées, arrondis
- **Composant** : App
- **Changement** : thème « Système » par défaut ; contours des boutons en `control_border` (3,8:1 jour sur blanc, 4,4:1 nuit) ; badge « Ajouté » en accent (5,2:1 jour, 5,0:1 nuit) avec une coche ; un seul triangle d'alerte, `send` dédoublonné ; échelle d'arrondis RADIUS_S/M/L (6/10/14) appliquée à la feuille de style et aux widgets.
- **Problème** : défaut « Atelier de jour » ignorant le réglage macOS ; contours des boutons à 1,4:1 ; badge violet étranger à la teinte de l'app ; deux glyphes d'alerte et une icône `send` définie deux fois ; ~70 rayons en dur disparates.
- **Solution** : défaut AUTO dans le contrôleur ; jetons `origin_*` dérivés de `soft`/`accent` ; `warning` aliasé sur `alert` ; rayons arrondis sur l'échelle, sauf pilules/cercles (moitié d'une hauteur fixe) et micro-contrôles.
- **Source** : ui/theme/controller.py, apply.py, tokens.py, icons.py ; ui/widgets/grid.py, tooltip.py, micro_fx.py, alert_bubble.py, nuancier/grid.py, nuancier/drawer.py ; ui/popin.py ; audit design Apple HIG du 2026-12-22

### 2026-12-22 · Correction · Audit (fin) : rebinding DNS, tâches remplacées, quotas persistants, temporaires orphelins, tag d'import
- **Composant** : App
- **Changement** :
  - L'Explorer vérifie l'adresse au moment même de la connexion et y épingle l'IP contrôlée, avec requests et avec curl_cffi : un DNS qui change entre le contrôle et la requête est refusé, et une panne DNS reste un « site injoignable ».
  - Une tâche de fond remplacée par une autre déclenche désormais son nettoyage de fin, sans livrer de résultat périmé.
  - Les quotas publics de la passerelle NAS survivent à un redémarrage, et à une panne de leur base : la mémoire repart du dernier compte connu puis le reverse en base à la reprise.
  - Le test d'épinglage des liens et listes vérifie le comportement (toute requête hors épinglage échoue) au lieu de chercher un motif de texte.
  - Au démarrage, les fichiers temporaires laissés par un arrêt brutal sont supprimés, dans les dossiers de l'application uniquement.
  - Le tag « Modèle importé » est posé même si la provenance est enregistrée avant l'indexation.
- **Problème** :
  - libcurl et urllib3 résolvaient le nom une seconde fois après le contrôle anti-SSRF.
  - `on_finished` d'une tâche remplacée n'était jamais appelé.
  - Les quotas étaient tenus en mémoire.
  - Seuls les `finally` nettoyaient les temporaires.
  - `tag_imported` n'agissait que si le motif existait déjà.
- **Solution** :
  - Adaptateur requests à connexion épinglée, et `CURLOPT_RESOLVE` posé requête par requête (`core/explore.py`), y compris pour les liens et les listes (`_pinned_get`) ; résolution dédoublonnée.
  - `on_finished` appelé pour toute tâche, résultats toujours filtrés par génération, avec des garde-fous dans la recherche de l'Explorer.
  - Table SQLite `settings/gateway_quotas.sqlite` (WAL, incrément atomique, repli en mémoire toujours limité, nouvel essai de la base après 30 s) ; option `--quota-db`.
  - `core/temp_sweep.py` : motifs exacts, âge minimal de 6 h (7 jours pour les mises à jour), pid mort, liens symboliques non suivis.
  - Appel de `tag_imported` à la création d'un motif par l'indexeur ; un tag retiré à la main n'est pas reposé.
- **Source** : core/explore.py, core/explore_links.py, core/explore_lists.py, ui/workers.py, ui/explore_search.py, scripts/nas_gateway.py, deploy/nas/run_gateway.sh, docs/collection-nas.md, core/temp_sweep.py, ui/main_window.py, core/indexer.py ; tests correspondants ; audit du 2026-12-21

### 2026-12-21 · Correction · Audit (suite) : 8 défauts corrigés
- **Composant** : App
- **Changement** : un nom d'hôte résolu vers une IP privée est refusé à chaque saut ; un envoi à la clé dont la réponse est illisible ou l'empreinte fausse est vérifié via la liste des fichiers ; les redirections de la mise à jour sont validées avant contact ; l'arrêt ne ferme plus la base sous une tâche encore active ; le panneau des tags se déconnecte des auto-tags à sa destruction ; une interruption dans une tâche d'arrière-plan est remontée comme erreur ; un .pes/.jef vide ou tronqué donne un message clair ; deux sauvegardes simultanées vers la même cible n'utilisent plus le même fichier temporaire
- **Problème** : SSRF par DNS (127.0.0.1.nip.io), faux « échec » d'envoi alors que le fichier était écrit, hôte non fiable contacté avant le contrôle, écriture dans une base fermée à l'arrêt, rappel fantôme d'un panneau détruit, traceback PySide sur KeyboardInterrupt/SystemExit, « Format non lisible : TypeError », collision du temporaire de sauvegarde
- **Solution** : résolution DNS dans le fil de travail (la résolution échouée ne refuse pas) ; réconciliation étendue aux réponses 200 inexploitables ; redirections suivies à la main (5 max) ; arrêt sans fermeture de base si l'attente expire ; méthode liée au lieu d'un lambda ; BaseException interceptée ; erreurs bas niveau de pyembroidery ramenées au message « fichier corrompu » ; fil + PID dans le nom du temporaire
- **Source** : core/explore.py, core/transfer.py, core/updater.py, ui/context.py, ui/widgets/tags_panel.py, ui/workers.py, core/formats/reader.py, core/backup.py, core/locales/en_core_a.py ; audit du 2026-12-21

### 2026-12-21 · Correction · Audit : durcissement Explorer, passerelle NAS et transport
- **Composant** : App
- **Changement** : le nom d'un fichier téléchargé est réduit à sa dernière composante après décodage de l'URL (plus d'écriture hors du cache). Un Content-Length illisible est traité comme inconnu (Explorer, transport NAS, mise à jour). La garde anti-SSRF refuse NAT64 et IPv4-mappée vers une IP privée, ainsi que fec0::/10. La passerelle NAS compare « settings » sans tenir compte de la casse, refuse les liens symboliques vers ses réglages et accepte 128 connexions en attente. Chaque téléchargement NAS écrit dans un .part unique.
- **Problème** : écriture hors cache via %2F, ValueError brute, contournements SSRF, réglages NAS exposés par la casse ou un lien, échec de deux téléchargements simultanés d'un même motif
- **Solution** : correctifs minimaux avec un test de régression par zone ; la fixture de tests neutralise BRODERIE_CACHE_DIR. Reste ouvert : hôtes du type 127.0.0.1.nip.io (il faudrait une résolution DNS).
- **Source** : core/explore.py, core/nas/transport.py, core/updater.py, scripts/nas_gateway.py, tests/conftest.py ; audit du 2026-12-21

### 2026-12-21 · Correction · Audit : 6 défauts corrigés (envoi, Atelier, simulateur, auto-tags, garde des sources)
- **Composant** : App
- **Changement** : un délai dépassé à l'envoi interrompt le lot ; un motif de hauteur ou largeur nulle plus grand que le cadre est signalé ; « Envoyer à la machine » de l'Atelier ne remplace plus l'INF/BMP d'un autre motif ; un démarrage du simulateur arrivé après son arrêt est ignoré ; un fichier momentanément absent pendant les auto-tags est retraité à son retour ; la garde des sources conserve ses derniers dossiers si la base est indisponible
- **Problème** : lot de N motifs vers une clé muette = N délais complets ; ligne droite de 24 m envoyée sans avertissement ; rose.INF/rose.BMP écrasés par l'enregistrement de « rose » ; simulateur « démarré » alors que la clé est arrêtée ; marqueur permanent posé sur un volume démonté ; écriture autorisée dans un dossier source quand la base est verrouillée
- **Solution** : timeout fatal après la réconciliation (comme un 401) ; dimension nulle traitée comme 0 mm ; radical libre pour le trio EXP/INF/BMP (insensible à la casse) ; compteur de génération dans `stop_sync` ; pas de marqueur si fichier absent ou lecture transitoire ; cache des derniers dossiers lus par fournisseur et avertissement journalisé
- **Source** : core/transfer.py, ui/atelier/library.py, ui/simulator_controller.py, core/autotag_job.py, core/source_guard.py, ui/context.py, tests associés ; audit du 2026-12-21

### 2026-12-21 · Mise à jour · Pastille « Ajouté » dans l'Explorer et tag « Modèle importé »
- **Composant** : App
- **Changement** : les motifs ajoutés ne se distinguent plus dans la collection (plus de pastille ni de fond teinté). Dans l'Explorer, un résultat déjà dans la collection porte la pastille « Ajouté » (bas gauche de la vignette), dès l'ajout et jusqu'à la suppression du motif. Tout motif importé (Explorer, catalogue distant, import de fichiers, Atelier) reçoit en plus le tag « Modèle importé », ce qui permet de les regrouper depuis le bloc Tags ; les motifs déjà importés l'obtiennent à la mise à jour. Les téléchargements depuis les sites web enregistrent maintenant leur provenance.
- **Problème** : la pastille de provenance de la collection alourdissait la grille ; l'Explorer ne disait pas qu'un résultat était déjà ajouté
- **Solution** : `OriginRepo.added_keys()` (une requête, clés `item_key` ou `nas_shared:<empreinte>`) lue une fois et invalidée à chaque recherche ou ajout ; `OriginRepo.record` pose le tag via `tag_imported` (aussi utilisé par la migration 019) ; tag manuel, français, jamais réappliqué après retrait à la main sauf nouvel import
- **Source** : core/repos/origins.py, core/db.py, data/migrations/019.sql, ui/explore_actions.py, ui/widgets/grid.py, ui/main_window.py, ui/theme/tokens.py, tests/test_origin_badge.py

### 2026-12-21 · Mise à jour · Icônes de la recherche : loupe pour la collection, boussole pour l'Explorer
- **Composant** : App
- **Changement** : le sélecteur du champ de recherche affiche une loupe en mode Collection et une boussole en mode Explorer. La page « Exploration » des Paramètres prend aussi la boussole.
- **Problème** : la collection avait l'icône bibliothèque et l'Explorer la loupe, ce qui prêtait à confusion
- **Solution** : nouvelle icône `compass` (ui/theme/icons.py) ; `SCOPE_ICONS` de la barre de filtre et icône de la page Exploration mises à jour
- **Source** : ui/theme/icons.py, ui/widgets/filter_bar.py, ui/widgets/settings/search.py ; demande de l'utilisateur

### 2026-12-21 · Correction · Erreur après l'ajout d'un motif une fois les Paramètres fermés
- **Composant** : App
- **Changement** : ajouter un motif à la collection (depuis l'Explorer ou ailleurs) n'affiche plus « Internal C++ object (QPushButton) already deleted »
- **Problème** : le panneau Général des Paramètres restait abonné aux signaux de l'analyse automatique des tags par des lambdas, que Qt ne déconnecte pas. Après sa fermeture, l'analyse lancée par l'ajout touchait ses boutons détruits.
- **Solution** : abonnement par méthodes liées, déconnectées par Qt à la destruction du panneau
- **Source** : ui/widgets/general_settings.py, tests/test_ui_autotags.py

### 2026-12-21 · Ajout · Catalogue distant ouvert à tous : recherche en ligne sans configuration
- **Composant** : App
- **Changement** : toute personne qui installe l'application voit les résultats gratuits du catalogue distant dans l'Explorer, sans rien installer ni saisir. La recherche se fait sur le NAS (50 résultats au plus), les vignettes sont libres et 20 motifs par jour et par adresse sont téléchargeables. Avec un jeton, la synchronisation complète et l'accès sans limite ne changent pas.
- **Problème** : le catalogue distant exigeait Tailscale et un jeton sur chaque Mac. L'index complet (320 Mo) était téléchargé, ce qui revenait à donner toute la collection.
- **Solution** :
  - Passerelle exposée par Tailscale Funnel (HTTPS, aucun port ouvert sur la box).
  - Nouveau point `/api/search`, sans pagination ni parcours à vide, limité à environ 10 recherches par minute sans jeton.
  - Quota quotidien par IP sur les fichiers (IPv6 regroupé par /64).
  - Index et manifeste toujours réservés aux jetons.
  - Côté app : adresse par défaut intégrée (`core/nas/__init__.py` `DEFAULT_URL`), recherche en ligne quand il n'y a pas d'index local, `https` accepté sans jeton pour un hôte public, message clair en cas de limite atteinte (HTTP 429).
- **Source** : scripts/nas_gateway.py, core/explore_nas.py, core/nas/transport.py, ui/widgets/settings/search.py, deploy/nas/run_gateway.sh, docs/collection-nas.md, tests/test_nas_gateway.py, tests/test_explore_nas.py, tests/test_nas_transport.py, tests/test_nas_settings.py

### 2026-12-21 · Correction · Scripts du NAS : dossier de travail sur le bon volume
- **Composant** : Doc
- **Changement** : `run_gateway.sh` et `run_indexer.sh` cherchent le code et le venv dans `/var/services/homes/broderie/broderie`
- **Problème** : le chemin par défaut `/volume1/homes/…` n'existe pas quand les dossiers personnels sont sur un autre volume (ici `/volume2`) : la passerelle ne redémarrait pas sans `WORK` explicite
- **Solution** : passer par le lien DSM `/var/services/homes`, valable quel que soit le volume
- **Source** : deploy/nas/run_gateway.sh, deploy/nas/run_indexer.sh, docs/collection-nas.md

### 2026-12-21 · Mise à jour · Catalogue distant : réanalyse des motifs non convertibles quand le moteur change
- **Composant** : App
- **Changement** : l'indexeur du NAS réanalyse les motifs non convertibles en EXP lorsque la version du moteur change, sans tout rehacher
- **Problème** : l'indexation incrémentale réutilisait les lignes inchangées : un correctif de conversion n'aurait jamais été appliqué aux 4 953 motifs en échec
- **Solution** : `ENGINE_VERSION` (core/embroidery_engine.py) mémorisé dans l'index ; à la prochaine passe, seules les lignes non convertibles sont réanalysées
- **Source** : core/embroidery_engine.py, scripts/index_nas_collection.py, tests/test_nas_indexer.py

### 2026-12-21 · Correction · Conversion EXP : saut sans coupe suivi d'un point lointain
- **Composant** : App
- **Changement** : la conversion de VP3, PCS et PES n'échoue plus sur « Point inséré hors du segment d'origine » ; le fil n'est plus brodé en travers après un saut
- **Problème** : après un saut sans coupe, le point suivant était cousu en ligne droite depuis la position du saut, découpé en points intermédiaires hors du segment source (4 953 fichiers sur 102 624 du NAS en échec, dont 83 % des VP3 et 99 % des PCS)
- **Solution** : après un saut, le point suivant est rejoint par un saut (core/convert.py, `_build_ops`) ; vérificateur et tolérances inchangés
- **Source** : core/convert.py, tests/test_convert.py ; diagnostic sur 6 fichiers réels du NAS (6/6 convertis après correctif)

### 2026-12-21 · Mise à jour · Popins restantes ajustées à leur contenu
- **Composant** : App
- **Changement** : l'envoi vers la clé, le lettrage, l'import d'image de l'Atelier, la lecture point par point, l'aide-mémoire des raccourcis et les notes de version des Paramètres prennent la hauteur de leur contenu : tableaux et listes montrés en entier, boutons en pied, plus de grand vide ; le défilement n'apparaît qu'au plafond de la fenêtre.
- **Problème** : tailles fixes (980×680, 820×440, 940×520, 720×640, 540×600, notes plafonnées à 130 px) : zones vides ou défilement interne alors que la liste tenait.
- **Solution** : largeur minimale à la place de la taille imposée (la popin suit alors le contenu) ; nouveaux widgets `FitStack`, `FitTable`, `FitTree`, `FitText` ; aperçus avec taille préférée.
- **Source** : ui/widgets/fit_list.py, send_dialog.py, shortcuts_help.py, stitch_player.py, settings/general.py, ui/atelier/import_dialog.py, lettering_dialog.py, tests/test_popin.py

### 2026-12-21 · Ajout · Badge de provenance sur les motifs ajoutés
- **Composant** : App
- **Changement** : un motif qui a une provenance enregistrée (NAS, import, dessin, site web) porte une pastille « NAS », « Import », « Dessin » ou « Web » en bas à droite de sa vignette, et sa carte a un fond légèrement teinté (violet doux), distinct des motifs de l'utilisateur.
- **Problème** : rien ne distinguait dans la bibliothèque un motif ajouté d'un motif de la collection personnelle.
- **Solution** : la provenance (`pattern_origin.site`) est lue dans la requête de la grille (sous-requête par empreinte, sans requête par carte) ; jetons de thème `origin_tint`, `origin_badge`, `origin_text` (jour et feutré, contrastes testés) ; pas de pastille pour « manual » (copie sans provenance).
- **Source** : `core/repos/motifs.py`, `core/models.py`, `ui/widgets/cards.py` (`origin_label`), `ui/widgets/grid.py`, `ui/theme/tokens.py`, `core/locales/en_catalogue.py`, `tests/test_origin_badge.py`

### 2026-12-21 · Ajout · Motifs venus d'ailleurs rangés dans _external/
- **Composant** : App
- **Changement** : les motifs qui ne viennent pas d'une collection (Explorer web, dessins vectorisés, motifs du NAS enregistrés depuis l'Atelier, fichiers glissés sur la fenêtre ou choisis via Fichier › Importer des motifs…) sont copiés dans `_external/{slug}-{id}/` de la collection principale, sous le nom `{slug}_{AAAA-MM-JJ}[-n].{ext}`, avec leurs .INF/.BMP au même nom de base. Une version plus récente d'un même motif s'ajoute dans son dossier (provenance : `parent_sha256`, `source_version`) ; un doublon exact n'est pas recopié. La date finale n'apparaît plus dans le titre. Réenregistrer dans l'Atelier un motif d'une collection propose son dossier parent.
- **Problème** : ces motifs étaient déposés en vrac à la racine d'une collection, sans trace des versions, et rien ne permettait d'importer un fichier externe sans l'ajouter comme dossier source.
- **Solution** : colonne `source_folder.is_primary` (migration 018, plus ancienne collection), module `core/external_import.py` (copie vers `.part`, empreinte vérifiée, `os.replace`, source jamais modifiée), exception limitée `allow_external_write` dans `core/source_guard.py`, travail en tâche de fond. Sans collection principale accessible, l'import est refusé et journalisé (`broderie.external`).
- **Source** : core/external_import.py, core/source_guard.py, core/repositories.py, core/indexer.py, core/explore.py, ui/explore_actions.py, ui/atelier/library.py, ui/main_window.py, docs/superpowers/specs/2026-12-21-external-import-design.md, migration 018

### 2026-12-21 · Ajout · Export multi-formats et trio EXP + INF + BMP
- **Composant** : App
- **Changement** : l'export EXP de l'Atelier écrit aussi l'INF (fils de l'Atelier) et le BMP, même radical, et l'enregistrement pour l'envoi fait de même ; l'envoi à la clé génère en mémoire l'INF et le BMP d'un EXP qui n'en a pas (fils : bobines attribuées au motif, puis INF du catalogue, puis couleurs du fichier, puis palette par défaut) ; nouvelle action « Exporter en plusieurs formats… » (PES, DST, EXP + INF + BMP, JEF, VP3, XXX, SVG) avec popin, écriture en arrière-plan et bilan par format.
- **Problème** : un EXP exporté ou envoyé sans INF ni BMP laisse la machine sans liste de fils ni aperçu ; un seul format à la fois.
- **Solution** : `core.atelier.io.write_companions` / `export_many` s'appuient sur `bernina_export.prepare_trio` ; `transfer.add_missing_companions` produit les compagnons sans rien écrire près de la source ; confirmation avant de remplacer un INF ou BMP existant ; HUS, PCS, VIP, EMB et ART restent non générables (pyembroidery ne les écrit pas).
- **Source** : core/atelier/io.py, core/transfer.py, ui/main_window.py, ui/atelier/multi_export.py, ui/atelier/page.py, ui/atelier/library.py, ui/atelier/menus.py, tests/test_export_multi.py

### 2026-12-20 17:00 (approx.) · Ajout · Sources de l'Explorer : tout (dé)sélectionner, popin ajustée
- **Composant** : App
- **Changement** : boutons « Tout sélectionner » et « Tout désélectionner » au-dessus de la liste des sources (Réglages › Recherche et popin des sources de l'Explorer). Dans la popin, la liste suit la hauteur de la fenêtre, une marge sépare les onglets du contenu, et Enregistrer / Annuler restent fixés en bas.
- **Problème** : cocher ou décocher les sources une à une ; zone défilante de hauteur fixe ; champ de recherche collé aux onglets ; boutons d'action qui défilaient.
- **Solution** : un seul `_set_all()` dans `ExploreSites` (une sauvegarde) ; pied de page hors de la zone défilante.
- **Source** : ui/widgets/settings/search.py, ui/explore_site_dialog.py, tests/test_settings_search.py

### 2026-12-20 12:10 · Ajout · Explorer : prix étrangers affichés en euros
- **Composant** : App
- **Changement** : les prix en dollars, livres ou autre devise s'affichent convertis en euros, au taux de référence du jour de la Banque centrale européenne : « ≈ 1,31 € » sur la carte et dans les favoris, « ≈ 1,31 € ($1.40) » dans la fiche. Les prix en euros ne changent pas. Sans taux disponible (hors ligne au premier lancement), le prix d'origine reste affiché. Les boutiques Shopify (emblibrary) affichent maintenant leur devise.
- **Problème** : prix affichés dans la devise du site, donc difficiles à comparer ; les prix Shopify n'avaient aucune devise (« 1.40 »), car la page n'est pas lue quand la méthode API est mémorisée.
- **Solution** : `core/currency.py` lit les taux BCE (`eurofxref-daily.xml`), les garde 12 h en cache et convertit à l'affichage seulement : le prix lu reste stocké tel quel, donc le filtre de prix et le cache des recherches ne changent pas. Les taux sont rafraîchis en fond à chaque recherche Explorer. Pour Shopify, la devise vient de `/cart.js` quand la page n'a pas été lue. « $ » est compris comme dollar US.
- **Source** : `core/currency.py`, `core/explore_extract.py`, `ui/explore_search.py`, `ui/widgets/grid.py`, `ui/widgets/favorites_panel.py`, `ui/widgets/explore_props.py` ; `tests/test_currency.py`.

### 2026-12-20 01:30 (approx.) · Ajout · Explorer : dessins gratuits vectorisés automatiquement
- **Composant** : App
- **Changement** :
  - nouveaux onglets **Motifs / Dessins / Références** dans la ligne de titre de l'Explorer, et seules les sources de l'onglet actif sont interrogées :
    - Dessins : Iconify, Wikimedia Commons, Openclipart, Pixabay (clé) ;
    - Références : The Met, Smithsonian (clé) ;
  - « Ajouter à la collection » sur un dessin le télécharge, le contrôle et le vectorise automatiquement, puis le range en trio EXP + INF + BMP dans le dossier des téléchargements ;
  - les images qui ne ressemblent pas à un dessin au trait (photos) disparaissent des résultats ;
  - la fiche du motif affiche la source, la licence et l'auteur, avec « Revectoriser dans l'Atelier » ;
  - Fichier › **Importer des dessins…** fait passer des fichiers locaux (SVG Repo, unDraw…) dans le même traitement ;
  - Réglages › Exploration › **Clés d'API** (Smithsonian, Pixabay).
- **Problème** : les résultats Iconify ne pouvaient pas s'ajouter ; aucune source de dessins libres ; aucune trace de la licence d'un motif téléchargé.
- **Solution** :
  - `core/art_import.py` : octets magiques ; SVG sûr (DOCTYPE/ENTITY refusés ; scripts, `on*` et liens externes retirés ; `currentColor` en noir) ; EPS par Ghostscript s'il est installé ; `digitize` ; plafond de 50 000 points ; trio par `prepare_trio`, écrit tout ou rien sans écraser ;
  - `core/explore_sources/art.py` : registre unique des adresses, onglets et clés ;
  - `core/explore_art.py` : lecteurs, licences (tout gardé sauf « tous droits réservés »), une nouvelle tentative, coupe-circuit, filtre « dessin au trait » ;
  - provenance dans `pattern_origin` (commit 9bf4201) ; doublons reconnus par l'empreinte du fichier téléchargé.
- **Source** :
  - `docs/superpowers/specs/2026-12-19-sources-dessins-design.md`, `docs/sources-dessins.md` ;
  - vérifications réelles du 2026-12-19/20 : API JSON Openclipart morte (flux `/search/feed.json` à la place) ; `/v1/search` du Met retiré le 2026-10-01 (v1.1 : seul `departmentId=9` est respecté) ; « too busy » de Commons en HTTP 200 ;
  - Freepik, Vecteezy et The Noun Project non intégrés : documentation non vérifiable ;
  - tests `tests/test_art_import.py`, `tests/test_explore_ui.py`, `tests/test_origins_repo.py`.

### 2026-12-20 · Mise à jour · Popins adaptatives et respiration du menu latéral
- **Composant** : App
- **Changement** : la hauteur des popins sans taille imposée suit leur contenu (plafonnée à la fenêtre) et se recalcule quand il change ; les listes de sources s'affichent en entier ; la popin des sources épouse l'onglet affiché ; Corriger, Marquer comme brodé, Mise à jour, Doublons, import .INF et fusion de bobines perdent leur taille fixe et leur espace vide ; la liste des dossiers sources des Réglages s'affiche en entier ; icône et compteur des lignes du menu latéral gagnent une marge intérieure.
- **Problème** : grands vides et listes défilantes dans les popins ; icône et compteur collés au bord de la pilule.
- **Solution** : refit automatique dans `popin._Layer`, composants `FitList` / `FitScroll` / `FitTabs`, marges `ROW_PAD` et QSS des arbres de panneau.
- **Source** : `ui/popin.py`, `ui/widgets/fit_list.py`, `ui/explore_site_dialog.py`, `ui/widgets/active_bar.py`, `ui/theme/apply.py`

### 2026-12-20 · Ajout · Catalogue distant (collection du NAS) dans l'Explorer
- **Composant** : App
- **Changement** : nouvelle source « Catalogue distant » / « Remote Catalog », cochée par défaut : recherche dans la collection du NAS, filtres Format et Cerceau (pour toutes les sources), aperçus, mention « Non convertible en EXP », « Ouvrir dans l'Atelier ». Réglages › Recherche › « Catalogue distant (NAS) » : adresse, jeton d'accès (gardé dans le Trousseau macOS), état et « Synchroniser maintenant ». L'index se synchronise au lancement, en tâche de fond. Tout enregistrement d'un motif du NAS va dans la collection personnelle avec sa provenance (site, chemin, empreinte d'origine, version de l'index).
- **Problème** : la collection du NAS (~103 000 motifs, surtout .PES) n'était pas consultable depuis l'application, ni depuis l'extérieur du domicile, et rien ne devait pouvoir y écrire.
- **Solution** : moteur sans Qt partagé (`core/embroidery_engine.py` : lecture, test réel de conversion EXP, palette .INF, tags FR/EN, tailles), indexeur de nuit reprenable sur le NAS (Python 3.9 de DSM, sans Docker), passerelle HTTP lecture seule (GET/HEAD, jeton Bearer révocable, limite de débit, liste blanche, sans redirection) derrière Tailscale ou le reverse proxy HTTPS de DSM. Toutes les données du NAS (catalogue, vignettes, base de travail, empreintes des jetons, journaux) sont regroupées dans `embroidery_files/settings/`, jamais indexé ni servi hormis le catalogue et les vignettes. L'application télécharge l'index SQLite (empreinte vérifiée) et cherche en local, fichiers et vignettes à la demande ; hors ligne, l'index local reste utilisable. Adresses publiques seulement en https avec jeton ; aucune URL File Station ni SynoToken.
- **Source** : core/nas/, core/explore_nas.py, core/embroidery_engine.py, core/keychain.py, scripts/index_nas_collection.py, scripts/nas_gateway.py, deploy/nas/, ui/widgets/settings/search.py, ui/explore_actions.py, ui/atelier/, core/locales/en_nas.py, migration 017, docs/collection-nas.md

### 2026-12-20 · Mise à jour · Explorer : une seule recherche sur toutes les sources
- **Composant** : App
- **Changement** : le sélecteur Motifs | Dessins | Références disparaît ; une recherche interroge ensemble toutes les sources activées (sites de broderie, dessins, références) et affiche une seule liste. Les actions par résultat sont inchangées (téléchargement, « Revectoriser / ajouter » pour un dessin). Le filtre de prix s'applique à tous les résultats (un dessin sans prix compte comme gratuit).
- **Problème** : séparer dessins et références n'avait pas de sens dans l'Explorer : le format n'a pas d'importance puisque tout sera converti à terme.
- **Solution** : suppression du concept d'onglet (réglage `explore_tab` ignoré, constantes et `tab_of` retirés) ; `ExploreSearch.active_sites()` remplace `tab_sites()` et ne retire que les sources dont la clé d'API manque.
- **Source** : ui/explore_search.py, ui/main_window.py, core/explore_sources/art.py, tests/test_explore_ui.py, tests/test_art_import.py

### 2026-12-20 · Correction · Suppression puis ajout d'un motif : visuel, compagnons et double ajout
- **Composant** : App
- **Changement** : la suppression d'un motif oublie sa vignette en mémoire, met aussi à la corbeille ses compagnons .INF/.BMP et efface son origine ; un double clic sur l'ajout d'un dessin de l'Explorer n'écrit plus qu'un seul trio.
- **Problème** : SQLite réutilise les id de motif : un nouveau motif affichait la vignette du supprimé. Les compagnons et l'origine restaient. Deux envois du même dessin écrivaient rose.EXP puis rose_2.EXP.
- **Solution** : `ThumbLoader.drop(ids)` appelé avant le rechargement ; `trash_units` ajoute les compagnons ; `remove_units` supprime `pattern_origin` ; `TaskRunner.is_running` ignore le second clic et `import_art` retire le trio écrit si annulé.
- **Source** : ui/thumbs.py, ui/main_window.py, ui/delete_motifs.py, core/repos/motifs.py, ui/workers.py, ui/explore_actions.py, core/art_import.py, tests/test_delete_reuse.py


### 2026-12-19 20:40 · Ajout · Base : provenance des fichiers de la collection
- **Composant** : App
- **Changement** : nouvelle table `pattern_origin`, sans effet visible pour l'instant. Elle garde l'origine de chaque fichier de la collection (site, page, adresse, prix, licence, auteur, empreinte du fichier téléchargé, original, dimensions, état). Il y a une ligne par empreinte, et la première provenance connue est gardée. Une copie modifiée pointe vers son parent immédiat.
- **Problème** : aucune trace de l'origine, du prix ni de la licence d'un motif téléchargé ; deux chantiers (« acquisition Explorer » et « sources de dessins ») prévoyaient chacun leur propre migration 016.
- **Solution** : un seul schéma commun aux deux chantiers. La migration `data/migrations/016.sql` est indexée par le `sha256` du fichier, comme `pattern.sha256`, ce qui survit aux réindexations. `core/repos/origins.py` fournit `record` (INSERT OR IGNORE), `get`, `by_content` et `known_contents`. Ce dernier ne compte que les fichiers encore présents dans la collection : un motif supprimé redevient importable.
- **Source** : commit 9bf4201 ; accord entre les deux sessions du 2026-12-19 ; `tests/test_origins_repo.py`.

### 2026-12-19 20:34 · Correction · Explorer : le filtre Tous / Gratuit / Payant trie selon le prix de chaque résultat
- **Composant** : App
- **Changement** : « Payant » montre les articles qui ont un prix, même sur un site déclaré gratuit ; « Gratuit » montre les articles à 0 €, même sur un site payant. Un prix inconnu suit le type du site. Les vignettes restent sur leur carte quand on filtre. Une carte dont la fiche révèle le prix change de filtre toute seule. Le dernier filtre choisi est retrouvé au lancement suivant.
- **Problème** : le filtre triait selon le type déclaré du site. Les sites intégrés étant tous gratuits, « Payant » restait vide et « Gratuit » montrait des articles à 4,99 €. Les vignettes étant rangées par numéro de ligne, filtrer affichait l'image d'un autre résultat. Le filtre, le badge de la fiche et le sous-titre des bookmarks appliquaient trois règles différentes.
- **Solution** : une seule règle de prix (`core/explore_sources/pricing.py`) utilisée par le filtre, le badge et les bookmarks. Les vignettes sont recalées par clé de résultat à chaque affichage (`ui/explore_search.py`). Le filtre est refait après l'enrichissement des fiches. Le choix est mémorisé dans le réglage `explore_price_filter`.
- **Source** : commits c6d560e, 25db60b, 36d43ce, 6114bfa, e5f0919 ; design `docs/superpowers/specs/2026-12-19-explorer-acquisition-design.md`, plan `docs/superpowers/plans/2026-12-19-explorer-filtre-prix.md`.

### 2026-12-19 17:58 · Correction · Atelier : un motif glissé sur l'Atelier ouvert s'y ouvre
- **Composant** : App
- **Changement** : un motif de la bibliothèque (grille, favoris, vue par dossiers) glissé directement sur l'Atelier ouvert (canevas, onglets) s'ouvre dans un nouvel onglet, comme un dépôt sur « Atelier (Beta) » de la barre latérale.
- **Problème** : seule l'entrée « Atelier (Beta) » de la barre latérale acceptait le dépôt ; sur la page de l'Atelier, le canevas (scène graphique) refusait le glissement et rien ne s'ouvrait.
- **Solution** : `AtelierPage` accepte le type MIME des motifs (`setAcceptDrops`, filtre d'évènements sur le canevas) et émet `motifs_dropped`, relié à `_atelier_dropped` de la fenêtre (`ui/atelier/page.py`, `ui/main_window.py`).
- **Source** : signalement de l'utilisateur ; tests `test_drop_on_open_atelier_page_opens_motifs`, `test_atelier_page_refuses_foreign_drops` (`tests/test_ui_atelier_entry_points.py`).

## 0.9.1 — 2026-12-19

### 2026-12-19 11:39 · Correction · Mac Intel (macOS 11) : plus de plantage au lancement sur une erreur de dessin
- **Composant** : App
- **Changement** :
  - Une erreur inattendue est maintenant signalée par une boîte non bloquante, ouverte depuis la boucle principale (une seule à la fois), et sa trace complète est écrite dans le journal.
  - Le bouton de bibliothèque (en haut à gauche), l'ombre des cartes et les vignettes de la clé ne lisent plus le support de dessin quand celui-ci est indisponible : l'image est sautée au lieu de lever une erreur.
- **Problème** : 0.9.0 sur Mac Intel natif, macOS 11.7.11 : SIGSEGV dans `QBackingStore::flush`. Le dessin du bouton de bibliothèque levait une exception (`p.device()` nul quand la surface de la fenêtre n'est pas disponible) ; le hook d'exception ouvrait alors `QMessageBox.exec()` en plein `paintEvent` ; la boucle modale repeignait la fenêtre pendant son propre dessin et Qt plantait (`QCALayerBackingStore::blitBuffer`, image de destination nulle). Le même hook, appelé depuis un thread de travail, aurait créé un widget hors du thread UI.
- **Solution** : `_install_excepthook` (`main.py`) : journalisation avec trace, puis signal en file d'attente vers le thread UI et `QMessageBox.open()` ; `_show_fatal` (bloquant) reste réservé à l'échec de démarrage. `QPainter.isActive()` et `self.devicePixelRatioF()` dans `_SwitchButton.paintEvent` (`ui/widgets/library_switcher.py`) ; `p.device()` vérifié dans `ui/widgets/hover_fx.py` et `ui/widgets/key_files_view.py`.
- **Source** : rapport de plantage complet de l'utilisateur (0.9.0, 18/12 19:28, 620 s après une sortie de veille). Thread 0 : `QAbstractButtonWrapper::paintEvent` → `_PyErr_PrintEx` → `QDialog::exec` deux fois imbriqués (la trace d'exception garde le premier `QPainter` actif, le second dessin échoue à son tour), puis `QWidgetRepaintManager::sync` → `QBackingStore::flush` → SIGSEGV ; Thread 6 = scan en arrière-plan (`os.lstat`), sans lien avec l'interface. Désassemblage de `libqcocoa.dylib` x86_64 ; tests `tests/test_excepthook.py`.

### 2026-12-18 20:33 · Correction · Grille : plus d'erreur si elle est fermée pendant la restauration du défilement
- **Composant** : App
- **Changement** : la restauration de la position de défilement de la grille (0 et 60 ms après un rechargement) et l'effacement du liseré de l'ajout rapide sont annulés si le widget est détruit entre-temps.
- **Problème** : minuteries sans objet de contexte ; si la grille disparaissait avant leur déclenchement → `RuntimeError: Internal C++ object (MotifGrid) already deleted` (boîte « Une erreur inattendue » dans l'app). Reproduit à chaque fois dans `test_drag_from_favorites` avec les dépendances Intel (x86_64), plus lentes.
- **Solution** : `QTimer.singleShot(delai, self, …)` dans `ui/widgets/grid.py` et `ui/widgets/quick_add.py`.
- **Source** : passe Intel de l'audit du 2026-12-18 (suite complète sous `arch -x86_64` : 3173 réussis, 1 erreur, celle-ci).

### 2026-12-18 19:58 · Mise à jour · Envoi : fichier lu une seule fois ; tests Explorer 3 fois plus rapides
- **Composant** : App
- **Changement** :
  - À l'envoi, chaque fichier de motif est lu et vérifié (empreinte) une seule fois par lot, au lieu de 3.
  - Tests : les registres globaux de l'Explorer (sites perso, hôtes « navigateur », dernière requête, méthodes apprises) sont vidés après chaque test. La suite Explorer passe de 1 min 58 à 42 s (`test_probe_cards_et_woo_repli` : 30 s → 0 s).
- **Problème** : `_load` promettait une lecture unique sans rien mémoriser ; un site perso `shop.example` laissé enregistré par un test imposait au suivant la politesse réelle d'1 requête/s.
- **Solution** : `PlanItem._raw` (chemin, octets vérifiés), invalidé si le chemin d'envoi change (`core/transfer.py`) ; fixture automatique `_explore_registries_reset` (`tests/conftest.py`). Écarté : le préchargement des fichiers à l'indexation (chaque recherche passe par l'index `UNIQUE(folder_id, rel_path)`, gain non mesurable).
- **Source** : liste des restes de l'audit du 2026-12-18 (points 14, 15, 18) ; test `test_load_reads_and_hashes_file_once_per_plan_item`.

### 2026-12-18 19:58 · Correction · Fiabilité et accessibilité : export d'images, Atelier, regroupement, envoi, contrastes
- **Composant** : App
- **Changement** :
  - Les images exportées par l'Atelier (PNG, JPG…) gardent les droits usuels au lieu d'être lisibles par leur seul propriétaire.
  - Un projet Atelier abîmé ne peut plus provoquer de division par zéro : largeur, espacement et longueur de point ne descendent jamais sous les minimums de l'interface (1 mm, 0,1 mm, 0,5 mm).
  - Quand ZigZag échoue et que le moteur interne prend le relais, l'Atelier l'annonce (« ZigZag a échoué… le rendu peut différer ») au lieu de le taire.
  - Regroupement des formats : une base verrouillée ou abîmée n'est plus confondue avec « pas d'empreintes visuelles » (regroupement faux en silence) ; l'erreur remonte.
  - Fenêtre d'envoi : les lignes du tableau s'ajustent aux largeurs réelles des colonnes (170 px de haut à l'ouverture, 70 px désormais), y compris quand la fenêtre est redimensionnée.
  - Bookmark de recherche en thème clair : or foncé `#B88600` (3,3:1 sur blanc au lieu de 1,8:1) ; le jaune vif reste en thème sombre.
  - Atelier : boutons « point de référence » de 24 px au lieu de 18 (cible minimale).
- **Problème** : défauts relevés par l'audit du 2026-12-18 (restes P1) ; lignes trop hautes de la fenêtre d'envoi repérées sur capture d'écran.
- **Solution** : `ui/atelier/page.py` (`_write` sans `mkstemp`, écoute `assemble.on_fallback`) ; `DigitizeParams.__post_init__` ; `core/grouping.py` (`_embeddings` ne tolère que « no such table ») ; `ui/widgets/send_dialog.py` (`sectionResized` → `_pad_rows`) ; `ui/theme/icons.py`, `ui/widgets/filter_bar.py` ; `ui/atelier/panels.py`. Écarté : le volume démonté (macOS retire le point de montage, déjà traité comme dossier inaccessible).
- **Source** : tests `test_params_never_below_ui_minimums`, `test_embeddings_tolerate_missing_table_only`, `test_send_rows_fit_once_columns_are_laid_out`, repli ZigZag dans `test_error_and_missing_fall_back`, droits dans `test_export_pes_and_png`.

### 2026-12-18 · Refactoring · Explorer : titres et export/import des sites sortis de `core/explore.py`
- **Composant** : App
- **Changement** :
  - `core/explore_titles.py` : nettoyage des titres de sites (`clean_title`, `known_formats`), fonctions pures.
  - `core/explore_sites_io.py` : export et import des sites personnalisés, méthodes, réglages et abonnements (`export_sites`, `import_sites`, `valid_entries`, `import_extras`, `EXPORT_FORMAT`).
  - `core/explore.py` passe de 1214 à 1060 lignes ; aucun changement de comportement.
- **Problème** : `core/explore.py` mélangeait réseau, parseurs, registre de sites, vignettes, titres et export/import.
- **Solution** : extraction des deux blocs autonomes ; appelants (`explore_lists`, `explore_detail`, `explore_extract`) et tests repointés. La couche réseau reste dans `explore.py` : les tests et `explore_extract` la remplacent par `explore._get`, `_sleep`, `_new_session`… ; la déplacer rendrait ces substitutions inopérantes (risque d'appels réseau réels dans les tests).
- **Source** : audit du 2026-12-18, lot 7.

### 2026-12-18 · Refactoring · Échelle d'espacement commune (envoi, fenêtre principale, Activité)
- **Composant** : App
- **Changement** :
  - `ui/style.py` définit une échelle d'espacement (grille de 4 avec demi-pas : 2, 4, 6, 8, 12, 16, 20, 24 px, `SP_XXS` à `SP_3XL`) et `CARD_MARGINS` (16/12) pour les cartes des dialogues.
  - 43 marges et écarts de `ui/widgets/send_dialog.py`, `ui/main_window.py` et `ui/widgets/activity_panel.py` utilisent ces noms. 16 d'entre eux bougent de 1 à 2 px : les cartes de la fenêtre d'envoi et du panneau Activité ont toutes la même marge intérieure (16/12 au lieu d'un mélange 14/8, 14/10, 12/10) ; quelques écarts de 10 et 14 px passent à 8 et 12.
- **Problème** : 411 marges et écarts en dur dans 85 fichiers, sans échelle ; constantes `MARGIN`/`GAP` redéfinies module par module avec des valeurs différentes.
- **Solution** : constantes dans `ui/style.py`, où vivent déjà `PANEL_X`, `PANEL_GAP` et `HIT`. Règle d'arrondi : marges vers le haut (air), écarts vers le bas (densité) ; bordures de 1 px laissées telles quelles. Les autres fichiers migreront au fil des modifications.
- **Source** : audit du 2026-12-18, lot 6.

### 2026-12-18 · Correction · Explorer : téléchargements jamais partiels, variantes homonymes conservées ; historique d'envoi clos
- **Composant** : App
- **Changement** :
  - Un motif téléchargé est extrait dans un dossier de travail puis renommé d'un coup : un arrêt brutal ou deux téléchargements simultanés du même motif ne laissent plus un cache incomplet, servi ensuite comme complet.
  - Un ZIP qui range des variantes de même nom dans des dossiers (`4x4/rose.pes`, `5x7/rose.pes`) les garde toutes : la seconde devient `5x7_rose.pes` (sinon `rose (2).pes`).
  - Si un envoi à la clé échoue sur une erreur inattendue, sa ligne d'historique passe en « incertain » aussitôt, au lieu de rester « en cours » jusqu'au prochain démarrage.
- **Problème** : cache Explorer sans marqueur de complétude ; homonymes d'un ZIP ignorés sans avertissement ; enregistrement d'historique laissé « running » par une exception hors `DongleError`.
- **Solution** : `fetch` (`tempfile.mkdtemp` dans le cache puis `os.rename`) et `_extract_zip` dans `core/explore.py` ; `try/except` autour de `_upload_one` dans `send_batch` (`core/transfer.py`).
- **Source** : audit du 2026-12-18, lot 5 (B4, B5, B10) ; tests `test_fetch_zip_same_name_variants_all_kept`, `test_fetch_interrupted_extraction_leaves_no_partial_cache`, `test_unexpected_upload_error_closes_history_record`, `test_merge_chain_repoints_previous_merges` (la fusion était déjà testée ; seule la fusion en chaîne ne l'était pas).

### 2026-12-18 · Ajout · Réintégrer les motifs retirés du catalogue
- **Composant** : App
- **Changement** :
  - Paramètres › Bibliothèques › « Motifs retirés du catalogue » affiche le nombre de fichiers retirés. « Gérer… » ouvre la liste à cocher (dossier/nom, chemin complet en bulle) ; « Réintégrer » les rend à l'indexation et la relance aussitôt (sinon : « Ils réapparaîtront à la prochaine indexation »).
  - La popin « Supprimer les motifs » indique où réintégrer et prévient que tags, notes et couleurs corrigées sont effacés dans les deux cas.
- **Problème** : « Retirer du catalogue » était sans retour : la liste `excluded_path` n'était jamais vidée, les fichiers restaient invisibles pour toujours.
- **Solution** : `MotifRepo.excluded_paths` / `include_paths` (`core/repos/motifs.py`) ; `ExcludedWidget` et `ExcludedDialog` (`ui/widgets/settings/libraries.py`) ; texte de `ui/delete_motifs.py`. Pas de bouton « Annuler » après le retrait (décision du 2026-12-18) : il ne pourrait pas rendre les données effacées.
- **Source** : audit du 2026-12-18, lot 4 ; traductions dans `core/locales/en_settings_key.py` et `en_common.py` ; tests dans `tests/test_delete_motifs.py`.

### 2026-12-18 · Mise à jour · Pastille orange plus lisible, retrait expliqué clairement, menu Fenêtre complété
- **Composant** : App
- **Changement** :
  - La pastille de bibliothèque orange est un peu plus foncée (`#d97011`) : le glyphe blanc atteint 3,35:1 au lieu de 2,9:1.
  - La popin « Supprimer les motifs » explique « Retirer du catalogue » sans jargon : les fichiers restent sur le disque mais ne sont plus montrés, même après une nouvelle analyse des dossiers.
  - Menu Fenêtre du catalogue : « Réduire » devient « Placer dans le Dock » (libellé macOS, déjà utilisé par l'Atelier) et « Réduire/agrandir » est ajouté.
- **Problème** : contraste sous le seuil de 3:1 pour un élément graphique ; « ignore aux prochaines indexations » incompréhensible pour un non-technicien ; menu Fenêtre réduit à une commande.
- **Solution** : `LIBRARY_COLORS["orange"]` dans `ui/theme/tokens.py` ; texte de `ui/delete_motifs.py` et sa traduction (`core/locales/en_common.py`) ; action ajoutée dans `ui/main_window.py` (même comportement que l'Atelier, sans raccourci pour éviter un conflit), entrée EN « Réduire » retirée.
- **Source** : audit du 2026-12-18, lot 3 ; `tests/test_ui_window.py` mis à jour.

### 2026-12-18 · Refactoring · Hygiène du code : imports morts, ruff, messages de l'Atelier traduits
- **Composant** : App
- **Changement** :
  - 52 imports inutilisés retirés dans 33 fichiers de `core/` et `ui/` (aucun n'était réimporté ailleurs ni remplacé dans un test).
  - `ruff==0.17.8` ajouté aux dépendances de développement.
  - Le marqueur de test `slow` est déclaré (plus d'avertissement pytest).
  - `_atomic_write` des bobines : la branche « erreur journalisée sans exception », jamais utilisée, est retirée.
  - Les erreurs d'ouverture et d'export de l'Atelier (« Fichier illisible », « Format inconnu », « Rien à exporter ») s'affichent en anglais dans l'interface anglaise.
- **Problème** : imports morts accumulés, aucun linter, avertissement `PytestUnknownMarkWarning`, messages de `core/atelier/io.py` toujours en français.
- **Solution** : `ruff check --select F401 --fix` sur `core/` et `ui/` après contrôle des réimports ; `pytest_configure` dans `tests/conftest.py` ; `tr()` dans `core/atelier/io.py` + 3 entrées dans `core/locales/en_atelier.py`. `core/formats/exp.py` est laissé tel quel : `Design.error` est traduit à l'affichage (`tr(design.error)`).
- **Source** : audit du 2026-12-18, lot 2 ; `requirements-dev.txt`, `tests/conftest.py`, `core/spools.py`, `core/atelier/io.py`, `core/locales/en_atelier.py`.

### 2026-12-18 12:43 · Correction · Écritures sûres : restauration, export Atelier, cache Explorer
- **Composant** : App
- **Changement** :
  - Restauration d'une bibliothèque en mode « remplacer » : le journal SQLite (`-wal`/`-shm`) de l'ancienne base n'est supprimé qu'après le remplacement réussi ; un fichier d'étape partiel est effacé.
  - Export de l'Atelier : le motif est entièrement encodé en mémoire, puis écrit dans un `.part` remplacé d'un coup.
  - Explorer : la vérification des sites « navigateur » ne peut plus échouer quand un autre thread ajoute un site ; le cache des pages est écrit de façon atomique.
- **Problème** : une copie échouée (disque plein) faisait perdre à l'ancienne base ses dernières écritures ; une erreur d'encodage à l'export écrasait le fichier existant par un fichier tronqué ; une recherche pouvait afficher « source indisponible » (`RuntimeError: Set changed size`) ou lire une page de cache à moitié écrite.
- **Solution** : `_restore_library` (ordre copie → remplacement → suppression du WAL) ; `atelier.io.export` (octets d'abord, `os.replace`, droits usuels) ; `_host_in` itère sur une copie ; `_get_page` passe par `_write_atomic`.
- **Source** : `core/backup.py`, `core/atelier/io.py`, `core/explore.py` ; tests `test_restore_replace_copy_failure_keeps_wal`, `test_export_failure_keeps_existing_file` ; audit du 2026-12-18 (lot 1 : B1, B2, B3, B6).

### 2026-12-18 · Correction · Explorer : une image dans la vignette dès qu'une image existe
- **Composant** : App
- **Changement** :
  - Une image affichée dans l'onglet Details est aussi posée dans la vignette de la grille, si celle-ci n'en avait pas.
  - Si la vignette ne se charge pas (délai dépassé, format illisible), les autres images connues du résultat (galerie de la fiche) sont essayées l'une après l'autre.
  - Les cartes repèrent l'image de taille vignette du `srcset`, au lieu du `src` géant. Sur embroidize : 20 à 40 Ko au lieu de 0,4 à 1 Mo.
- **Problème** : avec « dog » sur embroidize, la fiche montrait l'image mais pas la vignette. La page sert ses images par le redimensionneur Next.js en 3840 px (jusqu'à 1 Mo, générées à la demande), au-delà des 5 s de délai, et aucun autre essai n'était fait.
- **Solution** :
  - `_attr_img` préfère le `srcset` à `src` ;
  - les images ont leur propre délai (`IMAGE_TIMEOUT` = 15 s) ;
  - la file des vignettes essaie `thumb_url` puis `images` ;
  - le signal `image_ready` de la fiche alimente `ExploreSearch.set_thumb`.
- **Source** : `core/explore_extract.py`, `core/explore.py`, `ui/explore_search.py`, `ui/widgets/explore_props.py`, `ui/widgets/properties.py`, `ui/main_window.py`, `tests/test_explore_stream.py`, `tests/test_explore_chain.py`

## 0.9.0 — 2026-12-17

### 2026-12-17 23:40 · Correction · Publication : le changement de version ne plante plus sur un long CHANGELOG
- **Composant** : Doc
- **Changement** : `packaging/bump_version.sh` passe la version sans échouer, même quand la section « Non publié » est longue.
- **Problème** : l'aperçu des notes (`| head -20`) coupait le tube. Avec `set -o pipefail`, le script sortait avec le code 141, et `publish_release.sh` s'arrêtait sur « changement de version impossible ».
- **Solution** : `awk 'NR<=20'` lit toute l'entrée au lieu de fermer le tube.
- **Source** : `packaging/bump_version.sh`

### 2026-12-17 22:59 · Correction · Recherches sauvegardées : croix toujours visible, survol conservé, fond rouge
- **Composant** : App
- **Changement** : la croix est affichée en permanence sur chaque recherche du bloc « Recherches ». La ligne reste en survol quand la souris passe sur la croix, qui prend alors un fond rouge translucide.
- **Problème** : la croix n'apparaissait qu'au survol, et passer dessus faisait perdre l'état de survol de la ligne, car le survol était suivi cellule par cellule.
- **Solution** : le survol est suivi par ligne (`ActiveBarTree._set_hover`, colonne 0). La croix est peinte par `_SearchTree._draw_count` avec les jetons `danger` et `danger_soft`. Le squelette de chargement de la fiche n'a plus de `QColor(` en dur.
- **Source** : `ui/widgets/active_bar.py`, `ui/widgets/search_history.py`, `ui/widgets/explore_props.py`, `tests/test_search_history.py`

### 2026-12-17 22:55 (approx.) · Mise à jour · Explorer : ligne de titre avec trois contrôles à droite
- **Composant** : App
- **Changement** : le menu Tous / Gratuit / Payant quitte la barre de recherche. Il devient un sélecteur segmenté sur la ligne du titre « Explorer », suivi du menu « Type d'affichage » et du menu des infos des vignettes, sans chevron et à la même taille.
- **Problème** : les contrôles d'affichage étaient répartis entre la barre de recherche et la ligne du titre.
- **Solution** : `price_seg` (segmenté `viewswitch`) remplace `price_box`. Les deux menus ont le rôle QSS `headpick`, basé sur les jetons. Ils ne sont visibles qu'en Explorer.
- **Source** : `ui/widgets/filter_bar.py`, `ui/main_window.py`, `ui/theme/apply.py`, `tests/test_explore_view.py`, `tests/test_ui_catalogue.py`, `tests/test_search_history.py`

### 2026-12-17 · Correction · Explorer : croix des recherches, image de la fiche, cartes, titres, vitesse des images
- **Composant** : App
- **Changement** :
  - **Recherches sauvegardées** : la croix du bloc « Recherches » supprime vraiment la recherche, son cache et le bookmark. Avant, elle relançait la recherche.
  - **Onglet « Propriétés » renommé « Détails »**.
  - **Fiche** :
    - l'image déjà chargée dans la grille s'affiche tout de suite, puis le reste de la galerie arrive en fond ;
    - « Image indisponible » s'affiche en cas d'échec ;
    - des lignes de chargement animées remplacent « Chargement… » ;
    - nouvelles sections quand la page les donne : Couleurs, Détails techniques, Designs similaires. Un design similaire déjà dans la grille y est sélectionné, sinon il s'ouvre dans le navigateur.
  - **Cartes** : leur hauteur est recalculée quand les fiches ajoutent une ligne (plus de pastilles tronquées). La hauteur du titre vient de la vraie police.
  - **Survol des cartes** : un seul petit bloc d'actions (lien, bookmark, téléchargement direct), avec seulement les actions disponibles. Au repos, seul le repère des résultats bookmarkés est affiché.
  - **Titres** : « résultats » et « dessin » sont retirés, ainsi que les mots-outils orphelins (« de », « for »…). Le premier segment utile est gardé (« Fichier de broderie gratuit - Lapin » → « Lapin »). « Free Standing Lace » est protégé.
  - **Vitesse des images** :
    - les vignettes se chargent 8 à la fois, cartes visibles d'abord ;
    - aucune pause de politesse pour les images, et une connexion gardée par fil ;
    - cache disque de 200 Mo au plus ;
    - les fiches ne partent qu'après les vignettes visibles, sauf pour une carte survolée.
    - Mesure : 24 vignettes de 200 ms passent de 4,95 s à 0,64 s.
  - **Menu de l'historique** :
    - collé sous le champ, du début du texte au bord droit ;
    - lignes « baby (56) » avec une croix ;
    - lien « Tout supprimer » en haut à droite ;
    - déroulé animé ; au survol, seule la couleur change.
  - **Champ de recherche** :
    - pendant une recherche, la croix d'effacement est masquée et le spinner est agrandi (18 px) ;
    - le bookmark est encadré de deux filets, avec un écart égal de chaque côté.
  - **Explorer sans dossier source** : le champ de recherche reste disponible.
- **Problème** : un audit avec de vrais clics a montré que plusieurs demandes ne fonctionnaient pas en conditions réelles. Les tests simulaient le survol et tournaient sans dossier source.
- **Solution** :
  - pas de fusion des colonnes dans l'arbre des recherches ;
  - `ThumbLoader.external` ;
  - `ExploreSheet` progressive ;
  - `_sync_card_height` ;
  - `_get(throttle=False)` pour les images, avec un cache disque ;
  - nouveaux tests à vrais événements souris, sur une fenêtre avec dossier source.
- **Source** :
  - `ui/widgets/search_history.py`, `ui/widgets/history_menu.py`, `ui/widgets/filter_bar.py`, `ui/main_window.py` ;
  - `ui/widgets/explore_props.py`, `ui/widgets/grid.py`, `ui/explore_hover.py`, `ui/explore_search.py`, `ui/thumbs.py` ;
  - `core/explore.py`, `core/explore_detail.py`, `core/explore_lists.py`.

### 2026-12-17 · Mise à jour · Explorer : recherche en flux, toutes les sources dans la grille, historique avec cache
- **Composant** : App
- **Changement** :
  - **Recherche en parallèle** : tous les sites sont interrogés en même temps et chaque site ajoute ses résultats à la suite dès qu'il répond (5 s par site normal ; pas de limite stricte pour un site lu par le navigateur intégré).
  - **Pendant la recherche** :
    - une bannière sous le header (habillage de la bannière de mise à jour, sans croix) montre les dernières vignettes reçues, « k/n sites », le dernier site arrivé avec son « +N », une progression sur toute la largeur et Annuler ;
    - la grille affiche des emplacements vides qui se remplissent sans saut de défilement ;
    - « Explorer (N) » augmente en direct ;
    - « Par source » n'est disponible qu'à la fin.
  - **Toutes les sources dans la grille** : chaîne d'extraction par site, qui s'arrête au premier résultat :
    1. méthode enregistrée ;
    2. API de boutique (Shopify, WooCommerce, WordPress) ;
    3. JSON-LD et données embarquées (Next.js…) ;
    4. structure détectée automatiquement, mémorisée pour la fois suivante ;
    5. page affichée par le navigateur intégré pour les sites en JavaScript, mémorisée elle aussi.
  - **Plus de fausse carte** « Chercher… sur site » ni de pastille « ouvrir dans le navigateur » : un site illisible est seulement signalé dans la bannière.
  - **Anti-robot** : premier niveau curl_cffi (empreinte réseau d'un Safari), puis navigateur intégré, puis fenêtre de vérification validée par l'utilisateur.
  - **Historique** :
    - toute recherche Explorer garde ses résultats en cache ;
    - un chevron dans le champ vide ouvre l'historique (croix par ligne, « Tout supprimer ») ;
    - cliquer une entrée réaffiche tout de suite les résultats, puis ajoute discrètement les nouveaux ;
    - la durée est réglable (Réglages › Recherche, 7 jours par défaut) et la purge est automatique ;
    - les recherches bookmarkées sont gardées sans limite ; retirer le bookmark renvoie la recherche dans l'historique avec son cache.
  - **Bookmark** : il repasse en contour dès que le texte tapé diffère d'une recherche sauvegardée.
  - **Fiches** : les 12 premières sont préchargées, plus toute carte survolée 250 ms. L'infobulle au survol est supprimée.
  - **Vignettes** : une vignette est rechargée quand la fiche apporte une image ; les images Shopify et les srcset sont demandés en taille moyenne (environ 400 px).
  - **Popin d'ajout de site** :
    - « Page de recherche » : bandeau défilant des images trouvées et pastilles de couverture des champs ;
    - « Page cible » : image et valeurs du premier résultat ;
    - résumé des liens repliable.
  - **Onglet « Sources »** : il liste aussi les sites intégrés (Iconify, Bunnycup…), marqués « intégré ».
  - **Démarrage** : l'app s'ouvre toujours sur Collection › Tous les motifs.
- **Problème** :
  - les sites étaient lus l'un après l'autre et rien ne s'affichait avant la fin ;
  - 12 des 13 sites ajoutés n'avaient pas de méthode d'extraction et ne donnaient aucun résultat ;
  - l'historique n'avait pas de cache.
- **Solution** :
  - `search(on_source=…)` avec un fil par site et l'événement `SourceEvent` ;
  - chaîne `_search_custom` (règles `shopify`, `wp`, `embedded`, drapeau `render`) ;
  - `ui/web_fetch.py` en mode rendu ;
  - `core/explore_saved.py` (`record`, `history`, `purge`, `delete_search_and_cache`) ;
  - `ui/widgets/search_banner.py`, `history_menu.py` et `image_strip.py` ;
  - insertion de lignes sans remise à zéro du modèle (`MotifModel._patch`).
  - Résultat réel : 11 sites sur 13 donnent des résultats. embroiderydesigns et annthegran (pages Angular) ne donnent encore rien.
- **Source** :
  - `core/explore.py`, `core/explore_extract.py`, `core/explore_saved.py` ;
  - `ui/explore_search.py`, `ui/main_window.py`, `ui/widgets/{grid,filter_bar,search_banner,history_menu,image_strip}.py`, `ui/web_fetch.py`, `ui/explore_site_dialog.py`, `ui/widgets/settings/search.py` ;
  - `requirements.txt` (curl_cffi) ;
  - `tests/test_explore_stream.py`, `tests/test_explore_chain.py`, `tests/test_explore_saved.py`.

### 2026-12-17 · Ajout · Explorer : export complet et listes de sources abonnées
- **Composant** : App
- **Changement** :
  - **Exporter… (format v2)** : le fichier contient les sites perso et leurs méthodes, les réglages (champs des vignettes, mode Mélangés / Par source, dossier de téléchargement), les recherches sauvegardées (sans leurs résultats) et les abonnements.
  - **Importer…** : accepte les formats v1 et v2.
  - **Réglages › Exploration › « Listes de sources »** :
    - s'abonner à une ou plusieurs listes JSON par URL (par exemple un fichier « raw » GitHub) ;
    - Mettre à jour, Retirer, activer ou désactiver une liste ;
    - les listes sont rechargées au démarrage, puis toutes les 24 h.
  - **Fusion des sites** : sites intégrés, puis sites perso, puis listes dans leur ordre, sans doublon (adresse de recherche normalisée).
  - **Sites venant d'une liste** : ils sont en lecture seule, mais ton choix coché / décoché est gardé lors des mises à jour.
- **Problème** : l'utilisateur voulait partager et tenir à jour une grande liste de sources sur plusieurs Mac.
- **Solution** :
  - nouveau `core/explore_lists.py` :
    - https et hôte public seulement, redirections contrôlées ;
    - fichier de 2 Mo au plus, ETag ;
    - le dernier contenu valide est gardé en cas d'erreur ;
  - `effective_sites` comme point de lecture unique ;
  - clés `explore_lists` et `explore_list_overrides` ;
  - minuteur dans `ui/context.py`.
- **Source** : `core/explore_lists.py`, `core/explore.py`, `core/settings.py`, `ui/context.py`, `ui/widgets/settings/search.py`, `docs/exploration-architecture.md` (§6, §8), `tests/test_explore_lists.py`.

### 2026-12-17 · Ajout · Explorer : navigateur intégré contre les anti-robots
- **Composant** : App
- **Changement** :
  - Quand un site bloque la lecture (Cloudflare, WAF), la page est relue par un navigateur intégré (moteur Chromium de Qt), sans fenêtre.
  - Si une vérification interactive reste affichée plus de 8 s, une petite fenêtre s'ouvre pour la valider. Elle se ferme seule ensuite.
  - La validation est mémorisée d'un lancement à l'autre (profil persistant). Le site est marqué « via navigateur » et lu directement par ce chemin.
  - Le test d'ajout indique « Site protégé : lecture via le navigateur intégré ».
- **Problème** : les en-têtes Safari ne suffisaient pas, car l'empreinte TLS et JavaScript des requêtes était détectée.
- **Solution** :
  - Hook `explore.browser_fetch` branché par `ui/web_fetch.py` (thread GUI, une page à la fois, https et hôtes publics seulement).
  - Pause d'1 s entre deux requêtes vers un site perso.
  - Préchargement des fiches limité à 12 par le navigateur.
  - Aucune résolution automatique de captcha.
- **Source** :
  - `core/explore.py`, `core/explore_extract.py`, `core/explore_detail.py` ;
  - `ui/web_fetch.py`, `ui/explore_site_dialog.py`, `ui/explore_search.py`, `main.py` ;
  - `tests/test_explore_browser.py`.

### 2026-12-17 · Mise à jour · Explorer : recherches en cache, fiche Propriété, titres lisibles, sites ajoutés
- **Composant** : App
- **Changement** :
  - **Recherches enregistrées** : leurs résultats sont gardés en cache et réaffichés tout de suite au clic. Rafraîchir n'ajoute que les nouveaux résultats (toast « N nouveaux résultats »). La croix du bloc « Recherches » ou un second clic sur le bookmark supprime la recherche et son cache.
  - **Header** :
    - « Explorer (N) » affiche le nombre de résultats ;
    - « N sélectionné(s) » est retiré ;
    - le menu Champs est entre le titre et Mélangés / Par source ;
    - les listes déroulantes prennent la largeur de leur contenu ;
    - un chevron s'affiche à côté de la loupe du champ.
  - **Vignettes** : le titre tient sur 2 lignes et le titre complet s'affiche au survol. Les fiches de tous les résultats sont préchargées en tâche de fond.
  - **Titres** : nettoyage renforcé (premier segment utile ; codes produit, tailles de cadre, prix et emojis retirés ; casse de titre si tout est en capitales ; 60 caractères au plus).
  - **Fiche Propriété** : titre, image ou carrousel, source et formats, description, prix ou « Gratuit », tags.
  - **Images** : quand la carte n'en a pas, elles sont cherchées plus loin (lazy-load, srcset, noscript, background, JSON-LD, og:image, twitter:image). Les vignettes servies par un CDN public s'affichent.
  - **Ajout de site** :
    - « Tester » montre aussi ce que donne la page du premier résultat (titre, image, prix, formats, dimensions, descriptif, catégorie) ;
    - un onglet « Sites ajoutés » permet de modifier ou retirer les sites ;
    - un champ filtre la liste par nom ou URL (aussi dans Réglages › Exploration).
- **Problème** : retour de validation visuelle. Les titres étaient illisibles, il fallait relancer les recherches enregistrées, la fiche était mal organisée et les sites existants n'étaient pas modifiables depuis la popin.
- **Solution** : nouveau `core/explore_saved.py` (cache par requête normalisée), `ExploreSearch.open_saved` / `refresh`, signal `SearchHistoryPanel.removed`, `explore_detail.first_result_report`, `ExploreSites.set_filter`, `thumbnail(any_public=True)` (https, jamais d'adresse privée).
- **Source** : `ui/explore_search.py`, `ui/main_window.py`, `ui/widgets/{filter_bar,grid,explore_props,search_history,quick_add}.py`, `ui/widgets/settings/search.py`, `ui/explore_site_dialog.py`, `core/explore*.py`.

### 2026-12-17 · Mise à jour · Lanceurs renommés et unblock.command dans l'image disque
- **Composant** : App
- **Changement** :
  - Lanceurs de la racine : `_Run_`, `_Build_`, `_AppleSign_` (anciennement run_, build_, signature_Apple_) ; `config_DeveloperID_BroderieCatalogue.command` inchangé.
  - `publish_BroderieCatalogue.command` est remplacé par `_PushGit_BroderieCatalogue.command` : `git add -A`, refus des fichiers sensibles, commit dont le message vient de « ## [Non publié] » du CHANGELOG, push, puis proposition de lancer `packaging/publish_release.sh`.
  - L'image disque contient `unblock.command` (ex-`signature_Apple_BroderieCatalogue.command`) : `sudo xattr -cr`, `sudo chmod` sur l'app, signature locale (sauf Developer ID), puis question facultative pour désactiver Gatekeeper (`spctl --master-disable`, déconseillé). Les textes Lisez-moi et .nfo le citent.
  - Documentation : ajout de `handover_BroderieCatalogue.md` (suivi par git) et de la consigne de reprise dans CLAUDE.md.
- **Problème** : noms de lanceurs hétérogènes ; l'ancien script de l'image disque ne corrigeait pas les droits et n'aidait pas quand macOS bloquait l'app.
- **Solution** : convention `_Nom_`, sudo avec repli sans sudo, variables d'essai `BC_SUDO` (vide par défaut si `BC_XATTR` est défini) et `BC_ASK_GATEKEEPER=0` ; la question Gatekeeper n'est posée que sur un terminal interactif.
- **Source** : _Run_/_Build_/_AppleSign_/_PushGit_BroderieCatalogue.command, packaging/preparer.command, packaging/build_app.sh, packaging/publish_release.sh, packaging/setup_notarization.sh, config_DeveloperID_BroderieCatalogue.command, tests/test_notarize.py, tests/test_regressions_lot2.py, README.md, docs/INSTALLATION.md, handover_BroderieCatalogue.md, CLAUDE.md

### 2026-12-17 · Mise à jour · Explorer : barre d'outils réorganisée, bookmark de recherche, vignettes ajustées, anti-robot
- **Composant** : App
- **Changement** :
  - **Bookmark de recherche** : il est dans le champ, après le filet de la loupe.
    - Un clic l'enregistre dans « Recherches » (vol animé) et l'icône devient pleine et jaune.
    - Un second clic retire la recherche.
  - **Spinner** : il tourne dans le champ pendant la recherche.
  - **Rafraîchir** : à gauche du champ, après le bouton du panneau gauche. En Explorer, il relance la recherche.
  - **Prix** : Tous / Gratuit / Payant passe dans une liste déroulante.
  - **Sites** : en Explorer, une liste remplace « Tous les types », qui reste en Collection. Elle contient « Ajouter un nouveau site… » (ouvre la popin), « Tous (N) », puis chaque site avec son nombre de résultats.
  - **Ajout de site** : le bouton est à droite du zoom, avec une icône globe « + » à la place de l'engrenage.
  - **Mélangés / Par source** : à droite du titre « Explorer ».
  - **Vignettes** : hauteur ajustée au contenu réel.
  - **Vue par source** : les en-têtes de groupe sont courts, l'écart entre deux sites est réduit.
  - **Titres** : les mots parasites sont retirés (Free, Search, Recherche, File, Design, Embroidery, extensions…).
  - **Champs** : le menu ajoute Prix et Site. Les fiches des 24 premiers résultats sont lues en tâche de fond (cache 24 h) pour remplir formats, dimensions et descriptif.
  - **Anti-robot** : les requêtes envoient les en-têtes d'un navigateur Safari, et « Tester » visite d'abord l'accueil du site (cookies, Referer). Un site encore protégé est enregistré en mode « ouvrir dans le navigateur », avec un message clair. En recherche, il donne un lien navigateur au lieu d'une erreur.
- **Problème** : retour de validation visuelle.
  - Le header et la barre étaient trop chargés.
  - Le menu Champs paraissait inactif, faute de données.
  - Les titres étaient pollués et les groupes trop espacés.
  - Le test échouait sur les sites protégés (User-Agent générique).
- **Solution** :
  - Widgets déplacés dans `FilterBar` : `sites_box`, `price_box` en liste déroulante, bookmark et spinner enfants du champ.
  - Tailles non uniformes en Explorer.
  - Fonction `clean_title`.
  - Enrichissement `explore-enrich` par lots de 300 ms.
  - Exception `explore.Blocked`. Pas de résolution de défi JavaScript ni de captcha.
- **Source** :
  - `ui/widgets/filter_bar.py`, `ui/main_window.py`, `ui/explore_search.py`, `ui/widgets/grid.py`, `ui/widgets/search_history.py`, `ui/theme/icons.py` ;
  - `core/explore.py`, `core/explore_extract.py`, `core/explore_detail.py`, `ui/explore_site_dialog.py` ;
  - `docs/exploration-architecture.md`.

### 2026-12-17 16:25 · Ajout · Explorer : sites gratuits/payants, extraction par méthodes, fiches et bookmarks
- **Composant** : App
- **Changement** :
  - **Réglages** : « Recherche » devient « Exploration » : liste des sites (Nom · Gratuit/Payant), Ajouter…, Modifier…, Retirer, Exporter… / Importer… (JSON), durée du cache des fiches, dossier de téléchargement.
  - **Ajout d'un site** : popin ouverte aussi par l'engrenage du header Explorer.
    - Choix Gratuit / Payant obligatoire.
    - « Insérer la variable » remplace le texte sélectionné de l'URL par {q}.
    - « Tester » détecte la structure de la page, l'associe à une méthode d'extraction (existante réutilisée ou nouvelle, par empreinte) et affiche la couverture des champs ainsi que l'état des 8 premiers liens (valide, redirigé, connexion requise, page introuvable, mort, non vérifiable, délai dépassé, refusé).
  - **Résultats** : homogénéisés (image, nom, prix, source, formats, dimensions cm/mm, descriptif).
  - **Vue Explorer** :
    - menu Sites (tous ou certains) ; segment Tous / Gratuit / Payant à la place du cœur ; menu Champs pour les vignettes ;
    - badge prix sur les payants ; badge lien vers la page dans le navigateur par défaut ;
    - carte de survol enrichie ; bookmark à la place du cœur et de l'étoile ;
    - plus de badge « À convertir » ni de format vide sur les vignettes Explorer.
  - **Panneau Propriété** : une vignette sélectionnée affiche sa fiche lue sur la page source (titre, prix, formats, dimensions, auteur, catégorie, description), avec « Mis à jour il y a … », Rafraîchir et « Ouvrir la page ».
  - **Onglet Favoris** : n'affiche que les bookmarks d'exploration (lignes photo + infos) en mode Explorer, et que les favoris de la collection sinon.
  - **Sauvegarde de recherche** : icône bookmark animée vers le bloc Recherches.
  - **Header** : titre « Explorer » aligné avec les boutons.
- **Problème** :
  - Sites perso lus par une seule regex, sans prix, sans type ni vérification des liens.
  - Favoris distants mêlés aux favoris locaux ; résultats Explorer sans fiche.
  - « À convertir » sur des motifs pas encore téléchargés.
  - Sites enregistrés par bibliothèque.
- **Solution** :
  - Couche d'extraction stdlib (html.parser, sans dépendance) : méthode du site → JSON-LD → regex générique → lien navigateur.
  - Règles déclaratives validées (jamais de code importé), empreinte sha1 de la règle pour réutiliser une méthode.
  - Vérification des liens HEAD puis GET plafonné, https et même hôte, anti-robot classé « non vérifiable » et non mort.
  - Fiches en cache JSON par URL normalisée (TTL 24 h réglable, 5 min après une erreur, affichage du cache pendant la mise à jour), lues hors thread UI avec annulation à chaque changement de sélection.
  - Sites, méthodes, bookmarks et dossier de téléchargement rendus globaux (migration unique depuis la bibliothèque ouverte).
  - Après revue QA :
    - redirections validées avant d'être suivies ;
    - hôtes locaux ou privés refusés ;
    - fiche limitée à l'hôte du site ;
    - registre des sites chargé au démarrage ;
    - import plafonné (1 Mo, 200 sites).
  - Limites :
    - un site rendu en JavaScript reste un lien navigateur ;
    - la détection heuristique n'a pas été testée sur de vrais sites ;
    - pas de contrôle DNS.
- **Source** : core/explore.py, explore_extract.py, explore_links.py, explore_detail.py, core/settings.py, ui/explore_site_dialog.py, ui/widgets/settings/search.py, ui/widgets/explore_props.py, properties.py, favorites_panel.py, grid.py, filter_bar.py, ui/explore_*.py, ui/main_window.py, docs/exploration-architecture.md ; plan ~/.claude/plans/je-veux-mettre-en-quirky-pumpkin.md ; demande utilisateur du 2026-12-17

### 2026-12-17 15:25 · Ajout · Atelier : Entrée valide l'action et revient à l'outil Sélection
- **Composant** : App
- **Changement** : dans la vue de l'Atelier, Entrée (ou Retour) valide l'action en cours (forme en cours de tracé, rotation, redimensionnement, glissé de points : une seule entrée d'historique) puis repasse à l'outil Sélection (V) ; sans action en cours, elle ramène simplement à V. Les champs de saisie, listes, boutons et dialogues gardent leur Entrée ; ⌘Entrée (envoi) inchangé.
- **Problème** : il fallait taper V ou cliquer l'outil après chaque action.
- **Solution** : gestion de la touche dans la vue (et non un raccourci global, qui volait l'Entrée du champ de zoom).
- **Source** : ui/atelier/scene.py, page.py, point_editor.py, tests/test_ui_atelier_enter.py ; demande utilisateur du 2026-12-17

### 2026-12-17 15:25 · Refactoring · Atelier : zoom et rendu fluides sur écran Retina
- **Composant** : App
- **Changement** : mesures à densité 2 (Retina), Jardin tonal : cran de zoom à la molette ~3 s → ~8 ms (rendu net une seule fois, 150 ms après le dernier cran, ~200 à 360 ms) ; Ajuster 2,3 s → ~0,2 s ; zoom en mode Fil 5 à 9 s par cran → ~8 ms puis ~1,1 s au repos ; passage en mode Fil 3,9 s → 0,6 s ; métriques après une action 52 ms → ~0 ms (8,6 ms à froid) ; mise à jour après un déplacement 65-75 ms → 12 ms. Le journal `ATELIER_PERF=1` indique pour chaque redessin l'objet, la taille en pixels, la densité, l'échelle, le mode d'affichage et la raison (`miss=`).
- **Problème** : journal de l'utilisateur sur Retina : toute la scène redessinée à chaque cran de zoom, jusqu'à 6,5 s pour un seul objet ; tracés d'un seul tenant avec lissage très lents à densité 2 ; ombre du mode Fil = 90 % du coût ; métriques recalculées sur toute la page à chaque action.
- **Solution** : pendant un geste de zoom, la vue montre une image mise à l'échelle et ne redessine qu'au repos (le zoom par menu, champ ou Ajuster reste immédiat) ; tracés découpés en blocs de 20 segments ; ombre du mode Fil sans lissage ; métriques additionnées à partir d'une contribution mémorisée par objet (résultat identique, test d'équivalence) ; densité de fil par `bincount` direct. Limites : image un peu floue pendant 150 ms après un cran ; non vérifié au trackpad sur la machine de l'utilisateur.
- **Source** : ui/atelier/scene.py, items.py, perf.py, page.py, core/atelier/document.py, tests/test_atelier_document.py ; journal `ATELIER_PERF=1` de l'utilisateur ; mesures `QT_SCALE_FACTOR=2` sur copies de motifs réels

### 2026-12-17 14:56 · Correction · Atelier : erreur au clic sur un bouton d'outil groupé
- **Composant** : App
- **Changement** : cliquer sur un bouton d'outil de l'Atelier qui ouvre un menu d'outils (Formes, etc.) ne déclenche plus d'« Exception non gérée : TypeError » ; le gestionnaire d'erreurs ne plante plus lui-même quand l'écran de démarrage est déjà fermé.
- **Problème** : le bouton d'outil stockait son menu dans un attribut `menu`, qui masquait la méthode Qt `QToolButton.menu()` appelée par l'effet de pression (`micro_fx._button`) ; ensuite `excepthook` appelait `splash.close()` sur un objet détruit.
- **Solution** : attribut renommé `_menu` ; `splash.close()` protégé.
- **Source** : ui/atelier/toolbar.py, main.py, tests/test_ui_atelier_toolbar.py ; journal `ATELIER_PERF=1` fourni par l'utilisateur

### 2026-12-17 14:15 · Refactoring · Atelier : édition fluide sur les gros motifs (mesures sur motifs réels)
- **Composant** : App
- **Changement** : déplacer, annuler, redimensionner, changer de fil et glisser des points ne figent plus l'Atelier sur les motifs de 30 000 à 70 000 points. Mesures (ms, avant → après, Jardin tonal / toucan / ib203) : sélection 1998 → 42 / 17 → 18 / 36 → 27 ; déplacement 1256 → 85 / 323 → 86 / 856 → 79 ; tout déplacer 2641 → 481 / 1433 → 159 / 1358 → 109 ; annuler un déplacement 2181 → 512 / 315 → 208 / 856 → 530 ; redimensionner 2340 → 607 / 358 → 234 / 947 → 639 ; glisser un point (par mouvement) 992 → 20 / 134 → 20 / 471 → 17. Nouvelle instrumentation activable `ATELIER_PERF=1 ./run.sh` (une ligne par action dans `atelier-perf.log` du dossier des journaux : durée totale, étapes les plus coûteuses, nombre d'objets et de points).
- **Problème** : cache d'images Qt limité à 10 Mo (dépassé dès que les calques sont larges : chaque rafraîchissement redessinait tout, ~1 s) ; accumulation de fil calculée point par point sur le thread de l'interface et relancée par un simple déplacement ; glisser de points qui recalculait et redessinait tout l'objet à chaque mouvement ; translation qui reconstruisait le tracé de l'objet ; rafraîchissement synchrone des panneaux après chaque action.
- **Solution** : principes de ZigZag (rien de lourd pendant le geste, cache de ce qui ne change pas, calcul en arrière-plan) : limite du cache d'images portée à 256 Mo ; `thread_pileup` vectorisé (résultat identique), clé de cache sans la translation, densité calculée en arrière-plan avec le recalcul puis transmise à l'objet ; aperçu léger pendant le glisser de points et un seul recalcul au relâchement ; objet placé par sa position (la translation ne redessine plus le tracé) ; panneaux et pied mis à jour juste après l'action. Relecture QA (suite complète 2838 OK) : un rafraîchissement pendant un glissé de points pouvait laisser le tracé et la densité périmés au relâchement ; la liste de points reçoit une nouvelle identité à la validation (test dédié). Restes connus : un résultat de recalcul écrase une modification faite pendant le calcul (antérieur) ; annuler recrée l'objet et le redessine (~80 ms à 500 ms selon la taille) ; blocage à la fin d'un recalcul de points non re-mesuré.
- **Source** : ui/atelier/perf.py (nouveau), core/atelier/document.py, core/atelier/zigzag.py, ui/atelier/page.py, items.py, scene.py, point_editor.py ; tests/test_atelier_pileup.py, tests/test_ui_atelier_perf.py, tests/test_ui_atelier_lot4b.py ; profilage sur copies de motifs réels (fenêtre 1400×900, hors écran, sans Retina) ; étude du code de ZigZag (planificateur, cache par contenu, glisser sans recalcul)

### 2026-12-17 13:46 · Ajout · Atelier : sélecteur d'affichage Formes | Fil | Lignes de points
- **Composant** : App
- **Changement** : un commutateur segmenté dans la barre d'état (et trois entrées exclusives du menu Présentation, Ctrl+Y pour passer de l'un à l'autre) change l'affichage de la scène : Formes (contours source remplis de la couleur du fil, repli sur les points sans source), Fil (rendu réaliste), Lignes de points. Les points d'aiguille deviennent une bascule indépendante. Affichage seul : le motif n'est pas modifié.
- **Problème** : les modes Formes et 3D étaient deux cases séparées et la vue Formes ne dessinait qu'une boîte englobante.
- **Solution** : une seule préférence `atelier_view_mode` (défaut Lignes, reprise de l'ancienne case Formes), `page.set_view_mode` comme point d'entrée unique, contours calculés par `zigzag.display_shapes` avec la même matrice que les points. Commutateur accessible (Tab, flèches gauche/droite, noms accessibles), jamais tronqué.
- **Source** : core/atelier/zigzag.py, core/atelier/document.py, ui/atelier/statusbar.py, page.py, items.py, scene.py, commands.py, menus.py, ui/theme/apply.py, core/locales/en_atelier.py, docs/atelier-interface.md, docs/menu-architecture.md, tests/test_ui_atelier_viewmode.py ; décision utilisateur du 2026-12-17 (affichage seul, comme ZigZag)

### 2026-12-17 · Ajout · Atelier : outil Formes et Pathfinder de base (objets tracés)
- **Composant** : App
- **Changement** :
  - nouveaux outils du rail gauche : Rectangle (M), Ellipse (L), Polygone, Étoile et Ligne (\) ; glisser pour tracer (Option : depuis le centre ; Maj : carré, cercle ou trait à 45° ; ↑ / ↓ : côtés ou branches de 3 à 24 ; Échap annule), un simple clic ouvre la taille exacte ;
  - la forme devient un objet brodé (remplissage sans contour, point droit pour la ligne) dans le fil de l'objet sélectionné, sinon le dernier fil utilisé, en une entrée d'historique ; elle garde ses tracés : type de point, réglages et taille (L × H) se recalculent sans la transformer en fichier de points ;
  - barre flottante Formes (type, côtés, creux de l'étoile, L × H exacts), visible avec un outil de forme ;
  - Objet › Pathfinder : Réunir, Soustraire (le premier cousu moins les suivants), Intersection, Exclure, sur au moins deux objets tracés non tournés ; le résultat remplace les objets à la place du premier.
- **Problème** : l'Atelier ne savait pas créer de forme : seuls les imports d'image, de SVG et le lettrage produisaient des objets ; les entrées Pathfinder étaient grisées.
- **Solution** : nouvelle source `PathSource` (Béziers en mm, comme les sources vectorielles) écrite dans le SVG envoyé à ZigZag (tracés ouverts sans `Z`), enregistrée dans le `.atelier` (`"type": "path"`, anciens fichiers inchangés) ; géométrie dans `core/atelier/shapes.py` ; opérations booléennes de `QPainterPath` dans `core/atelier/pathfinder.py` (contours repris en segments droits). Restent masqués : Diviser, Détourage, Fusion, Recadrer, Contour, Soustraction arrière, Répéter Pathfinder, plume et outils L5b–L5e.
- **Source** : relecture QA (Résoudre ignoré sur un objet verrouillé, garde du Pathfinder aussi dans `page._pathfinder`, forme ajoutée à sa page d'origine même si l'on change de page pendant le calcul, coupe et arrêt du premier objet repris) ; core/atelier/{shapes,pathfinder,zigzag,scale,docfile}.py, core/atelier/digitize/{params,assemble,__init__}.py, ui/atelier/{scene,page,toolbar,commands,menus,sections,problems,shapebar}.py, ui/theme/icons.py, core/locales/en_atelier.py, docs/atelier-{interface,backlog,moteur-vectoriel}.md, tests/test_atelier_pathsource.py, tests/test_ui_atelier_shapes.py

### 2026-12-17 · Mise à jour · Atelier : pied sur une seule ligne, à la manière de ZigZag
- **Composant** : App
- **Changement** :
  - la barre de lecture n'a plus sa propre ligne : couleur précédente / lecture / suivante, frise compacte (fine au repos, pleine au survol et en lecture), compteur « position / total » à chasse fixe et vitesse ouvrent le pied ;
  - puis bascules Formes · Fil · Lignes de points, message (coupé par « … », texte entier en infobulle, ne s'efface plus seul), statistiques « L × H · N couleurs · N coupes · ~durée » (détail et nombre de points en infobulle), « Calcul… », zoom, unité (mm / cm, liée à Document › Affichage) et bouton Problèmes ;
  - zoom en pourcentage : 100 % = taille réelle à l'écran (Ajuster, 25 à 800 %, saisie libre) ;
  - fenêtre étroite : la ligne ne passe jamais à deux lignes ; les statistiques se raccourcissent par la fin, « Calcul… » devient « ⟳ », puis zoom, unité et vitesse se masquent (menus et raccourcis restent) ;
  - Problèmes : « Fil accumulé sur X mm² » et « Hors du cadre », avec la cause et la marche à suivre en infobulle ; un clic sélectionne l'objet ; « Résoudre » quand la correction est sûre (espacement × 1,25 pour une source vectorielle ou un lettrage ; centrer, sinon ajuster au cadre), en une entrée d'historique.
- **Problème** : deux barres empilées sous le canevas, zoom en « x » sans lien avec la taille réelle, pas de couleurs / coupes / durée ni de liste des problèmes ; en fenêtre étroite, le message et les dimensions étaient écrasés.
- **Solution** : widgets de `TimelineBar` (contrôleur conservé) intégrés en tête de `StatusBar` ; masquage par priorité dans `resizeEvent` ; `px_per_mm` d'après `QScreen.physicalSize` (repli 96 ppp) ; `ui/atelier/problems.py`. Écartés (propres à ZigZag) : puce agent / MCP, puce machine Skitch, correction par l'agent.
- **Source** : ui/atelier/statusbar.py, ui/atelier/problems.py, ui/atelier/timeline.py, ui/atelier/page.py, core/locales/en_atelier.py, docs/atelier-interface.md, tests/test_ui_atelier_statusbar.py ; référence simpsoka/zigzag `src/studio/chrome.rs::status_bar`

### 2026-12-17 · Refactoring · Bibliothèque : vignettes, grille et barre latérale plus fluides
- **Composant** : App
- **Changement** : l'enregistrement d'une vignette ne parcourt plus tout le cache disque (48,6 → 2,2 ms par vignette avec 5 000 fichiers en cache) ; la grille ne repeint que la carte dont la vignette arrive ; l'ombre des cartes est dessinée une fois puis réutilisée ; la recherche d'une carte pendant les animations est immédiate ; les comptages de la barre latérale et la mise en surveillance des dossiers ne bloquent plus l'interface. Corrige aussi l'erreur aléatoire « TypeError styleHint » à la fermeture des tests.
- **Problème** : gel ou saccades pendant la génération des vignettes et après un changement de bibliothèque, surtout sur un gros catalogue ou un disque lent.
- **Solution** : total d'octets tenu à jour dans `ThumbStore` (éviction seulement au-delà du plafond, sans `optimize=True`) ; `_loaded` → `_repaint_motif` ; pixmap d'ombre en cache (`hover_fx.paint_shadow`) ; index `{id: ligne}` dans `MotifModel` ; `LibraryList` / `DossiersTree.rebuild` et `WatchService.refresh` via `ctx.runner` (résultats périmés écartés) ; filtre de la popin qui teste le type d'événement d'abord ; surcharge `styleHint` supprimée (le QSS `combobox-popup: 0` suffit). Non retenu : dessin des vignettes en une passe par tracé (rendu différent).
- **Source** : core/preview/store.py, ui/thumbs.py, ui/widgets/{grid,hover_fx,folders_tree}.py, ui/popin.py, ui/watch_service.py, ui/theme/style_proxy.py, ui/main_window.py (`_rebuild_tree`), tests adaptés (theme, services, window, onboarding, spool_sheet, alerts, convert, qa_fixes)

### 2026-12-17 · Refactoring · Atelier : sélection, édition, annulation et affichage beaucoup plus rapides
- **Composant** : App
- **Changement** : mesuré sur 20 objets / 100 000 points (médiane, ms, `tests/bench_atelier.py`) : sélection 414 → 8 ; sélection au rectangle (10 changements) 5 175 → 214 ; déplacement validé 794 → 237 ; annuler 1 957 → 238 ; repeinte complète de la vue 361 → 3. Comportement inchangé (survol, poignées, hors cadre, une entrée d'historique par geste).
- **Problème** : chaque changement de sélection recalculait toute la page (aplatissement, accumulation du fil sans cache, boîtes recopiées) ; chaque modification recréait tous les objets de la vue et copiait tout le document dans l'historique ; aucun cache de peinture.
- **Solution** : cache partagé de `thread_pileup` (`cached_pileup`) et de `block_counts` ; sélection regroupée (30 ms) pendant un glissé ; drapeaux hors cadre et dimensions tirés des boîtes des items, seulement pour les items modifiés ; `rebuild` réutilise les items inchangés ; instantanés d'historique qui partagent les listes de points (copie à l'écriture dans l'éditeur de points et `scale_about`) ; calque des fils en `DeviceCoordinateCache` séparé du calque de sélection ; repeintes limitées aux repères pendant rotation, redimensionnement et mesure ; éditeur de points rafraîchi à 60 Hz.
- **Source** : core/atelier/{document,history,transform}.py, ui/atelier/{items,scene,page,panels,sections,sequence,actions,point_editor}.py, tests/test_ui_atelier_perf.py, tests/test_atelier_history.py, tests/bench_atelier.py

### 2026-12-17 · Correction · Barre latérale étroite : libellés entiers, actions d'en-tête dans « … »
- **Composant** : App
- **Changement** : quand on rétrécit le panneau gauche, les libellés des entrées (Tous les motifs, Bobines, Favoris…) restent lisibles en entier : ils occupent toute la ligne et la pilule du compteur s'efface dès qu'elle les toucherait. Dans les en-têtes de bloc (Tags, Collections), la loupe, « + » et le crayon passent dans le menu « … » quand ils rogneraient le titre, avec le même effet (état coché de la loupe compris), et reviennent dès qu'il y a la place.
- **Problème** : panneau étroit : « T… », « B… », « CO…NS » ; le compteur et les boutons prenaient la place du texte.
- **Solution** : colonne 0 étendue sur toute la ligne (`setFirstColumnSpanned` à l'insertion) et compteur peint seulement s'il ne chevauche pas le libellé (`ActiveBarTree._text_end`) ; `SidebarSection._fold_actions` au redimensionnement, entrées ajoutées en tête de `build_menu`.
- **Source** : ui/widgets/active_bar.py, ui/widgets/sidebar.py, tests/test_sidebar_narrow.py

### 2026-12-17 · Mise à jour · Atelier : panneaux Calques / Séquence et inspecteur ZigZag, toast de sélection
- **Composant** : App
- **Changement** :
  - panneau droit : onglets Calques | Séquence, puis un inspecteur à sections (Point, Transformation, Fils, Pages, Document, Affichage) séparé par un séparateur réglable ;
  - Calques : dernier cousu en haut, renommage au double-clic, œil et cadenas par ligne (Option-clic : tous les autres), ⚠ « Le fil s'accumule sur X mm² », badge de fin Couper après / Arrêt après (vrais champs de l'objet, exportés), pied + − ↑ ↓ avec compteur ;
  - Séquence : arbre de blocs de couleur numérotés, glisser un bloc ou un objet pour réordonner, pastille = fil du bloc, pied « N blocs de couleur · N coupes » ;
  - Point : 13 tuiles (Remplissage à motif, Couching et Manuel grisés « Pas encore disponible »), bandeau d'accumulation du fil à la place de l'alerte en points/mm² ;
  - Transformation : origine à 9 points, bouton Appliquer, menus Cadre (centrer, ajuster, marge 2 mm) et Symétrie ; proportions toujours verrouillées ;
  - Fils : clic sur une ligne = sélectionner ses objets, pastille = changer le fil partout, note de palette de substitution pour les EXP / DST sans palette ;
  - Document : Point min. (0,1 à 1 mm) et Broder sur le remplissage ;
  - bouton » (colonne d'icônes de 40 px avec volet volant), menu ≡ (Tout replier, Tout déplier, Réinitialiser les panneaux) ;
  - toast de sélection pédagogique, avec × et Ne plus afficher ; le raccourci « Tout sélectionner » affiché suit le système ;
  - correction : le volet volant « Fils » s'affichait vide quand la section était repliée.
- **Problème** : le panneau droit avait quatre onglets Outils / Séquence / Fils / Document, une liste Calques sans renommage ni badge, une alerte de densité en points/mm² sans base, et la ligne de sélection ne pouvait pas être fermée.
- **Solution** : structure alignée sur ZigZag (`docs/studio.md`, binaire `zigzag convert --help`) ; `thread_pileup` (12 mm de fil par cellule de 1 mm², cellule déduite, à calibrer) ; `--min-stitch` et `--over-sewn` transmis à ZigZag ; une coupe ou un arrêt non par défaut ramène `convert_page` à la conversion par objet (suppression des chevauchements entre objets perdue). Non implémentés : repères Start/End (objets vectoriels L5), échelle non uniforme, Échap pour désélectionner, menu ≡ Dock gauche / droite / flottant de ZigZag (décision de l'utilisateur).
- **Source** : `ui/atelier/panels.py`, `sequence.py`, `rows.py`, `sections.py`, `hint.py`, `core/atelier/document.py`, `core/atelier/digitize/params.py`, `core/atelier/zigzag.py`, `ui/main_window.py` (`_sync_right_width`), `docs/atelier-interface.md`, `docs/atelier-backlog.md`, plan lit-le-handover-et-stateful-globe.md, décisions du 2026-12-16

### 2026-12-17 · Correction · Double-clic sur la barre de titre macOS : ajuster la fenêtre à l'écran
- **Composant** : App
- **Changement** : un double-clic dans la barre de titre native (zone du titre, hors boutons Fermer / Réduire / Plein écran) ajuste la fenêtre à la zone utile de son écran, comme le double-clic sur le vide de l'en-tête ; un second double-clic restaure la taille et la position d'avant. Agrandissement et retour se font par un mouvement fluide (260 ms, coupé si « Réduire les animations » est actif). Le vrai plein écran (bouton vert) n'est pas touché.
- **Problème** : la barre de titre appartient à macOS, ses clics n'arrivent jamais à Qt ; le double-clic y appliquait l'action système (Zoom ou Réduire selon les Réglages) au lieu de l'ajustement de l'application.
- **Solution** : moniteur d'événements local d'AppKit (pyobjc, déjà une dépendance) qui consomme le double-clic dans la barre de titre de la fenêtre principale et appelle `toggle_fit_screen` ; inactif en plein écran, hors macOS ou sans fenêtre Cocoa ; retiré à la destruction de la fenêtre.
- **Source** : ui/mac_titlebar.py, ui/main_window.py (`showEvent`, `toggle_fit_screen`), ui/anim.py (`geometry`), tests/test_ui_fit_screen.py

### 2026-12-16 · Ajout · Double-clic sur l'en-tête : ajuster la fenêtre à l'écran
- **Composant** : App
- **Changement** : un double-clic dans le vide de l'en-tête (bande du haut de la zone centrale ou de la bibliothèque) ajuste la fenêtre à la zone utile de son écran (sans Dock ni barre des menus) ; un second double-clic restaure la taille et la position d'avant.
- **Problème** : la barre de titre est unifiée avec l'en-tête (`setUnifiedTitleAndToolBarOnMac`) ; double-cliquer dans l'en-tête de l'app ne faisait rien.
- **Solution** : filtre d'événements sur l'en-tête, qui ignore les contrôles (boutons, champs, menus, listes) ; `screen().availableGeometry()` de l'écran de la fenêtre (multi-écran), géométrie précédente mémorisée ; plein écran laissé tel quel.
- **Source** : `ui/main_window.py` (`toggle_fit_screen`, `_header_blank`, `eventFilter`), `tests/test_ui_fit_screen.py`

### 2026-12-16 · Mise à jour · Atelier : motif ouvert en calques colorés, œil, survol et hauteurs des listes
- **Composant** : App
- **Changement** :
  - un motif ouvert (PES, EXP, DST…) donne un calque par bloc de couleur, avec les couleurs du catalogue (celles des vignettes) ou du fichier, ou la couleur par défaut du catalogue ; plus de motif gris ;
  - Séquence : l'œil d'un bloc masque ou ré-affiche tous ses objets ; une ligne masquée est atténuée avec l'œil barré ;
  - survol d'une ligne de Calques ou de Séquence : fond `hover` dans la liste, contour de l'objet (ou des objets du bloc) dans la vue, autres objets atténués ; un clic sur un bloc sélectionne tous ses objets ;
  - Calques : toutes les lignes si elles tiennent, défilement au-delà de 12 ; Fils : liste à la hauteur de son contenu, lignes de deux lignes de texte avec marge régulière.
- **Problème** : le fichier s'ouvrait en un seul objet ; un EXP (format sans couleurs) restait entièrement gris faute de fils dans le motif, et le catalogue n'était pas consulté.
- **Solution** : `io.split_blocks` / `io.library_colors` (mêmes couleurs que `MotifRepo.colors`, repli `palettes.default_rgb` comme `_assign_colors`) ; `HoverWatch` dans `rows.py`, `set_hover` dans la vue ; `CountDelegate.sizeHint`.
- **Source** : core/atelier/io.py, ui/atelier/{page,panels,sequence,rows,items,scene,sections}.py, tests/test_ui_atelier_blocks.py

### 2026-12-16 · Ajout · Atelier : fil le plus proche de la marque par défaut et « Fiche des fils (PDF) »
- **Composant** : App
- **Changement** : la section Fils affiche, sous chaque couleur, le fil le plus proche de la marque par défaut (« Madeira 1147 · Red », ΔE en infobulle). Nouvelle entrée Fichier > Exporter > « Fiche des fils (PDF)… » : aperçu du motif puis tableau (pastille, nom, fil et hexadécimal de la marque, ΔE, points), une ligne par couleur unique dans l'ordre de première couture.
- **Problème** : aucune correspondance avec les références de la marque utilisée ; pas de document à imprimer pour préparer les bobines.
- **Solution** : `nearest_in_brand` et `brand_table` (déplacée de `thread_picker`) dans le core ; `prepare_rows` pur puis `draw_sheet` (noir sur blanc, comme la fiche atelier).
- **Source** : core/nuancier.py, ui/atelier/thread_sheet.py, sections.py, page.py, menus.py, thread_picker.py, tests/test_ui_atelier_thread_sheet.py

### 2026-12-16 · Ajout · Ouvrir un motif dans l'Atelier : dépôt sur la barre latérale, boutons, menu
- **Composant** : App
- **Changement** : un motif glissé sur « Atelier (Beta) » s'ouvre dans l'Atelier (un onglet par motif). « Relais Wi-Fi USB » n'accepte le dépôt que si la clé est détectée. Bouton « Ouvrir dans l'Atelier » (icône d'atelier) dans le panneau des propriétés, après Envoyer, et dans le grand aperçu (qui se ferme). Menu clic droit : l'entrée passe juste après « Grand aperçu », avec son icône. Pendant un glissement, la cible survolée prend l'apparence de la carte Machine (fond doux, filet d'accent) et les entrées incompatibles (bibliothèque, section Tags) sont atténuées à 40 %, restaurées à la fin.
- **Problème** : l'Atelier ne s'atteignait que par le menu ; pendant un glissement, « Relais Wi-Fi USB » restait actif même sans clé.
- **Solution** : survol et cible de dépôt généralisés dans `LibraryList` (`_drop_target`, `_hover_drop`), signal `motifs_dropped_on_atelier`, signaux `open_atelier_requested` des propriétés et de l'aperçu, `set_drop_hover` / `set_dimmed` dans `ActiveBarTree`.
- **Source** : ui/widgets/folders_tree.py, properties.py, preview_dialog.py, ui/main_window.py, core/locales/en_catalogue.py, tests/test_ui_atelier_entry_points.py

### 2026-12-16 · Mise à jour · Atelier : panneau droit retravaillé (marges, Séquence en arbre, tuiles Point, lignes de liste)
- **Composant** : App
- **Changement** :
  - une seule marge horizontale pour tout le panneau (`PANEL_X`) et un espacement vertical régulier (`PANEL_GAP`), constantes de `ui/style.py` ;
  - « Séquence » est un onglet seul : l'inspecteur est masqué et l'arbre prend toute la hauteur ; Calques garde la liste puis l'inspecteur ;
  - la Séquence est un arbre groupé par bloc de couleur (œil, chevron, pastille, « N nom », points ; enfants : œil, vignette, nom, ⚠, points), avec pied + − ↑ ↓ et « N blocs de couleur · N coupes » ;
  - lignes de Calques et de Séquence : œil à gauche, vignette de la forme dans la couleur du fil, nom, ⚠, nombre de points calé à droite ;
  - tuiles Point plus grandes (icône 24 px, libellé 10 pt) et libellés entiers (« Point de croix ») ; la section Pages passe dans l'inspecteur (repliée par défaut).
- **Problème** : marges différentes d'un onglet à l'autre, Séquence sous l'inspecteur et en simple liste, libellés des tuiles tronqués (« Re…ge »).
- **Solution** : délégué de ligne partagé (`ui/atelier/rows.py`), onglet `SequenceTab` (`ui/atelier/sequence.py`) ; `ThreadsSection` ne garde que le mode « par fil » ; QSS des tuiles lue dans `style.TILE_PT`.
- **Source** : ui/atelier/rows.py, ui/atelier/sequence.py, ui/atelier/panels.py, ui/atelier/sections.py, ui/style.py, ui/theme/apply.py, ui/widgets/sidebar.py, core/locales/en_atelier.py, tests/test_ui_atelier_lot6.py, tests/test_ui_atelier_lot3.py

### 2026-12-16 · Ajout · Atelier : poignées de redimensionnement de la sélection
- **Composant** : App
- **Changement** : avec l'outil de sélection (V), la sélection non verrouillée est entourée d'un cadre fin avec huit poignées (4 coins, 4 milieux de côté) à taille d'écran constante. Les coins redimensionnent proportionnellement (Maj : libre), les milieux étirent sur un seul axe ; aperçu en direct, une seule entrée d'historique « Redimensionnement », taille W × H de la barre d'actions mise à jour.
- **Problème** : seule l'échelle uniforme par champ numérique existait ; aucune manipulation directe de la taille.
- **Solution** : `transform.scale_about` recalcule les points autour de l'ancre opposée (échelle non uniforme possible) ; les objets deviennent des fichiers de points (source vectorielle abandonnée). Poignées peintes dans `drawForeground`, geste sur le modèle de la rotation.
- **Source** : core/atelier/transform.py, ui/atelier/scene.py, ui/atelier/page.py, core/locales/en_atelier.py, tests/test_atelier_transform.py, tests/test_ui_atelier_lot6.py

### 2026-12-16 · Mise à jour · Atelier : refonte complète des menus et moteur d'activation MenuState
- **Composant** : App
- **Changement** : l'Atelier a son propre jeu de menus (Atelier, Fichier, Édition, Objet, Texte, Présentation, Fenêtre, Aide), affiché dans une barre de menus intégrée à la page (à la place des boutons texte Nouveau… Miroir V) et dans la barre globale ; les menus du catalogue sont masqués en mode Atelier, avec leurs raccourcis (⌘O, ⌘F, ⌘D, ⌘C…). Entrées nouvelles actives : Fermer, Exporter par format, Tout sélectionner / désélectionner, Sélectionner le même type de point, Supprimer, Verrouiller / Tout déverrouiller, Masquer / Tout afficher, Ordre de broderie, Grouper les couleurs, Grille, Points sautés, Unités (mm, cm), plein écran, navigation entre modèles et panneaux, Signaler un problème. Le reste de l'arbre est annoncé par des entrées visibles mais désactivées (stubs). « Vue 3D » devient « Fil réaliste » ; « Annuler l'action » / « Rétablir l'action » deviennent « Annuler » / « Rétablir ».
- **Problème** : l'activation des entrées dépendait de lambdas dispersées, sans suivre le presse-papiers ni l'historique ; les raccourcis du catalogue restaient actifs dans l'Atelier ; l'arbre ne couvrait qu'une petite partie des menus prévus.
- **Solution** : `menu_state(page)` calcule les prédicats (`hasSelection`, `canUndo`, `hasClipboard`…), chaque `Command` nomme le sien (`when`) et `Commands.sync()` applique l'activation et recale les coches sans signal (aussi après `copy()`, `push_history()` et à l'ouverture d'un menu). Arbre déclaratif unique dans `ui/atelier/menus.py`, rempli dans n'importe quelle `QMenuBar`. Nouvelles méthodes de `AtelierPage` : `select_all`, `select_none`, `select_same_kind`, `lock_selection`, `unlock_all`, `hide_selection`, `show_all` ; `export_current(fmt=…)`.
- **Source** : ui/atelier/commands.py, ui/atelier/menus.py, ui/atelier/actions.py, ui/atelier/page.py, ui/main_window.py, core/locales/en_atelier.py, tests/test_ui_atelier_commands.py, docs/menu-architecture.md (§ 11)

### 2026-12-16 · Mise à jour · Atelier : menus réorganisés d'après ZigZag, raccourcis ZigZag
- **Composant** : App
- **Changement** :
  - Édition ne garde que Annuler, Rétablir, Copier, Coller, Dupliquer ; Centrer, symétries et rotations sont seulement dans Objet ;
  - Objet : Type de point, puis Outil Rotation, Rotation…, Symétrie horizontale / verticale, Rotation de 90° à gauche / droite, Centrer dans le cadre ;
  - Texte : « Lettrage… » devient « Ajouter du texte… » ;
  - Présentation : bascules dans l'ordre ZigZag, plus Lire la broderie, Arrêt précédent, Arrêt suivant ;
  - raccourcis ZigZag, dans l'Atelier seulement : ⌘N, ⌘Y (Lignes de points), F, S, R, C (types de point), `,` et `.` (arrêts) ;
  - `docs/menu-architecture.md` : spec complète des menus ZigZag (libellés, raccourcis, activation, état chez nous, conflits).
- **Problème** : Centrer, symétries et rotation étaient en double (Édition et Objet), Texte n'avait qu'une entrée, et les menus ne suivaient ni l'ordre ni les raccourcis de ZigZag.
- **Solution** : une seule place par commande (registre `ui/atelier/commands.py`), raccourcis non posés quand ils existent déjà dans la fenêtre (⌘O, ⌘D…, voir « Conflits de raccourcis » de la spec) ; menu « Rotation » à sous-menu supprimé au profit d'entrées à plat.
- **Source** : ui/atelier/commands.py, ui/main_window.py, core/locales/en_atelier.py, docs/menu-architecture.md, docs/atelier-interface.md, docs/atelier-backlog.md, tests/test_ui_atelier_commands.py, tests/test_ui_atelier_lot5.py

### 2026-12-16 · Correction · Atelier : fermer un onglet ne fait plus grimper la numérotation
- **Composant** : App
- **Changement** : Un nouveau modèle prend le plus petit numéro « Sans titre N » libre parmi les onglets ouverts.
- **Problème** : fermer le dernier onglet le remplaçait par « Sans titre 3 », « 4 »… : le compteur ne redescendait jamais, comme si les onglets s'accumulaient.
- **Solution** : numéro calculé à partir des titres des modèles ouverts au lieu d'un compteur croissant (`AtelierPage.new_model`).
- **Source** : ui/atelier/page.py, tests/test_ui_atelier_lot7.py

### 2026-12-16 · Ajout · Documentation de l'interface de l'Atelier et étude du moteur vectoriel
- **Composant** : Doc
- **Changement** :
  - `docs/atelier-interface.md` : barre gauche, table des outils (raccourci, curseur, instruction, disponibilité), tooltips, barre d'état, barre contextuelle, sélecteur de fil, panneaux, menus, points non confirmés ;
  - `docs/atelier-moteur-vectoriel.md` : choix d'un framework pour les outils de tracé ;
  - backlog L1 à L4 mis à jour ;
  - lanceur `signature_Apple_BroderieCatalogue.command`, qui appelle `config_DeveloperID_BroderieCatalogue.command`.
- **Problème** : l'interface ZigZag de l'Atelier n'était décrite nulle part, et il fallait chiffrer le moteur vectoriel (L5) avant de le développer.
- **Solution** : retenu, un SVG comme modèle d'objet, brodé par le binaire ZigZag, avec `QPainterPath` pour la géométrie et les algorithmes ZigZag réécrits d'après le code (Apache-2.0) ; écartés, PyO3 et Ink/Stitch (GPLv3).
- **Source** : docs/atelier-interface.md, docs/atelier-moteur-vectoriel.md, docs/atelier-backlog.md, docs/zigzag-guide-outils.md, signature_Apple_BroderieCatalogue.command

### 2026-12-16 · Ajout · Atelier : recalcul en arrière-plan et broderie de la page en un seul appel
- **Composant** : App
- **Changement** : Changer un réglage du modèle (tissu, chevauchements, liaison), le type ou les réglages de point, ou l'échelle (objet ou groupe) ne fige plus l'interface : le recalcul tourne en arrière-plan, « Calcul… » s'affiche dans la barre d'état et le résultat s'applique en une seule entrée d'historique. À l'export, une page dont tous les objets visibles sont vectoriels ou en lettrage, sans rotation ni miroir, est brodée en un seul appel ZigZag : les chevauchements sont supprimés et les sauts reliés entre objets.
- **Problème** : Le recalcul (un appel ZigZag par objet) bloquait l'interface ; l'export brodait chaque objet séparément, donc sans gestion des chevauchements entre objets.
- **Solution** : `page.recompute` calcule sur des copies (`ctx.runner`, clé « atelier-restitch », résultat périmé ignoré, objet supprimé ignoré, erreur = document intact ; les fils modifiés pendant le calcul sont conservés ; la pipette applique fil et réglages dans la même entrée) ; un seul calcul à la fois (le suivant est refusé avec « Calcul en cours… »), résultat abandonné signalé par un message, objets vides ignorés par `convert_page`, info-bulle à délai relancée quand le texte ou la zone change) ; sans runner, exécution synchrone. `zigzag.convert_page` écrit un SVG à plusieurs formes (ordre de couture, réglages de remplissage dans l'id de chaque objet) ; `flatten(page, opts=)` l'utilise à l'export, sinon appel par objet (page mixte, rotation, miroir, casquette, binaire absent ou en erreur).
- **Source** : ui/atelier/page.py, ui/atelier/sections.py, core/atelier/zigzag.py, core/atelier/document.py, core/atelier/io.py, ui/atelier/export.py, tests/test_ui_atelier_lot9.py

### 2026-12-16 11:35 · Mise à jour · Atelier : rail d'outils pleine hauteur et bandeau d'aide temporaire
- **Composant** : App
- **Changement** : La barre d'outils de l'Atelier monte sur toute la hauteur de la colonne centrale et porte en haut le bouton de repli du panneau gauche, à la même place que dans la barre du haut. Une marge sépare ce bouton des outils, dont le premier s'aligne sur le haut de la zone de travail (règle du haut), même quand une bannière apparaît. Icônes plus grandes (boutons 40 px, icônes 24 px), marges de 8 px à gauche et à droite, centrées sur le même axe que le bouton de repli ; liseret à droite du rail, de la couleur de celui du panneau gauche. Les onglets des modèles se placent à côté, avec des marges de 12 px. Le bandeau d'aide en bas du canevas s'efface après 4 s et revient quand la consigne change (outil, sélection, touche).
- **Problème** : barre étroite sous les onglets, bouton de repli à l'écart, bandeau d'aide affiché en permanence.
- **Solution** : rail `atelier_rail` dans la fenêtre (`center_host` en `[rail | colonne]`, QSS `#AtelierRail` avec `border-right` en `t.border`), qui reprend la barre de la page et un bouton `framed()` relié à `act_left` ; `filter_bar.left_btn` masqué dans le contexte « atelier » ; minuterie `HINT_MS` dans `HintBanner` ; espace `rail_gap` recalculé par `MainWindow._align_rail` au redimensionnement de la page.
- **Source** : ui/main_window.py, ui/widgets/filter_bar.py, ui/theme/apply.py, ui/atelier/{toolbar,page,hint}.py, tests/test_ui_shell.py, tests/test_ui_atelier_lot7.py, tests/test_ui_atelier_toolbar.py

### 2026-12-16 · Ajout · Atelier : pipette, pivot au clic et copie Alt, mesure aimantée, échelle de groupe
- **Composant** : App
- **Changement** : Rotation : un clic sans glisser place le pivot (badge « Pivot », remis à zéro au changement de sélection ou d'outil), Option au relâchement garde l'original et ajoute une copie pivotée. Pipette (E, groupe avec Mesure) : la sélection reçoit le fil, le type de point et les réglages de l'objet cliqué ; Maj : fil seul ; Option : sens inverse ; sans sélection, le bandeau l'explique. Mesure : ligne bleue à poignées rondes, encadré `D · L · H · angle`, aimantation à 6 px sur les coins et centres des boîtes (badge rose « point d'ancrage » ou « alignement » avec repère), étiquette `nom · type` de l'objet survolé, Maj : pas de 45°. Transformation : Largeur et Hauteur actives en multi-sélection.
- **Problème** : pivot toujours au centre de la sélection, pas de copie pivotée, pipette absente, mesure sans aimantation ni L/H, échelle impossible pour un groupe.
- **Solution** : une seule entrée d'historique par geste (fenêtres `page.edit` imbriquées) ; la pipette réutilise `change_color` et `PointsSection._apply` ; la copie Alt passe par `_add_clones` ; l'échelle de groupe applique `scale.apply_scale` à chaque objet autour du centre de l'union, tout ou rien (±20 % pour un fichier de points, nouvelle `scale.limits`) ; bleu et rose pris dans `tokens.LIBRARY_COLORS`.
- **Source** : ui/atelier/{scene,page,panels,toolbar,cursors,hint}.py, core/atelier/scale.py, ui/theme/icons.py, core/locales/en_atelier.py, docs/atelier-zigzag-parite.md, tests/test_ui_atelier_lot8.py

### 2026-12-16 · Ajout · Atelier : instructions par outil, barre d'état, barre des tâches contextuelle
- **Composant** : App
- **Changement** : bandeau d'instructions en bas du canevas (consigne de l'outil actif + explication de la sélection, effacé en fondu pendant un glisser, Option / Maj mis en gras) ; barre d'état propre à la page (points, zoom `1x ▼` éditable qui remplace le curseur vertical, bascules Formes / Fil / Lignes de points, message d'historique 4 s, dimensions L × H, indicateur de calcul `set_busy`) ; barre de tâches flottante sous la sélection (poignée, type de point, fil, Sélection directe, Rotation, Dupliquer, menu `•••` : masquer, épingler, réinitialiser) ; entrées cochables du menu Présentation ; le compteur de la fenêtre n'affiche plus l'Atelier.
- **Problème** : consignes d'outils invisibles, zoom par curseur seul, réglages d'affichage cachés dans l'onglet Document, aucune aide contextuelle près de la sélection.
- **Solution** : barres flottantes enfants du viewport (rôle `toast`, fondu `ui.anim`, infobulles à 2 s) ; les bascules passent par les `QAction` de `page.cmd` (Fil = Vue 3D, Lignes de points = aiguilles, Formes = boîte de chaque objet) ; états persistés dans `ctx.settings`.
- **Source** : ui/atelier/{hint,statusbar,taskbar,page,scene,items,commands}.py, ui/main_window.py, core/locales/en_atelier.py, tests/test_ui_atelier_lot7.py

### 2026-12-16 · Ajout · Atelier : sélecteur de fil (nuanciers, Brother, autres marques, couleur personnalisée)
- **Composant** : App
- **Changement** : la pastille de fil de la barre gauche et le clic sur un fil de la section Fils ouvrent un popover : en-tête (pastille, nom, hex, ×), nuancier au choix (marques installées et « Brother » lu depuis pyembroidery, par défaut), recherche par nom ou référence, grille ou liste, tri par nom ou référence, section « Dans d'autres fils » (fil le plus proche de chaque autre marque) et section « Couleur personnalisée » (pavé, teinte, hex). Il reste ouvert pour les essais ; la dernière couleur est appliquée à la fermeture (Échap ou ×). Le nom du fil choisi s'affiche dans la pastille et la liste des fils.
- **Problème** : seul un sélecteur de couleur système, sans nom ni référence de fil.
- **Solution** : `panels.choose_color` ouvre le popover en attente de fermeture (point d'injection des tests conservé) ; données Brother mises en cache au premier appel, aucun fichier ajouté.
- **Source** : ui/atelier/{thread_picker,panels,sections,page}.py, tests/test_ui_atelier_thread_picker.py

### 2026-12-16 · Ajout · Atelier : outils groupés, tooltips à 2 s, curseurs par outil, pastille de fil
- **Composant** : App
- **Changement** : la barre gauche de l'Atelier lit une table unique des outils ZigZag (groupe, raccourci, consigne `hint_for`, badge de curseur) ; seuls les outils implémentés sont affichés (Sélection, Sélection directe, Main, Rotation ⇧R, Mesure, Texte, Zoom). Un groupe de plusieurs outils a un triangle ; appui maintenu 300 ms ou clic droit : menu des outils, le choix devient la face du bouton. Infobulles de la barre à 2 s (propriété `tooltip_delay_ms`), annulées au départ du pointeur, au clic et à l'ouverture d'un menu. Curseurs composés (icône + badge, `ui/atelier/cursors.py`) recalculés avec Option et Espace. Pastille de fil en bas de la barre (couleur, « aucun », ou mélangés) ; son clic ouvre le sélecteur de couleur existant en attendant le sélecteur de fil. « Ajuster à la vue » devient « Ajuster à la fenêtre ».
- **Problème** : barre à plat sans groupes, infobulle au délai système, curseurs génériques, aucune indication du fil de la sélection.
- **Solution** : table `Spec` dans toolbar.py, `GroupButton` et `ThreadChip` peints avec les jetons, délai porté par le filtre d'infobulles pour les widgets qui posent la propriété (les autres sont inchangés). Rotation : raccourci ⇧R seul (R retiré). Pipette `available=False` jusqu'au lot E.
- **Source** : ui/atelier/{toolbar,cursors,scene,page}.py, ui/widgets/tooltip.py, core/locales/en_atelier.py, tests/test_ui_atelier_toolbar.py

### 2026-12-16 · Ajout · Atelier : registre de commandes, menus Objet et Texte
- **Composant** : App
- **Changement** : table unique des commandes de l'Atelier (`ui/atelier/commands.py`) dont les `QAction`, possédées par la page, servent à la barre d'actions et aux menus. Quand l'Atelier est affiché : Fichier (Nouveau, Ouvrir…, Enregistrer dans la bibliothèque…, Enregistrer, Enregistrer sous…, Importer…, Exporter…), Édition (Annuler, Rétablir, Copier, Coller, Dupliquer, Centrer, Miroirs, Rotation) et Présentation (Vue 3D, synchronisée avec le bouton 3D) changent de contenu ; menus **Objet** (Type de point, Centrer, Rotation) et **Texte** (Lettrage…) apparaissent. Hors Atelier, les menus sont inchangés.
- **Problème** : menus identiques sur toutes les pages, activation des boutons recalculée à la main, raccourcis de la page codés en `QShortcut`.
- **Solution** : activation décrite une fois par commande ; type de point appliqué par le chemin de la section Points (une seule entrée d'historique). Raccourcis Enregistrer, Enregistrer sous, Annuler, Rétablir et Coller portés par les actions de la page ; ceux des outils restent des `QShortcut` gardés par `_tool_key` (pas de déclenchement dans un champ de saisie). Non ajoutés à `core/shortcuts.py` (ids et réglages de la fenêtre) pour éviter les conflits avec Ctrl+D et Ctrl+C. Le bouton « Bibliothèque » enregistre dans la bibliothèque : conservé sous « Enregistrer dans la bibliothèque… » (aucune ouverture depuis la bibliothèque n'existe). Entrées Barre contextuelle / Formes / Fil / Lignes de points non ajoutées (affichage inexistant : lot D).
- **Source** : ui/atelier/commands.py (nouveau), ui/atelier/{page,actions}.py, ui/main_window.py, core/locales/en_atelier.py, tests/test_ui_atelier_commands.py

### 2026-12-16 · Mise à jour · Atelier : onglet Document, valeurs par défaut, alerte de densité ; menus en icône seule
- **Composant** : App
- **Changement** : le panneau droit de l'Atelier a les onglets Outils / Séquence / Fils / Document (l'onglet Réglages disparaît : molette, unité, grille, sauts et aiguilles passent dans la section « Affichage » de Document). « Fond d'aperçu » devient « Aperçu sur » ; une ligne « Machine » (format machine, lecture seule) ouvre les Réglages de l'application. Points : bouton « Valeurs par défaut » (ex-« Réinitialiser ») et alerte de densité au-delà de 2 points/mm² de boîte englobante (seuil à calibrer). Calques et tuiles de Points : icônes de 20 px, libellés visibles. Bibliothèque : le regroupement des résultats Explorer et la portée de recherche n'affichent que leur icône à l'état fermé.
- **Problème** : Document noyé dans l'onglet Outils, réglages d'affichage séparés, menus de la bibliothèque trop larges.
- **Solution** : réutilisation de `SectionsTab`, de `IconCombo` et du chemin d'application existant (historique compris) ; visibilité par calque et boutons + − ↑ ↓ déjà présents.
- **Source** : ui/atelier/panels.py, ui/atelier/sections.py, ui/atelier/page.py, ui/main_window.py, ui/widgets/filter_bar.py, core/locales/en_atelier.py, en_catalogue.py, tests/test_ui_atelier_lot6.py, tests/test_explore_ui.py

### 2026-12-16 · Ajout · Atelier : onglet « Outils », rotation, annuler/rétablir, projets .atelier, types de point ZigZag
- **Composant** : App
- **Changement** :
  - panneau droit : onglets « Outils », « Pages », « Réglages » ; « Outils » regroupe cinq sections repliables (Objets, Points, Transformation, Fils, Document), état mémorisé, dépliables au clavier (Tab puis Espace ou Entrée) ;
  - Points : 10 types ZigZag (Remplissage, Satin, Point droit, Contour, Feston, Appliqué, Méandre, Ondulation, Point de croix, Tartan) et leurs réglages réels, pour les objets à source vectorielle ou lettrage ;
  - rotation : outil au canevas (R / ⇧R, pivot = centre de la sélection, ⇧ = 45°, Échap annule), menu Rotation dans la barre d'actions (90° à gauche ou à droite, angle précis), « Faire pivoter de » dans Transformation, y compris pour un groupe ;
  - annuler/rétablir (⌘Z / ⇧⌘Z) pour toutes les éditions ; une seule étape par geste ;
  - Enregistrer / Enregistrer sous en projet `.atelier` (sources, transformations, types de point, réglages), rouvert à l'identique ;
  - Dupliquer, Ajuster à la vue, symétries autour du centre de la sélection, ordre de couture ↑ / ↓ (⌘[ ⌘] ⇧⌘[ ⇧⌘]) ;
  - Fils : vues « Ordre de couture » et « Par couleur » avec nom de la bobine la plus proche ; « Regrouper les couleurs » réordonne sans franchir un chevauchement ;
  - Document : tissu (8 préréglages), cadre, suppression des chevauchements, ordre casquette, liaison des sauts, fond d'aperçu.
- **Problème** : pas d'annulation générale ni de format de projet (l'enregistrement aplatissait tout en points), un seul type de point (tatami), rotation limitée à l'angle d'un objet seul. Bug : le décalage d'un objet tourné était lui-même tourné (ordre des `post_*` de pyembroidery dans `transformed()`).
- **Solution** : audit en lecture seule de simpsoka/zigzag au commit c25a726 (Apache-2.0, voir docs/atelier-zigzag-parite.md) ; type et réglages passés au binaire embarqué par l'id des formes SVG ; `cap_order` et `fewest_changes` réécrits en Python sur les boîtes englobantes ; historique par instantanés (200 étapes, 2 millions de points au plus) ; `.atelier` en JSON validé à la lecture. Non portés : outils de tracé, Pathfinder, effets, chevauchements et liaisons entre objets (calcul de page entière). Sans moteur ZigZag, les contrôles qui en dépendent sont désactivés avec explication.
- **Source** : core/atelier/{transform,history,docfile}.py (nouveaux), core/atelier/{document,zigzag,scale,edit,io}.py, core/atelier/digitize/{params,assemble}.py, ui/atelier/sections.py (nouveau), ui/atelier/{page,scene,panels,actions,toolbar,point_editor,timeline,library,export,import_dialog,lettering_dialog}.py, ui/widgets/sidebar.py, ui/theme/icons.py, core/locales/en_atelier.py, tests/test_atelier_{transform,history,docfile}.py, tests/test_ui_atelier_lot5.py, tests/test_ui_atelier_lot6.py, docs/atelier-zigzag-parite.md

### 2026-12-16 00:40 · Correction · Menus contextuels sans rectangle sombre autour des coins arrondis
- **Composant** : App
- **Changement** : les menus (ex. « Réorganiser… / Déplier / Masquer ce bloc ») n'ont plus de cadre rectangulaire sombre derrière leurs coins arrondis.
- **Problème** : le QSS arrondit `QMenu` (rayon 10), mais la fenêtre du menu restait opaque : son fond noir dépassait aux coins.
- **Solution** : `AppStyle.polish` rend le fond des `QMenu` transparent (`WA_TranslucentBackground`) ; seul l'arrondi bordé du QSS est peint. S'applique à tous les menus.
- **Source** : ui/theme/style_proxy.py

### 2026-12-16 00:30 · Ajout · Explorer : sites perso interrogés, regroupement par source, recherches sauvegardées
- **Composant** : App
- **Changement** :
  - en mode Explorer, le titre affiche « Explorer » et la barre d'état « N sites explorés » (au lieu de « Ma bibliothèque ») ;
  - un indicateur tourne dans l'en-tête de la grille pendant la recherche ;
  - bouton « Sauvegarder la recherche » : seules les recherches sauvegardées vont dans le bloc « Recherches » ;
  - les sites ajoutés dans Réglages › Recherche sont réellement interrogés ;
  - survol redessiné aux jetons de l'application ;
  - choix « Mélangés / Par source » : résultats groupés sous le nom saisi pour chaque site, et pastille du site sur chaque vignette en vue mélangée.
- **Problème** : un site perso ne produisait qu'un lien « ouvrir dans le navigateur », sans requête (`core/explore.py`, `search()`) ; toutes les recherches s'enregistraient d'office ; le survol détonnait.
- **Solution** : lecture générique de la page de résultats (`{q}` dans l'URL, liens `<a><img>` du même hôte en https) ; repli sur le lien navigateur si la page est vide (site en JavaScript) ou inaccessible, sans faux résultat. Limites : images sur un autre domaine (CDN) ignorées, analyse par expressions régulières.
- **Source** : core/explore.py, ui/explore_search.py, ui/explore_hover.py, ui/main_window.py, ui/widgets/grid.py, ui/theme/apply.py, core/locales/en_catalogue.py, tests/test_explore.py, tests/test_explore_ui.py, tests/test_search_history.py

### 2026-12-15 · Correction · Écran de la clé : couleurs de l'INF quand aucune bobine n'est attribuée
- **Composant** : App
- **Changement** : après un envoi, la fiche affichée sur l'écran de la clé reprend les couleurs du `.INF` envoyé avec le motif quand aucune bobine n'est attribuée.
- **Problème** : sans bobine attribuée, la fiche montrait les couleurs par défaut de l'EXP (Ocre, Mauve, Vert…) au lieu de celles de l'INF (constaté en démonstration sur la clé).
- **Solution** : `SendService` lit l'INF compagnon (en mémoire ou sur disque) et le passe en `fallback_colors` à `key_screen.info_payload` ; bobine attribuée > INF > couleurs du dessin.
- **Source** : ui/send_service.py, core/key_screen.py, tests/test_key_screen_info.py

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
