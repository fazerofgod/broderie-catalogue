#!/usr/bin/env bash
# Double-clic : construit les deux versions de « Broderie Catalogue », l'une après l'autre
# (verrou commun dans build_app.sh) : Apple Silicon dans build/, Intel sous Rosetta dans build-intel/.
# Résultat : dist/Broderie Catalogue (Apple Silicon).dmg et dist/Broderie Catalogue (Intel).dmg
# Prérequis : Rosetta et un Python 3.12 universal2 (installeur python.org).
# Options transmises à packaging/build_app.sh : --install, --no-dmg
cd "$(dirname "$0")" || exit 1
pause() { read -r -p "Appuyez sur Entrée pour fermer…" _; }

if ! arch -x86_64 /usr/bin/true 2>/dev/null; then
  echo "Rosetta n'est pas installé : il permet de construire la version Intel sur ce Mac."
  read -r -p "L'installer maintenant ? (o/N) " rep
  if [[ "$rep" =~ ^[oOyY]$ ]]; then
    softwareupdate --install-rosetta --agree-to-license || {
      echo; echo "❌ Installation de Rosetta impossible."; pause; exit 1; }
  else
    pause; exit 1
  fi
fi

echo "======== Apple Silicon ========"
bash packaging/build_app.sh "$@"; arm=$?
echo; echo "======== Intel (Rosetta) ========"
bash packaging/build_app.sh --intel "$@"; intel=$?

echo
report() {  # $1 libellé, $2 statut
  if [[ $2 -eq 0 ]]; then echo "✅ $1 : dist/Broderie Catalogue ($1).dmg"
  else echo "❌ $1 : échec (code $2), détails ci-dessus."; fi
}
report "Apple Silicon" $arm
report "Intel" $intel
if [[ $arm -eq 0 || $intel -eq 0 ]]; then
  echo "   Sur l'autre Mac : ouvrir le .dmg puis « Installer Broderie Catalogue.command » (macOS 11 minimum)."
  echo "   Ne transmettez pas le .app seul (zip, NAS…) : il arriverait « endommagé »."
  open dist 2>/dev/null || true
fi
if [[ $arm -eq 127 || $intel -eq 127 ]]; then
  read -r -p "Ouvrir la page de téléchargement de Python (python.org) ? (o/N) " rep
  [[ "$rep" =~ ^[oOyY]$ ]] && open "https://www.python.org/downloads/macos/"
fi
pause
[[ $arm -eq 0 && $intel -eq 0 ]]
