# BRIEF — Refonte UI de Broderie Catalogue (prototype React)

## 1. Contexte et limite Qt → prototype React
- **Broderie Catalogue** : application macOS de bureau en **PySide6 (Python/Qt)**. Elle catalogue des motifs de broderie machine (Bernina `.EXP` et autres formats), gère fils et bobines, et envoie des motifs à une machine Bernina via une clé **LILYGO T-Dongle S3** (USB + Wi-Fi).
- **Ce que Lovable construit** : un prototype React/Vite/Tailwind/shadcn **cliquable**, avec données fictives (`mock-data.ts`). C'est un **guide visuel et comportemental**, pas un remplacement du code.
- **Ce qui se passe ensuite** : transposition manuelle vers Qt (`ui/theme/tokens.py`, `ui/theme/apply.py`, QSS). Donc : tokens nommés et valeurs exactes, pas de dépendance à des effets impossibles en Qt (backdrop-blur massif, etc.).
- Le code Python du zip est en **lecture seule** (référence). Lovable ne peut pas l'exécuter. Aucun backend à inventer.
- Fenêtre de bureau, **1280×800 minimum**, pas de responsive mobile.

## 2. Direction artistique « Atelier Craft & Précision »
Interface **claire, sobre, jeune, aérée** (generous whitespace, clean visual hierarchy), inspirée macOS / Apple HIG.
- **Grille** modulable et aérée façon Eagle / FontBase : filtres rapides (favoris, tags, collections, « Vignette vide »), barre supérieure épurée, **inspecteur latéral non bloquant**.
- **Rigueur des états** façon GitLab Pajamas / Stripe : badges de statut, listes, panneaux de configuration (statuts de la clé, bobines).
- **Priorité visuelle absolue** aux vignettes de motifs et aux pastilles de fils ; l'UI autour reste discrète.
- Mots-clés d'intention : collapsible sections, scannable cards, compact density, clear empty states, instant search, combined filters, active filter pills, dynamic result counters, segmented control, subtle transitions, tactile toggles, animated checkmark on tag validation, clear status badges, non-intrusive warnings, device status indicator, safe-to-eject state, spool/thread swatch clarity, preset cards.
- **Mouvement** : transitions 100–200 ms, `transform`/`opacity` uniquement ; respecter `prefers-reduced-motion` (et le réglage « Réduire les animations »).

## 3. Identité
- **Logo** : logotype + icône d'app. Motif suggéré : aiguille / fil / cerceau. Lisible de 16 à 1024 px. Variantes clair/sombre. SVG.
- **Splashscreen** : logo + nom + statut de chargement discret **traduit**. ≤ 1,5 s, fondu vers l'app, **jamais bloquant**. Suit thème et langue.
- **Illustrations au trait** pour les états vides, thémables via `currentColor` / tokens :
  bibliothèque vide · aucun résultat · favoris vides · aucune collection · rien à broder · aucun envoi · clé non configurée · clé injoignable · carte de la clé vide · bobines vides.

## 4. Design system
Boutons (primaire / secondaire / fantôme / danger) · toggles · segmented controls · dropdowns · champ de recherche · pilules de filtre actif avec ✕ · badges et compteurs · onglets à barre glissante et badges numériques · cartes · tableaux/listes · toasts · bannières · dialogues · focus visible · cibles ≥ 30 px · `tabular-nums` pour tous les nombres.
Tout doit apparaître, avec ses états (repos, survol, actif, désactivé, focus, erreur), dans `/styleguide`.

## 5. Tokens des deux thèmes
Variables CSS sous `[data-theme="jour"]` et `[data-theme="nuit"]` ; Tailwind mappé dessus. Modes : `jour` (défaut), `nuit`, `auto` (`prefers-color-scheme`).
Noms : **« Atelier de jour » / Daylight Studio**, **« Atelier feutré » / Soft Night Studio**, **« Système » / System**.

