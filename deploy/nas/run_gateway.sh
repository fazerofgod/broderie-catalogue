#!/usr/bin/env bash
# Tâche DSM « Démarrage » : relance le portail s'il s'arrête. Réglages via variables d'environnement.
# WORK = emplacement du code (app/, venv/) ; SETTINGS = données du NAS (tokens.txt, logs/).
set -u
WORK=${WORK:-/volume1/homes/broderie/broderie}
BASE=${BASE:-/volume1/Random}
SETTINGS=${SETTINGS:-$BASE/embroidery_files/settings}   # jetons, journaux, verrou, index
TOKENS=${TOKENS:-$SETTINGS/tokens.txt}
BIND=${BIND:-127.0.0.1}            # Tailscale : 100.64.0.10 ; proxy inversé DSM : 127.0.0.1
PORT=${PORT:-8088}
TRUST_PROXY=${TRUST_PROXY:-0}      # 1 seulement derrière le proxy inversé DSM
LOGS=${LOGS:-$SETTINGS/logs}

mkdir -p "$LOGS"
args=(--base "$BASE" --tokens "$TOKENS" --bind "$BIND" --port "$PORT")
[ "$TRUST_PROXY" = 1 ] && args+=(--trust-proxy)
while true; do
    "$WORK/venv/bin/python" "$WORK/app/scripts/nas_gateway.py" "${args[@]}" >> "$LOGS/gateway.log" 2>&1
    sleep 5
done
