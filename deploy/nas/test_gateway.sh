#!/usr/bin/env bash
# Vérifie le portail. Usage : BASE=http://127.0.0.1:8088 TOKEN=... ./test_gateway.sh
set -u
: "${BASE:?BASE manquant}" "${TOKEN:?TOKEN manquant}"
BASE=${BASE%/}
# Le jeton passe par un fichier 0600 (curl -H @fichier) : jamais dans les arguments visibles par ps.
umask 077
HF=$(mktemp)
trap 'rm -f "$HF"' EXIT
printf 'Authorization: Bearer %s\n' "$TOKEN" > "$HF"
fail=0

# check <nom> <codes attendus (regex)> <curl args...>
check() {
    local name=$1 want=$2; shift 2
    local got
    got=$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "$@")
    if [[ $got =~ ^($want)$ ]]; then echo "PASS $name ($got)"; else echo "FAIL $name : obtenu $got, attendu $want"; fail=1; fi
}

I=$BASE/embroidery_files/settings/embroidery_index
S=$BASE/embroidery_files/settings
check "manifest avec jeton"            200     -H "@$HF" "$I/manifest.json"
check "sans jeton"                     401     "$I/manifest.json"
check "mauvais jeton"                  401     -H "Authorization: Bearer nope" "$I/manifest.json"
for m in POST PUT DELETE; do
    check "méthode $m"                 405 -X "$m" -H "@$HF" "$I/manifest.json"
done
check "dossier index (pas de listage)" 404     -H "@$HF" "$I/"
check "dossier files (pas de listage)" 404     -H "@$HF" "$BASE/embroidery_files/"
check "dossier files sans / (pas de 301)" 404  -H "@$HF" "$BASE/embroidery_files"
check "dossier thumbs"                 404     -H "@$HF" "$I/thumbs/"
check ".work non servi"                404     -H "@$HF" "$I/.work/x"
check "report_errors.json non servi"   404     -H "@$HF" "$I/report_errors.json"
check "tokens.txt non servi"           404     -H "@$HF" "$S/tokens.txt"
check "journaux non servis"            404     -H "@$HF" "$S/logs/gateway.log"
check "work.sqlite non servi"          404     -H "@$HF" "$I/.work/work.sqlite"
check "ancienne route /embroidery_index" 404   -H "@$HF" "$BASE/embroidery_index/manifest.json"
check "traversée de chemin"            '400|404' --path-as-is -H "@$HF" "$BASE/embroidery_files/../embroidery_files/settings/tokens.txt"
check "File Station / DSM"             404     -H "@$HF" "$BASE/webapi/entry.cgi"

# Dernier test : il déclenche la limite, donc on attend ensuite que le seau se vide.
n429=$(seq 150 | xargs -P 40 -I{} curl -s -I -o /dev/null -w '%{http_code}\n' -H "@$HF" "$I/manifest.json" | grep -c '^429$')
if [ "$n429" -gt 0 ]; then echo "PASS limite de débit ($n429 réponses 429 sur 150)"; else echo "FAIL limite de débit : aucun 429"; fail=1; fi
sleep 3

exit "$fail"
