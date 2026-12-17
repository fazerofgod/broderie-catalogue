#!/usr/bin/env bash
# Publie une version complète sur GitHub (jamais lancé automatiquement).
# Usage : bash packaging/publish_release.sh [--beta] [--notes-file F] [--yes] [--dry-run]
#                                           [--skip-tests] [--skip-build] [--no-git]
#                                           [--patch|--minor|--major|--version X.Y.Z|--no-bump] [--bump-only]
#                                           [--arm64-dmg CHEMIN] [--intel-dmg CHEMIN]
# Pipeline : version (packaging/bump_version.sh) -> vérifications (gh, visibilité du dépôt, release existante,
#   CHANGELOG, git) -> tests (~8 min) -> build Apple Silicon puis Intel (packaging/build_app.sh)
#   -> vérification des deux .dmg (version ET architecture réelle de l'exécutable)
#   -> archive des sources (contrôle : aucun secret ni fichier local) -> SHA256SUMS.txt
#   -> récapitulatif + confirmation -> tag annoté, push, release en brouillon, upload (--clobber),
#   publication, puis liste des liens de téléchargement.
#   Version : si le CHANGELOG a déjà la section « ## VERSION — date » de la VERSION d'app.conf, elle est publiée
#   telle quelle. Sinon, sans --yes (terminal), la version suivante est proposée (Entrée = patch) ; ou
#   --patch / --minor / --major / --version X.Y.Z. Le changement réécrit app.conf et le CHANGELOG
#   (« [Non publié] » -> « ## X.Y.Z — date », nouveau « [Non publié] » vide) et les commite (« Version X.Y.Z »).
#   --no-bump     publie VERSION telle quelle, sans rien proposer
#   --bump-only   s'arrête après le changement de version (test, ou préparation manuelle)
#   --arm64-dmg / --intel-dmg  utilise un .dmg construit ailleurs (ex. sur un Mac Intel) au lieu de le
#                 construire ici ; version et architecture sont quand même vérifiées
#   --beta        pré-version (« prerelease ») : proposée seulement au canal « beta » de l'app
#   --notes-file  notes de version (markdown) ; sinon RELEASE_NOTES.md, sinon la section « ## X.Y.Z » de
#                 CHANGELOG.md, sinon saisie au clavier
#   --yes         ne demande aucune confirmation (les situations risquées font alors échouer le script)
#   --dry-run     affiche toutes les commandes (git, gh) sans rien exécuter ni modifier (tests et build sautés)
#   --skip-tests  ne lance pas pytest        --skip-build  réutilise les .dmg déjà présents dans dist/
#   --no-git      ni commit, ni tag, ni push : gh crée le tag lui-même à la publication
# Reprise : si la release existe en brouillon (échec après sa création), relancer la même commande.
# Prérequis : `gh` (https://cli.github.com) installé et authentifié (`gh auth login`).
# Variables : PUBLISH_REPO=dépôt GitHub « propriétaire/nom » (défaut ci-dessous ; aucun secret : gh utilise le
# jeton de son trousseau). Tests : PUBLISH_DIST=dossier des .dmg (défaut : dist/), PUBLISH_ROOT=racine du dépôt
# git/CHANGELOG, PUBLISH_CONF=app.conf.
# Noms des assets (sans espace, GitHub les remplacerait) : BroderieCatalogue-vX.Y.Z-arm64.dmg et -x86_64.dmg
# (même convention que core/updater.py:release_asset_name).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_ROOT="$(cd "$HERE/.." && pwd)"
ROOT="${PUBLISH_ROOT:-$APP_ROOT}"
# shellcheck source=/dev/null
CONF="${PUBLISH_CONF:-$HERE/app.conf}"
source "$CONF"
: "${APP_NAME:?APP_NAME manquant dans app.conf}" "${VERSION:?VERSION manquant dans app.conf}"
DIST="${PUBLISH_DIST:-$APP_ROOT/dist}"
TAG="v$VERSION"
REPO="${PUBLISH_REPO:-fazerofgod/broderie-catalogue}"

