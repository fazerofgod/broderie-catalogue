// Stockage partagé (carte microSD, ou à défaut partition interne « ffat » de 9 Mo) entre deux maîtres qui ne
// doivent jamais écrire en même temps :
//  - la machine (ou le Mac) via USB Mass Storage, en accès secteurs bruts ;
//  - l'ESP32 via FatFs, uniquement pendant une transaction, USB éjecté.
// La carte reste initialisée en permanence ; seul le montage FatFs est créé puis détruit,
// ce qui force la relecture de la FAT (aucun cache périmé après une écriture de la machine).
#include "app.h"
#include "USB.h"
#include "USBMSC.h"
#include "tusb.h"
#include "driver/sdmmc_host.h"
#include "sdmmc_cmd.h"
#include "esp_partition.h"
#include "wear_levelling.h"
#include "ff.h"
#include "diskio_impl.h"
#include "freertos/semphr.h"
#include "esp_rom_gpio.h"
#include "soc/gpio_pins.h"
#include "soc/gpio_sig_map.h"

static sdmmc_card_t card;
static bool present = false;  // stockage utilisable (SD ou interne)
static bool flash = false;    // stockage actif = partition interne (choisi au démarrage seulement)
static wl_handle_t wl = WL_INVALID_HANDLE;
static uint8_t* wlBlk = nullptr;  // un secteur WL (4 Ko) pour la lecture-modification-écriture
static uint32_t sectors = 0;      // capacité en secteurs de 512 o, SD ou interne
static SemaphoreHandle_t ioMux;  // un seul accès secteurs à la fois (USB + FatFs)
static SemaphoreHandle_t txMux;  // une seule transaction HTTP à la fois
static volatile uint32_t lastIo = 0;
static USBMSC msc;
static FATFS fs;
static BYTE pdrv = 0xFF;
static char drv[4] = "0:";
static uint64_t totalB = 0, freeB = 0;
static volatile bool usbDetached = false;
static volatile bool reattachPending = false;
static volatile uint32_t reattachAt = 0;
static uint32_t detachedAt = 0;
static bool mounted = false;  // évite un double f_mount quand la FAT détachée est déjà montée
static volatile bool ejected = false;
static char bootWifi[600];
static bool hasBootWifi = false;

// Le wear-levelling du core expose des secteurs de 4 Ko (CONFIG_WL_SECTOR_SIZE) à effacer avant écriture ; la
// machine et FatFs travaillent en 512 o : lecture-modification-écriture, sans effacer un secteur inchangé.
// shortcut: coupure entre l'effacement et l'écriture = secteur 4 Ko perdu (FAT ou dossier), sans cache d'écriture ;
// au prochain démarrage un volume illisible est reformaté (voir formatFlash).
static esp_err_t flashWrite(const uint8_t* b, uint32_t s, uint32_t c) {
  while (c) {
    uint32_t first = s & ~7u, off = s - first, n = c < 8 - off ? c : 8 - off;
    size_t a = (size_t)first * 512;
    esp_err_t e = wl_read(wl, a, wlBlk, 4096);
    if (e != ESP_OK) return e;
    if (memcmp(wlBlk + off * 512, b, n * 512)) {
      memcpy(wlBlk + off * 512, b, n * 512);
      if ((e = wl_erase_range(wl, a, 4096)) != ESP_OK || (e = wl_write(wl, a, wlBlk, 4096)) != ESP_OK) return e;
    }
    s += n, c -= n, b += n * 512;
  }
  return ESP_OK;
}

static esp_err_t rd(void* buf, uint32_t sector, uint32_t count) {
  xSemaphoreTake(ioMux, portMAX_DELAY);
  esp_err_t e = flash ? wl_read(wl, (size_t)sector * 512, buf, (size_t)count * 512) : sdmmc_read_sectors(&card, buf, sector, count);
  xSemaphoreGive(ioMux);
  return e;
}

