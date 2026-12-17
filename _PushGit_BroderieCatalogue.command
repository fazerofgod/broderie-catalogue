#!/usr/bin/env bash
# Double-clic : commit (message tiré de « ## [Non publié] » du CHANGELOG) + push, puis propose une release GitHub.
# - git add -A ; refuse et désindexe les fichiers sensibles (.env*, *.p12, *.pem, *.key, credentials*,
#   .claude/settings.local.json, .claude-handoff.md).
# - Message : 1re ligne « ### » de la section sans « ### » = sujet, le reste de la section = corps ;
#   section vide -> saisie au clavier (refus si vide).
# - Release : packaging/publish_release.sh sans option (arbre propre après ce commit : pas de double commit).
cd "$(dirname "$0")" || exit 1

finish() {
  echo
  if [ "$1" -ne 0 ]; then echo "❌ Publication interrompue (code $1). Détails ci-dessus."; else echo "✅ Terminé."; fi
  read -r -p "Appuyez sur Entrée pour fermer…" _ || true
  exit "$1"
}

git rev-parse --git-dir >/dev/null 2>&1 || { echo "Ce dossier n'est pas un dépôt git."; finish 1; }

git add -A
SENSITIVE="$(git diff --cached --name-only | grep -E '(^|/)(\.env[^/]*|[^/]*\.p12|[^/]*\.pem|[^/]*\.key|credentials[^/]*|\.claude/settings\.local\.json|\.claude-handoff\.md)$' || true)"
if [ -n "$SENSITIVE" ]; then
  echo "$SENSITIVE" | while IFS= read -r f; do git reset -q HEAD -- "$f"; done
  echo "Fichiers sensibles retirés de l'index (rien n'a été commité) :"
  echo "$SENSITIVE" | sed 's/^/  - /'
  echo "Ajoutez-les à .gitignore ou supprimez-les, puis relancez."
  finish 1
fi

if git diff --cached --quiet; then
  echo "Rien à commiter."
else
  # Section « ## [Non publié] » du CHANGELOG, sans ses lignes vides de tête et de queue.
  SECTION="$(awk '/^## \[Non publié\]/{f=1; next} /^## /{f=0} f' CHANGELOG.md 2>/dev/null \
    | awk 'NF{p=1} p' | sed -e :a -e '/^[[:space:]]*$/{$d;N;ba' -e '}')"
  SUBJECT="$(printf '%s\n' "$SECTION" | grep -m1 '^### ' | sed 's/^### //')"
  if [ -n "$SUBJECT" ]; then
    BODY="$(printf '%s\n' "$SECTION" | awk -v s="### $SUBJECT" '!d && $0==s {d=1; next} 1')"
    git commit -q -m "$SUBJECT" -m "$BODY" || finish 1
  else
    read -r -p "Section « Non publié » vide. Message du commit : " MSG || true
    [ -n "$MSG" ] || { echo "Message vide : commit refusé."; git reset -q; finish 1; }
    git commit -q -m "$MSG" || finish 1
  fi
  echo "Commit créé : $(git log -1 --format=%s)"
fi

if git rev-parse --abbrev-ref '@{u}' >/dev/null 2>&1; then
  AHEAD="$(git rev-list --count '@{u}..HEAD')"
  if [ "$AHEAD" -gt 0 ]; then git push || finish 1; else echo "Déjà à jour avec le dépôt distant."; fi
else
  git push -u origin HEAD || finish 1
fi

read -r -p "Publier aussi une release GitHub (tests, build, tag, .dmg) ? (o/N) " ANS || true
case "$ANS" in
  o|O)
    bash packaging/publish_release.sh
    finish $?
    ;;
esac
finish 0
