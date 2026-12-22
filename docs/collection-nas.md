# Collection partagée du NAS

Une collection de motifs stockée sur un NAS Synology devient une source de l'Explorer : recherche, aperçus, ouverture dans l'Atelier. L'application ne fait que **lire** : elle n'écrit jamais sur le NAS. Le déploiement est **sans Docker** : Python 3.12 installé sans root avec `uv` et Planificateur de tâches ; les scripts sont dans `deploy/nas/`.

## Architecture

```
Planificateur de tâches (nuit) ─► run_indexer.sh ─► index_nas_collection.py
        source embroidery_files : lecture seule (permissions DSM de l'utilisateur broderie)
                                         │ écrit (seul dossier inscriptible)
                                         ▼
                      Random/embroidery_files/settings (embroidery_index/, tokens.txt, logs/, indexer.lock)
                                         │ lecture
Planificateur de tâches (démarrage) ─► run_gateway.sh ─► nas_gateway.py : GET/HEAD, jeton Bearer, limite de débit, liste blanche
                                         │
              Tailscale (http://100.64.0.10:8088)  ou  Proxy inversé DSM HTTPS ──► application macOS
```

- Arborescence (base `/volume1/Random`) ; le code et le venv restent à part, dans `/var/services/homes/broderie/broderie` (`app/`, `venv/`) :
  ```
  embroidery_files/                originals, lecture seule
  embroidery_files/settings/
      embroidery_index/            manifest.json, collection_index.sqlite, report_errors.json,
                                   thumbs/<sha256>.png, .work/work.sqlite (reprise après interruption)
      tokens.txt                   condensats des jetons du portail
      logs/                        indexer-AAAAMMJJ.log, gateway.log, test_droits.txt
      indexer.lock/                verrou de run_indexer.sh
  ```
- L'indexeur n'indexe jamais `embroidery_files/settings/`.
- Seuls sont servis : `embroidery_files/**` et, sous `embroidery_files/settings/embroidery_index/`, `manifest.json`, `collection_index.sqlite` et `thumbs/<sha256>.png`. Tout le reste de `settings/` (`tokens.txt`, `logs`, `.work`, `report_errors.json`, `indexer.lock`), l'ancienne route `/embroidery_index/`, `@eaDir`, les dossiers, les fichiers cachés et tout lien symbolique sortant répondent 404.
- Le portail (`scripts/nas_gateway.py`, bibliothèque standard, Python 3.9) n'ouvre rien en écriture. L'application télécharge l'index (SQLite), cherche en local ; vignettes et fichiers sont téléchargés à la demande puis mis en cache.
- Utilisateur DSM dédié `broderie` : lecture seule sur le dossier partagé `Random`, lecture/écriture sur `Random/embroidery_files/settings` uniquement. Le portail tourne sous ce même compte : il ne peut donc rien modifier hors de `settings`.
- Le portail écoute sur `127.0.0.1:8088`. Tailscale tourne en mode userspace sur DSM : tailscaled redirige les connexions reçues sur l'IP Tailscale du NAS vers `127.0.0.1` : le portail n'est atteignable que par Tailscale, ni depuis le réseau local ni depuis Internet (vérifié le 2026-12-20).

## Installation pas à pas (DSM 7.2, sans Docker)

1. **Utilisateur et dossiers.** Panneau de configuration › Utilisateur et groupe : créer `broderie` (sans accès aux applications DSM). Dossier partagé `Random` : lecture seule pour `broderie` ; créer `Random/embroidery_files/settings` (File Station ; lecture seule sur `embroidery_files`, lecture/écriture sur `settings`) avec lecture/écriture pour `broderie` (permission sur le sous-dossier : cocher « Appliquer aux sous-dossiers »). Activer SSH temporairement (Terminal et SNMP) et autoriser `broderie` à s'y connecter (DSM 7 : l'utilisateur doit appartenir au groupe `administrators` pour le SSH ; le retirer ensuite, ou faire les étapes 4 à 6 via l'interface de tâches).
   *OK si* `ssh broderie@nas` fonctionne, `touch /volume1/Random/embroidery_files/settings/t && rm /volume1/Random/embroidery_files/settings/t` réussit et `touch /volume1/Random/embroidery_files/t` est refusé.
2. **Python.** Le Python système de DSM 7.3 est un 3.8 sans pip ni FTS5 : ne pas l'utiliser. Installer le binaire autonome `uv` (sans root, dans `~/.local/bin`) puis `uv python install 3.12` ; `install_dsm.sh` le trouve par `uv python find 3.12` (ou via la variable `PY`).
   *OK si* `~/.local/bin/uv python find 3.12` affiche un chemin.