static esp_err_t wr(const void* buf, uint32_t sector, uint32_t count) {
  xSemaphoreTake(ioMux, portMAX_DELAY);
  esp_err_t e = flash ? flashWrite((const uint8_t*)buf, sector, count) : sdmmc_write_sectors(&card, buf, sector, count);
  xSemaphoreGive(ioMux);
  return e;
}

// --- Pilote disque FatFs (passe par le même verrou que l'USB) ---
static DSTATUS dStatus(BYTE) { return present ? 0 : STA_NOINIT; }
static DRESULT dRead(BYTE, BYTE* b, uint32_t s, unsigned c) { return rd(b, s, c) == ESP_OK ? RES_OK : RES_ERROR; }
static DRESULT dWrite(BYTE, const BYTE* b, uint32_t s, unsigned c) { return wr(b, s, c) == ESP_OK ? RES_OK : RES_ERROR; }
static DRESULT dIoctl(BYTE, BYTE cmd, void* buff) {
  switch (cmd) {
    case CTRL_SYNC: return RES_OK;
    case GET_SECTOR_COUNT: *(LBA_t*)buff = sectors; return RES_OK;
    case GET_SECTOR_SIZE: *(WORD*)buff = 512; return RES_OK;
    default: return RES_ERROR;
  }
}
static const ff_diskio_impl_t diskImpl = {dStatus, dStatus, dRead, dWrite, dIoctl};

// --- USB Mass Storage (appelé depuis la tâche TinyUSB) ---
static int32_t mscRead(uint32_t lba, uint32_t offset, void* buf, uint32_t size) {
  lastIo = millis();
  return rd(buf, lba + offset / 512, size / 512) == ESP_OK ? (int32_t)size : -1;
}
static int32_t mscWrite(uint32_t lba, uint32_t offset, uint8_t* buf, uint32_t size) {
  lastIo = millis();
  return wr(buf, lba + offset / 512, size / 512) == ESP_OK ? (int32_t)size : -1;
}
static bool mscStartStop(uint8_t, bool start, bool loadEject) {
  if (!start && loadEject) ejected = true;  // traité dans loop() : pas d'accès FAT dans la tâche USB
  return true;
}

// --- Montage FatFs ---
static void refreshFree();
static bool mount() {
  if (mounted) return true;
  if (!present || f_mount(&fs, drv, 1) != FR_OK) return false;
  mounted = true;
  refreshFree();  // la machine a pu écrire depuis le dernier montage
  return true;
}

static void refreshFree() {
  DWORD nclst = 0;
  FATFS* p = nullptr;
  if (f_getfree(drv, &nclst, &p) == FR_OK) {
    totalB = (uint64_t)(p->n_fatent - 2) * p->csize * 512;
    freeB = (uint64_t)nclst * p->csize * 512;
  }
}

static void unmount() {
  if (!mounted) return;
  refreshFree();
  f_mount(nullptr, drv, 0);
  mounted = false;
}

const char* fatPath(const char* name, char* out, size_t n) {
  snprintf(out, n, "%s/%s", drv, name);
  return out;
}

bool findCi(const char* name, char* actual, size_t n, uint32_t* size) {
  FF_DIR d;
  FILINFO fi;
  char root[8];
  bool found = false;
  if (f_opendir(&d, fatPath("", root, sizeof root)) != FR_OK) return false;
  while (f_readdir(&d, &fi) == FR_OK && fi.fname[0]) {
    if (!(fi.fattrib & AM_DIR) && strcasecmp(fi.fname, name) == 0) {
      if (actual) strlcpy(actual, fi.fname, n);
      if (size) *size = fi.fsize;
      found = true;
      break;
    }
  }
  f_closedir(&d);
  return found;
}

