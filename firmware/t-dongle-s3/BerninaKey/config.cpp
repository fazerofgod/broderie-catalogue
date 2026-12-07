#include "app.h"
#include "config.h"
#include <Preferences.h>
#include "cJSON.h"
#include <math.h>

Config cfg;
volatile bool configDirty = true;

static const char* const PRESET_NAMES[] = {"reactive", "balanced", "cool", "custom"};
static const char* const SCREEN_NAMES[] = {"auto", "always_on", "off"};
static const char* const PS_NAMES[] = {"none", "min", "max"};  // = wifi_ps_type_t
static const char* const LED_NAMES[] = {"off", "status"};
static const float TX_DBM[] = {8.5f, 11, 13, 15, 17, 19.5f};
static const wifi_power_t TX_POWER[] = {WIFI_POWER_8_5dBm, WIFI_POWER_11dBm, WIFI_POWER_13dBm, WIFI_POWER_15dBm, WIFI_POWER_17dBm, WIFI_POWER_19_5dBm};

wifi_power_t configTxPower() { return TX_POWER[cfg.txIdx]; }

// Ordre : preset, sleep, brightness, dim_after, dim_b, screen, cpu act/sleep, ps act/sleep, tx idx, led
static Config presetValues(uint8_t p) {
  Config c;
  c.preset = p;
  switch (p) {
    case PRESET_REACTIVE: c.sleepAfterS = 300; c.brightness = 60; c.dimAfterS = 0; break;
    case PRESET_COOL:
      c.sleepAfterS = 20; c.brightness = 25; c.dimAfterS = 10; c.dimBrightness = 5; c.cpuActiveMhz = 160;
      c.psActive = WIFI_PS_MIN_MODEM; c.psSleep = WIFI_PS_MAX_MODEM; c.txIdx = 3; c.ledMode = LED_OFF;
      break;
    default: break;  // équilibré = valeurs par défaut de Config
  }
  return c;
}

static bool sameValues(const Config& a, const Config& b) {
  return a.sleepAfterS == b.sleepAfterS && a.brightness == b.brightness && a.dimAfterS == b.dimAfterS &&
         a.dimBrightness == b.dimBrightness && a.screenMode == b.screenMode && a.cpuActiveMhz == b.cpuActiveMhz &&
         a.cpuSleepMhz == b.cpuSleepMhz && a.psActive == b.psActive && a.psSleep == b.psSleep && a.txIdx == b.txIdx &&
         a.ledMode == b.ledMode;
}

static uint8_t effectivePreset(const Config& c) {
  return c.preset != PRESET_CUSTOM && sameValues(c, presetValues(c.preset)) ? c.preset : (uint8_t)PRESET_CUSTOM;
}
const char* configPreset() { return PRESET_NAMES[effectivePreset(cfg)]; }

static bool inRange(const Config& c) {
  return c.sleepAfterS >= 15 && c.sleepAfterS <= 3600 && c.brightness >= 5 && c.brightness <= 100 && c.dimAfterS <= 600 &&
         c.dimBrightness <= 50 && c.screenMode <= SCR_OFF && (c.cpuActiveMhz == 160 || c.cpuActiveMhz == 240) &&
         (c.cpuSleepMhz == 80 || c.cpuSleepMhz == 160) && c.psActive <= WIFI_PS_MAX_MODEM && c.psSleep <= WIFI_PS_MAX_MODEM &&
         c.txIdx < 6 && c.ledMode <= LED_STATUS && c.preset <= PRESET_CUSTOM;
}

static void save(const Config& c) {
  Preferences p;
  p.begin("key", false);
  p.putUInt("sleep_s", c.sleepAfterS);
  p.putUChar("c_bri", c.brightness);
  p.putUShort("c_dim", c.dimAfterS);
  p.putUChar("c_dimb", c.dimBrightness);
  p.putUChar("c_scr", c.screenMode);
  p.putUShort("c_cpua", c.cpuActiveMhz);
  p.putUShort("c_cpus", c.cpuSleepMhz);
  p.putUChar("c_psa", c.psActive);
  p.putUChar("c_pss", c.psSleep);
  p.putUChar("c_tx", c.txIdx);
  p.putUChar("c_led", c.ledMode);
  p.putUChar("c_pre", c.preset);
  p.end();
}

void configLoad() {
  Preferences p;
  p.begin("key", false);
  Config c;
  c.sleepAfterS = p.getUInt("sleep_s", c.sleepAfterS);
  c.brightness = p.getUChar("c_bri", c.brightness);
  c.dimAfterS = p.getUShort("c_dim", c.dimAfterS);
  c.dimBrightness = p.getUChar("c_dimb", c.dimBrightness);
  c.screenMode = p.getUChar("c_scr", c.screenMode);
  c.cpuActiveMhz = p.getUShort("c_cpua", c.cpuActiveMhz);
  c.cpuSleepMhz = p.getUShort("c_cpus", c.cpuSleepMhz);
  c.psActive = p.getUChar("c_psa", c.psActive);
  c.psSleep = p.getUChar("c_pss", c.psSleep);
  c.txIdx = p.getUChar("c_tx", c.txIdx);
  c.ledMode = p.getUChar("c_led", c.ledMode);
  c.preset = p.getUChar("c_pre", PRESET_BALANCED);
  p.end();
  cfg = inRange(c) ? c : Config();  // NVS corrompue : retour à Équilibré
  g.sleepAfterS = cfg.sleepAfterS;
}

