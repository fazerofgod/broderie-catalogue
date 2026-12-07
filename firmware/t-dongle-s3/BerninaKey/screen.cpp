// Écran ST7735 0,96" 160×80, bouton BOOT et LED APA102 : pages, états prioritaires, luminosité PWM, veille du panneau.
// Police intégrée CP437 : pas d'accents à l'écran.
#include "app.h"
#include "config.h"
#include <SPI.h>
#include <WiFi.h>
#include <Adafruit_GFX.h>
#include <Adafruit_ST7735.h>

#define DOT "\xFA"  // point médian en CP437
#define PIN_LED_DI 40
#define PIN_LED_CLK 39
static const uint32_t WAKE_MS = 10000, READY_MS = 30000, IDENTIFY_MS = 5000, SHORT_MS = 1000, FORGET_FROM_MS = 2000, FORGET_MS = 10000;

static SPIClass spi(FSPI);
static Adafruit_ST7735 tft(&spi, PIN_LCD_CS, PIN_LCD_DC, PIN_LCD_RST);

// --- État de l'écran (écrit par la tâche httpd via les screenSet*, lu par loop) ---
static volatile bool remoteOff = false;        // POST /screen {"on":false}
static volatile int tempBright = -1;           // POST /screen {"brightness"} : temporaire, non persisté
static volatile uint32_t wakeUntil = 0;        // allumé de force (bouton, {"on":true}) même en veille / mode « off »
static volatile uint32_t identifyUntil = 0;
static uint32_t readyUntil = 0;
static bool prevDetached = false, panelAsleep = false;
static int curLevel = -1;
static String shown;                           // dernier contenu affiché : on ne redessine que s'il change
static uint8_t page = 0;
static bool haveInfo = false;
static ScreenInfo info;                        // copie locale de `pending`
static ScreenInfo pending;
static volatile uint32_t infoVer = 0;
static uint32_t seenVer = 0;
static portMUX_TYPE infoMux = portMUX_INITIALIZER_UNLOCKED;
// Bouton
static bool btnRaw = false, btnStable = false, pressWasLit = false, forgotten = false;
static uint32_t btnChangedAt = 0, pressAt = 0;

static bool active(uint32_t until, uint32_t now) { return until && (int32_t)(until - now) > 0; }
static bool transfer() { return g.uploading || g.updating || usbIsDetached(); }

void screenSetInfo(const ScreenInfo& in) {
  portENTER_CRITICAL(&infoMux);
  pending = in;
  infoVer = infoVer + 1;
  portEXIT_CRITICAL(&infoMux);
}
void screenSetOn(bool on) {
  remoteOff = !on;
  wakeUntil = on ? millis() + WAKE_MS : 0;  // allume aussi en veille / mode « off » ; ne compte pas comme activité
  if (!on) identifyUntil = 0;
}
void screenSetBrightness(int pct) { tempBright = pct; }
void screenIdentify(bool on) { identifyUntil = on ? millis() + IDENTIFY_MS : 0; }

// Luminosité voulue (%), hors clignotement d'identification.
int screenLevel() {
  uint32_t now = millis();
  if (active(identifyUntil, now)) return 100;
  bool tr = transfer();
  if (remoteOff && !tr) return 0;
  int base = tempBright >= 0 ? tempBright : cfg.brightness;
  if (tr || active(wakeUntil, now)) return base;
  if (cfg.screenMode == SCR_OFF || (cfg.screenMode == SCR_AUTO && g.sleeping)) return 0;
  uint32_t last = max((uint32_t)g.lastActivity, lastUsbIo());
  return cfg.dimAfterS && (int32_t)(now - last) > (int32_t)(cfg.dimAfterS * 1000UL) ? cfg.dimBrightness : base;
}

// --- LED APA102 (bit-bang, ordre BGR, luminosité globale minimale) ---
static void apaByte(uint8_t v) {
  for (int i = 7; i >= 0; i--) {
    digitalWrite(PIN_LED_DI, (v >> i) & 1);
    digitalWrite(PIN_LED_CLK, HIGH);
    digitalWrite(PIN_LED_CLK, LOW);
  }
}
static uint32_t ledKey = 0xFFFFFFFF;
static void ledSet(uint8_t r, uint8_t gr, uint8_t b, uint8_t glob) {
  uint32_t key = (uint32_t)glob << 24 | r << 16 | gr << 8 | b;
  if (key == ledKey) return;
  ledKey = key;
  for (int i = 0; i < 4; i++) apaByte(0x00);
  apaByte(0xE0 | glob);
  apaByte(b);
  apaByte(gr);
  apaByte(r);
  for (int i = 0; i < 4; i++) apaByte(0xFF);
}

