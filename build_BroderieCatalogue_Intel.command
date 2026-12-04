#!/usr/bin/env bash
# Double-clic : construit « Broderie Catalogue.app » pour Mac Intel (x86_64), sous Rosetta,
# dans build-intel/. Prérequis : Rosetta et un Python 3.12 universal2 (installeur python.org).
# Options transmises à packaging/build_app.sh : --install, --no-dmg, --open
cd "$(dirname "$0")" || exit 1

if ! arch -x86_64 /usr/bin/true 2>/dev/null; then
  echo "Rosetta n'est pas installé : il permet de construire la version Intel sur ce Mac."
  read -r -p "L'installer maintenant ? (o/N) " rep
  if [[ "$rep" =~ ^[oOyY]$ ]]; then
    softwareupdate --install-rosetta --agree-to-license || {
      echo; echo "❌ Installation de Rosetta impossible."; read -r -p "Appuyez sur Entrée pour fermer…" _; exit 1; }
  else
    read -r -p "Appuyez sur Entrée pour fermer…" _; exit 1
  fi
fi

if bash packaging/build_app.sh --intel "$@"; then
  echo; echo "✅ Version Intel prête."
  echo "   À transmettre : dist/Broderie Catalogue (Intel).dmg  (macOS 11 Big Sur minimum)"
  echo "   Sur le Mac Intel : ouvrir le .dmg puis « Installer Broderie Catalogue.command »."
  echo "   Ne transmettez pas le .app seul (zip, NAS…) : il arriverait « endommagé »."
  open -R "dist/Broderie Catalogue (Intel).dmg" 2>/dev/null || true
  read -r -p "Appuyez sur Entrée pour fermer…" _
else
  status=$?
  echo; echo "❌ Le build Intel a échoué (code $status). Détails ci-dessus."
  if [[ $status -eq 127 ]]; then
    read -r -p "Ouvrir la page de téléchargement de Python (python.org) ? (o/N) " rep
    [[ "$rep" =~ ^[oOyY]$ ]] && open "https://www.python.org/downloads/macos/"
  fi
  read -r -p "Appuyez sur Entrée pour fermer…" _
  exit $status
fi
