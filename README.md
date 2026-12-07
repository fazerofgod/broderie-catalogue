# Broderie Catalogue

Application macOS qui catalogue vos motifs de broderie et les envoie à une **BERNINA B 570 QE** par sa
clé Wi-Fi. La clé peut être réelle ou simulée.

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
| [docs/architecture-cible.md](docs/architecture-cible.md) | Architecture et choix techniques |
| [docs/solutions-audit-design-2026-12-04.md](docs/solutions-audit-design-2026-12-04.md) | Décisions de design (palette, glossaire, comportements) |

## Démarrage rapide

**Utiliser l'app** :
1. Prenez l'image `Broderie Catalogue vX.Y.Z (Apple Silicon).dmg` ou `vX.Y.Z (Intel).dmg`, selon votre Mac.
2. Ouvrez-la, puis lancez `Installer Broderie Catalogue.command` par clic droit > Ouvrir.

Si macOS bloque l'ouverture, les détails sont dans [INSTALLATION.md](docs/INSTALLATION.md#1-installer-limage-disque-dmg).

**Depuis les sources** (Python 3.12 de python.org) :

```bash
./run.sh            # crée .venv, installe les dépendances, lance l'app
./run.sh --fake     # machine et clé simulées
./run.sh --demo     # catalogue fictif, données séparées
```

Pour lancer sans Terminal, double-cliquez sur `run_BroderieCatalogue.command`.

**Construire l'app** : double-cliquez sur `build_BroderieCatalogue.command`. Il produit les deux `.dmg`
dans `dist/`. Pour publier ensuite une version : `publish_BroderieCatalogue.command`.

**Tests** :

```bash
.venv/bin/python -m pytest
```

## Clé réelle (LILYGO T-Dongle-S3)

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