static void ledUpdate(uint32_t now) {
  if (active(identifyUntil, now)) {
    if ((now / 500) % 2 == 0) ledSet(255, 255, 255, 2);
    else ledSet(0, 0, 0, 1);
  } else if (cfg.ledMode == LED_OFF || g.sleeping) ledSet(0, 0, 0, 1);
  else if (transfer()) ledSet(0, 0, 255, 1);       // bleu : transfert
  else if (!sdPresent()) ledSet(255, 0, 0, 1);     // rouge : erreur (pas de SD)
  else ledSet(0, 255, 0, 1);                       // vert faible : prête
}

// --- Rétroéclairage PWM (actif bas) ---
static void setBacklight(int pct) { ledcWrite(PIN_LCD_BL, 255 - pct * 255 / 100); }

void screenBegin() {
  pinMode(PIN_LED_DI, OUTPUT);
  pinMode(PIN_LED_CLK, OUTPUT);
  digitalWrite(PIN_LED_CLK, LOW);
  ledSet(0, 0, 0, 1);  // éteinte au démarrage dans tous les cas
  ledcAttach(PIN_LCD_BL, 20000, 8);
  setBacklight(0);
  g.lastActivity = millis();
  spi.begin(PIN_LCD_SCLK, -1, PIN_LCD_MOSI, PIN_LCD_CS);
  // Décalage 26/1 et couleurs inversées comme le firmware d'usine LilyGO (esp_lcd_panel_set_gap(1, 26)).
  tft.initR(INITR_MINI160x80_PLUGIN);
  tft.setRotation(3);  // à ajuster (1 ou 3) si le texte est à l'envers par rapport au connecteur USB
  tft.cp437(true);
  tft.fillScreen(ST77XX_BLACK);
  tft.setTextWrap(false);
  curLevel = screenLevel();
  setBacklight(curLevel);
}

static String human(uint64_t b) {
  char s[16];
  if (b >= 1000000000ULL) snprintf(s, sizeof s, "%.1f Go", b / 1e9);
  else snprintf(s, sizeof s, "%.0f Mo", b / 1e6);
  return s;
}

// --- Bouton : anti-rebond 30 ms ; appui court (< 1 s) = réveil ou page suivante ; 2..10 s = oubli du Wi-Fi ---
static int pageCount() { return 2 + (haveInfo ? max(1, (info.n + 2) / 3) : 0); }  // Statut, [Dernier motif, Couleurs…], Réseau
static bool canForget() { return !g.updating && !g.uploading && !usbIsDetached(); }

void buttonPoll() {
  uint32_t now = millis();
  bool raw = digitalRead(PIN_BOOT) == LOW;
  if (raw != btnRaw) {
    btnRaw = raw;
    btnChangedAt = now;
  }
  if (btnRaw != btnStable && now - btnChangedAt >= 30) {
    btnStable = btnRaw;
    if (btnStable) {
      pressAt = now;
      pressWasLit = screenLevel() > 0;
      remoteOff = false;
      wakeUntil = now + WAKE_MS;
    } else {
      if (forgotten) g.rebootAt = true;  // relâché : sinon GPIO0 bas au redémarrage = mode téléchargement
      else if (now - pressAt < SHORT_MS && pressWasLit) page = (page + 1) % pageCount();
    }
  }
  if (btnStable) {
    g.lastActivity = now;
    g.forceSleep = false;
    if (!forgotten && now - pressAt >= FORGET_MS && canForget()) {
      forgetWifi();
      forgotten = true;
    }
  }
}

// --- Contenu ---
struct View {
  uint16_t band = ST77XX_GREEN, fg = ST77XX_BLACK;
  String title, l[4];
  int32_t sw[4] = {-1, -1, -1, -1};  // pastille de couleur (RGB565) devant la ligne, -1 = aucune
  int progress = -1;
};

static String colorRow(const ScreenColor& c) {
  String head = String(c.brand);
  if (c.ref[0]) head += (head.length() ? " " : "") + String(c.ref);
  if (!head.length()) head = c.name[0] ? c.name : "?";
  String tail;
  if (c.lengthM > 0) {
    char n[16];
    snprintf(n, sizeof n, "%.1f", c.lengthM);
    for (char* p = n; *p; p++) if (*p == '.') *p = ',';
    tail = String(" " DOT " ") + n + " m";
  }
  const int maxChars = (160 - 17 - 2) / 6;
  if ((int)(head.length() + tail.length()) > maxChars) head = head.substring(0, max(0, maxChars - (int)tail.length()));
  return head + tail;
}

