# Exploration — T-Dongle-S3 : écran, veille, chauffe, interactions

Date : 2026-12-06. Rapport d'exploration : **aucun code de production modifié**.
Base : firmware du repo `firmware/t-dongle-s3/BerninaKey` (version 1.3.0, compilée, **pas encore sur la clé**, qui est en 1.1.1),
README officiel LILYGO (`docs/en/t-dongle-s3/REAMDE.MD` du dépôt Xinyuan-LilyGO/T-Dongle-S3), sdkconfig du core Arduino 3.3.13.
Les chiffres de courant sont des **ordres de grandeur ESP32-S3 à mesurer** sur la clé (voir § 4, étape 0).

## 1. Diagnostic et faisabilité

| Élément | Valeur | Certitude |
|---|---|---|
| SoC | ESP32-S3, 16 Mo de flash, pas de PSRAM utilisée | sûr (repo) |
| Écran | ST7735, 0,96", 160×80, SPI | sûr (LILYGO) |
| Broches écran | MOSI 3, SCLK 5, CS 4, DC 2, RST 1 | repo (`app.h`), non documenté par LILYGO |
| Rétroéclairage | GPIO 38, **actif bas**, piloté en tout-ou-rien (`digitalWrite`) | repo ; polarité à reconfirmer visuellement |
| LED | APA102 RGB, DI = GPIO 40, CLK = GPIO 39, ordre BGR | sûr (LILYGO) ; **non utilisée** par le firmware |
| Bouton | 1 seul : BOOT, GPIO 0 (maintenu à l'allumage = mode téléchargement) | sûr (LILYGO) |
| Carte TF | SDMMC 4 bits : CLK 12, CMD 16, D0 14, D1 17, D2 21, D3 18 | sûr (LILYGO = repo) |
| Alimentation | USB 5 V (4,8 à 5,5 V), 800 mA max | sûr (LILYGO) |
| Mises à jour à distance | 2 partitions applicatives de 3 Mo + retour arrière automatique activé | sûr (sdkconfig, partitions) |
| Économie d'énergie automatique (`CONFIG_PM_ENABLE`) | **désactivée** dans les bibliothèques précompilées du core Arduino | sûr (sdkconfig) |

Ce que le firmware 1.3.0 fait déjà (dont une partie ajoutée par une autre session aujourd'hui) :
- **Veille automatique** après `sleep_after_s` (60 s par défaut, mémorisé en NVS sous `sleep_s`) sans requête utile, sans accès USB de la machine et sans appui sur le bouton. En veille :
  - rétroéclairage coupé ;
  - CPU à 80 MHz ;
  - `WIFI_PS_MIN_MODEM`.
  `GET /status` ne compte pas comme activité.
- `POST /sleep {"after_s":15..3600}` : veille immédiate, et délai mémorisé ; `POST /wake` : réveil.
- `/status` expose `sleeping`, `sleep_after_s`, `features` et `ota_rollback`.
- Écran redessiné seulement quand son contenu change ; aucun `Serial.print` (pas de logs à couper) ; `loop()` à 200 ms.
- Pas encore fait :
  - mise en veille du contrôleur d'écran (DISPOFF/SLPIN) ;
  - PWM du rétroéclairage (luminosité) ;
  - réglage de la puissance d'émission Wi-Fi ;
  - extinction de la LED APA102 ;
  - écran de veille plutôt que noir.

## 2. Veille, extinction à distance, chauffe

### 2.1 Éteindre l'écran proprement
- **Rétroéclairage** : c'est presque toute la consommation de l'écran (ordre de grandeur 10 à 20 mA à pleine luminosité).
  - Le firmware coupe déjà la broche 38, ce qui est correct : un fond noir avec le rétroéclairage allumé ne servirait à rien.
  - Pour régler la luminosité, utiliser le PWM `ledc` sur GPIO 38 (core 3.x : `ledcAttach(38, 20000, 8)`, puis `ledcWrite(38, 255 - duty)` puisque la broche est active basse).
  - Une fréquence d'au moins 20 kHz évite le scintillement et le sifflement. La source d'horloge APB reste à 80 MHz quand le CPU passe à 80 MHz, donc le PWM ne bouge pas.
- **Contrôleur ST7735** : `tft.enableDisplay(false)` (DISPOFF), puis `tft.enableSleep(true)` (SLPIN) dans Adafruit_ST77xx.
  - Le gain est faible (moins d'1 mA) mais la coupure est propre.
  - Au réveil : SLPOUT (la bibliothèque attend environ 120 ms), DISPON, puis redessin. La mémoire d'image est conservée pendant SLPIN.
- **Pilotage à distance** : rester en **HTTP**, comme le reste du contrat. L'app est déjà un client HTTP, avec la protection Host/Origin et le polling en place.
  - Proposition : `POST /screen {"on":bool,"brightness":0..100,"message":"…","duration_s":N}`.
  - WebSocket et MQTT ajouteraient un broker ou une dépendance sans besoin réel : l'app n'a pas besoin de push, puisque `/status` suffit.

### 2.2 Modes de veille sur ce dongle
| Mode | Joignable en Wi-Fi | Disque USB vu par la machine | Verdict |
|---|---|---|---|
| Modem sleep (`MIN_MODEM`, actuel en veille) | oui, latence +100 à 300 ms (rythme DTIM de la box) | oui | **retenu** |
| Modem sleep `MAX_MODEM` | oui, latence plus forte, risque de rater du mDNS | oui | option « fraîcheur max » |
| Light sleep automatique | en théorie oui | **non** : l'USB OTG s'arrête, la machine perd le disque. En plus il exige `CONFIG_PM_ENABLE` (bibliothèques Arduino à recompiler) | exclu |
| Deep sleep | non (réveil = redémarrage de 1 à 2 s, puis 2 à 5 s de reconnexion Wi-Fi) | **non** : périphérique USB perdu | exclu en usage normal |

**Contrainte USB** : la clé est alimentée en permanence par la B 570 QE.
- L'économie d'énergie en elle-même ne compte pas, seule la **chaleur** compte.
- Le deep sleep n'aurait de sens que pour une clé branchée sur un chargeur seul, sans machine : c'est marginal.
- Il faut donc garder l'extinction de l'écran, la luminosité plafonnée, le modem sleep, la fréquence CPU et la puissance TX.

### 2.3 Leviers de chauffe (ordres de grandeur, à mesurer)
| Levier | Réglage | Gain estimé | Coût |
|---|---|---|---|
| Économie Wi-Fi | `NONE` → `MIN_MODEM` (veille, déjà fait) ; `MIN_MODEM` aussi en activité légère | le plus gros poste : plusieurs dizaines de mA au repos | latence de la 1re requête |
| Rétroéclairage | 100 % → 30 à 40 % allumé, 0 % en veille | environ 2/3 de la consommation de l'écran | lisibilité en plein jour |
| Fréquence CPU | 240 → 80 MHz en veille (fait), 160 MHz en activité | 10 à 20 mA au repos (le CPU dort déjà dans `delay`) | SHA et SD un peu plus lents (le Wi-Fi, ~160 Ko/s, reste le goulot) |
| Puissance d'émission | 19,5 dBm → 15 dBm (`WiFi.setTxPower(WIFI_POWER_15dBm)`), ou automatique selon le RSSI | pics d'émission plus bas pendant les envois | portée ; à baisser seulement si RSSI > −60 dBm |
| LED APA102 | forcée éteinte au démarrage | quelques mA si elle s'allume au démarrage | aucun |
| Polling de l'app | 5 s au premier plan, 30 s sinon, backoff (fait) | radio réveillée moins souvent | aucun |
| Logs | aucun `Serial` (fait) | — | — |

### 2.4 Paramètres configurables proposés (NVS « key », `GET/POST /config`, page Réglages > Clé > Énergie et écran)
| Clé | Plage | Défaut « Équilibré » |
|---|---|---|
| `preset` | `reactive` / `balanced` / `cool` | `balanced` |
| `sleep_after_s` | 15 à 3600 (existe via `/sleep`) | 60 |
| `brightness` | 5 à 100 % | 40 |
| `dim_after_s` / `dim_brightness` | 0 à 600 s / 0 à 50 % | 20 s / 10 % |
| `screen_mode` | `auto` / `always_on` / `off` (s'allume seulement pour un transfert ou le bouton) | `auto` |
| `cpu_active_mhz` / `cpu_sleep_mhz` | 160 ou 240 / 80 ou 160 | 240 / 80 |
| `wifi_ps_active` / `wifi_ps_sleep` | `none` / `min` / `max` | `none` / `min` |
| `tx_power_dbm` | 8,5 / 11 / 13 / 15 / 17 / 19,5 / `auto` | 19,5 |
| `led_mode` | `off` / `status` | `status` |

Préréglages :
- « Réactif » : 60 % de luminosité, veille à 5 min, 240 MHz, Wi-Fi sans économie.
- « Équilibré » : les valeurs du tableau.
- « Fraîcheur max » : 25 % de luminosité, veille à 20 s, 160/80 MHz, Wi-Fi `min`/`max`, 15 dBm.

## 3. Use cases écran et interactions (valeur pratique / complexité)

### Statut et sécurité
1. **« Ne pas retirer » pendant une écriture ou la réattache USB** (état `REATTACH_MS` déjà connu) : valeur ★★★, complexité faible.
2. **« Prête pour la machine »** après un envoi : grand ✓, nom du motif, « Insérez dans la B 570 QE », pendant 30 s. Valeur ★★★, complexité faible (données dans `hUpload`).
3. **« La machine lit la carte »** pendant une activité MSC (`lastIo`) : explique les refus `usb_busy`. Valeur ★★, complexité faible.
4. Réseau : barres RSSI et conseil « rapprochez la box », IP, `bernina.local`. Valeur ★★, faible (presque tout existe).
5. Alertes : SD absente ou pleine, erreur de somme de contrôle, Wi-Fi perdu (bandeau rouge, existe en partie). ★★, faible.

### Aide à l'atelier
6. **Couleurs du dernier motif** : jusqu'à 8 pastilles avec nom ou référence du fil et longueur (« Madeira 1147 · 3,2 m »).
   - Valeur ★★★, complexité moyenne.
   - L'app envoie un petit JSON après l'envoi (`POST /screen/info {title, colors:[{rgb,name,ref,length_m}]}`). Elle a déjà `thread_usage`, les bobines et les palettes.
   - C'est plus simple que de relire le `.INF` en C sur une carte réservée à l'USB.
7. **Aperçu du dernier motif** en 80×80 RGB565 (12,8 Ko en RAM).
   - Valeur ★★, complexité moyenne.
   - L'app a déjà le rendu des aperçus. Relire le `.BMP` sur la SD est déconseillé, car la carte appartient à la machine.
8. Nom du dernier motif et heure d'envoi sur l'écran d'accueil : ★★, faible.
9. Message ponctuel envoyé par l'app (« Motif prêt : Rose », « Prévoir canette blanche ») : ★, faible.

### Interactions
10. **Bouton, appui court** : réveille l'écran, puis fait défiler les pages Statut › Dernier motif › Couleurs › Réseau. Valeur ★★★, faible.
11. **Bouton, appui long de 2 s** : affiche l'IP et un QR code (URL ou point d'accès de configuration). ★★, faible à moyenne (bibliothèque `qrcode`, version 3 sur 58 px).
12. **Oubli du Wi-Fi sécurisé** : aujourd'hui, 5 s d'appui oublient le Wi-Fi sans prévenir.
    - Proposition : compte à rebours à l'écran « Maintenir 10 s pour oublier le Wi-Fi ».
    - Valeur ★★★ (évite une fausse manœuvre), complexité faible.
13. Double appui : écran toujours éteint ou mode auto. ★, faible.
14. Depuis l'app : allumer ou éteindre l'écran, luminosité, préréglage énergie, et **« Identifier la clé »** (l'écran et la LED clignotent 5 s). ★★, faible une fois `/config` et `/screen` en place.
15. LED : verte quand la clé est prête, bleue qui clignote pendant un transfert, rouge en cas d'erreur, éteinte en veille ; luminosité APA102 globale 1/31. ★★, faible : c'est le signal visible quand l'écran est éteint.

## 4. Plan d'implémentation recommandé (petites étapes, sur une branche `explore/tdongle-ecran-veille`)

0. **Mesurer d'abord.**
   - Flasher la 1.3.0 par USB (une seule fois ; les suivantes passeront par la mise à jour Wi-Fi).
   - Brancher la clé via un **wattmètre USB** sur un chargeur, pour ne pas mesurer dans la machine.
   - Relever les mA dans quatre états : actif au repos, veille, envoi, écran allumé.
   - Relever la température du boîtier après 30 min (thermomètre IR ou toucher).
   - Ces chiffres de référence permettront de garder seulement les leviers utiles.
1. **Firmware, écran et LED**
   - PWM du rétroéclairage avec luminosité plafonnée.
   - DISPOFF et SLPIN en veille, réveil propre.
   - LED forcée éteinte au démarrage.
2. **Firmware, `GET/POST /config`** : paramètres du § 2.4 en NVS, préréglages, validation des plages. `/status` expose `config`, et `/sleep` reste compatible.
3. **App** : contrat, client et simulateur, puis Réglages > Clé > « Énergie et écran » (préréglage segmenté et réglages avancés). Ajout de « Identifier la clé » et « Écran allumé/éteint » dans le menu du bloc Machine.
4. **Firmware, bouton** : appui court pour les pages, appui de 2 s pour l'IP et le QR code, 10 s avec compte à rebours pour l'oubli du Wi-Fi.
5. **Firmware, écrans « Ne pas retirer », « Prête pour la machine » et « La machine lit la carte ».**
6. **App vers clé** : `POST /screen/info` après un envoi réussi, et page Couleurs sur la clé.
7. Optionnels :
   - aperçu RGB565 ;
   - puissance TX automatique selon le RSSI (après les mesures de l'étape 0) ;
   - LED d'état.

Chaque étape : compilation sans warning, simulateur et tests de l'app alignés sur le contrat, puis essai sur la clé et la B 570 QE.

## Risques et inconnues
- **Polarité et pilotage PWM de GPIO 38** : non documentés par LILYGO. Le 38 actif bas vient du repo et doit être confirmé sur la clé (essai à 10/50/100 %).
- **Modem sleep et mDNS** : `bernina.local` peut répondre plus lentement. L'app retrouve déjà la clé par IP si besoin.
- **Bascule CPU 80 ↔ 240 MHz pendant une activité SDMMC ou USB** : à valider sur le matériel (déjà signalé pour la 1.3.0).
- **Travail concurrent** : une autre session modifie `api.cpp` et `BerninaKey.ino` (ajout de `/sleep`, `/wake`, `/format`, `/reset`). Il faut s'aligner avant l'étape 2 pour éviter deux mécanismes de réglage.
