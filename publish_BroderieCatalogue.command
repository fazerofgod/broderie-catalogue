#!/usr/bin/env bash
# Double-clic : publie une version complète sur GitHub (lanceur fin de packaging/publish_release.sh).
# Pipeline : version (packaging/bump_version.sh : app.conf + « ## [Non publié] » -> « ## X.Y.Z — date »,
#   commit « Version X.Y.Z ») -> vérifications (gh, dépôt, CHANGELOG, git) -> tests (~8 min) -> build
#   Apple Silicon + Intel -> contrôle version + architecture (lipo) des .dmg -> archive des sources ->
#   SHA256SUMS.txt -> récapitulatif + confirmation -> tag + push -> release brouillon -> upload -> publication.
# Version : déjà prête si CHANGELOG a « ## <VERSION> — date » ; sinon le patch suivant est proposé.
#   --patch | --minor | --major | --version X.Y.Z  forcent le numéro ; --no-bump publie VERSION telle quelle ;
#   --bump-only s'arrête après le changement de version.
# Autres options : --dry-run (n'écrit rien : affiche version, notes, noms des fichiers et commandes),
#   --beta, --notes-file F, --yes, --skip-tests, --skip-build (réutilise dist/), --no-git,
#   --arm64-dmg F / --intel-dmg F (image construite sur un autre Mac, vérifiée comme les autres).
# Fichiers publiés : BroderieCatalogue-vX.Y.Z-arm64.dmg, -x86_64.dmg, -source.tar.gz, SHA256SUMS.txt.
# Prérequis : `gh auth login` (jeton dans le trousseau, aucun secret dans le dépôt) ; Rosetta et Python
#   3.12 universal2 pour le build Intel. PUBLISH_REPO=propriétaire/dépôt pour publier ailleurs.
# En cas d'échec après la création du brouillon : relancer ce même lanceur (reprise).
cd "$(dirname "$0")" || exit 1
bash packaging/publish_release.sh "$@"
status=$?
echo
if [ $status -ne 0 ]; then
  echo "❌ La publication n'a pas abouti (code $status). Détails ci-dessus."
else
  echo "✅ Publication terminée."
fi
read -r -p "Appuyez sur Entrée pour fermer…" _
exit $status
