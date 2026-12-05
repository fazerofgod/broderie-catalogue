# Audit UI / UX — Broderie Catalogue (4 décembre 2026)

Méthode : captures offscreen de tous les écrans (jour / nuit, 1440×900) jugées avec le skill
*frontend-design* ; audit du code `ui/` contre les *Web Interface Guidelines* transposées au desktop
Qt/macOS (accessibilité, focus, formulaires, animation, typographie, contenu, textes).

## 0. Cadrage

- **Sujet** : catalogue de motifs de broderie pour une BERNINA B 570 QE.
- **Public** : une brodeuse expérimentée, pas technicienne, sur Mac.
- **Tâche principale** : trouver un motif → vérifier qu'il tient dans le cerceau et choisir ses
  bobines → l'envoyer à la machine.
- **Constat général** : la base technique est solide (accessibilité nommée presque partout, animations
  centralisées, couleurs en jetons, contrastes de texte tous ≥ 4,5:1). Les problèmes sont surtout de
  **hiérarchie** (tout est signalé, donc rien ne ressort), de **cohérence** (vocabulaire, parcours
  contradictoires) et d'**identité** (l'interface ressemble à n'importe quel outil SaaS indigo).

## 1. Problèmes prioritaires

### P0 — à corriger d'abord (parcours cassés ou trompeurs)

| # | Constat | Proposition |
|---|---|---|
| 1 | **Conversion contradictoire.** La bannière « À convertir » et la bulle d'alerte savent convertir en EXP, mais Propriétés, l'aperçu et la fenêtre d'envoi disent « Envoi indisponible : sans EXP » et « La conversion en EXP n'est pas encore disponible ». | Bouton principal **contextuel** : « Convertir en EXP » quand il n'y a pas d'EXP, « Envoyer vers ma machine » ensuite. Dans la fenêtre d'envoi : « Convertir puis envoyer ». |
| 2 | **Alertes partout = alertes invisibles.** 30 cartes sur 32 portent ⚠ **et** le badge orange « Sans EXP » : deux signaux pour la même chose, sur presque toute la grille. | ⚠ réservé aux vrais problèmes (.INF illisible, trop grand pour tout cerceau, fichier manquant). « Sans EXP » devient une pastille neutre « À convertir ». |
| 3 | **Trois accès, trois noms pour les bobines** : « Couleurs » (barre latérale), bouton « Mes bobines » (barre de grille), tiroir « Mes bobines · Stock vide » (bas de grille), plus « collection », « stock », « fils ». | Un nom : **Bobines**. Un lieu : l'entrée de la barre latérale (groupe *Atelier*). Le tiroir sert de sélecteur rapide pendant l'envoi uniquement. |
| 4 | **Fenêtre d'envoi technique.** Tableau à 6 colonnes (« Action : Choisir… », « Si le nom existe », noms 8.3), avertissements tronqués, cases « J'ai lu les avertissements… ». | Parcours guidé : une carte par motif avec la seule décision utile ; options techniques repliées sous « Options avancées » ; consentement par un bouton explicite « Envoyer malgré 1 avertissement ». |
| 5 | **Vocabulaire incohérent** : étiquette / mot-clé / tag ; motif / modèle ; Envoyer / Envoyer vers ma machine / Envoyer vers Bernina / Envoyer à la clé ; B570 QE / B 570 QE ; favori / favorite ; Effacer / Vider / Retirer / Supprimer ; Rescanner / Réanalyser / Relancer. | Glossaire unique (§ 4) appliqué partout, menus compris. |
| 6 | **Focus clavier invisible** sur tous les boutons-icônes à rôle et sur les listes / arbres (`apply.py:76` écrasé par les règles de rôle l. 78-157 ; `outline:0` l. 176, 182). Boutons de rotation, case « Ajuster au cadre » et boutons du menu des bibliothèques en `NoFocus`. | Règles `:focus` placées après les rôles ; anneau de focus des listes dessiné par les delegates ; `TabFocus` partout où c'est actionnable. |

### P1 — confort et lisibilité

