// Réglages énergie / écran / LED : préréglages, validation, NVS (espace « key »), JSON du contrat GET/POST /config.
#pragma once
#include <Arduino.h>
#include <WiFi.h>

enum ScreenMode : uint8_t { SCR_AUTO, SCR_ALWAYS_ON, SCR_OFF };
enum LedMode : uint8_t { LED_OFF, LED_STATUS };
enum PresetId : uint8_t { PRESET_REACTIVE, PRESET_BALANCED, PRESET_COOL, PRESET_CUSTOM };

struct Config {
  uint8_t preset = PRESET_BALANCED;  // mémorisé ; « custom » dès qu'une valeur diffère (voir configPreset())
  uint16_t sleepAfterS = 60;         // 15..3600 (NVS « sleep_s », partagée avec POST /sleep)
  uint8_t brightness = 40;           // 5..100 %
  uint16_t dimAfterS = 20;           // 0..600 (0 = jamais)
  uint8_t dimBrightness = 10;        // 0..50 %
  uint8_t screenMode = SCR_AUTO;
  uint16_t cpuActiveMhz = 240;       // 160 | 240
  uint16_t cpuSleepMhz = 80;         // 80 | 160
  uint8_t psActive = WIFI_PS_NONE;   // wifi_ps_type_t : none | min | max
  uint8_t psSleep = WIFI_PS_MIN_MODEM;
  uint8_t txIdx = 5;                 // index dans TX_DBM (19,5 dBm)
  uint8_t ledMode = LED_STATUS;
};
extern Config cfg;                   // lu par loop() et l'écran, écrit par POST /config (champs atomiques, valeurs toujours valides)
extern volatile bool configDirty;    // loop() doit réappliquer CPU / Wi-Fi / puissance TX (jamais depuis la tâche httpd)

wifi_power_t configTxPower();
void configLoad();                                    // NVS -> cfg (défaut : Équilibré)
int configApplyJson(const char* body, const char** msg);  // 0 ok (appliqué + écrit en NVS), 400 JSON/type/clé, 422 plage
void configJson(char* out, size_t n);                 // {"config":{...}} complet
const char* configPreset();                           // préréglage effectif ("custom" si les valeurs ne correspondent plus)