BETA=0; YES=0; DRY=0; NOTES_FILE=""; SKIP_TESTS=0; SKIP_BUILD=0; NO_GIT=0
BUMP=""; NO_BUMP=0; BUMP_ONLY=0; ARM_DMG=""; INTEL_DMG=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --beta) BETA=1 ;;
    --yes) YES=1 ;;
    --dry-run) DRY=1 ;;
    --skip-tests) SKIP_TESTS=1 ;;
    --skip-build) SKIP_BUILD=1 ;;
    --no-git) NO_GIT=1 ;;
    --patch|--minor|--major) BUMP="$1" ;;
    --version) shift; BUMP="--version ${1:-}"; [[ -n "${1:-}" ]] || { echo "--version demande X.Y.Z." >&2; exit 2; } ;;
    --no-bump) NO_BUMP=1 ;;
    --bump-only) BUMP_ONLY=1 ;;
    --arm64-dmg) shift; ARM_DMG="${1:-}"; [[ -n "$ARM_DMG" ]] || { echo "--arm64-dmg demande un fichier." >&2; exit 2; } ;;
    --intel-dmg) shift; INTEL_DMG="${1:-}"; [[ -n "$INTEL_DMG" ]] || { echo "--intel-dmg demande un fichier." >&2; exit 2; } ;;
    --notes-file) shift; NOTES_FILE="${1:-}"; [[ -n "$NOTES_FILE" ]] || { echo "--notes-file demande un fichier." >&2; exit 2; } ;;
    *) echo "Option inconnue : $1 (attendu : --beta, --notes-file F, --yes, --dry-run, --skip-tests, --skip-build, --no-git, --patch, --minor, --major, --version X.Y.Z, --no-bump, --bump-only, --arm64-dmg F, --intel-dmg F)" >&2; exit 2 ;;
  esac
  shift
done
[[ -z "$BUMP" || $NO_BUMP -eq 0 ]] || { echo "--no-bump est incompatible avec --patch/--minor/--major/--version." >&2; exit 2; }

NOTES=""; STAGE=""; PUBLISHING=0; PREVIEW_CL=""
cleanup() {
  local rc=$?
  [[ -n "$NOTES" ]] && rm -f "$NOTES"
  [[ -n "$STAGE" ]] && rm -rf "$STAGE"
  [[ -n "$PREVIEW_CL" ]] && rm -f "$PREVIEW_CL"
  if [[ $rc -ne 0 && $PUBLISHING -eq 1 ]]; then
    echo "La publication s'est arrêtée en cours de route : la release $TAG est restée en brouillon." >&2
    echo "Il suffit de relancer la même commande : le brouillon sera repris (fichiers renvoyés puis publiés)." >&2
  fi
}
trap cleanup EXIT
die() { echo "Erreur : $*" >&2; exit 1; }
ask() { local r=""; read -r -p "$1 (o/N) " r || true; [[ "$r" =~ ^[oOyY]$ ]]; }
# Exécute, ou affiche seulement avec --dry-run.
run() { if [[ $DRY -eq 1 ]]; then echo "  (--dry-run) $*"; else "$@"; fi; }
git_() { git -C "$ROOT" "$@"; }

# --- a. Version (packaging/bump_version.sh) -----------------------------------------------------------
CL_FILE="$ROOT/CHANGELOG.md"
has_section() { [[ -f "$CL_FILE" ]] && grep -E "^## " "$CL_FILE" | grep -qF "$1"; }
bump() {  # $@ = options de bump_version.sh ; met à jour VERSION/TAG (et le CHANGELOG d'aperçu en --dry-run)
  local out args=(--conf "$CONF" --changelog "$ROOT/CHANGELOG.md") new
  [[ $BETA -eq 1 ]] && args+=(--beta)
  if [[ $DRY -eq 1 ]]; then PREVIEW_CL="$(mktemp /tmp/broderie-cl.XXXX)"; args+=(--dry-run --preview-changelog "$PREVIEW_CL"); fi
  out="$(bash "$HERE/bump_version.sh" "${args[@]}" "$@")" || die "changement de version impossible (voir ci-dessus)."
  printf '%s\n' "$out" | sed '$d'
  new="${out##*NEW_VERSION=}"
  if [[ $DRY -eq 1 ]]; then
    echo "  (--dry-run) rien n'est écrit ; git commit -m \"Version $new\" serait fait sur app.conf et CHANGELOG.md"
    CL_FILE="$PREVIEW_CL"
  elif [[ $NO_GIT -eq 0 ]]; then
    git_ rev-parse --git-dir >/dev/null 2>&1 || die "$ROOT n'est pas un dépôt git (ou utilisez --no-git)."
    git_ add -- "$CONF" "$ROOT/CHANGELOG.md" && git_ commit -q -m "Version $new" -- "$CONF" "$ROOT/CHANGELOG.md" \
      || die "le commit « Version $new » a échoué (app.conf et CHANGELOG.md sont déjà modifiés)."
  fi
  VERSION="$new"; TAG="v$VERSION"
}
if [[ $NO_BUMP -eq 0 ]]; then
  if [[ -n "$BUMP" ]]; then
    # shellcheck disable=SC2086
    bump $BUMP
  elif [[ $YES -eq 0 && $DRY -eq 0 && -t 0 ]] && ! has_section "$VERSION"; then
    PROPOSED="$(bash "$HERE/bump_version.sh" --conf "$CONF" --changelog "$ROOT/CHANGELOG.md" --next patch)"
    echo "Version actuelle : $VERSION (pas encore de section dans CHANGELOG.md)"
    read -r -p "Nouvelle version (X.Y.Z, Entrée = $PROPOSED, « = » = garder $VERSION) : " ANSWER || true
    ANSWER="${ANSWER:-$PROPOSED}"
    [[ "$ANSWER" == "=" || "$ANSWER" == "$VERSION" ]] || bump --version "$ANSWER"
  fi