| # | Constat | Proposition |
|---|---|---|
| 7 | **Fils clairs invisibles** : jaune et blanc sur le « papier » crème (I, O, étoile) ; en Nuit, des tuiles blanches éblouissent sur fond noir. | **Tissu adaptatif** : fond de vignette choisi selon la luminance des fils (tissu sombre pour fils clairs) ; papier légèrement atténué en Nuit. |
| 8 | **Aperçu sans titre** et jargon (« PES · Sans EXP ») ; bouton Envoyer grisé sans explication. | Titre du motif ; ligne d'info en mots ; même bouton contextuel qu'au point 1 ; contour du cerceau en option. |
| 9 | **Propriétés trop longues et redondantes** : « Fils (.INF) » et « Couleurs / Nuancier » parlent de la même chose ; « PES (sans exp, à convertir) » en minuscules ; le panneau reste sur le dernier motif quand on est dans les Bobines. | En-tête (nom, taille, pastille cerceau) + bouton principal, puis sections repliables : Couleurs (fusion de Fils + Nuancier), Variantes et tailles, Notes et mots-clés. Sur la page Bobines : fiche de la bobine sélectionnée. |
| 10 | **Paramètres > Général fourre-tout** (apparence, barre latérale, tags auto, démarrage, composants) en longue page à défilement. | Onglets ou sections ancrées : Apparence · Barre latérale · Mots-clés auto · Démarrage. |
| 11 | **Contours de champs et boutons à ~1,2:1** (`border` / `transparent`) : la frontière d'un champ ne se voit pas. Propriété `invalid` posée mais jamais stylée. | `control_border` (≥ 3:1) sur champs, listes déroulantes et boutons ; style d'erreur sous le champ, dès la saisie. |
| 12 | **Rien n'est annoncé à VoiceOver** : toasts, progressions, statuts. Le spinner d'orientation tourne malgré « Réduire les animations ». | Helper `announce()` appelé par les toasts et statuts ; spinner remplacé par un texte « Analyse… » si les animations sont réduites. |
| 13 | **Retrait de dossier sans confirmation** dans Paramètres > Dossiers ; suppression de plusieurs mots-clés = une confirmation par mot-clé. | Même confirmation que dans la barre latérale ; une seule confirmation groupée. |
| 14 | **Barre latérale** : « Couleurs 0 » mélange la collection de bobines aux filtres du catalogue ; poignée ⠿ décorative dans le menu des bibliothèques ; icônes collées au texte. | Groupe *Atelier* (Bobines, Machine) séparé de *Bibliothèque* ; poignée retirée tant que l'ordre n'est pas modifiable ; espacement icône / texte. |

### P2 — finitions

- Typographie française : espaces insécables avant « : ; ? ! » et entre nombre et unité (« 130 × 180 mm », « 64 Mo ») ; apostrophes typographiques ; pluriels réels au lieu de « fichier(s) » (helper `plural()` déjà présent).
- Chiffres tabulaires (`QFont.setFeature("tnum")`) pour compteurs, tailles, colonnes.
- Dates et nombres via `QLocale` (aujourd'hui `strftime` et `.replace(".", ",")`).
- Libellés génériques : « Continuer », « OK », « Créer », « Vider » → verbe + objet.
- Raccourcis « ⌘O », « ⌘R » écrits en dur dans les infobulles au lieu d'être lus depuis l'action.
- Polices < 11 pt dans le nuancier ; tailles codées en dur hors jetons ; `#FFFFFF` en dur (`apply.py:230`).
- Listes de bobines non virtualisées (`QListWidget` rempli en masse).

## 2. Direction visuelle proposée : « Atelier »

**Principe** : l'interface est le cerceau, le motif est l'ouvrage. Le chrome s'efface (neutre, peu
saturé) pour que les couleurs des fils portent la couleur de l'écran. Un seul accent, réservé au chemin
vers la machine. Toute l'audace va dans **un** élément propre au sujet : le **cerceau**.

### Palette (jour / nuit)

| Rôle | Jour | Nuit |
|---|---|---|
| Toile (fond de contenu) | `#F6F6F4` | `#18191B` |
| Lin (barres, panneaux) | `#ECEDEA` | `#202124` |
| Encre (texte) | `#1F2328` | `#ECECE9` |
| Ardoise (texte secondaire) | `#5E646C` | `#A2A7AE` |
| Sarcelle (accent : envoi, sélection) | `#0F6E6B` | `#3BAEA8` |
| Garance (erreur) / Safran (alerte) | `#B23A2E` / `#8E5B0F` | `#E07A6E` / `#E2A646` |