| Token sémantique | Atelier de jour | Atelier feutré | Nom Qt existant |
|---|---|---|---|
| bg (fenêtre / grille) | `#F8F9FA` | `#16181D` | `left_b` |
| surface / card | `#FFFFFF` | `#1E2028` | `surface_raised` |
| panel (sidebar, inspecteur) | `#F2F3F5` | `#1A1C23` | `left_a`, `right_a` |
| bars | `#F2F3F5` | `#1A1C23` | `bar_a` |
| header | `#F8F9FA` | `#1E2028` | `bar_b` |
| popover / menu | `#FFFFFF` | `#23262F` | `right_b` |
| input | `#FFFFFF` | `#16181D` | `input_bg` |
| border (1 px) | `#E5E7EB` | `rgba(255,255,255,0.08)` (≈ `#2C2E35` opaque) | `border` |
| border-strong | `#D1D5DB` | `#3A3D46` | `border_strong` |
| text | `#1d1d1f` | `#e8e9ec` | `text` |
| text2 | `#5c6169` | `#a3a8b1` | `text2` |
| disabled | `#85858f` | `#7d828b` | `disabled` |
| control_border (≥ 3:1) | `#83838d` | `#80858f` | `control_border` |
| field (champ discret) | `#f2f2f4` | `#2a2d33` | `field` |
| hover | `#ebebef` | `#32353c` | `hover` |
| hover-strong | `#e0e0e6` | `#3b3f47` | `hover_strong` |
| selection | `#0f6e6b` | `#1f7f7a` | `selection` |
| selection-text | `#ffffff` | `#ffffff` | `selection_text` |
| selection-inactive | `#dcdfe0` | `#3a3e46` | `selection_inactive` |
| soft (élément sélectionné) | `#dff0ee` | `#1f3b3a` | `soft` |
| accent = focus (teal) | `#0f6e6b` | `#48b8b1` | `accent`, `focus` |
| danger / danger-soft | `#b42318` / `#fde8e6` | `#f2837a` / `#3d2325` | `danger`, `danger_soft` |
| success / success-soft | `#166534` / `#dcf3e3` | `#5fd38a` / `#1f3a2c` | `success`, `success_soft` |
| warning / warning-soft | `#8a4b08` / `#fbefd9` | `#e8b44a` / `#3a3020` | `warning`, `warning_soft` |
| heart (favori) | `#d6264a` | `#ff7a8c` | `heart` |
| badge / badge-text | `#ececf0` / `#4a4f57` | `#34373e` / `#c4c8cf` | `badge`, `badge_text` |
| handle (switch, curseur) | `#ffffff` | `#e8e9ec` | `handle` |
| shadow (base, alpha à l'usage) | `#101828` | `#000000` | `shadow` |

Règles :
- **Jamais `#000000` pur** (hors base d'ombre en alpha). Contraste texte ≥ 4.5:1, contrôles ≥ 3:1.
- **Surface neutre des vignettes**, **indépendante du thème** pour ne pas fausser les teintes : `paper` `#f4f4f6` (jour) / `#e6e6e2` (nuit) ; `paper_dark` `#3b3d42` pour les fils clairs (jaune, blanc) ; `paper_text` `#4a4a55`. Les pastilles de fil ont toujours un **fin contour neutre**.
- **Export PDF** toujours sur fond blanc : `#ffffff`, texte `#111827`, texte secondaire `#4b5563`, placeholder `#e5e7eb`.
- Pastilles de bibliothèque (identiques jour/nuit) : bleu `#3b82f6`, violet `#8b5cf6`, vert `#16a34a`, orange `#ea7a12`, rose `#e0457b`, gris `#6b7280`.
- Illustration machine (`art_body` / `art_top` / `art_line`) : jour `#fdfdfd` / `#e9e9ee` / `#9a9aa6` ; nuit `#e9e9ee` / `#cfcfd8` / `#70707c` (carrosserie reste claire en feutré).
- Source de vérité des valeurs : `ui/theme/tokens.py`.

## 6. Langue FR / EN
- `src/i18n/fr.ts` + `src/i18n/en.ts` ; clés **stables et hiérarchiques** (`nav.library`, `key.status.offline`…) ; interpolation `{n}` / `{name}` ; pluriels `one` / `other` ; hook `useT()` ; **aucune chaîne en dur** dans les composants.
- **Pluriel** : en FR, singulier si n ≤ 1 (0 et 1) ; en EN, singulier si n == 1.
- Sélecteurs dans **Paramètres › Général** : **Thème** (Atelier de jour / Atelier feutré / Système) et **Langue** (Automatique (système) / Français / English).
- Persistance `localStorage` : `theme_mode` (`auto|jour|nuit`), `ui_language` (`auto|fr|en`), mêmes valeurs que l'app. Bascule **immédiate**, splash compris.
- Anglais naturel d'atelier ; prévoir **+30 % de longueur** sans casser la mise en page.
- Note : dans l'app Qt actuelle, la langue s'applique au **redémarrage** ; la bascule à chaud est une cible future.
- Référence de départ : `seed-i18n.md`.

## 7. Inventaire des écrans

### 7.1 Fenêtre principale (3 colonnes)
**Gauche — Sidebar** : blocs **repliables, réordonnables, masquables** : Bibliothèque, Dossiers, Tags, Collections, Machine.
- En-tête **LibrarySwitcher** (bibliothèques séparées ; pastille bleu/violet/vert/orange/rose/gris).
- **MachineCard** (épinglable au-dessus du contenu) : illustration, statut, Réessayer, Configurer, Voir contenu, mode simulation, « Nouvelle clé… ».
- Liste Bibliothèque : Tous les motifs · Favoris · Récents · Alertes (compteur) · À convertir · Corrections (motifs hors cadre) · Bobines · « Configurer ma clé Bernina » · « Relais Wi-Fi USB » (Connecté / Non connecté). Périmètres supplémentaires : une collection ; « motifs comme celui-ci ».

**Centre (pile de vues)** : vide · grille / liste · arbre de dossiers · gestionnaire de bobines · contenu de la clé.
- **FilterBar** au-dessus ; **barre d'état** en bas (indexation annulable, « Version X disponible — Voir », mode simulation).
- **Tiroir Nuancier** (dock).

**Droite** : onglets **Propriétés | Favoris | Clé USB | Activité**, barre glissante, badges (« Activité · 3 »).
- « Clé USB » visible **seulement** si clé en ligne/occupée ou périmètre « clé ».
- L'overlay **Classement** remplace les onglets.

### 7.2 Carte de grille
- Contenu : vignette sur papier (rayon 10), titre, formats en capitales (**EXP d'abord**), dimensions « 82 × 60 mm », tailles de famille « 6X10 · 8X12 », badge « À convertir », statut INF, alertes (pastille n), cœur favori (animation « pop »).
- États : sélectionné · survol · aperçu indisponible · apparition en fondu · conversion (en file / jauge / tampon ✓ / erreur) · pivot par quarts de tour.
- Interactions : glisser vers Collection / Machine / Dossier ; zoom −/+ (⌘+ / ⌘−) ; **Espace = aperçu**, **⌘↩ = envoyer**.

### 7.3 FilterBar
Type de fichier · recherche « Rechercher… » (titre, notes, fichiers, tags ; texte **ou** visuel) · favoris seulement · rescan ⌘R · zoom · bascules de panneaux · **pilules actives ✕** (similaires, collection, tag) · compteur de résultats. Contextes : list / folders / empty / spools / key.

### 7.4 Dossiers, Tags, Collections
- **Dossiers** : arbre ; ajout ; retrait du catalogue **sans suppression** ; Finder ; multi-sélection.
- **Tags** : familles, couleur, compteur ; **auto-tag en pointillé** à valider ; « Sans tag » ; « À valider » → Classement.
- **Collections** : type `collection` | `projet` ; glisser pour ajouter ; renommer / supprimer.

### 7.5 Inspecteur — Propriétés
- **Vide** : « Sélectionnez un motif pour voir ses propriétés. »
- **1 motif** : aperçu (pivot) ; grille Fichier / Taille / Points / Couleurs / Formats (repliable) ; « Envoyer vers ma machine » (ou « Convertir en EXP puis envoyer ») ; source ; favori ; PDF ; **Tags** (chips, Tout confirmer, Passer) ; **Tailles (n)** et **Variantes (n)** ; **Notes** ; **Couleurs** (tableau Couleur / Nuancier / Fil ≈ ; corriger, réinitialiser ; bandeau « Couleurs approximatives »).
- **Multi** : « N sélectionnés », tags partiels, suggestions, « Ajouter à tous ».

### 7.6 Favoris
Mini-cartes avec **envoi rapide**.

### 7.7 Activité
- **À broder (n)** : réordonner, Ordre conseillé, Tout envoyer…, Vider ; résumé « a → b changements de fil » ; vide « Rien à broder pour l'instant ».
- **File d'attente** : annuler, jauge.
- **Derniers envois** : statuts En attente / Envoi en cours / Envoyé / Échec / Annulé / Résultat incertain ; suffixe « · simulation » ; recherche ; Tout vider ; vide « Aucun envoi dans cette session. »
- **Journal de broderie** : tissu, cerceau, photo, notes ; « Marquer comme brodé… ».

### 7.8 Clé USB (onglet + page contenu)
- États : `unconfigured` / `unknown` / `online` / `busy` / `offline` (« Non configurée », « Clé injoignable »). Signal Wi-Fi 3 niveaux ; veille / écran ; **bannière de mise à jour firmware**.
- Actions : Réveiller, Mettre en veille, Veille auto, Écran on/off, Identifier, Ouvrir le contenu, Redémarrer, **Vider la clé**, **Réinitialiser le Wi-Fi** (confirmations destructives).
- Présence du motif sur la clé (par motif). **Zone de dépôt** : « Glissez ici des fichiers .EXP, .INF ou .BMP ».
- **Page contenu** : renommer, supprimer, SHA-256, espace libre.
- **Écran physique de la clé** (160×80 px, firmware, voir `firmware/t-dongle-s3/BerninaKey/screen.cpp`) — à maquetter aussi, avec son reflet dans l'onglet Clé :

| Écran clé | Couleur bandeau | Texte | Quand |
|---|---|---|---|
| Ne pas retirer | rouge, texte blanc | « NE PAS RETIRER » + nom du fichier + % ; « Finalisation… » si USB détaché | envoi en cours / USB détaché |
| Prête | vert | « PRETE POUR LA MACHINE », nom du .EXP, « Libre … » | 30 s après réception |
| Pas de SD | rouge | « PAS DE SD », « Carte FAT32 (MBR) », « puis rebrancher » | carte absente |
| Mise à jour | magenta | « MISE A JOUR », % + barre, « Ne pas debrancher » | OTA en cours |
| Identification | blanc | « CETTE CLE », nom d'hôte `.local`, IP | action Identifier |
| Repos | — | pages : statut · motifs · réseau | idle |

  Texte de l'écran physique : ASCII sans accents (contrainte firmware). Dans l'onglet Clé : **indicateur safe-to-eject** (rouge « ne pas retirer » ↔ vert « prête »).

### 7.9 Énergie (Réglages › Clé)
- **Preset cards** : Réactif / Équilibré / Fraîcheur max / Personnalisé.
- Détail : veille, luminosité, tamisage, mode écran (Automatique / Toujours allumé / Éteint), CPU (160/240 MHz), Wi-Fi, puissance d'émission **8,5–19,5 dBm**, voyant.
- Hors-ligne : « Clé injoignable : les réglages seront lus à sa reconnexion. »

### 7.10 Bobines
- Page **commune à toutes les bibliothèques** : marque, réf, nom, couleur, note, favori, quantité, longueur, consommé ; tri ; vue liste / carré ; import avec compteurs ; avertissement si la bobine est utilisée.
- **Nuancier** par marque (liste / grille, texture de fil `assets/textures/thread.png`).
- **Liste de courses** : fils à acheter selon motifs et stock ; impression.

### 7.11 Envoi (dialogue)
- **4 étapes** : Cadre et couleurs | Fichiers | Envoi | Sur la machine.
- Tableau : Motif / Nom sur la machine / Taille / Action (envoyer, passer, autre taille, convertir, choisir, INF).
- Statuts : « Prête — {adresse · Mo libres} » · « Vérification de la clé… » · « Envoi bloqué : {raison} » · « Envoi en cours — ne débranchez pas la clé. » · « Vérification sur la clé… » · « Envoi interrompu : {erreur} ».

### 7.12 Autres vues
- **Aperçu grand format** (Espace, pivot) · **Doublons** · **Motifs similaires** (« Aucun motif ne ressemble à « X » ») · **Classement** (overlay : Valider et suivant, Tout valider, Passer) · **Export PDF** Fiche atelier et Liste de courses (fond blanc fixe).

### 7.13 Réglages (fenêtre)
Liste de sections + recherche « Rechercher un réglage » :
Général (Apparence/thème, Langue, tags auto) · Bibliothèques (dossiers, surveillance, sauvegardes, stockage) · Machine (profil, cerceaux) · Clé (liaison, Wi-Fi, énergie, actions, maintenance) · Bobines · Tags · Interface (densité, taille du texte, réduire les animations, infobulles, raccourcis) · Avancé (assistant, diagnostics, dépendances) · Changelog (`CHANGELOG.md` embarqué) · À propos (version, mises à jour).

### 7.14 Onboarding, assistants, système
- **Onboarding** : dépendances → dossiers → clé → Wi-Fi → résumé.
- **Assistant clé** 4 étapes : Logiciel | Wi-Fi | Liaison | Prête (instruction **BOOT**).
- Mises à jour (GitHub Releases), dépendances, **toasts**.

## 8. Règles métier à conserver
**Sélection et filtres**
- Sélection → inspecteur : 0 = vide, 1 = fiche, n = édition groupée. Entrer en Classement **vide la sélection**.
- Cliquer un tag / une famille / le classement ramène à « Tous les motifs » filtrés ; la vue Dossiers repasse en Grille.
- Filtres combinés en **ET** ; types en **OU** ; dossiers en **OU** ; tags en **ET**.
- Cartes quasi vides masquées par défaut ; fichiers absents exclus.

**Envoi**
- **Seul l'EXP est envoyable** ; sinon badge « À convertir » et action « Convertir en EXP puis envoyer ». « À convertir » **n'est pas une alerte**.
- **Un seul envoi à la fois** (« Un envoi est déjà en cours ») ; quitter pendant un envoi demande **Annuler et quitter / Continuer**.
- Nom sur la machine : **ASCII, 32 caractères max, `.EXP`** ; écrasement confirmé (« Fichier déjà sur la clé »).
- Vérification après envoi (SHA, taille) ; statut final `ok | failed | cancelled | unknown`.
- **Jamais « retirer »** pendant envoi / réattache ; après réception : « Prête pour la machine » **30 s**.
- Mode simulation : envois marqués simulés.

**Données**
- Bibliothèques séparées (**impossible de retirer la dernière**) ; bobines communes ; **longueur de fil = longueur cousue × 1,2**.
- Retirer un dossier ≠ supprimer les fichiers ; « Vider la clé » **efface réellement** la carte SD (confirmation).
- Couleurs d'origine peu fiable → « Couleurs approximatives » ; **correction manuelle prioritaire**.

**Préférences et accessibilité**
- Thème `auto|jour|nuit` persistant, `auto` suit le système ; papier des vignettes toujours clair.
- Langue `auto|fr|en` persistante ; pluriels.
- Libellés lecteur d'écran sur les cartes, navigation clavier des onglets, contrastes.

## 9. Données fictives
Voir `docs/lovable/mock-data.ts` (interfaces + exemples : motifs, bobines, collections, envois, file, journal, états de clé, préréglages, réglages, bibliothèques). Aucune donnée personnelle réelle.

## 10. Non-régression
- **Aucun** écran, flux, état, action, raccourci ou libellé ne disparaît.
- Tout nouveau libellé existe en **fr ET en**.
- Ne pas inventer de fonctionnalités backend.

## 11. Livrables attendus de Lovable
1. Prototype navigable couvrant **tous les écrans**, dans **2 thèmes × 2 langues**.
2. `tokens.json` final (2 thèmes).
3. SVG du logo (clair/sombre) + icône 1024.
4. SVG des illustrations d'états vides.
5. Page `/styleguide` : composants et états.
6. Captures par écran.
