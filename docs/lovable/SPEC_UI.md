# SPEC_UI — design Lovable à reprendre dans l'app Qt

Extrait du prototype Lovable (React + Tailwind v4, 14/12/2026) : bundles minifiés, attribution via `data-tsd-source`.
Unités : px CSS. Tailwind : pas de 4 px ; rayons sm 6, md 8, lg 10, xl 14. Polices : 13 px Lovable ≈ 13 pt Qt sur macOS.
**Règle** : on reprend le rendu, pas l'architecture ni les données factices (voir « Hors périmètre » en bas).

## Global
- Typo : corps 13 ; titre de page 22 semibold (tracking −0.025em) ; titres de dialogue Envoi/PDF 20 ; splash 24 ; titres de section 18 semibold ; titre de nav Paramètres 15 ; marque 13,5 ; lignes de nav 12,5 ; légendes 11–11,5 ; en-têtes de section 10,5–11 MAJUSCULES semibold espacées (0,08–0,09em) ; micro 9,5–10. Graisses 400/500/600/700. Chiffres tabulaires partout.
- Ombres : `card` = `0 1 2 #1018280d, 0 1 3 #1018280f` ; `pop` = `0 8 24 #1018281f, 0 2 6 #1018280f`.
- Focus : contour 2 px `focus`, décalé de 2 px.
- Fenêtre min 1280×800. Bibliothèque : bleu #3b82f6, rose #e0457b, gris #6b7280, vert #16a34a, orange #ea7a12, violet #8b5cf6.

### Jetons (jour / nuit)
| Lovable | jour | nuit | tokens.py |
|---|---|---|---|
| bg | #f8f9fa | #16181d | left_b |
| card | #fff | #1e2028 | surface_raised |
| panel / bars | #f2f3f5 | #1a1c23 | left_a / right_a / bar_a |
| header | #f8f9fa | #1e2028 | bar_b |
| popover | #fff | #23262f | right_b |
| input-bg | #fff | #16181d | input_bg |
| border | #e5e7eb | #ffffff14 (≈ #2a2c31 opaque) | border |
| border-strong | #d1d5db | #3a3d46 | border_strong |
| text / text2 | #1d1d1f / #5c6169 | #e8e9ec / #a3a8b1 | text / text2 |
| disabled | #85858f | #7d828b | disabled |
| control-border | #83838d | #80858f | control_border |
| field | #f2f2f4 | #2a2d33 | field |
| hover / hover-strong | #ebebef / #e0e0e6 | #32353c / #3b3f47 | hover / hover_strong |
| accent = focus | #0f6e6b | #48b8b1 | accent / focus |
| selection | #0f6e6b | #1f7f7a | selection |
| soft | #dff0ee | #1f3b3a | soft |
| danger (+soft) | #b42318 / #fde8e6 | #f2837a / #3d2325 | danger / danger_soft |
| success (+soft) | #166534 / #dcf3e3 | #5fd38a / #1f3a2c | success / success_soft |
| warning (+soft) | #8a4b08 / #fbefd9 | #e8b44a / #3a3020 | warning / warning_soft |
| heart | #d6264a | #ff7a8c | heart |
| badge / badge-text | #ececf0 / #4a4f57 | #34373e / #c4c8cf | badge / badge_text |
| paper | #f4f4f6 | #e6e6e2 | paper |

