#!/bin/bash
# Livré dans l'image disque (.dmg) : à lancer si macOS dit que l'app est « endommagée » ou « ne peut pas être
# ouverte » après l'avoir copiée dans Applications. Retire la quarantaine, re-signe l'app localement (sauf si
# elle porte une signature Developer ID : la re-signer casserait la notarisation), puis la vérifie.
# Utilise sudo (mot de passe du Mac) pour xattr/chmod, avec repli sans sudo s'il est refusé.
# Codes de sortie : 0 prête, 1 échec, 2 app introuvable, 3 app ouverte.
# Variables (tests) : BC_XATTR, BC_CODESIGN, BC_PGREP ; BC_APPS_DIRS = dossiers de recherche séparés par « : » ;
#   BC_SUDO = commande de préfixe (vide = sans sudo ; vide par défaut si BC_XATTR est défini) ;
#   BC_ASK_GATEKEEPER=0 saute la question finale sur Gatekeeper.
APP_NAME="__APP_NAME__"
HERE="$(cd "$(dirname "$0")" && pwd)"
XATTR="${BC_XATTR:-/usr/bin/xattr}"
CODESIGN="${BC_CODESIGN:-/usr/bin/codesign}"
PGREP="${BC_PGREP:-pgrep}"
if [ -n "${BC_XATTR+x}" ]; then SUDO="${BC_SUDO-}"; else SUDO="${BC_SUDO-sudo}"; fi
DIRS="${BC_APPS_DIRS:-/Applications:$HOME/Applications:$HERE}"

finish() { echo; read -r -p "Appuyez sur Entrée pour fermer…" _ || true; exit "$1"; }
fail() { echo; echo "❌ $1"; finish "${2:-1}"; }

echo "Préparation de $APP_NAME"
APP=""
IFS=: read -r -a LIST <<<"$DIRS"
for d in "${LIST[@]}"; do
  if [ -d "$d/$APP_NAME.app" ]; then APP="$d/$APP_NAME.app"; break; fi
done
[ -n "$APP" ] || fail "« $APP_NAME.app » est introuvable. Glissez d'abord l'app dans Applications, puis relancez ce fichier." 2

if "$PGREP" -f "$APP_NAME.app/Contents/MacOS/" >/dev/null 2>&1; then
  fail "$APP_NAME est ouvert : quittez-le puis relancez ce fichier." 3
fi

echo "→ Retrait de la quarantaine sur ${APP}…"
$SUDO "$XATTR" -cr "$APP" 2>/dev/null || "$XATTR" -cr "$APP" 2>/dev/null \
  || fail "Impossible de retirer la quarantaine."
echo "→ Droits d'accès…"
$SUDO chmod -R u+rwX "$APP" 2>/dev/null || chmod -R u+rwX "$APP" 2>/dev/null || true
$SUDO chmod +x "$APP"/Contents/MacOS/* 2>/dev/null || chmod +x "$APP"/Contents/MacOS/* 2>/dev/null || true

if "$CODESIGN" -dv "$APP" 2>&1 | grep -q "Authority=Developer ID Application"; then
  echo "→ Signature Developer ID détectée : elle est conservée (re-signer casserait la notarisation)."
else
  echo "→ Signature locale…"
  "$CODESIGN" --force --deep --sign - "$APP" >/dev/null 2>&1 || fail "La signature locale a échoué."
fi

"$CODESIGN" --verify --deep --strict "$APP" >/dev/null 2>&1 \
  || fail "L'app reste invalide après préparation. Retéléchargez l'image disque."
echo; echo "✅ $APP_NAME est prête : ouvrez-la normalement."

if [ "${BC_ASK_GATEKEEPER:-1}" != "0" ] && [ -t 0 ]; then
  echo
  read -r -p "Désactiver Gatekeeper pour TOUT le Mac ? Déconseillé (o/N) " ANS || true
  case "$ANS" in
    o|O)
      if $SUDO spctl --master-disable; then
        echo "Gatekeeper est désactivé. Sur macOS 15 et plus, choisissez ensuite « N'importe où » dans"
        echo "Réglages Système › Confidentialité et sécurité (la fenêtre s'ouvre)."
        open "x-apple.systempreferences:com.apple.preference.security" 2>/dev/null || true
        echo "Pour le réactiver : sudo spctl --master-enable"
      else
        echo "La désactivation a échoué (mot de passe refusé ?)."
      fi ;;
  esac
fi
finish 0