static uint16_t rgb565(const ScreenColor& c) { return tft.color565(c.r, c.g, c.b); }

static void motifPage(View& v, int k) {
  int m = max(1, (info.n + 2) / 3), first = k * 3;
  v.band = ST77XX_YELLOW;
  v.title = k == 0 ? String("DERNIER MOTIF") : "COULEURS " + String(k + 1) + "/" + String(m);
  int row = 0;
  if (k == 0) v.l[row++] = info.title[0] ? info.title : "(sans titre)";
  for (int i = first; i < info.n && i < first + 3 && row < 4; i++, row++) {
    v.l[row] = colorRow(info.c[i]);
    v.sw[row] = rgb565(info.c[i]);
  }
}

static void networkPage(View& v, bool sta) {
  static int rssi = 0;
  static uint32_t rssiAt = 0;
  if (!rssiAt || millis() - rssiAt > 2000) {  // RSSI rafraîchi toutes les 2 s : évite un redessin permanent
    rssi = WiFi.RSSI();
    rssiAt = millis();
  }
  v.band = ST77XX_CYAN;
  v.title = "RESEAU";
  if (sta) {
    v.l[0] = WiFi.SSID();
    v.l[1] = WiFi.localIP().toString();
    v.l[2] = String(g.hostname) + ".local";
    v.l[3] = "Signal " + String(rssi) + " dBm";
  } else if (g.apMode) {
    v.l[0] = String("Wi-Fi ") + g.apSsid;
    v.l[1] = WiFi.softAPIP().toString();
    v.l[2] = String(g.hostname) + ".local";
    v.l[3] = "Pas de reseau";
  } else {
    v.l[0] = "Wi-Fi: connexion...";
  }
}

static void statusPage(View& v, bool sta) {
  v.title = "USB PRET";
  v.l[3] = String("Libre ") + human(sdFree());
  if (g.apMode && !sta) {
    v.band = ST77XX_BLUE;
    v.title = "CONFIG WIFI";
    v.l[0] = String("Wi-Fi ") + g.apSsid;
    v.l[1] = String("Mdp ") + g.apPass;
    v.l[2] = WiFi.softAPIP().toString();
    return;
  }
  // Barres plutôt que dBm (qui varient sans cesse et feraient redessiner l'écran) ; seuils de ui/link.py.
  int rssi = WiFi.RSSI(), bars = rssi >= -55 ? 4 : rssi >= -67 ? 3 : rssi >= -75 ? 2 : 1;
  v.l[0] = sta ? WiFi.SSID() + " " + String("||||").substring(0, bars) : String("Wi-Fi: connexion...");
  v.l[1] = sta ? WiFi.localIP().toString() : String("");
  v.l[2] = String(g.hostname) + ".local";
  if (g.lastMsg[0]) v.l[3] = g.lastMsg;
}

static void buildView(View& v, uint32_t now) {
  bool sta = WiFi.status() == WL_CONNECTED;
  bool progress = g.progress >= 0;
  if (forgotten) {
    v.band = ST77XX_RED, v.fg = ST77XX_WHITE;
    v.title = "WI-FI\nOUBLIE";
    v.l[0] = "Relachez le bouton";
  } else if (btnStable && now - pressAt >= FORGET_FROM_MS && canForget()) {
    int left = (FORGET_MS - min(now - pressAt, FORGET_MS) + 999) / 1000;
    v.band = ST77XX_RED, v.fg = ST77XX_WHITE;
    v.title = "OUBLI DU\nWI-FI";
    v.l[0] = "Relachez pour annuler";
    v.l[1] = String(left) + " s";
  } else if (active(identifyUntil, now)) {
    v.band = ST77XX_WHITE;
    v.title = "CETTE CLE";
    v.l[0] = String(g.hostname) + ".local";
    v.l[1] = sta ? WiFi.localIP().toString() : WiFi.softAPIP().toString();
  } else if (g.updating) {
    v.band = ST77XX_MAGENTA;
    v.title = "MISE A JOUR";
    v.l[1] = String(progress ? g.progress : 0) + " %";
    v.l[2] = "Ne pas debrancher";
    v.progress = progress ? g.progress : 0;
  } else if (!sdPresent()) {
    v.band = ST77XX_RED;
    v.title = "PAS DE SD";
    v.l[0] = "Carte FAT32 (MBR)";
    v.l[1] = "puis rebrancher";
  } else if (g.uploading || usbIsDetached()) {
    v.band = ST77XX_RED, v.fg = ST77XX_WHITE;
    v.title = "NE PAS\nRETIRER";
    v.l[0] = g.uploading ? String(g.current) : String("Finalisation...");
    if (g.uploading) v.l[1] = String(progress ? g.progress : 0) + " %";
    v.progress = g.uploading ? (progress ? g.progress : 0) : -1;
  } else if (active(readyUntil, now)) {
    v.band = ST77XX_GREEN;
    v.title = "PRETE POUR\nLA MACHINE";
    v.l[0] = g.lastExp;
    v.l[1] = String("Libre ") + human(sdFree());
  } else {
    int total = pageCount();
    if (page >= total) page = 0;
    if (page == 0) statusPage(v, sta);
    else if (page == total - 1) networkPage(v, sta);
    else motifPage(v, page - 1);
  }
}

