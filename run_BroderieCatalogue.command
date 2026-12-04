#!/usr/bin/env bash
# Double-clic : prépare l'environnement si besoin puis lance Broderie Catalogue.
cd "$(dirname "$0")" || exit 1
bash ./run.sh "$@"
status=$?
if [ $status -ne 0 ]; then
  echo; echo "❌ Le lancement a échoué (code $status). Détails ci-dessus."
  read -r -p "Appuyez sur Entrée pour fermer…" _
fi
exit $status
