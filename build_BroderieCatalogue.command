#!/usr/bin/env bash
# Double-clic : construit « Broderie Catalogue.app » (build/Broderie Catalogue.app) puis l'ouvre.
# Options transmises à packaging/build_app.sh : --native (rapide), --install, --no-dmg
cd "$(dirname "$0")"
if bash packaging/build_app.sh --open "$@"; then
  echo; echo "✅ Broderie Catalogue.app est prêt : build/Broderie Catalogue.app"
  echo "   À partager : dist/Broderie Catalogue (Apple Silicon).dmg (avec son installeur)"
  open -R "dist/Broderie Catalogue (Apple Silicon).dmg" 2>/dev/null || true
else
  status=$?
  echo; echo "❌ Le build a échoué (code $status). Détails ci-dessus."
  read -r -p "Appuyez sur Entrée pour fermer…" _
  exit $status
fi