static void draw(const View& v) {
  int lines = 1;
  for (char ch : v.title) if (ch == '\n') lines++;
  int bandH = 2 + 16 * lines;
  tft.fillScreen(ST77XX_BLACK);
  tft.fillRect(0, 0, 160, bandH, v.band);
  tft.setTextColor(v.fg);
  tft.setTextSize(2);
  int from = 0, y = 2;
  while (from <= (int)v.title.length()) {
    int nl = v.title.indexOf('\n', from);
    tft.setCursor(3, y);
    tft.print(v.title.substring(from, nl < 0 ? v.title.length() : nl));
    if (nl < 0) break;
    from = nl + 1;
    y += 16;
  }
  tft.setTextSize(1);
  tft.setTextColor(ST77XX_WHITE);
  int y0 = bandH + 5, step = lines > 1 ? 12 : 14;
  for (int i = 0; i < 4; i++) {
    int ry = y0 + i * step, x = 3;
    if (v.sw[i] >= 0) {
      tft.drawRect(3, ry - 1, 10, 10, ST77XX_WHITE);
      tft.fillRect(4, ry, 8, 8, (uint16_t)v.sw[i]);
      x = 17;
    }
    tft.setCursor(x, ry);
    tft.print(v.l[i]);
  }
  if (v.progress >= 0) {
    tft.drawRect(3, 70, 154, 8, ST77XX_WHITE);
    tft.fillRect(4, 71, 152 * v.progress / 100, 6, ST77XX_ORANGE);
  }
}

void screenUpdate() {
  uint32_t now = millis();
  // « Prête pour la machine » : 30 s après la réattache USB qui suit la réception d'un .EXP.
  bool det = usbIsDetached();
  if (det || g.uploading) readyUntil = 0;
  if (prevDetached && !det && g.expPending) {
    g.expPending = false;
    readyUntil = now + READY_MS;
  }
  prevDetached = det;
  if (remoteOff && transfer()) remoteOff = false;  // un transfert rallume l'écran
  if (infoVer != seenVer) {
    portENTER_CRITICAL(&infoMux);
    info = pending;
    seenVer = infoVer;
    portEXIT_CRITICAL(&infoMux);
    haveInfo = true;
  }
  ledUpdate(now);

  bool ident = active(identifyUntil, now);
  int lvl = ident ? ((now / 500) % 2 == 0 ? 100 : 0) : screenLevel();
  if (lvl == 0 && !ident) {
    if (curLevel != 0) {
      setBacklight(0);
      curLevel = 0;
    }
    if (!panelAsleep) {  // DISPOFF puis SLPIN ; la mémoire d'image est conservée
      tft.enableDisplay(false);
      tft.enableSleep(true);
      panelAsleep = true;
    }
    return;  // pas de redessin écran éteint
  }
  if (panelAsleep) {  // réveil : SLPOUT (120 ms), DISPON, redessin forcé avant de rallumer
    tft.enableSleep(false);
    delay(120);
    tft.enableDisplay(true);
    panelAsleep = false;
    shown = "";
  }
  View v;
  buildView(v, now);
  String all = v.title + "|" + v.l[0] + "|" + v.l[1] + "|" + v.l[2] + "|" + v.l[3] + "|" + v.band + "|" + v.fg + "|" + v.progress + "|" +
               v.sw[0] + "|" + v.sw[1] + "|" + v.sw[2] + "|" + v.sw[3];
  if (all != shown) {
    shown = all;
    draw(v);
  }
  if (lvl != curLevel) {
    setBacklight(lvl);
    curLevel = lvl;
  }
}