// Supprime les fichiers motif de la racine (noms valides + résidus .tmp-/.bak-) ; relit le dossier après chaque
// suppression. Renvoie le nombre supprimé, -1 si erreur.
int wipeMotifs() {
  for (int n = 0;; n++) {
    FF_DIR d;
    FILINFO fi;
    char root[8], name[300], p[310];
    bool found = false;
    if (f_opendir(&d, fatPath("", root, sizeof root)) != FR_OK) return -1;
    while (!found && f_readdir(&d, &fi) == FR_OK && fi.fname[0])
      if (!(fi.fattrib & AM_DIR) && (validName(fi.fname) || !strncmp(fi.fname, ".tmp-", 5) || !strncmp(fi.fname, ".bak-", 5))) {
        strlcpy(name, fi.fname, sizeof name);
        found = true;
      }
    f_closedir(&d);
    if (!found) return n;
    if (n >= 4096 || f_unlink(fatPath(name, p, sizeof p)) != FR_OK) return -1;
  }
}

// Première entrée du dossier racine commençant par `prefix` (le dossier est relu à chaque appel
// car on le modifie entre deux appels).
static bool firstWithPrefix(const char* prefix, char* out, size_t n) {
  FF_DIR d;
  FILINFO fi;
  char root[8];
  bool found = false;
  if (f_opendir(&d, fatPath("", root, sizeof root)) != FR_OK) return false;
  while (f_readdir(&d, &fi) == FR_OK && fi.fname[0]) {
    if (strncmp(fi.fname, prefix, strlen(prefix)) == 0) {
      strlcpy(out, fi.fname, n);
      found = true;
      break;
    }
  }
  f_closedir(&d);
  return found;
}

// Après une coupure en pleine écriture : supprime les .tmp-*, restaure les .bak-* orphelins
// (même règle que SdStore.recover dans emulation_key/sd_store.py).
static void recover() {
  char name[300], a[310], b[310];
  for (int i = 0; i < 64 && firstWithPrefix(".tmp-", name, sizeof name); i++) f_unlink(fatPath(name, a, sizeof a));
  for (int i = 0; i < 64 && firstWithPrefix(".bak-", name, sizeof name); i++) {
    const char* orig = name + 5;
    if (findCi(orig, nullptr, 0, nullptr)) f_unlink(fatPath(name, a, sizeof a));
    else if (f_rename(fatPath(name, a, sizeof a), fatPath(orig, b, sizeof b)) != FR_OK) f_unlink(a);
  }
}

// Lit puis supprime WIFI_FILE (FAT déjà monté) : le mot de passe ne reste jamais sur la carte.
static bool readWifiFile(char* out, size_t n) {
  // static : FIL contient un tampon de secteur de 4 Ko ; sur la pile de loopTask (8 Ko) il la faisait
  // déborder dès setup() (redémarrage en boucle). Appelé seulement depuis loopTask, donc sans concurrence.
  static char actual[300], path[310];
  static FIL f;
  if (!findCi(WIFI_FILE, actual, sizeof actual, nullptr)) return false;
  UINT got = 0;
  bool ok = f_open(&f, fatPath(actual, path, sizeof path), FA_READ) == FR_OK;
  if (ok) {
    ok = f_read(&f, out, n - 1, &got) == FR_OK;
    f_close(&f);
  }
  out[ok ? got : 0] = 0;
  f_unlink(path);
  return true;  // même illisible : supprimé, et signalé comme invalide par saveWifiJson
}

// Fichier vide qui dit à Spotlight de ne pas indexer la carte sur Mac (FAT monté).
static void noIndexMarker() {
  static FIL f;  // static : voir readWifiFile
  char p[24];
  if (findCi(".metadata_never_index", nullptr, 0, nullptr)) return;
  if (f_open(&f, fatPath(".metadata_never_index", p, sizeof p), FA_WRITE | FA_CREATE_NEW) == FR_OK) f_close(&f);
}

// Partition « ffat » du schéma app3M_fat9M_16MB, derrière le wear-levelling.
static bool flashBegin() {
  const esp_partition_t* p = esp_partition_find_first(ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_DATA_FAT, "ffat");
  wlBlk = (uint8_t*)malloc(4096);
  if (!p || !wlBlk || wl_mount(p, &wl) != ESP_OK) return false;
  if (wl_sector_size(wl) != 4096) return false;  // wlBlk et flashWrite supposent 4 Ko
  sectors = wl_size(wl) / 512;
  return flash = true;
}

