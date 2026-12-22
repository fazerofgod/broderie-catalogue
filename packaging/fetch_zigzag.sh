#!/usr/bin/env bash
# Télécharge le moteur de broderie zigzag (Apache-2.0, https://github.com/simpsoka/zigzag) vers vendor/zigzag/.
# Idempotent ; hors ligne ou en cas d'échec : avertissement et sortie 0 (l'app a un repli numpy).
# Variables : ZIGZAG_CACHE (dossier de cache du .dmg, défaut ~/Library/Caches/BroderieCatalogue/zigzag).
ZZ_VERSION="0.1.27"
ZZ_SHA256="02a35e3aa42e17936a0316c3798b883699688bc61aa75584a8e365e444aae275"
ZZ_URL="https://github.com/simpsoka/zigzag/releases/download/v$ZZ_VERSION/ZigZag-$ZZ_VERSION.dmg"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="$ROOT/vendor/zigzag"
CACHE="${ZIGZAG_CACHE:-$HOME/Library/Caches/BroderieCatalogue/zigzag}"
DMG="$CACHE/ZigZag-$ZZ_VERSION.dmg"
MNT=""

warn() { echo "Avertissement : moteur zigzag non installé ($1) ; repli numpy." >&2; }
cleanup() { [[ -n "$MNT" ]] && hdiutil detach -quiet "$MNT" 2>/dev/null || hdiutil detach -quiet -force "$MNT" 2>/dev/null; [[ -n "$MNT" ]] && rmdir "$MNT" 2>/dev/null; true; }
trap cleanup EXIT

if [[ "$(cat "$OUT/VERSION" 2>/dev/null)" == "$ZZ_VERSION" && -x "$OUT/zigzag" ]]; then exit 0; fi
[[ "$(uname)" == "Darwin" ]] || { warn "macOS requis"; exit 0; }

sha_ok() { [[ -f "$1" && "$(shasum -a 256 "$1" | awk '{print $1}')" == "$ZZ_SHA256" ]]; }
mkdir -p "$CACHE" 2>/dev/null || { warn "cache inaccessible"; exit 0; }
if ! sha_ok "$DMG"; then
  rm -f "$DMG"
  echo "==> Téléchargement de zigzag $ZZ_VERSION (~90 Mo)"
  curl -fL --retry 2 --connect-timeout 15 -sS -o "$DMG.part" "$ZZ_URL" || { rm -f "$DMG.part"; warn "téléchargement impossible"; exit 0; }
  mv "$DMG.part" "$DMG"
  sha_ok "$DMG" || { rm -f "$DMG"; echo "Erreur : somme SHA-256 de zigzag incorrecte, installation annulée." >&2; warn "SHA-256 différent"; exit 0; }
fi

MNT="$(mktemp -d -t zigzag)" || { warn "dossier temporaire"; MNT=""; exit 0; }
hdiutil attach -readonly -nobrowse -quiet -mountpoint "$MNT" "$DMG" || { warn "montage impossible"; rmdir "$MNT"; MNT=""; exit 0; }
SRC="$MNT/ZigZag.app/Contents"
STAGE="$ROOT/vendor/.zigzag.tmp"
rm -rf "$STAGE"; mkdir -p "$STAGE"
if cp "$SRC/MacOS/zigzag" "$STAGE/zigzag" && cp -R "$SRC/Resources/fonts" "$STAGE/fonts" \
   && cp "$SRC/Resources/LICENSE" "$SRC/Resources/NOTICE" "$SRC/Resources/THIRD-PARTY-NOTICES.md" "$STAGE/" \
   && chmod +x "$STAGE/zigzag" && printf '%s\n' "$ZZ_VERSION" > "$STAGE/VERSION"; then
  rm -rf "$OUT"; mv "$STAGE" "$OUT"          # remplacement atomique : jamais de dossier à moitié rempli
  echo "zigzag $ZZ_VERSION installé dans vendor/zigzag/."
else
  rm -rf "$STAGE"; warn "copie impossible"
fi
exit 0