### Mouvement
- Transition par défaut 150 ms `cubic-bezier(.4,0,.2,1)` ; « réduire les animations » → durées nulles.
- `pop` : échelle 1 → 1,28 (40 %) → 1, 180 ms ease-out (cœur favori, confirmation de tag).
- `spin` : rotation 360° 1 s linéaire en boucle (Réanalyser, chargement). `pulse` : opacité 1 → 0,5 → 1, 2 s (point d'état).
- Dialogues : voile noir 80 % en fondu ; contenu fondu + zoom 95 → 100 %, 200 ms. Menus : fondu + zoom 95 % + glissement 8 px, 150 ms.
- Tiroir (Nuancier) : glisse depuis le bas, 500 ms ouverture / 300 ms fermeture, ease-in-out. Accordéons : 200 ms ease-out.
- Boutons : `active` échelle 0,98 ; survol primaire `brightness 110 %`.

### Bouton maison
Rayon 8, medium, gap 6. md : hauteur 32, padding 0 14, 13 ; sm : hauteur 30, padding 0 10, 12. Variantes : primary (accent, texte on-accent), secondary (card + border-strong, survol hover, appui hover-strong), ghost (survol hover), danger. Désactivé : fond field, texte disabled.

## Marque
- **Logo** : `assets/branding/logo-mark.svg` (viewBox 64 ; lame gauche texte, lame droite text2, aiguille accent) → `illustrations.logo(largeur, jetons)`. Défaut 32 px.
- **Wordmark** : logo + « Broderie » semibold + « Catalogue » text2 normal, taille texte = 0,6 × logo, gap 10.
- **Splash** : fond bg, gap 20, centré : logo 88 ; « Broderie Catalogue » 24 semibold ; « Chargement de la bibliothèque… » 11 text2 (marge haute 8) ; piste 2×128 px rayon plein fond hover, barre 1/3 accent qui défile (translateX −100 % → 300 %, 1,2 s ease-in-out, boucle). Fondu de sortie 200 ms à 1,2 s ; terminé à 1,45 s.
- **Illustrations** : `assets/illustrations/*.svg` (96×96, trait currentColor 1,6, tirets 3 4) : library, no-results, no-favorites, no-collections, nothing-to-embroider, no-sends, key-unconfigured, key-offline, key-card-empty, no-spools. Affichées en couleur `disabled` à 72–92 px.

## Composants de base
- **StatusBadge** : pilule hauteur 22, padding 0 8, 11,5 medium, point optionnel 6 px (pulse possible). Tons : neutral `badge`, accent `soft`+accent, success/warning/danger `*-soft` + couleur.
- **CountBadge** : pilule hauteur 18, min-largeur 18, padding 0 6, 11 semibold tabulaire.
- **FilterPill** : pilule hauteur 26, bord accent 30 %, fond soft, texte accent 12, bouton × rond 22 (survol accent 15 %).
- **Banner** : min-hauteur 40, rayon 10, padding 8 12, gap 10, 13. Icône 16 : info (soft, icône accent), success (circle-check), warning (triangle-alert), danger (circle-x) sur fond `*-soft`. Action optionnelle à droite.
- **NavRow** : hauteur 30, rayon 8, padding 0 8, gap 8, 12,5 ; icône 16 ; libellé élidé ; CountBadge à droite. Active : fond soft, texte accent medium (badge accent). Repos : text2, survol hover + texte. Variante bordure pointillée.
- **SegmentedControl** : hauteur 32, rayon 10, fond field, padding 2 ; segments rayon 8, padding 0 12, 12 medium ; actif : fond card + ombre card (nuit : hover-strong).
- **FamilyIcon** : icône 14 text2 (tag, flower-2, type, gift, paw-print, tree-pine, star, heart, shapes, baby, sparkles).

## Fenêtre principale
- `[Barre latérale 232] | [centre] | [Inspecteur 304]` (Qt : on garde les splitters, ces valeurs = largeurs par défaut).
- Centre : FilterBar, puis grille (ou page Relais), puis barre d'état.
- En-tête de grille (padding 20 24 4) : nom de bibliothèque 11 text2 ; titre 22 (portée / dossier / tag / collection) ; « N sélectionné(s) » à droite.
- Grille : gap 16, padding 20 24, colonnes min 200 × zoom. Vue liste : lignes de 64 sur fond card, ombre card, extrémités rayon 10 ; sélection soft + accent.
- État vide : illustration no-results 92, « Aucun résultat », « Essayez d'autres mots-clés ou retirez des filtres. », bouton secondaire « Tout effacer ».

### Barre latérale (AppSidebar)
- Fond panel, filet droit.
- Haut (padding 8) : sélecteur de bibliothèque hauteur 52, rayon 14, padding 0 8, gap 10, survol hover : logo 30 avec pastille couleur de bibliothèque 10 px (bord 2 px panel) en bas à droite ; « Broderie **Catalogue** » 13,5 ; « nom · nombre » 11 text2 ; chevron-down qui pivote de 180° à l'ouverture. Bouton « … » 30 px (personnaliser la barre).
- Sections (padding 0 8 8) : en-tête hauteur 28, 10,5 MAJUSCULES espacées text2, chevron de repli ; poignée de déplacement visible au survol.
- Bibliothèque : Tous les motifs, Bobines, Relais Wi-Fi USB (point vert d'état à droite), Favoris, Récents, Alertes, À convertir, Corrections. Puis Dossiers, Tags, Collections.
- Pied machine (filet haut, padding 8) : en-tête + bouton réglages ; carte (rayon 10, bordure, fond card, ombre card, padding 10) : tuile soft 36 px icône clé accent, « ● Clé en ligne », « 7,3 Go libres sur 7,6 Go » 10,5, signal 4 barres de 3 px (hauteurs 5/8/11/14, actives accent). Ligne interrupteur « Mode simulation » (30), NavRow « Configurer ma clé Bernina ».

### FilterBar
- Fond header, filet bas.
- Ligne 1 (hauteur 52, padding 0 16, gap 8) : panneau gauche ; recherche (min 180, flexible, hauteur 32, rayon 10, bord control-border, loupe, « Rechercher… », focus bord accent + halo accent 20 %, bouton ×) ; menu Type de fichier (max 142) ; bascule cœur (primaire si active) ; bascule « Vignette vide » ; Réanalyser (icône qui tourne pendant l'indexation) ; séparateur 1×20 ; groupe zoom (fond field, rayon 10, padding 2 : −, « 100 % » 10, +, boutons 24) ; segment Grille/Liste ; panneau droit ; séparateur ; Paramètres.
- Ligne 2 (min 36, padding 0 16 8, gap 6, défilement horizontal) : « N motifs » 11,5 ; FilterPills ; bouton ghost « Tout effacer » (26) — ou « ✓ Bibliothèque à jour » en disabled sans filtre.

### PatternCard (grille)
- Carte rayon 14, bordure, fond card, padding 8, ombre card ; survol : monte de 2 px + ombre pop (150 ms). Sélection : bordure selection + anneau 2 px selection 25 %.
- Vignette 4:3 rayon 10 sur paper (paper_dark si toutes les couleurs sont claires). Bouton cœur rond 30 en haut à droite (fond card 85 %, ombre card), animation pop à chaque bascule ; plein = heart. Pastille d'alertes (warning) en haut à gauche.
- Corps (padding 8 4 0) : titre 13 semibold élidé ; zoom ≥ 0,8 : formats (EXP d'abord, « · ») et « L × H mm » ; zoom ≥ 1 : 6 pastilles de couleur 12 px (10 si zoom ≥ 1,4) + badge « À convertir » ; zoom ≥ 1,4 : « dossier · N pts · N col. ».

### Barre d'état
Hauteur 28, gap 12, filet haut, fond bars, padding 0 12, 11 text2 : spinner + « Indexation · n sur N » / coche + « Bibliothèque à jour » ; « Annuler » pendant l'indexation ; séparateur ; lien accent de mise à jour (survol soft) ; pilule « Mode simulation » à droite.

## Inspecteur
- Fond panel, filet gauche. En-tête hauteur 52 padding 0 16 filet bas : « Propriétés » 13 semibold + pilule « N sélectionné ».
- Vide : illustration no-results 72 + « Sélectionnez un motif pour voir ses propriétés. » 12 text2.
- Motif (padding 0 16 20) : vignette + bouton rond 30 « pivoter » (90° par clic, 200 ms) ; titre 18 + cœur ; bannières warning des alertes ; carte de faits (grille 2 colonnes, gap 12×16, rayon 10, fond card, padding 12, 11, ombre card) : Fichier, Taille, Points, Changements de fil, Poids, INF (fiable/partiel/invalide en success/warning/danger) ; bouton primaire pleine largeur « Envoyer vers ma machine » (ou « Convertir en EXP puis envoyer ») ; rangée 2 colonnes PDF / Favori ; Source, Ajouté le.
- Sections repliables (filet haut, padding 12 0, en-tête 28, 12 semibold, chevron, « (n) ») : Formats (fermée), Tags, Tailles, Variantes, Notes (zone ≥ 76, « Enregistrer » inactif tant que rien ne change), Couleurs (tableau 10,5 Couleur / Nuancier / Fil ≈, crayon « Corriger la couleur », « Réinitialiser les couleurs », bannière couleurs approximatives).
- Puces de tag : pilule hauteur 28, bordure, padding 0 8, 11 ; pointillés si non confirmée (clic = confirmer, icône check-check en pop) ; « Tout confirmer », « Passer ».
- Multi-sélection : 3 vignettes empilées, « N sélectionnés », aide, liste des titres, Tags communs / présents sur certains / suggestions, « Ajouter à tous ».

## Panneaux et dialogues
- **TagsPanel** : lignes 28 rayon 8 padding 0 8, 12,5, gap 8, style actif NavRow. Familles : chevron, FamilyIcon, nom, compteur. Tags (retrait 24) : pastille 10, nom, CountBadge ; suggestion non confirmée : préfixe « ✦ » + bordure pointillée. Séparateur, « Sans tag », « À valider » (pointillé), boutons ghost 28 « + Tag », « Famille ». Cible de dépôt : anneau 2 px accent intérieur. Menu contextuel : couleur en grille de 8 ronds 24.
- **SendDialog** (max 760, rayon 14) : en-tête padding 20 24, titre 20 + description ; stepper 4 colonnes fond panel padding 12 16 (Cadre et couleurs › Fichiers › Envoi › Sur la machine ; pastille 20 : actuelle primaire, faite success-soft + coche, à venir badge ; libellés masqués sous 700). Étape 1 : cadre (select 36), bannière si trop grand, couleurs en lignes de 40 (n°, pastille 18, nom, points). Étape 2 : tableau Motif / Nom sur la machine (champ mono 11) / Taille / Action. Étape 3 : cercle success 56 icône clé « Prête — ip · n Mo libres » ; envoi : spinner 40, « Envoi en cours — ne débranchez pas la clé. », barre 6 px (transition largeur 200 ms) ; échec : cercle danger. Étape 4 : cercle 64 coche/alerte, titre 20, pilule « Prête pour la machine ». Pied fond panel padding 16 24.
- **Paramètres** (880×620) : nav 220 fond panel padding 8 (titre 15, recherche 32, NavRows : Général, Bibliothèques, Machine, Clé, Bobines, Tags, Interface, Avancé, À propos) ; page : en-tête padding 16 24 (titre 18, description, ghost « Rétablir cette page ») ; corps padding 20 24 ; groupes : titre 11 MAJUSCULES au-dessus d'une carte rayon 10 bordée fond card avec séparateurs ; lignes min 44 padding 8 12 gap 16, libellé 13, aide 11.
- **Bobines** (980×680) : en-tête titre + « N bobines · stock commun… » ; barre d'outils padding 12 24 : recherche 208, marque, segments Trier par (Marque/Nom/Teinte) et Affichage (Rectangles/Carrés), curseur taille (0,8–1,3), « Liste de courses », primaire « + Ajouter une bobine… » ; ajout rapide (marque + code + « + », 32). Tuiles 150 (rect) / 104 (carré) × taille, rayures de fil (gradient 100°), cœur, nom 12, « marque réf » 10,5, ×qté, mètres, alerte stock bas, « À acheter » danger, opacité 60 % si qté 0. Pied 40 fond panel « Ouvrir le nuancier ». Vide : no-spools 80.
- **Fiche bobine** (max 520) : carré couleur 96 rayon 14 ; Marque / Référence / Nom ; HEX + copier ; Équivalences (ΔE) ; Stock (stepper, longueurs, total) ; Annuler / Enregistrer.
- **Nuancier** (tiroir bas 440, padding 20, gap 12) : titre + « N nuanciers embarqués » ; barre : nuancier, recherche 192 « Numéro ou nom », 7 pastilles de teinte 24 (bord accent si active), grille/liste ; cellules min 64 rayon 10 bordure padding 4, pastille 40 texturée, réf, « En stock » ; fiche 260 rayon 10 bordure fond card padding 12 : pastille 64, réf, nom · DMC, copier Réf./HEX, ajouter/retirer du stock, « Couleurs proches » (4, ΔE). Vide : « Choisissez une couleur pour voir sa fiche. »
- **Liste de courses** (760×680) : sous-titre « Fils nécessaires pour N motifs · … » ; StatusBadge warning « N bobines à acheter » / success « Tout est en stock » ; Copier, CSV, PDF ; feuille blanche padding 20 rayon 10 ; groupes Manquants / En stock / À choisir, tableaux 11,5 Couleur / Référence / Besoin / Disponible / À acheter.
- **Relais Wi-Fi USB** : en-tête padding 16 24 filet bas : tuile soft 40 rayon 14 icône wifi, titre 22, ligne d'état (StatusBadge, IP, « n fichiers · n Mo utilisés · n Go libres », micrologiciel) ; actions Rafraîchir (tourne), Renommer, Supprimer (danger), Redémarrer ; bannière info « Micrologiciel x disponible » + « Mettre à jour » ; zone de dépôt marge 24 rayon 14 pointillés (survol de dépôt : bord accent, fond soft) ; tuiles min 150 × zoom rayon 14 bordure padding 8 (sélection anneau, récent bord accent), nom mono 11,5, badges INF/BMP, taille ko. Vide : « La clé est vide. »
- **Classement / À valider** (860×620) : en-tête sparkles + titre + sous-titre ; file 230 filet droit (vignette 32, titre, nombre) ; détail padding 24 : vignette 112, titre, tags existants, « Tags proposés » en cartes rayon 10 pointillées fond card padding 10 12 (famille › ✦ tag, puces « Nouveau tag/famille », raison, refuser × / accepter ✓) ; pied fond panel padding 12 24 : « N motifs restants », Relancer, Passer, « Tout valider », primaire « Valider et suivant ».

## Hors périmètre
Données factices et simulations `setTimeout` ; page `/styleguide` ; bandeau « Version 2.4 » ; service IA du dialogue À valider ; largeurs fixes non redimensionnables ; dialogue d'aperçu PDF (inexistant côté Qt) ; bug Lovable `nav.simulated`.