// --- POST /config ---
enum Kind { K_NONE, K_PRESET, K_SLEEP, K_BRI, K_DIM, K_DIMB, K_SCR, K_CPUA, K_CPUS, K_PSA, K_PSS, K_TX, K_LED };
static Kind kindOf(const char* k) {
  static const struct { const char* name; Kind kind; } t[] = {
      {"preset", K_PRESET}, {"sleep_after_s", K_SLEEP}, {"brightness", K_BRI}, {"dim_after_s", K_DIM}, {"dim_brightness", K_DIMB},
      {"screen_mode", K_SCR}, {"cpu_active_mhz", K_CPUA}, {"cpu_sleep_mhz", K_CPUS}, {"wifi_ps_active", K_PSA},
      {"wifi_ps_sleep", K_PSS}, {"tx_power_dbm", K_TX}, {"led_mode", K_LED}};
  for (auto& e : t) if (!strcmp(k, e.name)) return e.kind;
  return K_NONE;
}

static int pick(const cJSON* c, const char* const* names, int n) {
  for (int i = 0; i < n; i++) if (!strcmp(c->valuestring, names[i])) return i;
  return -1;
}

// Entier de plage [lo, hi] ; faux si non entier ou hors plage.
static bool intIn(const cJSON* c, int lo, int hi, int* out) {
  double v = c->valuedouble;
  if (v != floor(v) || v < lo || v > hi) return false;
  *out = (int)v;
  return true;
}

int configApplyJson(const char* body, const char** msg) {
  cJSON* j = cJSON_ParseWithOpts(body, nullptr, true);
  if (!cJSON_IsObject(j)) {
    cJSON_Delete(j);
    *msg = "JSON invalide.";
    return 400;
  }
  // 1re passe : clés connues et types (400) ; la 2e passe contrôle les valeurs (422).
  for (cJSON* c = j->child; c; c = c->next) {
    Kind k = c->string ? kindOf(c->string) : K_NONE;
    bool num = k == K_SLEEP || k == K_BRI || k == K_DIM || k == K_DIMB || k == K_CPUA || k == K_CPUS || k == K_TX;
    if (k == K_NONE || (num ? !cJSON_IsNumber(c) : !cJSON_IsString(c))) {
      cJSON_Delete(j);
      *msg = k == K_NONE ? "Clé inconnue." : "Type de valeur incorrect.";
      return 400;
    }
  }
  Config n = cfg;
  uint8_t want = effectivePreset(cfg);
  bool ok = true;
  if (const cJSON* c = cJSON_GetObjectItem(j, "preset")) {
    int p = pick(c, PRESET_NAMES, 4);
    ok = p >= 0;
    if (ok) {
      want = p;
      if (p != PRESET_CUSTOM) n = presetValues(p);
    }
  }
  for (cJSON* c = j->child; ok && c; c = c->next) {
    int v = 0;
    switch (kindOf(c->string)) {
      case K_SLEEP: ok = intIn(c, 15, 3600, &v); n.sleepAfterS = v; break;
      case K_BRI: ok = intIn(c, 5, 100, &v); n.brightness = v; break;
      case K_DIM: ok = intIn(c, 0, 600, &v); n.dimAfterS = v; break;
      case K_DIMB: ok = intIn(c, 0, 50, &v); n.dimBrightness = v; break;
      case K_SCR: v = pick(c, SCREEN_NAMES, 3); ok = v >= 0; n.screenMode = v; break;
      case K_CPUA: ok = intIn(c, 160, 240, &v) && (v == 160 || v == 240); n.cpuActiveMhz = v; break;
      case K_CPUS: ok = intIn(c, 80, 160, &v) && (v == 80 || v == 160); n.cpuSleepMhz = v; break;
      case K_PSA: v = pick(c, PS_NAMES, 3); ok = v >= 0; n.psActive = v; break;
      case K_PSS: v = pick(c, PS_NAMES, 3); ok = v >= 0; n.psSleep = v; break;
      case K_TX:  // valeur exacte de la liste : pas d'arrondi
        ok = false;
        for (int i = 0; i < 6; i++) if (fabs(c->valuedouble - TX_DBM[i]) < 0.001) ok = true, n.txIdx = i;
        break;
      case K_LED: v = pick(c, LED_NAMES, 2); ok = v >= 0; n.ledMode = v; break;
      default: break;
    }
  }
  cJSON_Delete(j);
  if (!ok) {
    *msg = "Valeur hors plage.";
    return 422;
  }
  n.preset = want != PRESET_CUSTOM && sameValues(n, presetValues(want)) ? want : (uint8_t)PRESET_CUSTOM;
  save(n);
  cfg = n;
  g.sleepAfterS = n.sleepAfterS;
  configDirty = true;
  return 0;
}

void configJson(char* out, size_t n) {
  snprintf(out, n,
           "{\"config\":{\"preset\":\"%s\",\"sleep_after_s\":%u,\"brightness\":%u,\"dim_after_s\":%u,\"dim_brightness\":%u,"
           "\"screen_mode\":\"%s\",\"cpu_active_mhz\":%u,\"cpu_sleep_mhz\":%u,\"wifi_ps_active\":\"%s\",\"wifi_ps_sleep\":\"%s\","
           "\"tx_power_dbm\":%g,\"led_mode\":\"%s\"}}",
           configPreset(), cfg.sleepAfterS, cfg.brightness, cfg.dimAfterS, cfg.dimBrightness, SCREEN_NAMES[cfg.screenMode],
           cfg.cpuActiveMhz, cfg.cpuSleepMhz, PS_NAMES[cfg.psActive], PS_NAMES[cfg.psSleep], TX_DBM[cfg.txIdx], LED_NAMES[cfg.ledMode]);
}
