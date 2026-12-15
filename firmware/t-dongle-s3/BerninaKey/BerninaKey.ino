// Clé Broderie — LILYGO T-Dongle-S3 : disque USB pour la BERNINA + réception Wi-Fi depuis l'app.
// Construire : arduino-cli compile --profile tdongle --export-binaries (voir ../README.md).
#include "app.h"
#include "config.h"
#include <WiFi.h>
#include <ESPmDNS.h>
#include <Preferences.h>
#include <esp_random.h>
#include <esp_ota_ops.h>
#include <esp_system.h>

// Empêche la validation automatique au démarrage : on valide nous-mêmes quand le firmware est sain (voir otaWatchdog).
extern "C" bool verifyRollbackLater() { return true; }
static bool otaPending = false;  // image fraîchement installée, pas encore validée

KeyState g;

void forgetWifi() {
  Preferences prefs;
  prefs.begin("key", false);
  prefs.remove("ssid");
  prefs.remove("pass");
  prefs.end();
}

static void startAp(Preferences& prefs) {
  uint8_t mac[6];
  WiFi.macAddress(mac);
  snprintf(g.apSsid, sizeof g.apSsid, "Bernina-%02X%02X", mac[4], mac[5]);
  String pass = prefs.getString("appass", "");
  if (pass.length() != 8) {  // tiré une fois, puis conservé : affiché à l'écran
    const char* alphabet = "abcdefghjkmnpqrstuvwxyz23456789";
    pass = "";
    for (int i = 0; i < 8; i++) pass += alphabet[esp_random() % 31];
    prefs.putString("appass", pass);
  }
  strlcpy(g.apPass, pass.c_str(), sizeof g.apPass);
  WiFi.mode(WIFI_AP_STA);  // la station continue d'essayer le réseau enregistré
  WiFi.softAP(g.apSsid, g.apPass);
  g.apMode = true;
}

// BERNINA.CFG écrit par l'app : enregistré en NVS (comme POST /wifi), résultat affiché à l'écran.
static bool applyWifiFile(const char* cfg) {
  const char* msg = nullptr;
  bool ok = saveWifiJson(cfg, &msg) == 0;
  strlcpy(g.lastMsg, ok ? "Wi-Fi enregistre" : "BERNINA.CFG invalide", sizeof g.lastMsg);
  return ok;
}

void setup() {
  pinMode(PIN_BOOT, INPUT_PULLUP);
  configLoad();  // avant l'écran : luminosité, mode d'écran, LED
  screenBegin();
  storageBegin();  // USB d'abord : la machine voit le disque sans attendre le Wi-Fi
  screenUpdate();

  if (const char* cfg = bootWifiFile()) applyWifiFile(cfg);

  Preferences prefs;
  prefs.begin("key", false);
  String ssid = prefs.getString("ssid", ""), pass = prefs.getString("pass", "");
  strlcpy(g.hostname, prefs.getString("host", DEFAULT_HOSTNAME).c_str(), sizeof g.hostname);

  WiFi.persistent(false);
  WiFi.setHostname(g.hostname);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.setAutoReconnect(true);
  if (ssid.length()) {
    WiFi.begin(ssid.c_str(), pass.c_str());
    for (uint32_t t0 = millis(); WiFi.status() != WL_CONNECTED && millis() - t0 < 20000;) {
      screenUpdate();
      for (int i = 0; i < 12; i++) {  // 12 x 20 ms : le logo de démarrage s'anime pendant l'attente
        screenTick();
        delay(20);
      }
    }
  }
  if (WiFi.status() != WL_CONNECTED) startAp(prefs);
  prefs.end();
  WiFi.setTxPower(configTxPower());

  MDNS.begin(g.hostname);
  MDNS.addService("http", "tcp", 80);
  apiBegin();
  const esp_partition_t* run = esp_ota_get_running_partition();
  esp_ota_img_states_t st;
  otaPending = run && esp_ota_get_state_partition(run, &st) == ESP_OK && st == ESP_OTA_IMG_PENDING_VERIFY;
}

// Validation conditionnelle : sans elle, le bootloader revient à l'ancienne image au redémarrage suivant.
static void otaWatchdog() {
  if (!otaPending) return;
  // HTTP up + (STA connectée ou AP actif) + 10 s de stabilité : preuve que l'app est joignable.
  if (apiRunning() && (WiFi.status() == WL_CONNECTED || g.apMode) && millis() >= 10000) {
    esp_ota_mark_app_valid_cancel_rollback();
    otaPending = false;
  } else if (millis() > 90000) {
    esp_restart();  // pas sain après 90 s : le bootloader repasse à l'image précédente
  }
}

// Veille anti-chauffe : jamais de light/deep sleep (la machine perdrait le disque USB). Fréquence CPU et économie Wi-Fi
// viennent de cfg (actif / veille) ; rien ne change pendant un envoi ou une mise à jour. Appelé depuis loop() seulement.
static void updateSleep() {
  uint32_t last = max((uint32_t)g.lastActivity, lastUsbIo());
  bool idle = (g.forceSleep || millis() - last > g.sleepAfterS * 1000UL) && !g.uploading && !g.updating && !usbIsDetached() && sdPresent() && !g.apMode;
  g.sleeping = idle;
  if (g.uploading || g.updating) return;
  static int appliedPs = -1;
  static bool staUp = false;
  uint32_t mhz = idle ? cfg.cpuSleepMhz : cfg.cpuActiveMhz;
  if (getCpuFrequencyMhz() != mhz) setCpuFrequencyMhz(mhz);
  int ps = idle ? cfg.psSleep : cfg.psActive;
  if (configDirty) appliedPs = -1;  // config modifiée ou pile Wi-Fi redémarrée (WiFi.mode) : tout réappliquer
  if (ps != appliedPs) {
    WiFi.setSleep((wifi_ps_type_t)ps);
    appliedPs = ps;
  }
  bool up = WiFi.status() == WL_CONNECTED;  // puissance TX : après (re)connexion et à chaque changement de config
  if (configDirty || (up && !staUp)) {
    WiFi.setTxPower(configTxPower());
    configDirty = false;
  }
  staUp = up;
}

void loop() {
  buttonPoll();  // toutes les 20 ms : anti-rebond et appuis
  screenTick();  // animations : une image toutes les 40 ms, sinon retour immédiat
  static uint32_t tick = 0;
  if (millis() - tick < 100) {
    delay(20);
    return;
  }
  tick = millis();
  // Le réseau enregistré est revenu : le point d'accès de configuration n'a plus lieu d'être.
  if (g.apMode && WiFi.status() == WL_CONNECTED) {
    WiFi.softAPdisconnect(true);
    WiFi.mode(WIFI_STA);
    g.apMode = false;
    configDirty = true;
  }
  // Éjection depuis le Mac après la préparation dans l'app : on applique sans attendre un rebranchement.
  if (ejectedByHost()) {
    static char cfgFile[600];
    if (takeWifiFile(cfgFile, sizeof cfgFile) && applyWifiFile(cfgFile)) g.rebootAt = true;
  }
  reattachIfDue();
  if (g.rebootAt) {
    delay(1500);  // laisse partir la réponse 202 de /wifi
    ESP.restart();
  }
  otaWatchdog();
  updateSleep();
  screenUpdate();
  delay(20);
}
