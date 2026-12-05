# Solutions concrètes — audit design v2 (4 décembre 2026)

Réponses point par point à `audit-design-2026-12-04-v2.md`. Trois analystes ont lu le code, chacun sur
un périmètre (envoi et alertes · fenêtre et vocabulaire · thème, focus et mouvement). Rien n'est encore
modifié. Les numéros de ligne sont ceux du code au 4 décembre au soir.

Effort : **S** < 1 h · **M** demi-journée · **L** plus d'une journée.

---

## 0. Ce que l'analyse change par rapport à l'audit

- **La conversion n'est pas désactivée par oubli.** `core/transfer.py:53` : « désactivée tant que le
  convertisseur EXP n'est pas arbitré : `core.convert` perd les coupes de fil » (une coupe devient un saut,
  `core/convert.py:75`). Ce drapeau ne bloque que la conversion *en mémoire* dans la fenêtre d'envoi. La
  conversion *sur disque* (bannière, `convert_service` → `convert_job`) l'ignore et accepte déjà cette perte.
  Le vrai verrou est `ui/link.py:173` (`if not has_exp: return "sans EXP"`).
- **Le tiroir Bobines ne doit pas être masqué** quand le stock est vide : c'est par lui qu'on ajoute une
  bobine (`spool_manager.py:753`). Seul son libellé « Stock vide » est redondant.
- **« BERNINA B 570 » a déjà une infobulle** (`machine_card.py:84`) ; il est coupé net au lieu d'être élidé.
- **`alert_bubble.py:86` et `convert_banner.py:61`** sont des icônes, pas des boutons : retirés du point K.
- **`general_settings.py:216`** (historique en lecture seule) peut rester en `NoFocus`.
- **PySide6 est épinglé en 6.7.3** pour macOS 11 : pas de `QAccessibleAnnouncementEvent`. On passe par
  pyobjc, déjà dans `requirements.txt`.
- **`tests/test_ui_theme.py:216` interdit `::item:focus`** dans le QSS (régression passée) : le focus des
  listes se dessine dans le code de peinture.

---

## 1. Décisions à prendre avant de coder

| # | Question | Recommandation |
|---|---|---|
| D1 | Autoriser « Convertir puis envoyer » sachant que les coupes de fil deviennent des sauts ? | **Oui, avec une confirmation** : « Convertir N motifs en EXP ? Les coupes de fil deviendront des sauts. » La bannière le fait déjà sans prévenir. |
| D2 | Couleur d'accent : indigo actuel, accent système macOS, ou sarcelle « Atelier » ? | **Sarcelle Atelier.** L'accent système (jaune, orange…) casse les contrastes exigés par `test_ui_theme.py:100-126` et la palette Qt est déjà entièrement remplacée. |
| D3 | ⌘W sur la fenêtre principale ? | **Ne fermer que les fenêtres secondaires** (Paramètres, aperçu, envoi, assistant). Sur la fenêtre principale, `close()` passe par `closeEvent` et quitte l'app. |
| D4 | Nom du tiroir de la page Bobines ? | **« Nuancier »** : c'est le catalogue de références, un autre objet, et le nom existe déjà dans le code. |
| D5 | Taille du texte réglable (L) ? | **Reporter.** Environ 98 tailles fixes réparties dans 41 fichiers. |

---

## 2. Lot 1 — Débloquer l'envoi et rendre l'interface honnête (P0)

### A / #1 — « Convertir puis envoyer » · M · risque moyen
- `ui/link.py:173` : supprimer `if not has_exp: return "sans EXP"`.
- `ui/main_window.py:1093` `send_selection` (et de même `_machine_dropped`, l. 1184) :
  ```python
  todo = [m.id for m in motifs if not m.unit_has_exp]
  if todo:
      if not dialogs.confirm(self, "Convertir en EXP", f"Convertir {plural(len(todo), 'motif', 'motifs')} en EXP ?",
                             "Les coupes de fil deviendront des sauts.", "Convertir puis envoyer"):
          return
      self._send_after_convert = [m.id for m in motifs]
      self.convert_units(todo); return
  ```
