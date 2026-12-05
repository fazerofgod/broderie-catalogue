# Audit design v2 — Broderie Catalogue (4 décembre 2026, soir)

Refait sur l'état actuel du code, à partir de 58 captures offscreen à jour (jour / nuit, 1440×900 et 1024×700).
Trois auditeurs en parallèle, chacun avec un skill :

| Angle | Skill | Périmètre |
|---|---|---|
| Conformité macOS | `apple-design` (HIG) | menus, raccourcis, fenêtres, mode sombre, accessibilité |
| UI / UX | `ui-ux-pro-max` | hiérarchie, couleur, composants, contenu, suivi de l'audit du matin |
| Principes et finition | `design-is` (Dieter Rams) + `emil-design-eng` | utilité, honnêteté, sobriété, interactions, mouvement |

Les constats ont été dédoublonnés et les plus graves revérifiés dans le code. Voir aussi
`audit-ui-ux-2026-12-04.md` (audit du matin, qui reste la référence pour la direction visuelle « Atelier »
et le glossaire).

---

## 1. Suivi de l'audit du matin

| # | Point | Statut | Preuve |
|---|---|---|---|
| 1 | Conversion contradictoire | ❌ toujours là | `core/transfer.py:55` affiche en dur « La conversion en EXP n'est pas encore disponible », alors que `ui/convert_service.py` convertit déjà. Captures 02, 03, 07 et 11. |
| 2 | Alertes partout | ❌ | 30 cartes sur 32 ont ⚠ et « Sans EXP » (01). « Alertes 30 » et « À convertir 30 » désignent le même état. |
| 3 | Trois noms pour les bobines | ❌ | « Couleurs » dans la barre latérale (`folders_tree.py:94,132`), « Mes bobines » sur la page, tiroir « Stock vide » (05). |
| 4 | Fenêtre d'envoi technique | ❌ | Tableau à 6 colonnes, 3 cases à cocher, « 8.3 » (07). |
| 5 | Vocabulaire | 🟡 partiel | « Envoyer vers ma machine » est homogène. Restent « Tags » (`sidebar.py:12`, `general_settings.py:169`), « modèles » et « Bernina B570 QE » (`send_dialog.py:64`). |
| 6 | Focus clavier | 🟡 | `:focus` ajouté sur boutons, champs et curseurs (`apply.py:79,131,142,180,271`). Restent le `border: 0` des listes et arbres (`apply.py:219`), `outline: 0` (l. 161, 207, 213, 286, 289) et des `NoFocus` (`preview_dialog.py:205,224`, `library_switcher.py:601`, `general_settings.py:216`). |
| 7 | Fils clairs / tuiles en nuit | ❌ | Fils jaunes presque invisibles ; tuiles blanches éblouissantes en nuit (01). |
| 8 | Aperçu | 🟡 | Le titre de fenêtre est posé (`preview_dialog.py:501`). Restent « JEF · Sans EXP », un Envoyer grisé sans raison et des icônes sans libellé (03). |
| 9 | Propriétés | ❌ | « JEF (sans exp, à convertir) », « Fils (.INF) » en double du nuancier, sections non repliables (02). |
| 10 | Paramètres fourre-tout | ✅ corrigé | Six onglets (06). |
| 11 | Contours des champs | 🟡 | `control_border` est appliqué aux cases, boutons et curseurs. Les champs gardent `border: 1px solid transparent` (`apply.py:176`) ; `invalid` n'a pas de style. |
| 12 | VoiceOver | 🟡 | « Réduire les animations » est lu (`anim.py:23`). Aucune annonce VoiceOver : le `announce` de `main_window.py` est un booléen interne. |
| 13 | Confirmations | 🟡 | Le retrait de dossier est confirmé (`main_window.py:1435`). La suppression groupée de mots-clés n'a pas été vérifiée. |
| 14 | Barre latérale | 🟡 | La poignée ⠿ décorative reste (`library_switcher.py:145`). « Couleurs » reste mêlé aux filtres. |

**Bilan : 1 point corrigé, 7 partiels, 6 toujours là.** Le lot P0 du matin n'a pas été entamé.

---

## 2. Nouveaux constats