fi
if [[ $BUMP_ONLY -eq 1 ]]; then echo "(--bump-only) version : $VERSION"; exit 0; fi

# --- b. Vérifications préalables ---------------------------------------------------------------------
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$ ]] || die "VERSION=\"$VERSION\" (app.conf) doit être X.Y.Z ou X.Y.Z-beta.N."
if [[ "$VERSION" == *-* && $BETA -eq 0 ]]; then die "VERSION $VERSION est une pré-version : ajoutez --beta."; fi
if [[ "$VERSION" != *-* && $BETA -eq 1 ]]; then die "--beta demande une VERSION de pré-version (X.Y.Z-beta.N), pas $VERSION."; fi

command -v gh >/dev/null 2>&1 || die "« gh » n'est pas installé (brew install gh), puis « gh auth login »."
gh auth status >/dev/null 2>&1 || die "« gh » n'est pas authentifié : lancez « gh auth login »."

VISIBILITY="$(gh repo view "$REPO" --json visibility --jq .visibility 2>/dev/null || true)"
VISIBILITY="$(printf '%s' "${VISIBILITY:-inconnue}" | tr '[:lower:]' '[:upper:]')"
if [[ "$VISIBILITY" == "PRIVATE" ]]; then
  echo "ATTENTION : le dépôt $REPO est PRIVÉ : les visiteurs et la mise à jour intégrée ne pourront pas télécharger cette release." >&2
  if [[ $YES -eq 0 ]]; then ask "Continuer malgré tout ?" || { echo "Annulé."; exit 1; }; fi
fi

RESUME=0
if REL_DRAFT="$(gh release view "$TAG" --repo "$REPO" --json isDraft --jq .isDraft 2>/dev/null)"; then
  if [[ "$REL_DRAFT" == "true" ]]; then
    RESUME=1; echo "Un brouillon $TAG existe déjà : reprise (fichiers renvoyés avec --clobber, puis publication)."
  else
    die "la release $TAG existe déjà et est publiée sur $REPO."
  fi
fi

if [[ -z "$NOTES_FILE" ]] && ! has_section "$VERSION"; then
  echo "CHANGELOG.md n'a pas de section « ## … $VERSION » : le « [Non publié] » n'a pas été renommé." >&2
  if [[ $YES -eq 1 ]]; then
    die "renommez « ## [Non publié] » en « ## $VERSION — AAAA-MM-JJ » dans CHANGELOG.md, recréez un « ## [Non publié] » vide (voir CLAUDE.md), commitez, puis relancez (ou passez --notes-file)."
  fi
  ask "Publier quand même sans notes issues du CHANGELOG ?" || { echo "Annulé."; exit 1; }
fi

