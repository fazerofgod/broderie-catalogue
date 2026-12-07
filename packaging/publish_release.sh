#!/usr/bin/env bash
# Publie une release GitHub : les deux .dmg de dist/ + SHA256SUMS.txt (jamais lancé automatiquement).
# Usage : bash packaging/publish_release.sh [--beta] [--notes-file F] [--yes] [--dry-run]
#   --beta        pré-version (« prerelease ») : proposée seulement au canal « beta » de l'app
#   --notes-file  notes de version (markdown) ; sinon RELEASE_NOTES.md, sinon la section « ## X.Y.Z » de
#                 CHANGELOG.md, sinon saisie au clavier
#   --yes         ne demande pas la confirmation   --dry-run  affiche la commande gh sans l'exécuter
# Prérequis : `gh` (https://cli.github.com) installé et authentifié (`gh auth login`).
# Variables (tests) : PUBLISH_DIST=dossier des .dmg (défaut : dist/).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
# shellcheck source=/dev/null
source "$HERE/app.conf"
: "${APP_NAME:?APP_NAME manquant dans app.conf}" "${VERSION:?VERSION manquant dans app.conf}"
DIST="${PUBLISH_DIST:-$ROOT/dist}"
TAG="v$VERSION"
REPO="fazerofgod/broderie-catalogue"

BETA=0; YES=0; DRY=0; NOTES_FILE=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --beta) BETA=1 ;;
    --yes) YES=1 ;;
    --dry-run) DRY=1 ;;
    --notes-file) shift; NOTES_FILE="${1:-}"; [[ -n "$NOTES_FILE" ]] || { echo "--notes-file demande un fichier." >&2; exit 2; } ;;
    *) echo "Option inconnue : $1 (attendu : --beta, --notes-file F, --yes, --dry-run)" >&2; exit 2 ;;
  esac
  shift
done
die() { echo "Erreur : $*" >&2; exit 1; }

[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$ ]] || die "VERSION=\"$VERSION\" (app.conf) doit être X.Y.Z ou X.Y.Z-beta.N."
if [[ "$VERSION" == *-* && $BETA -eq 0 ]]; then die "VERSION $VERSION est une pré-version : ajoutez --beta."; fi

DMGS=("$DIST/$APP_NAME v$VERSION (Apple Silicon).dmg" "$DIST/$APP_NAME v$VERSION (Intel).dmg")
for f in "${DMGS[@]}"; do [[ -f "$f" ]] || die "image manquante : $f (lancez build_BroderieCatalogue.command)."; done

# Chaque image doit contenir une app à la version de app.conf.
dmg_version() {
  local mnt v; mnt="$(mktemp -d /tmp/broderie-pub.XXXX)"
  if ! hdiutil attach -quiet -readonly -nobrowse -mountpoint "$mnt" "$1" >/dev/null 2>&1; then rmdir "$mnt" 2>/dev/null; echo "?"; return; fi
  v="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$mnt/$APP_NAME.app/Contents/Info.plist" 2>/dev/null || echo "?")"
  hdiutil detach -quiet "$mnt" >/dev/null 2>&1 || true; rmdir "$mnt" 2>/dev/null || true
  echo "$v"
}
for f in "${DMGS[@]}"; do
  v="$(dmg_version "$f")"
  [[ "$v" == "$VERSION" ]] || die "$(basename "$f") contient la version « $v » (app.conf : $VERSION). Reconstruisez les deux images."
done

command -v gh >/dev/null 2>&1 || die "« gh » n'est pas installé (brew install gh), puis « gh auth login »."
gh auth status >/dev/null 2>&1 || die "« gh » n'est pas authentifié : lancez « gh auth login »."
if gh release view "$TAG" --repo "$REPO" >/dev/null 2>&1; then die "la release $TAG existe déjà sur $REPO."; fi

# Empreintes SHA-256 (noms relatifs : « hash  nom »).
SUMS="$DIST/SHA256SUMS.txt"
( cd "$DIST" && shasum -a 256 "$(basename "${DMGS[0]}")" "$(basename "${DMGS[1]}")" ) > "$SUMS"

# Notes.
NOTES="$(mktemp /tmp/broderie-notes.XXXX)"
trap 'rm -f "$NOTES"' EXIT
if [[ -n "$NOTES_FILE" ]]; then
  [[ -f "$NOTES_FILE" ]] || die "fichier de notes introuvable : $NOTES_FILE"
  cp "$NOTES_FILE" "$NOTES"
elif [[ -f "$ROOT/RELEASE_NOTES.md" ]]; then
  cp "$ROOT/RELEASE_NOTES.md" "$NOTES"
elif [[ -f "$ROOT/CHANGELOG.md" ]] && awk -v v="$VERSION" '
      /^## /{ if (on) exit; on = index($0, v) > 0; next } on{print}' "$ROOT/CHANGELOG.md" | grep -q .; then
  awk -v v="$VERSION" '/^## /{ if (on) exit; on = index($0, v) > 0; next } on{print}' "$ROOT/CHANGELOG.md" > "$NOTES"
elif [[ $YES -eq 0 ]]; then
  echo "Notes de version (markdown ; terminez par une ligne vide) :"
  while IFS= read -r line && [[ -n "$line" ]]; do printf '%s\n' "$line" >> "$NOTES"; done
fi
[[ -s "$NOTES" ]] || echo "Release $TAG" > "$NOTES"
{ printf '\n\nEmpreintes SHA-256 :\n\n'; sed 's/^/    /' "$SUMS"; } >> "$NOTES"

TITLE="$APP_NAME $VERSION"
CMD=(gh release create "$TAG" "${DMGS[0]}" "${DMGS[1]}" "$SUMS" --repo "$REPO" --title "$TITLE" --notes-file "$NOTES")
[[ $BETA -eq 1 ]] && CMD+=(--prerelease)

echo "==> Publication"
echo "Dépôt   : $REPO (public)"
echo "Tag     : $TAG$([[ $BETA -eq 1 ]] && echo '  (pré-version)')"
echo "Fichiers:"; for f in "${DMGS[@]}" "$SUMS"; do echo "  - $(basename "$f") ($(du -sh "$f" | cut -f1))"; done
echo "Notes   :"; sed 's/^/  | /' "$NOTES"
if [[ $DRY -eq 1 ]]; then echo; echo "(--dry-run) Commande : ${CMD[*]}"; exit 0; fi
if [[ $YES -eq 0 ]]; then
  read -r -p "Publier cette release PUBLIQUE sur GitHub ? (o/N) " rep
  [[ "$rep" =~ ^[oOyY]$ ]] || { echo "Annulé."; exit 1; }
fi
"${CMD[@]}"
echo "OK : release $TAG publiée."
