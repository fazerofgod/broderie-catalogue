#!/bin/bash
# Lance l'application en mode développement (crée .venv si besoin).
cd "$(dirname "$0")/.." || exit 1
PY="$(command -v python3.12 || command -v python3)"
if [ -z "$PY" ]; then echo "Python 3 introuvable."; read -r -p "Entrée pour fermer"; exit 1; fi
"$PY" scripts/bootstrap.py "$@"
rc=$?
if [ $rc -ne 0 ]; then echo "Échec (code $rc)."; read -r -p "Entrée pour fermer"; fi
exit $rc