Contrastes vérifiés (WCAG) : tous les textes ≥ 4,5:1 en jour comme en nuit (ardoise 5,1 à 7,3 ; sarcelle 5,6 / 6,5 ; bouton sarcelle 6,1 / 6,5).

Pourquoi : l’indigo actuel est l'accent par défaut des outils SaaS ; le crème + terre cuite serait
l'autre cliché. La sarcelle évoque la machine et le fil sans copier le rouge de la marque BERNINA, et
reste distincte des couleurs de fils les plus courantes.

### Typographie

Une seule famille : **SF Pro**, celle de macOS. Une app native qui changerait de police perdrait plus en
cohérence qu'elle ne gagnerait en caractère. La personnalité vient de l'échelle et des chiffres :
11 / 13 / 15 / 20 pt, demi-gras pour les titres, chiffres tabulaires pour toutes les mesures, aucune
capitale décorative.

### L'élément signature : le cerceau

- **Carte** : petit pictogramme de cerceau à côté des dimensions, plein s'il tient dans un cerceau de la
  machine, barré s'il ne tient pas. Remplace l'alerte « trop grand ».
- **Aperçu** : contour du cerceau choisi derrière le motif, avec « tient dans 130 × 180 » ; les tailles
  d'une famille se lisent d'un coup d'œil.
- **Envoi** : l'étape couleurs montre le motif dans son cerceau, tourné comme il sera brodé.

### Carte de grille

```
┌───────────────────────┐
│ ♡                     │   ♡ au survol, ♥ rouge si favori
│      [ motif sur      │   tissu adaptatif (clair / sombre
│        tissu ]        │   selon la luminance des fils)
│ ⚠ (vrais problèmes)   │
└───────────────────────┘
 Étoile
 ◯ 48 × 45 mm   PES · À convertir   ← cerceau + une seule pastille d'état
```

### Panneau Propriétés

```
Étoile                         ◯ tient · 100×100
[ Convertir en EXP ]           ← bouton principal contextuel
Voir la source · ♥ Favori
▸ Couleurs (2)        fusion de « Fils (.INF) » et « Nuancier »
▸ Tailles et formats
▸ Notes et mots-clés
```

### Fenêtre d'envoi

```
Envoyer 3 motifs vers ma machine        Clé prête · 64 Mo libres
┌ Étoile ─────────────────────────────────────────────┐
│ [aperçu] PES → sera converti en EXP · couleurs ✓    │
│          ⚠ 1 avertissement (détail)                 │
└─────────────────────────────────────────────────────┘
▸ Options avancées (noms longs, si le nom existe)
              [ Annuler ]  [ Envoyer malgré 1 avertissement ]
```

## 3. Ce qui fonctionne déjà bien

- Contrastes de texte tous conformes (≥ 4,5:1) en jour comme en nuit.
- Noms accessibles très présents ; confirmations destructives presque partout.
- Animations centralisées (`ui/anim.py`), coupées si macOS demande de les réduire.
- États vides présents et utiles (bibliothèque, favoris, activité, bobines).
- Barre de grille compacte et lisible ; panneau gauche qui s'adapte à la place.

## 4. Glossaire proposé

| Notion | Terme retenu | À remplacer |
|---|---|---|
| Fichier de broderie | motif | modèle |
| Étiquette d'organisation | mot-clé | étiquette, tag |
| Fil physique | bobine | couleur, stock, collection, fil |
| Action principale | Envoyer vers ma machine | Envoyer, Envoyer vers Bernina, Envoyer à la clé |
| La machine | BERNINA B 570 QE | Bernina B570 QE |
| Relancer l'analyse des dossiers | Rescanner | Réanalyser, Relancer, Rafraîchir |
| Enlever d'une liste / supprimer un fichier | Retirer / Supprimer | Effacer, Vider |

## 5. Plan de mise en œuvre suggéré

1. **Lot P0** : bouton contextuel et conversion à l'envoi, hiérarchie des alertes, unification Bobines,
   glossaire, focus clavier. *(le plus d'impact)*
2. **Lot P1** : tissu adaptatif, aperçu, Propriétés restructurées, Paramètres en sections, contours et
   validation, VoiceOver.
3. **Lot « Atelier »** : palette, échelle typographique, élément cerceau.
4. **Lot P2** : typographie française, chiffres tabulaires, `QLocale`, libellés.
