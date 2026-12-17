# Atelier : architecture des menus (spec ZigZag)

Sources :
- structure, libellés EN, raccourcis, séparateurs : `simpsoka/zigzag`, `src/studio/commands.rs::menus()` (copie locale de travail `/tmp/zz_commands.rs`, l. 315-680) ;
- libellés des sous-menus Pathfinder, Distorsion, Unités, menu application, règles d'activation : `pathfinder.rs`, `distort.rs`, `units.rs`, `native_menu.rs`, `commands.rs::action_enabled_with` ;
- libellés FR : captures d'écran de l'utilisateur (Objet, Texte, Présentation, Fenêtre, Aide, barre de menus) ; menus ZigZag, Fichier et Édition **non capturés** ;
- comportement : `docs/zigzag-guide-outils.md`, `docs/atelier-zigzag-parite.md`. Suivi des masqués : `docs/atelier-backlog.md`.

Légende :
- **Libellé FR** : `[À vérifier / Non capturé]` = pas dans les captures, le libellé EN de la source fait foi ;
- **Raccourci** : ⌘ = Cmd, ⇧ = Maj, ⌥ = Option, `—` = aucun. Source ZigZag, pas forcément posé chez nous (voir « Conflits de raccourcis ») ;
- **État** : actif = toujours ; sinon la condition de grisage (source `action_enabled_with`) ; ✓ = entrée cochable ; `[À vérifier]` = non lisible dans la source ;
- **Chez nous** : `visible (id)` = commande du registre `ui/atelier/commands.py` ; `masqué` = non implémentée, listée au backlog ; `remplacé` = marque ZigZag remplacée par celle de l'app ; `commun` = entrée du catalogue partagée. Une ligne `—` dans le tableau est un séparateur.
- Les libellés EN d'une entrée hors des 5 menus capturés viennent de la source ; « Non capturé » ne dit pas qu'elle est absente de ZigZag.

## 1. Menu application « ZigZag » (macOS)
Source : `native_menu.rs` l. 290-312. Hors macOS : Quit en pied de Fichier, Settings en pied d'Édition, Check for Updates en tête d'Aide, About en pied d'Aide.