### P0 — parcours cassé ou interface trompeuse

| # | Constat | Preuve | Correction |
|---|---|---|---|
| A | **Le parcours central est bloqué.** Sur la démo, 30 motifs sur 32 ne peuvent pas être envoyés : Envoyer est grisé partout, alors que la conversion existe. *(Rams : utile ❌)* | `transfer.py:55`, `properties.py:504`, captures 02, 03, 07 | Brancher `convert_service` dans l'envoi : un bouton par défaut « Convertir puis envoyer » quand il n'y a pas d'EXP. Supprimer `CONVERSION_DISABLED_TEXT`. |
| B | **Le badge « CLÉ RÉELLE » ment.** Il s'affiche en vert dès que l'on n'est pas en simulation, même avec « (non configurée) » juste à côté. *(Rams : honnête ❌)* | `send_dialog.py:58-64`, capture 07 | Badge calculé sur l'état réel : « Aucune clé » (neutre), « Clé prête » (vert), « Simulation ». |
| C | **Les raisons de blocage disparaissent trop vite.** Le toast reste 2,6 s fixes, sans pause au survol et sans clic possible ; c'est pourtant lui qui annonce « Envoi indisponible : … ». | `toast.py:9,16`, `main_window.py:1102,1192` | Durée selon la longueur (≥ 4 s pour une erreur), pause au survol. Mieux : afficher la raison dans la fenêtre, pas dans un toast. |
| D | **Menus macOS standard absents.** Pas de menu Fenêtre ni Aide, pas de ⌘W ou ⌘M, et le menu Édition n'a ni Annuler, ni Copier, ni Coller. | `main_window.py:657-676` (4 menus seulement) | Menu Fenêtre (Réduire ⌘M, Fermer ⌘W), menu Aide, `QKeySequence.StandardKey` pour Annuler, Copier et Coller. |
| E | **Focus invisible dans les listes et arbres** (navigation au clavier impossible à suivre). | `apply.py:219`, `outline: 0` (l. 161, 207, 213, 286, 289) | Anneau de focus dessiné par les delegates ; `TabFocus` sur les 4 contrôles en `NoFocus`. |

### P1 — confort, lisibilité, accessibilité

