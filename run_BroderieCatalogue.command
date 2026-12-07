#!/usr/bin/env bash
# Double-clic : prépare l'environnement si besoin puis lance Broderie Catalogue,
# puis ferme la fenêtre Terminal (l'app tourne détachée, sans tty).
cd "$(dirname "$0")" || exit 1
TTY_ME=$(tty)
BRODERIE_DETACH=1 bash ./run.sh "$@"
status=$?
if [ $status -ne 0 ]; then
  echo; echo "❌ Le lancement a échoué (code $status). Détails ci-dessus."
  read -r -p "Appuyez sur Entrée pour fermer…" _
  exit $status
fi
if [ "$TERM_PROGRAM" = "Apple_Terminal" ] && [ -x /usr/bin/osascript ]; then
  # Fermeture par un processus sans tty (sinon Terminal demande confirmation) ;
  # on ne ferme que si la fenêtre n'a qu'un onglet.
  SCRIPT='delay 0.3
try
tell application "Terminal"
repeat with w in windows
try
if (tty of selected tab of w) is "'"$TTY_ME"'" and (count of tabs of w) is 1 then close w
end try
end repeat
end tell
end try'
  if [ -x /usr/bin/perl ]; then
    ( exec /usr/bin/perl -MPOSIX -e 'POSIX::setsid(); exec @ARGV' /usr/bin/osascript -e "$SCRIPT" ) </dev/null >/dev/null 2>&1 &
  else
    ( exec /usr/bin/osascript -e "$SCRIPT" ) </dev/null >/dev/null 2>&1 &
  fi
  disown 2>/dev/null
fi
exit 0
