// Clé Broderie — firmware LILYGO T-Dongle-S3 qui implémente le contrat HTTP v1 de l'app
// (référence : core/contract.py et emulation_key/handlers.py dans le dépôt).
#pragma once
#include <Arduino.h>

#define FIRMWARE_VERSION "tdongle-1.7.1"
#define FIRMWARE_BCD 0x0171  // même version en BCD (bcdDevice USB) : l'app la lit sans Wi-Fi ; à changer avec FIRMWARE_VERSION
#define API_VERSION 1
#define MAX_UPLOAD 4194304u
#define DEFAULT_HOSTNAME "bernina"
#define REPLUG_MIN_MS 500       // coupure USB minimale vue comme un vrai débranchement (en deçà, liste parfois périmée)
#define QUIET_MS 300            // bus calme : aucune lecture/écriture de la machine depuis ce délai avant de couper
#define QUIET_WAIT_MS 1500      // attente maximale du bus calme ; au-delà, coupure quand même
#define REATTACH_MS 2500        // USB reste détaché après une opération : les envois enchaînés ne coupent le disque qu'une fois
#define SLEEP_AFTER_S 60        // veille anti-chauffe : écran éteint, CPU 80 MHz, Wi-Fi modem-sleep après N s sans activité

// --- Broches (examples/factory_screen/factory_screen.ino du dépôt LilyGO) ---
#define PIN_BOOT 0
#define PIN_LCD_MOSI 3
#define PIN_LCD_SCLK 5
#define PIN_LCD_CS 4
#define PIN_LCD_DC 2
#define PIN_LCD_RST 1
#define PIN_LCD_BL 38  // rétroéclairage actif bas
#define PIN_SD_CLK 12
#define PIN_SD_CMD 16
#define PIN_SD_D0 14
#define PIN_SD_D1 17
#define PIN_SD_D2 21
#define PIN_SD_D3 18


// --- État partagé (affiché à l'écran et dans /status) ---
struct KeyState {
  volatile bool uploading = false;      // mode « uploading » vs « usb_msc »
  volatile int progress = -1;           // % reçu pendant un envoi, -1 sinon
  char current[40] = "";                // nom du fichier en cours
  char lastMsg[40] = "";                // dernier événement (OK / erreur)
  bool apMode = false;                  // point d'accès de configuration actif
  char apSsid[24] = "";
  char apPass[12] = "";
  char hostname[64] = DEFAULT_HOSTNAME;
  volatile bool updating = false;       // mise à jour OTA en cours (pas de veille, écran « MISE A JOUR »)
  volatile bool rebootAt = false;       // redémarrage demandé (/wifi, /reboot)
  volatile uint32_t lastActivity = 0;   // dernière requête HTTP (hors /status) ou appui BOOT (millis)
  volatile bool sleeping = false;       // veille anti-chauffe active (écrit par loop() seulement)
  volatile bool forceSleep = false;     // /sleep : veille immédiate, levée par la prochaine activité
  volatile uint32_t sleepAfterS = SLEEP_AFTER_S;  // délai de veille auto (NVS « sleep_s », réglé par /sleep et /config)
  char lastExp[40] = "";                // dernier .EXP reçu avec succès (écran « PRETE POUR LA MACHINE »), pas via lastMsg
  volatile bool expPending = false;     // lastExp reçu, USB pas encore rattaché
};
extern KeyState g;

// --- storage.cpp : carte SD partagée entre l'USB (machine) et l'ESP32 (Wi-Fi) ---
bool storageBegin();                    // init carte + récupération + USB MSC
bool sdPresent();                       // stockage utilisable (SD, ou mémoire interne si pas de carte au démarrage)
bool storageIsFlash();                  // stockage actif = partition interne de 9 Mo (sinon carte SD)
uint64_t sdTotal();
uint64_t sdFree();                      // valeur en cache, rafraîchie à chaque montage
bool txTryLock();                       // une seule transaction à la fois
void txUnlock();
uint32_t lastUsbIo();                    // millis() du dernier accès MSC de la machine (0 = jamais)
bool usbBusy();                         // la machine a lu/écrit il y a < 1,5 s
bool detachAndMount();                  // USB éjecté + FAT monté côté ESP32
void unmountAndAttach();                // FAT démonté + USB rattaché
void scheduleReattach();                // rattachement différé de REATTACH_MS (sous txTryLock)
void reattachIfDue();                   // à appeler depuis loop()
bool usbIsDetached();                   // USB éjecté (FAT monté côté ESP32)
bool mountShared();                     // FAT monté en lecture, USB laissé en place (/files)
void unmountShared();
const char* fatPath(const char* name, char* out, size_t n);   // "0:/NOM"
int wipeMotifs();                        // supprime les fichiers motif de la racine (sous txTryLock, FAT monté) ; nombre, -1 si erreur
bool findCi(const char* name, char* actual, size_t n, uint32_t* size);  // recherche sans casse
// Fichier Wi-Fi déposé par l'app (BERNINA.CFG, JSON comme POST /wifi) : lu puis supprimé.
#define WIFI_FILE "BERNINA.CFG"
const char* bootWifiFile();             // contenu lu au démarrage, ou nullptr
bool ejectedByHost();                   // le Mac a éjecté le disque (une fois par éjection)
bool takeWifiFile(char* out, size_t n); // hors démarrage : monte, lit, supprime (USB éjecté)

// --- BerninaKey.ino ---
void forgetWifi();                      // oublie le Wi-Fi enregistré (NVS) ; l'appelant redémarre

// --- api.cpp ---
void apiBegin();
bool apiRunning();                      // serveur HTTP démarré (condition de validation OTA)
bool validName(const char* name);
int saveWifiJson(const char* body, const char** msg, bool write = true);  // 0, 400 (JSON) ou 422 (valeurs)

// --- screen.cpp ---
struct ScreenColor { uint8_t r, g, b; char brand[13], ref[11], name[21]; float lengthM; };
struct ScreenInfo { char title[25]; uint8_t n; ScreenColor c[8]; };  // POST /screen/info (RAM seulement)
void screenBegin();
void screenUpdate();                    // à appeler toutes les ~100 ms
void screenTick();                      // animations (logo, barre, coche) : à appeler toutes les ~20 ms, une image / 40 ms
void buttonPoll();                      // à appeler toutes les 20 ms (anti-rebond, pages, Info, oubli du Wi-Fi)
void screenSetInfo(const ScreenInfo& in);
void screenSetOn(bool on);              // POST /screen {"on"}
void screenSetBrightness(int pct);      // luminosité temporaire (-1 = retour à la config)
void screenIdentify(bool on);           // écran + LED clignotent 5 s
int screenLevel();                      // luminosité actuelle en % (0 = éteint)