| # | Constat | Preuve | Correction |
|---|---|---|---|
| F | Fil tronqué des deux côtés : « Bleu lett… …ira Rayon 1000 ». | 02 | Deux lignes (nom / marque + référence). |
| G | Page Bobines redondante : deux « Ajouter une bobine… », titre « Mes bobines » répété dans le tiroir, panneau droit vide. | 05 | Un seul bouton ; tiroir masqué quand le stock est vide. |
| H | Le bloc Tags de la barre latérale est écrasé à environ 2 lignes, avec une barre de défilement minuscule. | 01, 12 | Hauteur minimale, ou bloc replié quand il n'y a aucun mot-clé. |
| I | Boutons de l'assistant : « Retour / Continuer / Fermer ». « Fermer » à droite du bouton par défaut va contre l'usage macOS. L'assistant affiche aussi des chemins bruts et dit « motifs (.exp) » alors qu'il indexe aussi PES et JEF. | 08 | « Fermer » à gauche ; nom du dossier plutôt que chemin complet ; texte « vos motifs de broderie ». |
| J | Paramètres avec un bouton « Fermer ». Sur macOS, les réglages s'appliquent tout de suite et la fenêtre se ferme par ⌘W. | 06 | Retirer le bouton, brancher ⌘W. |
| K | Zones de clic de 16 à 22 px, sous les 28 pt recommandés. | `sidebar.py:77`, `tags_panel.py:158`, `variants_list.py:95`, `activity_panel.py:41`, `alert_bubble.py:86`, `convert_banner.py:61` | Zone de clic de 28 px, icône inchangée. |
| L | Taille du texte non réglable : `FS_BODY` est fixe et les cartes ont des hauteurs fixes. | `apply.py:72` | Réglage « Taille du texte » (×0,9 à ×1,3) dans Paramètres > Général. |
| M | Focus des tuiles en pointillé de 2 px : visuellement agité. | `grid.py:298` | Trait plein de 2 px, couleur `focus`, décalé de 2 px. |
| N | « Réduire les animations » est lu une seule fois, par un `subprocess` sur le fil de l'interface. | `anim.py:17-34` | Relire à `ApplicationActivate`, hors du fil de l'interface. |
| O | La sélection et l'accent restent en indigo fixe, sans suivre la couleur d'accentuation du système ni adopter la palette « Atelier ». | 01, `style_proxy.py:12` (Fusion) | Trancher : accent système **ou** palette Atelier (voir § 2 de l'audit du matin). |

### P2 — finitions

- **Mouvement** : courbe par défaut `OutCubic` trop molle pour 90 à 180 ms → `OutQuint` (`anim.py:44`, déjà utilisé par `drawer.py:44`). Sortie en `InCubic` → `OutCubic` 120 ms (`anim.py:102`). Infobulles enchaînées sans fondu si la précédente s'est fermée il y a moins de 500 ms (`tooltip.py:32,120`).
- **Raccourcis** : `⇧⌘S` est pris par « Enregistrer en PDF » (`main_window.py:571`) alors que macOS le réserve à « Enregistrer sous ». Barre latérale en `⌥⌘S` au lieu de `⌃⌘S`.
- **Fenêtre étroite (1024)** : « BERNINA B 570 » et « Ma biblio… » coupés, sans infobulle (12).
- **Typographie française** : espaces insécables, pluriels, chiffres tabulaires. Lot P2 du matin, non entamé.

---

## 3. À retirer

- **Rebond de sélection** `grow = 1.8 * sin(π·bounce)` (`grid.py:301`) : il joue à chaque clic sur une tuile.
- **Glissement de 10 px du toast** (`toast.py:43`) : garder le fondu seul (120 ms).
- **`OutBack` sur le tampon de conversion** (`grid.py:692`) : ce dépassement ludique n'a pas sa place dans un outil de précision.
- **⚠ sur les tuiles** sauf pour les vrais problèmes. « Sans EXP » devient une pastille neutre.
- **Poignée ⠿** du menu des bibliothèques, et le second « Ajouter une bobine… ».

---

## 4. Ce qui va bien

- Le mode nuit est cohérent partout, assistant compris, et le thème Auto suit macOS (`controller.py:40,71`).
- Les Paramètres sont découpés en 6 onglets lisibles.
- Les actions sont centralisées (`_act`) avec les rôles macOS corrects (Préférences, Quitter).
- Les noms accessibles sont posés presque partout ; les contrastes de texte sont bons en jour comme en nuit.
- Le survol des boutons est sobre (voile 6 %, pression 14 %) et le survol des tuiles est bien réglé (120 ms).
- Les états vides sont explicatifs et la barre d'état est utile.

---

## 5. Écartés (faux positifs)

- **Assistant clair en mode nuit** : faux, il est bien sombre (08_*_nuit).
- **« 3 modèles » dans la bannière contre 30 à convertir** : artefact de capture, la bannière a été forcée avec 3 ids factices. Le mot « modèles » reste à corriger (glossaire).
- **Chemins `/private/var/…pytest…`** dans le menu des bibliothèques et l'assistant : dossier de test. L'affichage du chemin complet reste un vrai sujet (point I).
- **`RuntimeError` de `micro_fx` à l'ouverture des Paramètres** : non reproduit en 9 scénarios. Seul accès non protégé : `micro_fx.py:72`. À surveiller avec un traceback réel.

---

## 6. Ordre de mise en œuvre conseillé

1. **Débloquer l'envoi (A, B, C + #1)** : conversion dans l'envoi, badge honnête, raison affichée dans la fenêtre. C'est le seul lot qui change ce que l'utilisatrice peut *faire*.
2. **Signal et vocabulaire (#2, #3, #5, F, G, H)** : alertes réservées aux vrais problèmes, un seul nom « Bobines », « mots-clés ».
3. **macOS et clavier (D, E, I, J, K, #6)** : menus standard, focus visible, ordre des boutons, zones de clic.
4. **Fenêtre d'envoi guidée (#4)** et **Propriétés restructurées (#9)**.
5. **Finitions** : mouvement (§ 3 et P2), taille du texte (L), palette (O), typographie française.
