#!/usr/bin/env bash
# Tâche DSM nocturne : indexe la collection. Un verrou empêche deux exécutions simultanées.
# WORK = emplacement du code (app/, venv/) ; SETTINGS = données du NAS (embroidery_index/, logs/, verrou).
set -u
WORK=${WORK:-/var/services/homes/broderie/broderie}
BASE=${BASE:-/volume1/Random}
SETTINGS=${SETTINGS:-$BASE/embroidery_files/settings}   # seul dossier inscriptible pour l'utilisateur
LOGS=${LOGS:-$SETTINGS/logs}         # jamais servis par le portail
KEEP=14

mkdir -p "$LOGS" || { echo "Journaux : $LOGS non créable (donner l'écriture à l'utilisateur ou définir LOGS)" >&2; exit 1; }
LOCK=$SETTINGS/indexer.lock
if ! mkdir "$LOCK" 2>/dev/null; then
    # verrou orphelin (NAS redémarré en cours d'indexation) : repris si son PID n'existe plus
    pid=$(cat "$LOCK/pid" 2>/dev/null || true)
    # /proc et non kill -0 : kill -0 échoue sur le processus d'un autre utilisateur
    if [ -n "$pid" ] && [ -d "/proc/$pid" ]; then echo "Indexeur déjà en cours (pid $pid)."; exit 0; fi
    rm -rf "$LOCK"; mkdir "$LOCK" || exit 1
fi
echo $$ > "$LOCK/pid"
trap 'rm -rf "$LOCK"' EXIT

log=$LOGS/indexer-$(date +%Y%m%d).log
cd "$WORK/app" || exit 1
"$WORK/venv/bin/python" scripts/index_nas_collection.py --root "$BASE/embroidery_files" --out "$SETTINGS/embroidery_index" --thumbs "$@" >> "$log" 2>&1
rc=$?
ls -1t "$LOGS"/indexer-*.log 2>/dev/null | tail -n +$((KEEP + 1)) | while read -r f; do rm -f "$f"; done
exit $rc
