# Broderie Catalogue

## Reprise de session
Si `.claude-handoff.md` existe à la racine, le lire en premier et reprendre à sa « Prochaine action » (fichier local, exclu de git ; à mettre à jour via `/handoff` avant de changer de thread).
Lire aussi `handover_BroderieCatalogue.md` (suivi par git) en premier, et y ajouter une entrée datée en tête de « Historique » à chaque jalon et en fin de session.

## Journal des modifications (obligatoire)

À chaque ajout, modification ou correction de fonctionnalité (application, logiciel de la clé, documentation), ajouter une entrée EN TÊTE de `## [Non publié]` dans `CHANGELOG.md`, au format canonique :

```
### AAAA-MM-JJ HH:MM · Ajout · Titre court
- **Composant** : App | Clé | Doc
- **Version clé** : 1.5.0          (seulement pour le logiciel de la clé)
- **Changement** : ce qui est concrètement différent
- **Problème** : situation de départ (— si sans objet)
- **Solution** : choix retenu
- **Source** : fichiers, commit, décision
```

- Type : Ajout | Mise à jour | Correction | Refactoring. L'heure et la précision « (approx.) » / « (déduit) » sont facultatives.
- Ne jamais inventer une date ou une version : écrire « (déduit) » ou « (approx.) » si elle n'est pas connue.
- Jamais de numéro de version dans un titre `##` autre que celui d'une release (`publish_release.sh` extrait la section dont le titre contient la version) : les numéros vont dans **Source** ou **Version clé**.
- À la release : renommer `## [Non publié]` en `## X.Y.Z — AAAA-MM-JJ` (X.Y.Z = `VERSION` de `packaging/app.conf`), recréer un `## [Non publié]` vide, puis lancer `packaging/publish_release.sh`.
- `CHANGELOG.md` est embarqué dans l'application (Paramètres › Changelog) et vérifié par `tests/test_changelog.py`.
