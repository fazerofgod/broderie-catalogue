#!/usr/bin/env bash
# Installation unique sur le NAS, en SSH avec l'utilisateur dédié (PAS root). Idempotent.
# Usage : ./install_dsm.sh [dossier de travail]   (défaut : $HOME/broderie)
# Ne touche jamais à embroidery_files (lecture seule).
set -euo pipefail

BASE=${BASE:-/volume1/Random}
SETTINGS=${SETTINGS:-$BASE/embroidery_files/settings}
WORK=${1:-$HOME/broderie}
APP=$WORK/app
VENV=$WORK/venv

[ "$(id -u)" -ne 0 ] || { echo "Ne pas exécuter en root : utiliser l'utilisateur dédié." >&2; exit 1; }

PY=
UV=$(command -v uv || echo "$HOME/.local/bin/uv")
for c in "${PY:-}" "$("$UV" python find 3.12 2>/dev/null || true)" /usr/local/bin/python3 "$(command -v python3.9 || true)" "$(command -v python3 || true)"; do
    if [ -n "$c" ] && [ -x "$c" ]; then PY=$c; break; fi
done
[ -n "$PY" ] || { echo "Python 3 introuvable : installer uv puis lancer : uv python install 3.12 (le Python 3.8 de DSM est inutilisable)." >&2; exit 1; }
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' || { echo "Python >= 3.9 requis ($PY)." >&2; exit 1; }
echo "Python : $PY ($("$PY" -V 2>&1))"

mkdir -p "$WORK"
[ -x "$VENV/bin/python" ] || "$PY" -m venv "$VENV"
"$VENV/bin/python" -m pip install --quiet --upgrade pip || echo "AVERTISSEMENT : mise à jour de pip impossible, on continue."
"$VENV/bin/python" -m pip install --quiet pyembroidery
"$VENV/bin/python" -m pip install --quiet Pillow || echo "AVERTISSEMENT : Pillow indisponible, pas de vignettes (--thumbs inutilisable)."
"$VENV/bin/python" -c 'import pyembroidery' && echo "OK pyembroidery"
"$VENV/bin/python" -c 'import PIL' 2>/dev/null && echo "OK Pillow" || echo "Pillow absent"

if "$VENV/bin/python" -c "import sqlite3; sqlite3.connect(':memory:').execute('create virtual table t using fts5(a)')" 2>/dev/null; then
    echo "FTS5 : disponible"
else
    echo "FTS5 : ABSENT (l'application se rabat sur une recherche LIKE, plus lente)"
fi

[ -d "$BASE/embroidery_files" ] && [ -r "$BASE/embroidery_files" ] && echo "OK lecture $BASE/embroidery_files" \
    || { echo "ERREUR : $BASE/embroidery_files illisible (permissions DSM ?)" >&2; exit 1; }
[ -d "$SETTINGS" ] || { echo "ERREUR : créer le dossier $SETTINGS dans File Station." >&2; exit 1; }
probe=$SETTINGS/.write_test.$$
if ( : > "$probe" ) 2>/dev/null; then rm -f "$probe"; echo "OK écriture $SETTINGS"
else echo "ERREUR : écriture impossible dans $SETTINGS (permissions DSM ?)" >&2; exit 1; fi
if ( : > "$BASE/embroidery_files/.write_test.$$" ) 2>/dev/null; then
    rm -f "$BASE/embroidery_files/.write_test.$$"
    echo "AVERTISSEMENT : $BASE/embroidery_files est modifiable par cet utilisateur ; passer le dossier en lecture seule dans DSM."
fi

cat <<MSG

Copier le dépôt (core/, scripts/, deploy/nas/) dans $APP, puis créer ces deux tâches
(Panneau de configuration › Planificateur de tâches › Créer › Tâche déclenchée / planifiée › Script défini par
l'utilisateur, utilisateur : $(id -un)) :

1. Portail (déclenchée : Démarrage) :
   bash $APP/deploy/nas/run_gateway.sh

2. Indexeur (planifiée : chaque nuit, 03:00) :
   bash $APP/deploy/nas/run_indexer.sh

Variables de run_*.sh (BASE, WORK, SETTINGS, TOKENS, BIND, PORT, TRUST_PROXY) : voir l'en-tête de chaque script.
MSG