// Table MBR + une partition FAT16 (clusters de 1 Ko : ~10 000, donc au-dessus du seuil FAT12/FAT16 de 4085),
// données alignées sur 4 Ko. Appelé au démarrage seulement, avant l'USB, quand la FAT interne n'est pas montable.
static bool formatFlash() {
  uint8_t* work = (uint8_t*)malloc(4096);  // FF_MAX_SS
  if (!work) return false;
  const LBA_t plan[4] = {100, 0, 0, 0};
  const MKFS_PARM opt = {FM_FAT, 2, 8, 0, 1024};
  f_mount(nullptr, drv, 0);
  bool ok = f_fdisk(pdrv, plan, work) == FR_OK && f_mkfs(drv, &opt, work, 4096) == FR_OK;
  free(work);
  return ok;
}

bool storageBegin() {
  ioMux = xSemaphoreCreateMutex();
  txMux = xSemaphoreCreateMutex();

  sdmmc_host_t host = SDMMC_HOST_DEFAULT();  // 20 MHz : marge de fiabilité, largement suffisant
  sdmmc_slot_config_t slot = SDMMC_SLOT_CONFIG_DEFAULT();
  slot.width = 4;
  slot.clk = (gpio_num_t)PIN_SD_CLK;
  slot.cmd = (gpio_num_t)PIN_SD_CMD;
  slot.d0 = (gpio_num_t)PIN_SD_D0;
  slot.d1 = (gpio_num_t)PIN_SD_D1;
  slot.d2 = (gpio_num_t)PIN_SD_D2;
  slot.d3 = (gpio_num_t)PIN_SD_D3;
  slot.flags |= SDMMC_SLOT_FLAG_INTERNAL_PULLUP;
  // shortcut: carte détectée au démarrage seulement (elle est dans le connecteur USB), rebrancher la clé après l'avoir changée.
  present = sdmmc_host_init() == ESP_OK && sdmmc_host_init_slot(host.slot, &slot) == ESP_OK &&
            sdmmc_card_init(&host, &card) == ESP_OK && card.csd.sector_size == 512;

  sectors = present ? card.csd.capacity : 0;
  if (!present) present = flashBegin();  // pas de carte : mémoire interne (choix définitif jusqu'au prochain démarrage)

  if (present && ff_diskio_get_drive(&pdrv) == ESP_OK) {
    ff_diskio_register(pdrv, &diskImpl);
    snprintf(drv, sizeof drv, "%u:", pdrv);
    if (flash) VolToPart[pdrv] = {pdrv, 1};  // partition 1 du MBR (f_fdisk), pas de volume sans table
    if (mount() || (flash && formatFlash() && mount())) {
      recover();
      noIndexMarker();
      hasBootWifi = readWifiFile(bootWifi, sizeof bootWifi);
      unmount();
    } else {
      present = false;  // pas de FAT lisible : carte non formatée en FAT32/MBR (ou formatage interne impossible)
    }
  } else {
    present = false;
  }

  msc.vendorID("BRODERIE");
  msc.productID("CLE BERNINA");
  msc.productRevision("1.0");
  msc.onRead(mscRead);
  msc.onWrite(mscWrite);
  msc.onStartStop(mscStartStop);
  msc.isWritable(true);
  msc.mediaPresent(present);
  msc.begin(present ? sectors : 0, 512);
  USB.manufacturerName("Broderie Catalogue");
  USB.productName("Cle Broderie");
  USB.firmwareVersion(FIRMWARE_BCD);
  USB.begin();
  return present;
}

const char* bootWifiFile() { return hasBootWifi ? bootWifi : nullptr; }

bool ejectedByHost() { return ejected; }  // consommé par takeWifiFile une fois le verrou pris

bool takeWifiFile(char* out, size_t n) {
  if (!present || !txTryLock()) return false;  // drapeau conservé : nouvel essai à la prochaine boucle
  ejected = false;
  bool found = false, wasDetached = usbDetached;
  if (mount()) {  // le Mac a éjecté le disque : il n'écrit plus, l'ESP32 peut supprimer le fichier
    found = readWifiFile(out, n);
    if (!wasDetached) unmount();  // détaché : le rattachement différé s'en charge
  }
  txUnlock();
  return found;
}

