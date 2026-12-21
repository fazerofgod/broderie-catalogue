# Broderie Catalogue

Application macOS qui catalogue vos motifs de broderie et les envoie à une **BERNINA B 570 QE** par sa
clé Wi-Fi. La clé peut être réelle ou simulée.

> [!TIP]
> **Clé recommandée : LILYGO T-Dongle S3.** Le projet a été optimisé pour cette clé
> ([fiche du fabricant](https://lilygo.cc/en-us/products/t-dongle-s3)), disponible à l'achat en France
> [sur Amazon](https://www.amazon.fr/dp/B0BK9162QY?ref=ppx_yo2ov_dt_b_fed_asin_title).
> L'app installe elle-même son logiciel (Réglages › Clé › « Configurer une nouvelle clé »).
>
> <a href="https://lilygo.cc/en-us/products/t-dongle-s3"><img src="https://m.media-amazon.com/images/W/BW_MEDIAX_AVIF_MEASUREMENT_1306696-T4/images/I/615+PTSSAmL._AC_SL1000_.jpg" alt="Clé LILYGO T-Dongle S3" width="320"></a>

## Comment ça marche

```
Mac (Broderie Catalogue)  ──Wi-Fi──▶  clé LILYGO T-Dongle S3  ──USB──▶  BERNINA B 570 QE
```

La clé se branche sur la machine comme une clé USB ordinaire ; l'app lui envoie les motifs par le Wi-Fi de la
maison. Le parcours complet, une seule fois puis à chaque broderie :

1. **Se procurer le matériel** : la clé LILYGO T-Dongle S3 ([fabricant](https://lilygo.cc/en-us/products/t-dongle-s3) ·
   [Amazon France](https://www.amazon.fr/dp/B0BK9162QY?ref=ppx_yo2ov_dt_b_fed_asin_title)) et une carte **microSD formatée en FAT32**, insérée dans le connecteur USB de la clé.
2. **Installer l'app** sur le Mac (voir [Téléchargement](#téléchargement)). Le Mac doit être sur le même Wi-Fi
   que celui que vous donnerez à la clé.
3. **Configurer la clé** (2 à 5 minutes, une seule fois) : « Configurer une nouvelle clé… » (bloc Machine,
   barre latérale ou Réglages › Clé). L'assistant enchaîne quatre étapes, affichées en haut de sa fenêtre :
   1. **Logiciel** : branchez la clé sur le Mac **en maintenant son bouton BOOT**. Dès qu'elle est détectée,
      le bouton principal devient « Installer le logiciel » : cliquez, l'app installe le logiciel Broderie et
      la clé redémarre seule.
   2. **Wi-Fi** : clé rebranchée **normalement** (elle apparaît comme un disque). Choisissez le réseau
      (**2,4 GHz** : la clé ne capte pas le 5 GHz) et saisissez son mot de passe, obligatoire —
      « Reprendre celui du Mac » remplit tout depuis le trousseau. « Continuer » l'écrit sur la clé et l'éjecte.
   3. **Liaison** : la clé redémarre sur votre Wi-Fi, l'app la retrouve et l'enregistre.
   4. **Prête** : la clé est reliée à l'app.
4. **Brancher la clé sur la machine** : débranchez-la du Mac (inutile de l'éjecter) et branchez-la sur le port
   USB de la BERNINA. Écran de la clé : **vert** = prête, **orange** = réception en cours, **bleu** = Wi-Fi à
   configurer.
5. **Broder** : dans l'app, clic droit sur un motif › « Envoyer vers ma machine » (ou glissez-le sur la machine,
   en bas à gauche). L'app vérifie le motif (taille, cerceau, format, conversion en EXP si besoin) puis l'envoie ;
   ouvrez-le ensuite depuis l'écran de la machine.

Sans clé, `./run.sh --fake` simule la machine et la clé pour tout essayer.

## Téléchargement

**[⬇ Télécharger la dernière version](https://github.com/fazerofgod/broderie-catalogue/releases/latest)** —
dans la section « Assets » de la page, prenez le fichier qui correspond à votre Mac :

| Votre Mac | Fichier à télécharger |
|---|---|
| **Apple Silicon** (puce M1, M2, M3, M4…) | `BroderieCatalogue-vX.Y.Z-arm64.dmg` |
| **Intel** | `BroderieCatalogue-vX.Y.Z-x86_64.dmg` |

Pour savoir quelle puce équipe votre Mac : menu  › **À propos de ce Mac** (ligne « Puce » = Apple Silicon,
« Processeur … Intel » = Intel). macOS 11 Big Sur minimum. `SHA256SUMS.txt` donne les empreintes de contrôle.

**Installation** : ouvrez le `.dmg`, puis faites un clic droit sur `Installer Broderie Catalogue.command` › Ouvrir
(ou glissez l'app dans Applications). Les mises à jour suivantes sont proposées directement dans l'app.

**Si macOS refuse d'ouvrir l'app** (« Apple ne peut pas vérifier… », version non notarisée) :
- clic droit sur l'app › **Ouvrir**, puis **Ouvrir** dans la fenêtre d'alerte (une seule fois) ;
- ou Réglages Système › Confidentialité et sécurité › **Ouvrir quand même** ;
- ou, dans le Terminal : `xattr -dr com.apple.quarantine "/Applications/Broderie Catalogue.app"`

Plus de détails dans [docs/INSTALLATION.md](docs/INSTALLATION.md#1-installer-limage-disque-dmg).

## Fonctionnalités

- **Catalogue** : tous vos formats sont regroupés par motif. Le catalogue se met à jour quand vos
  dossiers changent, et vos dossiers sources ne sont jamais modifiés.
- **Recherche** : par texte ou par ressemblance visuelle. Les tags et leurs familles sont proposés
  automatiquement par une reconnaissance d'images 100 % locale.
- **Bobines et Nuancier** : votre stock de fils, 24 nuanciers de marques embarqués, et l'association
  automatique des couleurs du motif aux bobines les plus proches.
- **Préparation** : cerceaux possédés, alertes, corrections des motifs trop grands, rotation et
  orientation automatique, conversion en EXP.
- **Envoi** : vers la machine avec file d'attente et vérifications, ou vers une clé simulée pour tout
  essayer sans matériel.
- **Suivi de broderie** : file « À broder », journal des motifs brodés, fil consommé déduit du stock,
  liste de courses, fiche atelier, motifs similaires, doublons et collections.
- **Diffusion** : impression et PDF, partage macOS, copie sur clé USB.
- **Entretien** : sauvegardes automatiques et mises à jour intégrées, journal des modifications dans
  Réglages › Changelog.
- **Interface** : deux thèmes, « Atelier de jour » (clair, par défaut) et « Atelier feutré » (sombre doux),
  ou « Système » pour suivre macOS ; interface en **français ou en anglais** (Réglages › Général).

macOS 11 Big Sur minimum, sur Apple Silicon et Intel.

## Documentation

| Document | Contenu |
|---|---|
| [docs/INSTALLATION.md](docs/INSTALLATION.md) | Installer le `.dmg`, lancer depuis les sources, construire et publier l'app, mises à jour, sauvegardes, dépannage |
| [docs/FONCTIONNALITES.md](docs/FONCTIONNALITES.md) | Guide complet : chaque fonction, où la trouver, raccourcis, réglages, limites |
| [docs/collection-nas.md](docs/collection-nas.md) | Collection partagée du NAS : indexeur Synology, accès en lecture seule, utilisation dans l'Explorer |
| [docs/architecture-cible.md](docs/architecture-cible.md) | Architecture et choix techniques |
| [docs/solutions-audit-design-2026-12-04.md](docs/solutions-audit-design-2026-12-04.md) | Décisions de design (palette, glossaire, comportements) |

## Démarrage rapide

**Utiliser l'app** : voir [Téléchargement](#téléchargement) ci-dessus.

**Depuis les sources** (Python 3.12 de python.org) :

```bash
./run.sh            # crée .venv, installe les dépendances, lance l'app
./run.sh --fake     # machine et clé simulées
./run.sh --demo     # catalogue fictif, données séparées
```

Pour lancer sans Terminal, double-cliquez sur `_Run_BroderieCatalogue.command`.

**Construire l'app** : double-cliquez sur `_Build_BroderieCatalogue.command`. Il produit les deux `.dmg`
dans `dist/` (Apple Silicon en natif, Intel sous Rosetta).

**Publier une version** : montez `VERSION` dans `packaging/app.conf`, renommez `## [Non publié]` du CHANGELOG,
puis double-cliquez sur `_PushGit_BroderieCatalogue.command` (commit + push, puis il propose la release) : tests, build des deux architectures, commit, tag,
push et GitHub Release avec `BroderieCatalogue-vX.Y.Z-arm64.dmg` et `-x86_64.dmg`
(détails : [INSTALLATION.md](docs/INSTALLATION.md#4-publier-une-version-et-mises-à-jour)).

**Tests** :

```bash
.venv/bin/python -m pytest
```

## Clé réelle (LILYGO T-Dongle-S3)

<a href="https://lilygo.cc/en-us/products/t-dongle-s3"><img src="https://m.media-amazon.com/images/W/BW_MEDIAX_AVIF_MEASUREMENT_1306696-T4/images/I/615+PTSSAmL._AC_SL1000_.jpg" alt="Clé LILYGO T-Dongle S3" width="220" align="right"></a>

Clé conseillée : **LILYGO T-Dongle S3** — [fiche du fabricant](https://lilygo.cc/en-us/products/t-dongle-s3) ·
[acheter sur Amazon France](https://www.amazon.fr/dp/B0BK9162QY?ref=ppx_yo2ov_dt_b_fed_asin_title). Prévoir une carte microSD formatée en FAT32.

Un firmware de référence implémente le même contrat HTTP que le simulateur : procédure complète dans
[firmware/t-dongle-s3/README.md](firmware/t-dongle-s3/README.md). Outils : `scripts/key_tool.sh`
(port, sauvegarde, compilation, flashage) et `python -m scripts.key_check URL [--write]` (diagnostic).
Dans l'app, l'assistant « Configurer une nouvelle clé » (blocs Bibliothèque et Machine, ou Réglages) enchaîne
installation du logiciel, Wi-Fi (écrit sur la carte de la clé) et liaison.
À l'étape Wi-Fi, « Reprendre celui du Mac » reprend le réseau actuel du Mac et son mot de passe (trousseau)
puis enregistre le tout. macOS ne révèle le nom du réseau qu'aux apps autorisées dans Service de localisation :
l'app le demande une fois ; si vous refusez, choisissez le réseau dans la liste.

## Organisation du code

| Dossier | Rôle |
|---|---|
| `core/` | Logique métier sans interface : lecture des formats, aperçus, base SQLite (`repos/`), conversion, transfert, bobines, nuanciers, cerceaux, corrections, vision, sauvegardes, mises à jour, traduction (`i18n.py`) |
| `core/locales/` | Catalogues anglais par domaine (`en_*.py`, clé = texte français source) |
| `ui/` | Interface PySide6 : fenêtre, services d'arrière-plan, widgets, assistants (`onboarding/`), thèmes et jetons de couleur (`theme/`) |
| `emulation_key/` | Émulateur HTTP de la clé Wi-Fi BERNINA |
| `firmware/` | Logiciel de la clé LILYGO T-Dongle-S3 (Arduino) |
| `data/` | Migrations SQL et nuanciers de marques |
| `assets/` | Modèle de reconnaissance d'images (SigLIP quantifié), textures |
| `packaging/` | Construction du `.app` et du `.dmg`, installeur, publication |
| `scripts/` | Amorçage de l'environnement, génération des vocabulaires et nuanciers |
| `tests/` | Tests pytest et pytest-qt (offscreen, données temporaires) |

## Traductions

L'interface passe par `tr("texte français")` / `trn(n, singulier, pluriel)` (`core/i18n.py`) ; les
traductions anglaises sont dans `core/locales/en_*.py`. `tests/test_i18n_coverage.py` vérifie que chaque texte
a sa traduction et qu'aucun texte visible n'est oublié. La langue est fixée au démarrage : la changer relance l'app.

## État

Firmware écrit pour la clé T-Dongle-S3, pas encore essayé sur la B 570 QE. Toutes les limites connues sont listées
dans [FONCTIONNALITES.md](docs/FONCTIONNALITES.md#18-limites-actuelles).
