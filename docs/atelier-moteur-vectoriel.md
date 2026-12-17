# Atelier : moteur vectoriel (L5), étude « réutiliser un framework »

But : permettre de dessiner et d'éditer des tracés dans l'Atelier (plume, pinceau, formes, Pathfinder) sans réécrire un moteur géométrique complet.

Ce document est une **étude**. **L5a est implémenté** (`PathSource`, formes, barre Formes, Pathfinder de base) ; le reste de L5 n'est pas codé. Interface actuelle : `docs/atelier-interface.md`. Suivi : `docs/atelier-backlog.md`.

## 1. État actuel du code

- `StitchObject` (`core/atelier/document.py`) garde les **points** (`pattern`) et une `source` facultative.
- Les sources :
  - `VectorSource` : image d'origine, `DigitizeParams`, liste de `Region` (couleur, contours, **Béziers cubiques**) ;
  - `LetteringSource` : texte, police, hauteur, anneaux (polylignes) ;
  - `core/atelier/digitize/params.py`.
- Les Béziers ne servent qu'à **regénérer** les points (mise à l'échelle, réglages). Aucun outil ne les édite.
- Pour broder, `core/atelier/zigzag.py` écrit un SVG et appelle le binaire `zigzag`. Aujourd'hui les Béziers sont aplaties en polylignes (`flatten`) avant l'écriture.
- Le type de point et ses réglages sont des jetons dans l'attribut `id` de chaque `<path>` (ex. `satin w=3`). Le SVG de page porte aussi `data-zigzag="connect=…"` à la racine (`page_svg`).
- Le binaire `zigzag` 0.1.22 n'expose que `convert`, `photo`, `check`, `info`, etc. **Aucune opération géométrique en ligne de commande** (réunir, décaler, lisser…).

## 2. Ce que dit la documentation publique de ZigZag

