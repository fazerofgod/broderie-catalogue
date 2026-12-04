# Broderie Catalogue

Catalogue macOS de motifs de broderie pour la BERNINA B 570 QE, avec envoi des `.EXP` vers une clé
Wi-Fi, réelle ou simulée.

## Lancer

```bash
./run.sh                   # crée .venv, installe les dépendances, lance main.py
# ou double-clic sur run_BroderieCatalogue.command (Finder)
# équivalent : scripts/dev.command ; environnement déjà prêt : .venv/bin/python main.py
./run.sh --fake            # machine et clé simulées, avec votre vrai catalogue
./run.sh --demo            # catalogue fictif, profil de données séparé
```

Au premier lancement, un assistant propose : composants, dossiers sources (le dossier par défaut est
prérempli s'il existe), clé Wi-Fi (détection, IP ou simulation) et configuration Wi-Fi de la clé.
Fermé avant la fin, il est reproposé au lancement suivant. Il se rejoue depuis
Fichier > Relancer l'assistant… ou Paramètres (⌘,). Ensuite, un écran d'état ne s'affiche que si un
point bloque (dossier introuvable, composant manquant) ou si vous le demandez dans Paramètres > Général.

Données : `~/Library/Application Support/BroderieCatalogue` (base SQLite, aperçus, journaux, carte SD
simulée). La variable `BRODERIE_DATA_DIR` remplace ce dossier (utile pour les essais). Le dossier des
données se change dans l'assistant ou les Paramètres.

## Partager l'application

L'app est autonome : rien à installer chez la personne qui la reçoit. **macOS 11 Big Sur minimum**
(cible : MacBook Pro Intel fin 2013). Ce plancher tient par les versions figées dans `requirements.txt`
(PySide6 6.7.3, onnxruntime 1.19.2) ; le build échoue si un binaire exige un macOS plus récent que
`MIN_OS` (étape « Version minimale de macOS »). Deux builds, un par type de Mac :

- Apple Silicon (M1…) : `build_BroderieCatalogue.command` → `build/` ;
- Intel : `build_BroderieCatalogue_Intel.command` → `build-intel/` (construit sous Rosetta).

Prérequis du Mac qui construit : **Python 3.12 « universal2 » de python.org**
(https://www.python.org/downloads/macos/, dernier installeur 3.12). Ni Homebrew (compilé pour le macOS
de la machine) ni Python 3.13+ (pas d'onnxruntime 1.19).

Limites sous Qt 6.7 : en thème Jour/Nuit forcé, la barre de titre suit l'apparence du système.

Chaque build produit une image disque à transmettre telle quelle, rangée dans `dist/` avec la plateforme
dans le nom : `dist/Broderie Catalogue (Apple Silicon).dmg` ou `dist/Broderie Catalogue (Intel).dmg`
(`--no-dmg` pour s'en passer). Ne partagez
jamais le `.app` seul (dossier servi par un NAS, zip naïf) : ses liens internes sont perdus, la signature
devient invalide et macOS l'annonce « endommagé ». L'image contient l'app, `Installer Broderie
Catalogue.command` (copie dans Applications, retrait de la quarantaine, ouverture), un raccourci
Applications et un `Lisez-moi.txt` ; le build vérifie la signature de l'app contenue dans l'image.

Chez le destinataire : l'app n'est pas notariée (compte Apple Developer payant). Ouvrir l'image, puis
l'installeur par clic droit > Ouvrir (Big Sur à Sonoma) ou Réglages Système > Confidentialité et sécurité
> « Ouvrir quand même » (macOS 15+). Sans installeur : glisser l'app dans Applications puis
`xattr -dr com.apple.quarantine "/Applications/Broderie Catalogue.app"`.

`packaging/app.conf` (dont `MIN_OS`) embarque `data/migrations` ; `packaging/Info.extra.plist` déclare l'usage du
réseau local (`NSLocalNetworkUsageDescription`, `NSBonjourServices`).

## Tester

```bash
.venv/bin/python -m pytest            # Qt en mode offscreen, données temporaires
```

Les tests UI (`tests/test_ui_*.py`, pytest-qt) utilisent `BRODERIE_DATA_DIR` temporaire, un faux
corpus généré, et des garde-fous (`tests/conftest.py`) qui interdisent tout scan du vrai corpus et
tout accès réseau hors boucle locale.

## Interface

- **Gauche** : blocs Machine, Bibliothèque, Dossiers, Étiquettes. Un clic sur le titre replie, « … »
  masque, Paramètres > Général réaffiche. ⌘-clic sur plusieurs dossiers les réunit.
- **Barre supérieure** : titre, pastille « Simulation », bouton Paramètres (roue crantée). Le thème
  Jour / Nuit / Auto se règle dans Paramètres > Général ou dans le menu Présentation.
- **Barre de la grille** (une rangée) : panneau gauche, type, recherche (largeur libre), curseur de taille
  des vignettes (− / + ; suit aussi ⌘+ / ⌘− / ⌘0 et le pincement), actualiser, panneau droit.
- **Grille** : une carte par motif, tous formats confondus (badges). « Sans EXP » : envoi impossible,
  la clé n'accepte que l'EXP et la conversion reste désactivée. Les cartes dont aucune variante n'est
  lisible sont masquées.
- **Droite** : Propriétés (avec la liste des variantes), Favoris, Activité. Un onglet est un `PanelTab`
  (`ui/widgets/right_panel.py`) : remplacer le troisième ne touche que `ui/main_window.py`.
- **Thème** : Jour, Nuit ou Auto (suit macOS).

| Action | Geste |
|---|---|
| Zoom | pincement, ⌘-molette, ⌘+ / ⌘− / ⌘0 |
| Aperçu ajusté | double-clic ou Espace ; flèches pour parcourir |
| Recherche, effacer les filtres | ⌘F, ⇧⌘F |
| Rescanner | ⌘R (⌥⌘R : tout réanalyser) |
| Voir la source | ⇧⌘O ou clic droit |
| Envoyer vers ma machine | ⌘↩ ou clic droit |
| Favori | ⌘D |
| Panneau gauche, droit | ⌥⌘S, ⌥⌘I |
| Onglets de droite | ⌥⌘1, ⌥⌘2, ⌥⌘3 |
| Vue Dossiers, Grille | ⌘1, ⌘2 |

## Regroupement des variantes

`core/grouping.py` calcule, après chaque analyse, le chef de carte (`lead_id`) et la source de l'aperçu :
format avec couleurs, sinon image, sinon tracé de l'EXP. Tout EXP est son propre chef ; les autres
formats le rejoignent si le nom et les dimensions concordent. Les filtres sont satisfaits par n'importe
quelle variante ; favoris, étiquettes et notes valent pour la carte. Les dossiers sources ne sont jamais
modifiés.

## Mode simulation (`fake`)

`ui/link.py` expose un seul état (`LinkState`) à l'interface ; `RealLink` ou `FakeLink` l'alimente. Le
mode s'active dans Paramètres > Général, le menu « … » du bloc Machine ou avec `--fake`. Il ne modifie
pas la connexion réelle enregistrée. Un envoi sans avertissement part directement dans la file
(onglet Activité) ; sinon le dialogue s'ouvre. Vers une vraie clé, le dialogue et ses confirmations
sont toujours affichés.

`emulation_key/` imite la clé (`/status`, `/files`, `/upload`, `/file`, `/wifi`). Paramètres > Lien :
en ligne ou non, signal, capacité, latence, débit, panne. Carte SD simulée : `simulator_sd/` dans le
dossier des données. Usage autonome : `python -m emulation_key --root DOSSIER --port 8080`.

Le signal vient du champ facultatif `rssi` de `/status` (dBm) : sans lui, aucune barre n'est affichée.

## Limites actuelles

- Aucun essai sur la machine ni sur une vraie clé.
- Changer l'emplacement des données recopie dossiers sources et réglages, mais pas le catalogue
  indexé : il est reconstruit par une nouvelle indexation. Les journaux restent dans l'ancien
  dossier jusqu'au redémarrage.
- Le mot de passe Wi-Fi est envoyé en clair en HTTP sur le réseau local ; il n'est ni enregistré ni
  journalisé et le champ est vidé après un envoi réussi. La clé ne gère que le Wi-Fi 2,4 GHz.
- En mode simulation, rien n'est réellement configuré.
- La découverte analyse le /24 local ; la liste Bonjour n'est pas utilisée (`bernina.local` testé).
- Un sondage de clé réseau en cours (délai max. 8 s) peut retarder l'arrêt de l'application de
  quelques secondes.
- Captures vérifiées en offscreen (1x, 2x, portrait) ; le rendu natif macOS, le pincement, le suivi du
  thème système et VoiceOver restent à éprouver à la main. Aucun essai sur Mac Intel.
