# Firmware T-Dongle-S3 (clé Wi-Fi BERNINA)

Implémente le contrat HTTP v1 (`core/contract.py`) sur une clé LILYGO T-Dongle-S3.

## Matériel

ESP32-S3, 16 Mo de flash, pas de PSRAM, écran ST7735 160×80, carte microSD dans le connecteur USB-A.

## Carte SD

FAT32 en table MBR, 4 à 16 Go. Formatage (**destructif** : vérifiez trois fois le numéro N) :

```bash
diskutil list external
diskutil eraseDisk FAT32 BERNINA MBRFormat /dev/diskN
```

## Outils

```bash
brew install arduino-cli esptool
arduino-cli config add board_manager.additional_urls https://espressif.github.io/arduino-esp32/package_esp32_index.json
arduino-cli core update-index
arduino-cli core install esp32:esp32@3.3.13
```

`arduino-cli compile --profile` installe seul la plateforme et les bibliothèques figées dans `sketch.yaml`.

## Procédure (`scripts/key_tool.sh`)

1. `scripts/key_tool.sh port` : trouve le port `/dev/cu.usbmodem*` (variable `PORT` pour forcer).
2. `scripts/key_tool.sh info` : identifie la puce et la flash.
3. `scripts/key_tool.sh backup` : sauvegarde du firmware d'origine dans `firmware/backups/` (affiche le SHA-256).
4. `scripts/key_tool.sh build` : compile et exporte les binaires.
5. `scripts/key_tool.sh erase` (premier flash seulement : vide la NVS du firmware d'usine), puis
   `scripts/key_tool.sh flash` : écrit le firmware (confirmation `oui` demandée à chaque fois).

Mode téléchargement : une fois notre firmware installé, le port série disparaît (l'USB sert de disque).
Pour reflasher, maintenez **BOOT** enfoncé en branchant la clé.

## Préparer la clé depuis l'app (recommandé)

Assistant « Configurer une nouvelle clé » : bloc Bibliothèque (« Configurer ma clé Bernina », tant
qu'aucune clé n'est reliée), bloc Machine (bouton et menu) ou Réglages > Machine & clé.

1. **Logiciel** : clé branchée en maintenant BOOT → l'assistant repère le port seul et identifie la puce
   (lecture seule : puce, MAC, mémoire) → « Installer » après confirmation. L'app recompile si les sources ont changé, puis écrit bootloader,
   partitions et application (`flash_args`) : la NVS n'est pas touchée, le Wi-Fi enregistré est conservé.
2. **Wi-Fi** : clé branchée normalement (disque). L'app écrit `BERNINA.CFG` (même JSON que `POST /wifi`) à
   la racine de la carte, puis l'éjecte. À l'éjection (ou au prochain démarrage) la clé lit le fichier,
   l'enregistre en NVS, **le supprime**, puis redémarre. Écran : « Wi-Fi enregistre » ou
   « BERNINA.CFG invalide ». L'app crée aussi `.metadata_never_index` (Spotlight ne lit plus la carte).
3. **Liaison** : l'app cherche `<nom>.local` puis le réseau local pendant 90 s et enregistre l'adresse.

## Configuration Wi-Fi par le point d'accès (secours)

Sans Wi-Fi enregistré, la clé crée le réseau `Bernina-XXXX` (mot de passe affiché à l'écran, IP 192.168.4.1).
Rejoignez-le depuis le Mac, puis dans l'app : Paramètres > Lien, adresse `192.168.4.1` (ou découverte
automatique) ; la page Wi-Fi envoie SSID et mot de passe. La clé redémarre, rejoint le réseau 2,4 GHz de la
maison et devient joignable sur `http://bernina.local`. Un appui de 2 s sur BOOT ouvre l'écran Info avec le QR de connexion au point d'accès ; un appui de 10 s (compte à rebours à l'écran dès 4 s) oublie le Wi-Fi (voir « Bouton »).

## Mémoire interne (secours sans carte)

Sans carte SD **au démarrage**, la clé expose la partition interne `ffat` (schéma `app3M_fat9M_16MB`, 9,9 Mo) comme
disque USB, avec le même cycle d'envoi que la SD. Le choix se fait au démarrage seulement : insérer une carte
demande de **rebrancher la clé** (la carte est de toute façon dans le connecteur USB).

- accès par le wear-levelling du cœur (`wl_read` / `wl_write`) ; ses secteurs de 4 Ko sont présentés en 512 o à la
  machine par lecture-modification-écriture (un secteur inchangé n'est pas réécrit) ;
- formatage automatique au démarrage, avant l'USB, si le volume n'est pas montable : table MBR, une partition
  FAT16 (clusters de 1 Ko, ~10 000 clusters, données alignées sur 4 Ko), donc jamais de FAT12. **Un volume corrompu
  (coupure en pleine écriture) est donc reformaté et son contenu perdu** : les motifs restent dans l'application ;
- `GET /status` : `"storage":"sd"|"flash"` (`"none"` si aucun stockage), `sd.total` / `sd.free` décrivent le stockage actif ;
- écran : `Libre 9 Mo Flash` ou `Libre 14.2 Go SD` ; `PAS DE SD` seulement si ni la carte ni la mémoire interne ne marchent ;
- `/format` vide les motifs du stockage actif ; un envoi plus gros que la place libre répond 507 `insufficient_storage`
  (`Memoire pleine` à l'écran). Le `.tmp` coexiste avec l'ancien fichier jusqu'au renommage : remplacer un fichier
  demande autant de place libre que sa nouvelle taille.

## Alternance USB / Wi-Fi

Par défaut la carte est exposée comme disque USB et l'ESP ne touche jamais à la FAT. À chaque envoi :

- refus `usb_busy` si l'hôte a accédé à la carte il y a moins de 1,5 s ;
- éjection du média et déconnexion USB, montage de la FAT ;
- écriture d'un `.tmp` avec SHA-256 en flux, vérification, renommage atomique avec `.bak` ;
- démontage, reconnexion USB.

Au démarrage, les `.tmp-*` sont nettoyés et les `.bak-*` restaurés. Une carte changée n'est vue qu'après
avoir rebranché la clé.

Branchée sur un Mac, chaque envoi déclenche l'alerte macOS « disque non éjecté correctement » : c'est la
déconnexion USB volontaire, sans risque pour la carte. Tant que le Mac lit le disque (Spotlight à la
première connexion), la clé répond `usb_busy` et l'app réessaie.

## Énergie et écran

Réglages mémorisés en NVS (espace `key`), lus et écrits par `GET/POST /config`, appliqués tout de suite
(`config.cpp`). Valeurs par défaut = préréglage **Équilibré**.

| Champ | Valeurs | Réactif | Équilibré | Fraîcheur max |
|---|---|---|---|---|
| `sleep_after_s` | 15..3600 (même clé NVS `sleep_s` que `/sleep`) | 300 | 60 | 20 |
| `brightness` (%) | 5..100 | 60 | 40 | 25 |
| `dim_after_s` | 0..600 (0 = pas d'atténuation) | 0 | 20 | 10 |
| `dim_brightness` (%) | 0..50 | 10 | 10 | 5 |
| `screen_mode` | `auto`, `always_on`, `off` | auto | auto | auto |
| `cpu_active_mhz` / `cpu_sleep_mhz` | 160 ou 240 / 80 ou 160 | 240/80 | 240/80 | 160/80 |
| `wifi_ps_active` / `wifi_ps_sleep` | `none`, `min`, `max` | none/min | none/min | min/max |
| `tx_power_dbm` | 8.5, 11, 13, 15, 17, 19.5 (valeur exacte) | 19.5 | 19.5 | 15 |
| `led_mode` | `off`, `status` | status | status | off |

`preset` (`reactive`, `balanced`, `cool`, `custom`) est appliqué d'abord, puis les champs explicites ; il vaut
`custom` dès qu'une valeur diffère du préréglage (y compris après un `POST /sleep`).

- **Veille** après `sleep_after_s` sans activité (toute requête HTTP **sauf `/status`, `/sleep` et `/screen*`**, accès USB de
  la machine, appui sur BOOT). Pas de veille pendant un envoi, USB détaché, SD absente ou point d'accès de configuration.
  En veille : CPU `cpu_sleep_mhz`, Wi-Fi `wifi_ps_sleep`, écran et LED éteints ; en activité : `cpu_active_mhz` /
  `wifi_ps_active`. Le changement se fait dans `loop()` (pas dans la tâche HTTP) et jamais pendant un envoi ou une mise à jour.
- **Écran** : rétroéclairage en PWM (20 kHz, GPIO 38 actif bas) à `brightness`, ramené à `dim_brightness` après
  `dim_after_s` d'inactivité, 0 en veille (`auto`) ou en mode `off` (sauf transfert et appui bouton). Écran éteint :
  DISPOFF + SLPIN du contrôleur ; réveil SLPOUT, DISPON, redessin. `always_on` ignore la veille (atténuation seule).
- **Puissance TX** appliquée après chaque connexion Wi-Fi et à chaque changement de config.
- **LED APA102** (luminosité globale 1/31) : éteinte au démarrage ; `status` : vert = prête, bleu = transfert, rouge = SD
  absente, éteinte en veille ; `off` : toujours éteinte.
- **Non fait** : light sleep et deep sleep (l'USB OTG s'arrêterait, la machine perdrait le disque), puissance TX
  automatique selon le RSSI.

## Bouton

Un seul bouton, BOOT (GPIO 0), lu toutes les 20 ms avec anti-rebond de 30 ms.

- **Appui court** (< 1 s) : réveille l'écran s'il est éteint (10 s même en mode `off` ou en veille), sinon page suivante.
- **Maintien de 2 s, relâché avant 4 s** : ouvre l'écran **Info** pendant 15 s (affiché dès les 2 s, il reste après le
  relâchement ; un appui court le ferme).
- **Maintien au-delà de 4 s** : écran « OUBLI DU WI-FI » avec compte à rebours (« Relachez pour annuler », 6 s … 1 s).
  À 10 s, le Wi-Fi est oublié ; la clé redémarre **au relâchement** du bouton (maintenu au redémarrage, BOOT entrerait
  en mode téléchargement). Relâché entre 4 et 10 s : annulé, retour à la page (Info non ouvert). Info et oubli sont
  désactivés pendant un envoi ou une mise à jour.

## Écrans

Texte sans accents (police CP437). Priorité, de haut en bas :

1. `OUBLI DU WI-FI` (maintien du bouton ≥ 4 s), `INFO` (maintien 2 s, 15 s), `CETTE CLE` (identification, `POST /screen {"identify":true}`, 5 s).
2. `MISE A JOUR` (magenta), `PAS DE SD` (rouge : ni carte ni mémoire interne utilisable).
3. `NE PAS RETIRER` (rouge) tant qu'un envoi est en cours ou que l'USB est détaché (réattache 2,5 s après l'opération). Le détachement est un vrai débranchement électrique vu par la machine (VBUS coupé par la matrice GPIO, 500 ms au moins, après 300 ms sans lecture de la machine), pour qu'elle relise la liste des fichiers au retour (1.7.1, à valider sur la B 570 QE).
4. `PRETE POUR LA MACHINE` (vert) + nom du dernier `.EXP` reçu avec succès, 30 s après la réattache.
5. Pages, changées par appui court :
   - **Statut** : `USB PRET` (ou `CONFIG WIFI` en mode point d'accès), réseau et barres, IP, `.local`, dernier événement ou place libre + stockage (`SD` / `Flash`) ;
   - **Dernier motif** (si `POST /screen/info` reçu) : titre + 3 couleurs (pastille, `marque réf · 3,2 m` tronqué), puis
     `Couleurs 2/N`, `3/N`… par groupes de 3 couleurs ;
   - **Réseau** : SSID, IP, `bernina.local`, RSSI en dBm.

`INFO` : IP, `bernina.local`, version du logiciel, place libre. En mode point d'accès, le QR de connexion Wi-Fi
(`WIFI:T:WPA;S:<ssid>;P:<mdp>;;`, caractères spéciaux échappés) remplace cette liste à gauche ; la page `CONFIG` du
mode point d'accès affiche le même QR. Pas de QR d'URL en mode réseau : la clé ne sert aucune page à `GET /` (API JSON).
QR par `esp_qrcode` du cœur esp32 (`qrcode.h`, version ≤ 3, correction d'erreur basse, modules de 2 px).

### Animations et identité

Dégradé de la marque `#FF8A3D → #FF4F8B → #A259FF → #4F7BFF` (RGB565 `0xFC47 0xFA71 0xA2DF 0x4BDF` pour les 4 étapes),
interpolé en RGB888. Tout est piloté par `millis()` dans `loop()` (`screenTick()`, une image toutes les 40 ms, 25 images/s),
sans `delay` bloquant ; l'init USB MSC reste la première étape du démarrage.
- **Démarrage** (~1,2 s, même sans SD) : logo (deux lames + aiguille) dessiné en primitives GFX, balayage gauche -> droite
  sur 0,8 s avec le dégradé diagonal du logo, puis la vue normale.
- **Barre d'envoi et de mise à jour** : remplissage dégradé + reflet qui glisse (~120 px/s) ; seule la zone de la barre
  est redessinée à chaque image, le pourcentage (taille 2) seulement quand il change.
- **Prête pour la machine** : coche tracée trait par trait en 400 ms à l'apparition de l'écran (verte, couleur sémantique).
- **LED** : bleu clignotant (2 Hz) pendant un transfert ; les autres états sont inchangés.
- Bandeaux de titre en dégradé de la marque (statut, pages, réseau, Info, mise à jour) ; rouge (erreur, oubli, ne pas
  retirer) et vert (prête) restent sémantiques.
- **Pastille logo** : page Statut `USB PRET` (hors QR de configuration), tuile noire de 20×18 px à droite du bandeau avec
  le logo réduit (~17×16 px, moyenne de blocs 4×4 du masque du démarrage, dégradé de la marque). Dessinée avec la vue,
  une seule fois ; le titre (96 px) ne la touche pas.
- **Économiseur** : logo du démarrage centré dont la luminosité « respire » (35 à 100 %, cycle de 2,6 s, 12,5 images/s
  au plus, une image n'est envoyée que si le palier de luminosité change). Il démarre à la **moitié de `dim_after_s`**
  d'inactivité (20 s -> 10 s, donc toujours avant l'atténuation) ; sans atténuation (`dim_after_s = 0`), après **60 s**,
  jusqu'à la veille de l'écran s'il y en a une. Inactivité = ni requête HTTP (hors `/status`), ni bouton, ni accès USB
  de la machine, ni changement de l'affichage (réseau, signal, dernier événement). Seules les pages normales sont
  concernées : pas pendant un transfert, une mise à jour, `PRETE POUR LA MACHINE`, l'écran Info, l'identification
  ni le QR de configuration. Un événement ramène aussitôt la vue normale ; l'atténuation ou l'extinction l'arrête.
- Écran éteint, atténué ou en veille : plus aucune animation.

Calibrage : si le texte est à l'envers par rapport au connecteur, passer `tft.setRotation(3)` à `1` dans
`BerninaKey/screen.cpp` ; si l'image est décalée ou les couleurs fausses, essayer `INITR_MINI160x80`.

## Mise à jour par le Wi-Fi (OTA)

Disponible à partir de `tdongle-1.3.0`. **La 1re installation de 1.3.0 se fait encore par USB (BOOT)** : 1.1.1 n'a pas
l'OTA. La clé peut rester branchée dans la brodeuse : la SD et l'USB ne sont pas touchés, la machine voit la carte
jusqu'au redémarrage.

`POST /ota?sha256=<64 hex minuscules>`, corps = image applicative brute `BerninaKey.ino.bin` (pas le `merged`),
`Content-Length` obligatoire. Écrite en flux dans la partition OTA inactive (2 x 3 Mo), SHA-256 calculé au fil de l'eau.

- 200 `{"accepted":true,"reboot":true}` puis redémarrage ~1,5 s après la réponse.
- 411 `length_required`, 400 `bad_request` (sha256 absent ou mal formé), 413 `payload_too_large` (0 octet ou plus
  grand que la partition), 409 `operation_in_progress`, 403 (Origin/Host), 408 `request_timeout`,
  422 `checksum_mismatch` (SHA différent), 422 `invalid_image` (image refusée par l'ESP-IDF).
- Pendant la mise à jour : écran « MISE A JOUR » + pourcentage, pas de veille, autres écritures refusées (409).
- `GET /status` : `"features"` contient `"ota"` ; `"ota_rollback":true` si une mise à jour précédente a été annulée.

**Retour arrière automatique** : la nouvelle image démarre « à valider ». Elle se valide seule quand le serveur HTTP
tourne, que le Wi-Fi est connecté (ou le point d'accès actif) et que 10 s se sont écoulées. Sinon, 90 s après le
démarrage la clé redémarre et le bootloader revient à l'ancienne image.

Test manuel (depuis `firmware/t-dongle-s3/BerninaKey`) :

```
curl -X POST --data-binary @build/esp32.esp32.esp32s3/BerninaKey.ino.bin -H "Content-Type: application/octet-stream" \
  "http://bernina.local/ota?sha256=$(shasum -a 256 build/esp32.esp32.esp32s3/BerninaKey.ino.bin | cut -c1-64)"
```

## API HTTP (compléments)

- `POST /rename?from=OLD&to=NEW[&overwrite=1]` : renomme un fichier de la carte (noms validés comme l'envoi,
  recherche de `from` sans casse). 200 `{"name","size","sha256"}` ; 404 `not_found`, 422 `invalid_name`,
  409 `exists` (cible présente sans `overwrite=1`), 409 `usb_busy` / `operation_in_progress`. Un changement de
  casse seul est accepté ; `to` identique à `from` renvoie 200 sans rien modifier. Même cycle USB que `DELETE /file`.
- `GET /file?name=X` : contenu brut (`application/octet-stream`, 4 Mo max) pour l'aperçu des fichiers hors catalogue.
  404 `not_found`, 422 `invalid_name`, 413 `payload_too_large`, 409 `operation_in_progress`. Lecture seule en montage
  partagé comme `/files` : l'USB reste attaché, pas de garde `usb_busy`. Les firmwares sans cette route répondent 405.
- `POST /reboot` : 202 `{"accepted":true,"reboot":true}`, redémarrage ~1,5 s après la réponse ;
  409 `operation_in_progress` si un envoi est en cours.
- `GET /status` : champ facultatif `"features":["rename","reboot","sleep","download"]` (absent des anciens firmwares) ; `"features"` contient aussi `"config"` et `"screen"`,
  et `"screen_on"` indique l'écran allumé.
- Corps JSON de `/config`, `/screen`, `/screen/info` : `Content-Type` JSON (sinon 415), `Content-Length` (sinon 411),
  1536 octets maximum (413) ; JSON illisible, type faux ou clé inconnue : 400 `bad_request` ; valeur hors plage : 422
  `invalid_config`.
- `GET /config` : 200 `{"config":{preset, sleep_after_s, brightness, dim_after_s, dim_brightness, screen_mode,
  cpu_active_mhz, cpu_sleep_mhz, wifi_ps_active, wifi_ps_sleep, tx_power_dbm, led_mode}}`.
  `POST /config` : corps partiel, écrit en NVS, applique, renvoie la config complète. `tx_power_dbm` hors liste : 422.
- `POST /screen` : au moins une clé parmi `on` (bool), `brightness` (0..100 entier, temporaire : jusqu'au prochain
  `POST /config` ou redémarrage), `identify` (true : plein éclat qui clignote + LED blanche 5 s). 200
  `{"on":bool,"brightness":n}`. `on:false` éteint jusqu'à `on:true`, un appui bouton ou un transfert ; `on:true` allume
  10 s même en veille ou en mode `off`. Ni `/screen` ni `/screen/info` ne comptent comme activité de veille.
- `POST /screen/info` : `{"title"(≤24), "colors":[≤8 × {"rgb":"#RRGGBB","brand"(≤12),"ref"(≤10),"name"(≤20),"length_m"(0..9999)}]}`.
  Texte non ASCII remplacé par `?`. Stocké en RAM (perdu au redémarrage), aucun accès SD. 200
  `{"accepted":true,"colors":n}`.

## Diagnostic

```bash
curl -s http://bernina.local/status | jq
python -m scripts.key_check http://bernina.local --write
```

## Checklist de validation

- [ ] écran lisible
- [ ] configuration AP puis station
- [ ] `/status` correct
- [ ] disque BERNINA visible sur le Mac
- [ ] `key_check` tout vert
- [ ] envoi réel depuis l'app (EXP + INF + BMP)
- [ ] 3 fichiers envoyés : une seule disparition du disque côté Mac
- [ ] écran éteint après 60 s, app ouverte comprise (`/status` seul ne réveille pas) ; rallumé par requête/BOOT
- [ ] veille : `/status` donne `sleeping:true`, un envoi réveille (CPU 240) et le disque reste vu par la machine
- [ ] `POST /rename` (renommage, casse seule, écrasement) et `POST /reboot` depuis l'app
- [ ] clé moins chaude après quelques minutes d'inactivité
- [ ] rétroéclairage : polarité et PWM à 10/50/100 % (`POST /screen {"brightness":n}`), pas de scintillement ni de sifflement
- [ ] écran éteint : réveil propre (pas d'image figée ni de blanc) par bouton, `on:true`, envoi
- [ ] `identify` : écran et LED blanche clignotent 5 s, aussi clé en veille
- [ ] LED : éteinte au démarrage, vert prête, bleu pendant un envoi, éteinte en veille
- [ ] `/config` : préréglages, `custom` après un champ modifié, rechargement correct après redémarrage
- [ ] CPU 160/240 et Wi-Fi `min`/`max` : envoi complet sans coupure du disque USB côté machine
- [ ] `NE PAS RETIRER` pendant l'envoi et la réattache, puis `PRETE POUR LA MACHINE` 30 s avec le nom du `.EXP`
- [ ] bouton : appui court (réveil, pages Statut / Dernier motif / Couleurs / Réseau), maintien 2 s relâché avant 4 s (Info 15 s), maintien 4 s puis annulation, maintien 10 s (Wi-Fi oublié, redémarrage au relâchement)
- [ ] logo de démarrage : fluide, ~1,2 s, aussi sans SD ; barre d'envoi / OTA sans scintillement ; coche de `PRETE POUR LA MACHINE` ; LED bleue clignotante
- [ ] pastille logo du bandeau `USB PRET` : nette, titre non gêné, absente sur `CONFIG` (point d'accès)
- [ ] économiseur : démarre à `dim_after_s / 2` (10 s par défaut), respiration douce sans scintillement ; sort aussitôt au bouton, à un envoi, à une lecture de la machine ; s'arrête à l'atténuation ; `dim_after_s = 0` : 60 s
- [ ] QR Wi-Fi (page `CONFIG` et Info en mode point d'accès) lu par l'appareil photo d'un téléphone (contraste, taille 2 px)
- [ ] `POST /screen/info` : pastilles, longueurs, troncature à la largeur, accents remplacés par `?`
- [ ] température du boîtier selon le préréglage (Réactif / Équilibré / Fraîcheur max)
- [ ] mémoire interne (sans carte) : disque BERNINA vu par le Mac, `/status` `"storage":"flash"`, écran `Libre … Flash`, envoi complet puis relecture
- [ ] mémoire interne : type de FAT réellement produit (`diskutil info` / `fsck_msdos -n` : FAT16, MBR, partition type 0x04), 1er démarrage formaté sans intervention
- [ ] mémoire interne : coupure de l'USB pendant un envoi, puis au démarrage suivant volume sain ou reformaté, jamais de blocage
- [ ] mémoire interne : envoi > place libre refusé (507), `/format` OK ; carte insérée puis clé rebranchée : retour sur `SD`
- [ ] reconnaissance par la B 570 QE : en attente (machine non disponible) ; à refaire avec la mémoire interne (FAT16 reconnue ?)

## Limites

- Mémoire interne : ~9,6 Mo utiles, 4 Mo par fichier ; une coupure pendant une écriture peut perdre un secteur de 4 Ko
  (FAT ou dossier), d'où le reformatage au démarrage suivant. Pas de changement de support à chaud.
- Pas de jeton : toute personne du réseau local peut envoyer ou supprimer des fichiers.
- 2,4 GHz uniquement.
- Le mot de passe Wi-Fi transite en clair (HTTP) pendant la configuration.

## Restaurer le firmware d'usine

```bash
scripts/key_tool.sh restore firmware/backups/tdongle-usine-2026-12-05.bin
```