Sources lues le 2026-12-16 (dépôt `simpsoka/zigzag`, branche `main`) :
- `docs/studio.md` (https://raw.githubusercontent.com/simpsoka/zigzag/main/docs/studio.md) ;
- `docs/stitches.md` et `docs/satin-path.md` (même dépôt), consultés pour compléter ;
- `README.md` (n'a rien sur la convention SVG des satins : il renvoie à `docs/`).

**Colonnes satin** (résumé, voir `studio.md`, section « Satin columns and their rungs ») :
- L'outil Colonne satin (Shift+P, groupe Plume) dessine le satin comme une **échelle** : un clic sur un bord, un clic sur l'autre, paire après paire. Chaque paire est un **barreau** (rung), la ligne le long de laquelle un point est cousu. Les points entre deux barreaux tournent de l'un à l'autre.
- Les clics diffèrent selon la plateforme : Wilcom et Hatch (Windows, Linux), Embrilliance (Mac).
- **Objet › Diviser en colonnes** (« Break into Columns ») transforme une forme satin (lettre, barre, anneau) en colonnes à deux rails, chacune un objet, dans un groupe.
- Réglages cités : `lean=` (inclinaison par rapport au travers), `even=0` (zigzag non réparti), `cut=0` (lecture des coins), `border` (suit le contour), `rails=1+2` (désigne les rails).
- `docs/stitches.md` décrit le format d'entrée : « chemins à deux rails à la Ink/Stitch avec barreaux » (rails ouverts ou fermés ; les rails sont la paire que chaque barreau traverse, ou celle que `rails=1+2` nomme), ou formes pleines.

**Attributs `data-zigzag`** trouvés :
- `data-zigzag-stitches` : points modifiés à la main d'un objet, en centièmes de millimètre depuis l'origine de l'objet ; `u`, `t`, `s` marquent sous-couche, fil porté, point du dessus (`studio.md`, « Edit Stitches »).
- `data-zigzag-satin` : guides de direction des points, avec poignées libres, dans le repère de l'élément (`satin-path.md`).

**Non trouvé** :
- Aucune page publique ne donne la **géométrie exacte** d'une colonne satin dans le SVG (ordre des sous-chemins, rails puis barreaux, ou autre). La convention « à la Ink/Stitch » laisse penser à un `<path>` à plusieurs sous-chemins, mais c'est une **déduction, à vérifier dans le code Rust** de ZigZag avant d'écrire L5b.
- La syntaxe exacte des réglages (`lean=`, `rails=`) dans un SVG : notre code les met dans `id` (`tokens()`), c'est la seule forme vérifiée ici.

## 3. Options étudiées

| Option | Verdict |
|---|---|
| **SVG comme modèle d'objet + binaire ZigZag pour broder + `QPainterPath` (Qt) pour la géométrie** | **Recommandée** |
| Lier le code Rust de ZigZag par PyO3 | Rejetée |
| Ink/Stitch | Rejetée (GPLv3) |
| shapely | En réserve |

### Recommandée : SVG + ZigZag + `QPainterPath`
- Un objet-tracé = des chemins Bézier en millimètres. Ils sont écrits tels quels dans le SVG déjà envoyé au binaire. Les types de point de ZigZag restent donc disponibles sans code supplémentaire (le binaire fait la broderie).
- Qt est déjà installé (PySide6) et fournit ce qu'il faut :
  - booléens : `QPainterPath.united`, `subtracted`, `intersected` ;
  - épaisseur et décalage : `QPainterPathStroker` ;
  - lissage : `QPainterPath.simplified` (attention : ce nom désigne la fusion des sous-chemins, pas la réduction des points) ;
  - primitives : `addRect`, `addEllipse`, `addPolygon`, `addRoundedRect` ;
  - sélection et accroche : `contains`, `intersects`, `pointAtPercent`, `toSubpathPolygons`.
- Les algorithmes propres à ZigZag (lissage du pinceau, colonnes satin, Shape Builder) se **réécrivent en lisant son code Rust**. La licence Apache-2.0 le permet ; la mention est déjà embarquée (NOTICE). Même démarche que pour `fewest_changes` et `cap_order`.

### Rejetées
- **PyO3 sur le Rust de ZigZag** : il faudrait une chaîne Rust dans le build universel (arm64 + Intel), l'API interne n'est pas stable, la maintenance est lourde.
- **Ink/Stitch** : licence GPLv3, incompatible avec une distribution fermée.

### En réserve
- **shapely** : seulement si les décalages et les gommes de Qt se révèlent fragiles. À vérifier d'abord : disponibilité des roues pour macOS 11.

## 4. Modèle proposé : `PathSource`

Nouvelle source, à côté de `VectorSource` et `LetteringSource` (proposition, non codée) :

```python
@dataclass
class PathSource:
    paths: list[SubPath]      # Béziers cubiques en mm, centrées (comme Region.beziers)
    closed: list[bool]        # un indicateur par sous-chemin
    rgb: int
    params: DigitizeParams    # type de point et réglages (jetons id ZigZag)
    stroke_mm: float = 0.0    # largeur du pinceau (satin) ; 0 = remplissage
    kind_data: dict = ...     # colonne satin : barreaux ; guides de direction
```

Principes :
- Les chemins sont la **vérité**. Les points sont regénérés par ZigZag (`recompute`, déjà asynchrone).
- Un `PathSource` se convertit en `QPainterPath` pour l'édition (booléens, décalage, hit-test) et en SVG pour broder.
- `convert_page` (§ 5) l'accepte comme `VectorSource` : un `<path>` par objet.
- Limite connue : `convert_page` refuse aujourd'hui les objets avec rotation ou miroir. Pour un `PathSource`, appliquer la rotation à la géométrie (et non à l'objet) lèverait cette limite.
- À décider avant L5a : écrire les Béziers au lieu des polylignes aplaties (`flatten`) dans le SVG, et vérifier que ZigZag les lit bien.

## 5. Correspondance des outils et menus L5

Seuls les outils « L5 » de `atelier-interface.md` §2 sont concernés. « Réécrire » = lire le Rust de ZigZag puis le porter en Python.

| Outil ou menu | API Qt | À réécrire (algorithme ZigZag) | Lot |
|---|---|---|---|
| Rectangle, Ellipse, Polygone, Étoile, Ligne | `addRect`, `addEllipse`, `addPolygon` (étoile = polygone calculé) | saisie d'une taille exacte, nombre de côtés ou de branches (flèches) | L5a |
| Pathfinder : Réunir, Soustraire, Intersection, Exclure | `united`, `subtracted`, `intersected`, XOR par `united` moins `intersected` | — | L5a |
| Pathfinder : Diviser, Détourage, Fusion, Recadrer, Contour, Soustraction arrière | combinaisons de booléens par face | découpe en faces (à vérifier) | L5a |
| Plume | `QPainterPath.cubicTo`, `lineTo` | gestion des poignées, Maj à 45°, Espace | L5b |
| Courbure | — | courbe passant par les points (Catmull-Rom vers Bézier) | L5b |
| Colonne satin | — | saisie par paires (barreaux), écriture des rails et barreaux dans le SVG | L5b |
| Ajout, Suppression, Conversion d'ancre | `elementAt`, `setElementPositionAt`, `QPainterPathStroker` pour le hit-test | conversion lisse ↔ coin | L5b |
| Sélection directe, Lasso | `contains`, `intersects` sur un `QPainterPath` de sélection | — | L5b |
| Pinceau, Crayon | `QPainterPathStroker` (largeur, bouts, jointures) | lissage du tracé à main levée (ajustement de Béziers), fermeture automatique | L5c |
| Forme de tache | `QPainterPathStroker` puis `united` avec les remplissages de même fil | taille du pinceau `[` et `]` | L5c |
| Arrondi | — | réduction de points par frottement (Smoothness) | L5c |
| Gomme de tracé, Joindre | `QPainterPath` + distance point-segment | coupe d'un tracé ouvert, jonction des extrémités | L5c |
| Concepteur de formes | `united`, `subtracted`, découpe en faces | parties cliquées ou glissées, Option retire | L5c |
| Gomme, Ciseaux, Cutter | `subtracted` (zone frottée), coupe d'un sous-chemin | cutter : coupe droite à 45° | L5c |
| Angle de remplissage | — | guides de direction, attribut `data-zigzag-satin` | L5c |
| Menu Tracé : décalage, contour, simplifier, arrondir les angles, inverser, nettoyer | `QPainterPathStroker` (décalage et contour) ; `simplified()` seulement pour fusionner les auto-intersections | réduction du nombre de points (pas d'équivalent Qt) ; arrondi des angles ; inversion du sens | L5d |
| 7 effets « Distorsion et transformation » | transformation de chaque élément du chemin (`QTransform` ne suffit pas) | hérissement, tremblement, torsion, zigzag… (formules à lire dans le Rust) | L5d |
| Menu Texte : casse, alignement | — | opérations sur le texte du lettrage | L5e |
| Vectoriser, Convertir en texte | `QPainterPath.addText` (police → chemin) | retour au texte | L5e |
| Texte curviligne | `QPainterPath.pointAtPercent`, `angleAtPercent` | crochets de début et fin, côté du texte | L5e |

Les réglages de ZigZag restent tels quels (jetons dans `id`). Le binaire s'occupe de la couture, de la sous-couche et des sauts.

## 6. Ordre de livraison

1. **L5a** : `PathSource`, outil Formes (5 formes), Pathfinder de base (4 opérations). Barre flottante de Formes.
2. **L5b** : plume, courbure, colonne satin, ancres, sélection directe et lasso. Barre flottante de Plume.
3. **L5c** : pinceau, crayon, forme de tache, arrondi, gomme de tracé, jonction, concepteur de formes, gomme, ciseaux, cutter, angle de remplissage. Barres flottantes de Pinceau, Forme de tache et Arrondi.
4. **L5d** : menu Tracé et effets de distorsion.
5. **L5e** : menu Texte.

Chaque lot : retirer le masquage des outils concernés (`available` dans `tool_specs()`), ajouter les commandes de menu dans `commands.table()`, tests, entrée de CHANGELOG.

## 7. Risques

- Fiabilité de `QPainterPath.simplified`, de `QPainterPathStroker` (décalages à angles vifs, tracés en boucle) : à tester avant de promettre le menu Tracé.
- Convention SVG des colonnes satin non documentée publiquement (§ 2).
- Équivalence de rendu entre notre aperçu (Qt) et la couture (ZigZag) : toujours vérifier par une conversion.