bool sdPresent() { return present; }  // nom historique : stockage utilisable, SD ou interne
bool storageIsFlash() { return flash; }
uint64_t sdTotal() { return totalB; }
uint64_t sdFree() { return freeB; }
bool txTryLock() { return xSemaphoreTake(txMux, 0) == pdTRUE; }
void txUnlock() { xSemaphoreGive(txMux); }
uint32_t lastUsbIo() { return lastIo; }
bool usbBusy() { return lastIo && millis() - lastIo < 1500; }

// Vrai débranchement vu par la machine : le contrôleur USB lit VBUS (et la fin de session) par la matrice GPIO ;
// les forcer coupe la session comme un câble retiré. tud_disconnect() seul ne relâche que D+, et certaines
// machines prennent une coupure courte pour un parasite : elles gardent alors l'ancienne liste de fichiers.
// Idée de robbellie/embroidery-stick, reprise par JerryHyun/SilbapRemoteStick (MIT) : 500 ms au moins.
static void vbusSet(bool on) {
  const uint32_t in = on ? GPIO_MATRIX_CONST_ONE_INPUT : GPIO_MATRIX_CONST_ZERO_INPUT;
  esp_rom_gpio_connect_in_signal(in, USB_OTG_VBUSVALID_IN_IDX, false);
  esp_rom_gpio_connect_in_signal(in, USB_SRP_BVALID_IN_IDX, false);
  esp_rom_gpio_connect_in_signal(on ? GPIO_MATRIX_CONST_ZERO_INPUT : GPIO_MATRIX_CONST_ONE_INPUT,
                                 USB_SRP_SESSEND_IN_IDX, false);  // fin de session : vraie tant que le bus est coupé
}

bool detachAndMount() {
  reattachPending = false;
  if (usbDetached) return true;  // enchaînement : USB déjà détaché et FAT encore montée
  // Bus calme d'abord : couper au milieu d'une lecture peut laisser à la machine une liste incomplète.
  for (uint32_t t0 = millis(); lastIo && millis() - lastIo < QUIET_MS && millis() - t0 < QUIET_WAIT_MS;) delay(20);
  // La machine voit le disque disparaître (débranchement) : elle ne peut donc pas lire une FAT à moitié écrite.
  msc.mediaPresent(false);
  tud_disconnect();
  vbusSet(false);
  detachedAt = millis();
  usbDetached = true;
  delay(300);
  xSemaphoreTake(ioMux, portMAX_DELAY);  // attend la fin d'un éventuel accès USB en vol
  xSemaphoreGive(ioMux);
  if (mount()) return true;
  unmountAndAttach();
  return false;
}

void scheduleReattach() {
  reattachAt = millis() + REATTACH_MS;
  reattachPending = true;
}

// Même verrou que les handlers httpd (tâche différente) : jamais de démontage au milieu d'une opération.
void reattachIfDue() {
  if (!reattachPending || (int32_t)(millis() - reattachAt) < 0 || !txTryLock()) return;
  if (reattachPending) unmountAndAttach();
  txUnlock();
}

bool usbIsDetached() { return usbDetached; }

void unmountAndAttach() {
  reattachPending = false;
  unmount();
  msc.mediaPresent(present);
  if (usbDetached) {
    uint32_t off = millis() - detachedAt;
    if (off < REPLUG_MIN_MS) delay(REPLUG_MIN_MS - off);  // plus court, la machine peut ne pas relire la liste
    vbusSet(true);
    tud_connect();
  }
  usbDetached = false;
}

// Lecture seule pendant que l'USB reste attaché : l'ESP32 n'écrit rien, au pire il lit une
// liste incomplète si la machine écrit au même moment.
bool mountShared() { return mount(); }
void unmountShared() { if (!usbDetached) unmount(); }  // détaché : la FAT appartient à la transaction en cours