- À la fin de l'indexation qui suit la conversion (`_index_finished`, connecté l. 188) : reprendre
  `_send_after_convert`, resélectionner ces motifs et ouvrir la fenêtre d'envoi. Vider la liste en cas
  d'échec (`_convert_failed`) ou si rien n'a été converti.
- Libellés : `properties.send_btn`, `preview_dialog.send_btn` et l'action de menu affichent
  « Convertir puis envoyer » quand il n'y a pas d'EXP (un paramètre `needs_convert` dans `set_send_state`).
- Laisser `CONVERSION_ENABLED=False` (conversion en mémoire) intact.
- Tests : `test_link_fake.py:105,279-282`, `test_ui_send.py:142`. Ajouter un test : JEF →
  `send_selection` → conversion lancée, puis fenêtre d'envoi ouverte après l'indexation.

### B — Badge de la clé · S
`send_dialog.py:58` : extraire `_sync_badge()`, appelé à la fin de `_refresh` (l. 438) et de `_load_remote` :
```python
def _sync_badge(self):
    ready = self._loaded and not self._pf_problems and self._status is not None
    if self.simulated: txt, role = "SIMULATION", "simbadge"
    elif ready:        txt, role = "CLÉ PRÊTE", "realbadge"
    else:              txt, role = ("AUCUNE CLÉ" if not self._ctx.dongle.url else "CLÉ NON PRÊTE"), "mutedbadge"
    self.badge.setText(txt); self.badge.setProperty("role", role); style.repolish(self.badge)
```
Ajouter le rôle `mutedbadge` (neutre) dans `apply.py`. Remplacer aussi `"clé Bernina B570 QE"` (l. 65)
par `MACHINE_NAME` (déjà importé ailleurs depuis `ui.link`).

### C — Raisons de blocage · S
- `toast.py` `say()` : `ms = max(ms, 1800 + 55 * len(text))`, soit environ 4 s pour une phrase d'erreur.
- Ne **pas** ajouter de pause au survol : il faudrait retirer `WA_TransparentForMouseEvents`, et le toast
  capterait alors les clics sur la grille.
- Fenêtre d'envoi : afficher la raison dans un libellé d'alerte au-dessus du bouton Envoyer. `state_label`
  existe déjà (l. 446).

### D — Menus macOS · M
`main_window.py`, avec `_act` (l. 549) :
```python
self.act_copy     = self._act("Copier les fichiers", self.copy_selection_files, "Ctrl+C")   # → share.copy_to_clipboard
self.act_minimize = self._act("Réduire", self.showMinimized, "Ctrl+M")
w = mb.addMenu("Fenêtre"); w.addAction(self.act_minimize)
h = mb.addMenu("Aide");    h.addAction(self.act_wizard); h.addAction(self.act_startup)   # déplacés depuis Fichier
```
- Pas d'Annuler ni de Coller : il n'y a rien à annuler (aucun `QUndo*`, les suppressions sont confirmées)
  et rien à coller. Les champs de saisie gèrent déjà ⌘C et ⌘V.
- ⌘W : un `QShortcut(QKeySequence.StandardKey.Close, self, self.close)` dans chaque fenêtre secondaire (D3).
- macOS ajoute de lui-même un champ de recherche dans les menus au menu Aide.
- Tests : `test_qa_fixes.py:131` et `test_ui_catalogue.py:436` comparent des listes de menus.

