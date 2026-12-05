#!/usr/bin/env bash
# Double-clic : publie la release GitHub (les deux .dmg de dist/ + SHA256SUMS.txt) après confirmation.
# Prérequis : build_BroderieCatalogue.command déjà lancé à la version de packaging/app.conf, `gh` authentifié.
# Options transmises à packaging/publish_release.sh : --beta, --notes-file F
cd "$(dirname "$0")" || exit 1
bash packaging/publish_release.sh "$@"
status=$?
if [ $status -ne 0 ]; then
  echo; echo "❌ La publication n'a pas abouti (code $status). Détails ci-dessus."
  read -r -p "Appuyez sur Entrée pour fermer…" _
fi
exit $status
