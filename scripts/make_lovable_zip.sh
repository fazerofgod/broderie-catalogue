#!/usr/bin/env bash
# Archive du code source pour Lovable (référence UI). Voir docs/lovable/MANIFEST.md.
set -euo pipefail
cd "$(dirname "$0")/.."
OUT="dist/lovable/broderie-catalogue-lovable.zip"
mkdir -p "$(dirname "$OUT")"
rm -f "$OUT"
# Fichiers suivis + nouveaux non ignorés : .gitignore exclut .venv, build, dist, firmware/backups, settings.local…
# assets/models/ : modèle ONNX de 95 Mo, inutile pour l'UI.
FILES=$(git ls-files -co --exclude-standard | grep -v '^assets/models/' | grep -v '\.DS_Store$')
BAD=$(printf '%s\n' "$FILES" | grep -Ei '(^|/)\.env|\.pem$|\.p12$|settings\.local|\.sqlite3|firmware/backups|\.exp$' || true)
if [ -n "$BAD" ]; then echo "Fichiers sensibles détectés, archive annulée :"; echo "$BAD"; exit 1; fi
printf '%s\n' "$FILES" | zip -q -X "$OUT" -@
SIZE=$(stat -f%z "$OUT")
if [ "$SIZE" -gt $((250*1024*1024)) ]; then echo "Archive trop lourde : $SIZE octets"; exit 1; fi
echo "OK : $OUT ($(du -h "$OUT" | cut -f1), $(printf '%s\n' "$FILES" | wc -l | tr -d ' ') fichiers)"
