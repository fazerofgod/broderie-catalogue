#!/usr/bin/env bash
# Change la version : packaging/app.conf (VERSION) + CHANGELOG.md (« ## [Non publié] » -> « ## X.Y.Z — date »,
# nouveau « ## [Non publié] » vide au-dessus). Utilisé par publish_release.sh, utilisable seul.
# Usage : bump_version.sh --conf app.conf --changelog CHANGELOG.md (--version X.Y.Z | --patch | --minor | --major)
#                         [--beta] [--dry-run] [--preview-changelog FICHIER] | --next patch|minor|major
#   --beta     autorise X.Y.Z-beta.N        --next  affiche seulement la version proposée
#   --dry-run  ne modifie rien : calcule sur des copies, affiche l'aperçu (et copie le CHANGELOG résultant
#              dans --preview-changelog)
# Sortie : dernière ligne « NEW_VERSION=X.Y.Z ». Écritures atomiques (temp + mv dans le même dossier) ;
# si une étape échoue, app.conf et CHANGELOG.md sont remis dans leur état d'origine.
set -euo pipefail

CONF=""; CL=""; TARGET=""; DRY=0; BETA=0; PREVIEW=""; NEXT=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --conf) shift; CONF="${1:-}" ;;
    --changelog) shift; CL="${1:-}" ;;
    --version) shift; TARGET="${1:-}" ;;
    --patch|--minor|--major) TARGET="${1#--}" ;;
    --next) shift; NEXT="${1:-}" ;;
    --beta) BETA=1 ;;
    --dry-run) DRY=1 ;;
    --preview-changelog) shift; PREVIEW="${1:-}" ;;
    *) echo "Option inconnue : $1" >&2; exit 2 ;;
  esac
  shift
done
die() { echo "Erreur : $*" >&2; exit 1; }
[[ -f "$CONF" ]] || die "app.conf introuvable : $CONF"
RE='^[0-9]+\.[0-9]+\.[0-9]+(-beta\.[0-9]+)?$'
vkey() {  # clé triable : une pré-version est inférieure à la version finale
  local c="${1%%-*}" b=0 s=1 x y z
  if [[ "$1" == *-beta.* ]]; then b="${1##*.}"; s=0; fi
  IFS=. read -r x y z <<<"$c"
  printf '%09d%09d%09d%d%09d' "$((10#$x))" "$((10#$y))" "$((10#$z))" "$s" "$((10#$b))"
}
CUR="$(sed -n 's/^VERSION="\([^"]*\)".*/\1/p' "$CONF" | head -1)"
[[ "$CUR" =~ $RE ]] || die "VERSION=\"$CUR\" (app.conf) doit être X.Y.Z ou X.Y.Z-beta.N."
IFS=. read -r X Y Z <<<"${CUR%%-*}"
X=$((10#$X)); Y=$((10#$Y)); Z=$((10#$Z))
compute() {
  case "$1" in
    patch) echo "$X.$Y.$((Z + 1))" ;;
    minor) echo "$X.$((Y + 1)).0" ;;
    major) echo "$((X + 1)).0.0" ;;
    *) echo "$1" ;;
  esac
}
if [[ -n "$NEXT" ]]; then
  case "$NEXT" in patch|minor|major) compute "$NEXT"; exit 0 ;; *) die "--next attend patch, minor ou major." ;; esac
fi
[[ -n "$TARGET" ]] || die "indiquez --version X.Y.Z, --patch, --minor ou --major."
NEW="$(compute "$TARGET")"
[[ "$NEW" =~ $RE ]] || die "version « $NEW » invalide : attendu X.Y.Z$([[ $BETA -eq 1 ]] && echo ' ou X.Y.Z-beta.N')."
[[ "$NEW" != *-* || $BETA -eq 1 ]] || die "« $NEW » est une pré-version : ajoutez --beta."
[[ "$NEW" != "$CUR" ]] || die "la version $NEW est déjà celle d'app.conf."
[[ "$(vkey "$NEW")" > "$(vkey "$CUR")" ]] || die "la version $NEW n'est pas supérieure à la version actuelle ($CUR)."
[[ -f "$CL" ]] || die "CHANGELOG introuvable : $CL"
grep -qxF '## [Non publié]' "$CL" || die "CHANGELOG.md n'a pas de section « ## [Non publié] »."
awk '/^## /{on=($0=="## [Non publié]");next} on&&/^### /{f=1} END{exit !f}' "$CL" \
  || die "« ## [Non publié] » ne contient aucune entrée (« ### … ») : rien à publier."
grep -E '^## ' "$CL" | grep -qF "$NEW" && die "CHANGELOG.md a déjà une section « ## … $NEW »."

HEADER="## $NEW — $(date +%F)"
TC="$(mktemp "$(dirname "$CONF")/.app.conf.XXXXXX")"
TL="$(mktemp "$(dirname "$CL")/.CHANGELOG.XXXXXX")"
BK="$(mktemp -d "${TMPDIR:-/tmp}/bump.XXXXXX")"
CHANGED=0
cleanup() {
  local rc=$?
  if [[ $rc -ne 0 && $CHANGED -eq 1 ]]; then
    cp -p "$BK/conf" "$CONF" 2>/dev/null || true; cp -p "$BK/cl" "$CL" 2>/dev/null || true
    echo "Échec : app.conf et CHANGELOG.md ont été remis dans leur état d'origine." >&2
  fi
  rm -rf "$TC" "$TL" "$BK"
}
trap cleanup EXIT
cp -p "$CONF" "$BK/conf"; cp -p "$CL" "$BK/cl"
sed "s/^VERSION=\"[^\"]*\"/VERSION=\"$NEW\"/" "$CONF" > "$TC"
grep -q "^VERSION=\"$NEW\"" "$TC" || die "ligne VERSION introuvable dans app.conf."
awk -v h="$HEADER" '!d && $0=="## [Non publié]"{print; print ""; print h; d=1; next}{print}' "$CL" > "$TL"
grep -qxF "$HEADER" "$TL" || die "écriture du CHANGELOG impossible."
chmod 644 "$TC" "$TL"

echo "Version : $CUR -> $NEW"
echo "En-tête créé dans CHANGELOG.md : $HEADER (puis un « ## [Non publié] » vide au-dessus)"
echo "Notes de version (début de la section) :"
awk -v v="$NEW" '/^## /{ if (on) exit; on = index($0, v) > 0; next } on{print}' "$TL" | awk 'NR<=20' | sed 's/^/  | /'
if [[ $DRY -eq 1 ]]; then
  [[ -z "$PREVIEW" ]] || cp "$TL" "$PREVIEW"
else
  CHANGED=1
  mv "$TC" "$CONF"; mv "$TL" "$CL"
  echo "app.conf et CHANGELOG.md mis à jour."
  CHANGED=0
fi
echo "NEW_VERSION=$NEW"