| Libellé FR | Libellé EN (source) | Raccourci | État | Rôle | Chez nous |
|---|---|---|---|---|---|
| À propos de ZigZag [À vérifier / Non capturé] | About ZigZag | — | actif | informations de version | remplacé (menu système de l'app) |
| Rechercher les mises à jour… [À vérifier / Non capturé] | Check for Updates… | — | actif | mise à jour | remplacé : Aide › « Vérifier les mises à jour… » |
| — | | | | | |
| Réglages… [À vérifier / Non capturé] | Settings… | ⌘, | actif | préférences | remplacé : « Paramètres… » (commun, ⌘,) |
| — | | | | | |
| Services / Masquer / Masquer les autres / Tout afficher | Services / Hide ZigZag / Hide Others / Show All | système | actif | éléments prédéfinis macOS | système |
| — | | | | | |
| Quitter ZigZag [À vérifier / Non capturé] | Quit ZigZag | ⌘Q | actif | quitter | remplacé : « Quitter » (commun, ⌘Q) |

## 2. Fichier
| Libellé FR | Libellé EN (source) | Raccourci | État | Rôle | Chez nous |
|---|---|---|---|---|---|
| [À vérifier / Non capturé] | New | ⌘N | actif | nouveau document | visible (`new`, « Nouveau », ⌘N) |
| [À vérifier / Non capturé] | Open… | ⌘O | actif | ouvrir PES, DST, EXP, JEF, VP3, SVG | visible (`open`, « Ouvrir… », sans raccourci : conflit) |
| [À vérifier / Non capturé] | Open Recent (Clear Menu) | — | par entrée : i < nombre de récents ; Clear Menu : liste non vide | fichiers récents | masqué |
| [À vérifier / Non capturé] | Browse… | — | actif | bibliothèque ZigZag | masqué (équivalent : bibliothèque de l'app) |
| [À vérifier / Non capturé] | Place… | ⌘⇧P | actif | placer un fichier dans le document | masqué (équivalent partiel : « Importer… ») |
| [À vérifier / Non capturé] | Import Reference Image… | — | pas d'import en cours | image de référence | masqué |
| — | | | | | |
| [À vérifier / Non capturé] | Close | ⌘W | actif | fermer l'onglet | masqué |
| [À vérifier / Non capturé] | Save | ⌘S | actif | enregistrer | visible (`save`, « Enregistrer », ⌘S) |
| [À vérifier / Non capturé] | Save As… | ⌘⇧S | actif | enregistrer sous | visible (`save_as`, « Enregistrer sous… », ⌘⇧S) |
| — | | | | | |
| [À vérifier / Non capturé] | Open from Cloud… | — | actif | service cloud ZigZag | masqué (hors périmètre) |
| [À vérifier / Non capturé] | Save to Cloud | — | des formes existent | idem | masqué (hors périmètre) |
| [À vérifier / Non capturé] | Share… | — | des formes existent | partage | masqué (hors périmètre) |
| [À vérifier / Non capturé] | Export > (ligne machine ⌘E, PES, DST, EXP, JEF, VP3, PEC, PEN, — Production Worksheet (HTML)…, — Export All Formats…) | ⌘E (machine) | le design existe ; machine : design et format connu | export | visible (`export`, « Exporter… », un seul dialogue) |
| [À vérifier / Non capturé] | Export Names… | — | des textes existent | liste des noms | masqué |
| [À vérifier / Non capturé] | Print Worksheet… | ⌘P | le design existe | fiche de production | masqué |
| [À vérifier / Non capturé] | Send to Machine… | — | le design existe et une cible d'envoi est connue | envoi | visible dans la barre d'actions (`send`, « Envoyer », ⌘Retour), pas dans le menu |
| — | | | | | |
| (hors source) | — | — | — | — | visible (`library`, « Enregistrer dans la bibliothèque… »), propre à l'app |
| (hors source) | — | — | — | — | visible (`import`, « Importer… »), propre à l'app |

Hors macOS : Quit en pied (voir §1).

## 3. Édition
| Libellé FR | Libellé EN (source) | Raccourci | État | Rôle | Chez nous |
|---|---|---|---|---|---|
| [À vérifier / Non capturé] | Undo | ⌘Z | pile d'annulation non vide | annuler | visible (`undo`, « Annuler l'action ») |
| [À vérifier / Non capturé] | Redo | ⌘⇧Z | pile de rétablissement non vide | rétablir | visible (`redo`, « Rétablir l'action ») |
| — | | | | | |
| [À vérifier / Non capturé] | Copy | ⌘C | sélection | copier | visible (`copy`, bouton ⌘C ; l'entrée de menu est celle du catalogue) |
| [À vérifier / Non capturé] | Paste | ⌘V | actif | coller | visible (`paste`) |
| [À vérifier / Non capturé] | Paste in Front | ⌘F | presse-papiers non vide | coller devant | masqué |
| [À vérifier / Non capturé] | Paste in Back | ⌘B | presse-papiers non vide | coller derrière | masqué |
| [À vérifier / Non capturé] | Paste in Place | ⌘⇧V | presse-papiers non vide | coller au même endroit | masqué |
| [À vérifier / Non capturé] | Duplicate | — | sélection | dupliquer | visible (`duplicate`, « Dupliquer », ⌘D sur le bouton) |
| [À vérifier / Non capturé] | Delete | ⌫ | des objets existent | supprimer | géré par la vue (touche Suppr/Retour arrière), pas d'entrée de menu |
| — | | | | | |
| [À vérifier / Non capturé] | Copy Stitch Settings | — | sélection | copier les réglages de point | masqué (équivalent : outil Pipette) |
| [À vérifier / Non capturé] | Paste Stitch Settings | — | sélection et réglages copiés | coller les réglages | masqué |
| — | | | | | |
| [À vérifier / Non capturé] | Select All | ⌘A | formes ou images présentes | tout sélectionner | masqué |
| [À vérifier / Non capturé] | Deselect All | ⌘⇧A | des objets existent | désélectionner | masqué |
| [À vérifier / Non capturé] | Select Same Stitch Type | — | sélection | sélection par type | masqué |
| — | | | | | |
| [À vérifier / Non capturé] | Edit Colors > Recolor Artwork… | — | des formes existent | recolorer | masqué |
| — | | | | | |
| [À vérifier / Non capturé] | Keyboard Shortcuts… | — | actif | liste des raccourcis | remplacé : aide-mémoire (Aide) |

Hors macOS : Settings… en pied. Décision utilisateur : Centrer, Symétries et Rotation sont **seulement** dans Objet (retirés d'Édition chez nous ; ZigZag ne les a pas dans Édition non plus).

## 4. Objet
| Libellé FR | Libellé EN (source) | Raccourci | État | Rôle | Chez nous |
|---|---|---|---|---|---|
| Type de point > | Stitch Type > | — | voir sous-entrées | type de point de la sélection | visible (sous-menu `kind_menu`) |
| &nbsp;&nbsp;[À vérifier / Non capturé] Remplissage | Fill | F | tout objet qui prend un type (menu : sélection à remplissage, ou à trait pour Satin, Run, Blanket, Couching, Manual, Skip) ; ✓ = type de l'objet seul sélectionné | tatami | visible (`kinds["fill"]`, « Remplissage », F) |
| &nbsp;&nbsp;[À vérifier / Non capturé] Satin | Satin | S | idem | colonnes étroites (~10 mm max) | visible (« Satin », S) |
| &nbsp;&nbsp;[À vérifier / Non capturé] Point droit | Run | R | idem | ligne de points (option Triple) | visible (« Point droit », R) |
| &nbsp;&nbsp;[À vérifier / Non capturé] Contour | Contour Fill | C | idem | anneaux suivant la forme | visible (« Contour », C) |
| &nbsp;&nbsp;[À vérifier / Non capturé] Feston | Blanket | — | idem | point de feston | visible (« Feston ») |
| &nbsp;&nbsp;[À vérifier / Non capturé] Appliqué | Appliqué | — | idem | placement, fixation, satin de couverture | visible (« Appliqué ») |
| &nbsp;&nbsp;[À vérifier / Non capturé] Méandre | Meander Fill | — | idem | serpentin | visible (« Méandre ») |
| &nbsp;&nbsp;[À vérifier / Non capturé] Point de croix | Cross-Stitch | — | idem | croix sur grille | visible (« Point de croix ») |
| &nbsp;&nbsp;[À vérifier / Non capturé] Tartan | Tartan | — | idem | lignes croisées | visible (« Tartan ») |
| &nbsp;&nbsp;[À vérifier / Non capturé] Motif (Pattern Fill) | Pattern Fill | — | idem | remplissage par motif (guide : « Use as Motif ») | masqué |
| &nbsp;&nbsp;[À vérifier / Non capturé] Couching | Couching | — | idem | point de couchage | masqué (absent de nos 10 types) |
| &nbsp;&nbsp;[À vérifier / Non capturé] Points manuels | Manual Stitches | — | idem | chaque point du tracé est un point d'aiguille | masqué |
| &nbsp;&nbsp;— | | | | | |
| &nbsp;&nbsp;[À vérifier / Non capturé] Ne pas broder | Don't Stitch | X | idem | exclut l'objet | masqué (backlog) ; donc X non posé |
| &nbsp;&nbsp;(hors source) Ondulation | (Ripple Fill, cité par le guide mais absent du menu de la source) | — | — | — | visible (« Ondulation ») : `[À vérifier]` pourquoi le menu source l'omet |
| — | | | | | |
| Répéter la transformation | Transform Again | ⌘D | des objets existent | répète la dernière transformation (copie pivotée) | masqué ; ⌘D déjà pris |
| Outil Rotation | Rotate Tool | ⇧R | actif ; ✓ si outil actif | outil de rotation (R seul = Point droit) | visible (`rotate_tool`, « Outil Rotation » ; touche = outil Maj+R existant) |
| Rotation… | Rotate… | — | des objets existent | angle exact | visible (`rotate_angle`, « Rotation… » : ouvre la section Transformation) |
| [À vérifier / Non capturé] (symétrie horizontale) | Flip Horizontal | — | des objets existent | miroir gauche/droite | visible (`mirror_h`, « Symétrie horizontale ») |
| [À vérifier / Non capturé] (symétrie verticale) | Flip Vertical | — | des objets existent | miroir haut/bas | visible (`mirror_v`, « Symétrie verticale ») |
| [À vérifier / Non capturé] (rotation 90° gauche) | Rotate Left 90° | — | des objets existent | quart de tour | visible (`rotate_left`, « Rotation de 90° à gauche ») |
| [À vérifier / Non capturé] (rotation 90° droite) | Rotate Right 90° | — | des objets existent | quart de tour | visible (`rotate_right`, « Rotation de 90° à droite ») |
| Centrer dans le cadre | Center in Hoop | — | des objets existent | centre dans le cadre | visible (`center`) |
| Ajuster au cadre | Fit to Hoop | — | objets ou formes | met à l'échelle pour tenir | masqué |
| — | | | | | |
| Verrouiller | Lock | ⌘2 | des objets existent | verrouille | masqué ; ⌘2 déjà pris |
| Tout déverrouiller | Unlock All | — | un objet est verrouillé | | masqué |
| Masquer | Hide | ⌘3 | des objets existent | masque | masqué |
| Tout afficher | Show All | — | un objet est masqué | | masqué |
| — | | | | | |
| Modifier les points | Edit Stitches | — | `can_edit_stitches()` | retouche à part des points (annulable) | masqué (le nôtre : « Édition des points », définitif) |
| Annuler les retouches de points | Discard Stitch Edits | — | `has_stitch_edits()` | | masqué |
| — | | | | | |
| Diviser en colonnes | Break into Columns | — | sélection | | masqué |
| Séparer l'appliqué | Break Apart Appliqué | — | `can_break_apart_applique()` | | masqué |
| Broder ensemble les étapes d'appliqué > | Sew Appliqué Steps Together > | — | `can_sew_applique_together()` | | masqué |
| &nbsp;&nbsp;[À vérifier / Non capturé] | All Fabric at Once | — | idem | | masqué |
| &nbsp;&nbsp;[À vérifier / Non capturé] | One Piece at a Time | — | idem | | masqué |
| Créer un motif… | Create Pattern… | — | une source de motif existe | motif (guide : « Use as Motif ») | masqué |
| Tracé > | Path > | — | | | masqué |
| &nbsp;&nbsp;Décalage du tracé… | Offset Path… | — | sélection | | masqué |
| &nbsp;&nbsp;Ajouter un contour | Add Outline | — | sélection | | masqué |
| &nbsp;&nbsp;Supprimer le contour | Remove Outline | — | un sujet prend un contour et un trait existe | | masqué |
| &nbsp;&nbsp;Vectoriser le contour | Outline Stroke | — | sélection | | masqué |
| &nbsp;&nbsp;Réduire à la largeur du satin | Narrow to Satin Width | — | sélection | | masqué |
| &nbsp;&nbsp;Annuler le tracé transparent | Release Compound Path | — | sélection | | masqué |
| &nbsp;&nbsp;Simplifier… | Simplify… | — | sélection | | masqué |
| &nbsp;&nbsp;Arrondir les angles… | Round Corners… | — | sélection | | masqué |
| &nbsp;&nbsp;Inverser le sens | Reverse Direction | — | sélection | | masqué |
| &nbsp;&nbsp;— | | | | | |
| &nbsp;&nbsp;Nettoyer… | Clean Up… | — | des formes existent | | masqué |
| Pathfinder > | Pathfinder > | — | sujets ≥ 2 (Divide et Outline : ≥ 1) | | masqué |
| &nbsp;&nbsp;Réunir, Soustraire, Intersection, Exclure | Unite, Minus Front, Intersect, Exclude | — | idem | modes de forme | masqué |
| &nbsp;&nbsp;— | | | | | |
| &nbsp;&nbsp;Diviser, Détourage, Fusion, Recadrer, Contour, Soustraction arrière | Divide, Trim, Merge, Crop, Outline, Minus Back | — | idem | | masqué |
| &nbsp;&nbsp;— | | | | | |
| &nbsp;&nbsp;Répéter Pathfinder | Repeat Pathfinder | ⌘4 | dernière opération prête | | masqué |
| Distorsion et transformation > | Distort & Transform > | — | sélection | | masqué |
| &nbsp;&nbsp;Distorsion manuelle…, Contraction et dilatation…, Hérissement…, Transformation…, Tremblement…, Torsion…, Zigzag… | Free Distort…, Pucker & Bloat…, Roughen…, Transform…, Tweak…, Twist…, Zig Zag… | — | sélection | 7 effets | masqué |
| &nbsp;&nbsp;— | | | | | |
| &nbsp;&nbsp;Supprimer l'effet | Remove Effect | — | sélection et effets présents | | masqué |
| — | | | | | |
| Grouper | Group | ⌘G | ≥ 2 sujets | | masqué |
| Dégrouper | Ungroup | ⌘⇧G | un objet groupé | | masqué |
| — | | | | | |
| Ordre de broderie > | Sewing Order > | — | sélection | | masqué dans le menu (équivalent : panneau Calques, ⌘[ et ⌘] déjà posés) |
| &nbsp;&nbsp;[À vérifier / Non capturé] | Sew Last (on Top) / Sew Later / Sew Earlier / Sew First | ⌘⇧] / ⌘] / ⌘[ / ⌘⇧[ | sélection | | masqué |
| &nbsp;&nbsp;— | | | | | |
| &nbsp;&nbsp;[À vérifier / Non capturé] | Group Colors | — | des formes existent | regrouper les couleurs | masqué (existe dans la séquence) |
| Trajet du fil > | Thread Route > | — | | | masqué |
| &nbsp;&nbsp;Faire suivre le tracé au fil | Route Thread Along Path | — | exactement 2 sélectionnés | | masqué |
| &nbsp;&nbsp;Modifier le trajet du fil comme tracé | Edit Thread Route as Path | — | un objet avec point de passage | | masqué |
| &nbsp;&nbsp;Effacer le trajet du fil | Clear Thread Route | — | idem | | masqué |
| Simplifier le dessin… | Simplify Design… | — | des formes existent | | masqué |
| Corriger les problèmes | Fix Issues | — | `can_auto_fix()` | | masqué |
| — | | | | | |
| Échantillons d'essai… | Test Swatches… | — | sélection | | masqué |

## 5. Texte
| Libellé FR | Libellé EN (source) | Raccourci | État | Rôle | Chez nous |
|---|---|---|---|---|---|
| Ajouter du texte… | Add Text… | — | actif | clic puis frappe (outil T) | visible (`lettering`, ouvre `page.lettering_dialog`) |
| Texte curviligne | Type on a Path | — | 2 sélectionnés dont un lettrage | texte le long d'un tracé | masqué |
| — | | | | | |
| Changer la casse > | Change Case > | — | un lettrage sélectionné ; ✓ = casse du lettrage seul sélectionné | | masqué |
| &nbsp;&nbsp;[À vérifier / Non capturé] | UPPERCASE / lowercase / Title Case / As Typed | — | idem | | masqué |
| Aligner > | Align > | — | un lettrage sélectionné ; ✓ = alignement | | masqué |
| &nbsp;&nbsp;[À vérifier / Non capturé] | Left / Center / Right | — | idem | | masqué |
| — | | | | | |
| Vectoriser | Create Outlines | ⌘⇧O | un lettrage sélectionné | texte en tracés | masqué ; ⌘⇧O déjà pris |
| Convertir en texte | Convert to Text | — | un objet qui garde son texte | | masqué |

## 6. Présentation
| Libellé FR | Libellé EN (source) | Raccourci | État | Rôle | Chez nous |
|---|---|---|---|---|---|
| Zoom avant | Zoom In | ⌘= | actif | | commun (zoom de l'Atelier quand la page est affichée) |
| Zoom arrière | Zoom Out | ⌘- | actif | | commun |
| Ajuster à la fenêtre | Zoom to Fit | ⌘0 | actif | | commun (« Taille par défaut », ⌘0 : ajuste dans l'Atelier) |
| Taille réelle | Actual Size | ⌘1 | actif | | masqué ; ⌘1 déjà pris |
| — | | | | | |
| Formes | Shapes | — | ✓ vue des formes | | visible (`view_shapes`, exclusif) |
| Lignes de points | Stitch Lines | ⌘Y | ✓ vue des lignes | | visible (`view_lines`, exclusif ; ⌘Y cycle Formes → Fil → Lignes via `view_cycle`, hors menu) |
| Règles | Rulers | ⌘R | ✓ | | masqué ; ⌘R déjà pris |
| Repères | Guides | — | ✓ | | masqué |
| Verrouiller les repères | Lock Guides | — | ✓ | | masqué |
| Grille | Grid | ⌘' | ✓ | | masqué (grille dans Document › Affichage) |
| Repères commentés | Smart Guides | ⌘U | ✓ | | masqué |
| Direction des points modifiable | Editable Stitch Direction | — | ✓ | | masqué |
| Connexions modifiables | Editable Connections | — | ✓ | | masqué |
| Unités > | Units > | — | ✓ unité courante | | masqué (mm et cm : Document › Affichage) |
| &nbsp;&nbsp;[À vérifier / Non capturé] (Millimètres coché sur capture) | Millimeters, Centimeters, Inches, Points, Pixels | — | ✓ | défaut : mm | masqué |
| Barre des tâches contextuelle | Contextual Task Bar | — | ✓ | | visible (`taskbar`) |
| Points d'aiguille | Needle Points | — | ✓ | | visible (`needles`, indépendant) |
| Points sautés | Jump Stitches | — | ✓ | | masqué (réglage « jumps » existant, sans entrée de menu) |
| Fil réaliste | Realistic Thread | — | ✓ ; `realistic_thread_possible()` | | visible sous le libellé « Fil » (`view_thread`, exclusif avec Formes et Lignes de points) : `[À vérifier]` équivalence |
| Carte de densité | Density Map | — | ✓ | jaune = épais, rouge = trop de fil | masqué |
| Ordre de broderie | Sewing Order | — | ✓ | numéros sur le canevas | masqué |
| (hors source) | — | — | ✓ | | visible (`hints`, « Instructions de l'outil »), propre à l'app |
| — | | | | | |
| Lire la broderie | Play Stitch-Out | Espace | le design existe | lecture | visible (`play`) ; Espace déjà géré par la vue |
| Arrêt précédent | Previous Stop | , | le design existe et lecture non au début | | visible (`prev_stop`, `,`) |
| Arrêt suivant | Next Stop | . | le design existe et lecture lancée | | visible (`next_stop`, `.`) |

Entrées de Présentation propres au catalogue (liste, dossiers, parent, aperçu, panneaux, thèmes) : communes, non traitées ici.

## 7. Fenêtre
Les 4 premières entrées de la capture sont des éléments système macOS.

| Libellé FR | Libellé EN (source) | Raccourci | État | Rôle | Chez nous |
|---|---|---|---|---|---|
| Placer dans le Dock, Réduire/agrandir, Plein écran, Tout ramener au premier plan | (système macOS) | — | système | | système ; « Réduire » (commun) |
| Dock gauche | Left Dock | — | ✓ | | masqué |
| Panneaux | Panels | — | ✓ | | masqué (le panneau droit existe : commun « panneau droit ») |
| Réduire les panneaux en icônes | Collapse Panels to Icons | — | ✓ | | masqué |
| Réinitialiser les panneaux | Reset Panels | — | actif | | masqué |
| Demander à l'agent… | Ask Agent… | ⌘K | actif si IA activée (retiré sinon) | | masqué (pas d'agent) |
| — | | | | | |
| Document suivant / précédent | Next / Previous Document | ⌃Tab / ⌃⇧Tab | plus d'un onglet | | commun (onglets) |
| — | | | | | |
| Calques | Layers | — | ✓ | | masqué (onglet Outils du panneau droit) |
| Séquence | Sequence | — | ✓ | | masqué (onglet Séquence) |
| Problèmes | Issues | — | `[À vérifier]` | | masqué |
| Point | Stitch | — | ✓ | | masqué (onglet Outils › Points) |
| Transformation | Transform | — | ✓ | | masqué |
| Lettrage | Lettering | — | ✓ | | masqué |
| Fils | Threads | — | ✓ | | masqué (onglet Fils) |
| Document | Document | — | ✓ | | masqué (onglet Document) |
| Agent | Agent | — | ✓ si IA | | masqué |

## 8. Aide
| Libellé FR | Libellé EN (source) | Raccourci | État | Rôle | Chez nous |
|---|---|---|---|---|---|
| Rechercher | (champ système macOS) | — | système | | système |
| Nouveautés de ZigZag | What's New in ZigZag | — | actif | | remplacé (journal des modifications), masqué |
| Premiers pas | Getting Started | — | actif | | commun (assistant) |
| Glossaire des outils | Tools Glossary | — | actif | | masqué (équivalent : infobulles et bandeau d'instructions) |
| — | | | | | |
| ZigZag sur GitHub | ZigZag on GitHub | — | actif | | remplacé (dépôt de l'app), masqué |
| Signaler un problème… | Report an Issue… | — | actif | | masqué |
| Contacter l'assistance… | Contact Support… | — | actif | | masqué |
| Afficher les rapports de plantage | Show Crash Logs | — | actif (retiré sur iOS) | | remplacé (dossier des journaux), masqué |

## 9. Conflits de raccourcis
Raccourcis ZigZag de commandes **visibles** non posés ou déjà couverts :
- ⌘O Ouvrir : pris par « Ajouter un dossier » (fenêtre) → non posé.
- ⌘D Répéter la transformation : `Ctrl+D` est « Dupliquer » (Atelier) et « Ajouter aux favoris » (catalogue) → non posé (commande masquée).

Conflits des commandes **masquées** (à revoir quand elles seront livrées) :
- ⌘R Règles ↔ « Rescanner les dossiers » ;
- ⌘F Coller devant ↔ « Rechercher » ;
- ⌘A / ⌘⇧A Tout sélectionner / Désélectionner ↔ « Tout sélectionner dans la grille » (⌘A) ;
- ⌘1 Taille réelle ↔ Affichage Dossiers ; ⌘2 Verrouiller ↔ Affichage Grille ;
- ⌘P Imprimer la fiche ↔ « Imprimer le catalogue » ; ⌘⇧E ↔ « Enregistrer en PDF » ; ⌘⇧O Vectoriser ↔ « Voir la source » ;
- ⌘[ ⌘] ⌘⇧[ ⌘⇧] Ordre de broderie : déjà posés par le panneau Séquence (`ui/atelier/panels.py`) ;
- Espace Lire : déjà géré par la vue (`space_tapped`) ; ⇧R Outil Rotation : déjà le raccourci de l'outil ; ⌘Z, ⌘⇧Z, ⌘S, ⌘⇧S, ⌘V, ⌘0, ⌘=, ⌘-, ⌘Q, ⌘, : identiques aux nôtres.

Posés (Atelier seulement, contexte « focus dans la page ») : ⌘N Nouveau, ⌘Y Changer l'affichage (`view_cycle`), F, S, R, C (Type de point), `,` et `.` (Arrêt précédent, suivant). Sous Windows/Linux, ⌘Y (Ctrl+Y) est aussi le « Rétablir » standard de Qt : sans objet sur macOS.

## 10. À vérifier
- Tous les libellés FR marqués `[À vérifier / Non capturé]` (menu ZigZag, Fichier, Édition, sous-menus Type de point, Appliqué, Casse, Alignement, Ordre de broderie, Unités, symétries et rotations 90°).
- « Vue 3D » est-il l'équivalent de « Fil réaliste » (ZigZag : coché seulement si `realistic_thread_possible()`) ?
- Pourquoi le menu source omet « Ripple Fill » (cité par le guide, présent dans notre liste de types) ?
- Le guide « Getting Started » parle de 11 types, la page des outils de 13 ; le menu de la source en compte 13 (avec Don't Stitch).
- « Problèmes » (Issues) : état d'activation non lisible dans la source.
- Capture « Unités » : seul Millimètres est vu coché ; les autres libellés viennent de la source EN.
- Comportement de « Modifier les points » (retouches annulables) vs notre « Édition des points » (définitive).

## 11. Implémentation
Code : `ui/atelier/commands.py` (`Command`, `menu_state`, `Commands.sync`), `ui/atelier/menus.py` (arbre déclaratif, `build`), `ui/main_window.py` (`_build_menus`, `_sync_atelier_menus`).

- **Deux barres, mêmes actions.** `menus.build(menubar, cmds, win)` remplit n'importe quelle `QMenuBar` ; l'arbre n'est résolu en `QAction` qu'une fois (`Commands.tree`). Il est monté dans la barre globale (visible en mode Atelier, les menus du catalogue étant alors masqués) et dans la barre intégrée à la page (`ActionBar.menubar`, non native, en tête de l'en-tête de la page). Les boutons texte de l'ancienne `ActionBar` (Nouveau… Miroir V, Rotation) sont supprimés ; restent « Convert » (objet vectoriel seul) et la taille de la sélection.
- **Activation.** `menu_state(page)` renvoie un dictionnaire de booléens ; chaque `Command` porte un prédicat `when` (nom de clé). `Commands.sync()` applique `setEnabled(slot is not None and état[when])` et recale les coches (réglages, barre des tâches, fil réaliste, unité) sans émettre de signal. `sync()` est appelé par `ActionBar.sync` (modification, sélection, unité), après `copy()` et `push_history()` (qui n'ont pas de signal) et à l'ouverture de chaque menu (`aboutToShow`).
- **Stub.** `slot=None` : l'action est visible, toujours désactivée, `data() == "stub"`. Un sous-menu sans contenu est désactivé.
- **Bascule catalogue / Atelier.** `_sync_atelier_menus` masque les menus du catalogue et toutes leurs actions non reprises par l'Atelier (libère ⌘O, ⌘F, ⌘D, ⌘C, ⌘A…).
- **Prédicats partiels.** `hasGroupSelection`, `hasEditedStitches`, `hasLastTransform`, `hasLastPathfinder`, `hasEffectOnSelection` et `hasIssues` valent toujours `False` (pas de groupes, retouches, effets ni détection d'anomalies dans le modèle) : leurs entrées sont des stubs de toute façon. « Supprimer » : `hasPointsOrSelection`.

### Arbre réel (libellé, raccourci, prédicat)

**Atelier**
- À propos de l'Atelier — [always]
- Paramètres… `Ctrl+,` — [always (action de la fenêtre)]
- Vérifier les mises à jour… — [always (action de la fenêtre)]
- Quitter `Ctrl+Q` — [always (action de la fenêtre)]

**Fichier**
- Nouveau `Ctrl+N` — [always]
- Ouvrir… `Ctrl+O` — [always]
- Ouvrir l'élément récent ▸ (stub, sous-menu vide)
- Parcourir… — stub [always]
- Importer… `Ctrl+Shift+P` — [hasDocument]
- Importer une image de référence… — stub [hasDocument]
- Fermer `Ctrl+W` — [hasDocument]
- Enregistrer `Ctrl+S` — [always]
- Enregistrer sous… `Ctrl+Shift+S` — [always]
- Enregistrer dans la bibliothèque… — [always]
- Exporter ▸
  - PES… — [hasDocument]
  - DST… — [hasDocument]
  - EXP… — [hasDocument]
  - JEF… — [hasDocument]
  - VP3… — [hasDocument]
  - PEC… — stub [hasDocument]
  - PEN… — stub [hasDocument]
  - Fiche de production (HTML)… — stub [hasDocument]
  - Exporter tous les formats… — stub [hasDocument]
- Exporter des noms… — stub [always]
- Imprimer la fiche… `Ctrl+P` — stub [always]
- Envoyer à la machine… `Ctrl+Return` — [canSend]

**Édition**
- Annuler `Ctrl+Z` — [canUndo]
- Rétablir `Ctrl+Y` — [canRedo]
- Copier `Ctrl+C` — [hasSelection]
- Coller `Ctrl+V` — [hasClipboard]
- Coller devant `Ctrl+F` — stub [always]
- Coller derrière `Ctrl+B` — stub [always]
- Coller sur place `Ctrl+Shift+V` — stub [always]
- Dupliquer — [hasSelection]
- Supprimer — [hasPointsOrSelection]
- Copier les réglages de point — stub [hasEditableStitchesTarget]
- Coller les réglages de point — stub [hasEditableStitchesTarget]
- Tout sélectionner `Ctrl+A` — [hasDocument]
- Tout désélectionner `Ctrl+Shift+A` — [hasSelection]
- Sélectionner le même type de point — [hasSelection]
- Modifier les couleurs ▸
  - Redéfinir les couleurs de l'illustration… — stub [always]
- Raccourcis clavier… `Ctrl+/` — [always]
- Remplir ▸ (stub, sous-menu vide)
- Démarrer Dictée… — stub [always]
- Emoji et symboles — [always]

**Objet**
- Type de point ▸
  - Remplissage `F` — [hasSelection + cibles de la section Point]
  - Satin `S` — [hasSelection + cibles de la section Point]
  - Point droit `R` — [hasSelection + cibles de la section Point]
  - Remplissage contour `C` — [hasSelection + cibles de la section Point]
  - Point de feston — [hasSelection + cibles de la section Point]
  - Appliqué — [hasSelection + cibles de la section Point]
  - Remplissage méandre — [hasSelection + cibles de la section Point]
  - Point de croix — [hasSelection + cibles de la section Point]
  - Tartan — [hasSelection + cibles de la section Point]
  - Ondulation — [hasSelection + cibles de la section Point]
  - Remplissage à motif — stub [hasSelection]
  - Couching — stub [hasSelection]
  - Points manuels — stub [hasSelection]
  - Ne pas broder — stub [hasSelection]
- Répéter la transformation — stub [hasLastTransform]
- Outil Rotation — [always]
- Rotation… — [hasSelection]
- Symétrie horizontale — [hasSelection]
- Symétrie verticale — [hasSelection]
- Rotation de 90° à gauche — [hasSelection]
- Rotation de 90° à droite — [hasSelection]
- Centrer dans le cadre — [hasSelection]
- Ajuster au cadre — stub [hasSelection]
- Verrouiller `Ctrl+É` — [hasSelection]
- Tout déverrouiller — [hasLockedObjects]
- Masquer `Ctrl+"` — [hasSelection]
- Tout afficher — [hasHiddenObjects]
- Modifier les points — [hasEditableStitchesTarget]
- Annuler les retouches de points — stub [hasEditedStitches]
- Diviser en colonnes — stub [hasSatinSelection]
- Séparer l'appliqué — stub [hasAppliqueSelection]
- Broder ensemble les étapes d'appliqué ▸
  - Tout le tissu d'un coup — stub [hasAppliqueSelection]
  - Pièce par pièce — stub [hasAppliqueSelection]
- Créer un motif… — stub [always]
- Échantillons d'essai… — stub [always]
- Tracé ▸
  - Décalage du tracé… — stub [hasSelectedPath]
  - Ajouter un contour — stub [hasSelectedPath]
  - Supprimer le contour — stub [hasSelectedPath]
  - Vectoriser le contour — stub [hasSelectedPath]
  - Réduire à la largeur du satin — stub [hasSelectedPath]
  - Annuler le tracé transparent — stub [hasSelectedPath]
  - Simplifier… — stub [hasSelectedPath]
  - Arrondir les angles… — stub [hasSelectedPath]
  - Inverser le sens — stub [hasSelectedPath]
  - Nettoyer… — stub [hasSelectedPath]
- Pathfinder ▸
  - Réunir — stub [hasMultipleSelection]
  - Soustraire — stub [hasMultipleSelection]
  - Intersection — stub [hasMultipleSelection]
  - Exclure — stub [hasMultipleSelection]
  - Diviser — stub [hasMultipleSelection]
  - Détourage — stub [hasMultipleSelection]
  - Fusion — stub [hasMultipleSelection]
  - Recadrer — stub [hasMultipleSelection]
  - Contour — stub [hasMultipleSelection]
  - Soustraction arrière — stub [hasMultipleSelection]
  - Répéter Pathfinder `Ctrl+Shift+'` — stub [hasLastPathfinder]
- Distorsion et transformation ▸
  - Distorsion manuelle… — stub [hasSelection]
  - Contraction et dilatation… — stub [hasSelection]
  - Hérissement… — stub [hasSelection]
  - Transformation… — stub [hasSelection]
  - Tremblement… — stub [hasSelection]
  - Torsion… — stub [hasSelection]
  - Zigzag… — stub [hasSelection]
  - Supprimer l'effet — stub [hasEffectOnSelection]
- Grouper `Ctrl+G` — stub [hasMultipleSelection]
- Dégrouper `Ctrl+Shift+G` — stub [hasGroupSelection]
- Ordre de broderie ▸
  - Broder en dernier (au-dessus) `Ctrl+Shift+$` — [hasSelection]
  - Broder plus tard `Ctrl+$` — [hasSelection]
  - Broder plus tôt `Ctrl+^` — [hasSelection]
  - Broder en premier `Ctrl+Shift+^` — [hasSelection]
  - Grouper les couleurs — [hasDocument]
- Trajet du fil ▸
  - Faire suivre le tracé au fil — stub [always]
  - Modifier le trajet du fil comme tracé — stub [always]
  - Effacer le trajet du fil — stub [always]
- Simplifier le dessin… — stub [hasDocument]
- Corriger les problèmes — stub [hasIssues]

**Texte**
- Ajouter du texte… — [hasDocument]
- Texte curviligne — stub [hasSelectedText]
- Changer la casse ▸
  - MAJUSCULES — stub [hasSelectedText]
  - minuscules — stub [hasSelectedText]
  - Majuscule En Début De Mot — stub [hasSelectedText]
  - Tel que saisi — stub [hasSelectedText]
- Aligner ▸
  - Gauche — stub [hasSelectedText]
  - Centre — stub [hasSelectedText]
  - Droite — stub [hasSelectedText]
- Vectoriser `Ctrl+Shift+O` — stub [hasSelectedText]
- Convertir en texte — stub [always]

**Présentation**
- Zoom avant `Ctrl+= / Ctrl++` — [always (action de la fenêtre)]
- Zoom arrière `Ctrl+-` — [always (action de la fenêtre)]
- Ajuster à la fenêtre `Ctrl+À` — [hasDocument]
- Taille réelle `Ctrl+&` — stub [always]
- Formes — [always]
- Lignes de points — [always]
- Règles `Ctrl+R` — stub [always]
- Repères — stub [always]
- Verrouiller les repères — stub [always]
- Grille `Ctrl+Ù` — [always]
- Repères commentés `Ctrl+U` — stub [always]
- Direction des points modifiable — stub [always]
- Connexions modifiables — stub [always]
- Unités ▸
  - Millimètres — [always]
  - Centimètres — [always]
  - Pouces — stub [always]
  - Points — stub [always]
  - Pixels — stub [always]
- Barre des tâches contextuelle — [always]
- Points d'aiguille — stub [always]
- Points sautés — [always]
- Fil réaliste — [always]
- Carte de densité — stub [always]
- Ordre de broderie — stub [always]
- Instructions de l'outil — [always]
- Lire la broderie — [hasDocument]
- Arrêt précédent `,` — [hasDocument]
- Arrêt suivant `.` — [hasDocument]

**Fenêtre**
- Placer dans le Dock `Ctrl+M` — [always]
- Réduire/agrandir — [always]
- Passer en mode plein écran `Meta+Ctrl+F` — [always]
- Dock gauche — stub [always]
- Panneaux — stub [always]
- Réduire les panneaux en icônes — stub [always]
- Réinitialiser les panneaux — stub [always]
- Demander à l'agent… `Ctrl+K` — stub [always]
- Document suivant — [hasMultipleDocuments]
- Document précédent — [hasMultipleDocuments]
- Calques — [always]
- Séquence — [always]
- Point — [always]
- Transformation — [always]
- Fils — [always]
- Document — [always]
- Problèmes — stub [always]
- Lettrage — stub [always]
- Agent — stub [always]
- Tout ramener au premier plan — [always]

**Aide**
- Prise en main — [always]
- Glossaire des outils — stub [always]
- Contacter le support… — stub [always]
- Signaler un problème… — [always]

### Stubs (97 entrées visibles et désactivées, plus les sous-menus vides « Ouvrir l'élément récent » et « Remplir »)
Parcourir…, Importer une image de référence…, PEC…, PEN…, Fiche de production (HTML)…, Exporter tous les formats…, Exporter des noms…, Imprimer la fiche…, Coller devant, Coller derrière, Coller sur place, Copier les réglages de point, Coller les réglages de point, Redéfinir les couleurs de l'illustration…, Démarrer Dictée…, Remplissage à motif, Couching, Points manuels, Ne pas broder, Répéter la transformation, Ajuster au cadre, Annuler les retouches de points, Diviser en colonnes, Séparer l'appliqué, Tout le tissu d'un coup, Pièce par pièce, Créer un motif…, Échantillons d'essai…, Décalage du tracé…, Ajouter un contour, Supprimer le contour, Vectoriser le contour, Réduire à la largeur du satin, Annuler le tracé transparent, Simplifier…, Arrondir les angles…, Inverser le sens, Nettoyer…, Réunir, Soustraire, Intersection, Exclure, Diviser, Détourage, Fusion, Recadrer, Contour, Soustraction arrière, Répéter Pathfinder, Distorsion manuelle…, Contraction et dilatation…, Hérissement…, Transformation…, Tremblement…, Torsion…, Zigzag…, Supprimer l'effet, Grouper, Dégrouper, Faire suivre le tracé au fil, Modifier le trajet du fil comme tracé, Effacer le trajet du fil, Simplifier le dessin…, Corriger les problèmes, Texte curviligne, MAJUSCULES, minuscules, Majuscule En Début De Mot, Tel que saisi, Gauche, Centre, Droite, Vectoriser, Convertir en texte, Taille réelle, Règles, Repères, Verrouiller les repères, Repères commentés, Direction des points modifiable, Connexions modifiables, Pouces, Points, Pixels, Points d'aiguille, Carte de densité, Ordre de broderie, Dock gauche, Panneaux, Réduire les panneaux en icônes, Réinitialiser les panneaux, Demander à l'agent…, Problèmes, Lettrage, Agent, Glossaire des outils, Contacter le support…

### Raccourcis et écarts
- Non posé : ⌘D « Répéter la transformation » (pris par « Dupliquer » dans la vue et « Ajouter aux favoris » dans le catalogue).
- Non posés par la conception : ⌘D Dupliquer et Suppr (gérés par la vue).
- Posés sur les actions de la page seulement (contexte « focus dans la page ») ; « Raccourcis clavier… » ⌘/, « Placer dans le Dock » ⌘M et « Envoyer à la machine… » ⌘↩ sont des commandes propres à l'Atelier (libellés différents des actions du catalogue qui les portent), donc les raccourcis personnalisés du registre `core.shortcuts` ne s'y appliquent pas.
- Actions du catalogue sans équivalent Atelier, masquées en mode Atelier : Dossiers, Grille, Dossier parent, panneaux gauche / droite, onglets, thèmes, taille par défaut, aperçu, Aide-mémoire, État de l'application.
