#!/usr/bin/env bash
# Tâche DSM « Démarrage » : relance le portail s'il s'arrête. Réglages via variables d'environnement.
# WORK = emplacement du code (app/, venv/) ; SETTINGS = données du NAS (tokens.txt, logs/).
set -u
WORK=${WORK:-/var/services/homes/broderie/broderie}
BASE=${BASE:-/volume1/Random}
SETTINGS=${SETTINGS:-$BASE/embroidery_files/settings}   # jetons, journaux, verrou, index
TOKENS=${TOKENS:-$SETTINGS/tokens.txt}
BIND=${BIND:-127.0.0.1}            # Tailscale : 100.64.0.10 ; proxy inversé DSM : 127.0.0.1
PORT=${PORT:-8088}
TRUST_PROXY=${TRUST_PROXY:-1}      # Tailscale Funnel/serve et le proxy DSM relaient depuis 127.0.0.1 en ajoutant X-Forwarded-For
PUBLIC_QUOTA=${PUBLIC_QUOTA:-20}   # motifs par IP et par 24 h sans jeton (0 = désactivé)
LOGS=${LOGS:-$SETTINGS/logs}
QUOTA_DB=${QUOTA_DB:-$SETTINGS/gateway_quotas.sqlite}   # quotas quotidiens persistés

mkdir -p "$LOGS"
args=(--base "$BASE" --tokens "$TOKENS" --bind "$BIND" --port "$PORT" --public-quota "$PUBLIC_QUOTA" --quota-db "$QUOTA_DB")
[ "$TRUST_PROXY" = 1 ] && args+=(--trust-proxy)
while true; do
    "$WORK/venv/bin/python" "$WORK/app/scripts/nas_gateway.py" "${args[@]}" >> "$LOGS/gateway.log" 2>&1
    sleep 5
done