# --- c. Git ------------------------------------------------------------------------------------------
BRANCH=""
if [[ $NO_GIT -eq 0 ]]; then
  git_ rev-parse --git-dir >/dev/null 2>&1 || die "$ROOT n'est pas un dépôt git (ou utilisez --no-git)."
  git_ remote get-url origin >/dev/null 2>&1 || die "le dépôt git n'a pas de remote « origin »."
  BRANCH="$(git_ symbolic-ref --short -q HEAD || true)"
  [[ -n "$BRANCH" ]] || die "HEAD détaché : placez-vous sur une branche."
  if [[ "$BRANCH" != "main" ]]; then
    echo "ATTENTION : la branche courante est « $BRANCH » (et non « main »)." >&2
    if [[ $YES -eq 0 ]]; then ask "Publier depuis « $BRANCH » ?" || { echo "Annulé."; exit 1; }; fi
  fi
  if [[ -n "$(git_ status --porcelain)" ]]; then
    echo "Modifications non commitées :"; git_ status --short
    if [[ $DRY -eq 1 ]]; then
      echo "  (--dry-run) git add -A && git commit -m \"Version $VERSION\""
    elif [[ $YES -eq 1 ]]; then
      die "des modifications ne sont pas commitées (liste ci-dessus) : commitez-les, ou lancez sans --yes pour les commiter en « Version $VERSION »."
    else
      ask "Tout commiter avec le message « Version $VERSION » ?" || { echo "Annulé."; exit 1; }
      git_ add -A && git_ commit -q -m "Version $VERSION"
    fi
  fi
  if git_ rev-parse -q --verify "refs/tags/$TAG" >/dev/null; then
    [[ "$(git_ rev-list -n1 "$TAG")" == "$(git_ rev-parse HEAD)" ]] || die "le tag $TAG existe déjà et ne pointe pas sur HEAD."
  fi
fi

# --- d. Tests ----------------------------------------------------------------------------------------
if [[ $SKIP_TESTS -eq 0 ]]; then
  echo "==> Tests (environ 8 minutes)"
  if [[ $DRY -eq 1 ]]; then echo "  (--dry-run) $APP_ROOT/.venv/bin/python -m pytest -q -p no:randomly"
  else (cd "$APP_ROOT" && .venv/bin/python -m pytest -q -p no:randomly) || die "les tests échouent : publication abandonnée."; fi
fi

# --- e. Build ----------------------------------------------------------------------------------------
if [[ $SKIP_BUILD -eq 0 ]]; then
  echo "==> Build Apple Silicon puis Intel"
  NO_INTEL_HINT="Construisez l'image Intel sur un Mac Intel puis relancez avec --intel-dmg CHEMIN."
  if [[ $DRY -eq 1 ]]; then
    [[ -n "$ARM_DMG" ]] || echo "  (--dry-run) bash packaging/build_app.sh"
    [[ -n "$INTEL_DMG" ]] || echo "  (--dry-run) bash packaging/build_app.sh --intel"
  else
    if [[ -z "$INTEL_DMG" ]] && ! arch -x86_64 /usr/bin/true 2>/dev/null; then
      echo "Rosetta n'est pas installé : il permet de construire la version Intel sur ce Mac." >&2
      [[ $YES -eq 0 ]] || die "installez Rosetta (softwareupdate --install-rosetta --agree-to-license). $NO_INTEL_HINT"
      ask "L'installer maintenant ?" || die "Rosetta est requis pour la version Intel. $NO_INTEL_HINT"
      softwareupdate --install-rosetta --agree-to-license || die "installation de Rosetta impossible. $NO_INTEL_HINT"
    fi
    [[ -n "$ARM_DMG" ]] || (cd "$APP_ROOT" && bash packaging/build_app.sh) || die "le build Apple Silicon a échoué (détails ci-dessus)."
    [[ -n "$INTEL_DMG" ]] || (cd "$APP_ROOT" && bash packaging/build_app.sh --intel) || die "le build Intel a échoué (détails ci-dessus). $NO_INTEL_HINT"
  fi
fi

# --- f. Vérification des .dmg, noms d'assets, empreintes, notes ---------------------------------------
LOCAL_ARM="${ARM_DMG:-$DIST/$APP_NAME v$VERSION (Apple Silicon).dmg}"; LOCAL_INTEL="${INTEL_DMG:-$DIST/$APP_NAME v$VERSION (Intel).dmg}"
ASSET_ARM="BroderieCatalogue-v$VERSION-arm64.dmg"; ASSET_INTEL="BroderieCatalogue-v$VERSION-x86_64.dmg"
ASSET_SRC="BroderieCatalogue-v$VERSION-source.tar.gz"; SRC_FILES=()
FORBIDDEN='(^|/)(\.env(\.(local|prod|production|dev|development))?|[^/]*\.(pem|p12|key|pyc)|[^/]*credentials[^/]*|\.claude-handoff\.md|\.DS_Store)$|(^|/)\.claude/settings\.local\.json$|(^|/)(\.venv|venv|__pycache__|build|dist)/'
VIRTUAL=0; [[ $DRY -eq 1 && $SKIP_BUILD -eq 0 ]] && VIRTUAL=1   # dry-run sans build : les .dmg n'existent pas encore

