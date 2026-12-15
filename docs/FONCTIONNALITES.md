# Fonctionnalités

Guide complet de Broderie Catalogue. Les menus, onglets et libellés suivent ceux de l'app. ⌘ désigne
la touche Commande, ⌥ Option, ⌃ Contrôle et ⇧ Majuscule.

Sommaire :
1. [Vue d'ensemble de la fenêtre](#1-vue-densemble-de-la-fenêtre)
2. [Catalogue et indexation](#2-catalogue-et-indexation)
3. [Grille, aperçu et variantes](#3-grille-aperçu-et-variantes)
4. [Recherche, filtres et tags](#4-recherche-filtres-et-tags)
5. [Favoris, Propriétés et Activité](#5-favoris-propriétés-et-activité)
6. [Bobines et Nuancier](#6-bobines-et-nuancier)
7. [Cerceaux, alertes, corrections et orientation](#7-cerceaux-alertes-corrections-et-orientation)
8. [Conversion en EXP](#8-conversion-en-exp)
9. [Envoi vers la machine](#9-envoi-vers-la-machine)
10. [Mode simulation](#10-mode-simulation)
11. [Impression, partage et export](#11-impression-partage-et-export)
12. [Sauvegardes et mises à jour](#12-sauvegardes-et-mises-à-jour)
13. [Apparence, accessibilité et notifications](#13-apparence-accessibilité-et-notifications)
14. [Assistant de premier lancement](#assistant-de-premier-lancement)
15. [Paramètres](#15-paramètres)
16. [Raccourcis clavier](#16-raccourcis-clavier)
17. [Outils en ligne de commande](#17-outils-en-ligne-de-commande)
18. [Limites actuelles](#18-limites-actuelles)

---

## 1. Vue d'ensemble de la fenêtre

- **Panneau gauche** : sélecteur de bibliothèque, puis les blocs **Machine**, **Bibliothèque**,
  **Collections**, **Dossiers** et **Tags**.
  - Un clic sur le titre d'un bloc le replie. « … » le masque. **Paramètres > Interface** réaffiche tout.
  - Pour changer l'ordre des blocs, faites un clic droit sur un titre puis **Réorganiser…**.
- **Barre supérieure** : titre, pastille « Simulation » si ce mode est actif, bouton Paramètres.
- **Barre de la grille** : panneau gauche, filtre de type, recherche, curseur de taille des vignettes
  (− / +), actualiser, panneau droit.
- **Centre** : la grille des motifs, la vue Dossiers ou la page Bobines.
- **Panneau droit** : les onglets **Propriétés** (⌥⌘1), **Favoris** (⌥⌘2), **Clé USB** et **Activité** (⌥⌘3).
  - **Clé USB** n'apparaît que si la clé est détectée.
  - Sur la page **Relais Wi-Fi USB**, Favoris et Activité sont masqués et Clé USB s'ouvre par défaut.
  - Un clic sur une vignette ouvre Propriétés ; la roue crantée du bloc **Machine** ouvre Clé USB.
- **Barre d'état** : progression de l'indexation (avec Annuler) et annonce d'une mise à jour.

## 2. Catalogue et indexation

### Principe

L'app **ne modifie jamais vos dossiers sources**. Elle ne renomme, ne déplace et ne supprime rien.
Toute l'organisation (tags, favoris, notes, couleurs) vit dans sa propre base SQLite. Un garde-fou
(`core/source_guard.py`) refuse toute écriture dans un dossier source. Seule exception, voulue : la
[conversion en EXP](#8-conversion-en-exp).

### Ajouter et retirer des dossiers

- **Ajouter un dossier** :
  - **Fichier > Ajouter un dossier** (⌘O) ;
  - **Paramètres > Bibliothèques > Ajouter…** ;
  - ou **glisser-déposer** des dossiers du Finder sur la fenêtre.
- **Retirer un dossier** : **Fichier > Retirer le dossier**, ou clic droit sur le dossier. Ses fichiers
  restent sur le disque.
- Le clic droit sur un dossier propose aussi **Afficher dans le Finder**.

### Rescanner

- **Rescanner** (⌘R) indexe ce qui a changé.
- **Tout rescanner** (⌥⌘R) réanalyse tous les fichiers.
- La progression s'affiche dans la barre d'état. Le bouton **Annuler** arrête l'indexation.

### Surveillance des dossiers

**Paramètres > Bibliothèques > Surveiller les dossiers sources** est activé par défaut.
- Les nouveaux motifs sont indexés tout seuls, une fois leur copie terminée.
- Avec beaucoup de dossiers, la surveillance en direct laisse la place à une vérification périodique.
- La surveillance attend pendant un envoi, une conversion ou une autre indexation.

### Plusieurs bibliothèques

Le sélecteur en haut du panneau gauche gère plusieurs catalogues indépendants.
- **Créer une bibliothèque…** crée un dossier `<nom>.broderielib`.
- Chaque bibliothèque peut être **renommée**, recevoir une **icône**, être **affichée dans le Finder**
  ou **retirée de la liste**. La retirer ne supprime aucun fichier.
- **Vider le cache et recharger** (Paramètres > Bibliothèques) reconstruit les vignettes.

### Doublons et fusion

**Rechercher les doublons…** (menu **Motif** ou clic droit) ouvre la liste des doublons à fusionner.
- Une fusion ne modifie **jamais les fichiers sources** : elle est logique, dans la base de l'app, par sha256.
- Elle est **annulable**.

## 3. Grille, aperçu et variantes

### Vues

- **Grille** (⌘2) : une carte par motif.
- **Dossiers** (⌘1) : navigation dans l'arborescence, avec un fil d'Ariane.
  - **Dossier parent** : ⌘↑.
  - **Entrer dans le dossier** : Entrée ou ⌘↓.

### Taille des vignettes

De 96 à 360 px, 160 px par défaut. Plusieurs façons de la changer :
- le curseur ou les boutons − / + ;
- ⌘+ / ⌘− / ⌘0 ;
- ⌘ + molette ;
- le pincement sur le trackpad.

### Cartes

- Une carte regroupe **tous les formats d'un même motif**. Des badges indiquent les formats.
- Le badge **« À convertir »** signale un motif sans EXP. La clé n'accepte que l'EXP.
- L'état de la palette `.INF` est affiché : présente, incomplète ou illisible.
- Une bulle d'alerte détaille les problèmes. Elle peut proposer **Convertir en EXP**.
- Les cartes dont aucune variante n'est lisible sont masquées.

### Regroupement des variantes

Le regroupement est calculé après chaque analyse (`core/grouping.py`).
- Chaque EXP est le **chef** de sa carte.
- Les autres formats le rejoignent si le **nom** et les **dimensions** concordent. Le suffixe `-EXP` est ignoré.
- L'aperçu vient du format qui contient des couleurs. À défaut, d'une image. À défaut, du tracé de l'EXP.
- Les filtres retiennent une carte dès qu'une de ses variantes correspond.
- Favoris, tags et notes valent pour toute la carte.

### Familles de tailles

L'app reconnaît dans les noms de fichiers les tailles d'un même motif :
- cerceau en pouces (`6X10`) ;
- hauteur (`h93mm`) ;
- dimensions (`52x83` en mm, `10 x 10` en cm) ;
- mots comme `lg`, `med`, `sml` ou `mini`, retenus seulement si un fichier voisin porte un autre mot de taille.

Une famille apparaît à trois endroits :
- dans **Propriétés**, sous forme de liste ;
- dans l'aperçu, avec un sélecteur ;
- dans le clic droit, avec le sous-menu **Envoyer en ▸**.

### Grand aperçu

Pour l'ouvrir : **Espace**, double-clic, ou menu **Motif** ou **Présentation**.

- **Naviguer** :
  - ← → ↑ ↓ : motif voisin ;
  - Page préc. et Page suiv. : taille voisine de la famille ;
  - Espace : ferme l'aperçu.
- **Boutons** : **Voir la source**, **Envoyer vers ma machine** (un bouton par taille), **Fermer**.
- **Ajuster chaque taille au cadre** : décochée, les petites tailles sont montrées à l'échelle de la plus
  grande, pour comparer.
- **Rotation** : voir [Orientation](#orientation).

### Glisser-déposer

Un motif glissé sur le bloc **Machine** lance l'envoi. Le dialogue d'envoi s'ouvre toujours dans ce cas.

### Motifs comme celui-ci

Depuis le menu **Motif** ou le clic droit, **Motifs comme celui-ci** cherche les motifs qui ressemblent à la
sélection dans **toute la bibliothèque**, pas seulement dans la grille affichée. Il réutilise les empreintes
visuelles déjà calculées pendant l'indexation.

## 4. Recherche, filtres et tags

### Recherche

**⌘F** donne le focus à la recherche. **⇧⌘F** efface tous les filtres.
- La recherche porte sur le titre, les notes, le nom de fichier et les tags.
- Plusieurs mots se combinent en ET : un motif doit contenir tous les mots.
- **Recherche visuelle** : si un mot correspond au vocabulaire de reconnaissance d'images, l'app ajoute
  aux résultats les motifs qui *ressemblent* à ce mot.

### Filtre de type

La liste déroulante de la barre de grille propose les formats présents. Plusieurs formats cochés se
combinent en OU : un motif s'affiche s'il a l'un d'eux.

### Bloc Bibliothèque

- **Tous les motifs**
- **Bobines** : ouvre la page des bobines.
- **Relais Wi-Fi USB** (visible quand une clé est configurée) : page du contenu de la clé, dans la zone centrale.
  - Sa ligne affiche **Connecté** ou **Non connecté**. La page donne aussi l'état du lien (connectée, hors ligne,
    simulation), l'adresse et l'espace libre.
  - Contenu de la carte en **vignettes**, une par motif (le .EXP et ses compagnons .INF/.BMP, badges « INF » /
    « BMP » et taille cumulée). La vignette vient du catalogue (motif retrouvé par empreinte puis par nom), sinon
    un pictogramme ; les motifs qui viennent d'être envoyés ont un contour accent. Sélection multiple, menu
    contextuel ; **Actualiser**, **Supprimer…** (le groupe entier, fichiers listés dans la confirmation),
    **Renommer…** (ou double-clic : l'extension est gardée, le .INF et le .BMP du motif suivent) et
    **Redémarrer la clé…**. Renommer et redémarrer demandent le logiciel 1.3.0 de la clé (sinon grisés, avec
    une info-bulle). Une lecture qui échoue sur un délai dépassé est relancée une fois automatiquement.
  - Pendant un envoi (dépôt du Finder ou envoi depuis le catalogue), les fichiers en cours apparaissent en tuiles
    provisoires voilées (« En attente », « Envoi… 42 % »), remplacées par les vraies tuiles à la fin.
  - Un .EXP hors catalogue est téléchargé en arrière-plan (un à la fois) pour dessiner sa vignette, aux couleurs de
    son .INF s'il existe ; mis en cache sur le Mac, jamais retéléchargé. Demande le logiciel 1.4.0 de la clé
    (sinon pictogramme).
  - Glisser des fichiers .EXP, .INF ou .BMP du Finder sur la page les envoie (avertissement « Transfert libre »,
    avec **L'envoyer avec sécurité** pour un motif du catalogue).
  - Pendant le dépôt : barre de progression en octets et « Envoi 2/5 : NOM.EXP — 34 % », bouton **Annuler** ;
    Actualiser, Supprimer, un nouveau dépôt et **Envoyer** (qui en donne la raison) attendent la fin. Un envoi
    annulé ne laisse pas de fichier à moitié écrit (la clé n'enregistre un fichier qu'une fois reçu en entier).
  - Sans clé ou clé injoignable : la page le dit, avec **Réessayer**, **Configurer le lien…** ou
    **Configurer une nouvelle clé…** ; elle se met à jour seule quand la clé redevient joignable.
  - **Onglet « Clé USB »** (panneau droit, visible si la clé est détectée) : état (connexion, firmware, veille,
    stockage et nombre de motifs), **Ouvrir le contenu**, **Actualiser**, **Réveiller**, **Mettre en veille**,
    **Veille automatique après** (30 s à 10 min ; choisir un délai met aussi la clé en veille tout de suite),
    **Redémarrer la clé**, **Vider la clé…** (efface tous les motifs, confirmation), **Réinitialiser le Wi-Fi…**
    (la clé oublie le réseau et repasse en point d'accès, fichiers conservés) et **Configurer le Wi-Fi…**.
    Ces actions sont les mêmes que dans **Paramètres > Clé** et une seule opération tourne à la fois. Elles demandent
    un firmware récent (sinon : « Mettez à jour le firmware ») et sont grisées pendant un envoi ou sans clé joignable.
- **Favoris**
- **Récents**
- **Alertes** : motifs à problème, avec un compteur.
- **À convertir** : motifs sans EXP.
- **Corrections** : motifs qui ne tiennent dans aucun cerceau.

Dans le bloc **Dossiers**, ⌘-clic sur plusieurs dossiers les affiche ensemble.

### Tags et familles

Les tags se rangent dans des **familles** repliables. Le bloc Tags se pilote ainsi :
- **Clic sur un tag** : filtre la grille.
- **Clic sur une famille** : filtre sur au moins un des tags de la famille.
- **Glisser** :
  - un tag sur une famille : le range dans la famille ;
  - un tag sur un autre tag : les fusionne, avec confirmation ;
  - une famille : change son ordre.
- **Double-clic** : renomme.
- **Clic droit** : Nouveau tag, Nouvelle famille, Renommer, Couleur, Déplacer vers ▸, Fusionner dans…,
  Monter / Descendre, Supprimer, Afficher les familles et tags vides.

### Collections et projets

Les **collections** sont des regroupements nommés de motifs, sans toucher aux dossiers ni aux tags.
- Le bloc **Collections** du panneau gauche liste les collections.
- **Motif > Ajouter à une collection** (ou le clic droit) ajoute la sélection ; le menu reflète les collections
  déjà présentes.

### Mode classement

Les entrées **Sans tag** et **À valider**, en bas du bloc Tags, ouvrent un mode de travail en série.
Dessous, **Vignette vide** (affichée s'il y en a) regroupe les motifs vides ou presque, retirés de toutes
les autres vues de la grille (Tous les motifs, favoris, alertes, filtre par dossier, tags) et de leurs
compteurs ; seule la présentation « par dossiers », miroir fichier par fichier du disque, les montre encore :
- fichier lu avec moins de 30 points cousus ;
- fichier sans aucun point cousu (« Aucun point cousu dans ce fichier. ») ;
- une seule variante pleine (30 points ou plus, ou pas encore analysée) suffit à garder le motif dans la grille.
- Une barre fixe compte les motifs restants.
- **Valider et suivant** ou **Tout valider** : ⌥↩.
- Dans **Sans tag**, des boutons en un clic ajoutent les styles courants : Typographie, Forme
  géométrique, Motif décoratif, Ornements.

### Tags automatiques

L'app propose des tags à partir de deux sources :
- le **nom du fichier** ;
- une **reconnaissance d'images** (modèle SigLIP quantifié, embarqué, 100 % local, rien n'est envoyé sur Internet).

Leur comportement :
- Un tag proposé porte une pastille ✦ à contour pointillé. Au survol, ✓ le confirme et × le refuse.
  **Tout confirmer** se trouve dans Propriétés.
- Un tag refusé n'est **jamais reproposé**.
- Aucun tag n'est inventé hors du dictionnaire.
- Les motifs abstraits (dentelle, cadre, mandala, lettres) ne reçoivent pas de tag visuel. Les lettres
  sont reconnues par leur nom de fichier.
- L'analyse se lance après chaque indexation. Elle peut être annulée et ne tourne jamais pendant une
  indexation ou une conversion.

Réglages dans **Paramètres > Tags** :
- activer ou désactiver l'analyse ;
- sensibilité : Prudente, Normale ou Large ;
- **Rescanner** ;
- **Effacer les tags auto non confirmés** ;
- **Activité de l'analyse** : motif en cours et historique.

## 5. Favoris, Propriétés et Activité

### Favoris

**⌘D** ajoute le motif aux favoris ou l'en retire. On peut aussi passer par le clic droit ou le bouton
de Propriétés. L'onglet **Favoris** (⌥⌘2) ne dépend pas des filtres et affiche jusqu'à 500 motifs.

### Propriétés (⌥⌘1)

- **Contenu** :
  - tailles et variantes du motif ;
  - notes libres ;
  - tags ;
  - document PDF associé, s'il existe.
- **Tableau des couleurs** : colonnes Couleur, Nuancier et Fil ≈.
  - Double-clic sur une couleur : la corriger.
  - **Réinitialiser les couleurs** : revenir aux couleurs d'origine.
- **Fils de la palette `.INF`** : liste repliable.
- **Estimation de longueur de fil** par couleur.
- **Sélection multiple** : édition groupée des tags, suggestions, et **Envoyer la sélection vers ma machine**.

### Activité (⌥⌘3)

- **File d'attente** : En attente, Envoi en cours, Envoyé, Échec. Chaque ligne a un bouton **Annuler**.
- **Derniers envois** : les 30 derniers, avec leur résultat (Envoyé, Échec, Annulé, Résultat incertain).
- Un bouton retire de la liste les envois terminés.

### File « À broder »

Dans l'onglet **Activité**, la file **À broder** réunit les motifs à broder. Elle s'alimente depuis le menu **Motif**
ou le clic droit : **Ajouter à la file « À broder »**.
- **Ordre conseillé** : les motifs qui utilisent les mêmes fils sont regroupés, pour limiter les changements de bobine.
- **Tout envoyer…** envoie la file vers la machine, dans son ordre.
- Un motif se retire de la file, ou la file se vide, depuis le même panneau.

### Marquer comme brodé

**Marquer comme brodé…** (menu **Motif** ou clic droit) enregistre une broderie réalisée : date, tissu, cerceau
et photo facultatifs.
- La consommation de fil est **déduite à ce moment-là**, et non plus à l'envoi : un envoi n'est pas une broderie.
- Le **journal de broderie** de l'onglet **Activité** liste ces marquages.
- Annuler un marquage **re-crédite** les bobines.

### Écran d'état

Pour l'ouvrir : **Aide > État de l'application…**. Il fait le point sur les composants, les dossiers
sources, le catalogue et la clé. Au lancement, il ne s'affiche que si quelque chose bloque. Pour qu'il
s'affiche à chaque fois, réglez **Paramètres > Général > Démarrage**.

## 6. Bobines et Nuancier

### Bobines

La page Bobines s'ouvre depuis le bloc Bibliothèque, ligne **Bobines**. Elle rassemble votre stock de
fils, commun à toutes les bibliothèques.

- **Trouver une bobine** :
  - recherche par marque, référence, nom ou `#hex` ;
  - filtre par marque ;
  - tri par Marque, Nom ou Teinte (les favorites restent en tête).
- **Affichage** : Rectangles ou Carrés, avec un curseur de taille.
- **Ajouter** :
  - **Ajouter une bobine…** ouvre une fiche avec un sélecteur de couleur ;
  - l'**ajout rapide** `[Marque ▾ │ code │ +]` crée une bobine depuis sa référence. La marque proposée
    se règle dans **Paramètres > Bobines**.
- **Importer** :
  - **Depuis mes fichiers .INF…** : choisir les couleurs à ajouter (Tout cocher / Tout décocher) ;
  - **Depuis un fichier JSON…**.
- **Exporter** : toute la collection, ou seulement la sélection, en JSON.
- **Fusionner les doublons** : même marque et même référence, ou à défaut même couleur et même nom.
- **Clic droit** : Modifier, Marquer comme favorite, Exporter, Supprimer.
  - Suppr ou ⌫ supprime aussi.
  - Si la bobine est utilisée par des motifs, l'app propose une remplaçante.

### Fiche d'une bobine

- **Couleur** : code HEX copiable.
- **Équivalences** : équivalent DMC, et **Autres marques…** avec l'écart de couleur (ΔE) de chacune.
- **Stock** :
  - nombre de bobines ;
  - longueur d'une bobine neuve ;
  - longueur restante sur la bobine entamée ;
  - boutons **Bobine neuve** et **Retirer de mes bobines**.
  - Si aucune longueur n'est saisie, le métrage n'est pas suivi.

### Nuancier

Le Nuancier est un tiroir qui s'ouvre depuis le bas de la page Bobines. Échap le ferme.

- **24 nuanciers embarqués** : Anchor, Anchor Multicolour, Ariadna, Coats Puppets, Cosmo, Dimensions,
  DMC, DMC Coloris, DMC Pearl Cotton, DMC Retors Mat, DMC Variegated, DMC Variegated Floss, Finca Perle, Gamma,
  J&P Coats, Luca-S, Madeira, Olympus, PNK Kirov, Presencia, Rainbow Gallery (Mandarin Floss, Rainbow
  Linen), Sullivans, Unitas.
- **Parcourir** :
  - vue Grille ou Liste ;
  - puces de teinte ;
  - recherche par numéro ou par nom.
- **Détail d'une couleur** :
  - copier la référence ou le HEX ;
  - **Ajouter à mon stock** / **Retirer du stock** ;
  - équivalent DMC ;
  - fiche complète avec les **couleurs proches**.
- **Ajouter une marque (.json)…** : importe un nuancier supplémentaire.
- **Aperçu texturé des fils** : activé par défaut. Se règle dans **Paramètres > Bobines**.

### Définition des couleurs à l'envoi

À chaque envoi, une étape propose d'associer vos bobines aux couleurs du motif. Elle peut être désactivée
dans **Paramètres > Machine > Envoi**.

- **Navigation** : une page par motif, avec **Précédent**, **Suivant** et **Passer cette étape**.
- **Choisir les bobines** :
  - le motif est **cliquable par parties colorées** ; le survol met la partie en surbrillance ;
  - **Attribuer automatiquement les plus proches** choisit, pour chaque couleur, la bobine la plus
    proche (écart ΔE2000).
- **Mémorisation** : les choix sont gardés pour chaque motif.
- **Fichier envoyé** : l'`.INF` envoyé à la machine est construit à partir des bobines choisies (marque,
  nom, référence). Une couleur sans bobine garde sa couleur d'origine.
- **Métrage** : la longueur de fil est estimée à longueur cousue × 1,2. Elle est **déduite du stock au marquage
  « brodé »** (voir [Marquer comme brodé](#marquer-comme-brodé)), et non à l'envoi.

### Liste de courses de fils

La liste de courses calcule les fils qui manquent pour un ensemble de motifs : les manquants sont en tête, et les
fils « à choisir » sont à part. Elle s'exporte en **CSV** ou en **PDF**, ou se copie dans le presse-papiers.

### Alerte « bobine presque vide »

Avant un envoi, l'app compare le cumul de fil du plan à la longueur restante de chaque bobine. L'alerte s'affiche
dans le dialogue d'envoi et **ne bloque jamais** l'envoi.

## 7. Cerceaux, alertes, corrections et orientation

### Cerceaux

Les cerceaux de la B 570 QE sont **Ovale grand** (255 × 145 mm), **Midi** (265 × 165 mm) et **Jumbo**
(400 × 150 mm). La machine lit les formats EXP, DST, PES, PEC, JEF, SEW, PCS et XXX.

Réglages dans **Paramètres > Machine > Mes cerceaux** :
- **Cerceaux possédés** : cochez ceux que vous avez. L'envoi, les alertes et les corrections ne
  proposeront que ceux-là. Si aucun n'est coché, tous sont proposés.
- **Cerceau personnalisé** : nom, largeur × hauteur en mm (2000 mm maximum).
- **Réinitialiser les cerceaux**.

Les gabarits de cadre sont indicatifs : ils n'ont pas été vérifiés sur la machine.

### Alertes

Une alerte signale :
- un motif qui ne tient dans aucun cerceau ;
- une palette `.INF` illisible ou incomplète ;
- un fichier lu partiellement ;
- un fichier qui n'existe plus sur le disque.

Les motifs concernés sont regroupés dans le bloc Bibliothèque, ligne **Alertes**.

### Corrections

Pour un motif trop grand pour vos cerceaux, ouvrez la vue **Corrections** ou faites un clic droit >
**Corriger…**. L'app propose trois solutions :
- **Retirer les points isolés** : quelques points égarés hors du dessin. L'app ne retire que des
  groupes de 3 points au plus, et 1 % des points au maximum.
- **Réduire à N %** pour un cadre donné :
  - le motif peut être tourné de 90° si cela l'aide à tenir ;
  - une marge de 2 mm est gardée ;
  - la réduction augmente la densité, et en dessous de 80 % il y a un risque de casse du fil.
- **Ajouter un cadre** : si vous avez un cerceau assez grand, il suffit de le déclarer.

La correction est enregistrée et appliquée **au fichier envoyé**, après une relecture de contrôle.
L'original n'est jamais modifié. **Retirer la correction** revient au motif d'origine.

### Orientation

Dans l'aperçu, le motif peut être tourné par quarts de tour :
- boutons ↺ / ↻ ;
- **⌘[** / **⌘]** ;
- **R** / **⇧R** ;
- clic droit.

La rotation est mémorisée pour chaque motif. Elle s'applique à l'aperçu et au fichier envoyé.

- **Orienter automatiquement** (✦) : la reconnaissance d'images compare les 4 orientations possibles.
  - En dessous de 60 % de confiance, l'app affiche « Orientation incertaine » et ne touche à rien.
  - Un second clic sur ✦ annule l'analyse.
- **Réinitialiser l'orientation** : double-clic sur l'indicateur, ou clic droit.

## 8. Conversion en EXP

La clé BERNINA n'accepte que le format **EXP**. Pour les motifs dans un autre format :

- **Convertir** :
  - la vue **À convertir** affiche une bannière **Convertir N motifs**, qui peut être annulée ;
  - sur une carte, le lien **Convertir en EXP** de la bulle d'alerte convertit un seul motif.
- **Fichiers écrits** : la conversion écrit `.EXP`, `.INF` (couleurs) et `.BMP` (aperçu) **à côté de
  l'original**. C'est la seule écriture dans vos dossiers.
  - Aucun fichier n'est jamais écrasé : les noms prennent un suffixe `-EXP`, `-EXP2`…
  - Le résultat est relu et vérifié avant d'être écrit : dimensions à ±1 mm, au moins un point.
- **Limite du format** : les **coupes de fil deviennent des sauts**. Le format EXP de la machine ne les
  connaît pas, et une confirmation le rappelle.
- **Convertir puis envoyer** : sur un motif sans EXP, l'action d'envoi devient « Convertir puis
  envoyer ». L'app demande confirmation, convertit, réindexe, puis ouvre l'envoi.

## 9. Envoi vers la machine

### Lancer un envoi

- **Envoyer** :
  - **⌘↩** ;
  - menu **Motif** ;
  - clic droit ;
  - boutons de l'aperçu et de Propriétés ;
  - glisser-déposer sur le bloc Machine.
- **Envoyer en ▸** (clic droit) : choisir une taille précise de la famille.

L'envoi est indisponible tant que la machine n'est pas reliée, qu'un transfert est en cours ou que la
carte SD est absente. L'app indique alors pourquoi.

### Dialogue « Envoyer vers Bernina »

Trois étapes, rappelées en haut de la fenêtre : **Couleurs et orientation › Vérification › Envoi et rapport**.
Les boutons d'action restent en bas.

- **Carte Machine** (en haut de la vérification) : état de la clé, adresse, espace libre, qualité du
  signal Wi-Fi (conseil si faible), version du logiciel, et **Voir le contenu de la clé…** (ou **Configurer le lien…** sans clé).
- **Noms des fichiers** : modifiables avant l'envoi.
  - Format **8.3** par défaut, ou **noms longs** de 32 caractères.
  - Caractères autorisés : lettres, chiffres, `_` et `-`.
- **Couleurs** : **← Couleurs et orientation** revient à l'étape bobines.
- **Bloc « Avant l'envoi »** : la note sur les gabarits de cadre (une seule fois), les confirmations
  et la raison pour laquelle **Envoyer** est actif ou non :
  - « J'ai lu les avertissements et je veux envoyer quand même » ;
  - « Je confirme que la machine ne brode pas en ce moment ».
- **Rapport** : bandeau de synthèse, statut de chaque fichier avec une explication en clair (par exemple,
  HTTP 400 : requête refusée, causes fréquentes), relecture automatique de la clé (« Vérifié sur la clé »
  ou fichiers absents signalés), **Détails techniques** repliables avec **Copier**, puis **Réessayer**
  (seulement les échecs), **Voir le contenu de la clé…** (motifs envoyés en gras, absents signalés) et
  **Fermer**.
- **Conflit de nom** sur la clé : remplacer, renommer ou ignorer.
- **Ordre d'envoi** : le `.EXP` part d'abord, puis `.INF` (couleurs) et `.BMP` (aperçu) « au mieux ».
  Si ces derniers échouent, le motif reste brodable.
- **Envoi interrompu** : l'app vérifie la liste des fichiers de la clé (empreinte) avant de décider.
  Elle ne renvoie jamais un fichier à l'aveugle.
- **Blocages stricts** : fichier vide, fichier tronqué, motif sans aucun point cousu. Taille maximale : 4 Mo.

### Bloc Machine

- **Menu « … »** :
  - **Configurer le lien…** ;
  - **Vérifier la connexion** ;
  - **Voir le contenu de la clé…** : ouvre la page **Relais Wi-Fi USB** ;
  - **Passer en mode simulation**.
- **Clic sur le bloc** : ouvre la page **Relais Wi-Fi USB** quand une clé est reliée ; sinon, le réglage du lien.
- **Roue crantée** : ouvre l'onglet **Clé USB** du panneau droit.
- **Signal Wi-Fi** : des barres l'indiquent, si la clé le communique.
- **Veille de la clé** (logiciel 1.3.0 et plus) : après 60 s sans envoi, lecture ni accès de la machine, la clé
  éteint son écran, ralentit son processeur (80 MHz) et met son Wi-Fi en économie d'énergie, pour chauffer
  moins. Le bloc affiche « en veille » ; tout envoi ou lecture la réveille seul (la première réponse peut
  prendre un peu plus longtemps). La surveillance de l'app ne la réveille pas.
- **Surveillance de la clé** : toutes les 5 s quand l'app est au premier plan, toutes les 30 s sinon ; clé
  injoignable : 5, 10, 20 puis 30 s entre deux essais. Revenir dans l'app vérifie la clé aussitôt.
- **Clé retrouvée** : si la clé ne répond plus à son adresse (la box lui en a donné une autre), l'app la
  cherche sur le réseau (au plus une fois toutes les 5 min, jamais pendant un envoi) et, si elle en trouve une
  seule, bascule dessus : « Clé retrouvée à la nouvelle adresse … ».
- **Mise à jour du logiciel de la clé** : à chaque connexion, l'app compare la version de la clé à celle qu'elle
  embarque. Si elle est plus ancienne, un message l'annonce une seule fois (et une notification si l'app est en
  arrière-plan) ; un rappel discret **« Mise à jour disponible »** reste dans le bloc Machine (menu **Mettre à
  jour la clé…**) et un bandeau **Mettre à jour** sur la page **Relais Wi-Fi USB**. La carte Machine affiche
  « Logiciel x.y.z · à jour » quand la clé est à jour, et ces messages suivent la version installée (y compris après
  une mise à jour ou un oubli de la clé). La mise à jour se fait par le
  Wi-Fi, clé branchée dans la brodeuse : préparation, envoi, redémarrage (5 à 15 s), puis vérification de la
  nouvelle version. **Annuler** reste possible jusqu'à la fin de l'envoi. Si la nouvelle version ne démarre pas,
  la clé revient seule à l'ancienne (aucune perte) et l'app l'indique. Une clé sans cette fonction (logiciel
  1.1.1) se met à jour une seule fois par USB, avec l'assistant **Configurer une nouvelle clé** (ouvert à l'étape
  d'installation) ; les suivantes sont automatiques.
- **Épingler** : la punaise garde le bloc visible au-dessus du contenu.

### Relier la clé

Réglages dans **Paramètres > Clé**, en groupes :
- **État de la clé** : statut, **Logiciel de la clé** (à jour ou mise à jour disponible, vérifier la connexion, mettre à jour) ;
- **Énergie et écran** ;
- **Actions** et **Maintenance** (mêmes actions que l'onglet Clé USB) ;
- **Lien avec la clé** :
  - **Rechercher** détecte la clé sur le réseau local ;
  - sinon, saisissez l'adresse IP ou `bernina.local` puis **Tester**.
- **Wi-Fi de la clé** :
  - nom du réseau et mot de passe, puis **Envoyer à la clé** ;
  - le mot de passe n'est ni enregistré ni journalisé ;
  - la clé ne gère que le Wi-Fi 2,4 GHz.
- **Machine** :
  - format de fichier par défaut ;
  - image de la machine : choisir une photo, ou revenir à l'illustration.
- **Dépôt libre et réinitialisation** : avertissement du dépôt libre et **Réinitialiser la clé** (l'app oublie la clé
  pour refaire l'appairage).

### Énergie et écran de la clé

Le groupe **Énergie et écran** (Paramètres > Clé) règle la chauffe et l'écran. Trois préréglages :
- **Réactif** : écran lumineux, veille tardive, Wi-Fi à pleine puissance ; la clé chauffe davantage.
- **Équilibré** : écran tamisé après 20 s, veille après 1 min ; bon compromis.
- **Fraîcheur max** : écran tamisé, Wi-Fi en économie, la clé chauffe moins ; première réponse plus lente.

Sur la clé, l'écran affiche les **couleurs du dernier motif** envoyé (fil, référence, longueur) et **Ne pas retirer** ou
**Prête pour la machine** selon l'état. Un appui court passe d'une page à l'autre ; un appui de 2 s (relâché avant 4 s) ouvre l'écran Info
(IP, `bernina.local`, version, place libre, QR du Wi-Fi en mode point d'accès) pendant 15 s ; en maintenant, un
compte à rebours apparaît à 4 s et le Wi-Fi est oublié à 10 s. La clé ne passe jamais en veille profonde : elle reste alimentée et visible en USB.

**Identifier la clé** (groupe **Actions**, ou menu de la carte Machine) envoie l'ordre d'identification à la clé.

## 10. Mode simulation

Le mode simulation permet de tout essayer sans machine.
- **L'activer** :
  - **Motif > Mode simulation** ;
  - le bloc Machine ;
  - **Paramètres > Avancé > Simulation** ;
  - ou lancer l'app avec `--fake`.
- **Ce qui change** :
  - la connexion réelle enregistrée est conservée ;
  - une pastille **Simulation** est affichée dans la barre supérieure ;
  - un envoi sans avertissement part directement dans la file ;
  - vers une vraie clé, le dialogue s'ouvre toujours.

**Paramètres > Avancé** règle la clé simulée :
- en ligne ou non ;
- capacité de 1 à 4096 Mo ;
- latence de 0 à 30 s ;
- débit ;
- panne simulée : coupure pendant l'envoi, fichier corrompu, erreur d'écriture SD, carte absente, clé
  occupée, échec du remontage USB ou plantage avant finalisation.

La carte SD simulée est le dossier `simulator_sd/` du dossier des données.

## 11. Impression, partage et export

### Imprimer et enregistrer en PDF

- **Fichier > Imprimer le catalogue** (⌘P) ou **Enregistrer en PDF** (⇧⌘E).
- **Contenu** : la sélection, sinon tout le résultat filtré.
- **Mise en page** : 20 motifs par page (4 × 5). Sous chaque vignette : nom, format, dimensions en mm et
  nombre de points.
- **Gros catalogues** : au-delà de 500 motifs, l'app demande confirmation. Le rendu progresse par étapes
  et peut être annulé.

### Fiche atelier PDF

**Fiche atelier PDF…** (menu **Motif** ou clic droit) produit une fiche à emporter à la machine : aperçu du motif,
dimensions, cerceau, ordre des couleurs et des fils. Une fenêtre d'aperçu permet de vérifier avant l'enregistrement.

### Copier et partager

- **Copier sur clé USB** (⇧⌘U) : copie les fichiers vers un dossier ou un volume, avec un rapport.
- **Copier** (⌘C) : place les fichiers dans le presse-papiers.
- **Partager…** (clic droit) :
  - ouvre la feuille de partage macOS (AirDrop, Mail, Messages…) ;
  - au-delà de 20 fichiers ou 25 Mo, l'app propose un zip.
- **Exporter en .zip…**.
- **Formats** :
  - « EXP + compagnons » (INF/BMP), PES, JEF ou tous les formats ;
  - pour une famille, la taille affichée, une taille précise ou toutes les tailles ;
  - le choix est mémorisé pendant la session.

## 12. Sauvegardes et mises à jour

Les détails sont dans [INSTALLATION.md](INSTALLATION.md#5-sauvegarde-restauration-et-dépannage).
- **Sauvegardes** : automatiques chaque semaine dans `~/Documents/Broderie Catalogue/Sauvegardes`, 8
  archives conservées. La restauration peut fusionner ou remplacer.
- **Mises à jour** : **Paramètres > Général > Mises à jour**, canal Stable ou Bêta. Elles exigent des
  releases publiques : voir l'avertissement sur le dépôt privé dans
  [INSTALLATION.md](INSTALLATION.md#4-publier-une-version-et-mises-à-jour).
- **Version** : **Paramètres > À propos** affiche la version, les liens et les licences des composants
  (PySide6 LGPL v3, onnxruntime MIT, pyembroidery MIT, Pillow HPND, NumPy BSD, Requests Apache 2.0).

## 13. Apparence, accessibilité et notifications

- **Thème** : Auto (suit macOS), Jour ou Nuit, dans **Paramètres > Général** ou le menu **Présentation**.
  Palette « Atelier », accent sarcelle.
- **Interface** (**Paramètres > Interface**) : densité Confortable ou Compacte, taille du texte,
  animations (suivre le système ou toujours réduire). Tout s'applique sans redémarrage.
- **Notifications macOS** :
  - types : Envoi terminé, Conversion terminée, Nouveaux motifs trouvés ;
  - chaque type peut être activé à part ;
  - elles ne s'affichent que si l'app est en arrière-plan.
- **Accessibilité** :
  - tous les contrôles ont un nom accessible ;
  - les messages brefs sont annoncés par VoiceOver ;
  - un état n'est jamais signalé par la couleur seule ;
  - un anneau de focus est visible dans les grilles et les arbres.

## Assistant de premier lancement

1. **Composants nécessaires** : installe ce qui manque. Dans l'app, tout est déjà intégré.
2. **Vos motifs** : choix des dossiers et lancement de l'indexation. L'indexation peut continuer en
   arrière-plan.
3. **Votre clé Wi-Fi Bernina** : détection, saisie d'une adresse IP, simulation, ou « plus tard ».
4. **Réseau Wi-Fi de la clé** : étape facultative.
5. **Tout est prêt** : récapitulatif.

L'assistant se rejoue par **Aide > Relancer l'assistant…** ou **Paramètres > Avancé**.

## 15. Paramètres

**⌘,** ouvre les Paramètres. Une recherche (⌘F) trouve un réglage par son nom. Chaque page a un bouton
pour la réinitialiser.

| Page | Contenu |
|---|---|
| **Général** | Apparence (thème), Démarrage (écran d'état, composants), Mises à jour |
| **Bibliothèques** | Dossiers sources et dossier des données, Indexation, Surveillance, Cache des vignettes (256 / 512 / 1024 Mo, vider), Sauvegarde et restauration |
| **Machine** | Machine (format, image), Mes cerceaux, Envoi (étape couleurs, noms longs) |
| **Clé** | État de la clé et Logiciel de la clé, Énergie et écran, Actions, Maintenance, Lien avec la clé, Wi-Fi de la clé, Dépôt libre et réinitialisation |
| **Bobines** | Marque par défaut, aperçu texturé, vues par défaut |
| **Tags** | Tags automatiques (sensibilité, rescanner, effacer, activité) |
| **Interface** | Blocs du panneau gauche, densité, texte, animations, notifications, raccourcis |
| **Avancé** | Simulation (et clé simulée), journaux, export d'un rapport de diagnostic, assistant |
| **Changelog** | Journal des modifications (application, clé, documentation) : filtres par texte, type et composant, entrées repliables |
| **À propos** | Version, dépôt, notes de version (ouvrent le Changelog), licences |

## 16. Raccourcis clavier

Tous les raccourcis se **personnalisent** dans **Paramètres > Interface > Personnaliser les raccourcis**.
Un conflit est signalé et **Rétablir** remet la valeur par défaut. **⌘/** affiche l'aide-mémoire.

| Action | Touches | Menu |
|---|---|---|
| Ajouter un dossier | ⌘O | Fichier |
| Rescanner / Tout rescanner | ⌘R / ⌥⌘R | Fichier |
| Copier sur clé USB | ⇧⌘U | Fichier |
| Enregistrer en PDF | ⇧⌘E | Fichier |
| Imprimer le catalogue | ⌘P | Fichier |
| Paramètres | ⌘, | Fichier |
| Quitter | ⌘Q | Fichier |
| Copier les fichiers | ⌘C | Édition |
| Rechercher / Effacer les filtres | ⌘F / ⇧⌘F | Édition |
| Tout sélectionner | ⌘A | Édition |
| Grand aperçu | Espace | Motif, Présentation |
| Voir la source | ⇧⌘O | Motif |
| Envoyer vers ma machine | ⌘↩ | Motif |
| Ajouter aux favoris | ⌘D | Motif |
| Valider et suivant / Tout valider | ⌥↩ | Motif |
| Vue Dossiers / Grille | ⌘1 / ⌘2 | Présentation |
| Dossier parent | ⌘↑ | Présentation |
| Zoom avant / arrière / par défaut | ⌘+ / ⌘− / ⌘0 | Présentation |
| Panneau gauche / droit | ⌃⌘S / ⌥⌘I | Présentation |
| Onglets Propriétés / Favoris / Activité | ⌥⌘1 / ⌥⌘2 / ⌥⌘3 | Présentation |
| Réduire la fenêtre | ⌘M | Fenêtre |
| Aide-mémoire des raccourcis | ⌘/ | Aide |
| Fermer une fenêtre secondaire | ⌘W | — |
| Aperçu : tourner à gauche / droite | ⌘[ / ⌘] (ou ⇧R / R) | — |

Touches fixes :

| Où | Touches | Effet |
|---|---|---|
| Aperçu | ← → ↑ ↓ | Motif voisin |
| Aperçu | Page préc. / Page suiv. | Taille voisine |
| Aperçu | Espace | Ferme l'aperçu |
| Vue Dossiers | Entrée ou ⌘↓ | Entrer dans le dossier |
| Page Bobines | Suppr / ⌫ | Supprimer la bobine |
| Nuancier | Échap | Fermer |
| Bloc Dossiers | ⌘-clic | Sélectionner plusieurs dossiers |

## 17. Outils en ligne de commande

Outils réservés aux développeurs :
- **Lancer l'app** : `python main.py [--fake | --demo]`.
- **Émulateur de clé** :
  `python -m emulation_key --root DOSSIER [--port 8080] [--token T] [--latency S] [--rate OCTETS/S] [--fault …]`.
  - Il imite la vraie clé : `/status`, `/files`, `/upload`, `/file` et `/wifi`.
  - Le champ facultatif `rssi` de `/status` (en dBm) alimente les barres de signal.
- **Contrôle d'un motif** : `python -m core.design_check FICHIER… [--hoop LxH] [--json]`.
  - Il mesure la densité, les pénétrations, les points courts et longs, le nombre de couleurs et de points.
  - Ses seuils sont indicatifs, calibrés sur 2219 EXP réels. Ce ne sont pas des limites BERNINA.
  - Il n'est pas encore branché à l'interface.
- **Export BERNINA** : `python -m core.bernina_export SOURCE DEST [--name RADICAL]`.

## 18. Limites actuelles

- **Machine et clé**
  - Rien n'a encore été essayé sur la machine ni sur une vraie clé : tout envoi reste théorique.
  - Le logiciel 1.5.0 de la clé (énergie et écran) est compilé mais pas encore flashé sur la clé.
  - Le mot de passe Wi-Fi part en clair (HTTP) sur le réseau local. C'est une limite de la clé.
  - La détection analyse le /24 local et teste `bernina.local`. Bonjour n'est pas utilisé.
  - Sans le champ `rssi` dans la réponse de la clé, aucune barre de signal n'est affichée.
  - Une recherche de clé en cours (8 s maximum) peut retarder la fermeture de l'app.
- **Données**
  - Changer l'emplacement des données ne recopie pas le catalogue indexé : il est reconstruit.
  - Les journaux restent dans l'ancien dossier jusqu'au redémarrage.
- **Conversion** : les coupes de fil deviennent des sauts.
- **Orientation automatique** : calibrée sur un seul corpus. Elle peut se tromper sur des motifs atypiques.
- **Affichage et matériel**
  - Avec Qt 6.7, en thème Jour ou Nuit forcé, la barre de titre suit l'apparence du système.
  - Le rendu natif, le pincement, VoiceOver et un Mac Intel restent à éprouver à la main.
- **Mises à jour** : la mise à jour automatique ne fonctionne pas tant que le dépôt GitHub est privé.
