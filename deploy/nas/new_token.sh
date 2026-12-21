#!/usr/bin/env bash
# Génère un jeton. N'écrit rien nulle part : le jeton va dans l'application, le condensat dans tokens.txt.
# Usage : ./new_token.sh "Mac de Valentin"
set -euo pipefail
token=$(openssl rand -base64 48 | tr '+/' '-_' | tr -d '=\n')
digest=$(printf %s "$token" | openssl dgst -sha256 -r | cut -d' ' -f1)
echo "Jeton (à saisir dans l'application, stocké dans le Trousseau) :"
echo "  $token"
echo
echo "Ligne à ajouter au fichier des jetons (effet immédiat, sans redémarrage) :"
echo "  $digest  # ${1:-appareil} $(date +%F)"