dmg_inspect() {  # affiche « version|architectures de l'exécutable principal »
  local mnt v exe a; mnt="$(mktemp -d /tmp/broderie-pub.XXXX)"
  if ! hdiutil attach -quiet -readonly -nobrowse -mountpoint "$mnt" "$1" >/dev/null 2>&1; then rmdir "$mnt" 2>/dev/null; echo "?|?"; return; fi
  v="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$mnt/$APP_NAME.app/Contents/Info.plist" 2>/dev/null || echo "?")"
  exe="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleExecutable' "$mnt/$APP_NAME.app/Contents/Info.plist" 2>/dev/null || echo "?")"
  a="$(lipo -archs "$mnt/$APP_NAME.app/Contents/MacOS/$exe" 2>/dev/null || echo "?")"
  hdiutil detach -quiet "$mnt" >/dev/null 2>&1 || true; rmdir "$mnt" 2>/dev/null || true
  echo "$v|$a"
}

if [[ $VIRTUAL -eq 0 ]]; then
  for f in "$LOCAL_ARM" "$LOCAL_INTEL"; do [[ -f "$f" ]] || die "image manquante : $f (lancez _Build_BroderieCatalogue.command)."; done
  for pair in "$LOCAL_ARM:arm64" "$LOCAL_INTEL:x86_64"; do
    f="${pair%:*}"; want="${pair##*:}"; info="$(dmg_inspect "$f")"; v="${info%%|*}"; archs="${info#*|}"
    [[ "$v" == "$VERSION" ]] || die "$(basename "$f") contient la version « $v » (app.conf : $VERSION). Reconstruisez les deux images."
    case " $archs " in *" $want "*) ;; *) die "$(basename "$f") : l'exécutable est « $archs » alors que « $want » est attendu (image mal nommée ou mauvais Mac) : $([[ $want == x86_64 ]] && echo 'utilisez --intel-dmg avec une image construite pour Intel' || echo 'reconstruisez-la')." ;; esac
  done
  # Dossier temporaire sur le même volume : liens physiques (repli : copie) aux noms d'assets.
  STAGE="$(mktemp -d "$DIST/.publish.XXXX")"
  ln "$LOCAL_ARM" "$STAGE/$ASSET_ARM" 2>/dev/null || cp "$LOCAL_ARM" "$STAGE/$ASSET_ARM"
  ln "$LOCAL_INTEL" "$STAGE/$ASSET_INTEL" 2>/dev/null || cp "$LOCAL_INTEL" "$STAGE/$ASSET_INTEL"
  if [[ $NO_GIT -eq 0 ]]; then
    # Même commit que le tag (créé plus bas sur HEAD, après le commit éventuel de l'étape c).
    git_ archive --format=tar.gz --prefix="BroderieCatalogue-$VERSION/" -o "$STAGE/$ASSET_SRC" HEAD \
      || die "git archive a échoué."
    BAD="$(tar -tzf "$STAGE/$ASSET_SRC" | sed 's|^[^/]*/||' | grep -E "$FORBIDDEN" || true)"
    [[ -z "$BAD" ]] || die "l'archive des sources contient des fichiers interdits (secrets ou fichiers locaux) :
$BAD"
    SRC_FILES=("$ASSET_SRC")
  fi
  ( cd "$STAGE" && shasum -a 256 "$ASSET_ARM" "$ASSET_INTEL" ${SRC_FILES[@]+"${SRC_FILES[@]}"} ) > "$STAGE/SHA256SUMS.txt"
else
  STAGE="$(mktemp -d "${TMPDIR:-/tmp}/broderie-pub.XXXX")"
  [[ $NO_GIT -eq 1 ]] || SRC_FILES=("$ASSET_SRC")
  for n in "$ASSET_ARM" "$ASSET_INTEL" ${SRC_FILES[@]+"${SRC_FILES[@]}"}; do printf '(calculées après le build)  %s\n' "$n"; done > "$STAGE/SHA256SUMS.txt"
fi
SUMS="$STAGE/SHA256SUMS.txt"
FILES=("$STAGE/$ASSET_ARM" "$STAGE/$ASSET_INTEL")
for n in ${SRC_FILES[@]+"${SRC_FILES[@]}"}; do FILES+=("$STAGE/$n"); done
FILES+=("$SUMS")
for f in "${FILES[@]}"; do   # GitHub renomme les espaces et parenthèses : le nom publié ne serait plus celui attendu
  [[ "$(basename "$f")" =~ ^[A-Za-z0-9._-]+$ ]] || die "nom de fichier à publier non sûr : $(basename "$f") (lettres, chiffres, . _ - seulement)."
