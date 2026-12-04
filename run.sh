#!/usr/bin/env bash
# Lance Broderie Catalogue : crée .venv et installe les dépendances si besoin, puis démarre main.py.
# Usage : ./run.sh [options transmises à scripts/bootstrap.py]
cd "$(dirname "${BASH_SOURCE[0]}")" || exit 1

PY=""
for name in python3.12 python3.11 python3.10 python3; do  # pas de 3.13 : onnxruntime 1.19 (macOS 11)
  if command -v "$name" >/dev/null 2>&1; then PY="$(command -v "$name")"; break; fi
done
if [ -z "$PY" ]; then
  echo "Erreur : Python 3.10+ introuvable. Installez-le (https://www.python.org ou « brew install python »)." >&2
  exit 127
fi

exec "$PY" scripts/bootstrap.py "$@"
