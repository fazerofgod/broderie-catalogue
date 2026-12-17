# Installation

Broderie Catalogue s'installe de trois façons :

| Vous êtes… | Mode | Ce qu'il faut |
|---|---|---|
| Une personne qui veut seulement utiliser l'app | [1. Image disque (.dmg)](#1-installer-limage-disque-dmg) | Un Mac sous macOS 11 Big Sur ou plus récent |
| Quelqu'un qui veut lancer le code source | [2. Depuis les sources](#2-lancer-depuis-les-sources) | Python 3.12 de python.org |
| La personne qui fabrique l'app pour les autres | [3. Construire l'app](#3-construire-lapplication) et [4. Publier](#4-publier-une-version-et-mises-à-jour) | Python 3.12 « universal2 », Rosetta pour la version Intel |

---

## 1. Installer l'image disque (.dmg)

### Choisir la bonne image

| Votre Mac | Image à prendre |
|---|---|
| Puce Apple (M1, M2, M3, M4…) | `Broderie Catalogue vX.Y.Z (Apple Silicon).dmg` |
| Processeur Intel (Mac jusqu'à 2020 environ) | `Broderie Catalogue vX.Y.Z (Intel).dmg` |

Pour savoir quel Mac vous avez : menu  > **À propos de ce Mac**. La ligne « Puce » indique Apple, la
ligne « Processeur » indique Intel.

L'app est autonome : Python, Qt, le modèle de reconnaissance d'images et les nuanciers sont inclus. Il
n'y a rien d'autre à installer. Il faut **macOS 11 Big Sur ou plus récent**. La machine la plus ancienne
visée est un MacBook Pro Intel de fin 2013.

### Installer

1. Double-cliquez sur le `.dmg`. Une fenêtre s'ouvre avec l'app, `Installer Broderie Catalogue.command`,
   un raccourci Applications et un `Lisez-moi.txt`.
2. Lancez **`Installer Broderie Catalogue.command`** :
   - **Big Sur à Sonoma (11 à 14)** : clic droit > **Ouvrir**, puis **Ouvrir** dans la fenêtre d'avertissement ;
   - **macOS 15 et plus récent** : double-cliquez, refermez l'avertissement, puis ouvrez **Réglages
     Système > Confidentialité et sécurité** et cliquez **« Ouvrir quand même »**.
3. L'installeur :
   - copie l'app dans `/Applications`, ou dans `~/Applications` si `/Applications` n'est pas inscriptible ;
   - refuse de continuer si l'app est déjà ouverte ;
   - retire la quarantaine ;
   - vérifie la signature ;
   - ouvre l'app.

> Pourquoi cet avertissement (« Apple ne peut pas vérifier qu'il ne contient pas de logiciels
> malveillants ») ? L'app est signée localement, mais elle n'est pas notariée par Apple, ce qui demande
> un compte Apple Developer payant. Une fois ce compte configuré (section 3, « Notarisation »), le build
> notarise les deux versions et l'avertissement disparaît sur tous les Mac : il suffit alors de glisser
> l'app dans Applications. Le `Lisez-moi.txt` de chaque image dit si elle est notariée.

### Installer à la main (sans l'installeur)

Glissez l'app dans le raccourci **Applications**, puis tapez dans le Terminal :

```bash
xattr -dr com.apple.quarantine "/Applications/Broderie Catalogue.app"
```

### Premier lancement

Un assistant en 5 étapes s'ouvre. Il est détaillé dans [FONCTIONNALITES.md](FONCTIONNALITES.md#assistant-de-premier-lancement).
Les étapes sont : composants, dossiers de motifs à indexer, clé Wi-Fi BERNINA, Wi-Fi de la clé, récapitulatif.
Si vous le fermez avant la fin, il revient au lancement suivant. Pour le rejouer : **Aide > Relancer
l'assistant…** ou **Paramètres > Avancé**.

### Où sont les données

| Contenu | Emplacement |
|---|---|
| Base du catalogue, réglages, journaux, carte SD simulée | `~/Library/Application Support/BroderieCatalogue` |
| Vignettes (cache, peut être vidé sans risque) | `~/Library/Caches/BroderieCatalogue` |
| Sauvegardes automatiques | `~/Documents/Broderie Catalogue/Sauvegardes` |
| Vos motifs | Là où ils sont : l'app **ne modifie jamais** vos dossiers sources (sauf la conversion en EXP, voir les fonctionnalités) |

Vous pouvez changer le dossier des données dans l'assistant ou dans **Paramètres > Bibliothèques**.

### Mettre à jour

L'app peut chercher elle-même les nouvelles versions. Voir la section [4](#4-publier-une-version-et-mises-à-jour).
Sinon, installez simplement la nouvelle image par-dessus : vos données ne sont pas touchées.

### Désinstaller

1. Mettez `Broderie Catalogue.app` à la Corbeille.
2. Si vous voulez aussi effacer les données, supprimez `~/Library/Application Support/BroderieCatalogue`
   et `~/Library/Caches/BroderieCatalogue`. Faites une sauvegarde avant si vous voulez pouvoir revenir.

Vos dossiers de motifs ne sont jamais supprimés.

---

## 2. Lancer depuis les sources

Prérequis : **Python 3.12** installé depuis python.org (https://www.python.org/downloads/macos/).
`run.sh` accepte 3.10 à 3.12. Python 3.13 et plus ne conviennent pas, faute d'onnxruntime 1.19.

```bash
git clone https://github.com/fazerofgod/broderie-catalogue.git
cd broderie-catalogue
./run.sh                 # crée .venv, installe requirements.txt, lance main.py
```

Pour lancer sans Terminal, double-cliquez sur `_Run_BroderieCatalogue.command` dans le Finder.
`scripts/dev.command` fait la même chose. Une fois l'environnement prêt, `.venv/bin/python main.py` suffit.

### Options

| Option | Effet |
|---|---|
| `--fake` | Machine et clé **simulées**, avec votre vrai catalogue |
| `--demo` | Catalogue **fictif**, dans un profil de données séparé (pour une démo ou des essais) |

```bash
./run.sh --fake
./run.sh --demo
```

### Variables d'environnement

| Variable | Rôle |
|---|---|
| `BRODERIE_DATA_DIR` | Remplace le dossier des données (pratique pour tester sans toucher au vrai catalogue) |
| `BRODERIE_CACHE_DIR` | Remplace le dossier du cache des vignettes |
| `BRODERIE_SKIP_PREFLIGHT` | Saute la vérification des composants au démarrage |

En mode source, la mise à jour automatique est désactivée : faites `git pull`.

### Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

Les tests d'interface (`tests/test_ui_*.py`, pytest-qt) tournent sans fenêtre (Qt offscreen), dans un
`BRODERIE_DATA_DIR` temporaire, sur un faux corpus généré. Les garde-fous de `tests/conftest.py`
interdisent de scanner le vrai corpus et de toucher au réseau hors boucle locale.

---

## 3. Construire l'application

### Prérequis du Mac qui construit

- **Python 3.12 « universal2 » de python.org**, dernier installeur 3.12. Homebrew ne convient pas : il
  compile pour le macOS de la machine. Python 3.13+ non plus : pas d'onnxruntime 1.19.
- **Rosetta**, pour la version Intel sur un Mac Apple Silicon. Le script propose de l'installer.

### Construire

Double-cliquez sur **`_Build_BroderieCatalogue.command`**. Il construit les deux versions l'une après l'autre :

| Version | Dossier de build | Image produite |
|---|---|---|
| Apple Silicon | `build/` | `dist/Broderie Catalogue vX.Y.Z (Apple Silicon).dmg` |
| Intel (sous Rosetta) | `build-intel/` | `dist/Broderie Catalogue vX.Y.Z (Intel).dmg` |

`packaging/build_app.sh` accepte les options suivantes. `_Build_BroderieCatalogue.command` transmet
`--install` et `--no-dmg`.

| Option | Effet |
|---|---|
| `--native` | Seulement l'architecture de la machine |
| `--intel` | Version Intel sous Rosetta, dans `build-intel/` |
| `--dmg` / `--no-dmg` | Produire ou non l'image disque (produite par défaut) |
| `--install` | Copier l'app dans `~/Applications` |
| `--open` | Ouvrir l'app après le build |

### Ce que vérifie le build

- **Version minimale de macOS** : le build échoue si un binaire embarqué exige un macOS plus récent que
  `MIN_OS` (11.0). Ce plancher tient grâce aux versions figées de `requirements.txt` : PySide6 6.7.3,
  onnxruntime 1.19.2, protobuf 6.33.5. **Ne montez pas ces versions** sans relancer cette vérification,
  car chaque montée relève le minimum macOS.
- **Signature** : signature locale (`SIGN_IDENTITY`, « Local Code Signing » par défaut,
  `packaging/create_signing_identity.sh` la crée), puis vérification de l'app contenue dans le `.dmg`.
- **Réseau local** : `packaging/Info.extra.plist` déclare `NSLocalNetworkUsageDescription` et
  `NSBonjourServices`. Sans eux, macOS bloquerait l'accès à la clé.

`packaging/app.conf` centralise `VERSION`, `BUILD_NUMBER`, `MIN_OS`, `SIGN_IDENTITY`, l'icône et les
données embarquées (`data/migrations`, nuanciers, modèle).

### Notarisation (plus d'alerte de sécurité sur les autres Mac)

Une seule fois, sur le Mac qui construit : double-cliquez sur `config_DeveloperID_BroderieCatalogue.command`.
Il faut être membre du programme Apple Developer (payant). Le script :

1. crée la demande de certificat (la clé privée reste sur ce Mac), ouvre la page Apple où obtenir le
   certificat « Developer ID Application », puis l'importe dans le trousseau ;
2. enregistre l'accès à la notarisation (identifiant Apple, Team ID, mot de passe pour app) dans le
   trousseau, sous le profil `broderie-notary`.

Ensuite, chaque `_Build_BroderieCatalogue.command` signe avec le runtime renforcé
(`packaging/entitlements.plist`), envoie l'app puis l'image disque à Apple, agrafe les tickets et affiche le
verdict de Gatekeeper pour chaque `.dmg`. Si Apple refuse, le build échoue et affiche le rapport d'Apple.
Sans certificat, le build signe localement comme avant et prévient que l'image n'est pas notariée.

### Partager

Transmettez **toujours le `.dmg`**, jamais le `.app` seul. Un dossier servi par un NAS ou un zip naïf
casse les liens internes, la signature devient invalide et macOS déclare l'app « endommagée ».

---

## 4. Publier une version et mises à jour

### Numéro de version

Il est écrit à un seul endroit : `VERSION` dans `packaging/app.conf`, au format `X.Y.Z` ou `X.Y.Z-beta.N`.
`core/version.py`, le build et la publication le lisent. Dans l'app figée, c'est `CFBundleShortVersionString`.

### Publier (développeur)

Prérequis (une fois) : `brew install gh` puis `gh auth login` ; Rosetta et un Python 3.12 « universal2 »
(python.org) pour la version Intel ; le dépôt GitHub doit être **public** pour que les visiteurs et la mise à
jour intégrée puissent télécharger les fichiers.

1. Montez `VERSION` dans `packaging/app.conf`.
2. Dans `CHANGELOG.md`, renommez `## [Non publié]` en `## X.Y.Z — AAAA-MM-JJ` et recréez un `## [Non publié]` vide.
3. Double-cliquez sur `_PushGit_BroderieCatalogue.command` (commit + push, puis « Publier aussi une release ? »), ou tapez :

```bash
bash packaging/publish_release.sh [--beta] [--notes-file F] [--yes] [--dry-run] [--skip-tests] [--skip-build] [--no-git]
```

Le script, qui s'arrête avec un message clair à la première erreur :
- vérifie la version, `gh` (installé et connecté), la visibilité du dépôt (alerte s'il est privé), qu'aucune
  release `vX.Y.Z` n'est déjà publiée (un **brouillon** laissé par une publication interrompue est repris) et la
  section du CHANGELOG ;
- vérifie Git : branche (alerte hors `main`), modifications non commitées (propose un commit « Version X.Y.Z »),
  tag existant ;
- lance les tests (`--skip-tests` pour sauter, ~8 min) ;
- construit Apple Silicon puis Intel (`packaging/build_app.sh`, `--skip-build` pour réutiliser `dist/`) ;
- contrôle que les deux `.dmg` contiennent l'app à la bonne version, les prépare sous les noms
  `BroderieCatalogue-vX.Y.Z-arm64.dmg` et `BroderieCatalogue-vX.Y.Z-x86_64.dmg`, écrit `SHA256SUMS.txt` ;
- affiche le récapitulatif et demande confirmation (`--dry-run` : affiche les commandes sans rien exécuter) ;
- crée le tag annoté, pousse la branche et le tag, crée la release en brouillon, y envoie les trois fichiers,
  puis la publie (marquée « Latest » si stable).

Les fichiers temporaires sont supprimés à la fin ; les `.dmg` de `dist/` sont conservés. Les noms sans espace
sont ceux que cherche la mise à jour intégrée (`core/updater.py`) ; elle reconnaît aussi les anciens noms.

Il prend les notes de version dans cet ordre : `--notes-file`, sinon `RELEASE_NOTES.md`, sinon la section
`## X.Y.Z` de `CHANGELOG.md`, sinon une saisie. Une pré-version (`-beta.N`) exige `--beta`.

### Mise à jour automatique (côté utilisateur)

Réglages : **Paramètres > Général > Mises à jour**.
- Recherche automatique au plus une fois toutes les 24 h, sur le canal **Stable** ou **Bêta**.
- Boutons : **Vérifier maintenant**, **Télécharger**, **Installer et relancer**, **Ignorer cette version**.
- Quand une version est disponible, un bouton « Version X disponible » apparaît dans la barre d'état.

L'app télécharge le `.dmg` de son architecture, contrôle le SHA-256, la signature et l'identifiant de
l'app, remplace l'app puis se relance. L'ancienne version reste en `.old` jusqu'à la réussite. Si le
dossier de l'app n'est pas inscriptible, l'image s'ouvre pour l'installeur habituel. Aucune mise à jour
ne s'installe pendant une indexation, une conversion ou un envoi.

> ⚠️ **Le dépôt GitHub est privé.** La mise à jour automatique interroge l'API **publique** des GitHub
> Releases, sans jeton. Tant que le dépôt reste privé, les personnes qui reçoivent l'app ne verront
> **aucune** mise à jour : envoyez-leur le nouveau `.dmg` à la main. Pour que les mises à jour
> fonctionnent, le dépôt (ou au moins ses releases) doit être public.

---

## 5. Sauvegarde, restauration et dépannage

### Sauvegarder et restaurer

Réglages : **Paramètres > Bibliothèques > Sauvegarde et restauration**.

- **Archive** : `Broderie Catalogue – sauvegarde AAAA-MM-JJ.broderiebackup`. Elle contient réglages,
  bobines, registre des bibliothèques, copie cohérente de chaque base et icônes. Elle ne contient ni les
  vignettes ni vos motifs.
- **Fréquence** : chaque semaine par défaut, ou jour, mois, jamais. 8 archives sont conservées (de 1 à 99).
- **Boutons** : **Sauvegarder maintenant**, **Restaurer…**.
- **Restaurer** : choisissez ce qu'il faut restaurer (réglages, bobines, bibliothèques) puis le mode.
  - **Fusionner** (par défaut) : rien n'est écrasé.
  - **Remplacer** : l'état actuel est sauvegardé avant toute étape destructive.
  - Les empreintes sont vérifiées. Une bibliothèque restaurée arrive comme **nouvelle** bibliothèque.

### Dépannage

| Problème | Solution |
|---|---|
| « L'app est endommagée et ne peut pas être ouverte » | L'app a été copiée hors du `.dmg` ou zippée. Réinstallez depuis le `.dmg`, ou lancez `xattr -dr com.apple.quarantine "/Applications/Broderie Catalogue.app"` |
| « Développeur non identifié » | Clic droit > Ouvrir (macOS 11 à 14), ou Réglages Système > Confidentialité et sécurité > Ouvrir quand même (macOS 15+) |
| La clé n'est pas trouvée | Le Mac et la clé doivent être sur le même réseau local. La détection analyse le /24 local et teste `bernina.local`. Sinon saisissez l'adresse IP dans **Paramètres > Clé > Lien** puis **Tester** |
| La clé ne rejoint pas le Wi-Fi | La clé ne gère que le **2,4 GHz** |
| macOS demande l'accès au réseau local | Acceptez : c'est indispensable pour parler à la clé |
| Un dossier source est introuvable | L'écran d'état le signale au lancement. Rebranchez le disque ou mettez à jour le dossier dans **Paramètres > Bibliothèques** |
| Envoyer un rapport de bug | **Paramètres > Avancé > Exporter un rapport…** crée un `.zip` (version, configuration, journaux récents ; ni motifs, ni mots de passe, dossier personnel masqué) |
| Vignettes fausses ou lentes | **Paramètres > Bibliothèques > Vider le cache et recharger** |