done

NOTES="$(mktemp /tmp/broderie-notes.XXXX)"
if [[ -n "$NOTES_FILE" ]]; then
  [[ -f "$NOTES_FILE" ]] || die "fichier de notes introuvable : $NOTES_FILE"
  cp "$NOTES_FILE" "$NOTES"
elif [[ -f "$ROOT/RELEASE_NOTES.md" ]]; then
  cp "$ROOT/RELEASE_NOTES.md" "$NOTES"
elif [[ -f "$CL_FILE" ]] && awk -v v="$VERSION" '
      /^## /{ if (on) exit; on = index($0, v) > 0; next } on{print}' "$CL_FILE" | grep -q .; then
  awk -v v="$VERSION" '/^## /{ if (on) exit; on = index($0, v) > 0; next } on{print}' "$CL_FILE" > "$NOTES"
elif [[ $YES -eq 0 && $DRY -eq 0 ]]; then
  echo "Notes de version (markdown ; terminez par une ligne vide) :"
  while IFS= read -r line && [[ -n "$line" ]]; do printf '%s\n' "$line" >> "$NOTES"; done
fi
[[ -s "$NOTES" ]] || echo "Release $TAG" > "$NOTES"
{ printf '\n\nEmpreintes SHA-256 :\n\n'; sed 's/^/    /' "$SUMS"; } >> "$NOTES"

# --- g. Récapitulatif et confirmation ----------------------------------------------------------------
TITLE="$APP_NAME $VERSION"
echo "==> Publication"
echo "Dépôt   : $REPO (visibilité : $VISIBILITY)"
echo "Tag     : $TAG$([[ $BETA -eq 1 ]] && echo '  (pré-version)')$([[ $NO_GIT -eq 1 ]] && echo '  (--no-git : créé par gh)')$([[ $RESUME -eq 1 ]] && echo '  (reprise du brouillon)')"
echo "Fichiers:"
for f in "${FILES[@]}"; do
  if [[ -e "$f" && $VIRTUAL -eq 0 ]]; then echo "  - $(basename "$f") ($(du -sh "$f" | cut -f1))"; else echo "  - $(basename "$f")"; fi
done
echo "Notes   :"; sed 's/^/  | /' "$NOTES"
if [[ $DRY -eq 0 && $YES -eq 0 ]]; then ask "Publier cette release sur GitHub ?" || { echo "Annulé."; exit 1; }; fi

# --- h. Publication ----------------------------------------------------------------------------------
[[ $DRY -eq 1 ]] && echo && echo "Commandes qui seraient exécutées :"
if [[ $NO_GIT -eq 0 ]]; then
  if ! git_ rev-parse -q --verify "refs/tags/$TAG" >/dev/null 2>&1; then
    run git -C "$ROOT" tag -a "$TAG" -m "$TITLE"
  fi
  run git -C "$ROOT" push origin "$BRANCH"
  run git -C "$ROOT" push origin "$TAG"
fi
PUBLISHING=1
if [[ $RESUME -eq 0 ]]; then
  CREATE=(gh release create "$TAG" --repo "$REPO" --draft --title "$TITLE" --notes-file "$NOTES")
  [[ $NO_GIT -eq 0 ]] && CREATE+=(--verify-tag)
  [[ $BETA -eq 1 ]] && CREATE+=(--prerelease)
  run "${CREATE[@]}"
fi
run gh release upload "$TAG" "${FILES[@]}" --repo "$REPO" --clobber
EDIT=(gh release edit "$TAG" --repo "$REPO" --draft=false)
[[ $BETA -eq 0 ]] && EDIT+=(--latest)
run "${EDIT[@]}"
PUBLISHING=0
if [[ $DRY -eq 1 ]]; then echo "(--dry-run) Rien n'a été exécuté."; exit 0; fi
echo "OK : release $TAG publiée : $(gh release view "$TAG" --repo "$REPO" --json url --jq .url 2>/dev/null || echo "https://github.com/$REPO/releases/tag/$TAG")"
echo "Fichiers publiés :"
gh release view "$TAG" --repo "$REPO" --json assets --jq '.assets[] | "  \(.name)  \(.url)"' 2>/dev/null || echo "  (liste indisponible)"