3. **Code.** Copier le dépôt dans `/var/services/homes/broderie/broderie/app` : `git clone`, ou `rsync -a core scripts deploy/nas broderie@nas:/var/services/homes/broderie/broderie/app/` (en gardant l'arborescence `core/`, `scripts/`, `deploy/nas/`). Activer le service « Accueil utilisateur » (Utilisateur et groupe › Avancé) si `/var/services/homes` est absent (lien vers le volume des dossiers personnels).
   *OK si* `ls .../app/scripts/nas_gateway.py .../app/scripts/index_nas_collection.py` les liste.
4. **Installer.** `bash /var/services/homes/broderie/broderie/app/deploy/nas/install_dsm.sh` (idempotent, sans root). Crée le venv, installe `pyembroidery` et `Pillow`, teste FTS5 et les permissions, puis affiche les deux commandes de tâche.
   *OK si* le script se termine sans `ERREUR` ; noter si FTS5 est disponible.
5. **Essai de l'indexeur.** D'abord un sous-dossier : `cd .../app && ../venv/bin/python scripts/index_nas_collection.py --limit-dir "PES/3D Owl" --thumbs`. Puis le premier passage complet : `bash deploy/nas/run_indexer.sh` (plusieurs heures pour ~100 000 motifs ; un arrêt se reprend en relançant la même commande).
   *OK si* `manifest.json`, `collection_index.sqlite` et `thumbs/` existent, `report_errors.json` liste les fichiers illisibles et le nombre de motifs du manifeste est cohérent avec la collection.
6. **Jetons.** `bash deploy/nas/new_token.sh "Mac de Valentin"` : saisir le jeton dans l'application, ajouter la ligne affichée à `/volume1/Random/embroidery_files/settings/tokens.txt` (modèle : `tokens.example`), puis `chmod 600` sur ce fichier (propriétaire `broderie`, hors du dépôt).
   *OK si* `ls -l tokens.txt` affiche `-rw-------` et `broderie`.
7. **Portail.** Planificateur de tâches › Créer › Tâche déclenchée › Script défini par l'utilisateur › Démarrage, utilisateur `broderie` : `bash /var/services/homes/broderie/broderie/app/deploy/nas/run_gateway.sh` (variables `BIND`, `PORT`, `TRUST_PROXY` en préfixe de commande). L'exécuter une fois à la main. Puis, depuis le NAS : `BASE=http://127.0.0.1:8088 TOKEN=<jeton> bash deploy/nas/test_gateway.sh`.
   *OK si* chaque ligne affiche `PASS` et le code de sortie est 0 (le dernier test sature volontairement la limite : attendre quelques secondes ensuite).
8. **Exposition A : Tailscale seul (recommandé).** Laisser le portail sur `BIND=127.0.0.1` (port 8088) : en mode userspace, Tailscale transmet directement à `127.0.0.1:8088`, sans configuration supplémentaire. Aucun port public. URL de l'application : `http://100.64.0.10:8088`. Le jeton reste exigé.
   *OK si* `test_gateway.sh` avec `BASE=http://100.64.0.10:8088` passe depuis le Mac.
9. **Exposition B : Internet (facultative).** Panneau de configuration › Portail de connexion › Avancé › Proxy inversé : `https://broderie.<votre-ddns>:443` → `http://127.0.0.1:8088`, avec `BIND=127.0.0.1` et `TRUST_PROXY=1` (le portail lit alors la dernière entrée de `X-Forwarded-For`, seulement si le pair est 127.0.0.1). Certificat Let's Encrypt de DSM (Sécurité › Certificat) affecté à cette règle, HSTS activé dans les en-têtes personnalisés du proxy, et le routeur ne redirige que le **443**. Ne jamais exposer 5000/5001, File Station ni les liens QuickConnect.
   *OK si* `BASE=https://broderie.<ddns> TOKEN=<jeton> ./test_gateway.sh` passe depuis un réseau extérieur et `curl -I http://<ip publique>:8088` ne répond pas.
10. **Indexeur nocturne.** Planificateur de tâches › Créer › Tâche planifiée › Script défini par l'utilisateur, utilisateur `broderie`, chaque nuit à 03:00 : `bash /var/services/homes/broderie/broderie/app/deploy/nas/run_indexer.sh`. Un verrou interdit deux exécutions simultanées ; les journaux sont dans `/volume1/Random/embroidery_files/settings/logs/indexer-AAAAMMJJ.log` (14 conservés, jamais servis).
    *OK si* « Exécuter » met à jour la date de `manifest.json` et crée le journal du jour.
11. **Application.** Voir ci-dessous.

## Accès public (Tailscale Funnel)

Funnel publie le portail en HTTPS sur Internet (`https://<machine>.<tailnet>.ts.net`) : n'importe quel utilisateur de l'application peut chercher et obtenir des motifs à l'unité, sans pouvoir aspirer la collection.

- **Public (sans jeton)** : `GET /api/search?q=…` (50 résultats au plus, sans pagination, ≈ 10 recherches/min par IP), vignettes `thumbs/<sha256>.png`, et 20 motifs par IP et par 24 h (`--public-quota` / `PUBLIC_QUOTA`, 0 = désactivé). IPv6 comptée par /64. Quotas quotidiens persistés dans `settings/gateway_quotas.sqlite` (`--quota-db` / `QUOTA_DB`, jamais servi), conservés au redémarrage ; si la base est inutilisable, repli en mémoire (limite toujours appliquée). Limiteur de recherche : en mémoire.
- **Réservé aux jetons** : `manifest.json` et `collection_index.sqlite` (401 sans jeton) ; un jeton valide n'a aucun quota. Le reste de `settings/` reste en 404.
- **Tout couper** : option `--no-public` (comportement d'avant : jeton partout).
- **Activer** (`TRUST_PROXY=1`, valeur par défaut de `run_gateway.sh`, pour que les limites s'appliquent à l'IP réelle du client) : une fois, `sudo tailscale set --operator=<utilisateur>`, puis `tailscale funnel --bg 8088`. Autoriser aussi Funnel pour la machine dans la console d'administration Tailscale (réglage « Funnel » des ACL / de la machine).
- **Désactiver** : `tailscale funnel --https=443 off` (ou retirer Funnel dans la console).

## Dans l'application

Réglages › Recherche › « Collection partagée (NAS) » : saisir l'URL (`http://100.x.y.z:8088` ou `https://broderie.<ddns>`) et le jeton. Le jeton est stocké dans le Trousseau macOS, jamais dans `settings.json` ni dans git. « Synchroniser maintenant » télécharge l'index ; choisir ensuite la source « Collection NAS » dans l'Explorer. « Ouvrir dans l'Atelier » télécharge le fichier ; un enregistrement va toujours dans votre collection personnelle.
*OK si* l'état affiche la date de l'index et le nombre de motifs.

Repli sans serveur web : monter le partage SMB (Finder › Se connecter au serveur) et saisir `/Volumes/Random` ; le volume est alors protégé en écriture par l'application.

## Exploitation

- **Révoquer** : supprimer la ligne de l'appareil dans `tokens.txt`. Le fichier est relu dès que sa date change : le jeton répond 401 aussitôt, sans redémarrage. Un fichier illisible ou absent refuse toutes les requêtes.
- **Renouveler** : `new_token.sh`, ajouter la nouvelle ligne, saisir le jeton dans l'application, puis supprimer l'ancienne ligne.
- **Index périmé** : vérifier la date de `manifest.json`, la tâche planifiée et le journal `settings/logs/indexer-*.log` ; relancer `run_indexer.sh` ; consulter `settings/embroidery_index/report_errors.json` sur le NAS (non servi).
- **Journaux du portail** : `settings/logs/gateway.log` (une ligne par requête : IP, méthode, chemin, code, octets ; jamais le jeton).

## Limites

- L'index entier est retéléchargé à chaque changement (pas de mise à jour partielle, pas de gzip à la volée du SQLite).
- Le cache des fichiers téléchargés n'a pas de plafond.
- Un fichier modifié avec la même taille et la même date n'est pas détecté par l'indexeur.
- Limite de débit : 20 requêtes/s par client (rafale 40, `--rate` / `--burst`) ; au-delà, réponse 429.
- Le vocabulaire visuel (`assets/models/siglip/labels.json`, non versionné) est absent du NAS sauf copie manuelle : les tags tirés du nom de fichier se limitent alors au vocabulaire intégré.

## Dépannage

- **401** : jeton absent, faux ou révoqué ; vérifier que la ligne de `tokens.txt` est le SHA-256 du jeton (`new_token.sh`), que le fichier est lisible par `broderie` (message « fichier de jetons illisible » dans `gateway.log`), et que l'URL n'a pas été redirigée.
- **429** : plus de 20 requêtes/s depuis la même IP. Derrière le proxy inversé, sans `TRUST_PROXY=1` tous les clients partagent l'IP du proxy et la même limite.
- **404 sur un nom accentué** : le fichier n'existe pas sous ce nom exact (Unicode NFC/NFD, fichier caché, dossier `@eaDir`) ou est un lien symbolique sortant du dossier ; vérifier `gateway.log`.
- **FTS5 absent** (message de `install_dsm.sh`) : l'application se rabat sur une recherche LIKE, plus lente mais fonctionnelle ; utiliser le Python 3.12 d'`uv`.
- **Le portail ne répond plus après un redémarrage du NAS** : vérifier que la tâche « Démarrage » est activée ; `run_gateway.sh` relance le processus toutes les 5 s s'il s'arrête.