### E / #6 — Focus visible dans les listes · M
- `ui/widgets/active_bar.py` (`ActiveBarTree`, base de l'arbre des dossiers et des mots-clés), dans `drawRow` :
  ```python
  if self.tokens and self.hasFocus() and index == self.currentIndex():
      painter.setPen(QPen(tk.qcolor(self.tokens.focus), 2)); painter.setBrush(Qt.BrushStyle.NoBrush)
      painter.drawRoundedRect(QRectF(option.rect).adjusted(BAR_W + 1, 1, -2, -1), 6, 6)
  ```
- Même anneau dans le delegate de `favorites_panel.py:58` et de la liste de mots-clés en popup.
- `TabFocus` sur `preview_dialog.py:205` (rotation) et `:224` (case « Ajuster au cadre »), et sur
  `library_switcher.py:601`.
- QSS : `QCheckBox::indicator:focus { border: 2px solid focus }` et
  `QToolButton[role="popaction"]:focus { background: hover }`.
- Supprimer la règle `apply.py:219`, redondante avec la ligne 212.

---

## 3. Lot 2 — Signal et vocabulaire

### #2 — Alertes réservées aux vrais problèmes · M
- `core/alerts.py:88` : retirer `SQL_NO_EXP` de `sql_any`. Ligne 143 : ne plus créer d'alerte `NO_EXP`.
  « Alertes » ne compte alors que les vrais problèmes, et « À convertir » garde sa vue.
- Garder `_no_exp` : la bulle « Convertir » s'en sert.
- Pastille neutre : `cards.py:119`, `t.warning` → `t.text2` ; libellé « À convertir ». Mettre à jour le
  texte d'accessibilité de `grid.py:79-91`.
- Vérifier le compteur `folders_tree.py:129`. Tests : `grep -rn "NO_EXP\|sql_any" tests/`.

### #3 / G / #14 — Un seul nom : « Bobines » · M
- Barre latérale `folders_tree.py:132` : « Couleurs » → « Bobines », précédée d'un séparateur non
  sélectionnable pour la sortir des filtres du catalogue.
- Page : « Mes bobines (n) » → « Bobines (n) ». Tiroir : « Mes bobines » → « Nuancier »
  (`nuancier/drawer.py:35`) ; « Stock vide » (l. 545) retiré.
- Doublon (G) : `spool_manager.py:247` `add_btn.setVisible(not is_empty)` quand la pile passe sur l'état
  vide. On garde le bouton de l'état vide. `_fit_actions` (l. 605-640) ne doit pas le réafficher.
- Poignée ⠿ : supprimer `_dots_pixmap` (`library_switcher.py:144-160`) et `handle` (l. 465-467, 502).
- Tests : `test_ui_alerts.py:283`, `test_ui_window.py:47`, `test_ui_spool_sheet.py:152-161,346`,
  `test_ui_nuancier.py:99,105,278`.

### #5 — Glossaire appliqué · M (beaucoup de tests)
Un sous-lot par terme, avec `pytest` entre chaque :

| Terme | Où | Tests |
|---|---|---|
| Tags → **Mots-clés** | `sidebar.py:12`, `general_settings.py:140,169,171,323`, `classify_panel.py:90,94,186,278,490`, `tags_panel.py:503,711,720,727`, `main_window.py:193,1590,1594,1610`, `autotag_service.py:274` | `test_ui_autotags.py:623,625,738` |
| modèle → **motif** | `convert_banner.py:27,32`, `convert_service.py:49,113` | `test_ui_alerts.py:310-347`, `test_ui_convert.py` |
| B570 → **BERNINA B 570 QE** | `send_dialog.py:65` → `MACHINE_NAME` | — |
| Vider / Effacer → **Retirer** (dans une liste) | `activity_panel.py:83`, `library_switcher.py:561,589`, « Effacer les tags auto » | — |
| Réanalyser / Relancer l'analyse → **Rescanner** | `main_window.py:565`, `general_settings.py:165,312` | — |

« Effacer le champ » (bouton ✕ d'un champ de recherche) peut rester : il s'agit d'effacer du texte.
Grep de contrôle : `grep -rnE '"[^"]*\b([Tt]ags?|modèles?|B570)\b' ui/`.

### #8 / #9 / F — Aperçu et Propriétés · S à M
- `preview_dialog.py:421` : « Sans EXP » → « À convertir ».
- `preview_dialog.py:434` : un libellé sous le bouton Envoyer qui donne la raison, comme
  `properties.send_note`.
- `properties.py:626` et `classify_panel.py:348` : `"JEF (sans exp, à convertir)"` → `"JEF · À convertir"`.
- « Fils (.INF) » : replié par défaut (`inf_section.py:75`, `COLLAPSE_OVER`). La fusion avec le nuancier
  viendra plus tard (M).
- F : `inf_section.py:61-70`, ligne sur deux étages. Nom en haut, « marque · référence » dessous, sans
  élision à gauche. Test : `test_ui_inf.py`.

### #13 — Une seule confirmation pour plusieurs mots-clés · S
`tags_panel.py:721` : remplacer la boucle de `delete_interactive` par `delete_many_interactive(ids)`, qui
pose une seule question (« Supprimer 4 mots-clés ? Ils sont retirés des motifs, les fichiers ne sont pas
modifiés. »), supprime tout puis appelle une seule fois `notify_tags()`.

### H — Bloc Mots-clés écrasé · S
`sidebar.py:21` : `MIN_ROWS_PX = 72` → `112` (4 lignes). Tests : grep `MIN_ROWS_PX|share_heights`.

---

## 4. Lot 3 — macOS, assistant, accessibilité

| # | Solution | Fichiers | Effort |
|---|---|---|---|
| I | `self.setButtonLayout([Cancel, Stretch, Back, Next, Commit, Finish])` après la ligne 34. Liste des dossiers : nom du dossier affiché, chemin complet en infobulle et en `Qt.UserRole` (vérifier que `remove_selected` ne lit pas `item.text()`). Texte : « Dossiers contenant vos motifs de broderie : ». | `onboarding/wizard.py`, `widgets/folders_widget.py:55,76-77` | S |
| J | Supprimer le `QDialogButtonBox` « Fermer » (`ui/settings.py:72-77`) et ajouter le `QShortcut` ⌘W (D3). Même chose dans l'assistant. | `ui/settings.py` | S |
| K | Constante `HIT = 28` dans `ui/style.py` ; `setFixedSize(style.HIT, style.HIT)` sur `tags_panel.py:158`, `sidebar.py:77`, `variants_list.py:95`, `activity_panel.py:41`. Icônes inchangées. | 4 fichiers | S |
| #11 | `apply.py:176` : `border: 1px solid {t.control_border}`. Ajouter `QLineEdit[invalid="true"] { border-color: {t.danger} }`. Dans `spool_dialogs.py:108`, appeler `unpolish`/`polish` après `setProperty`. | `apply.py`, `spool_dialogs.py` | S |
| #12 | Nouveau `ui/a11y.py`, `announce(text)` via pyobjc (`NSAccessibilityPostNotificationWithUserInfo`, annonce haute priorité, dans un `try` pour le mode offscreen). Appelé dans `Toast.say` : un seul point couvre environ 40 messages. | `ui/a11y.py`, `toast.py` | S |
| N | `anim.refresh_async()` lit `reduceMotion` dans un fil d'arrière-plan. Appelé par `ThemeController._app_state` à chaque retour au premier plan. Garde offscreen pour les tests. | `anim.py`, `theme/controller.py` | S |
| Raccourcis | `main_window.py:571` « Enregistrer en PDF » `Ctrl+Shift+S` → `Ctrl+Shift+E`. L. 593, barre latérale `Ctrl+Alt+S` → `Meta+Ctrl+S` (⌃⌘S). Vérifier les infobulles qui citent ⌥⌘S en dur. | `main_window.py` | S |
| Fenêtre étroite | Machine : utiliser `_ElidedLabel` (`library_switcher.py:430`, à déplacer dans `ui/style.py`). Bibliothèque : infobulle `f"{nom} : changer la bibliothèque"`. | `machine_card.py`, `library_switcher.py` | S |

---

## 5. Lot 4 — Visuel et mouvement

### #7 — Fils clairs, tuiles éblouissantes en nuit · S, puis M
1. **S** : `tokens.py:52` `NUIT.paper` `#f6f6f4` → `#dcdcd8`. Les vignettes sont transparentes, donc rien
   n'est à recalculer. Tests : `test_ui_theme.py:175` (`> 0.9` → `> 0.85`) ; `:141` est remplacé par le
   test du nouvel anneau de focus (point M).
2. **M**, tissu adaptatif : dans `ui/thumbs.py`, `render_image_ex` connaît déjà les couleurs des fils.
   Calculer la luminance moyenne et retenir `light = lum > 0.7` par motif. `grid._paint_paper` utilise
   alors un jeton `paper_dark` pour les motifs clairs. L'aperçu (`apply.py:277`) suivra dans un second temps.

### M — Focus des tuiles · S
`grid.py:298` : supprimer la branche en pointillé. Dessiner l'anneau à l'extérieur du papier, pour qu'il se
détache du fond et non du papier (et ne gêne plus le point #7) :
```python
if focus:
    p.setBrush(Qt.BrushStyle.NoBrush); p.setPen(QPen(tk.qcolor(t.focus), 2))
    p.drawRoundedRect(QRectF(paper).adjusted(-3, -3, 3, 3), RADIUS + 1, RADIUS + 1)
```
L'anneau intérieur « sélectionné et focus » (l. 303-306) devient inutile.

### O — Palette Atelier · S pour l'accent, M avec les neutres (D2)
| Jeton | Jour | Nuit |
|---|---|---|
| `accent`, `focus` | `#0f6e6b` | `#3baea8` |
| `selection` (texte blanc dessus) | `#0f6e6b` | `#1f7f7a` (la sarcelle claire ne donnerait que 2,7:1) |
| `soft` | `#d9eeec` | `#193634` |
| `selection_inactive` | `#d9dcdb` | — |

Neutres (passe M) : jour `left_b #f6f6f4`, `bar_a/left_a/right_a #ecedea`, `text #1f2328`,
`text2 #5e646c` ; nuit `#18191b`, `#202124`, `#ecece9`, `#a2a7ae`. Si `JOUR.left_b` devient `#f6f6f4`,
passer `JOUR.paper` à `#ffffff`. Les contrastes sont calculés à la main : `tests/test_ui_theme.py` les
validera.

### Mouvement et « À retirer » · S
- `anim.py:44` (et l. 84, 127, 148) : `OutCubic` → `OutQuint`. `anim.py:102` : `InCubic` → `OutCubic`.
- Infobulles : `tooltip.py`, mémoriser l'heure de fermeture (`dismiss`, l. 125). Si la suivante s'ouvre
  moins de 0,5 s après, l'afficher sans fondu (`popup`, l. 117).
- **Rebond** : supprimer `bounce` et `grow` (`grid.py:29,159,237,292,301-302,488,886-908`). Aucun test
  n'y fait référence.
- **Glissement du toast** : `toast.py:43` → `anim.fade_in(self, anim.FAST)`. Supprimer `anim.slide_in`,
  qui n'a pas d'autre appelant.
- **OutBack** : `grid.py:692` → `OutQuint`. Mettre à jour le commentaire de `test_ui_convert.py:222`.

### P2 restants
- **Typographie française** (M) : trois `plural` coexistent (`folder_query.py:50` est le bon pour le
  français, `filter_bar.py:21` et `share.py` doivent le rejoindre). Environ 30 « (s) » à migrer.
  - Espaces insécables : une fonction `nbsp()` dans `ui/style.py`, appliquée aux points d'entrée
    (`toast.say`, `dialogs.confirm/notify`, barre d'état) plutôt qu'aux 219 chaînes.
  - Chiffres tabulaires : le code de `quick_add.py:134` (`setFeature("tnum")`) devient un rôle de style
    `numeric`.
- **L, taille du texte** : reporté (D5). Première étape possible : QSS et grille seulement (M).

---

## 6. Orchestration proposée pour la mise en œuvre

Un lot à la fois : `coder-sonnet` applique, puis `reviewer-qa-sonnet` lance `pytest` et contrôle, avant le
lot suivant.

1. **Lot 1** (A, B, C, D, E) après les décisions D1 et D3.
2. **Lot 4 mouvement et M, #7 étape 1**. Ses fichiers (`anim`, `toast`, `tooltip`, `grid`, `tokens`) sont
   disjoints de ceux du lot 1 : il peut partir en parallèle dans un worktree isolé.
3. **Lot 2** (signal et vocabulaire), un sous-lot par terme.
4. **Lot 3** (macOS, assistant, accessibilité).
5. **O** (palette, D2), puis captures avant/après jour et nuit.
